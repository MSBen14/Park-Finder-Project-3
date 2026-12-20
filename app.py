"""ParkFinder Flask app.

Serves live data from the National Park Service API when NPS_API_KEY is set,
and falls back to the bundled April 2023 CSV snapshot otherwise (clearly
flagged to the UI as stale, so old alerts are never shown as current).
"""
import ast
import csv
import logging
import os
import threading
import time
from pathlib import Path

import requests
from flask import Flask, jsonify, render_template, request

BASE_DIR = Path(__file__).resolve().parent
SNAPSHOT_DIR = BASE_DIR / "statics" / "data"
NPS_BASE_URL = "https://developer.nps.gov/api/v1"
SNAPSHOT_LABEL = "April 2023 snapshot"

PARKS_TTL = 24 * 3600
CAMPGROUNDS_TTL = 24 * 3600
ALERTS_TTL = 15 * 60

app = Flask(__name__, static_folder="statics", static_url_path="/statics")
log = logging.getLogger("parkfinder")


def nps_api_key():
    return os.environ.get("NPS_API_KEY", "").strip()


# --------------------------------------------------------------------------
# Small thread-safe TTL cache so we don't hit the NPS API on every request.
# --------------------------------------------------------------------------
_cache = {}
_cache_lock = threading.Lock()


def cached(key, ttl, loader):
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    value = loader()
    with _cache_lock:
        _cache[key] = (now, value)
    return value


def clear_cache():
    with _cache_lock:
        _cache.clear()


# --------------------------------------------------------------------------
# Normalisation helpers: one shape for the frontend, whatever the source.
# --------------------------------------------------------------------------
def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _format_address(addresses):
    if not addresses:
        return ""
    physical = next((a for a in addresses if a.get("type") == "Physical"), addresses[0])
    parts = [physical.get("line1"), physical.get("line2"), physical.get("city"),
             f"{physical.get('stateCode', '')} {physical.get('postalCode', '')}".strip()]
    return ", ".join(p for p in parts if p)


def _format_fees(fees):
    out = []
    for fee in fees or []:
        cost = fee.get("cost")
        title = fee.get("title") or fee.get("description", "")[:80]
        try:
            cost_text = "Free" if float(cost) == 0 else f"${float(cost):.2f}"
        except (TypeError, ValueError):
            cost_text = str(cost or "")
        out.append({"title": title, "cost": cost_text})
    return out


def _format_hours(hours):
    return [h.get("description", "") for h in hours or [] if h.get("description")]


def normalize_park(raw):
    return {
        "parkCode": raw.get("parkCode", ""),
        "name": raw.get("fullName", ""),
        "states": raw.get("states", ""),
        "designation": raw.get("designation", ""),
        "latitude": _to_float(raw.get("latitude")),
        "longitude": _to_float(raw.get("longitude")),
        "description": raw.get("description", ""),
        "url": raw.get("url", ""),
        "directions": raw.get("directionsInfo", ""),
        "address": _format_address(raw.get("addresses")),
        "fees": _format_fees(raw.get("entranceFees")),
        "hours": _format_hours(raw.get("operatingHours")),
    }


def normalize_campground(raw):
    return {
        "name": raw.get("name", ""),
        "parkCode": raw.get("parkCode", ""),
        "latitude": _to_float(raw.get("latitude")),
        "longitude": _to_float(raw.get("longitude")),
        "url": raw.get("url", ""),
        "reservationUrl": raw.get("reservationUrl", ""),
    }


def normalize_alert(raw):
    return {
        "parkCode": raw.get("parkCode", ""),
        "title": raw.get("title", ""),
        "description": raw.get("description", ""),
        "category": raw.get("category", ""),
        "url": raw.get("url", ""),
        "date": raw.get("lastIndexedDate", ""),
    }


# --------------------------------------------------------------------------
# Live source: NPS API
# --------------------------------------------------------------------------
def nps_get_all(endpoint, params=None, page_size=500):
    """Fetch every record of a paginated NPS endpoint."""
    headers = {"X-Api-Key": nps_api_key()}
    params = dict(params or {})
    records, start = [], 0
    while True:
        params.update(limit=page_size, start=start)
        resp = requests.get(f"{NPS_BASE_URL}/{endpoint}", params=params,
                            headers=headers, timeout=20)
        resp.raise_for_status()
        body = resp.json()
        batch = body.get("data", [])
        records.extend(batch)
        total = int(body.get("total", len(records)))
        start += len(batch)
        if not batch or start >= total:
            return records


# --------------------------------------------------------------------------
# Fallback source: bundled CSV snapshot (python-literal columns -> safe parse)
# --------------------------------------------------------------------------
def _literal(text):
    if not text:
        return []
    try:
        return ast.literal_eval(text)  # never eval(): data is not code
    except (ValueError, SyntaxError):
        return []


def _read_csv(name):
    with open(SNAPSHOT_DIR / name, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def snapshot_parks():
    extra = {}
    for row in _read_csv("parks_df.csv"):
        extra[row.get("parkCode") or row["Park Name"]] = row
    parks = {}
    for row in _read_csv("merged_df.csv"):
        code = row["parkCode"]
        if code in parks:
            continue
        info = extra.get(code) or extra.get(row["fullName"], {})
        parks[code] = normalize_park({
            "parkCode": code,
            "fullName": row["fullName"],
            "states": row["states"],
            "latitude": row["latitude"],
            "longitude": row["longitude"],
            "description": info.get("Description", ""),
            "url": row.get("url", ""),
            "directionsInfo": row.get("directionsInfo", ""),
            "addresses": _literal(row.get("addresses")),
            "entranceFees": _literal(info.get("Entrance Fees")),
            "operatingHours": _literal(row.get("operatingHours")),
        })
    return list(parks.values())


def snapshot_campgrounds():
    seen, out = set(), []
    for row in _read_csv("merged_df.csv"):
        key = (row["parkCode"], row["name"])
        if not row["name"] or key in seen:
            continue
        seen.add(key)
        out.append(normalize_campground({
            "name": row["name"], "parkCode": row["parkCode"],
            "latitude": row["lat_camp"], "longitude": row["lon_camp"],
        }))
    return out


def snapshot_alerts():
    return [normalize_alert({
        "parkCode": row["parkCode"], "title": row["Alert"],
        "description": row["Description"], "lastIndexedDate": row["Date"],
    }) for row in _read_csv("alerts_df.csv")]


# --------------------------------------------------------------------------
# Data access with graceful fallback
# --------------------------------------------------------------------------
def load(kind, live_loader, snapshot_loader, ttl):
    """Return (records, source). Live if a key is configured and the API works."""
    if nps_api_key():
        try:
            return cached(f"live:{kind}", ttl, live_loader), "live"
        except (requests.RequestException, ValueError) as exc:
            log.warning("NPS API failed for %s, using snapshot: %s", kind, exc)
    return cached(f"snapshot:{kind}", 10**9, snapshot_loader), "snapshot"


def get_parks():
    return load("parks",
                lambda: [normalize_park(p) for p in nps_get_all("parks")],
                snapshot_parks, PARKS_TTL)


def get_campgrounds():
    return load("campgrounds",
                lambda: [normalize_campground(c) for c in nps_get_all("campgrounds")],
                snapshot_campgrounds, CAMPGROUNDS_TTL)


def get_alerts(park_code):
    # One bulk fetch of every alert (a couple of paginated requests) shared by
    # all parks, instead of one request per park: keeps us far below the NPS
    # rate limit (~1,000 requests/hour per key) however many parks users open.
    records, source = load(
        "alerts",
        lambda: [normalize_alert(a) for a in nps_get_all("alerts")],
        snapshot_alerts, ALERTS_TTL)
    return [a for a in records if a["parkCode"] == park_code], source


def envelope(data, source):
    return jsonify({
        "source": source,
        "label": "Live from the National Park Service" if source == "live" else SNAPSHOT_LABEL,
        "data": data,
    })


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------
@app.route("/")
def home():
    return render_template("index.html")


@app.route("/api/parks")
def api_parks():
    return envelope(*get_parks())


@app.route("/api/campgrounds")
def api_campgrounds():
    return envelope(*get_campgrounds())


@app.route("/api/alerts")
def api_alerts():
    park_code = (request.args.get("parkCode") or "").strip().lower()
    if not park_code.isalnum() or len(park_code) > 10:
        return jsonify({"error": "parkCode query parameter is required"}), 400
    return envelope(*get_alerts(park_code))


@app.route("/healthz")
def healthz():
    return {"ok": True, "liveData": bool(nps_api_key())}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
