"""Optional priority blocks: ``"optional": true`` skips a block nothing in which can cast, instead of blocking.

Also covers the idle-pass guard: a loop whose steps are all skipped waits 0.1 s instead of hanging the simulation.
"""

import heapq
import unittest
from pathlib import Path
from unittest.mock import patch

from src.swtorsim.engine import Simulation
from src.swtorsim.events import PlayerReady
from src.swtorsim.rotation import PriorityBlockStep, Rotation
from src.swtorsim.rotation_builder import normalize_rotation_steps

ROOT = Path(__file__).resolve().parents[1]


class _Ability:
    def __init__(self, name, log, ready=True, triggers_gcd=True, gcd=0.0):
        self.name = name
        self.log = log
        self.ready = ready
        self.triggers_gcd = triggers_gcd
        self.gcd = gcd

    def can_cast(self, player, target, sim, allow_clip=False):
        busy = player.active_channel is not None or player.active_cast is not None
        ready = self.ready(sim.current_time) if callable(self.ready) else self.ready
        return ready and (allow_clip or not busy)

    def cast(self, player, target, sim, allow_clip=False):
        if not self.can_cast(player, target, sim, allow_clip=allow_clip):
            return False
        self.log.append((round(sim.current_time, 4), self.name))
        if self.gcd:
            player.next_gcd = sim.current_time + self.gcd
        return True


class _Player:
    def __init__(self, *abilities):
        self.ability_db = {a.name: a for a in abilities}
        self.next_gcd = 0.0
        self.active_channel = None
        self.active_cast = None
        self.resource = None
        self.pre_combat = None


class _Sim:
    def __init__(self, now=0.0, tracer=None):
        self.current_time = now
        self.tracer = tracer


class _Tracer:
    def __init__(self):
        self.records = []

    def record_rotation_evaluation(self, **record):
        self.records.append(record)


def _block(*ability_ids, name="B", **extra):
    return {"type": "priority_block", "name": name, "pool": [{"ability_id": a, "rules": {}} for a in ability_ids], **extra}


def _run_events(player, rotation, until, limit=5000):
    """Runs only the player's decisions up to ``until``; fails instead of hanging when time stops moving."""
    player.rotation = rotation
    sim = Simulation(seed=1)
    sim.schedule_absolute(0.0, PlayerReady(player, None))
    for _ in range(limit):
        if sim.queue[0][0] > until:
            return sim
        timestamp, _, event = heapq.heappop(sim.queue)
        sim.current_time = timestamp
        event.resolve(sim)
    raise AssertionError(f"time stopped at {sim.current_time}")


class OptionalBlockEngineTests(unittest.TestCase):
    def test_blocks_are_mandatory_unless_optional_is_true(self):
        for extra in ({}, {"optional": False}, {"optional": "true"}, {"optional": 1}):
            with self.subTest(extra=extra):
                log = []
                rot = Rotation("r", [_block("a", **extra), {"type": "fixed", "ability_id": "next"}])
                player = _Player(_Ability("a", log, ready=False), _Ability("next", log))
                self.assertFalse(rot.evaluate(player, None, _Sim()))
                self.assertEqual(rot.current_step, 0)
                self.assertEqual(log, [])

    def test_optional_block_is_skipped_with_no_time_lost(self):
        log = []
        player = _Player(_Ability("a", log, ready=False), _Ability("next", log, gcd=1.5))
        _run_events(player, Rotation("r", [_block("a", optional=True), {"type": "fixed", "ability_id": "next"}]), 1.0)
        self.assertEqual(log, [(0.0, "next")])

    def test_optional_block_casts_its_first_available_option(self):
        log = []
        rot = Rotation("r", [_block("a", "b", "c", optional=True), {"type": "fixed", "ability_id": "next"}])
        player = _Player(_Ability("a", log, ready=False), _Ability("b", log), _Ability("c", log), _Ability("next", log))
        self.assertTrue(rot.evaluate(player, None, _Sim()))
        self.assertEqual(log, [(0.0, "b")])
        self.assertFalse(rot.last_step_skipped)
        self.assertEqual(rot.current_step, 1)

    def test_failed_rules_and_missing_abilities_also_skip(self):
        block = _block("gone", optional=True)
        block["pool"].append({"ability_id": "a", "rules": {"target_hp_pct": {"pct": 0.3, "comparison": "lte"}}})
        log = []
        with patch("src.swtorsim.rotation.validate_all", side_effect=lambda rules, *a, **k: not rules):
            rot = Rotation("r", [block, {"type": "fixed", "ability_id": "next"}])
            self.assertTrue(rot.evaluate(_Player(_Ability("a", log)), None, _Sim()))
        self.assertTrue(rot.last_step_skipped)
        self.assertEqual(log, [])

    def test_optional_block_waits_for_the_gcd_but_casts_off_gcd_options_early(self):
        log = []
        player = _Player(
            _Ability("a", log, ready=False), _Ability("off", log, triggers_gcd=False), _Ability("next", log)
        )
        player.next_gcd = 1.5
        rot = Rotation("r", [_block("a", optional=True), {"type": "fixed", "ability_id": "next"}])
        self.assertFalse(rot.evaluate(player, None, _Sim(1.4)))
        self.assertEqual(rot.current_step, 0)
        self.assertTrue(rot.evaluate(player, None, _Sim(1.5)))
        self.assertEqual(rot.current_step, 1)
        self.assertEqual(log, [])
        for blocks in ([_block("off", optional=True)], [_block("a", optional=True), _block("off", optional=True)]):
            # Also behind a block that can't be used (Rotation._evaluate_early).
            log.clear()
            self.assertTrue(Rotation("r", blocks).evaluate(player, None, _Sim(1.4)))
            self.assertEqual(log, [(1.4, "off")])

    def test_optional_block_waits_for_a_running_cast_or_channel(self):
        for busy in ("active_cast", "active_channel"):
            with self.subTest(busy=busy), patch("src.swtorsim.rotation.early_end_reached", return_value=False):
                rot = Rotation("r", [_block("a", optional=True), {"type": "fixed", "ability_id": "next"}])
                player = _Player(_Ability("a", [], ready=False))
                setattr(player, busy, object())
                self.assertFalse(rot.evaluate(player, None, _Sim()))
                self.assertEqual(rot.current_step, 0)

    def test_early_end_moment_skips_unless_an_option_is_castable_after_the_channel(self):
        for ready, resolved in ((False, True), (True, False)):
            with self.subTest(ready=ready), patch("src.swtorsim.rotation.early_end_reached", return_value=True):
                rot = Rotation("r", [_block("off", optional=True), {"type": "fixed", "ability_id": "next"}])
                player = _Player(_Ability("off", [], ready=ready, triggers_gcd=False))
                player.active_channel = object()
                self.assertEqual(rot.evaluate(player, None, _Sim()), resolved)

    def test_optional_block_wakes_at_the_early_end_moment(self):
        for extra, wake in (({}, None), ({"optional": True}, 2.5)):
            with self.subTest(extra=extra), patch("src.swtorsim.rotation.early_end_wake", return_value=2.5):
                rot = Rotation("r", [_block("off", **extra)])
                player = _Player(_Ability("off", [], triggers_gcd=False))
                player.active_channel = object()
                self.assertEqual(rot.next_clip_wake(player, _Sim(2.0)), wake)

    def test_weave_entries_are_tried_again_after_a_skipped_block(self):
        log = []
        config = {
            "sequence": [{"type": "loop_anchor"}, _block("a", optional=True), {"type": "fixed", "ability_id": "next"}],
            "weave": [{"ability_id": "w", "rules": {}}],
        }
        player = _Player(
            _Ability("a", log, ready=False), _Ability("next", log, gcd=1.5), _Ability("w", log, triggers_gcd=False)
        )
        _run_events(player, Rotation("r", config), 1.0)
        self.assertEqual([name for _, name in log[:3]], ["w", "w", "next"])


class IdleLoopGuardTests(unittest.TestCase):
    LOOPS = {
        "optional blocks": [_block("a", optional=True), _block("b", optional=True)],
        "optional steps": [{"type": "optional", "ability_id": "a"}, {"type": "optional", "ability_id": "b"}],
        "one optional block": [_block("a", "b", optional=True)],
    }

    def test_loop_that_never_casts_keeps_time_moving(self):
        for name, steps in self.LOOPS.items():
            for weave in ([], [{"ability_id": "a", "rules": {}}]):
                with self.subTest(loop=name, weave=bool(weave)):
                    player = _Player(_Ability("a", [], ready=False), _Ability("b", [], ready=False))
                    sim = _run_events(player, Rotation("r", {"sequence": steps, "weave": weave}), 3.0)
                    self.assertGreaterEqual(sim.current_time, 2.9)

    def test_idle_loop_is_one_stall_that_ends_with_the_next_cast(self):
        for name, steps in self.LOOPS.items():
            with self.subTest(loop=name):
                log = []
                player = _Player(
                    _Ability("a", log, ready=False), _Ability("b", log, ready=lambda now: now >= 0.95, gcd=1.5)
                )
                sim = _run_events(player, Rotation("r", steps), 1.2)
                self.assertEqual(log, [(1.0, "b")])
                self.assertEqual(len(sim.tracker.stall_events), 1)
                stall = sim.tracker.stall_events[0]
                self.assertEqual(stall["start"], 0.0)
                self.assertAlmostEqual(stall["end"], 1.0, places=6)
                self.assertEqual(stall["step_info"], "Every loop step was skipped")

    def test_open_clip_window_does_not_hide_the_idle_pass(self):
        block = _block("a", optional=True)
        block["pool"][0]["clip"] = {}
        rot = Rotation("r", {"sequence": [block], "weave": [{"ability_id": "w", "rules": {}}]})
        player = _Player(_Ability("a", [], ready=False), _Ability("w", [], ready=False, triggers_gcd=False))
        with patch("src.swtorsim.rotation._clip_step_open", return_value=True):
            self.assertFalse(rot.evaluate(player, None, _Sim()))
        self.assertTrue(rot.idle_pass)

    def test_skipped_opener_steps_do_not_count_as_a_loop_pass(self):
        log = []
        steps = [_block("a", optional=True)] * 3 + [{"type": "loop_anchor"}, _block("a", optional=True), _block("b")]
        player = _Player(_Ability("a", log, ready=False), _Ability("b", log, gcd=1.5))
        sim = _run_events(player, Rotation("r", steps), 1.0)
        self.assertEqual(log, [(0.0, "b")])
        self.assertEqual(sim.tracker.stall_events, [])
        self.assertIsNone(sim.tracker._active_stall)


class OptionalBlockTraceTests(unittest.TestCase):
    def _records(self, now=0.0, next_gcd=0.0, **extra):
        tracer = _Tracer()
        player = _Player(_Ability("a", [], ready=False))
        player.next_gcd = next_gcd
        resolved = PriorityBlockStep("B", _block("a")["pool"], **extra).evaluate(player, None, _Sim(now, tracer))
        return resolved, tracer.records

    def test_skip_is_recorded_as_no_action_and_not_as_a_stall(self):
        resolved, records = self._records(optional=True)
        self.assertTrue(resolved)
        self.assertEqual(len(records), 1)
        self.assertFalse(records[0]["is_stall"])
        self.assertIsNone(records[0]["chosen_ability"])

    def test_waiting_optional_block_records_nothing_yet(self):
        self.assertEqual(self._records(now=1.4, next_gcd=1.5, optional=True), (False, []))

    def test_mandatory_block_is_still_a_stall(self):
        resolved, records = self._records()
        self.assertFalse(resolved)
        self.assertTrue(records[0]["is_stall"])


class OptionalBlockBuilderTests(unittest.TestCase):
    def test_normalize_keeps_true_and_leaves_mandatory_blocks_unchanged(self):
        steps, warnings = normalize_rotation_steps([_block("a", optional=True), _block("b", optional=False), _block("c")])
        self.assertIs(steps[0]["optional"], True)
        self.assertNotIn("optional", steps[1])
        self.assertNotIn("optional", steps[2])
        self.assertEqual(warnings, [])

    def test_normalize_warns_about_a_value_that_is_not_true_or_false(self):
        steps, warnings = normalize_rotation_steps([_block("a", optional="true")])
        self.assertNotIn("optional", steps[0])
        self.assertEqual(len(warnings), 1)
        self.assertIn("'optional'", warnings[0])

    def test_pages_show_the_flag(self):
        builder = (ROOT / "tools" / "rotation_builder_ui.html").read_text(encoding="utf-8")
        self.assertIn("setBlockOptional(${idx}, this.checked)", builder)
        self.assertIn("Skip if nothing can cast", builder)
        self.assertIn('optional: s.type === "priority_block" && s.optional === true', builder)
        self.assertIn("skippable", (ROOT / "tools" / "rotation_map_ui.html").read_text(encoding="utf-8"))
        self.assertIn("Optional priority", (ROOT / "tools" / "share_image.js").read_text(encoding="utf-8"))

    def test_map_can_switch_a_block_between_optional_and_mandatory(self):
        page = (ROOT / "tools" / "rotation_map_ui.html").read_text(encoding="utf-8")
        self.assertIn('typeItem("priority_block", "Optional priority block", true)', page)
        self.assertIn('optional: item.dataset.optional === "true"', page)
        builder = (ROOT / "tools" / "rotation_builder_ui.html").read_text(encoding="utf-8")
        self.assertIn("setBlockOptional(msg.step, msg.optional)", builder)
        self.assertIn("changeStepType(msg.step, msg.newType, msg.optional === true)", builder)

    def test_map_menu_says_which_ability_a_single_ability_step_keeps(self):
        page = (ROOT / "tools" / "rotation_map_ui.html").read_text(encoding="utf-8")
        self.assertIn("keeps only ${esc(st.entries[0].name)}", page)


if __name__ == "__main__":
    unittest.main()
