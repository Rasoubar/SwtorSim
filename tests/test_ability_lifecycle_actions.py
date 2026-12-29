import sys
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from src.swtorsim.abilities import (
    Ability,
    AbilityBlueprint,
    Effect,
    Branch,
    execute_single_action,
)
from src.swtorsim.effects import ActiveChannel
from src.swtorsim.entities import Player, Dummy
from src.swtorsim.engine import Simulation


class AbilityLifecycleActionsTests(unittest.TestCase):
    """Verifies ability_cancel, cooldown, and global_cooldown actions."""

    def setUp(self):
        self.sim = Simulation()
        self.sim.current_time = 10.0

        self.player = Player("TestAgent", abilities={}, passives={})
        self.player.level = 80
        self.player.base_stats["Alacrity Rating"] = 0.0
        self.player.recalculate_stats()
        self.dummy = Dummy("TargetDummy", hp=1000000)

    def test_ability_cancel_channel(self):
        """ability_cancel should immediately terminate active channel and set flags to False/None."""
        bp = AbilityBlueprint(
            fqn="abl.test.channel",
            name="Test Channel",
            type="active",
            energy_cost=0.0,
            base_gcd=1.5,
            cooldown=0.0,
            activation={"type": 2, "cast_time": 3.0, "channel": True},
            effects={},
        )
        abl = Ability(bp)
        channel = ActiveChannel(
            name=abl.name,
            total_ticks=3,
            tick_interval=1.0,
            ability=abl,
            duration=3.0,
            caster=self.player,
            target=self.dummy,
        )
        self.player.active_channel = channel
        self.player.is_channeling = True

        action = {"action_type": "ability_cancel"}
        execute_single_action(self.sim, self.player, self.dummy, action, "Test Channel", ability=abl)

        self.assertFalse(self.player.is_channeling)
        self.assertIsNone(self.player.active_channel)
        self.assertTrue(channel.is_finished)

    def test_ability_cancel_cast(self):
        """ability_cancel should cancel hard casting states."""
        self.player.is_casting = True
        self.player.active_cast = object()

        action = {"action_type": "ability_cancel"}
        execute_single_action(self.sim, self.player, self.dummy, action, "Test Cast")

        self.assertFalse(self.player.is_casting)
        self.assertIsNone(self.player.active_cast)

    def test_cooldown_action_respects_alacrity(self):
        """cooldown action with ignore_alacrity=False should reduce cooldown with alacrity."""
        bp = AbilityBlueprint(
            fqn="abl.bounty_hunter.shoulder_cannon",
            name="Shoulder Cannon",
            type="active",
            energy_cost=0.0,
            base_gcd=0.0,
            cooldown=90.0,
            effects={},
        )
        abl = Ability(bp)

        # Set 10% alacrity
        self.player.stats["Alacrity"] = 0.10

        action = {
            "action_type": "cooldown",
            "bools": {"ignore_alacrity": False},
        }
        execute_single_action(self.sim, self.player, self.dummy, action, "Shoulder Cannon", ability=abl)

        expected_cd = self.player.calculate_cooldown(90.0, ability=abl)
        self.assertEqual(expected_cd, 81.9)
        self.assertAlmostEqual(self.player.cooldowns["Shoulder Cannon"], round(10.0 + expected_cd, 4), places=4)

    def test_cooldown_action_ignores_alacrity(self):
        """cooldown action with ignore_alacrity=True should lock cooldown for the full unreduced duration."""
        bp = AbilityBlueprint(
            fqn="abl.bounty_hunter.kolto_overload",
            name="Kolto Overload",
            type="active",
            energy_cost=0.0,
            base_gcd=1.5,
            cooldown=180.0,
            effects={},
        )
        abl = Ability(bp)

        # Set 15% alacrity
        self.player.stats["Alacrity"] = 0.15

        action = {
            "action_type": "cooldown",
            "bools": {"ignore_alacrity": True},
        }
        execute_single_action(self.sim, self.player, self.dummy, action, "Kolto Overload", ability=abl)

        # Cooldown must be exactly current_time + 180.0 without alacrity compression
        self.assertEqual(self.player.cooldowns["Kolto Overload"], 190.0)

    def test_cooldown_action_custom_duration(self):
        """cooldown action with a custom duration parameter should apply that duration."""
        bp = AbilityBlueprint(
            fqn="abl.test.custom_cooldown",
            name="Custom Cooldown Spell",
            type="active",
            energy_cost=0.0,
            base_gcd=1.5,
            cooldown=60.0,
            effects={},
        )
        abl = Ability(bp)

        action = {
            "action_type": "cooldown",
            "floats": {"duration": 25.0},
            "bools": {"ignore_alacrity": True},
        }
        execute_single_action(self.sim, self.player, self.dummy, action, "Custom Cooldown Spell", ability=abl)

        self.assertEqual(self.player.cooldowns["Custom Cooldown Spell"], 35.0)

    def test_global_cooldown_action(self):
        """global_cooldown action should advance actor's next_gcd respecting alacrity."""
        self.player.stats["Alacrity"] = 0.10
        action = {
            "action_type": "global_cooldown",
            "duration": 1.5,
        }
        execute_single_action(self.sim, self.player, self.dummy, action, "Take Cover")

        expected_gcd = self.player.calculate_gcd(1.5)
        self.assertAlmostEqual(self.player.next_gcd, round(10.0 + expected_gcd, 4), places=4)

    def test_take_cover_global_cooldown_duration_3s(self):
        """Take Cover blueprint specifies a 3.0s duration on global_cooldown (effTimeIntervalParams key 18 = 3000ms)."""
        action = {
            "action_type": "global_cooldown",
            "duration": 3.0,
            "intervals": {"18": 3.0},
        }
        self.player.stats["Alacrity"] = 0.0
        execute_single_action(self.sim, self.player, self.dummy, action, "Take Cover")

        expected_gcd = self.player.calculate_gcd(3.0)
        self.assertEqual(expected_gcd, 3.0)
        self.assertEqual(self.player.next_gcd, 13.0)

    def test_channel_clipping_via_ability_cancel_on_low_resource(self):
        """Channeled abilities with ability_cancel branch clip mid-channel when resources drop below threshold."""
        sim = Simulation()
        sim.player = self.player
        sim.target = self.dummy
        self.player._sim_ref = sim

        cancel_branch = Branch(
            index=1,
            triggers=[{"trigger": "on_apply"}, {"trigger": "on_tick", "tick_number": 0}],
            conditions={
                "list": [
                    {
                        "id": "c_energy_low",
                        "type": "has_specified_resource_amount",
                        "negated": False,
                        "actor": "caster",
                        "comparison": "lt",
                        "floats": {"resource_amount": 5.0},
                        "ints": {"resource_type": 2},
                    }
                ],
                "logic": {"condition": "c_energy_low"},
            },
            actions=[{"action_type": "ability_cancel"}],
        )
        dmg_branch = Branch(
            index=2,
            triggers=[{"trigger": "on_apply"}, {"trigger": "on_tick", "tick_number": 0}],
            conditions={
                "list": [
                    {
                        "id": "c_energy_ok",
                        "type": "has_specified_resource_amount",
                        "negated": False,
                        "actor": "caster",
                        "comparison": "gte",
                        "floats": {"resource_amount": 5.0},
                        "ints": {"resource_type": 2},
                    }
                ],
                "logic": {"condition": "c_energy_ok"},
            },
            actions=[{"action_type": "damage", "attack_type": 2, "damage_type": 2, "coeff": 1.0, "amp": 0.0, "shp_min": 0.0, "shp_max": 0.0}],
            is_attack=True,
        )
        spend_branch = Branch(
            index=3,
            triggers=[{"trigger": "on_apply"}, {"trigger": "on_tick", "tick_number": 0}],
            conditions={
                "list": [
                    {
                        "id": "c_energy_ok",
                        "type": "has_specified_resource_amount",
                        "negated": False,
                        "actor": "caster",
                        "comparison": "gte",
                        "floats": {"resource_amount": 5.0},
                        "ints": {"resource_type": 2},
                    }
                ],
                "logic": {"condition": "c_energy_ok"},
            },
            actions=[{"action_type": "spend_energy", "floats": {"amount": 5.0}}],
        )
        eff = Effect(
            number=1,
            entry=True,
            branches=[cancel_branch, dmg_branch, spend_branch],
            tick_interval=1.0,
            is_passive=True,  # "during channel": the channel's own effect ticks
        )
        bp = AbilityBlueprint(
            fqn="abl.test.channeled_shots",
            name="Channeled Shots",
            type="active",
            energy_cost=0.0,
            base_gcd=1.5,
            cooldown=0.0,
            activation={"type": "channel", "duration": 3.0},
            effects={1: eff},
            entry_effect_ids=[1],
        )
        abl = Ability(bp)

        # Set player energy to 8.0: tick 0 (on_apply) succeeds and spends 5.0 -> leaves 3.0.
        # At tick 1 (t=1.0), energy is 3.0 (< 5.0), triggering ability_cancel.
        self.player.resource.current_value = 8.0

        cast_success = abl.cast(self.player, self.dummy, sim)
        self.assertTrue(cast_success)
        self.assertEqual(self.player.resource.current_value, 3.0)
        self.assertTrue(self.player.is_channeling)
        self.assertIsNotNone(self.player.active_channel)

        # Advance to t=1.05 (Tick 1)
        sim.run_timed(duration=1.05, target=self.dummy)

        # Channel must be clipped via ability_cancel!
        self.assertFalse(self.player.is_channeling)
        self.assertIsNone(self.player.active_channel)
        # Energy remained 3.0 (spend_energy was blocked by energy < 5.0)
        self.assertEqual(self.player.resource.current_value, 3.0)


if __name__ == "__main__":
    unittest.main()
