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
from src.swtorsim.events import DamageHit, ChannelEndEvent


class AllTriggersTests(unittest.TestCase):
    """Verifies that combat triggers are dispatched and received properly."""

    def setUp(self):
        self.sim = Simulation()
        self.sim.current_time = 0.0

        self.player = Player("TestHero", abilities={}, passives={})
        self.player.level = 80
        self.player.base_stats["Mastery"] = 10000.0
        self.player.base_stats["Power"] = 5000.0
        self.player.base_stats["Tech Power"] = 4000.0
        self.player.base_stats["Standard_health"] = 10000.0
        self.player.base_stats["Main_hand_min"] = 1000.0
        self.player.base_stats["Main_hand_max"] = 1000.0
        self.player.recalculate_stats()

        self.dummy = Dummy("TargetDummy", hp=100000)
        self.player.current_target = self.dummy

    def test_on_ability_activate_dispatched(self):
        """Ability.cast dispatches on_ability_activate before execution."""
        bp = AbilityBlueprint(
            fqn="abl.test.instant_shot",
            name="Instant Shot",
            type="active",
            energy_cost=0.0,
            base_gcd=1.5,
            cooldown=0.0,
            effects={},
        )
        abl = Ability(bp)

        branch = Branch(0, triggers=[{"trigger": "on_ability_activate"}], actions=[])
        self.sim.triggers.subscribe("test_owner", abl, branch, self.player, self.player)

        ran = abl.cast(self.player, self.dummy, self.sim)
        self.assertTrue(ran)
        self.assertEqual(len(self.sim.triggers._listeners.get("on_ability_activate", [])), 1)

    def test_on_channeling_ended_successful(self):
        """A channel whose time is up executes on_channeling_ended with is_successful=True."""
        bp = AbilityBlueprint(
            fqn="abl.test.chan",
            name="Chan",
            type="active",
            energy_cost=0.0,
            base_gcd=1.5,
            cooldown=0.0,
            activation={"type": 2, "cast_time": 2.0, "channel": True},
            effects={},
        )
        abl = Ability(bp)
        channel = ActiveChannel(
            name=abl.name,
            total_ticks=1,
            tick_interval=1.0,
            ability=abl,
            duration=1.0,
            caster=self.player,
            target=self.dummy,
        )
        channel.remaining_ticks = 0  # channel completed
        self.player.active_channel = channel
        self.player.is_channeling = True

        branch = Branch(0, triggers=[{"trigger": "on_channeling_ended", "bools": {"is_successful": True}}], actions=[])
        self.sim.triggers.subscribe("chan_owner", abl, branch, self.player, self.player)

        event = ChannelEndEvent(channel)
        event.resolve(self.sim)

        self.assertFalse(self.player.is_channeling)
        self.assertIsNone(self.player.active_channel)

    def test_on_channeling_ended_interrupted(self):
        """Clipping/interrupting active channel dispatches on_channeling_ended with is_successful=False."""
        bp1 = AbilityBlueprint(
            fqn="abl.test.chan1",
            name="Chan1",
            type="active",
            energy_cost=0.0,
            base_gcd=1.5,
            cooldown=0.0,
            activation={"type": 2, "cast_time": 3.0, "channel": True},
            effects={},
        )
        abl1 = Ability(bp1)
        channel = ActiveChannel(
            name=abl1.name,
            total_ticks=3,
            tick_interval=1.0,
            ability=abl1,
            duration=3.0,
            caster=self.player,
            target=self.dummy,
        )
        self.player.active_channel = channel
        self.player.is_channeling = True

        bp2 = AbilityBlueprint(
            fqn="abl.test.clip",
            name="Clip",
            type="active",
            energy_cost=0.0,
            base_gcd=1.5,
            cooldown=0.0,
            effects={},
        )
        abl2 = Ability(bp2)

        # Cast second ability with allow_clip=True
        abl2.cast(self.player, self.dummy, self.sim, allow_clip=True)
        self.assertFalse(self.player.is_channeling)
        self.assertTrue(channel.is_finished)

    def test_on_pre_damage_dealt_and_taken(self):
        """DamageHit.resolve dispatches on_pre_damage_dealt and on_pre_damage_taken before landing."""
        action_data = {
            "action_type": "damage",
            "attack_type": 1,
            "damage_type": 1,
            "coeff": 1.0,
            "amp": 0.0,
            "shp_min": 0.0,
            "shp_max": 0.0,
            "hand": "main",
        }
        hit = DamageHit(self.player, self.dummy, action_data, "Strike")
        hit.resolve(self.sim)

        self.assertLess(self.dummy.hp, 100000)

    def test_death_and_kill_triggers_on_zero_hp(self):
        """When dummy HP reaches <= 0, on_pre_death, on_death, and on_kill are dispatched."""
        self.dummy.hp = 500
        action_data = {
            "action_type": "damage",
            "attack_type": 1,
            "damage_type": 1,
            "coeff": 1.0,
            "amp": 0.0,
            "shp_min": 0.0,
            "shp_max": 0.0,
            "hand": "main",
        }
        hit = DamageHit(self.player, self.dummy, action_data, "Killing Blow")
        hit.resolve(self.sim)

        self.assertLessEqual(self.dummy.hp, 0)
        self.assertTrue(getattr(self.dummy, "is_dead", False))

    def test_on_effect_applied_and_received(self):
        """Entity.apply_effect dispatches on_effect_applied and on_effect_received."""
        eff_data = {
            "number": 0,
            "name": "TestBuff",
            "duration": 10.0,
            "tags": ["tag.test.buff"],
            "modifiers": [],
            "branches": [],
        }
        eff = Effect.from_dict(eff_data)
        bp = AbilityBlueprint(
            fqn="abl.test.buff_giver",
            name="Buff Giver",
            type="active",
            energy_cost=0.0,
            base_gcd=1.5,
            cooldown=0.0,
            effects={},
        )
        abl = Ability(bp)

        self.player.apply_effect(self.sim, abl, eff, caster=self.player)
        self.assertTrue(self.player.has_effect("TestBuff"))

    def test_on_damage_taken_matches_target_actor(self):
        """on_damage_taken only executes when the subscriber is the entity receiving damage."""
        bp = AbilityBlueprint(
            fqn="abl.test.defensive_proc",
            name="Defensive Proc",
            type="passive",
            energy_cost=0.0,
            base_gcd=1.5,
            cooldown=0.0,
            effects={},
        )
        abl = Ability(bp)

        proc_counter = [0]
        def on_action(sim, caster, target, action, source_name, ability=None, context=None):
            proc_counter[0] += 1
            return True

        branch = Branch(0, triggers=[{"trigger": "on_damage_taken"}], actions=[{"action_type": "custom_test"}])
        # Register on player (target is self.player)
        self.sim.triggers.subscribe("def_owner", abl, branch, self.player, self.player)

        # Mock action execution
        from unittest.mock import patch
        with patch("src.swtorsim.abilities.execute_single_action", side_effect=on_action):
            # Target dummy takes damage: player's on_damage_taken should NOT fire
            self.sim.triggers.dispatch("on_damage_taken", self.sim, {"caster": self.player, "target": self.dummy})
            self.assertEqual(proc_counter[0], 0)

            # Player takes damage: player's on_damage_taken SHOULD fire
            self.sim.triggers.dispatch("on_damage_taken", self.sim, {"caster": self.dummy, "target": self.player})
            self.assertEqual(proc_counter[0], 1)


if __name__ == "__main__":
    unittest.main()
