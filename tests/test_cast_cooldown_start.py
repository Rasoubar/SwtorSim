"""A timed cast's cooldown starts when its bar finishes, not at the press [log].

User's Marksmanship dummy log, 2026-12-24: Ambush at 3 Relentless Ambush stacks (7.0 s cooldown) was never recast
sooner than 7.01 s after its bar finished (8.61 s after its press), and an Ambush cancelled mid-bar was pressed again
0.9 s later.
"""

import contextlib
import io
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

from src.swtorsim import abilities
from src.swtorsim.config_load import load_from_run_config
from src.swtorsim.events import CastFinishEvent
from src.swtorsim.run_config import load_run_config
from src.swtorsim.setup import prepare_simulation
from src.swtorsim.tester import Tester

RUN_CONFIG_PATH = ROOT / "data" / "run_config" / "Marksmanship.json"
AMBUSH = "abl.agent.skill.marksmanship.ambush"
AMBUSH_LOOP = ("ambush", "followthrough", "snipe", "snipe", "followthrough")


class CastCooldownStartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._previous_cwd = Path.cwd()
        os.chdir(ROOT)

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls._previous_cwd)

    def setUp(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.config = load_run_config(str(RUN_CONFIG_PATH))
            self.config.choices = {**self.config.choices, "23": 2}  # Relentless Ambush
            self.inputs = load_from_run_config(self.config)
            self.sim, self.player, self.target = prepare_simulation(
                self.inputs.rotation_config,
                self.inputs.stats_config,
                self.inputs.loadout_blueprints,
                self.config.dummy_hp,
                self.inputs.debuff_module,
                verbose=False,
                seed=1,
            )
            crouch = self.player.ability_db["crouch"]
            crouch.cast(self.player, self.target, self.sim)
        self.player.next_gcd = 0.0
        self.ambush = self.player.ability_db[AMBUSH]

    def _press(self):
        self.assertTrue(self.ambush.cast(self.player, self.target, self.sim))
        return [(t, ev) for (t, _seq, ev) in self.sim.queue if isinstance(ev, CastFinishEvent)][-1]

    def test_the_press_locks_the_gcd_only(self):
        self._press()
        self.assertGreater(self.player.next_gcd, 0.0)
        self.assertNotIn("Ambush", self.player.cooldowns)

    def test_the_cooldown_counts_from_the_finished_bar(self):
        expected = self.player.calculate_cooldown(self.ambush.cooldown, ability=self.ambush)
        finish_time, finish_event = self._press()
        self.assertGreater(finish_time, 0.0)
        self.sim.current_time = finish_time
        finish_event.resolve(self.sim)
        self.assertAlmostEqual(self.player.cooldowns["Ambush"], finish_time + expected, places=4)

    def test_a_cancelled_cast_spends_no_cooldown(self):
        finish_time, finish_event = self._press()
        self.player.active_cast = None
        self.player.is_casting = False
        self.sim.current_time = finish_time
        finish_event.resolve(self.sim)
        self.assertNotIn("Ambush", self.player.cooldowns)
        self.assertTrue(self.ambush.can_cast(self.player, self.target, self.sim))

    def test_an_instant_still_starts_its_cooldown_at_the_press(self):
        volley = self.player.ability_db["sniper_volley"]
        expected = self.player.calculate_cooldown(volley.cooldown, ability=volley)
        self.assertTrue(volley.cast(self.player, self.target, self.sim))
        self.assertAlmostEqual(self.player.cooldowns["Sniper Volley"], expected, places=4)

    def test_ambush_at_three_stacks_needs_six_gcds(self):
        """The log's loop: with 3 stacks the next Ambush is never pressed within 5 GCDs (7.0 s) of the last press."""
        rotation = {
            "pre_combat": [{"ability": "crouch"}],
            "sequence": [{"type": "loop_anchor"}]
            + [{"type": "fixed", "ability_id": ability_id} for ability_id in AMBUSH_LOOP],
        }
        presses = []
        original = abilities.Ability.cast

        def record(ability, caster, target, sim, **kwargs):
            done = original(ability, caster, target, sim, **kwargs)
            if done and ability.fqn == AMBUSH:
                presses.append(sim.current_time)
            return done

        abilities.Ability.cast = record
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                Tester(
                    rotation_config=rotation,
                    stats_config=self.inputs.stats_config,
                    loadout_blueprints=self.inputs.loadout_blueprints,
                    duration=80,
                    dummy_hp=self.config.dummy_hp,
                    debuff_module=self.inputs.debuff_module,
                    seed=1,
                ).run_test(show_buffs=False)
        finally:
            abilities.Ability.cast = original
        gaps = [round(b - a, 1) for a, b in zip(presses, presses[1:])]
        self.assertGreater(len(gaps), 5)
        self.assertEqual(set(gaps[3:]), {8.4})  # 1.4 s bar + 7.0 s cooldown = 6 GCDs of 1.4 s


if __name__ == "__main__":
    unittest.main()
