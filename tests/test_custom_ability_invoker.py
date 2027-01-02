import sys
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from src.swtorsim.abilities import Ability, AbilityBlueprint, execute_single_action
from src.swtorsim.entities import Player, Dummy
from src.swtorsim.engine import Simulation
from src.swtorsim.requirements import evaluate_single_extracted_condition
from src.swtorsim.settings import set_in_flashpoint_operation, is_in_flashpoint_operation
from src.swtorsim.run_config import RunConfig


class CustomAbilityInvokerTests(unittest.TestCase):
    """Verifies the programmatic ability invoker custom action hook (param1: 6855115466292073041)
    and in_flashpoint_operation encounter configuration."""

    def setUp(self):
        set_in_flashpoint_operation(True)
        self.sim = Simulation()
        self.sim.current_time = 0.0

        self.player = Player("TestAssassin", abilities={}, passives={})
        self.player.level = 80
        self.player.recalculate_stats()

        self.dummy = Dummy("TargetDummy", hp=1000000)
        self.dummy.is_player = False

        self.sim.player = self.player
        self.sim.target = self.dummy
        self.player._sim_ref = self.sim

        # Load real blueprints
        parsed_dir = Path("data/extractor/parsed")
        fc_bp = AbilityBlueprint.from_file(parsed_dir / "abl" / "sith_inquisitor" / "force_cloak.json")
        st_bp = AbilityBlueprint.from_file(parsed_dir / "abl" / "sith_inquisitor" / "stealth.json")

        self.force_cloak = Ability(fc_bp)
        self.stealth = Ability(st_bp)

        self.player.ability_db[self.force_cloak.fqn] = self.force_cloak
        self.player.ability_db[self.stealth.fqn] = self.stealth
        self.player.ability_db[self.stealth.name.lower().replace(" ", "_")] = self.stealth

    def tearDown(self):
        set_in_flashpoint_operation(True)

    def test_force_cloak_triggers_stealth_via_custom_action_outside_operation(self):
        """Force Cloak cast outside operation drops combat and triggers Stealth via custom hook."""
        self.sim.in_flashpoint_operation = False
        self.player.in_combat = True
        self.player.is_stealthed = False

        # Cast Force Cloak
        success = self.force_cloak.cast(self.player, self.dummy, self.sim)
        self.assertTrue(success)

        # Effect 1 Branch 5: exit_combat dropped combat state
        self.assertFalse(self.player.in_combat)

        # Effect 1 Branch 4: custom hook executed abl.sith_inquisitor.stealth
        self.assertTrue(self.player.is_stealthed)

        # Active stealth effect is present on player
        stealth_effect_keys = [k for k in self.player.effects if "stealth" in k.lower()]
        self.assertTrue(len(stealth_effect_keys) > 0)

    def test_force_cloak_inside_operation_fires_direct_stealth(self):
        """Force Cloak inside operation preserves combat and grants stealth directly via Effect 4."""
        self.sim.in_flashpoint_operation = True
        self.player.in_combat = True
        self.player.is_stealthed = False

        # Execute Effect 4 directly simulating operation context
        self.force_cloak.execute_effect(4, self.player, self.player, self.sim)

        # Combat remains active in operation
        self.assertTrue(self.player.in_combat)

        # Direct become_stealthed action placed player in stealth
        self.assertTrue(self.player.is_stealthed)

    def test_strict_ability_db_lookup_gracefully_ignores_unknown(self):
        """Custom hook strictly uses ability_db and safely ignores missing specs without guessing."""
        action = {
            "action_type": "custom",
            "ints": {
                "param1": "6855115466292073041",
                "param2": "abl.unknown.nonexistent_ability",
            },
        }
        # Should not raise exception or alter player state
        initial_effects = list(self.player.effects.keys())
        execute_single_action(self.sim, self.player, self.dummy, action, "Custom Test")
        self.assertEqual(list(self.player.effects.keys()), initial_effects)

    def test_unrecognized_custom_action_safely_noops(self):
        """Custom actions with unrecognized param1 gracefully no-op."""
        action = {
            "action_type": "custom",
            "ints": {
                "param1": "9999999999999999999",
                "param2": "abl.sith_inquisitor.stealth",
            },
        }
        self.player.is_stealthed = False
        execute_single_action(self.sim, self.player, self.dummy, action, "Custom Test")
        self.assertFalse(self.player.is_stealthed)

    def test_in_flashpoint_operation_resolution_hierarchy(self):
        """Verifies passes_conditional evaluates correctly across context, sim, actor, and settings."""
        cond = {"type": "passes_conditional", "negated": False}

        # 1. Default: True (in operation)
        self.assertTrue(evaluate_single_extracted_condition(cond, self.player, self.dummy, self.sim))

        # 2. Context override takes priority (e.g. override to False)
        self.assertFalse(evaluate_single_extracted_condition(cond, self.player, self.dummy, self.sim, context={"in_flashpoint_operation": False}))

        # 3. Simulation instance attribute
        self.sim.in_flashpoint_operation = False
        self.assertFalse(evaluate_single_extracted_condition(cond, self.player, self.dummy, self.sim))
        self.sim.in_flashpoint_operation = True

        # 4. Global setting toggle
        set_in_flashpoint_operation(False)
        self.assertFalse(is_in_flashpoint_operation())
        sim_new = Simulation()
        self.assertFalse(sim_new.in_flashpoint_operation)
        self.assertFalse(evaluate_single_extracted_condition(cond, self.player, self.dummy, sim_new))

    def test_run_config_in_flashpoint_operation_toggle(self):
        """Verifies in_flashpoint_operation defaults to True and can be set to False via RunConfig."""
        config_default = RunConfig(
            spec_path="dummy",
            class_name="dummy",
            spec="dummy",
            stats_path="dummy",
            rotation_path="dummy",
            choices={},
            tactical_fqn="dummy",
            legendary_fqns=[],
        )
        self.assertTrue(config_default.in_flashpoint_operation)

        config_solo = RunConfig(
            spec_path="dummy",
            class_name="dummy",
            spec="dummy",
            stats_path="dummy",
            rotation_path="dummy",
            choices={},
            tactical_fqn="dummy",
            legendary_fqns=[],
            in_flashpoint_operation=False,
        )
        self.assertFalse(config_solo.in_flashpoint_operation)


if __name__ == "__main__":
    unittest.main()
