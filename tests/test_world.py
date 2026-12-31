"""A day read for one agent: holds, places, and the log.

Every person, place, and event here is invented.
"""
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import places as pl  # noqa: E402
import usercontext as uc  # noqa: E402
import world  # noqa: E402

NOON = 1_772_481_600.0
H = 3600.0
LIBRARY = {"lat": 10.0, "lon": 20.0}


def signal(sid, kind, topic="family", channel="email", ts=NOON, **more):
    return {"id": sid, "category": "outcome", "channel": channel, "kind": kind,
            "topic": topic, "ts": ts, "strength": 1.0, "confidence": 1.0,
            "engaged": True, **more}


def tone(sid, mood, topic="work", ts=NOON, **more):
    return {"id": sid, "category": "interaction", "channel": "messages",
            "kind": "tone", "topic": topic, "ts": ts, "mood": mood,
            "affective": True, "strength": 1.0, **more}


def spot(topic, ts=NOON):
    return {"id": "spot" + topic, "category": "standing", "channel": "location",
            "kind": "standing_context", "topic": topic, "ts": ts}


class Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.new()

    def new(self):
        """A folder of its own for a second case in one test."""
        self.root = Path(tempfile.mkdtemp(dir=self._tmp.name))
        self.f = world.Folder(self.root / "world")
        self.f.path.mkdir()

    def run_(self, *signals, at=NOON):
        return world.run(self.f, list(signals), at)

    def held(self, at=NOON):
        return world.outreach(self.f, at)["decision"] == "hold"

    def reading(self):
        return json.loads(self.f.reading.read_text())

    def moods(self):
        return [m["mood"] for m in self.reading()["moods"]]

    def cli(self, *args, stdin="", now=NOON):
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts/world.py"), "--dir",
             str(self.f.path), "--now", str(now), *map(str, args)],
            input=stdin, capture_output=True, text=True)

    def add_place(self, slug, category="leisure", rules=("protect_time",), at=LIBRARY,
                  **more):
        places = pl.load(self.f.places)
        place = pl.new(slug, "meaning", category, implications=rules)
        if at:
            pl.locate(place, (at["lat"], at["lon"]))
        place.update(more)
        pl.save(self.f.places, [*places, place])


class Grief(Case):
    def test_support_does_not_cancel_it(self):
        self.run_(signal("a", "loss"),
                  signal("b", "support_received", channel="messages"),
                  signal("c", "friend_reached_out", channel="calls"))
        self.assertTrue(self.held())
        self.assertEqual(self.moods(), ["grieving"])

    def test_good_news_does_not_crowd_it_out(self):
        self.run_(signal("a", "loss", channel="voicemail", ts=NOON - 1.7 * H),
                  signal("b", "good_news", "work"), signal("c", "recognition", "creative"),
                  signal("d", "problem_resolved", "money"))
        self.assertTrue(self.held())
        self.assertEqual(self.moods(), ["grieving"])

    def test_it_outlasts_quiet_runs_and_ends_after_18_hours(self):
        self.run_(signal("a", "loss"))
        for h in range(1, 18):
            at = NOON + h * H
            self.run_(*([] if h % 2 else [signal("a", "loss")]), at=at)
            self.assertTrue(self.held(at), h)
        after = NOON + 18.5 * H
        self.assertFalse(self.held(after))
        self.run_(signal("a", "loss"), at=after)
        self.assertFalse(self.held(after))

    def test_first_read_the_next_morning_it_still_holds(self):
        self.run_(signal("a", "loss", ts=NOON - 10 * H))
        self.assertTrue(self.held())

    def test_serious_health_news_holds_and_routine_admin_does_not(self):
        self.run_(signal("a", "serious_health_news", "health_admin", "calls"),
                  signal("b", "support_received", "health_admin", "messages"),
                  signal("c", "good_news", "work"))
        self.assertTrue(self.held())
        self.run_(at=NOON + 6 * H)
        self.assertTrue(self.held(NOON + 6 * H))
        self.new()
        out = self.run_(signal("a", "health_admin_outcome", "health_admin"))
        self.assertFalse(out["abstained"])
        self.assertFalse(self.held())

    def test_it_holds_from_every_channel_however_little_is_known(self):
        for channel in ("email", "gmail", "messages", "phone", "voicemail",
                        "my_inbox", "session", "tracked"):
            for kind in ("loss", "bereavement", "serious_bad_news"):
                for engaged in (True, None):
                    self.new()
                    s = signal("a", kind, channel=channel, engaged=engaged)
                    del s["strength"]
                    self.assertEqual(self.run_(s)["skipped"], {})
                    self.assertTrue(self.held(), (channel, kind, engaged))

    def test_told_in_their_own_words_it_holds_too(self):
        for word in ("grief", "grieving", "serious_bad_news"):
            self.new()
            self.run_(tone("a", word, "family"), tone("b", "excited"))
            self.assertTrue(self.held(), word)

    def test_clear_ends_it_and_the_same_news_does_not_bring_it_back(self):
        self.run_(signal("a", "loss"))
        world.clear(self.f, NOON + H)
        self.assertFalse(self.held(NOON + H))
        at = NOON + 1.5 * H
        # The same loss, and a second message about it from before the clear.
        out = self.run_(signal("a", "loss"),
                        signal("b", "loss", channel="messages", ts=NOON + H / 2),
                        signal("w", "good_news", "work", ts=NOON + H), at=at)
        self.assertFalse(self.held(at))
        self.assertEqual(out["skipped"], {"hold_ended": 2})
        self.assertEqual(self.moods(), ["energized"])
        # A loss from after the clear is another one.
        self.run_(signal("c", "loss", ts=NOON + 2 * H), at=NOON + 2 * H)
        self.assertTrue(self.held(NOON + 2 * H))

    def test_new_ids_for_one_loss_do_not_make_it_longer(self):
        for h in range(24):
            at = NOON + h * H
            self.run_(signal(f"id{h}", "loss"), at=at)
            self.assertEqual(self.held(at), h <= 18, h)

    def test_another_label_does_not_bring_it_back(self):
        self.run_(signal("x", "loss"))
        self.run_(signal("x", "serious_health_news", "health_admin"), at=NOON + 17 * H)
        self.assertTrue(self.held(NOON + 17 * H))
        self.assertFalse(self.held(NOON + 18.5 * H))

    def test_newer_word_of_it_starts_the_time_again(self):
        self.run_(signal("a", "loss"))
        self.run_(signal("a", "loss"), signal("b", "loss", ts=NOON + 10 * H),
                  at=NOON + 10 * H)
        self.assertTrue(self.held(NOON + 27 * H))
        self.assertFalse(self.held(NOON + 28.5 * H))

    def test_unopened_news_shows_nothing_until_it_is_opened(self):
        out = self.run_(signal("a", "loss", engaged=False),
                        signal("b", "loss", engaged=False))
        self.assertTrue(out["abstained"])
        self.assertFalse(self.held())
        self.assertEqual(out["skipped"], {"not_opened_yet": 2})
        self.assertNotIn("griev", self.f.reading.read_text() + self.f.log.read_text())
        at = NOON + 24 * H
        self.run_(signal("a", "loss"), at=at)
        self.assertTrue(self.held(at + 17 * H))
        self.assertFalse(self.held(at + 18.5 * H))

    def test_opened_days_later_it_still_holds(self):
        self.run_(signal("a", "loss", engaged=False))
        at = NOON + 40 * H
        out = self.run_(signal("a", "loss"), at=at)
        self.assertEqual(out["skipped"], {})
        self.assertTrue(self.held(at + 17 * H))
        # Old news that was never waiting to be opened is only old.
        self.new()
        self.assertEqual(self.run_(signal("a", "loss"), at=at)["skipped"], {"stale": 1})

    def test_the_count_of_unopened_news_gives_nothing_away(self):
        light = self.run_(signal("a", "good_news", "work", engaged=False))
        self.new()
        self.assertEqual(self.run_(signal("a", "loss", engaged=False)), light)

    def test_a_clock_that_was_ahead_does_not_lose_the_loss(self):
        self.run_(signal("a", "loss", ts=NOON + 30 * H), at=NOON + 30 * H)
        self.run_(signal("a", "loss"))
        self.assertTrue(self.held())

    def test_a_second_loss_opened_after_the_first_hold_still_holds(self):
        self.run_(signal("a", "loss"), signal("b", "loss", ts=NOON - H, engaged=False))
        at = NOON + 19 * H
        self.run_(signal("a", "loss"), at=at)
        self.assertFalse(self.held(at))
        self.run_(signal("b", "loss", ts=NOON - H), at=at)
        self.assertTrue(self.held(at))

    def test_a_copy_they_have_seen_beats_one_they_have_not(self):
        for order in (1, -1):
            self.new()
            both = [signal("a", "loss", engaged=False),
                    signal("a", "loss", channel="messages", strength=0.1)]
            self.run_(*both[::order])
            self.assertTrue(self.held())

    def test_a_clock_that_leaps_ahead_and_back_loses_nothing(self):
        self.run_(signal("a", "loss"))
        for leap in (20 * H, 900 * H):
            self.run_(at=NOON + leap)
            self.assertFalse(self.held(NOON + leap))
            self.assertTrue(self.held(NOON + H), leap)
        # A clear stamped too late does not swallow what comes after it.
        world.clear(self.f, NOON + 10 * H)
        self.run_(signal("b", "loss", ts=NOON + H), at=NOON + H)
        self.assertTrue(self.held(NOON + H))

    def test_opened_unopened_and_opened_again_is_one_loss(self):
        for hours, seen in ((0, True), (1, False), (60, True)):
            self.run_(signal("a", "loss", engaged=seen), at=NOON + hours * H)
        self.assertFalse(self.held(NOON + 60 * H))

    def test_a_wrong_clock_does_not_hold_for_good(self):
        ahead = NOON + 240 * H
        self.run_(signal("a", "loss", ts=ahead), at=ahead)
        self.assertTrue(self.held(ahead))
        self.assertFalse(self.held(NOON))

    def test_a_wild_guess_does_not_hold(self):
        self.assertEqual(self.run_(signal("a", "loss", confidence=0.2))["skipped"],
                         {"too_unsure": 1})
        self.assertFalse(self.held())

    def test_one_bad_signal_does_not_lose_the_loss_beside_it(self):
        bad = [signal("b", "good_news", subject="words"), "text", None, {},
               signal("c", "good_news", topic="Some Person"),
               signal("d", ["good_news"]), signal("e", "good_news", ts=float("nan"))]
        self.run_(*bad, signal("a", "loss"))
        self.assertTrue(self.held())


class Moods(Case):
    def test_nothing_is_a_correct_answer(self):
        out = self.run_()
        self.assertTrue(out["abstained"])
        self.assertEqual(self.reading()["moods"], [])
        self.assertFalse(self.held())

    def test_calendar_and_location_make_no_mood(self):
        self.assertTrue(self.run_(
            {"id": "a", "category": "schedule", "channel": "calendar",
             "kind": "busy", "topic": "work", "ts": NOON}, spot("location_traveling"),
            signal("b", "delay", "travel", "calendar"))["abstained"])
        self.assertFalse(self.run_(
            signal("c", "cancellation", "travel", "calendar"))["abstained"])

    def test_the_same_thing_on_two_channels_counts_once(self):
        self.run_(signal("a", "good_news", "work"),
                  signal("a", "good_news", "work", "tracked"))
        self.assertEqual(self.reading()["moods"], [{"mood": "energized", "weight": 0.5}])
        self.assertEqual(json.loads(self.f.log.read_text())["deduped"], 1)

    def test_a_gather_replaces_the_one_before(self):
        for n in range(4):
            self.run_(signal(f"run{n}", "good_news", "work"))
        self.assertEqual(self.reading()["moods"][0]["weight"], 0.5)

    def test_finer_words_are_passed_on_when_all_agree(self):
        self.run_(tone("a", "angry"))
        self.assertEqual(self.moods(), ["angry"])
        self.run_(tone("a", "angry"), tone("b", "frustrated"))
        self.assertEqual(self.moods(), ["frustrated"])
        self.run_(tone("a", "playful"))
        self.assertEqual(self.moods(), ["playful"])

    def test_a_defect_is_only_passed_on_when_that_is_all_it_was(self):
        self.run_(tone("a", "frustrated", target="defect"))
        self.assertTrue(self.reading()["defect"])
        self.run_(tone("a", "frustrated", target="defect"), tone("b", "angry"))
        self.assertFalse(self.reading()["defect"])

    def test_every_word_of_either_list_is_known(self):
        self.assertLessEqual(set(world.TOPICS.values()), uc.TOPICS)
        self.assertLessEqual(set(world.OUTCOMES.values()), set(uc.OUTCOME_MOODS))
        self.assertLessEqual(set(world.CHANNELS.values()), uc.CHANNELS)
        for kind in world.OUTCOMES:
            self.new()
            self.assertEqual(self.run_(signal("a", kind))["skipped"], {}, kind)
            self.assertFalse(self.run_(signal("a", kind))["abstained"], kind)

    def test_low_initiative_holds_and_a_stale_reading_does_not(self):
        self.run_(tone("a", "tired"), tone("b", "tired", ts=NOON - H),
                  tone("c", "tense", "home"), tone("d", "tense", "home", ts=NOON - H))
        self.assertTrue(self.held())
        self.assertFalse(self.held(NOON + 19 * H))


class Refusals(Case):
    def test_each_rule_skips_one_signal_and_says_why(self):
        good = signal("ok", "good_news", "work")
        cases = [
            ({"ts": NOON - 37 * H}, "stale"), ({"ts": NOON + H}, "future"),
            ({"ts": NOON * 1000}, "future"), ({"ts": True}, "invalid_ts"),
            ({"ts": float("inf")}, "invalid_ts"), ({"ts": None}, "invalid_ts"),
            ({"strength": 1.5}, "invalid_strength"),
            ({"strength": "high"}, "invalid_strength"),
            ({"strength": True}, "invalid_strength"),
            ({"confidence": -0.1}, "invalid_confidence"),
            ({"confidence": float("nan")}, "invalid_confidence"),
            ({"topic": "weather"}, "invalid_topic"),
            ({"topic": "location_away"}, "invalid_topic"),
            ({"channel": "sms"}, "unknown_channel"),
            ({"channel": None}, "unknown_channel"),
            ({"channel": "location"}, "channel_not_for_category"),
            ({"category": "rumor"}, "unknown_category"),
            ({"kind": "jane_doe_result"}, "unknown_outcome_kind"),
            ({"kind": None}, "missing_field"), ({"id": ""}, "invalid_id"),
            ({"engaged": "yes"}, "invalid_field"),
            ({"engaged": 1}, "invalid_field"), ({"engaged": 0}, "invalid_field"),
            ({"target": ["x"]}, "invalid_field"), ({"target": {"a": 1}}, "invalid_field"),
            ({"ts": 10**400}, "invalid_ts"), ({"strength": 10**400}, "invalid_strength"),
            ({"id": "\ud800"}, "invalid_field"), ({"kind": ["loss"]}, "missing_field"),
            ({"note": "x"}, "unknown_field"),
            ({"category": "interaction", "kind": "tone", "channel": "email",
              "mood": "sad"}, "topic_not_mood"),
            ({"category": "interaction", "kind": "tone", "channel": "email",
              "mood": "sad", "affective": "true"}, "topic_not_mood"),
            ({"category": "interaction", "kind": "tone", "channel": "email",
              "mood": "neutral", "affective": True}, "neutral_tone"),
            ({"category": "interaction", "kind": "tone", "channel": "email",
              "mood": ["sad"], "affective": True}, "invalid_interaction"),
        ] + [({"kind": k}, "not_evidence") for k in world.NOT_EVIDENCE]
        for change, reason in cases:
            self.new()
            out = self.run_({**signal("x", "good_news", "work"), **change}, good)
            self.assertEqual(out["skipped"], {reason: 1}, change)
            self.assertFalse(out["abstained"], change)

    def test_the_edges_of_the_window_are_inside_it(self):
        self.assertEqual(self.run_(
            signal("a", "good_news", ts=NOON - 36 * H),
            signal("b", "good_news", ts=NOON + 240))["skipped"], {})

    def test_what_was_refused_never_reaches_the_disk(self):
        self.run_(signal("jane_event", "jane_doe_biopsy"),
                  signal("b", "good_news", "acme_clinic_12_example_st"),
                  spot("acme_clinic_12_example_st"),
                  signal("d", "good_news", "work", "jane_doe_phone"),
                  signal("e", "good_news", "work", subject="jane doe"),
                  signal("jane_loss", "loss", engaged=False),
                  signal("jane_good", "good_news", "work"))
        wrote = "".join(p.read_text() for p in self.f.path.iterdir() if p.is_file())
        for word in ("jane", "biopsy", "acme", "example_st"):
            self.assertNotIn(word, wrote)

    def test_not_a_list_is_refused_and_changes_nothing(self):
        self.run_(signal("a", "loss"))
        before = self.f.state.read_bytes()
        for bad in ('"text"', "{}", "nonsense", "5"):
            self.assertEqual(self.cli("run", "--signals-file", "-", stdin=bad).returncode,
                             2, bad)
        self.assertEqual(self.f.state.read_bytes(), before)
        self.assertTrue(self.held())

    def test_ids_in_the_log_are_keyed_and_stable(self):
        self.run_(signal("a", "good_news", "work"))
        self.run_(signal("a", "good_news", "work"))
        ids = [json.loads(line)["signals"][0]["signal_id"]
               for line in self.f.log.read_text().splitlines()]
        self.assertEqual(ids[0], ids[1])
        self.assertRegex(ids[0], r"^[0-9a-f]{32}$")
        self.f.secret.write_text("ab" * 32)
        self.assertNotEqual(self.f.hash_id("a"), ids[0])
        self.assertEqual(self.f.hash_id("event_1"),
                         __import__("hmac").new(bytes.fromhex("ab" * 32), b"event_1",
                                                "sha256").hexdigest()[:32])


class Files(Case):
    def test_a_lost_state_does_not_lose_the_hold(self):
        ways = {"gone": lambda: self.f.state.unlink(),
                "empty": lambda: self.f.state.write_text("{}")}
        for change in ({"unopened": None}, {"unopened": 5}, {"schema": 2, "holds": []},
                       {"holds": [{"since": NOON}]}, {"holds": None},
                       {"ran_at": "x"}, {"place": {"slug": "x"}}, {"moods": ["sad"]}):
            ways[str(change)] = lambda change=change: self.f.state.write_text(
                json.dumps({**json.loads(self.f.state.read_text()), **change}))
        for since in ("NaN", '"x"', "1" + "0" * 400):
            ways[since[:9]] = lambda since=since: self.f.state.write_text(
                json.dumps(json.loads(self.f.state.read_text())).replace(
                    f'"since": {NOON}', f'"since": {since}'))
        for name, damage in ways.items():
            self.new()
            self.run_(signal("a", "loss"))
            damage()
            self.assertTrue(self.held(NOON + H), name)
            self.assertEqual(self.cli("show", now=NOON + H).returncode, 0, name)
            # Also when another command comes first and moves the file away.
            self.assertEqual(self.cli("places", "add", "x", now=NOON + H).returncode, 0)
            self.run_(signal("b", "loss", "work", engaged=False), at=NOON + H)
            self.assertTrue(self.held(NOON + H), name)
        # What was cleared stays cleared.
        world.clear(self.f, NOON + 2 * H)
        self.f.state.unlink()
        self.run_(signal("a", "loss"), at=NOON + 3 * H)
        self.assertFalse(self.held(NOON + 3 * H))

    def test_a_run_that_breaks_off_does_not_lose_the_hold(self):
        def fail(name):
            real = uc.save_state

            def save(path, data):
                if path.name == name:
                    raise OSError("disk full")
                real(path, data)
            return mock.patch.object(uc, "save_state", side_effect=save)

        full = mock.patch.object(world.Folder, "append", side_effect=OSError)
        for broken in (fail("world.json"), full):
            self.new()
            self.run_()
            with broken, self.assertRaises(OSError):
                self.run_(signal("a", "loss"), at=NOON + 60)
            self.assertTrue(self.held(NOON + 60))
            # A place noted before the next gather does not settle it.
            self.cli("places", "add", "x", now=NOON + 120)
            self.assertIn("run_unfinished",
                          world.outreach(self.f, NOON + 120)["reasons"])
            self.run_(signal("a", "loss"), at=NOON + H)
            self.assertEqual(world.outreach(self.f, NOON + H)["reasons"],
                             ["serious_bad_news"])
            world.clear(self.f, NOON + 2 * H)
            self.assertFalse(self.held(NOON + 2 * H))
        # When the log had it, not even an empty gather forgets it.
        self.new()
        self.run_()
        with fail("world.json"), self.assertRaises(OSError):
            self.run_(signal("a", "loss"), at=NOON + 60)
        self.run_(at=NOON + H)
        self.assertTrue(self.held(NOON + 2 * H))

    def test_the_log_knows_every_hold_and_what_was_unopened(self):
        for n, topic in enumerate(("family", "work", "money")):
            self.run_(*[signal(f"{m}", "loss", t) for m, t in
                        enumerate(("family", "work", "money")[:n + 1])], at=NOON + n)
        self.run_(signal("late", "loss", "home", strength=0.3),
                  signal("mail", "loss", "travel", engaged=False), at=NOON + 10 * H)
        self.f.state.unlink()
        self.cli("places", "add", "x", now=NOON + 20 * H)
        self.assertTrue(self.held(NOON + 27 * H))
        self.run_(signal("mail", "loss", "travel"), at=NOON + 40 * H)
        self.assertTrue(self.held(NOON + 40 * H))

    def test_a_torn_line_costs_only_itself(self):
        self.run_()
        with open(self.f.log, "a") as fh:
            fh.write('{"ts": 1')
        self.run_(signal("a", "loss"))
        self.f.state.write_text("{")
        self.run_()
        self.assertTrue(self.held())

    def test_a_reading_that_is_half_right_holds(self):
        self.run_(signal("a", "loss"))
        good = self.f.reading.read_text()
        data = json.loads(good)
        bad = [json.dumps({**data, "hold": h}) for h in ({}, 0, False, "")]
        bad += [json.dumps({**data, "hold": {"since": NOON, "until": u}})
                for u in (float("nan"), True, 10**400)]
        bad += [json.dumps({**data, "as_of": 10**400}), json.dumps({**data, "schema": 9}),
                json.dumps({**data, "place": []}), "[" * 100_000]
        bad += [json.dumps({k: v for k, v in data.items() if k != gone}) for gone in data]
        for text in bad:
            self.f.reading.write_text(text)
            r = self.cli("gate", now=NOON + H)
            self.assertEqual(r.returncode, 3, text[:80] + r.stderr[-200:])
        self.f.reading.unlink()
        self.assertEqual(self.cli("gate").returncode, 3)
        self.f.reading.write_text(good)
        self.assertEqual(self.cli("gate", now=NOON + 19 * H).returncode, 0)

    def test_a_folder_of_theirs_keeps_its_mode(self):
        home = self.root / "home"
        home.mkdir()
        home.chmod(0o755)  # mkdir's own mode is cut down by a strict umask
        (home / "notes.txt").write_text("x")
        with world.Folder(home).locked():
            pass
        self.assertEqual(stat.S_IMODE(home.stat().st_mode), 0o755)
        self.assertEqual(stat.S_IMODE((home / "world.lock").stat().st_mode), 0o600)

    def test_a_damaged_reading_holds(self):
        self.run_(signal("a", "good_news", "work"))
        for bad in ('{"mood', "[]", "{}", ""):
            self.f.reading.write_text(bad)
            got = world.outreach(self.f, NOON)
            self.assertEqual(got["reasons"], ["reading_unreadable"], bad)
            self.assertEqual(self.cli("gate").returncode, 3)

    def test_the_next_run_keeps_a_hold_the_damaged_file_lost(self):
        for bad in ('{"holds": [{', '{"holds": [{"since": "x"}]}', "[]"):
            self.new()
            self.run_(signal("a", "loss"))
            self.f.state.write_text(bad)
            self.run_(at=NOON + H)
            self.assertTrue(self.held(NOON + H), bad)
            self.assertFalse(self.held(NOON + 19 * H))
            self.assertTrue(self.f.state.with_suffix(".unreadable").exists())

    def test_damage_does_not_bring_back_what_was_cleared(self):
        self.run_(signal("a", "loss"))
        world.clear(self.f, NOON + H)
        self.f.state.write_text("{")
        self.run_(signal("a", "loss"), at=NOON + 2 * H)
        self.assertFalse(self.held(NOON + 2 * H))

    @unittest.skipIf(os.name == "nt", "modes are for POSIX")
    def test_everything_is_private(self):
        self.add_place("library")
        self.f.config.write_text(json.dumps({"watch": {}}))
        self.f.config.chmod(0o600)
        self.assertEqual(self.cli("run", "--signals-file", "-", stdin=json.dumps(
            [signal("a", "loss"), spot("library")])).returncode, 0)
        self.cli("changed", "--begin")
        self.assertEqual(stat.S_IMODE(self.f.path.stat().st_mode), 0o700)
        for p in self.f.path.iterdir():
            if p.name != "world.lock":  # empty
                self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600, p.name)

    def test_the_reading_says_no_topic_name_or_place(self):
        self.add_place("the_blue_library", name="Blue Library", people=["Ada"])
        self.run_(signal("a", "bad_news", "money"), spot("the_blue_library"))
        got = self.reading()
        self.assertEqual(set(got), {"schema", "as_of", "moods", "defect", "hold",
                                    "place", "problems"})
        self.assertEqual(set(got["place"]), {"seen_at", "until", "rules"})
        for word in ("money", "library", "Library", "Ada", "20.0"):
            self.assertNotIn(word, self.f.reading.read_text())

    def test_what_is_printed_names_no_mood(self):
        out = self.cli("run", "--signals-file", "-",
                       stdin=json.dumps([signal("a", "rejection", "money")])).stdout
        out += self.cli("show").stdout + self.cli("gate").stdout
        self.assertNotRegex(out, r"\bsad\b|money|rejection")

    def test_it_will_not_keep_its_files_in_this_repo(self):
        with self.assertRaises(uc.Refused):
            world.Folder(ROOT / "world")
        with self.assertRaises(uc.Refused):
            world.Folder(ROOT)

    def test_two_writers_at_once_lose_nothing(self):
        self.add_place("library")
        jobs = [subprocess.Popen(
            [sys.executable, str(ROOT / "scripts/world.py"), "--dir",
             str(self.f.path), "places", "observe", "--dwell-min", "1"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True)
            for _ in range(12)]
        for job in jobs:
            job.stdin.write(json.dumps(LIBRARY))
            job.stdin.close()
        self.assertEqual([job.wait() for job in jobs], [0] * 12)
        self.assertEqual(pl.load(self.f.places)[0]["visit_count"], 12)


class Places(Case):
    def test_a_place_asks_for_quiet_for_seven_hours_at_most(self):
        self.add_place("library")
        self.run_(spot("library"), spot("creative"))
        self.assertEqual(world.outreach(self.f, NOON + H)["reasons"],
                         ["place_protect_time"])
        self.assertFalse(self.held(NOON + 7.5 * H))

    def test_rules_that_ask_for_nothing_hold_nothing(self):
        self.add_place("shop", "store", ("errand_mode", "brief"))
        self.run_(spot("shop"))
        self.assertFalse(self.held())
        self.assertEqual(self.reading()["place"]["rules"], ["errand_mode"])

    def test_the_newest_reading_says_where_they_are(self):
        self.add_place("library")
        self.run_(spot("library", NOON - 5 * H), spot("location_traveling"))
        self.assertFalse(self.held())
        # An old reading in a new run is still old.
        self.run_(spot("library", NOON - 30 * H))
        self.assertFalse(self.held())
        # A visit noted after the run counts over what the run read.
        self.run_(spot("location_traveling"))
        self.cli("places", "observe", "--dwell-min", 5, stdin=json.dumps(LIBRARY),
                 now=NOON + H)
        self.assertTrue(self.held(NOON + H))
        # And being seen somewhere unknown ends it.
        self.cli("places", "observe", "--dwell-min", 5,
                 stdin='{"lat": 50, "lon": 60}', now=NOON + 2 * H)
        self.assertFalse(self.held(NOON + 2 * H))

    def test_a_run_with_no_location_keeps_the_last_visit(self):
        self.add_place("library", last_seen_ts=NOON - H)
        self.run_()
        self.assertTrue(self.held())
        self.run_(spot("location_away"))
        self.assertFalse(self.held())

    def test_a_clinic_is_never_named_outside_the_registry(self):
        self.add_place("acme_dental", "medical", ("do_not_interrupt",))
        self.run_(spot("acme_dental"))
        self.assertTrue(self.held())
        for p in self.f.path.iterdir():
            if p.name != "places.json":
                self.assertNotIn("acme", p.read_text(), p.name)
        self.assertIn(pl.MEDICAL, self.f.state.read_text())

    def test_a_damaged_registry_holds_and_says_so(self):
        for bad in ("{", '{"places": [{"slug": "x"}]}', "[]",
                    '{"places": [{"slug": "a", "kind": "place", "category": "other",'
                    ' "status": "active", "radius_m": null}]}'):
            self.new()
            self.f.places.write_text(bad)
            self.run_(signal("a", "good_news", "work"))
            self.assertEqual(world.outreach(self.f, NOON)["reasons"],
                             ["places_unreadable"])
            r = self.cli("places", "list")
            self.assertEqual((r.returncode, self.f.places.read_text()), (2, bad))

    def test_a_place_made_medical_later_is_forgotten_by_name(self):
        for args in (("recategorize", "acme", "--category", "medical"),
                     ("rename", "acme", "--to", "acme_clinic", "--category", "medical")):
            self.new()
            self.add_place("acme", rules=("do_not_interrupt",))
            loc = self.root / "loc.json"
            loc.write_text(json.dumps(LIBRARY))
            self.f.config.write_text(json.dumps({"watch": {"place": str(loc)}}))
            self.cli("changed", "--commit")
            self.run_(spot("acme"))
            self.assertEqual(self.cli("places", *args).returncode, 0)
            self.assertTrue(self.held())
            self.run_(spot(args[3] if args[0] == "rename" else "acme"), at=NOON + 60)
            for p in self.f.path.iterdir():
                if p.name != "places.json":
                    self.assertNotIn("acme", p.read_text(), p.name)

    def test_what_changes_in_the_registry_changes_what_is_held(self):
        self.add_place("library")
        self.run_(spot("library"))
        self.cli("places", "rename", "library", "--to", "reading_room")
        self.assertTrue(self.held())
        self.cli("places", "delete", "reading_room")
        self.assertFalse(self.held())
        self.new()
        self.add_place("acme", "medical", ("do_not_interrupt",))
        self.run_(spot("acme"))
        self.cli("places", "delete", "acme")
        self.assertFalse(self.held())
        # It stays deleted, and a visit there ends the place before it.
        self.assertEqual(self.cli("places", "rename", "acme", "--to", "b").returncode, 2)
        self.add_place("library", at={"lat": 11.0, "lon": 21.0})
        self.run_(spot("library"), at=NOON + 60)
        self.assertTrue(self.held(NOON + 60))
        self.cli("places", "observe", "--dwell-min", 5, stdin=json.dumps(LIBRARY),
                 now=NOON + 120)
        self.assertFalse(self.held(NOON + 120))

    def test_clear_leaves_the_place_too_and_starts_nothing(self):
        self.add_place("library")
        at = json.dumps(LIBRARY)
        self.cli("places", "observe", "--dwell-min", 5, stdin=at, now=NOON - 2 * H)
        self.assertTrue(self.held())
        world.clear(self.f, NOON)
        self.assertFalse(self.held())
        self.cli("places", "observe", "--dwell-min", 5, stdin=at, now=NOON + H)
        self.run_(spot("location_traveling", NOON + 2 * H), at=NOON + 2 * H)
        self.assertFalse(self.held(NOON + 2 * H))
        # A run without a location does not send them back there.
        self.run_(at=NOON + 3 * H)
        self.assertFalse(self.held(NOON + 3 * H))

    def test_a_visit_stamped_in_the_future_neither_holds_nor_hides_one(self):
        self.add_place("gym", rules=("do_not_interrupt",))
        self.add_place("library", at={"lat": 11.0, "lon": 21.0})
        self.cli("places", "observe", "--dwell-min", 5, stdin=json.dumps(LIBRARY),
                 now=NOON + 240 * H)
        self.assertFalse(self.held())
        self.run_(spot("library"))
        self.assertEqual(world.outreach(self.f, NOON)["reasons"], ["place_protect_time"])

    def test_a_place_called_home_does_not_hide_the_library(self):
        self.add_place("library")
        self.add_place("home", "home", ())
        self.run_(spot("library"), spot("home"))
        self.assertTrue(self.held())

    def test_options_that_would_be_dropped_are_refused(self):
        self.assertEqual(self.cli("places", "add", "a", "--implications",
                                  "protect_time").returncode, 0)
        for args in (("add", "location_away"), ("add", "work"),
                     ("add", "b", "--implications", "do_not_distrub"),
                     ("add", "b", "--implications", "protect-time"),
                     ("add", "b", "--implications", "10.125 20.5"),
                     ("add", "b", "--to", "c"), ("delete", "a", "--name", "x"),
                     ("list", "--category", "medical"), ("recategorize", "a")):
            r = self.cli("places", *args)
            self.assertEqual((r.returncode, r.stdout), (2, ""), args)
        shown = json.loads(self.cli("places", "add", "b", "--implications",
                                    "with_friends").stdout)
        self.assertFalse(shown["asks_for_quiet"])
        # The owner's own words stay in the registry.
        self.add_place("c", rules=("protect_time", "dr_smith"), at=None)
        self.run_(spot("c"))
        self.assertTrue(self.held())
        for p in self.f.path.iterdir():
            self.assertEqual("smith" in p.read_text(), p.name == "places.json", p.name)

    def test_odd_arguments_are_refused(self):
        self.run_(signal("a", "loss"))
        self.assertEqual(self.cli("gate", now="nan").returncode, 2)
        self.f.begun.write_text(json.dumps({"begun_at": NOON, "fingerprint": 5}))
        self.assertEqual(self.cli("changed", "--commit").returncode, 0)
        self.f.config.write_text('{"watch": {"mail": "~nosuch/x"}}')
        self.assertEqual(self.cli("changed").returncode, 0)

    def test_numbers_that_would_break_the_file_are_refused(self):
        self.add_place("library")
        for bad in ("inf", "NaN", "-inf", "-1", "1e300"):
            r = self.cli("places", "observe", f"--dwell-min={bad}",
                         stdin=json.dumps(LIBRARY))
            self.assertEqual(r.returncode, 2, bad)
            self.assertEqual(self.cli("places", "add", "spot",
                                      f"--radius-m={bad}").returncode, 2, bad)
        self.assertEqual(self.cli("places", "list").returncode, 0)

    def test_coordinates_come_in_on_stdin_only_and_never_go_out(self):
        self.cli("places", "add", "library", "--category", "leisure")
        for args in (["resolve", "--lat", "10.125", "--lon", "20.5"],
                     ["resolve", "--lat=10.125"], ["confirm", "library", "--lon=20.5"]):
            r = self.cli("places", *args)
            self.assertEqual(r.returncode, 2)
            self.assertNotIn("10.125", r.stdout + r.stderr)
        point = '{"lat": 10.125, "lon": 20.5}'
        said = ""
        for args in (["confirm", "library"], ["resolve"], ["show", "library"], ["list"],
                     ["observe", "--dwell-min", "5"]):
            r = self.cli("places", *args, stdin=point)
            self.assertEqual(r.returncode, 0, r.stderr)
            said += r.stdout + r.stderr
        for bad in ("", "x", '{"lat": 10.125}', '{"lat": "10.125", "lon": 20.5}',
                    '{"lat": 910.125, "lon": 20.5}', "[10.125, 20.5]",
                    '{"lat": 10.125, "lon": 20.5, "name": "x"}'):
            r = self.cli("places", "resolve", stdin=bad)
            self.assertEqual(r.returncode, 2, bad)
            said += r.stdout + r.stderr
        said += self.f.reading.read_text()
        self.assertNotIn("10.125", said)
        self.assertNotIn("20.5", said)

    def test_coordinates_typed_by_mistake_are_not_repeated(self):
        self.add_place("library", at=None)
        for args in (("confirm", "library", "10.125", "20.5"),
                     ("confirm", "library", "--at", "10.125,20.5"),
                     ("confirm", "library", "--point=10.125,20.5"),
                     ("add", "b", "--radius-m", "10.125,20.5"),
                     ("add", "b", "--name", "10.125,20.5"),
                     ("add", "b", "--activity", "at 10.125 / 20.543")):
            r = self.cli("places", *args)
            self.assertEqual(r.returncode, 2, args)
            self.assertNotRegex(r.stdout + r.stderr, r"10\.1|20\.5|125", args)

    def test_a_new_spot_becomes_a_candidate_until_it_is_named(self):
        for n in range(3):
            r = self.cli("places", "observe", "--dwell-min", 10,
                         stdin='{"lat": 10.0005, "lon": 20}', now=NOON + n * H)
        got = json.loads(r.stdout)
        self.assertEqual((got["slug"], got["naming_ready"]), ("place_1", True))
        self.assertEqual(got["visit_count"], 3)
        got = json.loads(self.cli("places", "rename", "place_1", "--to", "cafe",
                                  "--name", "Cafe").stdout)
        self.assertEqual((got["slug"], got["status"]), ("cafe", "active"))

    def test_a_deleted_place_is_not_learned_again(self):
        self.add_place("library")
        self.cli("places", "delete", "library")
        got = json.loads(self.cli("places", "observe", "--dwell-min", 10,
                                  stdin=json.dumps(LIBRARY)).stdout)
        self.assertEqual(got["status"], "deleted")
        self.assertEqual(len(pl.load(self.f.places)), 1)
        for args in (["add", "library"], ["confirm", "library"]):
            self.assertEqual(self.cli("places", *args,
                                      stdin=json.dumps(LIBRARY)).returncode, 2)

    def test_meaning_wins_then_the_nearest(self):
        near, far = pl.new("near"), pl.new("far", "meaning")
        pl.locate(near, (10, 20))
        pl.locate(far, (10.001, 20))
        self.assertEqual(pl.resolve([near, far], (10, 20))["slug"], "far")
        self.assertIsNone(pl.resolve([near, far], (11, 20)))
        self.assertAlmostEqual(pl.meters((0, 0), (0, 1)), 111_195, delta=1)


class Changed(Case):
    def setUp(self):
        super().setUp()
        self.add_place("library")
        for name in ("place", "mail", "calendar", "conversation"):
            (self.root / name).write_text("0")
        (self.root / "place").write_text(json.dumps(LIBRARY))
        self.f.config.write_text(json.dumps({"watch": {
            n: str(self.root / n) for n in ("place", "mail", "calendar",
                                            "conversation")}}))

    def look(self, *args, now=NOON):
        r = self.cli("changed", *args, now=now)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_each_source_moves_its_own_name(self):
        self.assertEqual(self.look()["moved"], ["baseline"])
        self.assertEqual(self.look("--commit")["fingerprint"]["place"], "library")
        self.assertFalse(self.look()["changed"])
        for name, text in (("place", '{"latitude": 11, "lng": 21}'),
                           ("mail", '{"count": 4}'), ("calendar", "new"),
                           ("conversation", "longer")):
            (self.root / name).write_text(text)
            self.assertEqual(self.look()["moved"], [name])
            self.look("--commit")
        self.assertFalse(self.look()["changed"])

    def test_mail_during_a_gather_wakes_the_next_one(self):
        (self.root / "mail").write_text('{"count": 3}')
        self.look("--begin")
        (self.root / "mail").write_text('{"count": 4}')
        self.look("--commit", now=NOON + 300)
        self.assertEqual(self.look(now=NOON + 400)["moved"], ["mail"])
        # A gather that died long ago does not set the mark for this one.
        self.look("--begin", now=NOON + 500)
        (self.root / "mail").write_text('{"count": 9}')
        self.look("--commit", now=NOON + 500 + 4 * H)
        self.assertFalse(self.look(now=NOON + 600 + 4 * H)["changed"])

    def test_missing_files_are_unknown_and_stay_so(self):
        for name in ("place", "mail", "calendar", "conversation"):
            (self.root / name).unlink()
        got = self.look("--commit")
        self.assertEqual(set(got["fingerprint"].values()), {"unknown"})
        self.assertFalse(self.look()["changed"])
        self.assertIsNone(got["world_state_age_secs"])
        self.run_()
        self.assertEqual(self.look(now=NOON + 90)["world_state_age_secs"], 90)

    def test_a_clinic_is_not_named_and_a_bad_config_is_refused(self):
        places = pl.load(self.f.places)
        places[0].update(slug="acme_dental", category="medical")
        pl.save(self.f.places, places)
        self.assertEqual(self.look()["fingerprint"]["place"], pl.MEDICAL)
        for bad in ("{", '{"watch": {"other": "x"}}', '{"watch": {"mail": 5}}'):
            self.f.config.write_text(bad)
            self.assertEqual(self.cli("changed").returncode, 2, bad)


class Docs(Case):
    """references/world.md shows input that runs and output that is real."""

    def examples(self):
        text = (ROOT / "references/world.md").read_text()
        return [json.loads(b.split("```")[0]) for b in text.split("```json")[1:]]

    def test_the_examples_are_true(self):
        signals, config, reading = self.examples()
        out = self.run_(*signals, at=1772462000)
        self.assertEqual((out["used"], out["skipped"]), (2, {}))
        self.f.config.write_text(json.dumps(config))
        self.assertEqual(self.cli("changed").returncode, 0)
        self.add_place("library")
        self.run_(signal("a", "loss"), spot("library"))
        got = self.reading()
        self.assertEqual(set(got), set(reading))
        for part in ("hold", "place"):
            self.assertEqual(set(got[part]), set(reading[part]))
            start = "since" if part == "hold" else "seen_at"
            self.assertEqual(got[part]["until"] - got[part][start],
                             reading[part]["until"] - reading[part][start])

    def test_it_names_every_command(self):
        text = (ROOT / "references/world.md").read_text()
        for word in ("run", "gate", "show", "clear", "changed", "places"):
            self.assertIn(f"world.py --dir ~/agent/world {word}", text)


class Repo(unittest.TestCase):
    """This repo is public. An owner's places and readings are not."""

    def tracked(self):
        try:
            got = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"],
                                 cwd=ROOT, capture_output=True, text=True, check=True)
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("not a git checkout")
        return [ROOT / name for name in got.stdout.splitlines()]

    def test_no_private_file_is_in_it(self):
        private = {"places.json", "reading.json", "world.json", "world.jsonl",
                   "baseline.json", "begun.json", ".hash_secret", "daily.json",
                   "context_state.json", ".env"}
        self.assertEqual([p.name for p in self.tracked() if p.name in private], [])
        ignored = (ROOT / ".gitignore").read_text().splitlines()
        self.assertIn("places.json", ignored)

    def test_no_coordinates_are_in_it(self):
        # A real position has at least three decimals on both numbers.
        found = re.compile(r'"?lat\w*"?\s*[:=]\s*-?\d+\.\d{3,}')
        for p in self.tracked():
            if p.suffix in (".py", ".md", ".json", ".yml") and p.name != "test_world.py":
                self.assertIsNone(found.search(p.read_text()), p.name)


if __name__ == "__main__":
    unittest.main()
