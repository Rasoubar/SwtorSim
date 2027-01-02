import sys
import os
import unittest
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from src.swtorsim.abilities import execute_single_action
from src.swtorsim.entities import Player, Dummy
from src.swtorsim.engine import Simulation
from src.swtorsim.effects import ActiveEffect, Modifier


class SetEffectStackChargeTests(unittest.TestCase):
    """Verifies set_effect_stack_charge action handling, absolute stack assignment,
    clamping, stat recalculation on scaling effects, effect expiration on zero,
    and ensuring no on_stack_charge_increased/decreased triggers are dispatched."""

    def setUp(self):
        self.sim = Simulation()
        self.sim.current_time = 0.0

        self.player = Player("TestInquisitor", abilities={}, passives={})
        self.player.level = 80
        self.target = Dummy("BossDummy", hp=1000000)

        self.sim.player = self.player
        self.sim.target = self.target
        self.player._sim_ref = self.sim

    def test_set_stacks_absolute_value(self):
        """set_effect_stack_charge sets the exact absolute stack count (e.g. 15 down to 10)."""
        eff = ActiveEffect(
            fqn="abl.sith_inquisitor.skill.darkness.dark_ward",
            name="Dark Ward",
            stacks=15,
            max_stacks=20,
            tags=frozenset(["tag.abl.sith_inquisitor.dark_ward_glance_chance"]),
        )
        self.player.effects["Dark Ward"] = eff

        action = {
            "action_type": "set_effect_stack_charge",
            "tags": ["tag.abl.sith_inquisitor.dark_ward_glance_chance"],
            "floats": {"amount": 10.0},
            "ints": {"ability_spec": 0},
        }

        execute_single_action(
            self.sim, self.player, self.player, action, "Ward of the Continuum"
        )

        self.assertEqual(eff.stacks, 10)
        self.assertFalse(eff.is_expired)

    def test_set_stacks_clamps_to_max(self):
        """set_effect_stack_charge clamps to max_stacks if the requested amount exceeds it."""
        eff = ActiveEffect(
            fqn="test.buff.ward",
            name="TestWard",
            stacks=5,
            max_stacks=15,
            tags=frozenset(["tag.test.ward"]),
        )
        self.player.effects["TestWard"] = eff

        action = {
            "action_type": "set_effect_stack_charge",
            "tags": ["tag.test.ward"],
            "floats": {"amount": 25.0},
        }

        execute_single_action(
            self.sim, self.player, self.player, action, "TestWardCap"
        )

        self.assertEqual(eff.stacks, 15)

    def test_set_stacks_zero_expires_and_cleans_up(self):
        """Setting stacks to 0 marks effect expired and removes it from entity effects."""
        eff = ActiveEffect(
            fqn="test.buff.fading",
            name="FadingBuff",
            stacks=3,
            max_stacks=5,
            tags=frozenset(["tag.test.fading"]),
        )
        self.player.effects["FadingBuff"] = eff

        action = {
            "action_type": "set_effect_stack_charge",
            "tags": ["tag.test.fading"],
            "floats": {"amount": 0.0},
        }

        execute_single_action(
            self.sim, self.player, self.player, action, "ClearBuff"
        )

        self.assertEqual(eff.stacks, 0)
        self.assertTrue(eff.is_expired)
        self.assertNotIn("FadingBuff", self.player.effects)

    def test_resolution_by_tag_on_caster(self):
        """Resolves effect on caster when target does not have the effect."""
        eff = ActiveEffect(
            fqn="test.buff.caster_ward",
            name="CasterWard",
            stacks=8,
            max_stacks=10,
            tags=frozenset(["tag.abl.jedi_consular.kinetic_ward_glance_chance"]),
        )
        self.player.effects["CasterWard"] = eff

        action = {
            "action_type": "set_effect_stack_charge",
            "tags": ["tag.abl.jedi_consular.kinetic_ward_glance_chance"],
            "floats": {"amount": 10.0},
        }

        # Caster is player, target is enemy Dummy
        execute_single_action(
            self.sim, self.player, self.target, action, "KineticWardCap"
        )

        self.assertEqual(eff.stacks, 10)

    def test_stat_recalculation_on_scaling_effect(self):
        """Triggers recalculate_stats when setting stacks on an effect that scales with stacks."""
        mod = Modifier(
            stat="Critical Rating",
            value=100.0,
            targets=[],
            is_percent=False,
        )
        eff = ActiveEffect(
            fqn="test.buff.scaling_crit",
            name="ScalingCrit",
            stacks=1,
            max_stacks=5,
            scales_with_stacks=True,
            modifiers=[mod],
            tags=frozenset(["tag.test.scaling_crit"]),
        )
        self.player.effects["ScalingCrit"] = eff
        self.player.recalculate_stats()
        initial_crit = self.player.stats.get("Critical Rating", 0.0)

        action = {
            "action_type": "set_effect_stack_charge",
            "tags": ["tag.test.scaling_crit"],
            "floats": {"amount": 4.0},
        }

        execute_single_action(
            self.sim, self.player, self.player, action, "SetCritStacks"
        )

        self.assertEqual(eff.stacks, 4)
        updated_crit = self.player.stats.get("Critical Rating", 0.0)
        # 4 stacks of 100 should give 300 more Critical Rating than 1 stack
        self.assertEqual(updated_crit - initial_crit, 300.0)

    def test_no_triggers_dispatched_on_stack_change(self):
        """Verifies on_stack_charge_increased and on_stack_charge_decreased are NOT dispatched."""
        eff = ActiveEffect(
            fqn="test.buff.silent_stacks",
            name="SilentStacks",
            stacks=15,
            max_stacks=20,
            tags=frozenset(["tag.test.silent"]),
        )
        self.player.effects["SilentStacks"] = eff

        # Mock sim.triggers.dispatch
        self.sim.triggers.dispatch = MagicMock()

        # 1. Decrease stacks via set_effect_stack_charge (15 -> 10)
        action_decrease = {
            "action_type": "set_effect_stack_charge",
            "tags": ["tag.test.silent"],
            "floats": {"amount": 10.0},
        }
        execute_single_action(
            self.sim, self.player, self.player, action_decrease, "SilentCap"
        )
        self.assertEqual(eff.stacks, 10)
        self.sim.triggers.dispatch.assert_not_called()

        # 2. Increase stacks via set_effect_stack_charge (10 -> 18)
        action_increase = {
            "action_type": "set_effect_stack_charge",
            "tags": ["tag.test.silent"],
            "floats": {"amount": 18.0},
        }
        execute_single_action(
            self.sim, self.player, self.player, action_increase, "SilentBoost"
        )
        self.assertEqual(eff.stacks, 18)
        self.sim.triggers.dispatch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
