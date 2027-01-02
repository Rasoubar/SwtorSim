import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.swtorsim.combat_math import handle_modifiers
from src.swtorsim.entities import Dummy, Player
from src.swtorsim.modifiers import Modifier


class ScalingModifierTests(unittest.TestCase):
    """Verifies Channel (Attack Type) and Damage Type scaling modifiers on both caster buffs and target debuffs."""

    def setUp(self):
        self.player = Player("TestHero", abilities={}, passives={})
        self.target = Dummy("TargetDummy", hp=1000000)

    def _add_caster_effect(self, name: str, modifiers: list[Modifier]):
        mock_effect = SimpleNamespace(
            name=name,
            is_expired=False,
            get_effective_modifiers=lambda: modifiers,
        )
        self.player.effects[name] = mock_effect

    def _add_target_effect(self, name: str, modifiers: list[Modifier]):
        mock_effect = SimpleNamespace(
            name=name,
            is_expired=False,
            get_effective_modifiers=lambda: modifiers,
        )
        self.target.effects[name] = mock_effect

    # --- 1. CHANNEL (ATTACK TYPE) DAMAGE DEALT ---

    def test_melee_channel_damage_dealt(self):
        # Shii-Cho / Saber Strength (+5% Melee damage done via stat 407)
        mod = Modifier(stat="stat_cbt_damage_dealt_scale_channel_melee_modifier_percentage", value=0.05)
        self._add_caster_effect("SaberStrength", [mod])

        # Melee action (attack_type 1) gets +5%
        melee_action = {"attack_type": 1, "damage_type": 2}
        mods_melee = handle_modifiers(self.player, self.target, melee_action)
        self.assertAlmostEqual(mods_melee["total_multiplier"], 1.05)

        # Force action (attack_type 3) does NOT get +5%
        force_action = {"attack_type": 3, "damage_type": 1}
        mods_force = handle_modifiers(self.player, self.target, force_action)
        self.assertAlmostEqual(mods_force["total_multiplier"], 1.0)

    def test_force_and_tech_channel_damage_dealt(self):
        # Force buff (+10% via 409) and Tech buff (+15% via 449)
        mod_force = Modifier(stat="409", value=0.10)
        mod_tech = Modifier(stat="449", value=0.15)
        self._add_caster_effect("ForceAndTechBuff", [mod_force, mod_tech])

        # Force hit (attack_type 3) gets exactly +10%
        force_action = {"attack_type": 3, "damage_type": 2}
        mods_force = handle_modifiers(self.player, self.target, force_action)
        self.assertAlmostEqual(mods_force["total_multiplier"], 1.10)

        # Tech hit (attack_type 4) gets exactly +15%
        tech_action = {"attack_type": 4, "damage_type": 1}
        mods_tech = handle_modifiers(self.player, self.target, tech_action)
        self.assertAlmostEqual(mods_tech["total_multiplier"], 1.15)

    def test_weapon_channel_damage_dealt(self):
        # Weapon damage dealt (450) applies to both Melee (1) and Ranged (2)
        mod = Modifier(stat="stat_cbt_weapon_damage_dealt_modifier", value=0.08)
        self._add_caster_effect("WeaponMastery", [mod])

        mods_melee = handle_modifiers(self.player, self.target, {"attack_type": 1, "damage_type": 2})
        self.assertAlmostEqual(mods_melee["total_multiplier"], 1.08)

        mods_ranged = handle_modifiers(self.player, self.target, {"attack_type": 2, "damage_type": 2})
        self.assertAlmostEqual(mods_ranged["total_multiplier"], 1.08)

        mods_force = handle_modifiers(self.player, self.target, {"attack_type": 3, "damage_type": 2})
        self.assertAlmostEqual(mods_force["total_multiplier"], 1.0)

    # --- 2. DAMAGE TYPE SPECIFIC DAMAGE DEALT ---

    def test_type_specific_damage_dealt_scaling(self):
        # High Energy Cell: +7% Energy (395) & +7% Kinetic (397)
        mod_energy = Modifier(stat="stat_cbt_damage_dealt_scale_type_energy_modifier_percentage", value=0.07)
        mod_kinetic = Modifier(stat="397", value=0.07)
        self._add_caster_effect("HighEnergyCell", [mod_energy, mod_kinetic])

        # Energy damage (type 2) gets +7%
        mods_energy = handle_modifiers(self.player, self.target, {"attack_type": 2, "damage_type": 2})
        self.assertAlmostEqual(mods_energy["total_multiplier"], 1.07)

        # Kinetic damage (type 1) gets +7%
        mods_kinetic = handle_modifiers(self.player, self.target, {"attack_type": 2, "damage_type": 1})
        self.assertAlmostEqual(mods_kinetic["total_multiplier"], 1.07)

        # Internal damage (type 4) does NOT get +7%
        mods_internal = handle_modifiers(self.player, self.target, {"attack_type": 4, "damage_type": 4})
        self.assertAlmostEqual(mods_internal["total_multiplier"], 1.0)

    # --- 3. TARGET VULNERABILITIES (DAMAGE TAKEN) ---

    def test_type_vulnerabilities_on_target(self):
        # Incendiary Round / Shrap Bomb applies +7% Internal (376) and +7% Elemental (370) vulnerability
        mod_internal = Modifier(stat="stat_cbt_damage_taken_scale_type_internal_modifier_percentage", value=0.07)
        mod_elemental = Modifier(stat="370", value=0.07)
        self._add_target_effect("InternalElementalDebuff", [mod_internal, mod_elemental])

        # Internal damage (type 4) receives +7% vulnerability multiplier
        mods_internal = handle_modifiers(self.player, self.target, {"attack_type": 3, "damage_type": 4})
        self.assertAlmostEqual(mods_internal["total_multiplier"], 1.07)

        # Elemental damage (type 3) receives +7% vulnerability multiplier
        mods_elemental = handle_modifiers(self.player, self.target, {"attack_type": 4, "damage_type": 3})
        self.assertAlmostEqual(mods_elemental["total_multiplier"], 1.07)

        # Kinetic damage (type 1) is unaffected
        mods_kinetic = handle_modifiers(self.player, self.target, {"attack_type": 1, "damage_type": 1})
        self.assertAlmostEqual(mods_kinetic["total_multiplier"], 1.0)

    def test_channel_vulnerabilities_on_target(self):
        # Crushing Blow / Wither applies Force vulnerability (+5% via 386)
        mod_force = Modifier(stat="stat_cbt_damage_taken_scale_channel_force_modifier_percentage", value=0.05)
        self._add_target_effect("ForceVulnerability", [mod_force])

        # Force hit (attack_type 3) gets +5%
        mods_force = handle_modifiers(self.player, self.target, {"attack_type": 3, "damage_type": 1})
        self.assertAlmostEqual(mods_force["total_multiplier"], 1.05)

        # Melee hit (attack_type 1) is unaffected
        mods_melee = handle_modifiers(self.player, self.target, {"attack_type": 1, "damage_type": 1})
        self.assertAlmostEqual(mods_melee["total_multiplier"], 1.0)

    # --- 4. TAG-SPECIFIC SCALING (AOE & DOT) ---

    def test_aoe_and_dot_tag_scaling(self):
        # AoE damage dealt (464) and DoT damage dealt (466) have no verified bucket: a hit they apply to must stop
        # the run instead of guessing, and a hit they do not apply to is unaffected.
        mod_aoe = Modifier(stat="stat_cbt_damage_dealt_scale_tag_aoe_modifier", value=0.10)
        mod_dot = Modifier(stat="466", value=0.15)
        self._add_caster_effect("AoEAndDoTBuff", [mod_aoe, mod_dot])

        # AoE hit
        aoe_action = {"attack_type": 3, "damage_type": 1, "tags": ["tag.abl.aoe_ability"]}
        with self.assertRaisesRegex(RuntimeError, "UNPREDICTED DAMAGE MODIFIER"):
            handle_modifiers(self.player, self.target, aoe_action)

        # Periodic DoT hit
        dot_action = {"attack_type": 3, "damage_type": 4, "tags": ["tag.abl.debuff.damage_over_time"]}
        with self.assertRaisesRegex(RuntimeError, "UNPREDICTED DAMAGE MODIFIER"):
            handle_modifiers(self.player, self.target, dot_action)

        # Direct single target attack gets neither
        direct_action = {"attack_type": 3, "damage_type": 1, "tags": []}
        mods_direct = handle_modifiers(self.player, self.target, direct_action)
        self.assertAlmostEqual(mods_direct["total_multiplier"], 1.0)


if __name__ == "__main__":
    unittest.main()
