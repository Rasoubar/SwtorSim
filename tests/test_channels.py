import sys
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from src.swtorsim.abilities import Ability, AbilityBlueprint, Effect, Branch
from src.swtorsim.entities import Player, Dummy
from src.swtorsim.engine import Simulation


class ChannelTests(unittest.TestCase):
    """Verifies that channeled abilities execute periodic ticks, respect Alacrity, and handle clipping."""

    def setUp(self):
        self.player = Player("TestChanneler", abilities={}, passives={})
        self.player.level = 80
        self.player.base_stats["Mastery"] = 10000.0
        self.player.base_stats["Power"] = 5000.0
        self.player.base_stats["Force Power"] = 4000.0
        self.player.base_stats["Standard_health"] = 80000.0
        self.player.recalculate_stats()
        self.player.stats["Main Accuracy"] = 1.15
        self.player.stats["Off Accuracy"] = 1.15
        self.player.stats["Force Accuracy"] = 1.15  # the channel deals Force damage; every tick must land

        self.dummy = Dummy("TargetDummy", hp=1000000)

        # Build a synthetic channeled ability: 3.0s duration, 1.0s tick interval (3 ticks)
        # Effect 1: Branch 1 deals damage on on_apply (Tick 0) and on_tick (Ticks 1, 2, 3)
        dmg_action = {
            "action_type": "damage",
            "attack_type": 3,  # Force
            "damage_type": 2,  # Energy
            "coeff": 1.0,
            "amp": 0.0,
            "shp_min": 0.05,
            "shp_max": 0.05,
        }
        branch = Branch(
            index=1,
            actions=[dmg_action],
            triggers=[
                {"trigger": "on_apply"},
                {"trigger": "on_tick", "tick_number": 0},
            ],
            is_attack=True,
        )
        effect = Effect(
            number=1,
            entry=True,
            branches=[branch],
            tick_interval=1.0,
            is_passive=True,  # "during channel": the channel's own effect ticks, not the channel
        )
        blueprint = AbilityBlueprint(
            name="Channel Blast",
            fqn="abl.test.channel_blast",
            type="active",
            cooldown=10.0,
            base_gcd=1.5,
            energy_cost=10.0,
            triggers_gcd=True,
            activation={"type": "channel", "duration": 3.0},
            effects={1: effect},
            entry_effect_ids=[1],
            tags=["tag.abl.utility.aggressive_action"],
        )
        self.ability = Ability(blueprint)
        self.player.ability_db[self.ability.name.lower().replace(" ", "_")] = self.ability
        self.player.ability_db[self.ability.fqn] = self.ability

    def test_channel_full_duration_and_ticks(self):
        """Channel should deal damage on on_apply (t=0) and on each periodic tick (t=1, t=2, t=3)."""
        sim = Simulation()
        sim.player = self.player
        sim.target = self.dummy
        self.player._sim_ref = sim

        initial_hp = self.dummy.hp

        # Cast channel at t=0.0
        success = self.ability.cast(self.player, self.dummy, sim)
        self.assertTrue(success)
        self.assertTrue(self.player.is_channeling)
        self.assertIsNotNone(self.player.active_channel)
        self.assertEqual(self.player.active_channel.total_ticks, 3)

        # Initial hit occurred at t=0 on on_apply
        self.assertLess(self.dummy.hp, initial_hp)
        hp_after_t0 = self.dummy.hp

        # Advance to t=1.0s (Tick 1)
        sim.run_timed(duration=1.05, target=self.dummy)
        self.assertTrue(self.player.is_channeling)
        self.assertLess(self.dummy.hp, hp_after_t0)
        hp_after_t1 = self.dummy.hp

        # Advance to t=2.0s (Tick 2)
        sim.run_timed(duration=2.05, target=self.dummy)
        self.assertTrue(self.player.is_channeling)
        self.assertLess(self.dummy.hp, hp_after_t1)
        hp_after_t2 = self.dummy.hp

        # Advance to t=3.05s (Tick 3 and channel completion)
        sim.run_timed(duration=3.05, target=self.dummy)
        self.assertFalse(self.player.is_channeling)
        self.assertIsNone(self.player.active_channel)
        self.assertLess(self.dummy.hp, hp_after_t2)

    def test_channel_blocks_both_gcd_and_off_gcd_by_default(self):
        """Active channels protect against both GCD and off-GCD abilities by default unless clipping is allowed."""
        sim = Simulation()
        sim.player = self.player
        sim.target = self.dummy
        self.player._sim_ref = sim

        self.ability.cast(self.player, self.dummy, sim)
        self.assertTrue(self.player.is_channeling)

        # Create a standard GCD ability
        gcd_bp = AbilityBlueprint(
            name="Strike",
            fqn="abl.test.strike",
            type="active",
            cooldown=0.0,
            base_gcd=1.5,
            energy_cost=0.0,
            triggers_gcd=True,
            entry_effect_ids=[],
        )
        gcd_abl = Ability(gcd_bp)

        # While channeling, GCD ability should be blocked
        self.assertFalse(gcd_abl.can_cast(self.player, self.dummy, sim))

        # Create an off-GCD ability (triggers_gcd=False, e.g. Recklessness)
        off_gcd_bp = AbilityBlueprint(
            name="Power Surge",
            fqn="abl.test.power_surge",
            type="active",
            cooldown=30.0,
            base_gcd=1.5,
            energy_cost=0.0,
            triggers_gcd=False,
            entry_effect_ids=[],
        )
        off_gcd_abl = Ability(off_gcd_bp)

        # By default, off-GCD ability is protected/blocked to avoid breaking the channel
        self.assertFalse(off_gcd_abl.can_cast(self.player, self.dummy, sim))

        # If clipping is explicitly permitted (allow_clip=True), off-GCD can cast and interrupts
        self.assertTrue(off_gcd_abl.can_cast(self.player, self.dummy, sim, allow_clip=True))
        success = off_gcd_abl.cast(self.player, self.dummy, sim, allow_clip=True)
        self.assertTrue(success)
        self.assertFalse(self.player.is_channeling)
        self.assertIsNone(self.player.active_channel)

    def test_channel_interruption_and_clipping(self):
        """Interrupting a channel stops future ticks from dealing damage."""
        sim = Simulation()
        sim.player = self.player
        sim.target = self.dummy
        self.player._sim_ref = sim

        self.ability.cast(self.player, self.dummy, sim)
        self.assertTrue(self.player.is_channeling)

        # Run until t=1.05s (Tick 1 has resolved)
        sim.run_timed(duration=1.05, target=self.dummy)
        hp_at_t1 = self.dummy.hp

        # Simulate clipping/interruption at t=1.2s: clear active channel
        self.player.active_channel = None
        self.player.is_channeling = False

        # Advance to t=3.5s: Ticks 2 and 3 should have aborted cleanly
        sim.run_timed(duration=3.5, target=self.dummy)
        # HP should NOT have decreased further because remaining ticks were clipped
        self.assertEqual(self.dummy.hp, hp_at_t1)

    def test_channel_alacrity_scaling(self):
        """Channel duration and tick interval compress with Alacrity."""
        # Give player 20% Alacrity (CDR = 0.20)
        self.player.stats["Alacrity"] = 0.20

        sim = Simulation()
        sim.player = self.player
        sim.target = self.dummy
        self.player._sim_ref = sim

        self.ability.cast(self.player, self.dummy, sim)
        self.assertTrue(self.player.is_channeling)

        # 3.0s duration / 1.2 = 2.5s scaled duration
        self.assertAlmostEqual(self.player.active_channel.duration, 2.5, places=3)
        # 1.0s interval / 1.2 = 0.8333s scaled interval
        self.assertAlmostEqual(self.player.active_channel.tick_interval, 1.0 / 1.2, places=3)

        # Ticks land on the next 0.1 s server frame. Run to 0.95s (tick 1, due at 0.833s, lands at 0.9s)
        sim.run_timed(duration=0.95, target=self.dummy)
        self.assertTrue(self.player.is_channeling)
        self.assertEqual(self.player.active_channel.current_tick, 1)

        # Run to 1.75s (tick 2, due at 1.667s, lands at 1.7s)
        sim.run_timed(duration=1.75, target=self.dummy)
        self.assertTrue(self.player.is_channeling)
        self.assertEqual(self.player.active_channel.current_tick, 2)

        # Run to 2.55s (Tick 3 at 2.500s should resolve and complete the channel)
        sim.run_timed(duration=2.55, target=self.dummy)
        self.assertFalse(self.player.is_channeling)
        self.assertIsNone(self.player.active_channel)


if __name__ == "__main__":
    unittest.main()
