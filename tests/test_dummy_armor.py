"""Base armor of the Operations Training Dummy by level."""

import unittest

from src.swtorsim.config_load import load_training_dummy_armor_debuffs
from src.swtorsim.entities import Dummy, dummy_base_armor
from src.swtorsim.setup import prepare_simulation


def _target(level: int, debuffs=None):
    stats_config = {"class_name": "sniper", "level": level, "stats": {}}
    _sim, _player, target = prepare_simulation([], stats_config, {}, 10_000_000, debuffs or {}, verbose=False)
    return target


class DummyArmorByLevelTests(unittest.TestCase):
    def test_measured_levels(self):
        self.assertEqual(dummy_base_armor(80), 17225)
        self.assertEqual(dummy_base_armor(85), 19054)

    def test_other_levels_use_the_nearest_entry_below(self):
        self.assertEqual(dummy_base_armor(84), 17225)
        self.assertEqual(dummy_base_armor(90), 19054)
        self.assertEqual(dummy_base_armor(50), 17225)

    def test_setup_gives_the_dummy_the_level_of_the_fight(self):
        self.assertEqual(_target(80).stats["Armor"], 17225)
        self.assertEqual(_target(85).stats["Armor"], 19054)

    def test_armor_debuff_applies_to_the_level_85_armor(self):
        self.assertAlmostEqual(_target(85, load_training_dummy_armor_debuffs()).stats["Armor"], 19054 * 0.8, delta=0.01)

    def test_dummy_without_a_level_keeps_the_level_80_armor(self):
        self.assertEqual(Dummy("Dummy", hp=1).stats["Armor"], 17225)


if __name__ == "__main__":
    unittest.main()
