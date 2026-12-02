"""Debugger trace: what each fired proc did (resource gained, buffs applied / refreshed / restacked / ended)."""

import unittest
from pathlib import Path

from src.swtorsim.debug import debug_api
from src.swtorsim.debug.tracer import CombatTracer

CONFIG = Path(__file__).resolve().parents[1] / "data" / "run_config" / "Hatred.json"
needs_hatred = unittest.skipUnless(CONFIG.is_file(), "Hatred run config not present")


class ProcEffectsSelectionTests(unittest.TestCase):
    def _proc_with_children(self):
        tracer = CombatTracer()
        frame = tracer.begin_cause(reserve=True, trigger="on_ability_post_activate")
        tracer.record_resource_change(1.0, "P", "Force", 60.0, 15.0, "Proc: Surge")
        tracer.record_buff_stacks_changed(1.0, "P", "Surge", 1, 2)
        tracer.record_proc_dispatch(1.0, "on_ability_post_activate", "Surge", "eff", True, "ok", cause_frame=frame)
        tracer.record_resource_change(2.0, "P", "Force", 70.0, 10.0, "Passive Regen Tick")
        return tracer, frame

    def test_effects_are_the_direct_children_of_fired_procs_only(self):
        tracer, frame = self._proc_with_children()
        proc_id = next(e["id"] for e in tracer.events if e["type"] == "proc_fire")
        rows = debug_api.proc_effects(tracer.events, [e["t"] for e in tracer.events], {proc_id})
        self.assertEqual([r["type"] for r in rows], ["resource", "buff_stack"])
        self.assertTrue(all(r["cause"] == proc_id for r in rows))

    def test_a_resource_row_carries_the_amount_and_both_levels(self):
        tracer, frame = self._proc_with_children()
        proc_id = next(e["id"] for e in tracer.events if e["type"] == "proc_fire")
        row = debug_api.proc_effects(tracer.events, [e["t"] for e in tracer.events], {proc_id})[0]
        self.assertEqual((row["resource"], row["delta"], row["current"]), ("Force", 15.0, 60.0))
        self.assertEqual(row["reason"], "Proc: Surge")


@needs_hatred
class TracedProcEffectsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.trace = debug_api.run_trace(config="Hatred", environment="pts", duration=60)
        cls.by_id = {e["id"]: e for e in cls.trace["events"]}

    def test_every_effect_points_at_a_fired_proc_event(self):
        effects = self.trace["proc_effects"]
        fired = {row[10] for row in self.trace["proc"]["evals"] if row[10] is not None}
        self.assertTrue(effects)
        for row in effects:
            self.assertIn(row["cause"], fired)
            self.assertIn(row["type"], ("resource", "buff_apply", "buff_refresh", "buff_stack", "buff_expire"))

    def test_the_fight_has_a_proc_that_gave_resource_or_a_buff(self):
        kinds = {row["type"] for row in self.trace["proc_effects"]}
        self.assertTrue(kinds & {"resource", "buff_apply", "buff_refresh", "buff_stack"})


if __name__ == "__main__":
    unittest.main()
