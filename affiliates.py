"""Partner (affiliate) links. A partner only appears once its ID is configured,
so visitors never see links that earn nothing or need a disclosure they lack.

Links go straight to the partner (no redirect): Amazon forbids cloaked links.
The park code is sent as the campaign, so each partner's own dashboard shows
which parks earn money, and ParkFinder needs no visitor tracking.
"""
import os
from urllib.parse import quote, urlencode, urlsplit


def _env(name):
    return os.environ.get(name, "").strip()


def _lodging(park):
    aid = _env("STAY22_AID")
    if not aid or park["latitude"] is None or park["longitude"] is None:
        return None
    query = urlencode({"aid": aid, "lat": park["latitude"], "lng": park["longitude"],
                       "campaign": park["parkCode"]})
    return {"kind": "lodging", "title": "Hotels and cabins nearby",
            "text": f"Compare places to stay around {park['name']}.",
            "cta": "See places to stay", "url": f"https://www.stay22.com/allez/roam?{query}"}


def _tours(park):
    pid = _env("VIATOR_PID")
    if not pid:
        return None
    query = urlencode({"text": park["name"], "pid": pid,
                       "mcid": _env("VIATOR_MCID") or "42383",
                       "medium": "link", "campaign": park["parkCode"]})
    return {"kind": "tours", "title": "Guided tours",
            "text": "Guided hikes, day trips and activities you can book ahead.",
            "cta": "Browse tours", "url": f"https://www.viator.com/searchResults/all?{query}"}


def _rv(park):
    # Paste the tracking link from your RV network. Optional placeholders:
    # {park} (name), {code}, {lat}, {lng}
    url = _env("RV_AFFILIATE_URL")
    if not url:
        return None
    for key, value in (("park", park["name"]), ("code", park["parkCode"]),
                       ("lat", park["latitude"]), ("lng", park["longitude"])):
        url = url.replace("{%s}" % key, quote(str("" if value is None else value), safe=""))
    if urlsplit(url).scheme != "https":
        return None
    return {"kind": "rv", "title": "RV and campervan rental",
            "text": "Rent a rig for your trip and sleep closer to the park.",
            "cta": "Compare RVs", "url": url}


def _gear(park):
    tag = _env("AMAZON_TAG")
    if not tag:
        return None
    query = urlencode({"k": f"{park['name']} trail map guide", "tag": tag})
    return {"kind": "gear", "title": "Maps and guidebooks",
            "text": "Paper maps still work where your phone has no signal.",
            "cta": "Shop on Amazon", "url": f"https://www.amazon.com/s?{query}"}


def partner_links(park):
    return [link for link in (f(park) for f in (_lodging, _tours, _rv, _gear)) if link]


def active():
    return {"stay22": bool(_env("STAY22_AID")), "viator": bool(_env("VIATOR_PID")),
            "rv": bool(_env("RV_AFFILIATE_URL")), "amazon": bool(_env("AMAZON_TAG"))}
