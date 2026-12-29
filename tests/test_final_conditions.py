import unittest
from pathlib import Path
from src.swtorsim.abilities import Ability, AbilityBlueprint
from src.swtorsim.engine import Simulation
from src.swtorsim.entities import Dummy, Player
from src.swtorsim.requirements import validate_all, evaluate_single_extracted_condition


class FinalConditionsCatalogTests(unittest.TestCase):
    """Unit tests for the final 8 condition types completing the Conditions Catalog."""

    def setUp(self):
        self.base_parsed_dir = Path(__file__).resolve().parent.parent / "data" / "extractor" / "parsed"
        self.player = Player(name="Assassin", abilities={}, passives={})  # a player's name is its class
        self.dummy = Dummy(name="TestDummy", hp=1_000_000)
        self.sim = Simulation()
        self.player._sim_ref = self.sim
        self.player.current_target = self.dummy

    def test_if_caster_positioning_maul_and_shadow_strike(self):
        """Validates if_caster_positioning behind-target check with Maul and manual conditions."""
        # 1. Blueprint validation with Maul
        maul_path = self.base_parsed_dir / "abl" / "sith_inquisitor" / "maul.json"
        maul_bp = AbilityBlueprint.from_file(maul_path)
        maul_abl = Ability(maul_bp)

        # Effect 1 Branch 2 has condition 808269895434523 (if_caster_positioning)
        maul_branch = maul_abl.effects[1].branches[0]
        pos_cond = next(
            c for c in maul_branch.conditions["list"]
            if c.get("type") == "if_caster_positioning"
        )

        # By default in combat sim, caster is behind target
        self.assertTrue(self.player.is_behind_target)
        self.assertTrue(evaluate_single_extracted_condition(pos_cond, self.player, self.dummy, sim=self.sim))

        # Explicitly positioned in front / not behind target
        self.player.is_behind_target = False
        self.assertFalse(evaluate_single_extracted_condition(pos_cond, self.player, self.dummy, sim=self.sim))

        # Context override takes precedence
        self.assertTrue(evaluate_single_extracted_condition(
            pos_cond, self.player, self.dummy, sim=self.sim, context={"is_behind_target": True}
        ))
        self.assertFalse(evaluate_single_extracted_condition(
            pos_cond, self.player, self.dummy, sim=self.sim, context={"is_behind_target": False}
        ))

    def test_is_class_validation(self):
        """Validates character base class check against Player and Dummy entities."""
        cond_raw = {"id": "1001", "type": "is_class", "negated": False, "actor": "caster"}
        
        # Player entity has base class / ability_db -> passes
        self.assertTrue(evaluate_single_extracted_condition(cond_raw, self.player, self.dummy, sim=self.sim))

        # Dummy entity has no class -> fails when evaluated as actor
        cond_dummy = {"id": "1002", "type": "is_class", "negated": False, "actor": "target"}
        self.assertFalse(evaluate_single_extracted_condition(cond_dummy, self.player, self.dummy, sim=self.sim))

        # Specific class matching
        cond_specific = {"id": "1003", "type": "is_class", "class_name": "assassin", "actor": "caster"}
        self.assertTrue(evaluate_single_extracted_condition(cond_specific, self.player, self.dummy, sim=self.sim))

        cond_mismatch = {"id": "1004", "type": "is_class", "class_name": "jedi_guardian", "actor": "caster"}
        self.assertFalse(evaluate_single_extracted_condition(cond_mismatch, self.player, self.dummy, sim=self.sim))

    def test_is_creature_type_sleep_dart_and_dirty_kick(self):
        """Validates droid (type 3) vs organic (type 1) target creature checks."""
        # 1. Blueprint validation: Sleep Dart (organic only, negated: True for creature_type 3)
        sd_path = self.base_parsed_dir / "abl" / "agent" / "sleep_dart.json"
        sd_bp = AbilityBlueprint.from_file(sd_path)

        # Sleep Dart ability conditions: caster is stealthed, target not in combat, target is NOT droid
        self.player.is_stealthed = True
        self.dummy.in_combat = False
        self.dummy.is_droid = False
        self.dummy.creature_type = 1
        self.assertTrue(validate_all(sd_bp.conditions, self.player, self.dummy, sim=self.sim))

        # On droid dummy -> invalid
        self.dummy.is_droid = True
        self.assertFalse(validate_all(sd_bp.conditions, self.player, self.dummy, sim=self.sim))

        # 2. Blueprint validation: Dirty Kick (creature_type 3 droid branch)
        dk_path = self.base_parsed_dir / "abl" / "smuggler" / "dirty_kick.json"
        dk_bp = AbilityBlueprint.from_file(dk_path)
        dk_abl = Ability(dk_bp)

        dk_branch = dk_abl.effects[1].branches[0]
        # On droid dummy -> passes
        self.assertTrue(validate_all(dk_branch.conditions, self.player, self.dummy, sim=self.sim))

        # On organic dummy -> fails
        self.dummy.is_droid = False
        self.dummy.creature_type = 1
        self.assertFalse(validate_all(dk_branch.conditions, self.player, self.dummy, sim=self.sim))

        # 3. Non-aggressive posture validation: Take Cover on Droid Enemy Target
        # Take Cover contains negated creature_type 3 (caster cannot be a droid).
        # Even when targeted at a Droid dummy, the player (organic) must be allowed to Take Cover!
        tc_path = self.base_parsed_dir / "abl" / "state" / "take_cover.json"
        tc_bp = AbilityBlueprint.from_file(tc_path)
        tc_abl = Ability(tc_bp)

        self.dummy.is_droid = True
        self.assertFalse(self.player.is_droid)
        self.assertTrue(tc_abl.can_cast(self.player, self.dummy, self.sim))

        # If the player entity itself was a droid, Take Cover should be blocked
        self.player.is_droid = True
        self.assertFalse(tc_abl.can_cast(self.player, self.dummy, self.sim))
        self.player.is_droid = False

    def test_if_weapon_mode_trishins_retort(self):
        """Validates single-weapon (mode 1) vs dual-wield (mode 2) branches in Trishin's Retort."""
        tr_path = self.base_parsed_dir / "abl" / "itm" / "legendary" / "generic" / "tank" / "trishins_retort.json"
        tr_bp = AbilityBlueprint.from_file(tr_path)
        tr_abl = Ability(tr_bp)

        # Effect 2 Branch 2 requires mode 2 (negated: False)
        # Effect 2 Branch 3 requires mode 2 (negated: True -> single weapon)
        b2 = tr_abl.effects[2].branches[0]
        b3 = tr_abl.effects[2].branches[1]

        # Scenario A: Dual wielding player (Off_hand_max > 0)
        self.player.stats["Main_hand_max"] = 2500.0
        self.player.stats["Off_hand_max"] = 1200.0
        self.assertTrue(validate_all(b2.conditions, self.player, self.dummy, sim=self.sim))
        self.assertFalse(validate_all(b3.conditions, self.player, self.dummy, sim=self.sim))

        # Scenario B: Single weapon player (Off_hand_max = 0)
        self.player.stats["Off_hand_max"] = 0.0
        self.assertFalse(validate_all(b2.conditions, self.player, self.dummy, sim=self.sim))
        self.assertTrue(validate_all(b3.conditions, self.player, self.dummy, sim=self.sim))

        # Scenario C: Context override
        self.assertTrue(validate_all(b2.conditions, self.player, self.dummy, sim=self.sim, context={"weapon_mode": 2}))
        self.assertFalse(validate_all(b2.conditions, self.player, self.dummy, sim=self.sim, context={"weapon_mode": 1}))

    def test_if_faction_validation(self):
        """Validates character faction checks (Empire vs Republic)."""
        cond_raw = {"id": "3001", "type": "if_faction", "negated": False, "actor": "caster", "strings": {"factions": ""}}

        # Default player faction is Empire
        self.assertEqual(self.player.faction, "empire")
        self.assertTrue(evaluate_single_extracted_condition(cond_raw, self.player, self.dummy, sim=self.sim))

        # Specific faction check
        cond_empire = {"id": "3002", "type": "if_faction", "negated": False, "faction": "empire", "actor": "caster"}
        self.assertTrue(evaluate_single_extracted_condition(cond_empire, self.player, self.dummy, sim=self.sim))

        cond_republic = {"id": "3003", "type": "if_faction", "negated": False, "faction": "republic", "actor": "caster"}
        self.assertFalse(evaluate_single_extracted_condition(cond_republic, self.player, self.dummy, sim=self.sim))

        # Context override
        self.assertTrue(evaluate_single_extracted_condition(
            cond_republic, self.player, self.dummy, sim=self.sim, context={"faction": "republic"}
        ))

    def test_is_not_stealthed_validation(self):
        """Validates is_not_stealthed when unstealthed vs stealthed, and verifies break_stealth behavior."""
        cond_raw = {"id": "4001", "type": "is_not_stealthed", "negated": False, "actor": "caster"}

        # Unstealthed player -> True
        self.assertFalse(self.player.is_stealthed)
        self.assertTrue(evaluate_single_extracted_condition(cond_raw, self.player, self.dummy, sim=self.sim))

        # Direct is_stealthed flag -> False
        self.player.is_stealthed = True
        self.assertFalse(evaluate_single_extracted_condition(cond_raw, self.player, self.dummy, sim=self.sim))

        # Calling break_stealth directly clears state
        self.player.break_stealth()
        self.assertFalse(self.player.is_stealthed)
        self.assertTrue(evaluate_single_extracted_condition(cond_raw, self.player, self.dummy, sim=self.sim))

        # Active stealth buff present in effects -> False
        fake_stealth = type("FakeEffect", (), {
            "name": "Stealth Mode",
            "tags": ["tag.abl.stealth"],
            "is_expired": False,
            "charges": 1,
            "stacks": 1,
        })()
        self.player.effects["Stealth Mode"] = fake_stealth
        self.assertFalse(evaluate_single_extracted_condition(cond_raw, self.player, self.dummy, sim=self.sim))

        # break_stealth removes standard stealth effect
        self.player.break_stealth()
        self.assertNotIn("Stealth Mode", self.player.effects)
        self.assertTrue(evaluate_single_extracted_condition(cond_raw, self.player, self.dummy, sim=self.sim))

        # Combat stealth window (Force Camouflage / Cloaking Screen) is preserved during break_stealth
        fake_combat_stealth = type("FakeEffect", (), {
            "name": "Combat Stealth Window",
            "tags": ["tag.abl.stealth", "combat_stealth"],
            "is_expired": False,
            "charges": 1,
            "stacks": 1,
        })()
        self.player.effects["Combat Stealth Window"] = fake_combat_stealth
        self.player.break_stealth()
        self.assertIn("Combat Stealth Window", self.player.effects)
        del self.player.effects["Combat Stealth Window"]

        # Casting an aggressive ability automatically breaks stealth
        self.player.is_stealthed = True
        self.assertFalse(evaluate_single_extracted_condition(cond_raw, self.player, self.dummy, sim=self.sim))

        maul_bp = AbilityBlueprint.from_file(self.base_parsed_dir / "abl" / "sith_inquisitor" / "maul.json")
        maul_abl = Ability(maul_bp)
        self.player.ability_db["maul"] = maul_abl
        maul_abl.cast(self.player, self.dummy, self.sim)

        self.assertFalse(self.player.is_stealthed)
        self.assertTrue(evaluate_single_extracted_condition(cond_raw, self.player, self.dummy, sim=self.sim))

    def test_is_mounted_sprint(self):
        """Validates is_mounted condition and negated sprint requirement."""
        # 1. Direct condition (not negated)
        cond_direct = {"id": "5001", "type": "is_mounted", "negated": False, "actor": "caster"}
        self.assertFalse(self.player.is_mounted)
        self.assertFalse(evaluate_single_extracted_condition(cond_direct, self.player, self.dummy, sim=self.sim))

        self.player.is_mounted = True
        self.assertTrue(evaluate_single_extracted_condition(cond_direct, self.player, self.dummy, sim=self.sim))

        # 2. Sprint blueprint condition (negated: True -> requires NOT mounted)
        sprint_path = self.base_parsed_dir / "abl" / "player" / "sprint.json"
        sprint_bp = AbilityBlueprint.from_file(sprint_path)
        sprint_abl = Ability(sprint_bp)

        sprint_branch = sprint_abl.effects[1].branches[1]
        mount_cond = next(
            c for c in sprint_branch.conditions["list"]
            if c.get("type") == "is_mounted"
        )
        self.assertTrue(mount_cond.get("negated"))

        # When mounted -> negated mount check fails
        self.player.is_mounted = True
        self.assertFalse(evaluate_single_extracted_condition(mount_cond, self.player, self.dummy, sim=self.sim))

        # When dismounted -> negated mount check passes
        self.player.is_mounted = False
        self.assertTrue(evaluate_single_extracted_condition(mount_cond, self.player, self.dummy, sim=self.sim))

    def test_if_result_action_success_validation(self):
        """Validates if_result checking combat hit result or action success from context."""
        cond_raw = {"id": "6001", "type": "if_result", "negated": False}

        # Default without context succeeds
        self.assertTrue(evaluate_single_extracted_condition(cond_raw, self.player, self.dummy, sim=self.sim))

        # Successful hit context
        self.assertTrue(evaluate_single_extracted_condition(
            cond_raw, self.player, self.dummy, sim=self.sim, context={"result": True}
        ))
        self.assertTrue(evaluate_single_extracted_condition(
            cond_raw, self.player, self.dummy, sim=self.sim, context={"is_hit": True}
        ))

        # Failed / missed hit context
        self.assertFalse(evaluate_single_extracted_condition(
            cond_raw, self.player, self.dummy, sim=self.sim, context={"result": False}
        ))
        self.assertFalse(evaluate_single_extracted_condition(
            cond_raw, self.player, self.dummy, sim=self.sim, context={"missed": True}
        ))

        # Negated result (e.g. on miss / on failure)
        cond_negated = {"id": "6002", "type": "if_result", "negated": True}
        self.assertTrue(evaluate_single_extracted_condition(
            cond_negated, self.player, self.dummy, sim=self.sim, context={"result": False}
        ))
        self.assertFalse(evaluate_single_extracted_condition(
            cond_negated, self.player, self.dummy, sim=self.sim, context={"result": True}
        ))


if __name__ == "__main__":
    unittest.main()
