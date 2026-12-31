#!/usr/bin/env python3
"""A reading of the owner's world for an agent that checks in through the day.

daily.py writes a picture for every session to read. This answers two things
for one agent that gathers every hour or so: how to meet the
owner now, and whether this is a moment to reach out.

  world.py --dir DIR run --signals-file s.json   weigh what was gathered
  world.py --dir DIR gate                        exit 3 when to hold outreach
  world.py --dir DIR show                        what is held now, no moods named
  world.py --dir DIR clear                       the owner says it is wrong
  world.py --dir DIR changed [--begin|--commit]  is it worth gathering again
  world.py --dir DIR places list|show|add|confirm|rename|recategorize|delete|
                            resolve|observe

DIR is private to that agent (mode 700, files 600) and never part of a repo:
  reading.json   the answer, for another program to read. See references/world.md
  world.json     what is held between runs
  places.json    known places, the only file with coordinates
  world.jsonl    one line a run: categories, hashed ids, reasons and counts
  config.json    optional: which files `changed` watches

Grief and serious news hold outreach for 18 hours from the run that first saw
them, and newer word of the same thing starts the time again. A kind message,
good news, or a quiet run does not end a hold; `clear` does. News the owner has not opened holds nothing and is not hinted at.

Exit codes: 0 done, 2 refused or failed, 3 hold (gate only).
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _ucenv  # noqa: E402
import places as pl  # noqa: E402
import usercontext as uc  # noqa: E402

SCHEMA = 1
HOLD_H = uc.MOMENT_FLAGS_MAX_AGE_H["serious_bad_news"]
WINDOW_H = uc.WINDOW_H     # how far back a gather reaches
PLACE_H = 7.0              # a place is where they are for this long at most
BEGIN_MAX_AGE_S = 3 * 3600  # a gather that began longer ago did not finish
MAX_UNOPENED = 200
MAX_HOLDS = 50             # ended ones are kept so they don't start again
UNFINISHED = "run_unfinished"

# --- Words. Everyday synonyms are accepted too. ---

FIELDS = {"id", "category", "channel", "kind", "topic", "ts", "strength",
          "confidence", "mood", "target", "engaged", "affective"}
CHANNELS = {**{c: c for c in uc.CHANNELS}, "gmail": "email",
            "session": "conversation", "phone": "calls"}
TOPICS = {**{t: t for t in uc.TOPICS}, "job": "work", "friendship": "friends",
          "project": "creative", "community": "other"}
OUTCOMES = {**{o: o for o in uc.OUTCOME_MOODS},
            "offer_or_acceptance": "offer", "opportunity_opened": "opportunity",
            "interesting_lead": "opportunity", "verified_success": "completion",
            "reconnection": "friend_reached_out",
            "personal_invitation": "invitation", "relief_news": "problem_resolved",
            "disappointment": "bad_news", "bereavement": "loss",
            "serious_health_news": "serious_bad_news", "failure": "setback",
            "conflict_escalation": "conflict", "financial_setback": "unexpected_bill",
            "health_admin_outcome": "uncertain_result",
            "uncertainty_landed": "uncertain_result"}
CHANNELS_FOR = {
    "interaction": {"conversation", "messages", "email", "calls", "voicemail"},
    "outcome": set(uc.CHANNELS) - {"location", "memory"},
    "standing": {"memory", "tracked", "calendar", "location"},
    "schedule": {"calendar", "location"},
}
NOT_EVIDENCE = {
    "transactional", "security", "security_alert", "newsletter", "promotion",
    "notification", "receipt", "purchase", "travel_confirmation",
    "calendar_load", "calendar_conflict", "travel_day", "late_night",
    "message_volume", "open_loop_aged", "weather",
}
COARSE_PLACES = {"location_away", "location_traveling", "location_in_transit"}
SERIOUS = "serious_bad_news"
HEAVY = {"grieving", SERIOUS}
# Finer words than the engine keeps, passed on when every signal agrees.
SHADES = {"angry", "playful"}


class Skip(Exception):
    """One signal left out. The text is a fixed reason, never its words."""


def finite(value) -> bool:
    try:
        return isinstance(value, (int, float)) and not isinstance(value, bool) \
            and math.isfinite(value)
    except OverflowError:  # an integer too large to be a time or a weight
        return False


# --- The folder. ---

class Folder:
    def __init__(self, path):
        self.path = Path(os.path.expanduser(path))
        repo = Path(__file__).resolve().parent.parent
        if repo in [self.path.resolve(), *self.path.resolve().parents]:
            raise uc.Refused("--dir is inside this public repo; keep it elsewhere")

    NAMES = {"reading": "reading.json", "state": "world.json",
             "places": "places.json", "log": "world.jsonl",
             "config": "config.json", "secret": ".hash_secret",
             "baseline": "baseline.json", "begun": "begun.json"}

    def __getattr__(self, name):
        if name not in self.NAMES:
            raise AttributeError(name)
        return self.path / self.NAMES[name]

    def in_use(self) -> bool:
        return self.state.exists() or self.log.exists()

    @contextlib.contextmanager
    def locked(self):
        """One writer at a time, so a visit noted during a run is not lost."""
        ours = not self.path.exists() \
            or any((self.path / n).exists() for n in self.NAMES.values())
        self.path.mkdir(parents=True, exist_ok=True)
        if ours or not any(self.path.iterdir()):  # never a home folder by mistake
            os.chmod(self.path, 0o700)
        fd = os.open(self.path / "world.lock", os.O_WRONLY | os.O_CREAT, 0o600)
        with os.fdopen(fd, "w") as fh:
            try:
                import fcntl
                fcntl.flock(fh, fcntl.LOCK_EX)
            except ImportError:  # Windows
                pass
            yield

    def append(self, row: dict) -> None:
        fd = os.open(self.log, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "rb+") as fh:
            # A row that a crash cut short must not take this one with it.
            size = fh.seek(0, os.SEEK_END)
            torn = size and (fh.seek(size - 1), fh.read(1))[1] != b"\n"
            fh.write(b"\n" * bool(torn)
                     + json.dumps(row, allow_nan=False).encode() + b"\n")

    def hash_id(self, raw: str) -> str:
        """An id in the log can't be matched to a guessed one without the key."""
        try:
            key = bytes.fromhex(self.secret.read_text().strip())
        except (OSError, ValueError):
            key = b""
        if len(key) < 16:
            key = secrets.token_bytes(32)
            fd = os.open(self.secret, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as fh:
                fh.write(key.hex() + "\n")
        return hmac.new(key, raw.encode(), hashlib.sha256).hexdigest()[:32]


def read_json(path: Path):
    """The object in a file, None when there is no file, ValueError when it
    can't be read. No file and a damaged one are different answers."""
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError(type(exc).__name__) from None
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


# --- Holds. ---

def live(hold: dict, now: float) -> bool:
    """Both sides are bounded: a hold written while the clock was wrong must
    not last for good."""
    return hold.get("released_ts") is None \
        and abs(now - hold["since"]) <= HOLD_H * 3600


def merge_holds(holds: list[dict], seen: list[dict]) -> None:
    """Add newly seen grief or serious news. The same signals keep the start
    they had. Newer word of the same thing starts the time again."""
    for new in seen:
        if any(set(new["ids"]) <= set(h["ids"]) for h in holds):
            continue
        old = next((h for h in holds if (h["kind"], h["topic"])
                    == (new["kind"], new["topic"])
                    and h.get("released_ts") is None), None)
        if old is None:
            holds.append(new)
        elif new["latest_ts"] > old["latest_ts"]:
            new["ids"] += [i for i in old["ids"] if i not in new["ids"]]
            holds[holds.index(old)] = new


def release(holds: list[dict], ts: float) -> None:
    for hold in holds:
        if hold.get("released_ts") is None:
            hold["released_ts"] = ts


def check_hold(hold: dict) -> dict:
    """The hold, or ValueError. A half right one must not pass for none."""
    if not (finite(hold["since"]) and finite(hold["latest_ts"])
            and (hold.get("released_ts") is None or finite(hold["released_ts"]))
            and finite(hold["weight"]) and hold["kind"] in HEAVY
            and isinstance(hold["topic"], str) and isinstance(hold["ids"], list)
            and all(isinstance(i, str) for i in hold["ids"])):
        raise ValueError("hold")
    return hold


def from_log(path: Path) -> tuple[list[dict], list[str]]:
    """What was held and what was unopened, from the log. Every row names all
    of it, so one torn row costs little, and the newest word on a hold wins."""
    holds: list[dict] = []
    unopened: list[str] = []
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return holds, unopened
    for line in lines:
        try:
            row = json.loads(line)
            said = [check_hold(h) for h in row["holds"]]
            waiting = [i for i in row["unopened"] if isinstance(i, str)]
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            continue
        unopened = waiting
        for hold in said:
            holds = [h for h in holds if not set(h["ids"]) & set(hold["ids"])]
            holds.append(hold)
    return holds, unopened


def check_state(state: dict) -> dict:
    """The state, or an error when any part of it is not what a run wrote."""
    ok = state["schema"] == SCHEMA and isinstance(state["defect"], bool) \
        and all(state[k] is None or finite(state[k])
                for k in ("ran_at", "place_read_at")) \
        and isinstance(state["unopened"], list) \
        and all(isinstance(i, str) for i in state["unopened"])
    for hold in state["holds"]:
        check_hold(hold)
    for m in state["moods"]:
        ok &= all(isinstance(m[k], str) for k in ("mood", "topic")) \
            and finite(m["weight"]) and isinstance(m["ids"], list)
    place = state["place"]
    if place is not None:
        ok &= isinstance(place["slug"], str) and finite(place["seen_at"]) \
            and all(isinstance(r, str) for r in place["rules"])
    if not ok:
        raise ValueError("state")
    return state


def peek(folder: Folder) -> tuple[dict, bool]:
    """What is held, and whether it is as a run left it. When world.json is
    lost or damaged the holds come from the log. Changes nothing."""
    try:
        return check_state(read_json(folder.state)), True
    except (ValueError, KeyError, TypeError, AttributeError):
        holds, unopened = from_log(folder.log)
        return {"schema": SCHEMA, "ran_at": None, "moods": [], "defect": False,
                "holds": holds, "unopened": unopened,
                "place": None, "place_read_at": None}, False


def standing_problems(folder: Folder) -> list[str]:
    """Doubts in the current reading that only a finished run may settle."""
    try:
        return [p for p in check_reading(read_json(folder.reading))["problems"]
                if p != "places_unreadable"]
    except (ValueError, KeyError, TypeError, AttributeError):
        return []


def load(folder: Folder) -> dict:
    state, sound = peek(folder)
    if not sound:
        with contextlib.suppress(OSError):  # keep one copy to look at
            os.replace(folder.state, folder.state.with_suffix(".unreadable"))
    elif UNFINISHED in standing_problems(folder):
        # The last run got as far as the log, maybe, but not to world.json.
        for hold in from_log(folder.log)[0]:
            if not any(set(hold["ids"]) <= set(h["ids"]) for h in state["holds"]):
                state["holds"].append(hold)
    return state


# --- One gather. ---

def _number(sig, name, default, reason) -> float:
    value = sig.get(name)
    value = default if value is None else value
    if not finite(value) or not 0 <= value <= 1:
        raise Skip(reason)
    return float(value)


def read_signal(raw, now: float, known_places: set) -> dict:
    """One gathered signal in the engine's words, or Skip with the reason."""
    if not isinstance(raw, dict):
        raise Skip("not_an_object")
    if set(raw) - FIELDS:
        raise Skip("unknown_field")
    sid, ts = raw.get("id"), raw.get("ts")
    if not isinstance(sid, str) or not 0 < len(sid) <= 200:
        raise Skip("invalid_id")
    if not finite(ts):
        raise Skip("invalid_ts")
    category, kind, topic = (raw.get(k) for k in ("category", "kind", "topic"))
    if not all(isinstance(v, str) for v in (category, kind, topic)):
        raise Skip("missing_field")
    if category in NOT_EVIDENCE or kind in NOT_EVIDENCE:
        raise Skip("not_evidence")
    channel = str(raw.get("channel"))
    # The agent's own mailbox, whatever it is called.
    channel = "other" if channel.endswith("_inbox") else CHANNELS.get(channel)
    if channel is None:
        raise Skip("unknown_channel")
    if category not in CHANNELS_FOR:
        raise Skip("unknown_category")
    if channel not in CHANNELS_FOR[category]:
        raise Skip("channel_not_for_category")
    somewhere = channel == "location" and topic in known_places | COARSE_PLACES
    if not somewhere and topic not in TOPICS:
        raise Skip("invalid_topic")
    if ts > now + uc.FUTURE_SKEW_S:
        raise Skip("future")
    sig = {"id": sid, "ts": float(ts), "category": category, "channel": channel,
           "kind": kind, "topic": topic if somewhere else TOPICS[topic],
           "strength": _number(raw, "strength", 0.7, "invalid_strength"),
           "confidence": _number(raw, "confidence", 1.0, "invalid_confidence"),
           "engaged": raw.get("engaged"), "defect": raw.get("target") == "defect",
           "stale": now - ts > WINDOW_H * 3600, "somewhere": somewhere, "mood": None}
    if not (sig["engaged"] is None or isinstance(sig["engaged"], bool)) \
            or not isinstance(raw.get("target", ""), (str, type(None))):
        raise Skip("invalid_field")
    if category == "schedule":
        raise Skip("schedule_not_mood")
    if category == "standing":
        if kind != "standing_context":
            raise Skip("invalid_standing_kind")
        return sig
    said = raw.get("mood")
    if category == "interaction":
        word = "grieving" if said == "grief" else said
        if kind != "tone" or not isinstance(word, str) \
                or word not in uc.MOODS | set(uc.MOOD_ALIASES) | {SERIOUS, "neutral"}:
            raise Skip("invalid_interaction")
        if raw.get("affective") is not True:
            raise Skip("topic_not_mood")
        if word == "neutral":
            raise Skip("neutral_tone")
        sig["word"] = word
        sig["mood"] = word if word == SERIOUS else uc.MOOD_ALIASES.get(word, word)
        return sig
    if kind not in OUTCOMES:
        raise Skip("unknown_outcome_kind")
    if channel == "calendar" and kind != "cancellation":
        raise Skip("schedule_not_mood")
    outcome = OUTCOMES[kind]
    sig["mood"] = SERIOUS if outcome == SERIOUS else uc.OUTCOME_MOODS[outcome]
    sig["outcome"] = outcome
    return sig


def dedup(signals: list[dict]) -> tuple[list[dict], int]:
    """One event, one signal, wherever it was seen. A copy they have seen
    beats one they have not. After that, grief beats anything lighter."""
    best: dict[str, dict] = {}
    for sig in signals:
        def rank(s):
            return (s["engaged"] is not False, s["mood"] in HEAVY,
                    s["strength"] * s["confidence"])
        old = best.get(sig["id"])
        if old is None or rank(sig) > rank(old):
            best[sig["id"]] = sig
    return list(best.values()), len(signals) - len(best)


def take_heavy(state: dict, heavy: list[dict], now: float, skipped) -> list[dict]:
    """Turn grief and serious news into holds. Returns the dimensions seen."""
    ended = [h for h in state["holds"] if not live(h, now)]
    unopened = state["unopened"]
    kept = []

    def over_at(hold):
        """When it was last heard of. A time to come is a wrong clock's."""
        return max((t for t in (hold.get("released_ts"), hold["latest_ts"],
                                hold["since"])
                    if t is not None and t <= now + uc.FUTURE_SKEW_S), default=0.0)

    for sig in heavy:
        if sig["engaged"] is False:
            # They may not know yet, and nothing may hint that they should.
            if sig["id"] not in unopened \
                    and not any(sig["id"] in h["ids"] for h in state["holds"]):
                unopened.append(sig["id"])
            continue
        opened = sig["id"] in unopened
        old_news = any(
            sig["id"] in h["ids"] or not opened
            and (h["kind"], h["topic"]) == (sig["mood"], sig["topic"])
            and sig["ts"] <= over_at(h)
            for h in ended)
        if old_news:
            skipped("hold_ended")
            continue
        if opened:
            unopened.remove(sig["id"])
        kept.append({**sig, "ts": now if opened else sig["ts"]})
    del unopened[:-MAX_UNOPENED]
    seen = []
    for key in sorted({(s["mood"], s["topic"]) for s in kept}):
        group = [s for s in kept if (s["mood"], s["topic"]) == key]
        sure = 1 - math.prod(1 - s["confidence"] for s in group)
        if sure < uc.CONFIDENCE_FLOOR:
            skipped("too_unsure", len(group))
            continue
        weight = 1 - math.prod(1 - min(s["strength"] * s["confidence"], 0.95)
                               for s in group)
        cap = uc.SINGLE_CAP if len(group) == 1 else uc.WORLD_CAP
        seen.append({"since": now, "latest_ts": max(s["ts"] for s in group),
                     "released_ts": None, "kind": key[0], "topic": key[1],
                     "weight": round(min(max(weight, uc.CONFIDENCE_FLOOR), cap), 3),
                     "ids": sorted({s["id"] for s in group})})
    merge_holds(state["holds"], seen)
    return kept


def weigh(signals: list[dict], now: float) -> tuple[list[dict], bool]:
    """Ordinary signals through the shared engine: up to three moods."""
    dims, _ = uc.aggregate(uc.validate_signals([{
        "id": s["id"], "ts": s["ts"], "topic": s["topic"],
        "channel": s["channel"], "strength": s["strength"],
        "confidence": s["confidence"], "engaged": s["engaged"], "affective": True,
        **({"kind": "outcome", "outcome": s["outcome"]} if s.get("outcome")
           else {"kind": "interaction", "mood": s["mood"]})}
        for s in signals]), now)
    moods, defect = [], False
    for dim in dims:
        behind = [s for s in signals if (s["mood"], s["topic"])
                  == (dim["mood"], dim["topic"]) and s["engaged"] is not False]
        words = {s.get("word") for s in behind}
        shade = words.pop() if len(words) == 1 else None
        moods.append({"mood": shade if shade in SHADES else dim["mood"],
                      "weight": dim["confidence"], "topic": dim["topic"],
                      "ids": sorted(s["id"] for s in behind)})
        defect |= dim["mood"] == "frustrated" and \
            all(s["defect"] for s in behind)
    return moods, defect


def held_moods(state: dict, now: float) -> list[dict]:
    """What shapes a reply. While something heavy is held, only that does."""
    holds = [h for h in state["holds"] if live(h, now)]
    if holds:
        return [{"mood": h["kind"], "weight": h["weight"], "topic": h["topic"],
                 "ids": h["ids"]}
                for h in sorted(holds, key=lambda h: -h["weight"])[:3]]
    return state["moods"]


def run(folder: Folder, raw, now: float) -> dict:
    """Weigh one gather. It replaces the last one: a gather reads the whole
    window again, so nothing piles up. Only holds carry over."""
    if isinstance(raw, dict):
        raw = raw.get("signals")
    if not isinstance(raw, list):
        raise uc.Refused("signals must be a list")
    try:
        registry = pl.load(folder.places)
    except uc.Refused:
        registry = []  # publish() says so and holds
    known = {p["slug"]: p for p in registry if p["status"] != "deleted"}
    state = load(folder)
    reasons: dict[str, int] = {}

    def skipped(reason, n=1):
        reasons[reason] = reasons.get(reason, 0) + n

    signals = []
    for one in raw:
        try:
            sig = read_signal(one, now, set(known))
            sig["id"] = folder.hash_id(sig["id"])
            just_opened = sig["mood"] in HEAVY and sig["engaged"] is not False \
                and sig["id"] in state["unopened"]
            if sig["stale"] and not just_opened:
                raise Skip("stale")
            if sig["mood"] and sig["engaged"] is False:
                # Counted for light news too, so the count gives nothing away.
                skipped("not_opened_yet")
                if sig["mood"] not in HEAVY:
                    continue
            signals.append(sig)
        except Skip as why:
            skipped(str(why))
        except (TypeError, ValueError, OverflowError):
            skipped("invalid_field")
    standing = [s for s in signals if s["category"] == "standing"]
    spots = sorted((s for s in standing if s["somewhere"]), key=lambda s: s["ts"])
    if spots:  # without one, the last known place stands until it is too old
        state["place_read_at"] = spots[-1]["ts"]
        state["place"] = None
        # A place may send its slug and its wider topic at one time. The slug
        # counts, also where a place is called `home` like the topic.
        named = sorted((s for s in spots if s["topic"] in known
                        and s["ts"] == state["place_read_at"]),
                       key=lambda s: s["topic"] in TOPICS)
        if named:
            # Which clinic it is stays in the registry, so its rules come along.
            place = known[named[0]["topic"]]
            state["place"] = {"slug": pl.public_slug(place),
                              "seen_at": named[0]["ts"], "rules": pl.rules(place)}

    signals, copies = dedup([s for s in signals if s["mood"]])
    # One from the future was written under a wrong clock. It holds nothing,
    # and must not make the same news look like something over and done.
    # Ended ones go by number and not by age, or a clock that leaps ahead for a
    # minute would take a live one along.
    state["holds"] = [h for h in state["holds"]
                      if h["since"] <= now + HOLD_H * 3600][-MAX_HOLDS:]
    heavy = take_heavy(state, [s for s in signals if s["mood"] in HEAVY], now, skipped)
    light = [s for s in signals if s["mood"] not in HEAVY]
    state["moods"], state["defect"] = weigh(light, now)
    state["ran_at"] = now
    moods = held_moods(state, now)
    used = heavy + light
    row = {
        "ts": now, "abstained": not moods,
        "dimensions": [{"mood": m["mood"], "topic": m["topic"],
                        "confidence": m["weight"], "signal_ids": m["ids"]}
                       for m in moods],
        "standing_topics": sorted({  # that a place was known, never which
            "known_place" if s["topic"] in known and s["somewhere"] else s["topic"]
            for s in standing}),
        "deduped": copies, "skipped": sum(reasons.values()), "ignored": reasons,
        "signals": [{"signal_id": s["id"], **{k: s[k] for k in (
            "category", "channel", "kind", "topic", "ts", "strength",
            "confidence", "engaged", "mood")}} for s in used],
        "holds": state["holds"], "unopened": state["unopened"]}
    # The log first, since it can rebuild the rest. Then a reading that says it
    # isn't settled, so that whatever fails next, it holds until a run finishes.
    try:
        folder.append(row)
    finally:
        publish(folder, state, now, [UNFINISHED])
    uc.save_state(folder.state, state)
    publish(folder, state, now)
    return {"abstained": not moods, "used": len(used), "standing": len(standing),
            "skipped": reasons, **outreach(folder, now)}


# --- The answer. ---

def where(state: dict, registry: list[dict], now: float) -> dict | None:
    """The place they are at, from the last gather or a visit noted since. A
    newer reading somewhere unknown ends it."""
    known = {p["slug"]: p for p in registry if p["status"] != "deleted"}
    spots = [(p["last_seen_ts"], pl.rules(p))
             for p in known.values() if p.get("last_seen_ts")]
    last = state["place"]
    if last and last["slug"] in known:
        spots.append((last["seen_at"], pl.rules(known[last["slug"]])))
    elif last and last["slug"] == pl.MEDICAL:
        spots.append((last["seen_at"], last["rules"]))
    # A time to come was stamped by a wrong clock and must not outrank a real one.
    spots = [s for s in spots if s[0] <= now + uc.FUTURE_SKEW_S]
    if not spots:
        return None
    seen_at, rules = max(spots, key=lambda s: s[0])
    read_at = state["place_read_at"] or 0
    if read_at <= now + uc.FUTURE_SKEW_S and seen_at < read_at \
            or now - seen_at > PLACE_H * 3600:
        return None
    return {"seen_at": seen_at, "until": seen_at + PLACE_H * 3600,
            "rules": sorted(set(rules) & uc.PLACE_IMPLICATIONS)}


def publish(folder: Folder, state: dict, now: float, problems=()) -> None:
    """Write reading.json: enough to act on, and no topic, name, or place."""
    problems = list(problems)
    try:
        place = where(state, pl.load(folder.places), now)
    except uc.Refused:
        place = None
        problems.append("places_unreadable")
    holds = [h for h in state["holds"] if live(h, now)]
    # One that is over goes in too. Every reader checks `until`, and if this
    # clock is ahead, the reading is still right once it is put back.
    since = max((h["since"] for h in holds or state["holds"]
                 if h.get("released_ts") is None and h["since"] <= now + HOLD_H * 3600),
                default=None)
    uc.save_state(folder.reading, {
        "schema": SCHEMA, "as_of": state["ran_at"],
        "moods": [{"mood": m["mood"], "weight": m["weight"]}
                  for m in held_moods(state, now)],
        "defect": state["defect"] and not holds,
        "hold": None if since is None
        else {"since": since, "until": since + HOLD_H * 3600},
        "place": place, "problems": problems})


def check_reading(got: dict) -> dict:
    """The reading, or an error. A half right one must not pass for `allow`."""
    def span(part, start):
        return part is None or finite(part[start]) and finite(part["until"])

    ok = got["schema"] == SCHEMA and isinstance(got["defect"], bool) \
        and (got["as_of"] is None or finite(got["as_of"])) \
        and span(got["hold"], "since") and span(got["place"], "seen_at") \
        and all(isinstance(p, str) for p in got["problems"]) \
        and all(isinstance(m["mood"], str) and finite(m["weight"])
                for m in got["moods"]) \
        and (got["place"] is None
             or all(isinstance(r, str) for r in got["place"]["rules"]))
    if not ok:
        raise ValueError("reading")
    return got


def outreach(folder: Folder, now: float) -> dict:
    """Hold or allow, from reading.json alone, so that every program that
    reads the file can reach the same answer."""
    try:
        got = read_json(folder.reading)
        if got is None:
            # Nothing was ever weighed here, or the answer went missing.
            lost = folder.in_use() or folder.reading.is_symlink()
            return {"decision": "hold" if lost else "allow",
                    "reasons": ["reading_missing"] if lost else [], "age_h": None}
        got = check_reading(got)
        hold, place = got["hold"], got["place"]
        holding = bool(hold) and now <= hold["until"] \
            and hold["since"] - now <= HOLD_H * 3600
        as_of = got["as_of"]
        dims = [{"mood": uc.MOOD_ALIASES.get(m["mood"], m["mood"]),
                 "confidence": float(m["weight"])}
                for m in got["moods"] if m["mood"] not in HEAVY]
        age_h = None if as_of is None else round((now - as_of) / 3600, 2)
        rules = place["rules"] if place and now <= place["until"] \
            and place["seen_at"] - now <= PLACE_H * 3600 else []
        verdict = uc.proactive_gate({
            "computed_at": as_of or 0, "forecast": uc.forecast(dims, []),
            "moment_flags": {SERIOUS: now} if holding else {}}, now, rules)
        reasons = sorted({*verdict["reasons"], *got["problems"]})
    except Exception:  # noqa: BLE001
        # Whatever it was may be hiding a hold, and silence is the safer mistake.
        return {"decision": "hold", "reasons": ["reading_unreadable"], "age_h": None}
    return {"decision": "hold" if reasons else "allow", "reasons": reasons,
            "age_h": age_h}


def clear(folder: Folder, now: float) -> None:
    """The owner says the reading is wrong. Released, not forgotten: the same
    signals in the next gather must not bring the hold back."""
    state = load(folder)
    release(state["holds"], now)
    # A place seen before now no longer counts either.
    state.update(ran_at=now, moods=[], defect=False, place=None, place_read_at=now)
    uc.save_state(folder.state, state)
    folder.append({"ts": now, "event": "clear", "holds": state["holds"],
                   "unopened": state["unopened"]})
    publish(folder, state, now)


# --- Is it worth gathering again? ---

def fingerprint(folder: Folder) -> dict:
    """What the watched files look like. Nothing in them is printed or kept."""
    watch = {}
    try:
        watch = (read_json(folder.config) or {}).get("watch", {})
        if not isinstance(watch, dict) \
                or set(watch) - {"place", "calendar", "mail", "conversation"} \
                or not all(isinstance(p, str) for p in watch.values()):
            raise ValueError
    except ValueError:
        raise uc.Refused('config.json must look like {"watch": {"place": PATH, '
                         '"calendar": PATH, "mail": PATH, "conversation": PATH}}'
                         ) from None

    def place(path):
        raw = json.loads(path.read_text())
        at = pl.point({"lat": raw.get("lat", raw.get("latitude")),
                       "lon": raw.get("lon", raw.get("lng", raw.get("longitude")))})
        return pl.public_slug(pl.resolve(pl.load(folder.places), at))

    def mail(path):
        raw = json.loads(path.read_text())
        for value in [raw] if not isinstance(raw, dict) else [
                raw.get(k) for k in ("count", "unread_count", "message_count",
                                     "total", "inbox_count")]:
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                return value
        return "unknown"

    def conversation(path):
        info = path.stat()
        return {"mtime": int(info.st_mtime), "size": info.st_size}

    def calendar(path):
        return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()

    out = {}
    for name, look in (("place", place), ("calendar", calendar), ("mail", mail),
                       ("conversation", conversation)):
        try:
            out[name] = look(Path(os.path.expanduser(watch[name])))
        except (KeyError, OSError, ValueError, TypeError, AttributeError,
                OverflowError, RecursionError, uc.Refused):
            out[name] = "unknown"
    return out


def changed(folder: Folder, now: float, begin=False, commit=False) -> dict:
    """Peek unless told otherwise. `--begin` before a gather reads anything and
    `--commit` after it, so what arrives in between still counts as new."""
    seen = fingerprint(folder)
    try:
        base = (read_json(folder.baseline) or {}).get("fingerprint")
    except ValueError:
        base = None
    moved = ["baseline"] if not isinstance(base, dict) else \
        [k for k in seen if base.get(k, "unknown") != seen[k]]
    if begin:
        uc.save_state(folder.begun, {"fingerprint": seen, "begun_at": now})
    elif commit:
        try:
            begun = read_json(folder.begun) or {}
            if 0 <= now - begun["begun_at"] <= BEGIN_MAX_AGE_S \
                    and isinstance(begun["fingerprint"], dict):
                seen = begun["fingerprint"]
        except (ValueError, KeyError, TypeError):
            pass
        uc.save_state(folder.baseline, {"fingerprint": seen, "committed_at": now})
        with contextlib.suppress(FileNotFoundError):
            folder.begun.unlink()
    try:
        ran = (read_json(folder.state) or {}).get("ran_at")
        age = None if ran is None else max(0, int(now - ran))
    except (ValueError, TypeError):
        age = None
    return {"changed": bool(moved), "moved": moved, "fingerprint": seen,
            "watched": sorted(k for k in seen if seen[k] != "unknown"),
            "world_state_age_secs": age, "begun": begin, "committed": commit}


# --- Commands. ---

# What each `places` command takes besides a slug. Anything else is refused, so
# that an option is never dropped without a word.
PLACE_OPTIONS = {
    "add": {"name", "kind", "category", "people", "activity", "implications",
            "radius_m"},
    "rename": {"name", "to", "category"}, "recategorize": {"category"},
    "observe": {"dwell_min"},
}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        """A number in the message could be half of where someone lives."""
        super().error(re.sub(r"\d[\d.,eE+-]*", "#", message))


def cmd_places(folder: Folder, args, now: float):
    places = pl.load(folder.places)

    def at():
        try:
            return pl.point(json.loads(sys.stdin.read()))
        except ValueError:
            return pl.point(None)

    def done(place, was=None):
        """Save, and keep what is held in step with the registry."""
        doubts = standing_problems(folder)
        state = load(folder)
        here = state["place"]
        if was and here and here["slug"] == was:
            if place["status"] == "deleted":
                state["place"] = None
            else:
                here.update(slug=pl.public_slug(place), rules=pl.rules(place))
        if was and was != pl.public_slug(place):
            # These may have the old name. Without them there is one extra gather.
            for path in (folder.baseline, folder.begun,
                         folder.state.with_suffix(".unreadable")):
                with contextlib.suppress(FileNotFoundError):
                    path.unlink()
        pl.save(folder.places, places)
        publish(folder, state, now, doubts)
        if folder.in_use():
            uc.save_state(folder.state, state)
        return pl.view(place)

    def split(text):
        return [t.strip() for t in (text or "").split(",") if t.strip()]

    given = {k for k in set().union(*PLACE_OPTIONS.values())
             if getattr(args, k) is not None}
    extra = given - PLACE_OPTIONS.get(args.what, set())
    if extra:
        raise uc.Refused(f"places {args.what} does not take " + ", ".join(
            sorted("--" + k.replace("_", "-") for k in extra)))
    if args.what == "list":
        return [pl.view(p) for p in places]
    if args.what == "resolve":
        place = pl.resolve(places, at())
        return pl.view(place) if place else {"matched": False}
    if args.what == "observe":
        if args.dwell_min is None:
            raise uc.Refused("observe needs --dwell-min")
        place = pl.observe(places, at(), args.dwell_min, now)
        if place:
            return done(place)
        # Somewhere they asked to have forgotten. They have left the last place.
        if folder.in_use():
            doubts = standing_problems(folder)
            state = load(folder)
            state.update(place=None, place_read_at=now)
            publish(folder, state, now, doubts)
            uc.save_state(folder.state, state)
        return {"matched": False, "status": "deleted"}
    if not args.slug:
        raise uc.Refused(f"places {args.what} needs a slug")
    if args.what == "add":
        if any(p["slug"] == args.slug for p in places):
            raise uc.Refused("that slug is taken; a deleted one stays deleted")
        places.append(pl.new(args.slug, args.kind or "place", args.category or "other",
                             args.name, split(args.people), args.activity or "",
                             split(args.implications), args.radius_m))
        return done(places[-1])
    place = pl.find(places, args.slug)
    if args.what == "show":
        return pl.view(place)
    if place["status"] == "deleted":
        raise uc.Refused("that place was deleted and stays deleted")
    was = pl.public_slug(place)
    if args.category not in (None, *pl.CATEGORIES) \
            or args.what == "recategorize" and not args.category:
        raise uc.Refused("--category is one of " + ", ".join(pl.CATEGORIES))
    if args.what == "confirm":
        pl.locate(place, at())
    elif args.what == "recategorize":
        place["category"] = args.category
    elif args.what == "delete":
        place["status"] = "deleted"
    elif args.what == "rename":
        if not (args.name or args.to):
            raise uc.Refused("rename needs --name or --to")
        if args.to and any(p["slug"] == args.to for p in places):
            raise uc.Refused("that slug is taken")
        place["slug"] = pl.check_slug(args.to, new=True) if args.to else place["slug"]
        place["name"] = pl.check_text(args.name or place.get("name"))
        place["category"] = args.category or place["category"]
        if place["status"] == "candidate" and place.get("center"):
            place.update(status="active", source="confirmed", confidence=1.0)
    return done(place, was)


def main(argv=None) -> int:
    ap = Parser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False)
    ap.add_argument("--dir", default=_ucenv.get("OCAS_WORLD_DIR") or os.path.join(
        _ucenv.profile_root(), "commons", "data", "ocas-usercontext-world"))
    ap.add_argument("--now", type=float, help="unix seconds, for tests")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run", help="weigh one gather")
    p.add_argument("--signals-file", required=True, help="JSON file, or - for stdin")
    sub.add_parser("gate", help="exit 3 when to hold unprompted outreach")
    sub.add_parser("show", help="what is held now")
    sub.add_parser("clear", help="drop it all, the owner says it is wrong")
    p = sub.add_parser("changed", help="whether anything watched has moved")
    p.add_argument("--begin", action="store_true")
    p.add_argument("--commit", action="store_true")
    p = sub.add_parser("places", allow_abbrev=False,
                       help="known places; coordinates on stdin only")
    p.add_argument("what", choices=["list", "show", "add", "confirm", "rename",
                                    "recategorize", "delete", "resolve", "observe"])
    p.add_argument("slug", nargs="?")
    for name in ("--name", "--to", "--category", "--people", "--activity",
                 "--implications"):
        p.add_argument(name)
    p.add_argument("--kind")
    p.add_argument("--radius-m", type=float)
    p.add_argument("--dwell-min", type=float)
    argv = sys.argv[1:] if argv is None else argv
    if any(a.startswith(("--lat", "--lon", "--lng")) for a in argv):
        # Refused before argparse, which would print them.
        print("refused: coordinates go on stdin, never on the command line",
              file=sys.stderr)
        return 2
    args = ap.parse_args(argv)
    now = args.now if args.now is not None else time.time()
    try:
        if not finite(now):
            raise uc.Refused("--now is a number of seconds")
        folder = Folder(args.dir)
        code = 0
        if args.cmd == "gate":
            out = outreach(folder, now)
            code = 3 if out["decision"] == "hold" else 0
        elif args.cmd == "show":
            state, _ = peek(folder)
            out = {"runs": state["ran_at"] is not None,
                   "moods_held": len(held_moods(state, now)),
                   "holds": sum(live(h, now) for h in state["holds"]),
                   **outreach(folder, now)}
        else:
            with folder.locked():
                if args.cmd == "run":
                    text = sys.stdin.read() if args.signals_file == "-" \
                        else Path(args.signals_file).read_text()
                    out = run(folder, json.loads(text), now)
                elif args.cmd == "clear":
                    clear(folder, now)
                    out = {"cleared": True, **outreach(folder, now)}
                elif args.cmd == "changed":
                    out = changed(folder, now, args.begin, args.commit)
                else:
                    out = cmd_places(folder, args, now)
        print(json.dumps(out, sort_keys=True))
        return code
    except uc.Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
    except (OSError, ValueError, RecursionError) as exc:
        print(f"refused: {type(exc).__name__}: {exc}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
