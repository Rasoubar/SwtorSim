import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.swtorsim.abilities import Ability, AbilityBlueprint, Branch, Effect
from src.swtorsim.engine import Simulation
from src.swtorsim.entities import Dummy, Player
from src.swtorsim.modifiers import Modifier


class CastTimeModifierTests(unittest.TestCase):
    """Verifies Cast Time (62), Channel Time (63), and GCD (66) modifiers and cast lifecycle execution."""

    def setUp(self):
        self.player = Player("TestHero", abilities={}, passives={})
        self.player.level = 80
        self.player.base_stats["Mastery"] = 10000.0
        self.player.base_stats["Power"] = 5000.0
        self.player.base_stats["Force Power"] = 4000.0
        self.player.base_stats["Standard_health"] = 80000.0
        self.player.recalculate_stats()
        self.player.stats["Main Accuracy"] = 1.15
        self.player.stats["Off Accuracy"] = 1.15
        self.target = Dummy("TargetDummy", hp=100000)
        self.sim = Simulation()
        self.ability_fqn = "abl.test.cast_blast"
        self.player.ability_db["cast_blast"] = SimpleNamespace(
            fqn=self.ability_fqn,
            tags=frozenset(["tag.test.cast"]),
        )

    def _add_effect(self, name: str, modifiers: list[Modifier]):
        mock_effect = SimpleNamespace(
            name=name,
            is_expired=False,
            get_effective_modifiers=lambda: modifiers,
        )
        self.player.effects[name] = mock_effect

    # --- GCD MODIFIER TESTS (66 / STAT_abl_time_global_cooldown) ---

    def test_calculate_gcd_base_and_alacrity(self):
        # Base 1.5s GCD with 0 alacrity -> 1.5s
        self.assertEqual(self.player.calculate_gcd(1.5), 1.5)

        # 10% alacrity (1.5 / 1.1 = 1.3636s -> rounded up to nearest tenth = 1.4s)
        self.player.stats["Alacrity"] = 0.10
        self.assertEqual(self.player.calculate_gcd(1.5), 1.4)

    def test_calculate_gcd_flat_modifier(self):
        # Stat 66 flat -0.5s on base 1.5s GCD -> 1.0s
        mod = Modifier(
            stat="STAT_abl_time_global_cooldown",
            value=-0.5,
            targets=frozenset([self.ability_fqn]),
            is_percent=False,
        )
        self._add_effect("FastGCD", [mod])

        mock_abl = SimpleNamespace(fqn=self.ability_fqn, tags=frozenset(["tag.test.cast"]))
        gcd = self.player.calculate_gcd(1.5, ability=mock_abl)
        self.assertEqual(gcd, 1.0)

    def test_calculate_gcd_zero_handling(self):
        # Zero base GCD remains 0.0
        self.assertEqual(self.player.calculate_gcd(0.0), 0.0)

    # --- CAST TIME MODIFIER TESTS (62 / STAT_abl_time_casting) ---

    def test_calculate_cast_time_flat_reduction(self):
        # Stat 62 (STAT_abl_time_casting) flat -0.5s reduction on 2.0s cast -> 1.5s
        mod = Modifier(
            stat="STAT_abl_time_casting",
            value=-0.5,
            targets=frozenset([self.ability_fqn]),
            is_percent=False,
        )
        self._add_effect("FastCast", [mod])

        mock_abl = SimpleNamespace(fqn=self.ability_fqn, tags=frozenset(["tag.test.cast"]))
        cast_time = self.player.calculate_cast_time(2.0, ability=mock_abl)
        self.assertEqual(cast_time, 1.5)

    def test_calculate_cast_time_percentage_reduction_and_alacrity(self):
        # Stat 62 (STAT_abl_time_casting) -50% reduction on 2.0s cast -> 1.0s
        # Plus 10% alacrity: 1.0 / 1.1 = 0.9091s
        self.player.stats["Alacrity"] = 0.10
        mod = Modifier(
            stat="62",
            value=-0.50,
            targets=frozenset([self.ability_fqn]),
            is_percent=True,
        )
        self._add_effect("HalfCast", [mod])

        mock_abl = SimpleNamespace(fqn=self.ability_fqn, tags=frozenset(["tag.test.cast"]))
        cast_time = self.player.calculate_cast_time(2.0, ability=mock_abl)
        self.assertAlmostEqual(cast_time, 1.0 / 1.1, places=4)

    # --- CHANNEL TIME MODIFIER TESTS (63 / STAT_abl_time_channeling) ---

    def test_calculate_channel_duration_flat_reduction(self):
        # Stat 63 (STAT_abl_time_channeling) flat -1.0s reduction on 3.0s channel -> 2.0s
        mod = Modifier(
            stat="STAT_abl_time_channeling",
            value=-1.0,
            targets=frozenset([self.ability_fqn]),
            is_percent=False,
        )
        self._add_effect("ShortChannel", [mod])

        mock_abl = SimpleNamespace(fqn=self.ability_fqn, tags=frozenset(["tag.test.cast"]))
        chan_time = self.player.calculate_channel_duration(3.0, ability=mock_abl)
        self.assertEqual(chan_time, 2.0)

    def test_calculate_channel_duration_percentage_reduction(self):
        # Stat 63 percentage -20% on 3.0s channel -> 2.4s
        mod = Modifier(
            stat="63",
            value=-0.20,
            targets=frozenset([self.ability_fqn]),
            is_percent=True,
        )
        self._add_effect("EmpoweredScans", [mod])

        mock_abl = SimpleNamespace(fqn=self.ability_fqn, tags=frozenset(["tag.test.cast"]))
        chan_time = self.player.calculate_channel_duration(3.0, ability=mock_abl)
        self.assertAlmostEqual(chan_time, 2.4, places=4)

    # --- END-TO-END CAST EXECUTION & INTERRUPT LIFECYCLE ---

    def test_cast_activation_lifecycle_and_deferred_damage(self):
        # Create ability blueprint with 2.0s cast activation
        dmg_action = {
            "action_type": "damage",
            "amount_min": 5000.0,
            "amount_max": 5000.0,
            "damage_type": 2,
            "attack_type": 3,
            "coeff": 1.0,
            "amp": 0.0,
            "shp_min": 0.05,
            "shp_max": 0.05,
        }
        branch = Branch(
            index=1,
            actions=[dmg_action],
            triggers=[{"trigger": "on_apply"}],
            is_attack=True,
        )
        effect = Effect(
            number=1,
            entry=True,
            branches=[branch],
        )
        blueprint = AbilityBlueprint(
            name="Hard Cast Blast",
            fqn="abl.test.hard_cast",
            type="active",
            cooldown=0.0,
            base_gcd=1.5,
            energy_cost=0.0,
            triggers_gcd=True,
            activation={"type": "cast", "duration": 2.0},
            effects={1: effect},
            entry_effect_ids=[1],
            tags=["tag.abl.utility.aggressive_action"],
        )

        ability = Ability(blueprint)
        self.player.ability_db["hard_cast"] = ability

        initial_hp = self.target.hp
        # Cast begins at t=0.0
        success = ability.cast(self.player, self.target, self.sim)
        self.assertTrue(success)
        self.assertTrue(self.player.is_casting)
        self.assertIs(self.player.active_cast, ability)
        # Damage must NOT have landed yet at t=0.0!
        self.assertEqual(self.target.hp, initial_hp)

        # Another ability cannot cast while casting (protected cast bar)
        self.assertFalse(ability.can_cast(self.player, self.target, self.sim, allow_clip=False))

        # Advance sim by 1.0s (mid-cast)
        self.sim.run_timed(1.0)
        self.assertTrue(self.player.is_casting)
        self.assertEqual(self.target.hp, initial_hp)

        # Advance sim to 2.05s (cast finished at 2.0s)
        self.sim.run_timed(2.05)
        self.assertFalse(self.player.is_casting)
        self.assertIsNone(self.player.active_cast)
        # Damage has now landed!
        self.assertLess(self.target.hp, initial_hp)

    def test_cast_interruption_aborts_damage(self):
        # Create ability blueprint with 2.0s cast activation
        dmg_action = {
            "action_type": "damage",
            "amount_min": 10000.0,
            "amount_max": 10000.0,
            "damage_type": 2,
            "attack_type": 3,
            "coeff": 1.0,
            "amp": 0.0,
            "shp_min": 0.05,
            "shp_max": 0.05,
        }
        branch = Branch(
            index=1,
            actions=[dmg_action],
            triggers=[{"trigger": "on_apply"}],
            is_attack=True,
        )
        effect = Effect(
            number=1,
            entry=True,
            branches=[branch],
        )
        slow_bp = AbilityBlueprint(
            name="Slow Cast",
            fqn="abl.test.slow_cast",
            type="active",
            cooldown=0.0,
            base_gcd=1.5,
            energy_cost=0.0,
            triggers_gcd=True,
            activation={"type": "cast", "duration": 2.0},
            effects={1: effect},
            entry_effect_ids=[1],
            tags=["tag.abl.utility.aggressive_action"],
        )
        slow_abl = Ability(slow_bp)

        instant_bp = AbilityBlueprint(
            name="Interrupting Jab",
            fqn="abl.test.jab",
            type="active",
            cooldown=0.0,
            base_gcd=1.5,
            energy_cost=0.0,
            triggers_gcd=False,
            activation={"type": "instant"},
            effects={},
            entry_effect_ids=[],
            tags=[],
        )
        instant_abl = Ability(instant_bp)

        initial_hp = self.target.hp
        slow_abl.cast(self.player, self.target, self.sim)
        self.assertTrue(self.player.is_casting)

        # Advance 0.5s into cast
        self.sim.run_timed(0.5)

        # Force clip/interrupt with instant ability
        clipped = instant_abl.cast(self.player, self.target, self.sim, allow_clip=True)
        self.assertTrue(clipped)
        # Cast was aborted
        self.assertFalse(self.player.is_casting)
        self.assertIsNone(self.player.active_cast)

        # Run past the original 2.0s mark
        self.sim.run_timed(2.5)
        # Verify Slow Cast damage NEVER landed because it was interrupted!
        self.assertEqual(self.target.hp, initial_hp)
        self.assertFalse(self.player.is_casting)
        self.assertIsNone(self.player.active_cast)

        # Run past the original 2.0s mark
        self.sim.run_timed(2.5)
        # Verify Slow Cast damage NEVER landed because it was interrupted!
        self.assertEqual(self.target.hp, initial_hp)


if __name__ == "__main__":
    unittest.main()
