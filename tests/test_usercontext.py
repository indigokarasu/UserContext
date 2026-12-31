#!/usr/bin/env python3
"""Tests for scripts/usercontext.py. Run: python3 -m unittest discover tests"""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import usercontext as uc

NOW = 1_800_000_000.0


def sig(**kw):
    base = {"id": "s1", "ts": NOW - 3600, "kind": "outcome",
            "channel": "messages", "topic": "work", "mood": "tense",
            "strength": 0.8, "confidence": 0.9, "engaged": True,
            "affective": True}
    base.update(kw)
    return base


class Validation(unittest.TestCase):
    def test_unknown_field_refuses_whole_batch(self):
        with self.assertRaises(uc.Refused):
            uc.validate_signals([sig(), sig(id="s2", body="hello")])

    def test_coordinate_and_health_fields_refused(self):
        for field in ("lat", "lon", "address", "diagnosis", "sleep_hours"):
            with self.assertRaises(uc.Refused):
                uc.validate_signals([sig(**{field: 1})])

    def test_context_kind_cannot_carry_mood(self):
        with self.assertRaises(uc.Refused):
            uc.validate_signals([sig(kind="schedule", channel="calendar")])
        with self.assertRaises(uc.Refused):
            uc.validate_signals([sig(kind="location", channel="location")])

    def test_state_joins_only_from_owner_or_landed_change(self):
        with self.assertRaises(uc.Refused):
            uc.validate_state_record({"slug": "x", "source": "inferred"})
        ok = uc.validate_state_record({"slug": "job_search",
                                       "source": "owner_said"})
        self.assertEqual(ok["status"], "active")

    def test_snapshot_refuses_address(self):
        with self.assertRaises(uc.Refused):
            uc.validate_snapshot({"place_category": "123 Main St"})


class Aggregation(unittest.TestCase):
    def test_calendar_alone_creates_no_dimension(self):
        signals = uc.validate_signals([
            sig(id="c1", kind="schedule", channel="calendar", mood=None),
            sig(id="c2", kind="location", channel="location", mood=None),
        ])
        dims, _ = uc.aggregate(signals, NOW)
        self.assertEqual(dims, [])

    def test_thin_signal_abstains(self):
        signals = uc.validate_signals([sig(strength=0.2, confidence=0.3)])
        dims, _ = uc.aggregate(signals, NOW)
        self.assertEqual(dims, [])
        self.assertTrue(uc.forecast(dims, [])["abstained"])

    def test_single_signal_capped(self):
        signals = uc.validate_signals([sig(strength=1.0, confidence=1.0)])
        dims, _ = uc.aggregate(signals, NOW)
        self.assertLessEqual(dims[0]["confidence"], uc.SINGLE_CAP)

    def test_dedup_by_id(self):
        signals = uc.validate_signals([sig(), sig()])
        dims, skipped = uc.aggregate(signals, NOW)
        self.assertEqual(skipped, 1)
        self.assertEqual(len(dims), 1)

    def test_transactional_email_not_evidence(self):
        signals = uc.validate_signals([
            sig(channel="email", affective=False, strength=1.0)])
        dims, skipped = uc.aggregate(signals, NOW)
        self.assertEqual(dims, [])
        self.assertEqual(skipped, 1)

    def test_same_topic_conflict_penalized(self):
        both = uc.validate_signals([
            sig(id="a", mood="tense"), sig(id="b", mood="relieved")])
        dims, _ = uc.aggregate(both, NOW)
        solo, _ = uc.aggregate(uc.validate_signals([sig(id="a")]), NOW)
        tense = next(d for d in dims if d["mood"] == "tense")
        self.assertLess(tense["confidence"], solo[0]["confidence"])


class Forecast(unittest.TestCase):
    def dims(self, mood="tense", conf=0.6):
        return [{"mood": mood, "topic": "work", "confidence": conf,
                 "sources": ["messages"]}]

    def test_states_alone_create_no_forecast(self):
        states = [uc.validate_state_record(
            {"slug": "money_stress", "source": "owner_said",
             "register_effects": ["cost_up_front"]})]
        fc = uc.forecast([], states)
        self.assertTrue(fc["abstained"])
        self.assertEqual(fc["active_states"], ["money_stress"])

    def test_state_guidance_joins_live_forecast(self):
        states = [uc.validate_state_record(
            {"slug": "money_stress", "source": "owner_said",
             "register_effects": ["cost_up_front"]})]
        fc = uc.forecast(self.dims(), states)
        self.assertIn("cost_up_front", fc["guidance"])
        self.assertGreater(fc["axes"]["stress_load"], 0.5)

    def test_warmth_and_play_off_during_grief_and_correction(self):
        fc = uc.forecast(self.dims("grieving", 0.7), [])
        self.assertNotIn("play_back", fc["guidance"])
        self.assertIn("presence_only", fc["guidance"])
        fc = uc.forecast(self.dims("connected", 0.7), [],
                         correction_in_progress=True)
        self.assertNotIn("play_back", fc["guidance"])


class Gates(unittest.TestCase):
    def test_vehicle_key_absent_skips_vehicle(self):
        out = uc.now_gates({"vehicle_key": "absent", "driving": "yes",
                            "vehicle_field_age_s": 60,
                            "location_age_s": 60})
        self.assertFalse(out["vehicle_read_allowed"])
        self.assertFalse(out["driving_now"])

    def test_vehicle_key_unknown_is_not_absent(self):
        out = uc.now_gates({"vehicle_key": "unknown", "driving": "yes",
                            "vehicle_field_age_s": 60,
                            "location_age_s": 60})
        self.assertTrue(out["vehicle_read_allowed"])
        self.assertTrue(out["driving_now"])

    def test_driving_speed_overrides_absent_key(self):
        out = uc.now_gates({"vehicle_key": "absent",
                            "phone_moving_driving_speed": True,
                            "location_age_s": 60})
        self.assertTrue(out["vehicle_read_allowed"])

    def test_stale_fields_do_not_support_driving_now(self):
        out = uc.now_gates({"vehicle_key": "strong", "driving": "yes",
                            "vehicle_field_age_s": 7200,
                            "location_age_s": 60})
        self.assertFalse(out["driving_now"])

    def test_other_person_event_is_not_owner_activity(self):
        out = uc.now_gates({"event_ownership": "other",
                            "event_relation": "near_event",
                            "location_age_s": 60})
        self.assertEqual(out["activity_attribution"], "waiting_or_driving")

    def test_at_destination_suppresses_leave_by(self):
        out = uc.now_gates({"at_destination": True, "location_age_s": 60})
        self.assertFalse(out["leave_by_allowed"])

    def test_proactive_hold_and_stale_forecast(self):
        state = uc.build_state(
            uc.validate_signals([sig(mood="grieving", strength=1.0)]),
            [], NOW)
        self.assertEqual(uc.proactive_gate(state, NOW)["decision"], "hold")
        later = NOW + 24 * 3600
        self.assertEqual(uc.decayed_confidence(state, later), 0.0)
        self.assertIn("abstained", uc.narrate_line(state, later))


class MomentFlags(unittest.TestCase):
    """Bad news and corrections, through the same commands an agent runs."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.state = self.dir / "state.json"

    def run_cli(self, *args, now=NOW):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = uc.main(["--state", str(self.state), "--now", str(now), *args])
        return rc, out.getvalue()

    def send(self, cmd, flag, payload, now=NOW):
        path = self.dir / "in.json"
        path.write_text(json.dumps(payload))
        return self.run_cli(cmd, flag, str(path), now=now)

    def now(self, now=NOW, **snapshot):
        return self.send("now", "--snapshot-file", snapshot, now=now)

    def playful(self):
        self.send("update", "--signals-file", [sig(mood="connected")])
        self.assertIn("play_back", self.run_cli("narrate")[1])

    def test_each_flag_stops_play_and_holds_outreach(self):
        for flag in ("serious_bad_news", "correction_in_progress"):
            with self.subTest(flag):
                self.playful()
                self.now(**{flag: True})
                for cmd in ("narrate", "summary"):
                    line = self.run_cli(cmd)[1]
                    self.assertNotIn("play_back", line)
                    self.assertIn("presence_only", line)
                rc, out = self.run_cli("gate", "--kind", "proactive")
                self.assertEqual(rc, 3)
                self.assertIn(flag, out)
                self.assertEqual(self.run_cli("gate", "--kind", "reply")[0], 0)
                self.now(**{flag: False})
                self.assertIn("play_back", self.run_cli("narrate")[1])

    def test_flag_holds_with_no_forecast(self):
        self.now(serious_bad_news=True)
        self.assertIn("presence_only", self.run_cli("narrate")[1])
        self.assertEqual(self.run_cli("gate", "--kind", "proactive")[0], 3)

    def test_flag_survives_update_and_unrelated_snapshot(self):
        self.now(serious_bad_news=True)
        self.send("update", "--signals-file", [sig(mood="connected")])
        self.now(location_age_s=5)
        self.assertNotIn("play_back", self.run_cli("narrate")[1])

    def test_flags_expire(self):
        self.now(serious_bad_news=True, correction_in_progress=True)
        gate = lambda h: json.loads(self.run_cli(
            "gate", "--kind", "proactive", now=NOW + h * 3600)[1])["reasons"]
        self.assertEqual(gate(2), ["serious_bad_news"])
        self.assertEqual(gate(19), [])

    def test_text_flag_refused(self):
        self.assertEqual(self.now(serious_bad_news="false")[0], 2)


class FixedVocabularies(unittest.TestCase):
    def test_free_state_slugs_refused(self):
        for slug in ("cancer_diagnosis", "jane_doe_divorce", "x"):
            with self.subTest(slug), self.assertRaises(uc.Refused):
                uc.validate_state_record({"slug": slug, "source": "owner_said"})

    def test_other_text_fields_refused(self):
        for field, value in (("closes_when", "chemo_ends"),
                             ("status", "has flu"), ("since", "1234-ab cd")):
            with self.subTest(field), self.assertRaises(uc.Refused):
                uc.validate_state_record({"slug": "job_search",
                                          "source": "owner_said", field: value})

    def test_address_slug_refused(self):
        with self.assertRaises(uc.Refused):
            uc.validate_snapshot({"place_category": "123_main_st"})
        uc.validate_snapshot({"place_category": "home"})

    def test_older_stored_slug_never_printed_and_close_removes_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            old = {"slug": "cancer_diagnosis", "status": "active",
                   "source": "owner_said", "register_effects": []}
            path.write_text(json.dumps(uc.build_state(
                uc.validate_signals([sig()]), [old], NOW)))
            line = uc.summary_markdown(uc.load_state(path), NOW)
            self.assertNotIn("cancer", line)
            self.assertIn("unlisted", line)
            # As 3.3.0 wrote it: the raw slug inside the stored forecast too.
            raw = json.loads(path.read_text())
            raw["forecast"]["active_states"] = ["cancer_diagnosis"]
            path.write_text(json.dumps(raw))
            for args in (["narrate"], ["show", "--depth", "week"]):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    uc.main(["--state", str(path), "--now", str(NOW), *args])
                self.assertNotIn("cancer", out.getvalue())
            with contextlib.redirect_stdout(io.StringIO()):
                uc.main(["--state", str(path), "--now", str(NOW),
                         "state", "close", "cancer_diagnosis"])
            self.assertNotIn("cancer", path.read_text())


class WeekView(unittest.TestCase):
    def build(self, *signals):
        return uc.build_state(uc.validate_signals(list(signals)), [], NOW)

    def test_signals_from_two_days_ago_count_in_week_not_day(self):
        state = self.build(*(sig(id=f"s{i}", ts=NOW - 48 * 3600,
                                 strength=1.0, confidence=1.0)
                             for i in range(3)))
        self.assertEqual(state["day"]["dimensions"], [])
        self.assertEqual(state["week"]["dimensions"][0]["mood"], "tense")
        self.assertFalse(state["week"]["forecast"]["abstained"])

    def test_signals_past_the_week_do_not_count(self):
        state = self.build(sig(ts=NOW - 8 * 24 * 3600))
        self.assertEqual(state["week"]["dimensions"], [])

    def test_schedule_ahead_is_counted_by_window(self):
        def event(i, days, **kw):
            return sig(id=i, ts=NOW + days * 86400, kind="schedule",
                       channel="calendar", topic="travel", mood=None, **kw)
        state = self.build(event("a", 1), event("a", 1), event("b", 5),
                           event("c", 9))
        self.assertEqual(state["day"]["ahead"], {"schedule:travel": 1})
        self.assertEqual(state["week"]["ahead"], {"schedule:travel": 2})
        self.assertEqual(state["skipped"], 0)

    def test_future_mood_is_not_evidence(self):
        state = self.build(sig(ts=NOW + 86400))
        self.assertEqual(state["week"]["ahead"], {})
        self.assertEqual(state["week"]["dimensions"], [])
        self.assertEqual(state["skipped"], 1)


class Findings(unittest.TestCase):
    """What a signal is worth, and what is kept between batches."""

    def dims(self, *signals):
        return uc.aggregate(uc.validate_signals(list(signals)), NOW)[0]

    def test_named_outcome_in_email_counts_and_sets_the_mood(self):
        dims = self.dims(sig(channel="email", affective=False, mood=None,
                             outcome="rejection"))
        self.assertEqual(dims[0]["mood"], "sad")

    def test_unseen_outcome_moves_nothing(self):
        self.assertEqual(self.dims(sig(engaged=False)), [])
        self.assertEqual(len(self.dims(sig(engaged=None))), 1)

    def test_everyday_mood_words_are_mapped(self):
        self.assertEqual(self.dims(sig(mood="dejected"))[0]["mood"], "sad")

    def test_text_booleans_and_wordy_matters_refused(self):
        for bad in ({"affective": "false"}, {"engaged": "no"},
                    {"matter": "divorce"}, {"outcome": "receipt"}):
            with self.subTest(bad), self.assertRaises(uc.Refused):
                uc.validate_signals([sig(**bad)])

    def test_conflict_does_not_depend_on_order(self):
        a, b = sig(id="a", mood="tense"), sig(id="b", mood="relieved")
        strengths = lambda dims: {d["mood"]: d["confidence"] for d in dims}
        self.assertEqual(strengths(self.dims(a, b)), strengths(self.dims(b, a)))

    def test_later_signal_takes_over_the_matter(self):
        dims = self.dims(sig(id="a", mood="anxious", ts=NOW - 20 * 3600),
                         sig(id="b", mood="relieved", ts=NOW - 10 * 3600))
        self.assertEqual([d["mood"] for d in dims], ["relieved"])

    def test_kindness_does_not_count_against_grief_or_serious_news(self):
        for outcome, mood in (("loss", "grieving"), ("serious_bad_news", "sad")):
            hard = sig(id="a", mood=None, outcome=outcome, strength=1.0)
            alone = self.dims(hard)[0]
            for later in (0, 1800):
                kind = [sig(id=f"k{n}", mood=None, outcome=o, ts=NOW - 3600 + later)
                        for n, o in enumerate(("support_received", "friend_reached_out"))]
                dims = self.dims(*kind, hard)
                self.assertEqual(dims[0]["mood"], mood)
                self.assertEqual(dims[0]["confidence"], alone["confidence"])

    def test_good_news_elsewhere_does_not_crowd_out_grief(self):
        good = [sig(id=f"g{n}{t}", mood="proud", topic=t, strength=1.0, ts=NOW - n)
                for t in ("work", "money", "creative", "home") for n in range(3)]
        dims = self.dims(*good, sig(id="a", mood=None, outcome="loss",
                                    topic="family", ts=NOW - 10 * 3600))
        self.assertEqual((len(dims), dims[0]["mood"]), (3, "grieving"))

    def test_relief_about_the_same_thing_turns_serious_news_but_not_grief(self):
        relief = sig(id="b", mood="relieved", ts=NOW - 60)
        for outcome, left in (("serious_bad_news", {"relieved"}),
                              ("loss", {"relieved", "grieving"})):
            dims = self.dims(sig(id="a", mood=None, outcome=outcome), relief)
            self.assertEqual({d["mood"] for d in dims}, left)

    def test_no_play_while_the_strongest_mood_is_a_bad_one(self):
        fc = uc.forecast(self.dims(
            sig(id="a", mood="sad", strength=1.0), sig(id="b", mood="sad"),
            sig(id="c", mood="connected", topic="friends")), [])
        self.assertNotIn("play_back", fc["guidance"])

    def test_batches_add_up_and_repeat_safely(self):
        old = uc.validate_signals([sig(id="a"), sig(id=None, ts=NOW - 60)])
        new = uc.validate_signals([sig(id="a", mood="sad"), sig(id=None, ts=NOW - 60),
                                   sig(id="c", ts=NOW - 9 * 86400)])
        merged = uc.merge_signals(old, new, NOW)
        self.assertEqual(sorted(s["mood"] for s in merged), ["sad", "tense"])

    def test_new_schedule_replaces_the_old_one(self):
        def ev(i):
            return sig(id=i, ts=NOW + 3600, kind="schedule", channel="calendar",
                       mood=None)
        merged = uc.merge_signals(uc.validate_signals([ev("a"), sig(id="t")]),
                                  uc.validate_signals([ev("b")]), NOW)
        self.assertEqual([s["id"] for s in merged], ["t", "b"])

    def test_negative_age_and_text_flags_refused_in_a_snapshot(self):
        for bad in ({"location_age_s": -5}, {"at_destination": "false"},
                    {"vehicle_field_age_s": "10"}):
            with self.subTest(bad), self.assertRaises(uc.Refused):
                uc.validate_snapshot(bad)


class Cli(unittest.TestCase):
    def test_unreadable_state_is_refused_without_a_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            for text in ("{broken", "[]"):
                path.write_text(text)
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(uc.main(["--state", str(path), "narrate"]), 2)
                self.assertEqual(path.read_text(), text)

    def test_an_unreadable_state_holds_outreach_but_never_a_reply(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            path.write_text("{broken")
            for text in ("{broken", "[]", "[" * 100_000, '{"moment_flags": ["x"]}',
                         '{"computed_at": "x"}', '{"forecast": null}',
                         '{"moment_flags": {"serious_bad_news": "x"}}',
                         '{"moment_flags": {"serious_bad_news": NaN}}', None):
                if text is None:  # a folder where the file should be
                    path.unlink()
                    path.mkdir()
                else:
                    path.write_text(text)
                for kind, code in (("proactive", 3), ("reply", 0)):
                    with contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(uc.main(
                            ["--state", str(path), "gate", "--kind", kind]), code,
                            (text or "folder")[:40])

    def test_update_adds_unless_told_to_replace(self):
        with tempfile.TemporaryDirectory() as tmp:
            state, f = Path(tmp) / "state.json", Path(tmp) / "s.json"
            for extra, count in (([], 1), ([], 2), (["--replace"], 1)):
                f.write_text(json.dumps([sig(id=f"s{count}{len(extra)}")]))
                with contextlib.redirect_stdout(io.StringIO()):
                    uc.main(["--state", str(state), "--now", str(NOW), "update",
                             "--signals-file", str(f), *extra])
                self.assertEqual(len(json.loads(state.read_text())["signals"]), count)

    def test_update_show_gate_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = str(Path(tmp) / "context_state.json")
            signals = Path(tmp) / "signals.json"
            signals.write_text(json.dumps([sig()]))
            self.assertEqual(uc.main(
                ["--state", state, "--now", str(NOW), "update",
                 "--signals-file", str(signals)]), 0)
            self.assertEqual(uc.main(
                ["--state", state, "--now", str(NOW), "narrate"]), 0)
            self.assertEqual(uc.main(
                ["--state", state, "--now", str(NOW), "gate",
                 "--kind", "reply"]), 0)
            mode = Path(state).stat().st_mode & 0o777
            self.assertEqual(mode, 0o600)

    def test_refused_batch_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "context_state.json"
            signals = Path(tmp) / "signals.json"
            signals.write_text(json.dumps([sig(body="secret")]))
            rc = uc.main(["--state", str(state), "--now", str(NOW),
                          "update", "--signals-file", str(signals)])
            self.assertEqual(rc, 2)
            self.assertFalse(state.exists())


if __name__ == "__main__":
    unittest.main()
