import unittest
from src.swtorsim.combat_math import BUCKET_1, handle_caster_buffs, accuracy_roll
from src.swtorsim.effects import ActiveEffect
from src.swtorsim.entities import Player, Dummy
from src.swtorsim.modifiers import Modifier


class TestConditionalStatMods(unittest.TestCase):
    def setUp(self):
        self.caster = Player("TestAgent")
        self.target = Dummy("TestDummy", hp=1000000)

    def _make_effect(self, name, modifiers, tags=(), caster=None):
        eff = ActiveEffect(
            fqn=name,
            name=name,
            tags=frozenset(tags),
            modifiers=modifiers,
            is_passive=False,
            expires_at=999.0,
        )
        eff.caster_ref = caster
        return eff

    def test_aim_assist_conditional_crit_chance(self):
        """Saboteur Aim Assist: +10% Ranged Crit against targets with Shock Charge."""
        action_raw = {
            "action_type": "apply_conditional_stat_mod",
            "floats": {"amount_min": 0.10, "amount_max": 0.10, "amount_percent": 0.0},
            "ints": {"stat": 122, "actor": 3, "stat_mod_type": 1},
            "bools": {"require_conditional_tag_applied_by_owner": True},
            "strings": {"conditional_tag": "tag.abl.smuggler.shock_charge"},
        }
        mod = Modifier.from_conditional_stat_mod(action_raw)
        self.assertIn(mod.stat, ("STAT_cbt_ranged_critical_chance", "122"))
        self.assertAlmostEqual(mod.value, 0.10)
        self.assertEqual(mod.actor, 3)
        self.assertTrue(mod.require_owner)
        self.assertEqual(mod.conditional_tag, "tag.abl.smuggler.shock_charge")

        # Caster gains Aim Assist passive
        self.caster.effects["aim_assist"] = self._make_effect("Aim Assist", [mod])

        # Case 1: Target lacks Shock Charge -> bonus crit is 0
        buckets = {}
        mods = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.smuggler.charged_burst", 2, 1, buckets, mods)
        self.assertEqual(mods['bonus_crit_chance'], 0.0)

        # Case 2: Target HAS Shock Charge applied by a DIFFERENT player -> owner check fails -> 0
        other_player = Player("OtherPlayer")
        self.target.effects["shock_charge"] = self._make_effect(
            "Shock Charge", [], tags=["tag.abl.smuggler.shock_charge"], caster=other_player
        )
        mods = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.smuggler.charged_burst", 2, 1, buckets, mods)
        self.assertEqual(mods['bonus_crit_chance'], 0.0)

        # Case 3: Target HAS Shock Charge applied by THIS caster -> owner check passes -> +10% crit
        self.target.effects["shock_charge"].caster_ref = self.caster
        mods = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.smuggler.charged_burst", 2, 1, buckets, mods)
        self.assertAlmostEqual(mods['bonus_crit_chance'], 0.10)

    def test_crippling_wounds_targeted_melee_crit(self):
        """Concealment Crippling Wounds: +100% Melee Crit on instant damage attacks vs Crippling Slice."""
        action_raw = {
            "action_type": "apply_conditional_meta_stat_mod",
            "tags": ["tag.abl.agent.instant_damage"],
            "floats": {"amount": 1.0},
            "ints": {"stat": 116, "actor": 3, "stat_mod_type": 1},
            "bools": {"require_conditional_tag_applied_by_owner": True},
            "strings": {"conditional_tag": "tag.abl.agent.crippling_slice_crippling_wounds"},
        }
        mod = Modifier.from_conditional_stat_mod(action_raw)
        self.assertIn(mod.stat, ("STAT_cbt_melee_critical_chance", "116"))
        self.assertAlmostEqual(mod.value, 1.0)
        self.caster.effects["crippling_wounds"] = self._make_effect("Crippling Wounds", [mod])

        # Debuff present on target
        self.target.effects["crip_slice"] = self._make_effect(
            "Crippling Slice", [], tags=["tag.abl.agent.crippling_slice_crippling_wounds"], caster=self.caster
        )

        # Case 1: Attack has instant_damage tag -> +100% Melee Crit
        buckets = {}
        mods = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(
            self.caster, self.target, ("tag.abl.agent.instant_damage",), "abl.agent.veiled_strike", 1, 1, buckets, mods
        )
        self.assertAlmostEqual(mods['bonus_crit_chance'], 1.0)

        # Case 2: Attack lacks instant_damage tag -> 0% bonus
        mods = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(
            self.caster, self.target, ("tag.abl.agent.periodic_damage",), "abl.agent.corrosive_dart", 1, 1, buckets, mods
        )
        self.assertEqual(mods['bonus_crit_chance'], 0.0)

    def test_shocking_blast_conditional_damage_done(self):
        """Saboteur Shocking Blast: +10% Damage Done against targets with Shock Charge."""
        action_raw = {
            "action_type": "apply_conditional_meta_stat_mod",
            "floats": {"amount": 0.10},
            "ints": {"stat": 79, "actor": 3, "stat_mod_type": 1},
            "bools": {"require_conditional_tag_applied_by_owner": False},
            "strings": {"conditional_tag": "tag.abl.smuggler.shock_charge"},
        }
        mod = Modifier.from_conditional_stat_mod(action_raw)
        self.assertIn(mod.stat, ("STAT_cbt_damage_done_modifier_percentage", "79"))
        self.caster.effects["shocking_blast"] = self._make_effect("Shocking Blast", [mod])

        # Case 1: Target lacks debuff -> 0.0
        buckets = {}
        mods = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.smuggler.sabotage_charge", 2, 1, buckets, mods)
        self.assertEqual(buckets.get(BUCKET_1, 0.0), 0.0)

        # Case 2: Target has debuff -> +0.10 in the damage-done bucket
        self.target.effects["shock_charge"] = self._make_effect(
            "Shock Charge", [], tags=["tag.abl.smuggler.shock_charge"]
        )
        buckets = {}
        handle_caster_buffs(self.caster, self.target, (), "abl.smuggler.sabotage_charge", 2, 1, buckets, mods)
        self.assertAlmostEqual(buckets.get(BUCKET_1, 0.0), 0.10)

    def test_conditional_caster_self_tag(self):
        """Actor 1 condition: Bonus applies only when caster has the specified self-buff tag."""
        action_raw = {
            "action_type": "apply_conditional_meta_stat_mod",
            "floats": {"amount": 0.15},
            "ints": {"stat": 116, "actor": 1, "stat_mod_type": 1},
            "strings": {"conditional_tag": "tag.abl.sith_warrior.berserk_ataru"},
        }
        mod = Modifier.from_conditional_stat_mod(action_raw)
        self.caster.effects["berserk_gore"] = self._make_effect("Berserk Gore", [mod])

        # Without self-buff -> 0
        buckets = {}
        mods = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.sith_warrior.massacre", 1, 1, buckets, mods)
        self.assertEqual(mods['bonus_crit_chance'], 0.0)

        # With self-buff -> +15% Melee Crit
        self.caster.effects["berserk"] = self._make_effect(
            "Berserk", [], tags=["tag.abl.sith_warrior.berserk_ataru"]
        )
        mods = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.sith_warrior.massacre", 1, 1, buckets, mods)
        self.assertAlmostEqual(mods['bonus_crit_chance'], 0.15)

    def test_conditional_accuracy_modifier(self):
        """A conditional accuracy bonus on an ability counts only while the target has the debuff."""
        from unittest.mock import patch

        mod = Modifier(
            stat="STAT_cbt_melee_accuracy",
            value=0.20,
            targets=["abl.melee.strike"],
            conditional_tag="tag.abl.debuff.slow",
            actor=3,
        )
        self.caster.effects["slow_hunter"] = self._make_effect("Slow Hunter", [mod])
        self.caster.stats["Melee Accuracy"] = 0.95
        self.target.stats["Defense Chance"] = 0.10

        with patch("src.swtorsim.combat_math.random.random", return_value=0.90):
            # No slow: 0.95 - 0.10 = 0.85, so a 0.90 roll misses
            self.assertFalse(accuracy_roll(self.caster, "main", 1, "abl.melee.strike", (), self.target))
            # Slowed: 0.95 + 0.20 - 0.10 = 1.05, always hits
            self.target.effects["slow"] = self._make_effect("Force Slow", [], tags=["tag.abl.debuff.slow"])
            self.assertTrue(accuracy_roll(self.caster, "main", 1, "abl.melee.strike", (), self.target))


if __name__ == '__main__':
    unittest.main()
