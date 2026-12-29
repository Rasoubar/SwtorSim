import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from types import SimpleNamespace
from src.swtorsim.modifiers import Modifier
from src.swtorsim.entities import Player


class ModifierPercentageTests(unittest.TestCase):
    """Specific tests verifying that Modifier.is_percent distinguishes flat vs percent modifiers without abs(val) <= 1.0 bugs."""

    def test_factory_methods_detect_percentage_correctly(self):
        # 1. Talent cooldown change (-1.0s) must be flat (is_percent=False)
        m_cd_flat = Modifier.from_stat_change({"name": "STAT_abl_time_cooldown", "value": -1.0})
        self.assertFalse(m_cd_flat.is_percent, "STAT_abl_time_cooldown = -1.0 should NOT be a percentage!")
        self.assertEqual(m_cd_flat.value, -1.0)

        # 2. Percentage stat with is_percent or enum_type must be percentage (is_percent=True)
        m_dmg_pct = Modifier.from_stat_change({"name": "STAT_cbt_damage_done_modifier_percentage", "value": 0.15, "is_percent": True})
        self.assertTrue(m_dmg_pct.is_percent, "STAT_cbt_damage_done_modifier_percentage should be is_percent=True")

        # 3. Talent Force cost (-1.0 flat) vs (-0.10 percent with modStatType_PercentOfBase)
        m_cost_flat = Modifier.from_stat_change({"name": "STAT_abl_cost_force", "value": -1.0})
        self.assertFalse(m_cost_flat.is_percent, "STAT_abl_cost_force = -1.0 should be flat reduction")

        m_cost_pct = Modifier.from_stat_change({"name": "STAT_abl_cost_force", "value": -0.10, "enum_type": "modStatType_PercentOfBase"})
        self.assertTrue(m_cost_pct.is_percent, "STAT_abl_cost_force with modStatType_PercentOfBase should be percentage reduction")

        # 4. Action node with amount_percent
        m_action_pct = Modifier.from_modify_stat({
            "stat": "STAT_cbt_damage_done_modifier_percentage",
            "amount_percent": 0.20,
            "amount_min": 0.0,
        })
        self.assertTrue(m_action_pct.is_percent)
        self.assertEqual(m_action_pct.value, 0.20)

    def test_flat_one_second_cooldown_reduction_does_not_wipe_cooldown(self):
        player = Player("TestInquisitor", abilities={}, passives={})
        player.stats["Alacrity"] = 0.0  # Zero alacrity for easy base math

        # Create a mock effect with flat -1.0s cooldown reduction on test ability
        target_fqn = "abl.test.strike"
        mock_mod = Modifier(stat="STAT_abl_time_cooldown", value=-1.0, targets=frozenset([target_fqn]), is_percent=False)
        mock_effect = SimpleNamespace(
            name="FlatOneSecCDR",
            is_expired=False,
            get_effective_modifiers=lambda: [mock_mod],
        )
        player.effects["FlatOneSecCDR"] = mock_effect

        mock_ability = SimpleNamespace(fqn=target_fqn, tags=frozenset())
        # Base 15s cooldown with flat -1s reduction should be 14.0s (NOT 0.0s!)
        actual_cd = player.calculate_cooldown(base_cooldown=15.0, ability=mock_ability)
        self.assertEqual(actual_cd, 14.0, f"Expected 14.0s after -1s flat reduction, got {actual_cd}s")

    def test_percent_cooldown_reduction(self):
        player = Player("TestInquisitor", abilities={}, passives={})
        player.stats["Alacrity"] = 0.0

        target_fqn = "abl.test.strike"
        # -10% cooldown reduction on 10s base cooldown -> 9.0s
        mock_mod = Modifier(stat="STAT_abl_time_cooldown", value=-0.10, targets=frozenset([target_fqn]), is_percent=True)
        mock_effect = SimpleNamespace(
            name="TenPctCDR",
            is_expired=False,
            get_effective_modifiers=lambda: [mock_mod],
        )
        player.effects["TenPctCDR"] = mock_effect

        mock_ability = SimpleNamespace(fqn=target_fqn, tags=frozenset())
        actual_cd = player.calculate_cooldown(base_cooldown=10.0, ability=mock_ability)
        self.assertEqual(actual_cd, 9.0, f"Expected 9.0s after -10% reduction, got {actual_cd}s")

    def test_flat_one_force_cost_reduction_does_not_wipe_cost(self):
        player = Player("TestInquisitor", abilities={}, passives={})
        target_name = "test_ability"
        mock_mod = Modifier(stat="STAT_abl_cost_force", value=-1.0, targets=frozenset([target_name]), is_percent=False)
        mock_effect = SimpleNamespace(
            name="FlatOneCost",
            is_expired=False,
            get_effective_modifiers=lambda: [mock_mod],
        )
        player.effects["FlatOneCost"] = mock_effect

        player.ability_db[target_name] = SimpleNamespace(fqn=target_name, tags=frozenset())

        # Base 20 Force cost with flat -1 reduction should be 19.0 (NOT 0.0!)
        actual_cost = player.calculate_resource_cost(ability_name=target_name, base_cost=20.0, apply=False)
        self.assertEqual(actual_cost, 19.0, f"Expected 19.0 Force after -1 flat reduction, got {actual_cost}")

    def test_percent_force_cost_reduction(self):
        player = Player("TestInquisitor", abilities={}, passives={})
        target_name = "test_ability"
        mock_mod = Modifier(stat="STAT_abl_cost_force", value=-0.10, targets=frozenset([target_name]), is_percent=True)
        mock_effect = SimpleNamespace(
            name="TenPctCost",
            is_expired=False,
            get_effective_modifiers=lambda: [mock_mod],
        )
        player.effects["TenPctCost"] = mock_effect

        player.ability_db[target_name] = SimpleNamespace(fqn=target_name, tags=frozenset())

        # Base 20 Force cost with -10% reduction should be 18.0
        actual_cost = player.calculate_resource_cost(ability_name=target_name, base_cost=20.0, apply=False)
        self.assertEqual(actual_cost, 18.0, f"Expected 18.0 Force after -10% reduction, got {actual_cost}")


if __name__ == "__main__":
    unittest.main()
