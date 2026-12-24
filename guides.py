"""Guides that compare all national parks, computed from live NPS data.

Each builder returns rows of {code, fact, items}, best first. "camping" guides
list campgrounds; "fees" guides list parks.
"""
import re


def _plural(n, word):
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _amenity(camp, label):
    """The matching label, with any note, e.g. "Showers (hot, seasonal)"."""
    return next((h for h in camp["have"] if h.split(" (")[0] == label), None)


def _by_park(camps, codes, pick):
    """pick(camp) returns (number, text), or None to leave the campground out."""
    parks = {}
    for camp in camps:
        found = pick(camp) if camp["parkCode"] in codes else None
        if found:
            parks.setdefault(camp["parkCode"], []).append((found[0], camp["name"], found[1]))
    return {code: sorted(rows, key=lambda r: (-r[0], r[1])) for code, rows in parks.items()}


def _closed(camp):
    """True if the campground's own description announces a current closure."""
    text = f"{camp['name']} {camp.get('description') or ''}"
    return bool(re.search(r"\bCLOSED\b", text) or re.search(
        r"temporarily closed|closed until further|closed for the (summer of )?20\d\d|closed all year"
        r"|been closed since|camping is closed|campground is (currently )?closed(?! (in|from|during))", text, re.I))


def _site_rows(camps, codes, field, fact):
    grouped = _by_park(camps, codes, lambda c: c[field] and (
        c[field], _plural(c[field], "site") + (f", {c['price']}" if c["price"] else "")))
    rows = [{"code": code, "total": sum(r[0] for r in found),
             "fact": fact.format(_plural(sum(r[0] for r in found), "site")),
             "items": [{"name": n, "text": t} for _, n, t in found]} for code, found in grouped.items()]
    return sorted(rows, key=lambda r: (-r["total"], r["code"]))


def _no_reservation(camps, fees, codes):
    # Some parks count the same sites as both reservable and first come, first
    # served. Those can fill up by booking, so they don't belong on this list.
    walk_up = [c for c in camps if c["firstCome"] and
               c["firstCome"] + (c["reservable"] or 0) <= (c["totalSites"] or 0)]
    return _site_rows(walk_up, codes, "firstCome", "{} first come, first served")


def _hookups(camps, fees, codes):
    return _site_rows(camps, codes, "hookups", "{} with electric hookups")


def _showers(camps, fees, codes):
    def pick(camp):
        label = _amenity(camp, "Showers")
        if not label:
            return None
        note = label.partition(" (")[2].rstrip(")")
        return camp["totalSites"] or 0, ", ".join(x for x in (
            note and note[0].upper() + note[1:],
            camp["totalSites"] and _plural(camp["totalSites"], "site"), camp["price"]) if x)
    rows = [{"code": code, "fact": _plural(len(found), "campground") + " with showers",
             "items": [{"name": n, "text": t} for _, n, t in found]}
            for code, found in _by_park(camps, codes, pick).items()]
    return sorted(rows, key=lambda r: (-len(r["items"]), r["code"]))


def _free(camps, fees, codes):
    rows = []
    for f in fees:
        if f["parkCode"] in codes and f["free"]:
            fact = "No entrance fee"
            if f["parkingFee"]:
                fact += ". " + (f["parkingHeading"].rstrip(".") or "Parking or transport may cost extra")
            rows.append({"code": f["parkCode"], "fact": fact, "items": []})
    return sorted(rows, key=lambda r: r["code"])


def _card_only(camps, fees, codes):
    rows = []
    for f in fees:
        if f["parkCode"] in codes and not f["free"] and f["cashless"] == "Yes":
            car = next((e["cost"] for e in f["entrance"] if e["type"] == "Private Vehicle" and e["cost"]), None)
            rows.append({"code": f["parkCode"], "items": [],
                         "fact": f"${car:g} per car, card only" if car else "Card only"})
    return sorted(rows, key=lambda r: r["code"])


GUIDES = {
    "no-reservation-camping": {
        "title": "National park campgrounds you don't need to reserve",
        "intro": "Missed the booking window? These national park campgrounds list first-come, "
                 "first-served sites. The parks with the most are at the top.",
        "tip": "Aim for a weekday morning, when people are checking out. Some campgrounds only offer "
               "these sites for part of the year, so confirm before you drive.",
        "camping": True, "build": _no_reservation},
    "campgrounds-with-showers": {
        "title": "National park campgrounds with showers",
        "intro": "Most national park campgrounds don't list showers. These do.",
        "tip": "Showers can close outside the main season, and some charge a fee.",
        "camping": True, "build": _showers},
    "campgrounds-with-electric-hookups": {
        "title": "National park campgrounds with electric hookups",
        "intro": "Few national parks list RV sites with power. These are the ones that do, "
                 "with the most sites at the top.",
        "tip": "Check the length limit for your exact site before you book.",
        "camping": True, "build": _hookups},
    "free-national-parks": {
        "title": "National parks with no entrance fee",
        "intro": "You can enter these national parks without paying an entrance fee.",
        "tip": "Free entry doesn't cover everything. Tours, ferries, camping and sometimes parking cost extra.",
        "camping": False, "build": _free},
    "card-only-national-parks": {
        "title": "National parks that don't take cash",
        "intro": "Bring a card. These national parks charge for entry and list no cash payment.",
        "tip": "Buy your pass online before you leave, in case there's no signal at the gate.",
        "camping": False, "build": _card_only},
}


def build(slug, camps, fees, parks):
    by_code = {p["parkCode"]: p for p in parks}
    camps = [c for c in camps if not _closed(c)]
    rows = GUIDES[slug]["build"](camps, fees, set(by_code))
    return [{**row, "park": by_code[row["code"]]} for row in rows]
