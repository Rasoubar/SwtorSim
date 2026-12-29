import unittest
from unittest.mock import MagicMock
from src.swtorsim.combat_math import handle_caster_buffs, calculate_crit
from src.swtorsim.effects import ActiveEffect
from src.swtorsim.modifiers import Modifier
from src.swtorsim.abilities import Ability
from src.swtorsim.entities import Player, Dummy


class TestDisciplineCriticalDamage(unittest.TestCase):
    def setUp(self):
        self.caster = Player(name="TestCaster", resource="force")
        self.target = Dummy(name="TargetDummy", hp=1000000)
        # Set standard baseline stats
        self.caster.stats["Critical Chance"] = 0.30
        self.caster.stats["Critical Modifier"] = 0.65

    def _make_effect(self, fqn: str, modifiers: list) -> ActiveEffect:
        eff = ActiveEffect(
            fqn=fqn,
            name=fqn.split(".")[-1],
            number=1,
            expires_at=60.0,
            tick_interval=0.0,
            stacks=1,
            max_stacks=1,
            initial_stacks=1,
            modifiers=modifiers,
            is_passive=True,
            caster_ref=self.caster,
        )
        return eff

    def test_vehemence_fury_marauder(self):
        """tal.sith_warrior.skill.fury.vehemence: +10% Melee Crit Dmg and +10% Force Crit Dmg."""
        vehemence = self._make_effect(
            "tal.sith_warrior.skill.fury.vehemence",
            [
                Modifier(stat="STAT_cbt_melee_critical_damage", value=0.10, is_percent=True),
                Modifier(stat="STAT_cbt_force_critical_damage", value=0.10, is_percent=True),
            ],
        )
        self.caster.effects["vehemence"] = vehemence

        # Test Melee hit (attack_type=1)
        mods_melee = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.strike", 1, 1, {}, mods_melee)
        self.assertAlmostEqual(mods_melee['bonus_crit_modifier'], 0.10)

        # Test Force hit (attack_type=3)
        mods_force = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.force_scream", 3, 2, {}, mods_force)
        self.assertAlmostEqual(mods_force['bonus_crit_modifier'], 0.10)

        # Test Ranged hit (attack_type=2) -> should NOT get bonus
        mods_ranged = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.shot", 2, 2, {}, mods_ranged)
        self.assertEqual(mods_ranged['bonus_crit_modifier'], 0.0)

        # Test Tech hit (attack_type=4) -> should NOT get bonus
        mods_tech = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.dart", 4, 3, {}, mods_tech)
        self.assertEqual(mods_tech['bonus_crit_modifier'], 0.0)

    def test_sever_madness_sorcerer(self):
        """tal.sith_inquisitor.skill.madness.sever: +15% Force Crit Dmg."""
        sever = self._make_effect(
            "tal.sith_inquisitor.skill.madness.sever",
            [Modifier(stat="STAT_cbt_force_critical_damage", value=0.15, is_percent=True)],
        )
        self.caster.effects["sever"] = sever

        mods_force = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.force_lightning", "force", 2, {}, mods_force)
        self.assertAlmostEqual(mods_force['bonus_crit_modifier'], 0.15)

        mods_melee = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.saber_strike", "melee", 1, {}, mods_melee)
        self.assertEqual(mods_melee['bonus_crit_modifier'], 0.0)

    def test_deadly_cannon_gunnery_commando(self):
        """tal.trooper.skill.gunnery.deadly_cannon: +15% Ranged Crit Dmg and +15% Tech Crit Dmg."""
        deadly_cannon = self._make_effect(
            "tal.trooper.skill.gunnery.deadly_cannon",
            [
                Modifier(stat="STAT_cbt_ranged_critical_damage", value=0.15, is_percent=True),
                Modifier(stat="STAT_cbt_tech_critical_damage", value=0.15, is_percent=True),
            ],
        )
        self.caster.effects["deadly_cannon"] = deadly_cannon

        # Test Ranged hit (attack_type=2)
        mods_ranged = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.charged_bolts", 2, 2, {}, mods_ranged)
        self.assertAlmostEqual(mods_ranged['bonus_crit_modifier'], 0.15)

        # Test Tech hit (attack_type=4)
        mods_tech = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.demolition_round", 4, 1, {}, mods_tech)
        self.assertAlmostEqual(mods_tech['bonus_crit_modifier'], 0.15)

        # Test Force hit -> should NOT get bonus
        mods_force = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.force_blast", 3, 2, {}, mods_force)
        self.assertEqual(mods_force['bonus_crit_modifier'], 0.0)

    def test_global_id_mappings(self):
        """Verify numeric IDs from Stat_IDs.xlsx match correctly: 117=Melee, 123=Ranged, 134=Force, 136=Tech."""
        numeric_buff = self._make_effect(
            "test.numeric.ids",
            [
                Modifier(stat="117", value=0.10, is_percent=True),  # Melee crit dmg
                Modifier(stat="123", value=0.12, is_percent=True),  # Ranged crit dmg
                Modifier(stat="134", value=0.14, is_percent=True),  # Force crit dmg
                Modifier(stat="136", value=0.16, is_percent=True),  # Tech crit dmg
                Modifier(stat="122", value=0.05, is_percent=True),  # Ranged crit chance (was mistakenly 118)
            ],
        )
        self.caster.effects["numeric_buff"] = numeric_buff

        # Melee
        mods_m = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.hit", 1, 1, {}, mods_m)
        self.assertAlmostEqual(mods_m['bonus_crit_modifier'], 0.10)

        # Ranged (checks both 123 crit dmg and 122 crit chance)
        mods_r = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.shot", 2, 1, {}, mods_r)
        self.assertAlmostEqual(mods_r['bonus_crit_modifier'], 0.12)
        self.assertAlmostEqual(mods_r['bonus_crit_chance'], 0.05)

        # Force
        mods_f = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.lightning", 3, 2, {}, mods_f)
        self.assertAlmostEqual(mods_f['bonus_crit_modifier'], 0.14)

        # Tech
        mods_t = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.probe", 4, 1, {}, mods_t)
        self.assertAlmostEqual(mods_t['bonus_crit_modifier'], 0.16)

    def test_calculate_crit_exact_formula(self):
        """Verifies final damage on crit matches: damage * (1 + (base_crit + bonus_crit) * max(1, crit_chance))."""
        import random
        base_dmg = 10000.0
        # Ensure guaranteed crit
        modifiers = {
            'bonus_crit_chance': 0.80,   # Total crit chance = 0.30 + 0.80 = 1.10 (110%)
            'bonus_crit_modifier': 0.15  # Total crit mod = 0.65 + 0.15 = 0.80
        }

        # Expected formula calculation:
        crit_chance = 0.30 + 0.80  # 1.10
        extra_crit_multiplier = max(1, crit_chance)  # 1.10
        expected_crit_multiplier = 1.0 + (0.65 + 0.15) * extra_crit_multiplier  # 1.0 + 0.80 * 1.10 = 1.88
        expected_damage = base_dmg * expected_crit_multiplier  # 18800.0

        actual_damage, is_crit = calculate_crit(self.caster, base_dmg, modifiers)
        self.assertTrue(is_crit)
        self.assertAlmostEqual(actual_damage, expected_damage)


if __name__ == '__main__':
    unittest.main()
