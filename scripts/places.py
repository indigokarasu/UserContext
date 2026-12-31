"""Places that mean something to the owner: the library, the gym, a clinic.

An importable library. The commands are under `world.py places`.

The registry is one private file, places.json, in the folder `world.py --dir`
names. It is the only file that holds coordinates, and no view, log, or
error prints them. They come in on stdin, never on a command line, because
other programs can read a command line. This repo ships no places at all:
`references/world.md` shows how to add one.

A place the agent has only noticed is a candidate. It stays `place_1` until
the owner names it. A deleted place leaves a mark so it is not learned again.
"""

from __future__ import annotations

import difflib
import json
import math
import re
from pathlib import Path

import usercontext as uc

KINDS = ("place", "meaning")
CATEGORIES = ("home", "second_home", "studio", "medical", "leisure", "social",
              "store", "transit", "other")
STATUSES = ("seeded_unlocated", "active", "candidate", "deleted")
RADIUS_M = {"meaning": 200.0, "place": 150.0}
MAX_RADIUS_M = 50_000.0
MAX_DWELL_MIN = 7 * 24 * 60.0
CLUSTER_M = 200.0          # one unnamed spot, seen twice
NAMING_VISITS = 3          # worth asking the owner for a name after this many
NAMING_DWELL_MIN = 120.0   # or this long
MEDICAL = "location_medical"   # what other files say instead of a clinic's name
# Words that already mean something in a location signal.
RESERVED = (uc.TOPICS | {MEDICAL, "location_away", "location_traveling",
                         "location_in_transit"}) - {"home"}


def _number(value, lo, hi) -> bool:
    return (not isinstance(value, bool) and isinstance(value, (int, float))
            and lo <= value <= hi)  # NaN is never in between


def check_text(text) -> str:
    """A name or an activity. Coordinates are not a name."""
    if not isinstance(text, str) or len(text) > 200 \
            or re.search(r"\d\.\d{2,}\D+\d+\.\d", text):
        raise uc.Refused("a name is up to 200 characters and has no coordinates")
    return text


def check_slug(slug, new=False) -> str:
    if not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9_]{1,64}", slug):
        raise uc.Refused("a place slug has lowercase letters, digits, and "
                         "underscores only")
    if new and slug in RESERVED:
        raise uc.Refused("that word has a meaning of its own; pick another slug")
    return slug


def point(raw) -> tuple[float, float]:
    """(lat, lon) from {"lat": .., "lon": ..}. The error never echoes them."""
    if not isinstance(raw, dict) or set(raw) != {"lat", "lon"} \
            or not _number(raw["lat"], -90, 90) \
            or not _number(raw["lon"], -180, 180):
        raise uc.Refused('coordinates go on stdin as {"lat": <number>, '
                         '"lon": <number>}')
    return float(raw["lat"]), float(raw["lon"])


def meters(a, b) -> float:
    lat1, lat2 = math.radians(a[0]), math.radians(b[0])
    h = (math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2)
         * math.sin(math.radians(b[1] - a[1]) / 2) ** 2)
    return 2 * 6_371_000.0 * math.asin(min(1.0, math.sqrt(h)))


def check(raw) -> list[dict]:
    """The places in a registry, or Refused. A registry that is half right is
    refused whole, since a skipped place could be the one that asks for quiet."""
    try:
        for p in raw["places"]:
            check_slug(p["slug"])
            center = p.get("center")
            if p["status"] not in STATUSES or p["kind"] not in KINDS \
                    or p["category"] not in CATEGORIES \
                    or not _number(p["radius_m"], 1, MAX_RADIUS_M) \
                    or not isinstance(p.get("implications", []), list) \
                    or not all(isinstance(t, str) for t in p.get("implications", [])) \
                    or not _number(p.get("visit_count", 0), 0, 1e9) \
                    or not _number(p.get("total_dwell_min", 0), 0, 1e9) \
                    or not (p.get("last_seen_ts") is None
                            or _number(p["last_seen_ts"], 0, 4102444800)):
                raise uc.Refused("")
            if center is not None:
                point({"lat": center["lat"], "lon": center["lon"]})
        slugs = [p["slug"] for p in raw["places"]]
        if len(set(slugs)) != len(slugs) or not isinstance(raw["places"], list):
            raise uc.Refused("")
        return raw["places"]
    except (KeyError, TypeError, AttributeError, uc.Refused):
        raise uc.Refused("the places file is damaged; restore it from a "
                         "backup or fix it by hand") from None


def load(path: Path) -> list[dict]:
    try:
        return check(json.loads(Path(path).read_text()))
    except FileNotFoundError:
        return []
    except (ValueError, OSError, RecursionError):
        return check(None)


def save(path: Path, places: list[dict]) -> None:
    uc.save_state(Path(path), {"places": check({"places": places})})


def find(places, slug) -> dict:
    for p in places:
        if p["slug"] == slug:
            return p
    raise uc.Refused("no place with that slug")


def public_slug(place) -> str:
    """The name as it may appear outside the registry."""
    return MEDICAL if place["category"] == "medical" else place["slug"]


def rules(place) -> list[str]:
    """What it asks for, in the words other programs know. The owner's own
    words for it stay in the registry."""
    return sorted(set(place.get("implications", [])) & uc.PLACE_IMPLICATIONS)


def naming_ready(place) -> bool:
    return place["status"] == "candidate" and (
        place.get("visit_count", 0) >= NAMING_VISITS
        or place.get("total_dwell_min", 0) >= NAMING_DWELL_MIN)


def view(place) -> dict:
    """Everything about a place except where it is."""
    return {**{k: v for k, v in place.items() if k != "center"},
            "naming_ready": naming_ready(place),
            "asks_for_quiet": bool(set(place.get("implications", []))
                                   & uc.HOLD_IMPLICATIONS),
            "located": place.get("center") is not None}


def new(slug, kind="place", category="other", name=None, people=(), activity="",
        implications=(), radius_m=None) -> dict:
    if kind not in KINDS:
        raise uc.Refused(f"kind is one of {', '.join(KINDS)}")
    if category not in CATEGORIES:
        raise uc.Refused(f"category is one of {', '.join(CATEGORIES)}")
    radius_m = RADIUS_M[kind] if radius_m is None else radius_m
    if not _number(radius_m, 1, MAX_RADIUS_M):
        raise uc.Refused("radius is 1 to 50000 meters")
    for word in set(implications) - uc.PLACE_IMPLICATIONS:
        if not re.fullmatch(r"[a-z][a-z_-]{0,39}", word):
            raise uc.Refused("implications are words like protect_time")
        meant = difflib.get_close_matches(word.replace("-", "_"),
                                          sorted(uc.PLACE_IMPLICATIONS), 1, 0.65)
        if meant:  # a typo here would quietly hold nothing
            raise uc.Refused(f"did you mean {meant[0]}?")
    return {"slug": check_slug(slug, new=True), "name": check_text(name or slug),
            "kind": kind, "category": category,
            "people": [check_text(p) for p in people],
            "activity": check_text(activity),
            "implications": list(implications), "radius_m": float(radius_m),
            "visit_count": 0, "total_dwell_min": 0.0, "source": "seeded",
            "confidence": 0.9, "status": "seeded_unlocated"}


def locate(place, at) -> None:
    if place["status"] == "deleted":
        raise uc.Refused("that place was deleted and stays deleted")
    place.update(center={"lat": at[0], "lon": at[1]}, status="active",
                 source="confirmed", confidence=1.0)


def _center(place):
    c = place.get("center")
    return (c["lat"], c["lon"]) if c else None


def resolve(places, at) -> dict | None:
    """The known place around a point. One with meaning wins over a plain one,
    then the nearest."""
    hits = [(p["kind"] != "meaning", meters(at, _center(p)), i)
            for i, p in enumerate(places)
            if p["status"] == "active" and _center(p)
            and meters(at, _center(p)) <= p["radius_m"]]
    return places[min(hits)[2]] if hits else None


def observe(places, at, dwell_min, now) -> dict | None:
    """Record a visit. An unknown spot becomes a candidate. None when the spot
    belongs to a place the owner deleted."""
    if not _number(dwell_min, 0, MAX_DWELL_MIN):
        raise uc.Refused("dwell is 0 to 10080 minutes")
    place = resolve(places, at)
    if place is None:
        if any(p["status"] == "deleted" and _center(p)
               and meters(at, _center(p)) <= max(p["radius_m"], CLUSTER_M)
               for p in places):
            return None
        near = [(meters(at, _center(p)), i) for i, p in enumerate(places)
                if p["status"] == "candidate" and _center(p)]
        if near and min(near)[0] <= CLUSTER_M:
            place = places[min(near)[1]]
        else:
            used = [int(p["slug"][6:]) for p in places
                    if re.fullmatch(r"place_\d+", p["slug"])]
            place = new(f"place_{max(used, default=0) + 1}")
            place.update(center={"lat": at[0], "lon": at[1]},
                         status="candidate", source="observed", confidence=0.3)
            places.append(place)
    place["visit_count"] = place.get("visit_count", 0) + 1
    place["total_dwell_min"] = place.get("total_dwell_min", 0.0) + dwell_min
    place["last_seen_ts"] = now
    return place
