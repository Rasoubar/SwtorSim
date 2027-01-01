"""Unit tests for the tick rate of a refreshed DoT.

A refresh keeps the tick interval set when the DoT was first applied; only the tick count comes from the new
application, so the duration is tick count x that interval, counted from the refresh. Parsed logs: Affliction
applied under Polarity Shift kept ~2.34 s ticks through five refreshes made after Polarity Shift ended.
"""

import os
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]

from src.swtorsim.abilities import Ability, AbilityBlueprint
from src.swtorsim.config_load import load_from_run_config
from src.swtorsim.events import DotTick
from src.swtorsim.modifiers import Modifier
from src.swtorsim.run_config import load_run_config
from src.swtorsim.setup import prepare_simulation

RUN_CONFIG_PATH = ROOT / "data" / "run_config" / "Hatred.json"
INSTANT_SPEED = "stat_cbt_instant_reduction_percentage"
DOT_KEY = "abl.test.refresh_dot:1"
TEST_DOT = {
    "fqn": "abl.test.refresh_dot",
    "name": "Refresh Dot",
    "type": "active",
    "cooldown": 0.0,
    "effects": [
        {
            "number": 1,
            "entry": True,
            "name": "Refresh Dot",
            "branches": [
                {"index": 1, "actions": [{"action_type": "energy_recovery", "min": 0.0, "max": 0.0, "percent": 0.0}],
                 "triggers": [{"trigger": "on_tick", "tick_number": 0, "delay": 0.0}]},
            ],
            "duration": 18.0,
            "tick_interval": 3.0,
            "effIgnoreAlacrity": False,
            "stack_charge": {"nr_occurances": 1},  # as every real DoT; without a limit it would not refresh
        }
    ],
}


class DotRefreshTickRateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._previous_cwd = Path.cwd()
        os.chdir(ROOT)

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls._previous_cwd)

    def setUp(self):
        config = load_run_config(str(RUN_CONFIG_PATH))
        inputs = load_from_run_config(config)
        self.sim, self.player, self.target = prepare_simulation(
            inputs.rotation_config,
            inputs.stats_config,
            inputs.loadout_blueprints,
            config.dummy_hp,
            inputs.debuff_module,
            verbose=False,
            seed=4242,
        )
        self.sim.frame_timing = False  # exact-time rules; the 0.1 s frames are in tests/test_effect_frame_timing.py
        self.sim.queue.clear()
        self.sim.current_time = 0.0
        self.player.effects.clear()
        self.player.stats["Alacrity"] = 0.0809
        self.ability = Ability(AbilityBlueprint.from_dict(TEST_DOT))

    def _speed_buff(self, on):
        """A stat 274 bonus, as Polarity Shift gives."""
        if on:
            self.player.effects["burst"] = SimpleNamespace(
                is_expired=False, get_effective_modifiers=lambda: [Modifier(stat=INSTANT_SPEED, value=0.20)]
            )
        else:
            self.player.effects.pop("burst", None)

    def _apply(self):
        self.ability.execute_effect(1, self.player, self.target, self.sim)
        return self.target.effects[DOT_KEY]

    def _pending_ticks(self):
        return sorted(t for (t, _s, ev) in self.sim.queue if isinstance(ev, DotTick))

    def test_refresh_without_buff_keeps_the_buffed_interval(self):
        self._speed_buff(True)
        first = self._apply()
        fast = 18.0 / 1.2809 / 6
        self.assertAlmostEqual(first.tick_interval, fast)

        self._speed_buff(False)
        self.sim.run_until(5.0)
        now = self.sim.current_time
        refreshed = self._apply()
        self.assertIsNot(refreshed, first)
        self.assertAlmostEqual(refreshed.tick_interval, fast)
        self.assertEqual(refreshed.total_ticks, 6)
        self.assertAlmostEqual(refreshed.duration, fast * 6)
        self.assertAlmostEqual(refreshed.expires_at, now + fast * 6)
        # The tick phase restarts at the refresh: the newest pending tick is one kept interval later.
        self.assertAlmostEqual(self._pending_ticks()[-1], now + fast)

    def test_refresh_with_buff_keeps_the_unbuffed_interval(self):
        first = self._apply()
        slow = 18.0 / 1.0809 / 6
        self.assertAlmostEqual(first.tick_interval, slow)

        self._speed_buff(True)
        self.sim.run_until(5.0)
        now = self.sim.current_time
        refreshed = self._apply()
        self.assertAlmostEqual(refreshed.tick_interval, slow)
        self.assertAlmostEqual(refreshed.expires_at, now + slow * 6)

    def test_refreshed_dot_ticks_six_times_at_the_kept_interval(self):
        self._speed_buff(True)
        self._apply()
        fast = 18.0 / 1.2809 / 6
        self._speed_buff(False)
        self.sim.run_until(5.0)
        refreshed = self._apply()
        self.sim.run_until(refreshed.expires_at - 0.01)
        self.assertIn(DOT_KEY, self.target.effects)
        self.assertEqual(refreshed.ticks_remaining, 1)
        self.sim.run_until(refreshed.expires_at + 0.01)
        self.assertNotIn(DOT_KEY, self.target.effects)

    def test_new_application_after_expiry_uses_current_alacrity(self):
        self._speed_buff(True)
        self._apply()
        self._speed_buff(False)
        self.sim.run_until(20.0)
        self.assertNotIn(DOT_KEY, self.target.effects)
        fresh = self._apply()
        self.assertAlmostEqual(fresh.tick_interval, 18.0 / 1.0809 / 6)


if __name__ == "__main__":
    unittest.main()
