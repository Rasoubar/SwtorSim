"""Healing math against the user's in-game numbers of 2026-12-26 (docs/combat_math.md, section 9)."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.swtorsim import healing_math as hm
from src.swtorsim.class_buffs import apply_class_buffs
from src.swtorsim.entities import Player
from src.swtorsim.modifiers import LIMIT_MAX, Modifier

REVIVIFICATION = "abl.sith_inquisitor.skill.corruption.revivification"
FORCE_POWER = "stat_cbt_healing_power_force"
DONE = "STAT_cbt_healing_done_modifier_percentage"
RECEIVED = "STAT_cbt_healing_received_modifier_percentage"


def action(low=0.0, high=0.0, coefficient=0.0, percent=0.0, spell_type=3):
    return {"action_type": "heal", "ints": {"spell_type": spell_type},
            "floats": {"standard_health_percent_min": low, "standard_health_percent_max": high,
                       "healing_power_coefficient": coefficient, "amount_percent": percent}}


REVIVIFICATION_TICK = action(0.008, 0.008, 0.16)
ROAMING_MEND = action(0.0495, 0.0895, 1.39)


def effect(*modifiers, tags=(), expired=False, caster=None):
    return SimpleNamespace(is_expired=expired, tags=frozenset(tags), caster_ref=caster,
                           get_effective_modifiers=lambda: list(modifiers))


def healer(level=85, bonus=None, effects=(), **stats):
    """The user's Sorcerer, or anyone with exactly ``bonus`` bonus healing."""
    if bonus is None:
        base = {"Mastery": 13382.0, "Power": 10464.0, "Force Power": 4666.0, "Tech Power": 0.0}
        effects = (effect(Modifier(FORCE_POWER, 0.05, is_percent=True)), *effects)
    else:
        base = {"Mastery": bonus / hm.MASTERY_TO_HEALING}
    base.update({"Critical Chance": 0.0, "Critical Modifier": 0.6285}, **stats)
    return SimpleNamespace(level=level, stats=base, effects=dict(enumerate(effects)), is_player=True, max_hp=282291)


def companion(*effects):
    return SimpleNamespace(is_player=False, max_hp=554484, effects=dict(enumerate(effects)))


class TestInGameNumbers(unittest.TestCase):
    def test_bonus_healing_matches_the_character_sheet(self):
        self.assertEqual(round(hm.bonus_healing(healer(), hm.SPELL_FORCE)), 4668)

    def test_revivification_ticks(self):
        caster = healer()
        self.assertEqual(hm.calculate_heal(caster, companion(), REVIVIFICATION_TICK), (1868, False))
        self.assertEqual(hm.calculate_heal(caster, caster, REVIVIFICATION_TICK), (1886, False))

    def test_revivification_crits(self):
        caster = healer(**{"Critical Chance": 1.0})
        self.assertEqual(hm.calculate_heal(caster, companion(), REVIVIFICATION_TICK), (3042, True))
        self.assertEqual(hm.calculate_heal(caster, caster, REVIVIFICATION_TICK), (3072, True))

    def test_supercommando_tooltip(self):
        self.assertEqual(hm.calculate_absorb(healer(), action(21.032705307006836, 21.032705307006836)), 2947944)

    def test_roaming_mend_range_in_a_raid_log(self):
        """Berightbec, 2026-12-23: Revivification ticks of 2,246 on players; 381 rolls, the lowest 16,693."""
        caster = healer(bonus=6890)
        self.assertEqual(hm.calculate_heal(caster, caster, REVIVIFICATION_TICK).amount, 2245)
        with patch.object(hm.random, "uniform", side_effect=lambda low, high: low):
            lowest = hm.calculate_heal(caster, caster, ROAMING_MEND).amount
        with patch.object(hm.random, "uniform", side_effect=lambda low, high: high):
            highest = hm.calculate_heal(caster, caster, ROAMING_MEND).amount
        self.assertAlmostEqual(lowest, 16693, delta=20)
        self.assertAlmostEqual(highest, 22342, delta=2)


class TestRules(unittest.TestCase):
    def test_standard_healing_table(self):
        self.assertEqual(hm.standard_healing(85), 140160)
        self.assertEqual(hm.standard_healing(80), 77045)

    def test_only_one_class_buff_raises_bonus_healing(self):
        """All four class buffs on a real player still give 5% once, for Force and Tech."""
        player = Player("Healer", {})
        player.effects.clear()
        player.stats.update({"Mastery": 13382.0, "Power": 10464.0, "Force Power": 4666.0, "Tech Power": 4666.0})
        self.assertEqual(len(apply_class_buffs(player)), 4)
        for spell_type in (hm.SPELL_FORCE, hm.SPELL_TECH):
            self.assertEqual(round(hm.bonus_healing(player, spell_type)), 4668)

    def test_percent_flag_decides_flat_or_percent(self):
        flat = effect(Modifier(FORCE_POWER, 0.5, is_percent=False))
        self.assertAlmostEqual(hm.bonus_healing(healer(bonus=1000, effects=[flat]), hm.SPELL_FORCE), 1000.5)

    def test_tech_and_force_power_are_separate(self):
        caster = healer(**{"Tech Power": 100.0})
        self.assertGreater(hm.bonus_healing(caster, hm.SPELL_FORCE), hm.bonus_healing(caster, hm.SPELL_TECH))

    def test_done_and_received_multiply_with_the_player_bonus(self):
        caster = healer(effects=[effect(Modifier(DONE, 0.05)), effect(Modifier(DONE, 0.05))])
        target = companion(effect(Modifier(RECEIVED, -0.2)))
        self.assertAlmostEqual(hm.healing_multiplier(caster, target), 1.10 * 0.8)
        target.is_player = True
        self.assertAlmostEqual(hm.healing_multiplier(caster, target), 1.10 * 0.8 * 1.01)

    def test_the_one_percent_of_players_adds_to_other_bonuses(self):
        self.assertAlmostEqual(hm.healing_multiplier(healer(), healer(effects=[effect(Modifier(RECEIVED, 0.03))])), 1.04)

    def test_kolto_pods_with_several_bonuses_in_a_raid_log(self):
        """Player 2, 2026-12-24 13:40, 7,648 bonus healing: 2,642, then 2,731 (2,812 on a target with Invigorated)."""
        pods = action(0.0075, 0.0075, 0.15)
        def tick(*done, received=()):
            caster = healer(bonus=7648, effects=[effect(Modifier(DONE, value)) for value in done])
            target = healer(effects=[effect(Modifier(RECEIVED, value)) for value in received])
            return hm.calculate_heal(caster, target, pods).amount
        self.assertEqual(tick(0.03, 0.05, 0.10, 0.01), 2642)
        self.assertEqual(tick(0.03, 0.05, 0.10, 0.05), 2731)
        self.assertEqual(tick(0.03, 0.05, 0.10, 0.05, received=[0.03]), 2812)

    def test_limited_bonus_only_reaches_its_ability(self):
        caster = healer(effects=[effect(Modifier(DONE, 0.15, targets=frozenset({REVIVIFICATION})))])
        self.assertAlmostEqual(hm.healing_multiplier(caster, companion(), REVIVIFICATION), 1.15)
        self.assertAlmostEqual(hm.healing_multiplier(caster, companion(), "abl.sith_inquisitor.dark_heal"), 1.0)

    def test_conditional_bonus_needs_the_casters_own_mark(self):
        mark = Modifier(DONE, 0.05, conditional_tag="tag.mark", actor=3, require_owner=True)
        caster = healer(effects=[effect(mark)])
        self.assertAlmostEqual(hm.healing_multiplier(caster, companion()), 1.0)
        self.assertAlmostEqual(hm.healing_multiplier(caster, companion(effect(tags=["tag.mark"], caster=caster))), 1.05)
        self.assertAlmostEqual(hm.healing_multiplier(caster, companion(effect(tags=["tag.mark"], caster=healer()))), 1.0)

    def test_expired_effects_and_caps_are_ignored(self):
        caster = healer(effects=[effect(Modifier(DONE, 0.5), expired=True), effect(Modifier(DONE, 0.5, mod_type=LIMIT_MAX))])
        self.assertAlmostEqual(hm.healing_multiplier(caster, companion()), 1.0)

    def test_crit_bonuses_follow_the_spell_type(self):
        caster = healer(effects=[effect(Modifier("STAT_cbt_force_critical_chance", 1.0),
                                        Modifier("STAT_cbt_force_critical_damage", 0.1))])
        self.assertEqual(hm.calculate_heal(caster, companion(), REVIVIFICATION_TICK), (int(1868.16 * 1.7285), True))
        self.assertFalse(hm.calculate_heal(caster, companion(), action(0.008, 0.008, 0.16, spell_type=2)).is_crit)

    def test_share_of_max_health_never_crits_and_ignores_the_coefficient(self):
        caster = healer(**{"Critical Chance": 1.0})
        with patch.object(hm.random, "random", side_effect=AssertionError("no roll expected")):
            self.assertEqual(hm.calculate_heal(caster, caster, action(coefficient=1.0, percent=0.01, spell_type=1)),
                             (int(2822.91 * 1.01), False))

    def test_stacks_scale_the_heal(self):
        self.assertEqual(hm.calculate_heal(healer(), companion(), REVIVIFICATION_TICK, stack_multiplier=3).amount, 5604)

    def test_absorb_adds_bonus_healing_and_skips_percentage_absorbs(self):
        self.assertEqual(hm.calculate_absorb(healer(), action(0.134, 0.134, 2.68)), 31291)
        self.assertEqual(hm.calculate_absorb(healer(), action(percent=0.25)), 0)

    def test_unknown_form_heals_nothing(self):
        self.assertEqual(hm.calculate_heal(healer(), companion(), action()), (0, False))


class TestLeech(unittest.TestCase):
    """Shares measured in 115 level 85 raid logs (docs/combat_math.md, section 9)."""

    TAGS = frozenset({"tag.dot"})
    FIXED = "STAT_abl_lifesteal_modifier_fixed"
    PERCENT = "STAT_abl_lifesteal_modifier_percentage"

    def leech(self, share, *modifiers, damage=10000, tags=TAGS, on_target=(), **stats):
        caster = healer(effects=(effect(*modifiers),), **stats)
        return hm.calculate_leech(caster, companion(*on_target), damage, {"health_steal_percent": share}, None, tags)

    def test_talents_double_the_own_share(self):
        double = Modifier(self.PERCENT, 1.0)
        self.assertEqual(self.leech(0.5, double, damage=34917), 34917)  # Leeching Strike with Imbibe
        self.assertEqual(self.leech(0.1, double), 2000)  # Death Field
        self.assertAlmostEqual(self.leech(0.35, double), 7000, delta=1)  # Force Leech with Parasitism

    def test_fixed_bonus_gives_a_dot_its_share_and_percent_multiplies_it(self):
        fixed = Modifier(self.FIXED, 0.1, targets=self.TAGS)
        self.assertEqual(self.leech(0.0, fixed), 1000)
        self.assertEqual(self.leech(0.0, fixed, Modifier(self.PERCENT, 0.1)), 1100)  # Hungering Force

    def test_bonus_for_another_ability_does_nothing(self):
        self.assertEqual(self.leech(0.0, Modifier(self.FIXED, 0.1, targets=frozenset({"tag.other"}))), 0)

    def test_percent_alone_gives_nothing(self):
        self.assertEqual(self.leech(0.0, Modifier(self.PERCENT, 1.0)), 0)

    def test_no_crit_and_no_healing_bonuses(self):
        self.assertEqual(self.leech(0.5, Modifier(DONE, 0.5), **{"Critical Chance": 1.0}), 5000)
        self.assertEqual(self.leech(0.5, Modifier(RECEIVED, 0.03)), 5000)  # Invigorated


if __name__ == "__main__":
    unittest.main()
