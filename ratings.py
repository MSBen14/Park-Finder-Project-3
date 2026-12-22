"""Google Maps ratings, fetched on demand. Off until GOOGLE_PLACES_KEY is set.

Google's terms shape this module: ratings may not be cached or stored (place IDs
may), and must be shown with a "Google Maps" credit. They are only used on park
pages, never on the home page, because it shows a non-Google map.
"""
import datetime
import os
import threading
from urllib.parse import urlencode

import requests

API = "https://places.googleapis.com/v1"
_lock = threading.Lock()
_place_ids = {}
_usage = {"day": None, "count": 0}


def enabled():
    return bool(os.environ.get("GOOGLE_PLACES_KEY", "").strip())


def reviews_url(name, states=""):
    """Plain Google Maps search link: free, needs no key."""
    return "https://www.google.com/maps/search/?" + urlencode(
        {"api": 1, "query": f"{name} {states}".strip()})


def _within_daily_limit():
    # Rating lookups are billed past a monthly free allowance. This resets when
    # the app restarts, so also set a hard quota in the Google Cloud console.
    limit = int(os.environ.get("RATINGS_DAILY_LIMIT") or 30)
    today = datetime.date.today()
    with _lock:
        if _usage["day"] != today:
            _usage.update(day=today, count=0)
        if _usage["count"] >= limit:
            return False
        _usage["count"] += 1
        return True


def _headers(fields):
    return {"X-Goog-Api-Key": os.environ["GOOGLE_PLACES_KEY"].strip(), "X-Goog-FieldMask": fields}


def _place_id(park):
    code = park["parkCode"]
    if code not in _place_ids:
        body = {"textQuery": f"{park['name']} {park['states']}", "pageSize": 1}
        if park["latitude"] is not None and park["longitude"] is not None:
            body["locationBias"] = {"circle": {"radius": 50000, "center": {
                "latitude": park["latitude"], "longitude": park["longitude"]}}}
        resp = requests.post(f"{API}/places:searchText", json=body,
                             headers=_headers("places.id"), timeout=8)
        resp.raise_for_status()
        places = resp.json().get("places") or []
        if not places:
            return None
        _place_ids[code] = places[0]["id"]
    return _place_ids[code]


def get_rating(park):
    """{'rating', 'count', 'name', 'url'} or None. Raises RequestException."""
    if not enabled() or not _within_daily_limit():
        return None
    place_id = _place_id(park)
    if not place_id:
        return None
    resp = requests.get(f"{API}/places/{place_id}", timeout=8,
                        headers=_headers("rating,userRatingCount,displayName,googleMapsUri"))
    resp.raise_for_status()
    place = resp.json()
    if not place.get("rating"):
        return None
    return {"rating": place["rating"], "count": place.get("userRatingCount", 0),
            "name": (place.get("displayName") or {}).get("text", ""),
            "url": place.get("googleMapsUri") or reviews_url(park["name"], park["states"])}
