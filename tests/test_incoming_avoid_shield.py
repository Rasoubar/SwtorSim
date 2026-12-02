"""TEMPORARY avoid / shield chances on incoming attacks (``incoming_avoid_chance`` / ``incoming_shield_chance``):
a stand-in for a real defense / shield roll (see TODO.md). Avoided swings carry effResultParry, shielded ones
effResultGlance, so result-filtered damage-taken triggers (Retaliation's enabler, Revenge, Heat Screen) can fire.
"""

import os
import random
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.swtorsim.abilities import Branch
from src.swtorsim.config_load import load_from_run_config
from src.swtorsim.events import ApplyDamageLand, incoming_attack_result
from src.swtorsim.run_config import load_run_config, validate_run_config
from src.swtorsim.setup import prepare_simulation

RUN_CONFIG_PATH = ROOT / "data" / "run_config" / "Hatred.json"
# Retaliation's enabler (abl.sith_warrior.riposte_passive, on_damage_taken) and Heat Screen's shield trigger.
AVOID_RESULTS = ["effResultParry", "effResultDeflect", "effResultDodge", "effResultMiss"]
SHIELD_RESULTS = ["effResultGlance"]


class _Probe:
    def __init__(self, name):
        self.name = name
        self.fqn = name
        self.times = []

    def execute_branch(self, sim, branch, caster, target, context=None):
        self.times.append(sim.current_time)
        return True


class IncomingAttackResultTests(unittest.TestCase):
    def test_zero_chances_draw_no_random_number(self):
        random.seed(7)
        expected = random.random()
        random.seed(7)
        self.assertIsNone(incoming_attack_result(SimpleNamespace()))
        self.assertIsNone(incoming_attack_result(SimpleNamespace(incoming_avoid_chance=0.0, incoming_shield_chance=0.0)))
        self.assertEqual(random.random(), expected)

    def test_full_chances(self):
        self.assertEqual(incoming_attack_result(SimpleNamespace(incoming_avoid_chance=100.0)), "effResultParry")
        self.assertEqual(incoming_attack_result(SimpleNamespace(incoming_shield_chance=100.0)), "effResultGlance")
        # Only a swing that was not avoided can be shielded.
        both = SimpleNamespace(incoming_avoid_chance=100.0, incoming_shield_chance=100.0)
        self.assertEqual(incoming_attack_result(both), "effResultParry")

    def test_rates_follow_the_chances(self):
        random.seed(11)
        sim = SimpleNamespace(incoming_avoid_chance=30.0, incoming_shield_chance=50.0)
        results = [incoming_attack_result(sim) for _ in range(20000)]
        avoided = results.count("effResultParry") / len(results)
        shielded = results.count("effResultGlance") / len(results)
        self.assertAlmostEqual(avoided, 0.30, delta=0.02)
        self.assertAlmostEqual(shielded, 0.70 * 0.50, delta=0.02)


class IncomingAvoidShieldSimTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._previous_cwd = Path.cwd()
        os.chdir(ROOT)
        cls.config = load_run_config(str(RUN_CONFIG_PATH))
        cls.inputs = load_from_run_config(cls.config)

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls._previous_cwd)

    def _run(self, avoid, shield):
        sim, player, target = prepare_simulation(
            {"steps": []}, self.inputs.stats_config, self.inputs.loadout_blueprints, self.config.dummy_hp, {},
            verbose=False, seed=self.config.seed, config=self.config,
            incoming_attack_interval=1.0, incoming_avoid_chance=avoid, incoming_shield_chance=shield,
        )
        probes = {}
        for name, results in (("avoid", AVOID_RESULTS), ("shield", SHIELD_RESULTS), ("any", None)):
            raw = {"trigger": "on_damage_taken"}
            if results:
                raw["effResults"] = results
            probes[name] = _Probe(name)
            sim.triggers.subscribe(name, probes[name], Branch(index=1, triggers=[raw]), player, player)
        sim.queue.clear()
        sim.schedule_absolute(0.0, ApplyDamageLand(player, target, 0.0, False, "Opener", attack_type=1, damage_type=1))
        sim.run_timed(10.5, target)
        return {name: len(p.times) for name, p in probes.items()}

    def test_default_swings_are_plain_landed_hits(self):
        self.assertEqual(self._run(0.0, 0.0), {"avoid": 0, "shield": 0, "any": 10})

    def test_avoided_swings_reach_avoid_triggers(self):
        self.assertEqual(self._run(100.0, 0.0), {"avoid": 10, "shield": 0, "any": 10})

    def test_shielded_swings_reach_shield_triggers(self):
        self.assertEqual(self._run(0.0, 100.0), {"avoid": 0, "shield": 10, "any": 10})

    def test_config_defaults_and_range(self):
        self.assertEqual(self.config.incoming_avoid_chance, 0.0)
        self.assertEqual(self.config.incoming_shield_chance, 0.0)
        for key in ("incoming_avoid_chance", "incoming_shield_chance"):
            for bad in (-1.0, 150.0):
                setattr(self.config, key, bad)
                with self.assertRaises(ValueError) as raised:
                    validate_run_config(self.config)
                self.assertIn(key, str(raised.exception))
            setattr(self.config, key, 0.0)


if __name__ == "__main__":
    unittest.main()
