"""Self-healing in the simulator's results: TEST, BATCH and the combat log (docs/feature_plans/14_self_healing.md)."""

import contextlib
import io
import json
import os
import unittest
from pathlib import Path

from src.swtorsim import web_gui
from src.swtorsim.config_load import load_from_run_config
from src.swtorsim.run_config import load_run_config

ROOT = Path(__file__).resolve().parents[1]


def run(name, duration=30, fights=3):
    """(TEST result, BATCH result) of a saved config. The batch goes through JSON, as in the browser version."""
    previous, context = os.getcwd(), web_gui._WORKER_SIM_CONTEXT
    os.chdir(ROOT)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            config = load_run_config(f"data/run_config/{name}.json")
            config.duration = duration
            inputs = load_from_run_config(config)
            sim_inputs = {key: getattr(inputs, key) for key in
                          ("rotation_config", "stats_config", "loadout_blueprints", "debuff_module")}
            test = web_gui._run_single_test_detailed(config, sim_inputs)
            web_gui._WORKER_SIM_CONTEXT = {**sim_inputs, "settings_dict": {
                "enable_stem_matching": config.enable_stem_matching, "enable_projectile_flight_time": True,
                "combat_distance": config.combat_distance, "in_flashpoint_operation": config.in_flashpoint_operation,
                "player_max_health": config.player_max_health}}
            harvested = [web_gui._batch_worker_task((i, 1, duration, config.dummy_hp)) for i in range(fights)]
            batch = web_gui._aggregate_batch_results(json.loads(json.dumps(harvested)), config, 0.0, fights, {})
    finally:
        web_gui._WORKER_SIM_CONTEXT = context
        os.chdir(previous)
    return test, batch


class TestSpecThatHealsItself(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.test, cls.batch = run("Annihilation")

    def test_rows_add_up_to_the_totals(self):
        for result in (self.test, self.batch):
            rows = result["self_healing_breakdown"]
            self.assertGreater(result["self_hps"], 0)
            self.assertAlmostEqual(sum(r["hps"] for r in rows), result["self_hps"], delta=0.05 * len(rows) + 0.1)
            self.assertAlmostEqual(sum(r["total_healing"] for r in rows), result["total_self_healing"], delta=1)
            self.assertAlmostEqual(sum(r["share_pct"] for r in rows), 100.0, delta=0.05)
            self.assertEqual(rows, sorted(rows, key=lambda r: -r["total_healing"]))

    def test_kinds(self):
        for result in (self.test, self.batch):
            kinds = {r["name"]: r["kind"] for r in result["self_healing_breakdown"]}
            self.assertEqual(kinds["Force Rend"], "Leech")
            self.assertEqual(kinds["Berserk"], "Max health %")

    def test_combat_log_has_every_heal(self):
        heals = [e for e in self.test["combat_log"] if e["category"] == "heal"]
        self.assertEqual(sum(e["healing"] for e in heals), self.test["total_self_healing"])
        self.assertEqual(len(heals), sum(r["heals"] for r in self.test["self_healing_breakdown"]))
        self.assertTrue(all(e["damage"] == 0 for e in heals))

    def test_healing_is_not_damage(self):
        for result in (self.test, self.batch):
            damage = sum(r["total_damage"] for r in result["breakdown"])
            self.assertAlmostEqual(damage, result["total_damage"], delta=1)

    def test_batch_has_the_spread(self):
        self.assertGreater(self.batch["self_hps_std_dev"], 0)

    def test_results_can_be_sent_to_the_page(self):
        json.dumps([self.test, self.batch])


class TestSpecWithAbsorbs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.test, cls.batch = run("Immortal")

    def test_rows_add_up_to_the_totals(self):
        for result in (self.test, self.batch):
            rows = result["self_absorb_breakdown"]
            self.assertIn("Sonic Barrier", [r["name"] for r in rows])
            self.assertGreater(result["self_aps"], 0)
            self.assertAlmostEqual(sum(r["aps"] for r in rows), result["self_aps"], delta=0.05 * len(rows) + 0.1)
            self.assertAlmostEqual(sum(r["total_absorb"] for r in rows), result["total_self_absorb"], delta=1)
            self.assertAlmostEqual(sum(r["share_pct"] for r in rows), 100.0, delta=0.05)

    def test_combat_log_has_every_absorb(self):
        absorbs = [e for e in self.test["combat_log"] if e["category"] == "absorb"]
        self.assertEqual(sum(e["absorb"] for e in absorbs), self.test["total_self_absorb"])
        self.assertEqual(len(absorbs), sum(r["count"] for r in self.test["self_absorb_breakdown"]))

    def test_absorbs_are_neither_healing_nor_damage(self):
        for result in (self.test, self.batch):
            self.assertNotIn("Sonic Barrier", [r["name"] for r in result["self_healing_breakdown"]])
            self.assertNotIn("Sonic Barrier", [r["name"] for r in result["breakdown"]])

    def test_results_can_be_sent_to_the_page(self):
        json.dumps([self.test, self.batch])


class TestSpecWithoutSelfHeals(unittest.TestCase):
    def test_zero_and_no_rows(self):
        for result in run("Arsenal", duration=10, fights=2):
            self.assertEqual((result["self_hps"], result["total_self_healing"]), (0, 0))
            self.assertEqual(result["self_healing_breakdown"], [])
            self.assertEqual((result["self_aps"], result["total_self_absorb"]), (0, 0))
            self.assertEqual(result["self_absorb_breakdown"], [])


if __name__ == "__main__":
    unittest.main()
