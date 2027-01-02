import sys
import unittest
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.swtorsim.combat_math import accuracy_roll
from src.swtorsim.entities import Dummy, Player
from src.swtorsim.modifiers import Modifier


class ChannelAccuracyTests(unittest.TestCase):
    """Verifies channel-specific accuracy stats: Melee (114), Ranged (120), Force (232), Tech (233), and Dual Wield (126)."""

    def setUp(self):
        self.player = Player("TestSniper", abilities={}, passives={})
        self.player.stats["Main Accuracy"] = 1.00  # 100% base
        self.player.stats["Off Accuracy"] = 0.67
        self.target = Dummy("TargetDummy", hp=1000000)

    def _add_caster_effect(self, name: str, modifiers: list[Modifier]):
        mock_effect = SimpleNamespace(
            name=name,
            is_expired=False,
            get_effective_modifiers=lambda: modifiers,
        )
        self.player.effects[name] = mock_effect

    def _add_target_effect(self, name: str, modifiers: list[Modifier]):
        mock_effect = SimpleNamespace(
            name=name,
            is_expired=False,
            get_effective_modifiers=lambda: modifiers,
        )
        self.target.effects[name] = mock_effect

    def test_recalculate_stats_channel_isolation(self):
        # Untargeted +5% Melee accuracy & +3% Force accuracy
        mod_melee = Modifier(stat="STAT_cbt_melee_accuracy", value=0.05)
        mod_force = Modifier(stat="232", value=0.03)
        self._add_caster_effect("PassiveAcc", [mod_melee, mod_force])

        self.player.recalculate_stats()
        # Main Accuracy is 1.0 (base)
        self.assertEqual(self.player.stats["Main Accuracy"], 1.0)
        # Melee Accuracy = 1.0 + 0.05 = 1.05
        self.assertAlmostEqual(self.player.stats["Melee Accuracy"], 1.05)
        # Force Accuracy = 1.0 + 0.03 = 1.03
        self.assertAlmostEqual(self.player.stats["Force Accuracy"], 1.03)
        # Ranged and Tech Accuracy remain at 1.0
        self.assertAlmostEqual(self.player.stats["Ranged Accuracy"], 1.0)
        self.assertAlmostEqual(self.player.stats["Tech Accuracy"], 1.0)

    def test_melee_accuracy_hits_against_defense(self):
        # Target has 10% defense. Base 100% accuracy has 90% hit chance (10% miss).
        # Adding +10% Melee accuracy (114) raises effective melee accuracy to 110%, ensuring 100% hit chance!
        mod = Modifier(stat="STAT_cbt_melee_accuracy", value=0.10)
        self._add_caster_effect("MeleeAccBuff", [mod])
        self.player.recalculate_stats()  # untargeted accuracy is part of the stat sheet

        # Melee attack (type 1) must never miss
        for _ in range(50):
            hit = accuracy_roll(
                self.player,
                hand="main",
                attack_type=1,
                target=self.target,
            )
            self.assertTrue(hit, "Melee attack with 110% accuracy should never miss against 10% defense!")

    def test_tech_accuracy_does_not_bleed_into_melee(self):
        # Adding +50% Tech accuracy (233) should NOT increase Melee hit chance!
        mod = Modifier(stat="STAT_cbt_tech_accuracy", value=0.50)
        self._add_caster_effect("TechBuff", [mod])

        self.player.recalculate_stats()
        self.assertAlmostEqual(self.player.stats["Melee Accuracy"], 1.0)
        self.assertAlmostEqual(self.player.stats["Tech Accuracy"], 1.5)

        # Against 10% defense a melee attack hits 90% of the time, so a 0.95 roll misses; Tech always hits.
        with patch("src.swtorsim.combat_math.random.random", return_value=0.95):
            self.assertFalse(accuracy_roll(self.player, hand="main", attack_type=1, target=self.target),
                             "Tech accuracy must not boost Melee attacks!")
            self.assertTrue(accuracy_roll(self.player, hand="main", attack_type=4, target=self.target),
                            "Tech attack should benefit from Tech accuracy bonus!")

    def test_ranged_accuracy_and_defense(self):
        # Target has base 10% defense. Add +20% Ranged defense on target (121).
        mod_def = Modifier(stat="STAT_cbt_ranged_defense", value=0.20)
        self._add_target_effect("RangedShield", [mod_def])

        # Attacker adds +30% Ranged accuracy (120)
        mod_acc = Modifier(stat="STAT_cbt_ranged_accuracy", value=0.30)
        self._add_caster_effect("TargetAcquired", [mod_acc])
        self.player.recalculate_stats()

        # Base 1.0 + 0.30 = 1.30 acc; Target def = 0.10 + 0.20 = 0.30 def.
        # Hit chance = 1.30 - 0.30 = 1.00 (100% hit chance)
        for _ in range(50):
            hit = accuracy_roll(
                self.player,
                hand="main",
                attack_type=2,  # Ranged
                target=self.target,
            )
            self.assertTrue(hit, "Ranged attack with sufficient accuracy should never miss!")

    def test_force_accuracy_against_force_defense(self):
        # The dummy resists 10% of Force attacks.
        # Target gains +50% Force defense (234) (e.g. Force Shroud)
        mod_shroud = Modifier(stat="STAT_cbt_force_defense", value=0.50)
        self._add_target_effect("ForceShroud", [mod_shroud])

        # Caster gains +61% Force accuracy (232)
        mod_acc = Modifier(stat="232", value=0.61)
        self._add_caster_effect("ForceFocus", [mod_acc])
        self.player.recalculate_stats()

        # Hit chance = (1.0 + 0.61) - (0.10 + 0.50) = 1.01 (100% hit chance)
        for _ in range(50):
            hit = accuracy_roll(
                self.player,
                hand="main",
                attack_type=3,  # Force
                target=self.target,
            )
            self.assertTrue(hit, "Force attack counteracting Force defense should hit!")

    def test_ability_targeted_accuracy_buff(self):
        target_fqn = "abl.sniper.ambush"
        # Only Ambush gets +50% accuracy
        mod = Modifier(
            stat="STAT_cbt_ranged_accuracy",
            value=0.50,
            targets=frozenset([target_fqn]),
        )
        self._add_caster_effect("FocusedAmbush", [mod])

        self.player.stats["Main Accuracy"] = 0.10  # Very low base

        # Ambush benefits and can hit
        ambush_hits = sum(
            accuracy_roll(
                self.player,
                hand="main",
                attack_type=2,
                ability_fqn=target_fqn,
                target=self.target,
            )
            for _ in range(100)
        )
        self.assertGreater(ambush_hits, 20)

        # Snipe does NOT benefit and always misses (0.10 - 0.10 = 0.0)
        snipe_hits = sum(
            accuracy_roll(
                self.player,
                hand="main",
                attack_type=2,
                ability_fqn="abl.sniper.snipe",
                target=self.target,
            )
            for _ in range(20)
        )
        self.assertEqual(snipe_hits, 0)


if __name__ == "__main__":
    unittest.main()
