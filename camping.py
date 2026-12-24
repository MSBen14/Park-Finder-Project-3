"""Turn NPS campground records into plain facts. Blank fields mean "unknown",
so they are left out and never reported as "not available"."""
import re

AMENITIES = (
    ("potableWater", "Drinking water"), ("toilets", "Toilets"), ("showers", "Showers"),
    ("cellPhoneReception", "Cell signal"), ("internetConnectivity", "Internet"),
    ("dumpStation", "Dump station"), ("foodStorageLockers", "Food lockers"),
    ("firewoodForSale", "Firewood for sale"), ("iceAvailableForSale", "Ice for sale"),
    ("campStore", "Camp store"), ("laundry", "Laundry"), ("amphitheater", "Amphitheater"),
    ("trashRecyclingCollection", "Trash collection"),
    ("staffOrVolunteerHostOnsite", "Host on site"),
)
SITE_TYPES = (("tentOnly", "tent only"), ("rvOnly", "RV only"),
              ("electricalHookups", "with electric hookups"), ("group", "group"),
              ("walkBoatTo", "walk-in or boat-in"), ("horse", "horse"))


def to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _is_no(text):
    return text.lower().split(" ")[0] in ("no", "none")


def read_amenities(raw):
    """(available labels, unavailable labels)"""
    have, lack = [], []
    for key, label in AMENITIES:
        value = (raw or {}).get(key)
        # NPS sends "Water, but not potable" split in two: ["Water", " but not potable"].
        if key == "potableWater" and "not potable" in str(value).lower():
            lack.append(f"{label} (there is water, but it is not safe to drink untreated)")
            continue
        values = value if isinstance(value, list) else [value]
        values = [str(v).strip() for v in values if v and str(v).strip()]
        yes = [v for v in values if not _is_no(v)]
        if yes:
            notes = []
            for v in yes:  # "Yes - seasonal" -> "seasonal"; year round goes unsaid
                note = v.lower().replace("- ", " - ").replace("  ", " ").removeprefix("yes").strip(" -")
                note = note.replace(" - year round", "").replace("year round", "").strip(" -")
                if note and note not in notes:
                    notes.append(note)
            have.append(f"{label} ({', '.join(notes)})" if notes else label)
        elif values:
            lack.append(label)
    return have, lack


def details(raw):
    sites = raw.get("campsites") or {}
    access = raw.get("accessibility") or {}
    have, lack = read_amenities(raw.get("amenities"))
    costs = []
    for fee in raw.get("fees") or []:
        try:
            costs.append(float(fee.get("cost")))
        except (TypeError, ValueError):
            pass
    return {
        "description": raw.get("description", ""),
        "totalSites": to_int(sites.get("totalSites")),
        "siteTypes": [f"{to_int(sites.get(k))} {label}" for k, label in SITE_TYPES
                      if to_int(sites.get(k))],
        "hookups": to_int(sites.get("electricalHookups")),
        "have": have, "lack": lack,
        # NPS sends rvAllowed=0 even for RV parks, so only "1" is trusted.
        "rvAllowed": str(access.get("rvAllowed", "")) == "1",
        "rvMaxLength": _rv_length(access.get("rvMaxLength")),
        "rvInfo": access.get("rvInfo") or "",
        "costs": costs,
        "price": _price(costs),
        "wheelchair": access.get("wheelchairAccess") or "",
        "weather": raw.get("weatherOverview") or "",
    }


def closed(camp):
    """True if the campground's own description announces a current closure."""
    text = f"{camp['name']} {camp.get('description') or ''}"
    return bool(re.search(r"\bCLOSED\b", text) or re.search(
        r"temporarily closed|closed until further|closed for the (summer of )?20\d\d|closed all year"
        r"|been closed since|camping is closed|campground is (currently )?closed(?! (in|from|during))", text, re.I))


def double_counted(camp):
    """True if the same sites are listed as both reservable and first come, first served."""
    return (camp["firstCome"] or 0) + (camp["reservable"] or 0) > (camp["totalSites"] or 0)


def _rv_length(value):
    """0 means "not given", and the data holds typos such as 10000."""
    feet = to_int(value)
    return feet if feet and feet <= 100 else None


def _price(costs):
    if not costs:
        return ""
    low, high = min(costs), max(costs)

    def money(x):
        return "Free" if x == 0 else f"${x:.2f}".replace(".00", "")
    return money(low) if low == high else f"{money(low)} to {money(high)}"


def insights(camps):
    """Comparisons across one park's campgrounds, computed from NPS numbers."""
    out = []
    camps = [c for c in camps if not closed(c)]
    counted = [c for c in camps if c["reservable"] is not None and c["firstCome"] is not None
               and not double_counted(c)]
    booked = sum(c["reservable"] for c in counted)
    walk_up = sum(c["firstCome"] for c in counted)
    if booked and walk_up:
        share = round(100 * walk_up / (booked + walk_up))
        best = max(counted, key=lambda c: c["firstCome"])
        out.append(f"No reservation? {walk_up:,} sites ({share}%) are first come, first served. "
                   f"{best['name']} has the most, with {best['firstCome']:,}.")
    elif len(counted) < len(camps) or not all(c["reservable"] or c["firstCome"] for c in counted):
        pass  # some campgrounds give no numbers, so "every" and "all" would be guesses
    elif walk_up:
        out.append(f"All {walk_up:,} listed sites are first come, first served, so arrive early.")
    elif booked:
        out.append("Every listed site is reservable and none are first come, first served, "
                   "so book before you travel.")

    if len(camps) > 1:
        sized = [c for c in camps if c["totalSites"]]
        if len(sized) > 1:
            big, small = (f(sized, key=lambda c: c["totalSites"]) for f in (max, min))
            if big["totalSites"] > small["totalSites"]:
                out.append(f"{small['name']} is the smallest campground ({small['totalSites']:,} "
                           f"sites) and {big['name']} the largest ({big['totalSites']:,}).")

    known = [c for c in camps if c["have"] or c["lack"]]
    for label, sentence in (("Showers", "Showers"), ("Drinking water", "Drinking water"),
                            ("Cell signal", "A cell signal")):
        yes = [c for c in known if any(h.split(" (")[0] == label for h in c["have"])]
        no = [c for c in known if any(h.split(" (")[0] == label for h in c["lack"])]
        if yes and no:
            names = ", ".join(c["name"] for c in yes[:3])
            more = f" and {len(yes) - 3} more" if len(yes) > 3 else ""
            out.append(f"{sentence} is listed at only {len(yes)} of {len(yes) + len(no)} "
                       f"campgrounds: {names}{more}.".replace("Showers is", "Showers are"))
        elif no and len(no) == len(camps):
            out.append(f"No campground here lists {label.lower() if label != 'Cell signal' else 'a cell signal'}.")

    hookups = [c for c in camps if c["hookups"]]
    lengths = [c for c in camps if c["rvMaxLength"]]
    if hookups:
        out.append("Electric hookups: " + ", ".join(
            f"{c['name']} ({c['hookups']:,})" for c in hookups[:4]) + ".")
    if lengths:
        longest = max(lengths, key=lambda c: c["rvMaxLength"])
        out.append(f"The longest RV limit listed is {longest['rvMaxLength']} feet, at {longest['name']}. "
                   "Check each campground's own limit.")
    return out
