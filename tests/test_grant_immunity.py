import sys
import os
import unittest
from pathlib import Path
from unittest.mock import patch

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
from src.swtorsim.entities import Player, Dummy
from src.swtorsim.engine import Simulation
from src.swtorsim.effects import ActiveEffect


class GrantImmunityTests(unittest.TestCase):
    """Verifies grant_immunity registration, effect resistance without branch abortion,
    attack miss abort behavior, and interrupt immunity."""

    def setUp(self):
        self.sim = Simulation()
        self.sim.current_time = 0.0

        self.player = Player("Attacker", abilities={}, passives={})
        self.player.level = 80
        self.player.base_stats["Main_hand_min"] = 1000.0
        self.player.base_stats["Main_hand_max"] = 1000.0
        self.player.base_stats["Standard_health"] = 50000.0
        self.player.recalculate_stats()

        self.target = Dummy("Defender", hp=1000000)
        self.target.is_player = False

        self.sim.player = self.player
        self.sim.target = self.target
        self.player._sim_ref = self.sim

    def test_grant_immunity_registers_tags_on_active_effect(self):
        """grant_immunity registers immunity tags on the active effect while active."""
        eff = ActiveEffect(
            fqn="test.buff.entrench",
            name="Entrench",
            duration=20.0,
            expires_at=20.0,
        )
        self.player.effects["Entrench"] = eff

        action = {
            "action_type": "grant_immunity",
            "tags": [
                "tag.abl.debuff.knockdown",
                "tag.abl.debuff.physics",
                "tag.abl.debuff.stun",
                "tag.abl.debuff.interrupt",
            ],
        }
        context = {"active_effect": eff}
        execute_single_action(self.sim, self.player, self.player, action, "Entrench", context=context)

        self.assertTrue(self.player.has_immunity("tag.abl.debuff.stun"))
        self.assertTrue(self.player.has_immunity("tag.abl.debuff.interrupt"))
        self.assertTrue(self.player.has_immunity("tag.abl.debuff.knockdown"))
        self.assertFalse(self.player.has_immunity("tag.abl.debuff.burn"))

    def test_immunity_expires_when_active_effect_expires(self):
        """Immunities on an active effect are removed when the effect expires."""
        eff = ActiveEffect(
            fqn="test.buff.temporary_immunity",
            name="TempImmunity",
            duration=5.0,
            expires_at=5.0,
            immunities={"tag.abl.debuff.stun"},
        )
        self.player.effects["TempImmunity"] = eff
        self.assertTrue(self.player.has_immunity("tag.abl.debuff.stun"))

        # Effect expires
        eff.is_expired = True
        self.assertFalse(self.player.has_immunity("tag.abl.debuff.stun"))

    def test_effect_resisted_by_immunity_does_not_abort_branch(self):
        """When an enemy is immune to an effect, the effect is skipped but the branch continues."""
        # Defender has stun immunity
        self.target._base_immunities.add("tag.abl.debuff.stun")

        # Create stun effect (persistent debuff tagged with stun)
        stun_effect = Effect(
            number=2,
            entry=False,
            duration=4.0,
            tags=["tag.abl.debuff.stun"],
            name="StunDebuff",
        )

        dummy_bp = AbilityBlueprint(
            fqn="test.abl.strike_and_stun",
            name="StrikeAndStun",
            type="active",
            energy_cost=0.0,
            base_gcd=1.5,
            cooldown=0.0,
        )
        ability = Ability(dummy_bp)
        ability.effects[2] = stun_effect

        # Branch with: Action 0 = damage, Action 1 = call_effect (stun), Action 2 = resource gain
        branch = Branch(
            index=1,
            actions=[
                {
                    "action_type": "damage",
                    "damage_type": 1,
                    "coeff": 1.0,
                    "shp_min": 1.0,
                    "shp_max": 1.0,
                },
                {
                    "action_type": "call_effect",
                    "effect": 2,
                    "to_actor": "target",
                },
                {
                    "action_type": "energy_recovery",
                    "value": 10.0,
                },
            ],
        )

        initial_hp = self.target.hp
        self.player.resource.current_value = 50.0
        initial_force = 50.0

        with patch("src.swtorsim.abilities.accuracy_roll", return_value=True):
            ran, success = branch.execute(self.sim, self.player, self.target, ability=ability)

        self.assertTrue(ran)
        self.assertTrue(success)

        # 1. Damage landed
        self.assertLess(self.target.hp, initial_hp)

        # 2. Stun was resisted (not in defender's active effects)
        stun_keys = [k for k in self.target.effects if "stun" in k.lower()]
        self.assertEqual(len(stun_keys), 0)

        # 3. Subsequent action (energy recovery) ran successfully!
        self.assertGreater(self.player.resource.current_value, initial_force)

    def test_missed_damage_roll_aborts_subsequent_branch_actions(self):
        """When an attack misses accuracy, subsequent actions in that branch abort."""
        dot_effect = Effect(
            number=2,
            entry=False,
            duration=10.0,
            tick_interval=2.0,
            tags=["tag.abl.debuff.damage_over_time"],
            name="TestDoT",
        )

        dummy_bp = AbilityBlueprint(
            fqn="test.abl.strike_and_dot",
            name="StrikeAndDoT",
            type="active",
            energy_cost=0.0,
            base_gcd=1.5,
            cooldown=0.0,
        )
        ability = Ability(dummy_bp)
        ability.effects[2] = dot_effect

        branch = Branch(
            index=1,
            actions=[
                {
                    "action_type": "damage",
                    "damage_type": 1,
                    "coeff": 1.0,
                    "shp_min": 1.0,
                    "shp_max": 1.0,
                },
                {
                    "action_type": "call_effect",
                    "effect": 2,
                    "to_actor": "target",
                    # the game's result gate: only when the attack landed
                    "results": ["effResultCrit", "effResultGlance", "effResultOk"],
                },
            ],
        )

        initial_hp = self.target.hp

        # Force accuracy roll to miss
        with patch("src.swtorsim.abilities.accuracy_roll", return_value=False):
            ran, success = branch.execute(self.sim, self.player, self.target, ability=ability)

        self.assertTrue(ran)
        self.assertFalse(success)

        # 1. Damage did not land
        self.assertEqual(self.target.hp, initial_hp)

        # 2. DoT was aborted and not attached to target
        dot_keys = [k for k in self.target.effects if "dot" in k.lower()]
        self.assertEqual(len(dot_keys), 0)

    def test_interrupt_blocked_by_interrupt_immunity(self):
        """Entities with tag.abl.debuff.interrupt immunity reject interrupts."""
        self.player.is_channeling = True
        self.player.is_casting = True

        # Unprotected entity can be interrupted
        self.assertFalse(self.player.has_immunity("tag.abl.debuff.interrupt"))
        interrupted = self.player.interrupt(self.sim)
        self.assertTrue(interrupted)
        self.assertFalse(self.player.is_casting)

        # Protected entity under Entrench / Unshakeable
        self.player._base_immunities.add("tag.abl.debuff.interrupt")
        self.player.is_casting = True
        interrupted = self.player.interrupt(self.sim)
        self.assertFalse(interrupted)
        self.assertTrue(self.player.is_casting)


if __name__ == "__main__":
    unittest.main()
