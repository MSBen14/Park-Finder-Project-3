"""What you can do at a park: groups of activities, and specific hikes and
other things NPS describes, from its "things to do" pages."""
import re

# First match wins, so the order matters ("Water Skiing" is not a snow sport).
SKIP = ("camping", "shopping", "store", "gift", "food", "dining", "picnic", "compass", "geocaching",
        "volunteer", "citizen science")
GROUPS = (
    ("Hiking", "🥾", ("hiking",)),
    ("On the water", "🛶", ("paddl", "kayak", "canoe", "boat", "swim", "fishing", "snorkel", "scuba", "surf",
                            "sail", "raft", "tubing", "water skiing", "jet ski", "whitewater", "river")),
    ("Snow", "❄️", ("ski", "snow", "ice ", "sled")),
    ("Climbing and caves", "🧗", ("climb", "caving", "canyoneering", "mountaineering")),
    ("Biking", "🚲", ("biking",)),
    ("Wildlife", "🦌", ("wildlife", "bird")),
    ("Stargazing", "🌌", ("stargaz", "astronomy", "planetarium")),
    ("Scenic drives", "🚗", ("scenic driving", "auto", "driving")),
    ("Horse riding", "🐎", ("horse",)),
    ("Kids' programs", "🎒", ("junior ranger", "playground")),
    ("Tours and history", "🏛️", ("tour", "museum", "history", "demonstration", "film", "reenact",
                                  "interpretation", "arts", "craft", "music", "theater", "planet", "hands-on")),
)
ICONS = {name: icon for name, icon, _ in GROUPS} | {"More to do": "⭐"}


def group_of(name):
    lower = name.lower()
    if any(word in lower for word in SKIP):
        return None
    return next((group for group, _, words in GROUPS if any(w in lower for w in words)), None)


def _yes(value):
    return str(value).lower() == "true"


def _minutes(duration):
    """Shortest time given, for sorting; unknown durations go last."""
    match = re.match(r"\s*([\d.]+)", duration)
    if not match:
        return 10 ** 6
    scale = 1440 if "day" in duration.lower() else 60 if "hour" in duration.lower() else 1
    return float(match[1]) * scale


def _shorten(text, limit=200):
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0].rstrip(",.;:") + "…"


def normalize(raw):
    names = [a.get("name", "") for a in raw.get("activities") or []]
    seasons = [s for s in raw.get("season") or [] if s]
    tags = []
    if raw.get("duration"):
        tags.append(raw["duration"].lower())
    if 0 < len(seasons) < 4:
        tags.append(", ".join(seasons).capitalize() + " only")
    if _yes(raw.get("isReservationRequired")):
        tags.append("Reservation needed")
    if _yes(raw.get("doFeesApply")):
        tags.append("Fees apply")
    return {"title": (raw.get("title") or "").strip(), "url": raw.get("url") or "",
            "summary": _shorten(raw.get("shortDescription")), "tags": tags,
            "minutes": _minutes(raw.get("duration") or ""),
            "group": next((g for g in map(group_of, names) if g), "More to do")}


def overview(park_activities, things):
    """Groups offered at a park, each with its specific things to do (shortest first)."""
    offered = {g for g in map(group_of, park_activities) if g} | {t["group"] for t in things}
    return [{"name": name, "icon": icon,
             "things": sorted((t for t in things if t["group"] == name), key=lambda t: (t["minutes"], t["title"]))}
            for name, icon in ICONS.items() if name in offered]


def hiking_item(groups):
    """The "Can we hike?" line for the checklist."""
    hiking = next((g for g in groups if g["name"] == "Hiking"), None)
    item = {"icon": "🥾", "label": "Hiking", "answer": "Not listed", "detail": "", "level": "unknown"}
    if hiking:
        n = len(hiking["things"])
        item.update(answer="Yes", level="ok",
                    detail=f"{n} hike{'' if n == 1 else 's'} described on this page." if n else "")
    return item
