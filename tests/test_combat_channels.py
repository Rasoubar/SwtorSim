import sys
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from types import SimpleNamespace
from src.swtorsim.entities import Player, Dummy
from src.swtorsim.modifiers import Modifier
from src.swtorsim.combat_math import calculate_base_damage, handle_modifiers, calculate_hit


class CombatChannelsTests(unittest.TestCase):
    """Verifies that Ranged (2) and Tech (4) channels are fully supported across entities and combat math."""

    def setUp(self):
        self.player = Player("TestSniper", abilities={}, passives={})
        self.player.level = 80
        self.player.base_stats["Mastery"] = 10000.0
        self.player.base_stats["Power"] = 5000.0
        self.player.base_stats["Force Power"] = 4000.0
        self.player.base_stats["Tech Power"] = 4000.0
        self.player.base_stats["Standard_health"] = 10000.0
        self.player.base_stats["Main_hand_min"] = 1000.0
        self.player.base_stats["Main_hand_max"] = 1000.0
        self.player.recalculate_stats()
        self.target = Dummy("Dummy", 1000000)

    def test_recalculate_stats_calculates_all_four_bonus_damage_pools(self):
        # Base bonus damage = (10000 * 0.20) + (5000 * 0.23) = 2000 + 1150 = 3150
        self.assertAlmostEqual(self.player.stats["M_Bonus_Damage"], 3150.0, places=1)
        self.assertAlmostEqual(self.player.stats["R_Bonus_Damage"], 3150.0, places=1)

        # Force/Tech bonus damage = 3150 + (4000 * 0.23) = 3150 + 920 = 4070
        self.assertAlmostEqual(self.player.stats["F_Bonus_Damage"], 4070.0, places=1)
        self.assertAlmostEqual(self.player.stats["T_Bonus_Damage"], 4070.0, places=1)

    def test_recalculate_stats_respects_ranged_and_tech_damage_bonus_modifiers(self):
        # Add +10% ranged bonus damage and +15% tech bonus damage
        mod_r = Modifier(stat="STAT_cbt_ranged_damage_bonus", value=0.10)
        mod_t = Modifier(stat="STAT_cbt_tech_damage_bonus", value=0.15)
        eff = SimpleNamespace(name="SniperBuffs", is_expired=False, get_effective_modifiers=lambda: [mod_r, mod_t])
        self.player.effects["SniperBuffs"] = eff
        self.player.recalculate_stats()

        # Ranged: 3150 * 1.10 = 3465
        self.assertAlmostEqual(self.player.stats["R_Bonus_Damage"], 3465.0, places=1)
        # Melee untouched: 3150
        self.assertAlmostEqual(self.player.stats["M_Bonus_Damage"], 3150.0, places=1)
        # Tech: 4070 * 1.15 = 4680.5
        self.assertAlmostEqual(self.player.stats["T_Bonus_Damage"], 4680.5, places=1)
        # Force untouched: 4070
        self.assertAlmostEqual(self.player.stats["F_Bonus_Damage"], 4070.0, places=1)

    def test_calculate_base_damage_routes_to_correct_channel(self):
        # 1. Ranged action (attack_type=2)
        ranged_action = {
            "attack_type": 2,
            "coeff": 1.0,
            "amp": 0.0,
            "shp_min": 0.0,
            "shp_max": 0.0,
            "hand": "main",
        }
        # (amp + 1) * 1000 + coeff * R_Bonus_Damage = 1000 + 3150 = 4150
        dmg_r = calculate_base_damage(self.player, ranged_action, attack_type=2)
        self.assertEqual(dmg_r, 4150)

        # 2. Tech action (attack_type=4)
        tech_action = {
            "attack_type": 4,
            "coeff": 1.0,
            "shp_min": 0.0,
            "shp_max": 0.0,
        }
        # coeff * T_Bonus_Damage = 4070
        dmg_t = calculate_base_damage(self.player, tech_action, attack_type=4)
        self.assertEqual(dmg_t, 4070)

    def test_channel_scaling_modifiers_apply_correctly(self):
        # +20% ranged channel damage modifier
        mod_channel_r = Modifier(stat="stat_cbt_damage_dealt_scale_channel_ranged_modifier_percentage", value=0.20)
        eff = SimpleNamespace(name="ChannelRangedBuff", is_expired=False, get_effective_modifiers=lambda: [mod_channel_r])
        self.player.effects["ChannelRangedBuff"] = eff

        # Stat 405 has no verified bucket: a Ranged attack must stop the run instead of guessing
        with self.assertRaisesRegex(RuntimeError, "UNPREDICTED DAMAGE MODIFIER"):
            handle_modifiers(self.player, self.target, {"attack_type": 2, "damage_type": 2})

        # Should NOT scale Melee attack
        mods_m = handle_modifiers(self.player, self.target, {"attack_type": 1, "damage_type": 2})
        self.assertAlmostEqual(mods_m["total_multiplier"], 1.0, places=3)

    def test_handle_damage_action_resolves_attack_and_spell_types(self):
        from src.swtorsim.abilities import handle_damage_action

        # Ensure accuracy roll always succeeds in test
        self.player.stats["Main Accuracy"] = 2.0
        self.player.stats["Off Accuracy"] = 2.0
        self.player.stats["Melee Accuracy"] = 2.0
        self.player.stats["Ranged Accuracy"] = 2.0
        self.target.stats["Defense"] = 0.0

        captured_hits = []
        sim_mock = SimpleNamespace(
            schedule_relative=lambda d, ev: captured_hits.append(ev),
            triggers=SimpleNamespace(dispatch=lambda name, sim, ctx: None)
        )

        # 1. Tech ability (e.g. Agent Corrosive Dart)
        tech_abl = SimpleNamespace(fqn="abl.agent.corrosive_dart", tags=["tag.abl.agent.tech_attack"], type="active")
        tech_action = {"action_type": "damage", "spell_type": 2, "coeff": 0.5, "shp_min": 0.05, "shp_max": 0.05}
        handle_damage_action(sim_mock, self.player, self.target, tech_action, "Corrosive Dart", delay=1.0, ability=tech_abl)
        self.assertEqual(len(captured_hits), 1)
        self.assertEqual(captured_hits[-1].action_data["attack_type"], 4)  # Tech
        self.assertEqual(captured_hits[-1].action_data["spell_type"], 2)   # Tech

        # 2. Force ability (e.g. Sith Inquisitor Eradicate)
        force_abl = SimpleNamespace(fqn="abl.sith_inquisitor.skill.hatred.eradicate", tags=["tag.abl.sith_inquisitor.force_attack"], type="active")
        force_action = {"action_type": "damage", "spell_type": 3, "coeff": 1.15, "shp_min": 0.095, "shp_max": 0.135}
        handle_damage_action(sim_mock, self.player, self.target, force_action, "Eradicate", delay=1.0, ability=force_abl)
        self.assertEqual(len(captured_hits), 2)
        self.assertEqual(captured_hits[-1].action_data["attack_type"], 3)  # Force
        self.assertEqual(captured_hits[-1].action_data["spell_type"], 3)   # Force

        # 3. Weapon attack (Melee Saber Strike)
        weapon_abl = SimpleNamespace(fqn="abl.sith_inquisitor.saber_strike", tags=["tag.abl.sith_inquisitor.melee_attack"], type="active")
        weapon_action = {"action_type": "damage", "hand": "main", "coeff": 0.5, "amp": 0.0, "shp_min": 0.0, "shp_max": 0.0}
        handle_damage_action(sim_mock, self.player, self.target, weapon_action, "Saber Strike", delay=1.0, ability=weapon_abl)
        self.assertEqual(len(captured_hits), 3)
        self.assertEqual(captured_hits[-1].action_data["attack_type"], 1)  # Melee
        self.assertEqual(captured_hits[-1].action_data["spell_type"], 1)   # Weapon

        # 4. Weapon attack with explicit GOM Slots (Slot 2 = Ranged Mainhand, Slot 4 = Ranged Offhand)
        ranged_action_mh = {"action_type": "damage", "hand": "main", "slots": ["2"], "coeff": 1.0, "amp": 0.0, "shp_min": 0.0, "shp_max": 0.0}
        handle_damage_action(sim_mock, self.player, self.target, ranged_action_mh, "Snipe", delay=1.0)
        self.assertEqual(len(captured_hits), 4)
        self.assertEqual(captured_hits[-1].action_data["attack_type"], 2)  # Ranged
        self.assertEqual(captured_hits[-1].action_data["spell_type"], 1)   # Weapon

        # 5. Weapon attack with explicit GOM Slots (Slot 5 = Melee Mainhand, Slot 3 = Melee Offhand)
        melee_action_mh = {"action_type": "damage", "hand": "main", "slots": ["5"], "coeff": 1.0, "amp": 0.0, "shp_min": 0.0, "shp_max": 0.0}
        handle_damage_action(sim_mock, self.player, self.target, melee_action_mh, "Slash", delay=1.0)
        self.assertEqual(len(captured_hits), 5)
        self.assertEqual(captured_hits[-1].action_data["attack_type"], 1)  # Melee
        self.assertEqual(captured_hits[-1].action_data["spell_type"], 1)   # Weapon

    def test_trigger_manager_filters_by_spell_type_accurately(self):
        from src.swtorsim.triggers import TriggerManager

        mgr = TriggerManager()
        dispatched_events = []

        # Ability mock with execute_branch for Tech (spell_type: 2)
        tech_abl = SimpleNamespace(
            fqn="tech_proc",
            execute_branch=lambda *args, **kwargs: dispatched_events.append("tech_fired")
        )
        tech_branch = SimpleNamespace(
            triggers=[{"trigger": "on_damage_dealt", "ints": {"spell_type": 2}}],
            actions=[]
        )
        mgr.subscribe("tech_owner", tech_abl, tech_branch, self.player, self.target)

        # Ability mock with execute_branch for Force (spell_type: 3)
        force_abl = SimpleNamespace(
            fqn="force_proc",
            execute_branch=lambda *args, **kwargs: dispatched_events.append("force_fired")
        )
        force_branch = SimpleNamespace(
            triggers=[{"trigger": "on_damage_dealt", "ints": {"spell_type": 3}}],
            actions=[]
        )
        mgr.subscribe("force_owner", force_abl, force_branch, self.player, self.target)

        # Ability mock with execute_branch for Weapon (weapon_mode: 2)
        weapon_abl = SimpleNamespace(
            fqn="weapon_proc",
            execute_branch=lambda *args, **kwargs: dispatched_events.append("weapon_fired")
        )
        weapon_branch = SimpleNamespace(
            triggers=[{"trigger": "on_damage_dealt", "ints": {"weapon_mode": 2, "spell_type": 1}}],
            actions=[]
        )
        mgr.subscribe("weapon_owner", weapon_abl, weapon_branch, self.player, self.target)

        sim_mock = SimpleNamespace(
            triggers=mgr,
            current_time=0.0,
            schedule_relative=lambda d, ev: None
        )

        # 1. Dispatch Tech Hit (attack_type=4, spell_type=2)
        tech_ctx = {
            "caster": self.player,
            "target": self.target,
            "attack_type": 4,
            "spell_type": 2,
            "is_weapon_attack": False,
            "weapon_mode": 0
        }
        mgr.dispatch("on_damage_dealt", sim_mock, tech_ctx)
        self.assertIn("tech_fired", dispatched_events)
        self.assertNotIn("force_fired", dispatched_events)
        self.assertNotIn("weapon_fired", dispatched_events)

        # 2. Dispatch Force Hit (attack_type=3, spell_type=3)
        dispatched_events.clear()
        force_ctx = {
            "caster": self.player,
            "target": self.target,
            "attack_type": 3,
            "spell_type": 3,
            "is_weapon_attack": False,
            "weapon_mode": 0
        }
        mgr.dispatch("on_damage_dealt", sim_mock, force_ctx)
        self.assertIn("force_fired", dispatched_events)
        self.assertNotIn("tech_fired", dispatched_events)
        self.assertNotIn("weapon_fired", dispatched_events)

        # 3. Dispatch Weapon Hit (attack_type=1, spell_type=1, weapon_mode=2)
        dispatched_events.clear()
        weapon_ctx = {
            "caster": self.player,
            "target": self.target,
            "attack_type": 1,
            "spell_type": 1,
            "is_weapon_attack": True,
            "weapon_mode": 2
        }
        mgr.dispatch("on_damage_dealt", sim_mock, weapon_ctx)
        self.assertIn("weapon_fired", dispatched_events)
        self.assertNotIn("tech_fired", dispatched_events)
        self.assertNotIn("force_fired", dispatched_events)


if __name__ == "__main__":
    unittest.main()
