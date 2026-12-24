"""The "Before you go" checklist: plain answers to what people ask before a trip.

Rule: only state what NPS data says. An amenity NPS doesn't list is "not listed",
never "no", because parks don't tag every tap and toilet.

Each item: {icon, label, answer, detail, level}; level is ok, warn or unknown.
"""
from camping import to_int

UNAVAILABLE = "Can't check right now"


def money(cost):
    return f"${cost:,.2f}".replace(".00", "")


def _cost(fee):
    try:
        return float(fee.get("cost"))
    except (TypeError, ValueError):
        return 0.0


def _item(icon, label, answer, detail="", level="ok"):
    return {"icon": icon, "label": label, "answer": answer, "detail": detail, "level": level}


def normalize_fees(raw):
    fees = raw.get("fees") or []
    heading = (raw.get("timedEntryHeading") or "").strip()
    heading = heading.replace("Reservations Reservation", "Reservations")  # NPS adds it twice
    return {
        "parkCode": raw.get("parkCode", ""),
        "free": bool(raw.get("isFeeFreePark")),
        "cashless": raw.get("cashless") or "",
        "passAccepted": bool(raw.get("isInteragencyPassAccepted")),
        "note": raw.get("entranceFeeDescription") or "",
        "entrance": [{"type": f["entranceFeeType"].removeprefix("Entrance - "), "cost": _cost(f)}
                     for f in fees if f.get("entranceFeeType", "").startswith("Entrance - ")],
        "nonresident": max((_cost(f) for f in fees if f.get("entranceFeeType") == "Nonresident"),
                           default=0.0),
        "parkingFee": bool(raw.get("isParkingFeePossible")),
        "parkingHeading": raw.get("paidParkingHeading") or "",
        "parkingNote": raw.get("paidParkingDescription") or "",
        "timedHeading": "" if heading.upper() == "N/A" else heading,
        "timedNote": raw.get("timedEntryDescription") or "",
        "timedPlaces": sorted({(f.get("timedEntryLocation") or "").strip() for f in fees
                               if f.get("entranceFeeType", "").startswith("Timed Entry")} - {""}),
        "timed": any(f.get("entranceFeeType", "").startswith("Timed Entry") for f in fees),
    }


def normalize_lot(raw):
    access = raw.get("accessibility") or {}
    return {
        "name": raw.get("name", ""),
        "parkCodes": [p.get("parkCode") for p in raw.get("relatedParks") or []],
        "description": raw.get("description") or "",
        "latitude": raw.get("latitude"), "longitude": raw.get("longitude"),
        "spaces": to_int(access.get("totalSpaces")) or 0,  # 0 means "not given"
        "accessible": to_int(access.get("numberofAdaSpaces")) or 0,
        "oversize": to_int(access.get("numberOfOversizeVehicleSpaces")) or 0,
    }


def _places(amenities, *prefixes):
    """Places with any amenity whose name starts with a prefix; None if not listed."""
    found, listed = [], False
    for amenity in amenities:
        if amenity["name"].startswith(prefixes):
            listed = True
            found.extend(p for p in amenity["places"] if p not in found)
    return found if listed else None


def _where(places, count=3):
    text = ", ".join(places[:count])
    return text + (f" and {len(places) - count} more" if len(places) > count else "")


def _listed(icon, label, places, missing, yes="Yes", advice=""):
    if places is None:
        return _item(icon, label, "Not listed", missing, "unknown")
    detail = f"At {_where(places)}." if places else ""
    return _item(icon, label, yes, " ".join(x for x in (detail, advice) if x))


def _entry(fees):
    label, icon = "Entrance fee", "🎟️"
    if fees is None:
        return _item(icon, label, UNAVAILABLE, "", "unknown")
    paid = {f["type"]: f["cost"] for f in fees["entrance"] if f["cost"] > 0}
    notes = []
    if fees["free"]:
        if not paid:
            return _item(icon, label, "Free", "Tours, camping or special areas can still cost extra.")
        return _item(icon, label, "Free, but some areas charge",
                     f"Up to {money(max(paid.values()))} in those areas.", "warn")
    if not paid:
        return _item(icon, label, "Check with the park", fees["note"], "unknown")
    if "Private Vehicle" in paid:
        answer = f"{money(paid['Private Vehicle'])} per car"
        if "Per Person" in paid:
            notes.append(f"{money(paid['Per Person'])} per person without a car.")
    elif "Per Person" in paid:
        answer = f"{money(paid['Per Person'])} per person"
    else:
        answer = f"From {money(min(paid.values()))}"
    if fees["nonresident"]:
        notes.append(f"A nonresident fee of {money(fees['nonresident'])} is also listed.")
    if fees["passAccepted"]:
        notes.append("America the Beautiful passes are accepted.")
    return _item(icon, label, answer, " ".join(notes), "warn")


def _parking(fees, amenities, lots):
    label, icon = "Parking", "🅿️"
    places = _places(amenities, "Parking - Auto") if amenities is not None else None
    exists = bool(lots) or places is not None
    details, level = [], "ok"
    if fees and fees["parkingFee"]:
        answer, level = "Can cost extra", "warn"
        details += [f"{x.rstrip('.')}." for x in (fees["parkingHeading"], fees["parkingNote"]) if x]
        if not details:
            details.append("Parking or transport to the site may have its own fee.")
    elif exists:
        answer = "Yes, no parking fee listed" if fees else "Yes"
        if fees and any(f["cost"] > 0 for f in fees["entrance"]) and not fees["free"]:
            details.append("You still pay the entrance fee.")
    elif amenities is None:
        return _item(icon, label, UNAVAILABLE, "", "unknown")
    else:
        return _item(icon, label, "Not listed", "Check the official park page for parking.", "unknown")
    spaces = sum(lot["spaces"] for lot in lots)
    if spaces:
        details.append(f"{len(lots)} lot{'' if len(lots) == 1 else 's'} listed, "
                       f"with at least {spaces:,} spaces.")
    elif places:
        details.append(f"At {_where(places)}.")
    if amenities is not None and _places(amenities, "Parking - Bus/RV") is not None:
        details.append("RV parking is listed too.")
    return _item(icon, label, answer, " ".join(details), level)


def _water(amenities):
    label, icon = "Drinking water", "🚰"
    places = _places(amenities, "Water - Drinking/Potable", "Water - Bottle-Filling")
    if places is None and _places(amenities, "Water - Non-Potable") is not None:
        return _item(icon, label, "Only untreated water listed",
                     "It is not safe to drink. Bring your own.", "warn")
    return _listed(icon, label, places, "Bring all the water you need.",
                   advice="Taps can be shut off in winter, so carry some anyway.")


def _reservations(fees):
    label, icon = "Reservations", "📅"
    if fees is None:
        return _item(icon, label, UNAVAILABLE, "", "unknown")
    if fees["timedHeading"] or fees["timed"]:
        detail = fees["timedHeading"] or ("For " + _where(fees["timedPlaces"]) + "."
                                          if fees["timedPlaces"] else "")
        return _item(icon, label, "May be needed", detail, "warn")
    return _item(icon, label, "No timed entry listed", "Tours, permits and campsites may still need booking.")


def checklist(fees, amenities, lots, campground_count):
    """fees and amenities are None when live NPS data can't be reached."""
    items = [_entry(fees), _parking(fees, amenities, lots), _reservations(fees)]
    if fees and (not fees["free"] or fees["parkingFee"]) and fees["cashless"]:
        how = {"Yes": ("Card only, no cash", "warn"), "No": ("Cash accepted", "ok")}.get(
            fees["cashless"], ("Depends where you pay", "warn"))
        items.append(_item("💳", "Paying", how[0], "", how[1]))
    if amenities is None:
        items.append(_item("🚰", "Water, toilets and food", UNAVAILABLE,
                           "Check the official park page before you go.", "unknown"))
    else:
        items += [
            _water(amenities),
            _listed("🚻", "Toilets", _places(amenities, "Restroom", "Toilet"),
                    "Check the official park page."),
            _listed("🍽️", "Food", _places(amenities, "Food/Drink", "Groceries"),
                    "Bring your own food."),
            _listed("📶", "Phone signal", _places(amenities, "Cellular Signal"),
                    "Download maps before you leave.", "In some places"),
            _listed("♿", "Wheelchair access", _places(amenities, "Wheelchair Accessible"),
                    "Contact the park to ask.", "In some places"),
            _listed("🐕", "Pets", _places(amenities, "Pets Allowed"),
                    "Check the park's pet rules first.", "Allowed in some places"),
            _listed("⛽", "Fuel", _places(amenities, "Fuel"), "Fill up before you arrive."),
        ]
        charging = _places(amenities, "Electric Car Charging")
        if charging is not None:
            items.append(_listed("🔌", "EV charging", charging, ""))
    items.append(_item("🏕️", "Camping", f"{campground_count} campground{'' if campground_count == 1 else 's'}")
                 if campground_count else
                 _item("🏕️", "Camping", "Not listed", "", "unknown"))
    return items
