"""Before the Park Flask app.

Serves live data from the National Park Service API when NPS_API_KEY is set,
and falls back to the bundled April 2023 CSV snapshot otherwise (clearly
flagged to the UI as stale, so old alerts are never shown as current).
"""
import ast
import csv
import datetime
import json
import logging
import math
import os
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import requests
from flask import (Flask, Response, abort, jsonify, render_template, request,
                   send_from_directory)

import activities
import affiliates
import camping
import essentials
import guides
import insights
import ratings

BASE_DIR = Path(__file__).resolve().parent
SNAPSHOT_DIR = BASE_DIR / "statics" / "data"
PHOTO_DIR = BASE_DIR / "statics" / "photos"  # filled by tools/fetch_photos.py
try:
    LOCAL_PHOTOS = json.loads((PHOTO_DIR / "photos.json").read_text())
except FileNotFoundError:
    LOCAL_PHOTOS = {}
NPS_BASE_URL = "https://developer.nps.gov/api/v1"
SNAPSHOT_LABEL = "April 2023 snapshot"

PARKS_TTL = 24 * 3600
CAMPGROUNDS_TTL = 24 * 3600
ALERTS_TTL = 15 * 60
RETRY_AFTER = 60
STALE_FACTOR = 4  # on API failure, reuse live data up to 4x its normal lifetime

app = Flask(__name__, static_folder="statics", static_url_path="/statics")
log = logging.getLogger("parkfinder")


def nps_api_key():
    return os.environ.get("NPS_API_KEY", "").strip()


# --------------------------------------------------------------------------
# Small thread-safe TTL cache so we don't hit the NPS API on every request.
# --------------------------------------------------------------------------
_cache = {}
_cache_lock = threading.Lock()
_loading = {}


def cached(key, ttl, loader=None):
    """Cached value, or load it. Without a loader, None when nothing is fresh."""
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
        if loader is None:
            return None
        loading = _loading.setdefault(key, threading.Lock())
    with loading:  # one visitor loads; anyone else asking waits for the result
        with _cache_lock:
            hit = _cache.get(key)
            if hit and time.time() - hit[0] < ttl:
                return hit[1]
        value = loader()
        with _cache_lock:
            _cache[key] = (time.time(), value)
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


def each(normalize, records):
    """Normalise every record, skipping malformed ones, so one bad entry can't
    take down the whole list. If all of them fail, the format has changed."""
    out, error = [], None
    for raw in records:
        try:
            out.append(normalize(raw))
        except (TypeError, ValueError, AttributeError, KeyError) as exc:
            error = exc
    if error:
        log.warning("%s skipped %d of %d records: %r", normalize.__name__,
                    len(records) - len(out), len(records), error)
        if not out:
            raise error
    return out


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
        title = fee.get("title") or (fee.get("description") or "")[:80]
        if title.lower().startswith("commercial"):  # tour-bus rates, not for visitors
            continue
        try:
            cost_text = "Free" if float(cost) == 0 else f"${float(cost):.2f}"
        except (TypeError, ValueError):
            cost_text = str(cost or "")
        out.append({"title": title, "cost": cost_text})
    return out


def _format_hours(hours):
    return [h.get("description", "") for h in hours or [] if h.get("description")]


def _photo(images):
    """First image credited to NPS (public domain); others may be copyrighted."""
    for image in images or []:
        if re.match(r"NPS\b", image.get("credit") or "") and image.get("url"):
            return {"url": image["url"], "alt": image.get("altText") or "",
                    "credit": image["credit"]}
    return None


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
        "activities": [a["name"] for a in raw.get("activities") or [] if a.get("name")],
        "weather": raw.get("weatherInfo") or "",
        "phone": next((n["phoneNumber"] for n in (raw.get("contacts") or {}).get("phoneNumbers") or []
                       if n.get("type") == "Voice" and n.get("phoneNumber")), ""),
        "photo": _photo(raw.get("images")),
    }


def normalize_campground(raw):
    return {
        "name": raw.get("name", ""),
        "parkCode": raw.get("parkCode", ""),
        "latitude": _to_float(raw.get("latitude")),
        "longitude": _to_float(raw.get("longitude")),
        "url": raw.get("url", ""),
        "reservationUrl": raw.get("reservationUrl", ""),
        "reservable": camping.to_int(raw.get("numberOfSitesReservable")),
        "firstCome": camping.to_int(raw.get("numberOfSitesFirstComeFirstServe")),
        **camping.details(raw),
    }


def normalize_amenities(records, places_key):
    """[{name, places}] from /amenities/parksplaces or /parksvisitorcenters."""
    out = []
    for group in records:
        for item in group if isinstance(group, list) else [group]:
            places = [(p.get("title") or p.get("name") or "").strip() for park in item.get("parks") or []
                      for p in park.get(places_key) or []]
            if item.get("name"):
                out.append({"name": item["name"], "places": [p for p in places if p]})
    return out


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
        key = f"live:{kind}"
        # After a failure, wait before retrying so an outage can't stall every page.
        failed = f"failed:{kind.split(':')[0]}"
        if cached(failed, RETRY_AFTER) is None:
            try:
                return cached(key, ttl, live_loader), "live"
            except (requests.RequestException, ValueError, TypeError,
                    AttributeError, KeyError) as exc:  # network trouble or unexpected data
                log.warning("NPS API failed for %s: %r", kind, exc)
                cached(failed, 0, lambda: True)
        # Slightly old live data beats the 2023 snapshot.
        stale = cached(key, ttl * STALE_FACTOR)
        if stale is not None:
            return stale, "live"
    return cached(f"snapshot:{kind}", 10**9, snapshot_loader), "snapshot"


def get_parks():
    return load("parks",
                lambda: each(normalize_park, nps_get_all("parks")),
                snapshot_parks, PARKS_TTL)


def get_campgrounds():
    return load("campgrounds",
                lambda: each(normalize_campground, nps_get_all("campgrounds")),
                snapshot_campgrounds, CAMPGROUNDS_TTL)


def get_alerts(park_code):
    # One bulk fetch of every alert (a couple of paginated requests) shared by
    # all parks, instead of one request per park: keeps us far below the NPS
    # rate limit (~1,000 requests/hour per key) however many parks users open.
    records, source = load(
        "alerts",
        lambda: each(normalize_alert, nps_get_all("alerts")),
        snapshot_alerts, ALERTS_TTL)
    urgent = {"Danger": 0, "Park Closure": 1, "Caution": 2}
    return sorted((a for a in records if a["parkCode"] == park_code),
                  key=lambda a: urgent.get(a["category"], 3)), source


def get_amenities(park_code):
    """Park amenities and where to find them, or None without live data."""
    def fetch():
        merged = {}
        for endpoint, key in (("parksvisitorcenters", "visitorcenters"), ("parksplaces", "places")):
            raw = nps_get_all(f"amenities/{endpoint}", {"parkCode": park_code})
            for item in normalize_amenities(raw, key):
                places = merged.setdefault(item["name"], [])
                places.extend(p for p in item["places"] if p not in places)
        return [{"name": n, "places": merged[n]} for n in sorted(merged)]
    amenities, source = load(f"amenities:{park_code}", fetch, list, PARKS_TTL)
    return amenities if source == "live" else None


def warm_up():
    """Load the shared data in parallel when the site starts."""
    if not nps_api_key():
        return
    with ThreadPoolExecutor(5) as pool:
        for job in (get_parks, get_campgrounds, get_all_fees, lambda: get_alerts(""),
                    lambda: get_parking("")):
            pool.submit(job)


def get_all_fees():
    return load("feespasses", lambda: each(essentials.normalize_fees, nps_get_all("feespasses")), list, PARKS_TTL)


def get_fees(park_code):
    """Entrance, parking and timed-entry facts, or None without live data."""
    return next((f for f in get_all_fees()[0] if f["parkCode"] == park_code), None)


def get_parking(park_code):
    lots, _ = load("parkinglots", lambda: each(essentials.normalize_lot, nps_get_all("parkinglots")), list, PARKS_TTL)
    return sorted((x for x in lots if park_code in x["parkCodes"]), key=lambda x: x["name"])


def get_activities(park_code):
    """Activity groups for a park, with specific hikes and more when live."""
    park = next((p for p in get_parks()[0] if p["parkCode"] == park_code), None)
    things, _ = load(f"thingstodo:{park_code}", lambda: each(activities.normalize, nps_get_all("thingstodo", {"parkCode": park_code}, 100)),
        list, PARKS_TTL)
    return activities.overview(park["activities"] if park else [], things)


def get_checklist(park_code):
    camps = sum(c["parkCode"] == park_code for c in get_campgrounds()[0])
    return essentials.checklist(get_fees(park_code), get_amenities(park_code),
                                get_parking(park_code), camps) + [
        activities.hiking_item(get_activities(park_code))]


# --------------------------------------------------------------------------
# Park and state pages
# --------------------------------------------------------------------------
STATES = dict(pair.split(":") for pair in (
    "AL:Alabama|AK:Alaska|AZ:Arizona|AR:Arkansas|CA:California|CO:Colorado|CT:Connecticut|"
    "DE:Delaware|DC:Washington, D.C.|FL:Florida|GA:Georgia|HI:Hawaii|ID:Idaho|IL:Illinois|"
    "IN:Indiana|IA:Iowa|KS:Kansas|KY:Kentucky|LA:Louisiana|ME:Maine|MD:Maryland|"
    "MA:Massachusetts|MI:Michigan|MN:Minnesota|MS:Mississippi|MO:Missouri|MT:Montana|"
    "NE:Nebraska|NV:Nevada|NH:New Hampshire|NJ:New Jersey|NM:New Mexico|NY:New York|"
    "NC:North Carolina|ND:North Dakota|OH:Ohio|OK:Oklahoma|OR:Oregon|PA:Pennsylvania|"
    "RI:Rhode Island|SC:South Carolina|SD:South Dakota|TN:Tennessee|TX:Texas|UT:Utah|"
    "VT:Vermont|VA:Virginia|WA:Washington|WV:West Virginia|WI:Wisconsin|WY:Wyoming|"
    "AS:American Samoa|GU:Guam|MP:Northern Mariana Islands|PR:Puerto Rico|VI:U.S. Virgin Islands"
).split("|"))

NATIONAL_PARK = re.compile(r"\bNational Parks?\b|\bNational and State Parks\b", re.I)


# No designation in NPS data, and only the name sounds like a national park:
# National Parks of New York Harbor, Wolf Trap National Park for the Performing Arts.
NOT_NATIONAL_PARKS = {"npnh", "wotr"}


def is_national_park(park):
    return park["parkCode"] not in NOT_NATIONAL_PARKS and bool(NATIONAL_PARK.search(park["designation"] or park["name"]))


def slugify(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def park_path(park):
    # The code makes the URL unique and permanent; the name is there for readers.
    return f"/parks/{park['parkCode']}/{slugify(park['name'])}"


def park_states(park):
    return [c for c in (x.strip() for x in park["states"].split(",")) if c in STATES]


def miles_between(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (
        a["latitude"], a["longitude"], b["latitude"], b["longitude"]))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 3958.8 * 2 * math.asin(min(1, math.sqrt(h)))


def nearest_parks(park, parks, count=6):
    def located(p):
        return p["latitude"] is not None and p["longitude"] is not None
    if not located(park):
        return []
    others = [(miles_between(park, p), p) for p in parks
              if located(p) and p["parkCode"] != park["parkCode"]]
    return [{"park": p, "miles": round(d)} for d, p in sorted(others, key=lambda x: x[0])[:count]]


def site_url():
    # Render sets RENDER_EXTERNAL_URL to the service's public https address.
    return (os.environ.get("SITE_URL", "").strip()
            or os.environ.get("RENDER_EXTERNAL_URL", "").strip()
            or request.url_root).rstrip("/")


@app.template_filter("web_url")
def web_url(url):
    """Only let http(s) links from the API reach an href."""
    return url if re.match(r"https?://", url or "", re.I) else ""


def site_name():
    return os.environ.get("SITE_NAME", "").strip() or "Before the Park"


def park_photo(park):
    """{"url", "alt", "credit"} for the photo shown, or None."""
    return LOCAL_PHOTOS.get(park["parkCode"]) or park.get("photo")


def photo_url(park, size):
    """size is "thumb", "card" or "hero". "" when there is no quick photo."""
    if park["parkCode"] in LOCAL_PHOTOS:
        return f"/statics/photos/{park['parkCode']}-{size}.webp"
    url = web_url((park.get("photo") or {}).get("url"))
    # nps.gov is slow to make new sizes, so ask for only one, and never in lists.
    return f"{url}?width=1000&quality=75" if url and size != "thumb" else ""


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Content-Security-Policy", (
        "default-src 'self'; img-src 'self' https: data:; style-src 'self' 'unsafe-inline'; "
        "object-src 'none'; base-uri 'self'; frame-ancestors 'none'"))
    if request.path.startswith(("/statics/photos/", "/statics/fonts/", "/statics/vendor/")):
        resp.headers["Cache-Control"] = "public, max-age=604800"
    return resp


@app.context_processor
def template_helpers():
    return {"site_name": site_name(), "photo_url": photo_url, "park_photo": park_photo, "is_closed": camping.closed,
            "canonical": site_url() + request.path, "site_url": site_url(),
            "park_path": park_path, "park_states": park_states, "STATES": STATES,
            "rendered_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "google_verification": os.environ.get("GOOGLE_SITE_VERIFICATION", "").strip(),
            "amazon_active": affiliates.active()["amazon"]}


def envelope(data, source):
    return jsonify({
        "source": source,
        "label": "Live from the National Park Service" if source == "live" else SNAPSHOT_LABEL,
        "data": data,
    })


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------
WELL_KNOWN = ("yose", "grca", "zion", "yell", "glac", "acad", "arch", "romo")


def park_card(park):
    """What a photo card shows about a park."""
    entry = essentials.entry(get_fees(park["parkCode"]))
    return {"park": park, "photo": photo_url(park, "card"), "insight": insights.for_park(park["parkCode"]),
            "fee": entry["answer"] if entry["level"] != "unknown" else ""}


@app.route("/")
def home():
    parks, _ = get_parks()
    national = sorted(filter(is_national_park, parks), key=lambda p: p["name"])
    by_code = {p["parkCode"]: p for p in national}
    counts = {}
    for park in parks:
        for state in park_states(park):
            counts[state] = counts.get(state, 0) + 1
    return render_template(
        "index.html", national_parks=national, total=len(parks),
        cards=[park_card(by_code[c]) for c in WELL_KNOWN if c in by_code],
        state_counts=sorted(counts.items(), key=lambda x: STATES[x[0]]))


def find_parks(query):
    """National parks first. Matches a name, park code, state or state code."""
    q = _plain(query)
    if not q:
        return []
    found = [p for p in get_parks()[0]
             if q in _plain(p["name"]) or q == p["parkCode"]
             or any(q == s.lower() or q == _plain(STATES[s]) for s in park_states(p))]
    return sorted(found, key=lambda p: (not is_national_park(p), not _plain(p["name"]).startswith(q), p["name"]))


def _plain(text):
    """Lower case without accents, so "haleakala" finds Haleakalā."""
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if c.isalnum() or c.isspace()).lower().strip()


@app.route("/find")
def find():
    query = (request.args.get("q") or "").strip()[:80]
    parks = find_parks(query)
    if len(parks) == 1:
        return Response(status=302, headers={"Location": park_path(parks[0])})
    return render_template("find.html", query=query, parks=parks)


@app.route("/parks/<code>")
@app.route("/parks/<code>/<slug>")
def park_page(code, slug=None):
    parks, _ = get_parks()
    park = next((p for p in parks if p["parkCode"] == code), None)
    if park is None:
        if code != code.lower():
            return Response(status=301, headers={"Location": f"/parks/{quote(code.lower())}"})
        abort(404)
    if request.path != park_path(park):
        return Response(status=301, headers={"Location": park_path(park)})
    camps = [c for c in get_campgrounds()[0] if c["parkCode"] == code]
    alerts, alert_source = get_alerts(code)
    return render_template(
        "park.html", park=park, states=park_states(park),
        campgrounds=sorted(camps, key=lambda c: c["name"]),
        camp_insights=camping.insights(camps), insight=insights.for_park(code),
        checklist=get_checklist(code), things=get_activities(code),
        lots=get_parking(code), park_fees=get_fees(code),
        amenities=get_amenities(code), ratings_on=ratings.enabled(),
        reviews_url=ratings.reviews_url,
        alerts=alerts if alert_source == "live" else None,  # never print 2023 alerts
        nearby=nearest_parks(park, parks), partners=affiliates.partner_links(park))


@app.route("/states/<code>")
def state_page(code):
    if code != code.lower() or code.upper() not in STATES:
        abort(404)
    parks = [p for p in get_parks()[0] if code.upper() in park_states(p)]
    if not parks:
        abort(404)
    parks.sort(key=lambda p: (not is_national_park(p), p["name"]))
    counts = {}
    for camp in get_campgrounds()[0]:
        counts[camp["parkCode"]] = counts.get(camp["parkCode"], 0) + 1
    return render_template("state.html", state=STATES[code.upper()], parks=parks, counts=counts)


@app.route("/guides")
def guide_index():
    return render_template("guides.html", guides=guides.GUIDES)


@app.route("/guides/<slug>")
def guide_page(slug):
    if slug not in guides.GUIDES:
        abort(404)
    (parks, a), (camps, b), (fees, c) = get_parks(), get_campgrounds(), get_all_fees()
    rows = []
    if a == b == c == "live":  # never publish a guide from the 2023 snapshot
        rows = guides.build(slug, camps, fees, [p for p in parks if is_national_park(p)])
    for row in rows:
        row["items_count"] = len(row["items"])
        row["alerts"] = len(get_alerts(row["code"])[0])
        row["lodging"] = next((x for x in affiliates.partner_links(row["park"])
                               if x["kind"] == "lodging"), None)
    return render_template("guide.html", guide=guides.GUIDES[slug], rows=rows,
                           has_partners=any(r["lodging"] for r in rows)), 200 if rows else 503


@app.route("/install")
def install():
    return render_template("install.html")


@app.route("/offline")
def offline():
    return render_template("offline.html")


@app.route("/sw.js")
def service_worker():
    # Served from the root so it may handle every page.
    resp = send_from_directory(app.static_folder, "js/sw.js", mimetype="text/javascript")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/about")
def about():
    return render_template("about.html", partners=affiliates.active())


@app.route("/robots.txt")
def robots():
    return Response(f"User-agent: *\nDisallow: /api/\nSitemap: {site_url()}/sitemap.xml\n",
                    mimetype="text/plain")


@app.route("/sitemap.xml")
def sitemap():
    parks, source = get_parks()
    live_guides = [f"/guides/{g}" for g in guides.GUIDES] if source == "live" else []
    states = sorted({s.lower() for p in parks for s in park_states(p)})
    paths = ["/", "/about", "/install", "/guides", *live_guides,
             *(f"/states/{s}" for s in states), *map(park_path, parks)]
    return Response(render_template("sitemap.xml", paths=paths), mimetype="application/xml")


@app.route("/manifest.webmanifest")
def manifest():
    icon = lambda name, size, **kw: {"src": f"/statics/img/{name}.png", "sizes": f"{size}x{size}",
                                     "type": "image/png", **kw}
    return Response(json.dumps({
        "id": "/", "name": site_name(), "short_name": site_name(),
        "description": "What to know before you visit a national park.",
        "start_url": "/", "scope": "/", "display": "standalone",
        "background_color": "#ffffff", "theme_color": "#12291c", "categories": ["travel", "navigation"],
        "icons": [icon("icon-192", 192), icon("icon-512", 512), icon("icon-maskable", 512, purpose="maskable")],
    }), mimetype="application/manifest+json")


@app.errorhandler(500)
def server_error(_):
    return render_template("500.html"), 500


@app.errorhandler(404)
def not_found(_):
    return render_template("404.html"), 404


@app.route("/api/parks")
def api_parks():
    parks, source = get_parks()
    drop = {"activities", "weather", "directions", "phone", "description", "fees", "hours", "address", "photo"}
    return envelope([{**{k: v for k, v in p.items() if k not in drop}, "photo": photo_url(p, "card"),
                      "stateNames": [STATES[s] for s in park_states(p)],
                      "path": park_path(p), "nationalPark": is_national_park(p),
                      "insight": insights.for_park(p["parkCode"])}
                     for p in parks], source)


@app.route("/api/campgrounds")
def api_campgrounds():
    camps, source = get_campgrounds()
    keys = ("name", "parkCode", "latitude", "longitude", "reservationUrl")  # all the map needs
    return envelope([{k: c[k] for k in keys} for c in camps], source)


@app.route("/api/alerts")
def api_alerts():
    park_code = (request.args.get("parkCode") or "").strip().lower()
    if not park_code.isalnum() or len(park_code) > 10:
        return jsonify({"error": "parkCode query parameter is required"}), 400
    return envelope(*get_alerts(park_code))


@app.route("/api/checklist")
def api_checklist():
    code = (request.args.get("parkCode") or "").strip().lower()
    if not any(p["parkCode"] == code for p in get_parks()[0]):
        abort(404)
    return jsonify(get_checklist(code))


@app.route("/api/rating")
def api_rating():
    code = (request.args.get("parkCode") or "").strip().lower()
    park = next((p for p in get_parks()[0] if p["parkCode"] == code), None)
    if park is None:
        abort(404)
    try:
        rating = ratings.get_rating(park)
    except (requests.RequestException, ValueError, KeyError) as exc:
        # Log the type only: request errors can contain the full request.
        log.warning("Google rating failed for %s: %s", code, type(exc).__name__)
        rating = None
    resp = jsonify(rating)
    resp.headers["Cache-Control"] = "no-store"  # Google forbids caching ratings
    return resp


@app.route("/healthz")
def healthz():
    return {"ok": True, "liveData": bool(nps_api_key()), "partners": affiliates.active(),
            "ratings": ratings.enabled()}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
