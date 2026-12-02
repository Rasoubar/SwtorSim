"""Unit tests for the stat IDs Player.calculate_effect_tick and Player.calculate_effect_duration read.

From src/extractor/mod_stats.py: STAT_eff_time_duration is 65 and STAT_eff_time_tick is 67. Stats 44 and 45 are
STAT_cbt_healing_received_modifier_percentage / _fixed and must not change effect durations or tick intervals.
"""

import os
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]

from src.swtorsim.config_load import load_from_run_config
from src.swtorsim.modifiers import Modifier
from src.swtorsim.run_config import load_run_config
from src.swtorsim.setup import prepare_simulation

RUN_CONFIG_PATH = ROOT / "data" / "run_config" / "Hatred.json"
TARGET_FQN = "abl.test.timed_ability"


def _effect(*mods):
    return SimpleNamespace(is_expired=False, get_effective_modifiers=lambda: list(mods))


def _ability():
    return SimpleNamespace(fqn=TARGET_FQN, tags=frozenset())


class EffectTimeStatIdTests(unittest.TestCase):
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
        _, self.player, _ = prepare_simulation(
            inputs.rotation_config,
            inputs.stats_config,
            inputs.loadout_blueprints,
            config.dummy_hp,
            inputs.debuff_module,
            verbose=False,
            seed=4242,
        )
        self.player.effects.clear()

    def _with_mod(self, stat):
        mod = Modifier(stat=stat, value=-0.5, targets=frozenset({TARGET_FQN}), is_percent=True)
        self.player.effects["mod"] = _effect(mod)

    def _tick_with(self, stat):
        self._with_mod(stat)
        return self.player.calculate_effect_tick(1.0, ability=_ability())

    def _duration_with(self, stat):
        self._with_mod(stat)
        return self.player.calculate_effect_duration(10.0, ability=_ability())

    def test_tick_stat_by_id_67_shortens_tick(self):
        self.assertAlmostEqual(self._tick_with("67"), 0.5)

    def test_tick_stat_by_name_shortens_tick(self):
        self.assertAlmostEqual(self._tick_with("STAT_eff_time_tick"), 0.5)

    def test_healing_received_id_45_leaves_tick_unchanged(self):
        self.assertAlmostEqual(self._tick_with("45"), 1.0)

    def test_duration_stat_by_id_65_shortens_duration(self):
        self.assertAlmostEqual(self._duration_with("65"), 5.0)

    def test_duration_stat_by_name_shortens_duration(self):
        self.assertAlmostEqual(self._duration_with("STAT_eff_time_duration"), 5.0)

    def test_healing_received_id_44_leaves_duration_unchanged(self):
        self.assertAlmostEqual(self._duration_with("44"), 10.0)


if __name__ == "__main__":
    unittest.main()
