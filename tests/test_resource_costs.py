import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.swtorsim.entities import Player
from src.swtorsim.modifiers import Modifier


class ResourceCostModifierTests(unittest.TestCase):
    """Verifies flat and percentage resource cost reductions for Force (68), Energy (69), and Action Points (70)."""

    def setUp(self):
        self.player = Player("TestHero", abilities={}, passives={})
        self.ability_fqn = "abl.test.attack"
        self.player.ability_db["attack"] = SimpleNamespace(
            fqn=self.ability_fqn,
            tags=frozenset(["tag.test.attack"]),
        )

    def _add_effect(self, name: str, modifiers: list[Modifier]):
        mock_effect = SimpleNamespace(
            name=name,
            is_expired=False,
            get_effective_modifiers=lambda: modifiers,
        )
        self.player.effects[name] = mock_effect

    def test_force_cost_flat_reduction(self):
        # Global ID 68 (STAT_abl_cost_force) flat -5 reduction on base 20 cost
        mod = Modifier(
            stat="STAT_abl_cost_force",
            value=-5.0,
            targets=frozenset([self.ability_fqn]),
            is_percent=False,
        )
        self._add_effect("ForceCDR", [mod])

        cost = self.player.calculate_resource_cost("attack", base_cost=20.0, apply=False)
        self.assertEqual(cost, 15.0)

    def test_force_cost_percentage_reduction(self):
        # Global ID 68 with percentage -25% on base 20 cost
        mod = Modifier(
            stat="68",
            value=-0.25,
            targets=frozenset([self.ability_fqn]),
            is_percent=True,
        )
        self._add_effect("ForcePctCDR", [mod])

        cost = self.player.calculate_resource_cost("attack", base_cost=20.0, apply=False)
        self.assertEqual(cost, 15.0)

    def test_energy_cost_flat_reduction(self):
        # Global ID 69 (STAT_abl_cost_energy) flat -5 reduction on base 15 cost
        mod = Modifier(
            stat="STAT_abl_cost_energy",
            value=-5.0,
            targets=frozenset([self.ability_fqn]),
            is_percent=False,
        )
        self._add_effect("EnergyCDR", [mod])

        cost = self.player.calculate_resource_cost("attack", base_cost=15.0, apply=False)
        self.assertEqual(cost, 10.0)

    def test_energy_cost_percentage_reduction(self):
        # Global ID 69 with percentage -50% on base 20 cost
        mod = Modifier(
            stat="69",
            value=-0.50,
            targets=frozenset([self.ability_fqn]),
            is_percent=True,
        )
        self._add_effect("EnergyPctCDR", [mod])

        cost = self.player.calculate_resource_cost("attack", base_cost=20.0, apply=False)
        self.assertEqual(cost, 10.0)

    def test_action_points_cost_flat_reduction(self):
        # Global ID 70 (STAT_abl_cost_action_points) flat -1 reduction on base 3 cost
        mod = Modifier(
            stat="STAT_abl_cost_action_points",
            value=-1.0,
            targets=frozenset([self.ability_fqn]),
            is_percent=False,
        )
        self._add_effect("APCDR", [mod])

        cost = self.player.calculate_resource_cost("attack", base_cost=3.0, apply=False)
        self.assertEqual(cost, 2.0)

    def test_action_points_cost_percentage_reduction(self):
        # Global ID 70 (STAT_abl_cost_action_points) -100% reduction (e.g. Effluence)
        mod = Modifier(
            stat="70",
            value=-1.0,
            targets=frozenset([self.ability_fqn]),
            is_percent=True,
        )
        self._add_effect("EffluenceAP", [mod])

        cost = self.player.calculate_resource_cost("attack", base_cost=3.0, apply=False)
        self.assertEqual(cost, 0.0)

    def test_resource_cost_cannot_drop_below_zero(self):
        # Reductions exceeding base cost must safely clamp to 0.0
        mod = Modifier(
            stat="STAT_abl_cost_action_points",
            value=-10.0,
            targets=frozenset([self.ability_fqn]),
            is_percent=False,
        )
        self._add_effect("ExcessiveReduction", [mod])

        cost = self.player.calculate_resource_cost("attack", base_cost=3.0, apply=False)
        self.assertEqual(cost, 0.0)


if __name__ == "__main__":
    unittest.main()
