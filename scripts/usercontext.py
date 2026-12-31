#!/usr/bin/env python3
"""UserContext as functional code: state, forecast, and gates.

A skill is prose an agent must remember to read. This module is the
part that should not depend on memory: structured Week, Day, and Now
state, a deterministic mood and mindset forecast, and gates enforced
in code. The agent keeps only classification judgment. It reads its
sources, emits derived signals, and this code validates, aggregates,
decays, abstains, and decides posture.

Privacy by construction: inputs are derived categories only. Unknown
fields, content fields, names, coordinates, and health fields refuse
the whole batch. State and logs hold categories, counts, and reason
tokens, never message text, subjects, addresses, or coordinates.

No dependencies beyond the standard library. `daily.py` is the everyday way
in; it calls this module and keeps the calendar and the printed block.

CLI:
  usercontext.py --state context_state.json update --signals-file s.json [--replace]
  usercontext.py --state context_state.json show [--depth week|day|now]
  usercontext.py --state context_state.json narrate
  usercontext.py --state context_state.json now --snapshot-file n.json
  usercontext.py --state context_state.json gate --kind proactive|reply
  usercontext.py --state context_state.json state set|correct|close SLUG
  usercontext.py --state context_state.json summary
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

SCHEMA_VERSION = 1

# --- Allowlists. Anything outside these refuses the batch. ---

SIGNAL_FIELDS = {
    "id", "ts", "kind", "channel", "topic", "mood", "strength",
    "confidence", "engaged", "affective", "outcome", "matter",
}
SIGNAL_KINDS = {"interaction", "outcome", "schedule", "location", "standing"}
# Schedule and location are context. They size a dimension raised by
# tone or outcome; they never create one alone.
CONTEXT_KINDS = {"schedule", "location"}
CHANNELS = {
    "conversation", "messages", "email", "calls", "voicemail",
    "calendar", "location", "tracked", "memory", "other",
}
TOPICS = {
    "work", "money", "family", "friends", "health_admin", "travel",
    "home", "creative", "logistics", "other",
}
MOODS = {
    "tense", "frustrated", "sad", "grieving", "anxious", "tired",
    "calm", "relieved", "connected", "curious", "energized", "proud",
}
POSITIVE = {"calm", "relieved", "connected", "curious", "energized", "proud"}
NEGATIVE = {"tense", "frustrated", "sad", "grieving", "anxious", "tired"}
# Everyday words an agent reaches for, mapped onto the list above.
MOOD_ALIASES = {
    "dejected": "sad", "defeated": "sad", "disappointed": "sad",
    "down": "sad", "lonely": "sad", "hurt": "sad",
    "worried": "anxious", "nervous": "anxious", "scared": "anxious",
    "stressed": "tense", "overwhelmed": "tense", "impatient": "frustrated",
    "angry": "frustrated", "annoyed": "frustrated", "exhausted": "tired",
    "burned_out": "tired", "excited": "energized", "optimistic": "energized",
    "anticipatory": "energized", "determined": "energized",
    "playful": "energized", "happy": "energized", "focused": "curious",
    "engaged": "curious", "creative": "curious", "relaxed": "calm",
    "content": "calm", "grateful": "connected", "loved": "connected",
    "comforted": "connected", "grief": "grieving",
}
# What landed, and the mood it is weak evidence for. The agent names the
# event; the code picks the mood, so two runs cannot disagree about it.
OUTCOME_MOODS = {
    "good_news": "energized", "offer": "energized",
    "advanced_stage": "energized", "opportunity": "curious",
    "recognition": "proud", "completion": "proud",
    "friend_reached_out": "connected", "invitation": "connected",
    "support_received": "connected", "problem_resolved": "relieved",
    "approval": "relieved", "bad_news": "sad", "rejection": "sad",
    "serious_bad_news": "sad", "loss": "grieving",
    "setback": "frustrated", "cancellation": "frustrated",
    "delay": "frustrated", "conflict": "frustrated",
    "deadline_missed": "frustrated", "deadline_pressure": "tense",
    "unexpected_bill": "anxious", "uncertain_result": "anxious",
}

STATE_FIELDS = {
    "slug", "source", "since", "confirmed", "status",
    "register_effects", "closes_when",
}
# Fixed vocabularies, not free slugs. A free slug can carry a diagnosis, a
# name, or an address with underscores in it, and state slugs are printed
# into prompts. Add a category here rather than widening the check.
STATE_SLUGS = {
    "job_search", "job_change", "money_stress", "home_move", "home_project",
    "extended_travel", "caregiving", "family_change", "relationship_change",
    "bereavement", "big_deadline", "creative_project", "event_planning",
    "low_capacity",
}
STATE_STATUSES = {"active", "closed"}
CLOSE_CONDITIONS = {
    "owner_says", "date_passed", "project_done", "offer_accepted",
    "moved_in", "returned_home", "paid_off",
}
UNLISTED = "unlisted"      # printed in place of a slug stored before this list
PLACE_CATEGORIES = {
    "home", "second_home", "friends_home", "work", "hotel", "airport",
    "in_transit", "restaurant", "shop", "gym", "venue", "outdoors",
    "appointment", "other",
}
STATE_SOURCES = {"owner_said", "landed_change"}
REGISTER_EFFECTS = {
    "name_wins_specifically", "cost_up_front", "no_spending_pitches",
    "company_over_logistics", "specific_recognition", "brevity",
    "fewer_asks", "play_back", "presence_only", "warmth",
}

SNAPSHOT_FIELDS = {
    "place_category", "place_implications", "event_ownership",
    "event_relation", "vehicle_key", "driving", "driving_age_s",
    "destination_set", "minutes_to_arrival_bucket", "at_destination",
    "phone_moving_driving_speed", "location_age_s", "vehicle_field_age_s",
    "asked_about_vehicle", "correction_in_progress", "serious_bad_news",
}
# Facts about the moment that switch play and warmth off and hold proactive
# outreach. Set or cleared by `now`, kept in state, expired by age.
MOMENT_FLAGS_MAX_AGE_H = {
    "serious_bad_news": 18.0,
    "correction_in_progress": 1.0,
}
PLACE_IMPLICATIONS = {
    "protect_time", "do_not_interrupt", "with_friends", "errand_mode",
    "low_initiative", "low_interrupt",
}
HOLD_IMPLICATIONS = {
    "do_not_interrupt", "protect_time", "low_initiative", "low_interrupt",
}

GUIDANCE_TOKENS = REGISTER_EFFECTS | {
    "name_the_win", "quiet", "ordinary_register",
}

# --- Forecast constants. ---

WINDOW_H = 36.0            # signals older than this do not aggregate
WEEK_WINDOW_H = 24.0 * 7
# A morning run must still see yesterday morning. At 12 hours, a clear signal
# was gone after 12.5 hours, so a 07:00 run knew nothing from before 18:30.
SIGNAL_HALF_LIFE_H = 24.0
SUPERSEDED = 0.5           # weight left when a later signal turned the matter
WEEK_HALF_LIFE_H = 72.0    # the week view must outlast a day or two
DAY_AHEAD_H = 48.0
POSTURE_HALF_LIFE_H = 6.0
POSTURE_MAX_AGE_H = 18.0   # stale posture shapes nothing
CONFIDENCE_FLOOR = 0.35    # below this a dimension does not exist
SINGLE_CAP = 0.50
NO_INTERACTION_CAP = 0.60
WORLD_CAP = 0.70
STATE_MODIFIER_CAP = 0.08  # underlying states interpret, never create
FUTURE_SKEW_S = 300.0

MINDSET_AXES = (
    "energy", "focus", "social_appetite", "stress_load",
    "initiative_tolerance", "warmth_need",
)

# Deterministic mood to mindset table. Deltas from a 0.5 baseline,
# scaled by dimension confidence.
MOOD_AXES = {
    "tense":      {"stress_load": 0.35, "focus": -0.10, "initiative_tolerance": -0.25},
    "frustrated": {"stress_load": 0.30, "energy": 0.10, "initiative_tolerance": -0.20},
    "sad":        {"energy": -0.25, "social_appetite": -0.10, "warmth_need": 0.30},
    "grieving":   {"energy": -0.35, "initiative_tolerance": -0.45, "warmth_need": 0.35},
    "anxious":    {"stress_load": 0.35, "focus": -0.20, "initiative_tolerance": -0.15},
    "tired":      {"energy": -0.35, "focus": -0.20, "initiative_tolerance": -0.20},
    "calm":       {"stress_load": -0.25, "focus": 0.15, "initiative_tolerance": 0.10},
    "relieved":   {"stress_load": -0.30, "energy": 0.10, "initiative_tolerance": 0.10},
    "connected":  {"social_appetite": 0.30, "warmth_need": -0.15, "energy": 0.10},
    "curious":    {"focus": 0.25, "energy": 0.15, "initiative_tolerance": 0.20},
    "energized":  {"energy": 0.35, "initiative_tolerance": 0.25},
    "proud":      {"energy": 0.20, "focus": 0.10, "warmth_need": 0.10},
}


class Refused(Exception):
    """Input refused whole. Nothing was written."""


def _is_slug(value) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= 64
        and all(c.islower() or c.isdigit() or c == "_" for c in value)
    )


def _is_matter(value) -> bool:
    """An opaque token that ties signals about one thing together. It must
    not be able to carry a word, so only m plus eight hex digits passes."""
    return (isinstance(value, str) and len(value) == 9 and value[0] == "m"
            and all(c in "0123456789abcdef" for c in value[1:]))


def _flag(sig, field, i, default):
    value = sig.get(field, default)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise Refused(f"signal {i} {field} must be true or false")
    return value


def _num(value, lo, hi, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Refused(f"{field} must be a number")
    if not (lo <= float(value) <= hi):
        raise Refused(f"{field} out of range")
    return float(value)


def validate_signals(raw) -> list[dict]:
    """Validate a signal batch. Any violation refuses the whole batch."""
    if isinstance(raw, dict):
        raw = raw.get("signals")
    if not isinstance(raw, list):
        raise Refused("signals must be a list")
    out = []
    for i, sig in enumerate(raw):
        if not isinstance(sig, dict):
            raise Refused(f"signal {i} must be an object")
        unknown = set(sig) - SIGNAL_FIELDS
        if unknown:
            raise Refused(f"signal {i} unknown fields: {sorted(unknown)}")
        kind = sig.get("kind")
        if kind not in SIGNAL_KINDS:
            raise Refused(f"signal {i} kind not allowed")
        channel = sig.get("channel", "other")
        if channel not in CHANNELS:
            raise Refused(f"signal {i} channel not allowed")
        topic = sig.get("topic", "other")
        if topic not in TOPICS:
            raise Refused(f"signal {i} topic not allowed")
        mood = sig.get("mood")
        outcome = sig.get("outcome")
        if outcome is not None:
            if kind != "outcome" or outcome not in OUTCOME_MOODS:
                raise Refused(f"signal {i} outcome not allowed")
            mood = mood or OUTCOME_MOODS[outcome]
        if isinstance(mood, str):
            mood = MOOD_ALIASES.get(mood, mood)
        if mood is not None and mood not in MOODS:
            raise Refused(f"signal {i} mood not allowed")
        if kind in CONTEXT_KINDS and mood is not None:
            # Calendar and location never carry a mood. A busy day is
            # schedule, not feelings.
            raise Refused(f"signal {i} context kind cannot carry mood")
        sid = sig.get("id")
        if sid is not None and not _is_slug(str(sid)):
            raise Refused(f"signal {i} id must be a slug or hash token")
        matter = sig.get("matter")
        if matter is not None and not _is_matter(matter):
            raise Refused(f"signal {i} matter must be m plus 8 hex digits")
        out.append({
            "id": sid,
            "ts": _num(sig.get("ts"), 0, 4102444800, f"signal {i} ts"),
            "kind": kind,
            "channel": channel,
            "topic": topic,
            "mood": mood,
            "strength": _num(sig.get("strength", 0.7), 0, 1, f"signal {i} strength"),
            "confidence": _num(sig.get("confidence", 1.0), 0, 1, f"signal {i} confidence"),
            # True seen, False not seen yet, None not known.
            "engaged": _flag(sig, "engaged", i, None),
            "affective": _flag(sig, "affective", i, False),
            "outcome": outcome,
            "matter": matter,
        })
    return out


def _signal_key(sig: dict) -> str:
    """The id, or a stable stand-in made of the derived fields."""
    if sig["id"] is not None:
        return str(sig["id"])
    return "|".join(str(sig[f]) for f in
                    ("ts", "kind", "channel", "topic", "mood", "matter"))


def merge_signals(old: list[dict], new: list[dict], now: float) -> list[dict]:
    """Add a batch to what is remembered. The same id is replaced, anything
    past the week is dropped, and a batch that carries schedule or location
    replaces the remembered ones, since a cancelled event sends no signal."""
    fresh_context = {s["kind"] for s in new} & CONTEXT_KINDS
    kept = {_signal_key(s): s for s in old if s["kind"] not in fresh_context}
    kept.update({_signal_key(s): s for s in new})
    floor = now - WEEK_WINDOW_H * 3600
    return sorted((s for s in kept.values() if s["ts"] >= floor),
                  key=lambda s: s["ts"])


def validate_state_record(raw) -> dict:
    if not isinstance(raw, dict):
        raise Refused("state record must be an object")
    unknown = set(raw) - STATE_FIELDS
    if unknown:
        raise Refused(f"state unknown fields: {sorted(unknown)}")
    if raw.get("slug") not in STATE_SLUGS:
        raise Refused(f"state slug must be one of {sorted(STATE_SLUGS)}")
    if raw.get("status", "active") not in STATE_STATUSES:
        raise Refused("status must be active or closed")
    if raw.get("source") not in STATE_SOURCES:
        raise Refused(
            "underlying states join only from the owner's words "
            "or a landed life change")
    effects = raw.get("register_effects", [])
    if not isinstance(effects, list) or not set(effects) <= REGISTER_EFFECTS:
        raise Refused("register_effects must be allowlisted tokens")
    for field in ("since", "confirmed"):
        value = raw.get(field)
        if value is None:
            continue
        try:
            valid = date.fromisoformat(value).isoformat() == value
        except (TypeError, ValueError):
            valid = False
        if not valid:
            raise Refused(f"{field} must be YYYY-MM-DD")
    closes = raw.get("closes_when")
    if closes is not None and closes not in CLOSE_CONDITIONS:
        raise Refused(f"closes_when must be one of {sorted(CLOSE_CONDITIONS)}")
    return {
        "slug": raw["slug"],
        "source": raw["source"],
        "since": raw.get("since"),
        "confirmed": raw.get("confirmed"),
        "status": raw.get("status", "active"),
        "register_effects": sorted(set(effects)),
        "closes_when": closes,
    }


def validate_snapshot(raw) -> dict:
    if not isinstance(raw, dict):
        raise Refused("snapshot must be an object")
    unknown = set(raw) - SNAPSHOT_FIELDS
    if unknown:
        raise Refused(f"snapshot unknown fields: {sorted(unknown)}")
    implications = raw.get("place_implications", [])
    if not isinstance(implications, list) or not set(implications) <= PLACE_IMPLICATIONS:
        raise Refused("place_implications must be allowlisted tokens")
    enums = {
        "event_ownership": {"owner", "other", "shared", "none"},
        "event_relation": {"at_event", "near_event", "far_from_event",
                           "no_event", "unknown"},
        "vehicle_key": {"strong", "weak", "absent", "unknown"},
        "driving": {"yes", "no", "unknown"},
        "minutes_to_arrival_bucket": {"lt15", "15_45", "45_120", "gt120", "none"},
    }
    for field, allowed in enums.items():
        if raw.get(field) is not None and raw[field] not in allowed:
            raise Refused(f"{field} not allowed")
    place = raw.get("place_category")
    if place is not None and place not in PLACE_CATEGORIES:
        raise Refused(f"place_category must be one of {sorted(PLACE_CATEGORIES)}")
    for flag in (*MOMENT_FLAGS_MAX_AGE_H, "destination_set",
                 "at_destination", "phone_moving_driving_speed",
                 "asked_about_vehicle"):
        if raw.get(flag) is not None and not isinstance(raw[flag], bool):
            raise Refused(f"{flag} must be true or false")
    for age in ("driving_age_s", "location_age_s", "vehicle_field_age_s"):
        if raw.get(age) is not None:
            _num(raw[age], 0, 4102444800, age)
    return dict(raw)


def is_heavy(sig: dict) -> bool:
    """Grief, or news as serious as that."""
    return sig["mood"] == "grieving" or sig["outcome"] == "serious_bad_news"


def turns(mood: str, heavy: bool) -> set[str]:
    """The moods that speak against this one. Support arrives because of a
    loss, so kindness never counts against grief or serious news, and nothing
    turns grief around in a day. Good news about the same thing does turn
    serious news."""
    if mood == "grieving":
        return set()
    if mood in POSITIVE:
        return NEGATIVE
    return POSITIVE - {"connected"} if heavy else POSITIVE


def aggregate(signals: list[dict], now: float, window_h: float = WINDOW_H,
              half_life_h: float = SIGNAL_HALF_LIFE_H):
    """Aggregate signals into mood dimensions.

    Recency decay, dedup by id, noisy-or per mood, topic, and matter,
    positive/negative conflict penalty on one matter, confidence caps.
    News the owner has not seen moves nothing. A later signal that turns a
    matter around takes half the weight off the earlier ones.
    Returns (dimensions, skipped_count). Each dimension:
    {mood, topic, matter, confidence, sources, kinds}.
    """
    def turned(sig):
        opposite = turns(sig["mood"], is_heavy(sig))
        return any(
            s["mood"] in opposite and s["topic"] == sig["topic"]
            and s["matter"] == sig["matter"]
            and sig["ts"] < s["ts"] <= now + FUTURE_SKEW_S
            and not (s["kind"] == "outcome" and s["engaged"] is False)
            for s in signals)

    seen = set()
    groups: dict[tuple, dict] = {}
    skipped = 0
    has_interaction = False
    for sig in signals:
        age_h = (now - sig["ts"]) / 3600.0
        if age_h < 0 and sig["kind"] in CONTEXT_KINDS:
            continue  # upcoming schedule: counted by rollup_ahead
        if sig["ts"] > now + FUTURE_SKEW_S or age_h > window_h:
            skipped += 1
            continue
        if sig["id"] is not None:
            if sig["id"] in seen:
                skipped += 1
                continue
            seen.add(sig["id"])
        if sig["kind"] in CONTEXT_KINDS or sig["mood"] is None:
            continue  # context sizes, never creates
        if sig["channel"] == "email" and not sig["affective"] \
                and sig["outcome"] is None:
            skipped += 1  # transactional mail is not evidence
            continue
        if sig["kind"] == "outcome" and sig["engaged"] is False:
            skipped += 1  # nobody feels news they have not seen
            continue
        if sig["kind"] == "interaction":
            has_interaction = True
        weight = (
            sig["strength"] * sig["confidence"]
            * 0.5 ** (max(age_h, 0.0) / half_life_h)
        )
        if turned(sig):
            weight *= SUPERSEDED
        key = (sig["mood"], sig["topic"], sig["matter"])
        group = groups.setdefault(
            key, {"weights": [], "sources": set(), "kinds": set(), "last": 0.0,
                  "heavy": False})
        group["heavy"] |= is_heavy(sig)
        group["last"] = max(group["last"], sig["ts"])
        group["weights"].append(weight)
        group["kinds"].add(sig["kind"])
        group["sources"].add(sig["channel"])

    dimensions = []
    for (mood, topic, matter), group in groups.items():
        # Noisy-or: independent signals reinforce with diminishing returns.
        miss = 1.0
        for w in group["weights"]:
            miss *= 1.0 - min(w, 0.95)
        conf = 1.0 - miss
        if len(group["weights"]) == 1:
            conf = min(conf, SINGLE_CAP)
        dimensions.append({
            "mood": mood, "topic": topic, "matter": matter,
            "confidence": conf, "sources": sorted(group["sources"]),
            "kinds": sorted(group["kinds"]), "heavy": group["heavy"],
        })

    # Conflict: positive and negative on one matter penalize each other,
    # both from the strengths before any penalty, so order cannot matter.
    # Different matters may honestly coexist.
    # When one side came last, only the side it turned pays.
    before = [dict(d) for d in dimensions]
    for dim in dimensions:
        opposite = turns(dim["mood"], dim["heavy"])
        conflict = max(
            (d["confidence"] for d in before
             if (d["topic"], d["matter"]) == (dim["topic"], dim["matter"])
             and d["mood"] in opposite),
            default=0.0,
        )
        last = groups[dim["mood"], dim["topic"], dim["matter"]]["last"]
        others = max((groups[d["mood"], d["topic"], d["matter"]]["last"]
                      for d in before
                      if (d["topic"], d["matter"]) == (dim["topic"], dim["matter"])
                      and d["mood"] in opposite), default=last)
        if conflict and last <= others:
            dim["confidence"] *= 1.0 - 0.5 * conflict
        dim["overtaken"] = dim["matter"] is not None and last < others

    cap = WORLD_CAP if has_interaction else NO_INTERACTION_CAP
    dimensions = [
        {**d, "confidence": round(min(d["confidence"], cap), 3)}
        for d in dimensions
    ]
    dimensions = [d for d in dimensions if d["confidence"] >= CONFIDENCE_FLOOR]
    # Within a named matter the newest side is how things stand.
    standing = {(d["topic"], d["matter"]) for d in dimensions if not d["overtaken"]}
    dimensions = [
        d for d in dimensions
        if not (d["overtaken"] and (d["topic"], d["matter"]) in standing)]
    # Good news elsewhere cannot crowd out grief.
    dimensions.sort(key=lambda d: (not d["heavy"], -d["confidence"]))
    return [{k: v for k, v in d.items() if k not in ("overtaken", "heavy")}
            for d in dimensions[:3]], skipped


def forecast(dimensions: list[dict], states: list[dict],
             serious_bad_news: bool = False,
             correction_in_progress: bool = False) -> dict:
    """Deterministic mindset forecast from dimensions and states.

    Abstains on thin signal. Underlying states add capped register
    guidance only; with no dimensions there is no forecast, however
    many states are active. Warmth and play guidance are hard off
    during grief, serious bad news, and corrections.
    """
    active = [s for s in states if s.get("status") == "active"]
    if not dimensions:
        return {
            "abstained": True, "axes": {}, "guidance": ["ordinary_register"],
            "confidence": 0.0,
            "active_states": printable_slugs(s["slug"] for s in active),
        }
    axes = {axis: 0.5 for axis in MINDSET_AXES}
    for dim in dimensions:
        for axis, delta in MOOD_AXES.get(dim["mood"], {}).items():
            axes[axis] += delta * dim["confidence"]
    axes = {a: round(min(max(v, 0.0), 1.0), 3) for a, v in axes.items()}
    confidence = round(max(d["confidence"] for d in dimensions), 3)

    guidance = set()
    moods = {d["mood"] for d in dimensions}
    if "proud" in moods:
        guidance.add("name_the_win")
    if axes["stress_load"] >= 0.65:
        guidance.update({"brevity", "fewer_asks"})
    if axes["warmth_need"] >= 0.65:
        guidance.add("company_over_logistics")
    if axes["initiative_tolerance"] <= 0.30:
        guidance.add("presence_only")
    # Dimensions come strongest first. One nice lunch in a bad week is no
    # invitation to joke.
    if moods & {"connected", "curious", "energized"} \
            and dimensions[0]["mood"] in POSITIVE:
        guidance.add("play_back")
    for state in active:
        guidance.update(state.get("register_effects", []))
    if moods & {"grieving"} or serious_bad_news or correction_in_progress:
        guidance -= {"play_back", "warmth"}
        guidance.add("presence_only")
    guidance &= GUIDANCE_TOKENS
    return {
        "abstained": False, "axes": axes, "guidance": sorted(guidance),
        "confidence": confidence,
        "active_states": printable_slugs(s["slug"] for s in active),
    }


def rollup(signals: list[dict], now: float, window_h: float) -> dict:
    """Happened counts by outcome kind inside a window. Derived only."""
    counts: dict[str, int] = {}
    seen = set()
    for sig in signals:
        age_h = (now - sig["ts"]) / 3600.0
        if age_h < 0 or age_h > window_h:
            continue
        if sig["id"] is not None:
            if sig["id"] in seen:
                continue
            seen.add(sig["id"])
        key = sig["kind"] if sig["mood"] is None else f"{sig['kind']}:{sig['mood']}"
        counts[key] = counts.get(key, 0) + 1
    return counts


def rollup_ahead(signals: list[dict], now: float, window_h: float) -> dict:
    """Upcoming schedule and location counts by topic inside a window.

    Only context kinds can lie ahead. A tone or an outcome dated in the
    future has not happened, so it is not counted.
    """
    counts: dict[str, int] = {}
    seen = set()
    for sig in signals:
        ahead_h = (sig["ts"] - now) / 3600.0
        if sig["kind"] not in CONTEXT_KINDS or not 0 < ahead_h <= window_h:
            continue
        if sig["id"] is not None:
            if sig["id"] in seen:
                continue
            seen.add(sig["id"])
        key = f"{sig['kind']}:{sig['topic']}"
        counts[key] = counts.get(key, 0) + 1
    return counts


def set_moment_flags(state: dict, snapshot: dict, now: float) -> bool:
    """Store the moment flags a snapshot carries. True sets, False clears,
    absent leaves as is. Returns whether the state changed."""
    present = [f for f in MOMENT_FLAGS_MAX_AGE_H if f in snapshot]
    if not present:
        return False
    flags = dict(state.get("moment_flags", {}))
    for flag in present:
        if snapshot[flag]:
            flags[flag] = now
        else:
            flags.pop(flag, None)
    state["moment_flags"] = flags
    return True


def live_moment_flags(state: dict, now: float) -> list[str]:
    return sorted(
        flag for flag, set_at in state.get("moment_flags", {}).items()
        if flag in MOMENT_FLAGS_MAX_AGE_H
        and (now - set_at) / 3600.0 <= MOMENT_FLAGS_MAX_AGE_H[flag])


def standing_effects(states: list[dict]) -> set[str]:
    """How the owner asked to be treated while a state lasts. This holds on a
    quiet day too: it rests on their own words, not on a mood. Presence-only
    still needs a same-day signal, or one old remark would mute the agent."""
    return {e for s in states if s.get("status") == "active"
            for e in s.get("register_effects", [])} - {"presence_only"}


def effective_guidance(state: dict, now: float) -> list[str]:
    """Guidance to act on now. Every reader goes through here, so a live
    moment flag wins over the stored forecast, a stale one, or none."""
    fc = state.get("forecast", {})
    if fc.get("abstained", True) or decayed_confidence(state, now) == 0.0:
        guidance = standing_effects(state.get("underlying_states", [])) \
            & GUIDANCE_TOKENS or {"ordinary_register"}
    else:
        guidance = set(fc.get("guidance", []))
    if live_moment_flags(state, now):
        guidance -= {"play_back", "warmth", "ordinary_register"}
        guidance.add("presence_only")
    return sorted(guidance)


def printable_slugs(slugs) -> list[str]:
    """State files written before the fixed list may hold free slugs."""
    return [s if s in STATE_SLUGS else UNLISTED for s in slugs]


def now_gates(snapshot: dict) -> dict:
    """Now-layer gates. Returns what may be read and claimed, with reasons.

    Unknown never counts as absent. A gate skip is a decision based
    on a signal that ran, never a silent omission.
    """
    snap = validate_snapshot(snapshot)
    reasons = []
    key = snap.get("vehicle_key", "unknown")
    vehicle_allowed = True
    if key == "absent" and not snap.get("asked_about_vehicle") \
            and not snap.get("phone_moving_driving_speed"):
        vehicle_allowed = False
        reasons.append("vehicle_key_absent_skip_vehicle")
    if key == "unknown":
        reasons.append("vehicle_key_unknown_not_absent")

    location_age = snap.get("location_age_s")
    place_claim_allowed = location_age is not None and location_age <= 900
    if not place_claim_allowed:
        reasons.append("location_stale_no_place_claim")

    ownership = snap.get("event_ownership", "none")
    relation = snap.get("event_relation", "unknown")
    activity_attribution = "none"
    if ownership in ("owner", "shared") and relation in ("at_event", "near_event"):
        activity_attribution = "owner_event"
    elif ownership == "other" and relation in ("at_event", "near_event"):
        activity_attribution = "waiting_or_driving"
        reasons.append("other_person_event_not_owner_activity")
    elif relation == "far_from_event":
        reasons.append("far_from_event_not_current")

    field_age = snap.get("vehicle_field_age_s")
    driving_now = bool(
        vehicle_allowed and snap.get("driving") == "yes"
        and field_age is not None and field_age <= 600
    )
    if snap.get("driving") == "yes" and not driving_now:
        reasons.append("driving_field_stale_or_gated")
    destination_trusted = bool(
        vehicle_allowed and snap.get("destination_set")
        and field_age is not None and field_age <= 1800
    )
    leave_by_allowed = not snap.get("at_destination", False)
    if not leave_by_allowed:
        reasons.append("at_destination_no_leave_by")
    return {
        "vehicle_read_allowed": vehicle_allowed,
        "place_claim_allowed": place_claim_allowed,
        "activity_attribution": activity_attribution,
        "driving_now": driving_now,
        "destination_trusted": destination_trusted,
        "calendar_destination_suppressed": destination_trusted,
        "leave_by_allowed": leave_by_allowed,
        "reasons": reasons,
    }


def proactive_gate(state: dict, now: float,
                   place_implications=()) -> dict:
    """Hold or allow proactive outreach. Replies never call this."""
    reasons = live_moment_flags(state, now)
    fc = state.get("forecast", {})
    if not isinstance(fc, dict):
        raise Refused("the forecast is not readable")
    age_h = (now - state.get("computed_at", 0)) / 3600.0
    fresh = age_h <= POSTURE_MAX_AGE_H
    if fresh and not fc.get("abstained", True):
        axes = fc.get("axes", {})
        if "presence_only" in fc.get("guidance", []):
            reasons.append("presence_only")
        if axes.get("initiative_tolerance", 1.0) < 0.35:
            reasons.append("low_initiative_tolerance")
        if axes.get("stress_load", 0.0) >= 0.75 \
                and axes.get("initiative_tolerance", 1.0) < 0.45:
            reasons.append("high_stress_low_tolerance")
    for implication in place_implications:
        if implication in HOLD_IMPLICATIONS:
            reasons.append(f"place_{implication}")
    return {
        "decision": "hold" if reasons else "allow",
        "reasons": sorted(set(reasons)),
        "forecast_age_h": round(age_h, 2),
        "forecast_fresh": fresh,
    }


def decayed_confidence(state: dict, now: float) -> float:
    fc = state.get("forecast", {})
    if fc.get("abstained", True):
        return 0.0
    age_h = max((now - state.get("computed_at", now)) / 3600.0, 0.0)
    if age_h > POSTURE_MAX_AGE_H:
        return 0.0
    return round(fc.get("confidence", 0.0) * 0.5 ** (age_h / POSTURE_HALF_LIFE_H), 3)


def build_state(signals, states, now) -> dict:
    day_dims, skipped = aggregate(signals, now, WINDOW_H)
    week_dims, _ = aggregate(signals, now, WEEK_WINDOW_H, WEEK_HALF_LIFE_H)
    return {
        "schema": SCHEMA_VERSION,
        "computed_at": now,
        "expires_at": now + POSTURE_MAX_AGE_H * 3600,
        "signals": signals,
        "underlying_states": states,
        "week": {
            "happened": rollup(signals, now, WEEK_WINDOW_H),
            "ahead": rollup_ahead(signals, now, WEEK_WINDOW_H),
            "dimensions": week_dims,
            "forecast": forecast(week_dims, states),
        },
        "day": {
            "happened": rollup(signals, now, 48),
            "ahead": rollup_ahead(signals, now, DAY_AHEAD_H),
            "dimensions": day_dims,
        },
        "forecast": forecast(day_dims, states),
        "skipped": skipped,
    }


def narrate_line(state: dict, now: float) -> str:
    """One compact line for an agent prompt. Tokens only, no mood label
    narrated as fact about the person, no contents, no coordinates."""
    conf = decayed_confidence(state, now)
    fc = state.get("forecast", {})
    age_h = round(max((now - state.get("computed_at", now)) / 3600.0, 0.0), 1)
    states = ",".join(printable_slugs(fc.get("active_states", []))) or "none"
    guide = ",".join(effective_guidance(state, now)) or "ordinary_register"
    if conf == 0.0 or fc.get("abstained", True):
        return f"context abstained states={states} age_h={age_h} guide {guide}"
    axes = fc.get("axes", {})
    axis_part = " ".join(
        f"{a}:{axes[a]:.2f}" for a in
        ("stress_load", "initiative_tolerance", "warmth_need") if a in axes
    )
    return (f"context states={states} {axis_part} "
            f"guide {guide} age_h={age_h} conf={conf:.2f}")


def summary_markdown(state: dict, now: float) -> str:
    """Compact always-loaded copy, generated by code, dated, expiring."""
    return (
        "<!-- usercontext:begin -->\n"
        f"Context (computed {int(state.get('computed_at', now))}, "
        f"expires {int(state.get('expires_at', now))}): "
        f"{narrate_line(state, now)}\n"
        "<!-- usercontext:end -->"
    )


# --- State file handling: atomic write, mode 600, derived only. ---

def load_state(path: Path) -> dict:
    if not path.exists():
        return {"schema": SCHEMA_VERSION, "computed_at": 0,
                "underlying_states": [], "forecast": {"abstained": True}}
    def refuse(_):
        raise ValueError("not a number")

    try:
        state = json.loads(path.read_text(), parse_constant=refuse)
    except (OSError, ValueError, RecursionError):
        state = None
    if not isinstance(state, dict):
        raise Refused(f"{path} is not readable as state; "
                      "move it aside to start again")
    return state


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".context-")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(state, fh, indent=1, sort_keys=True)
            fh.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", default="context_state.json")
    parser.add_argument("--now", type=float, default=None,
                        help="unix seconds, for tests")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("update"); p.add_argument("--signals-file", required=True)
    p.add_argument("--replace", action="store_true",
                   help="forget earlier signals instead of adding to them")
    p = sub.add_parser("show"); p.add_argument("--depth", default="day",
                                               choices=["week", "day", "now"])
    sub.add_parser("narrate")
    p = sub.add_parser("now"); p.add_argument("--snapshot-file", required=True)
    p = sub.add_parser("gate"); p.add_argument("--kind", required=True,
                                               choices=["proactive", "reply"])
    p.add_argument("--place-implications", default="")
    p = sub.add_parser("state")
    p.add_argument("action", choices=["set", "correct", "close"])
    p.add_argument("slug")
    p.add_argument("--source", default="owner_said")
    p.add_argument("--since"); p.add_argument("--confirmed")
    p.add_argument("--register-effects", default="")
    p.add_argument("--closes-when")
    sub.add_parser("summary")
    args = parser.parse_args(argv)
    now = args.now if args.now is not None else time.time()
    path = Path(args.state)
    try:
        try:
            state = load_state(path)
        except Refused:
            if args.cmd != "gate":
                raise
            if args.kind == "proactive":
                # It may be hiding a hold, and silence is the safer mistake.
                print(json.dumps({"decision": "hold",
                                  "reasons": ["state_unreadable"]}))
                return 3
            state = {}
        if args.cmd == "update":
            raw = json.loads(Path(args.signals_file).read_text())
            signals = validate_signals(raw)
            if not args.replace:
                signals = merge_signals(state.get("signals", []), signals, now)
            flags = state.get("moment_flags", {})
            state = build_state(signals, state.get("underlying_states", []), now)
            state["moment_flags"] = flags
            save_state(path, state)
            print(json.dumps({"abstained": state["forecast"]["abstained"],
                              "skipped": state["skipped"],
                              "dimensions": len(state["day"]["dimensions"])}))
        elif args.cmd == "show":
            fc = dict(state.get("forecast", {}))
            fc["active_states"] = printable_slugs(fc.get("active_states", []))
            view = {"depth": args.depth,
                    "forecast": fc,
                    "guidance_now": effective_guidance(state, now),
                    "moment_flags": live_moment_flags(state, now),
                    "decayed_confidence": decayed_confidence(state, now)}
            if args.depth in ("week", "day"):
                view[args.depth] = state.get(args.depth, {})
            print(json.dumps(view, indent=1, sort_keys=True))
        elif args.cmd == "narrate":
            print(narrate_line(state, now))
        elif args.cmd == "now":
            snap = json.loads(Path(args.snapshot_file).read_text())
            view = now_gates(snap)
            if set_moment_flags(state, snap, now):
                save_state(path, state)
            view["guidance_now"] = effective_guidance(state, now)
            view["moment_flags"] = live_moment_flags(state, now)
            print(json.dumps(view, indent=1, sort_keys=True))
        elif args.cmd == "gate":
            if args.kind == "reply":
                print(json.dumps({"decision": "allow", "reasons": [],
                                  "note": "replies are never gated"}))
                return 0
            implications = [s for s in args.place_implications.split(",") if s]
            if not set(implications) <= PLACE_IMPLICATIONS:
                raise Refused("place implications must be allowlisted tokens")
            try:
                outcome = proactive_gate(state, now, implications)
            except Exception:  # noqa: BLE001
                outcome = {"decision": "hold", "reasons": ["state_unreadable"]}
            print(json.dumps(outcome, sort_keys=True))
            return 3 if outcome["decision"] == "hold" else 0
        elif args.cmd == "state":
            states = [s for s in state.get("underlying_states", [])
                      if s["slug"] != args.slug]
            if args.action == "close":
                existing = next(
                    (s for s in state.get("underlying_states", [])
                     if s["slug"] == args.slug), None)
                # An unlisted slug from an older file is removed, not kept.
                if existing and args.slug in STATE_SLUGS:
                    existing = {**existing, "status": "closed"}
                    states.append(existing)
            else:
                states.append(validate_state_record({
                    "slug": args.slug, "source": args.source,
                    "since": args.since, "confirmed": args.confirmed,
                    "status": "active",
                    "register_effects": [s for s in
                                         args.register_effects.split(",") if s],
                    "closes_when": args.closes_when,
                }))
            state["underlying_states"] = states
            # Recompute forecast guidance against held dimensions.
            dims = state.get("day", {}).get("dimensions", [])
            state["forecast"] = forecast(dims, states)
            if "week" in state:
                state["week"]["forecast"] = forecast(
                    state["week"].get("dimensions", []), states)
            save_state(path, state)
            print(json.dumps({"states": printable_slugs(
                s["slug"] for s in states if s["status"] == "active")}))
        elif args.cmd == "summary":
            print(summary_markdown(state, now))
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
