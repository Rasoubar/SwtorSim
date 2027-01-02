"""
tests/test_cover_and_stealth.py

Unit tests for cover and stealth actions & conditions:
- take_cover (abl/state/take_cover.json)
- take_portable_cover (abl/state/take_portable_cover.json)
- leave_cover
- become_stealthed (abl/agent/stealth.json)
- exit_combat (abl/agent/cloaking_screen.json)
- enter_combat
- Condition integration (is_in_cover, is_not_in_cover, is_stealthed, is_in_combat)
"""
import unittest
from pathlib import Path

from src.swtorsim.abilities import (
    Ability,
    AbilityBlueprint,
    handle_take_cover,
    handle_leave_cover,
    handle_become_stealthed,
    handle_enter_combat,
    handle_exit_combat,
)
from src.swtorsim.engine import Simulation
from src.swtorsim.entities import Dummy, Player
from src.swtorsim.requirements import validate_all
from src.swtorsim.triggers import TriggerManager


class CoverAndStealthActionTests(unittest.TestCase):
    """Test suite for cover, stealth, and combat state actions."""

    def setUp(self):
        self.base_parsed_dir = Path(__file__).resolve().parent.parent / "data" / "extractor" / "parsed"
        self.player = Player(name="TestOperative", abilities={}, passives={})
        self.dummy = Dummy(name="TestDummy", hp=1_000_000)
        self.sim = Simulation()
        self.sim.triggers = TriggerManager()
        self.player._sim_ref = self.sim
        self.dummy._sim_ref = self.sim
        self.player.current_target = self.dummy

    def test_take_cover_ability_and_condition(self):
        """Casting Take Cover puts the player into cover and satisfies is_in_cover requirement."""
        tc_path = self.base_parsed_dir / "abl" / "state" / "take_cover.json"
        bp = AbilityBlueprint.from_file(tc_path)
        abl = Ability(bp)

        # Pre-condition: player is not in cover
        self.assertFalse(self.player.is_in_cover)
        cond_in_cover = {"list": [{"id": "c1", "type": "is_in_cover"}], "logic": {"condition": "c1"}}
        cond_not_in_cover = {"list": [{"id": "c2", "type": "is_not_in_cover"}], "logic": {"condition": "c2"}}

        self.assertFalse(validate_all(cond_in_cover, self.player, self.player, sim=self.sim))
        self.assertTrue(validate_all(cond_not_in_cover, self.player, self.player, sim=self.sim))

        # Cast Take Cover
        abl.cast(self.player, self.player, self.sim)

        # Player is now in cover
        self.assertTrue(self.player.is_in_cover)
        self.assertTrue(validate_all(cond_in_cover, self.player, self.player, sim=self.sim))
        self.assertFalse(validate_all(cond_not_in_cover, self.player, self.player, sim=self.sim))

    def test_take_portable_cover_crouch(self):
        """Casting Crouch (portable cover) sets both is_in_cover and is_in_portable_cover."""
        tpc_path = self.base_parsed_dir / "abl" / "state" / "take_portable_cover.json"
        bp = AbilityBlueprint.from_file(tpc_path)
        abl = Ability(bp)

        self.assertFalse(self.player.is_in_cover)
        self.assertFalse(self.player.is_in_portable_cover)

        abl.cast(self.player, self.player, self.sim)

        self.assertTrue(self.player.is_in_cover)
        self.assertTrue(self.player.is_in_portable_cover)

    def test_leave_cover_action(self):
        """leave_cover clears both is_in_cover and is_in_portable_cover flags."""
        self.player.is_in_cover = True
        self.player.is_in_portable_cover = True

        handle_leave_cover(self.player, self.dummy, {"action_type": "leave_cover"})

        self.assertFalse(self.player.is_in_cover)
        self.assertFalse(self.player.is_in_portable_cover)

        cond_not_in_cover = {"list": [{"id": "c1", "type": "is_not_in_cover"}], "logic": {"condition": "c1"}}
        self.assertTrue(validate_all(cond_not_in_cover, self.player, self.player, sim=self.sim))

    def test_stealth_ability_become_stealthed(self):
        """Casting Stealth executes become_stealthed, satisfying is_stealthed condition."""
        s_path = self.base_parsed_dir / "abl" / "agent" / "stealth.json"
        bp = AbilityBlueprint.from_file(s_path)
        abl = Ability(bp)

        self.assertFalse(self.player.is_stealthed)
        cond_stealthed = {"list": [{"id": "c1", "type": "is_stealthed"}], "logic": {"condition": "c1"}}
        self.assertFalse(validate_all(cond_stealthed, self.player, self.player, sim=self.sim))

        abl.cast(self.player, self.player, self.sim)

        self.assertTrue(self.player.is_stealthed)
        self.assertTrue(validate_all(cond_stealthed, self.player, self.player, sim=self.sim))

    def test_cloaking_screen_exit_combat(self):
        """Cloaking Screen drops combat (exit_combat) outside flashpoints/operations."""
        cs_path = self.base_parsed_dir / "abl" / "agent" / "cloaking_screen.json"
        bp = AbilityBlueprint.from_file(cs_path)
        abl = Ability(bp)

        self.sim.in_flashpoint_operation = False
        # Player is engaged in active combat, not in stealth
        self.player.in_combat = True
        self.player.is_stealthed = False

        cond_in_combat = {"list": [{"id": "c1", "type": "is_in_combat"}], "logic": {"condition": "c1"}}
        self.assertTrue(validate_all(cond_in_combat, self.player, self.player, sim=self.sim))

        # Cast Cloaking Screen
        abl.cast(self.player, self.player, self.sim)

        # Branch 5 executed exit_combat -> in_combat = False
        self.assertFalse(self.player.in_combat)
        self.assertFalse(validate_all(cond_in_combat, self.player, self.player, sim=self.sim))

    def test_cloaking_screen_preserves_combat_in_operation(self):
        """Cloaking Screen preserves combat when inside an operation (default)."""
        cs_path = self.base_parsed_dir / "abl" / "agent" / "cloaking_screen.json"
        bp = AbilityBlueprint.from_file(cs_path)
        abl = Ability(bp)

        self.sim.in_flashpoint_operation = True
        self.player.in_combat = True
        self.player.is_stealthed = False

        abl.cast(self.player, self.player, self.sim)
        self.assertTrue(self.player.in_combat)

    def test_enter_combat_action(self):
        """enter_combat forces an entity into active combat state."""
        self.player.in_combat = False
        handle_enter_combat(self.player, self.dummy, {"action_type": "enter_combat"})
        self.assertTrue(self.player.in_combat)


if __name__ == "__main__":
    unittest.main()
