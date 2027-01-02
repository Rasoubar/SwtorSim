import unittest
from src.swtorsim.combat_math import (
    BUCKET_4,
    BUCKET_5,
    BUCKET_6,
    handle_caster_buffs,
    handle_target_debuffs,
)
from src.swtorsim.effects import ActiveEffect
from src.swtorsim.modifiers import Modifier
from src.swtorsim.entities import Player, Dummy


class TestTargetStateModifiers(unittest.TestCase):
    def setUp(self):
        self.caster = Player(name="TestCaster", resource="force")
        self.target = Dummy(name="TargetDummy", hp=1000000)
        self.caster.stats["Critical Chance"] = 0.0  # Zero crit to test base damage scaling
        self.caster.stats["Critical Modifier"] = 0.50

    def _make_effect(self, fqn: str, modifiers: list, tags: list = None) -> ActiveEffect:
        return ActiveEffect(
            fqn=fqn,
            name=fqn.split(".")[-1],
            number=1,
            expires_at=60.0,
            tick_interval=0.0,
            stacks=1,
            max_stacks=1,
            initial_stacks=1,
            modifiers=modifiers,
            tags=tags or [],
            is_passive=True,
            caster_ref=self.caster,
        )

    def test_blood_tracker_and_bloodbath_bleeding_target(self):
        """Tests STAT_cbt_damage_done_if_target_bleeding_modifier_percentage (221).
        Blood Tracker gives +3% all damage.
        Bloodbath gives +25% specifically to Sweeping Slash.
        """
        # 1. Blood Tracker (all abilities)
        blood_tracker = self._make_effect(
            "tal.bounty_hunter.skill.advanced_prototype.blood_tracker",
            [Modifier(stat="STAT_cbt_damage_done_if_target_bleeding_modifier_percentage", value=0.03, is_percent=True)]
        )
        # 2. Bloodbath (targeted to sweeping slash)
        bloodbath = self._make_effect(
            "tal.sith_warrior.skill.vengeance.bloodbath",
            [Modifier(stat="221", value=0.25, is_percent=True, targets={"abl.sith_warrior.sweeping_slash"})]
        )
        self.caster.effects["blood_tracker"] = blood_tracker
        self.caster.effects["bloodbath"] = bloodbath

        # Without bleed on target
        buckets = {}
        mods = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.sith_warrior.sweeping_slash", 1, 1, buckets, mods)
        self.assertEqual(buckets.get(BUCKET_5, 0.0), 0.0)

        # Apply bleed debuff to target
        bleed_debuff = self._make_effect("debuff.bleed", [], tags=["tag.abl.debuff.bleed"])
        self.target.effects["bleed"] = bleed_debuff

        # With bleed on target -> Sweeping Slash gets +3% (blood tracker) + 25% (bloodbath) = +28%
        buckets_bleed = {}
        handle_caster_buffs(self.caster, self.target, (), "abl.sith_warrior.sweeping_slash", 1, 1, buckets_bleed, mods)
        self.assertAlmostEqual(buckets_bleed.get(BUCKET_5, 0.0), 0.28)

        # Other ability (e.g. Vicious Slash) -> gets only +3% (blood tracker), not bloodbath
        buckets_other = {}
        handle_caster_buffs(self.caster, self.target, (), "abl.sith_warrior.vicious_slash", 1, 1, buckets_other, mods)
        self.assertAlmostEqual(buckets_other.get(BUCKET_5, 0.0), 0.03)

    def test_burning_storm_on_fire_target(self):
        """Tests STAT_cbt_damage_done_if_target_on_fire_modifier_percentage (250).
        Burning Storm gives +25% Cyclone Slash damage when target on fire.
        """
        burning_storm = self._make_effect(
            "tal.jedi_knight.skill.vigilance.burning_storm",
            [Modifier(stat="STAT_cbt_damage_done_if_target_on_fire_modifier_percentage", value=0.25, is_percent=True, targets={"abl.jedi_knight.cyclone_slash"})]
        )
        self.caster.effects["burning_storm"] = burning_storm

        # Without burn on target
        buckets = {}
        mods = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.jedi_knight.cyclone_slash", 1, 1, buckets, mods)
        self.assertEqual(buckets.get(BUCKET_6, 0.0), 0.0)

        # Apply burn DoT to target
        burn_dot = self._make_effect("debuff.cauterize", [], tags=["tag.abl.debuff.burn"])
        self.target.effects["burn"] = burn_dot

        # With burn on target -> Cyclone Slash gets +25%
        buckets_burn = {}
        handle_caster_buffs(self.caster, self.target, (), "abl.jedi_knight.cyclone_slash", 1, 1, buckets_burn, mods)
        self.assertAlmostEqual(buckets_burn.get(BUCKET_6, 0.0), 0.25)

    def test_torment_accuracy_reduced_target(self):
        """Tests STAT_cbt_damage_done_if_target_accuracy_reduced_modifier_percentage (389).
        Torment gives +15% Lacerate damage when target accuracy is reduced.
        """
        torment = self._make_effect(
            "tal.sith_inquisitor.skill.darkness.torment",
            [Modifier(stat="389", value=0.15, is_percent=True, targets={"abl.sith_inquisitor.lacerate"})]
        )
        self.caster.effects["torment"] = torment

        # Without accuracy debuff
        buckets = {}
        mods = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.sith_inquisitor.lacerate", 1, 1, buckets, mods)
        self.assertEqual(buckets.get(BUCKET_4, 0.0), 0.0)

        # Apply accuracy reduced debuff to target
        acc_debuff = self._make_effect("debuff.discharge", [], tags=["tag.abl.debuff.accuracy_reduced"])
        self.target.effects["acc_debuff"] = acc_debuff

        buckets_debuff = {}
        handle_caster_buffs(self.caster, self.target, (), "abl.sith_inquisitor.lacerate", 1, 1, buckets_debuff, mods)
        self.assertAlmostEqual(buckets_debuff.get(BUCKET_4, 0.0), 0.15)

    def test_dual_wield_mastery(self):
        """Tests STAT_cbt_dual_wield_damage_done_modifier_percentage (127).
        Adds 25% to the off-hand weapon damage.
        """
        dwm = self._make_effect(
            "tal.sith_warrior.skill.carnage.dual_wield_mastery",
            [Modifier(stat="STAT_cbt_dual_wield_damage_done_modifier_percentage", value=0.25, is_percent=True)]
        )
        self.caster.effects["dual_wield_mastery"] = dwm

        # It raises only the off-hand hit's weapon damage; it is not a damage bucket.
        def modifiers_for(hand):
            buckets = {}
            mods = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
            handle_caster_buffs(self.caster, self.target, (), "abl.strike", 1, 1, buckets, mods, hand=hand)
            self.assertEqual(buckets, {})
            return mods.get("dual_wield_damage_modifier", 0.0)

        self.assertEqual(modifiers_for("main"), 0.0)
        self.assertAlmostEqual(modifiers_for("off"), 0.25)

    def test_formless_phantom_stunned_damage_received(self):
        """Tests STAT_cbt_damage_received_if_target_stunned_modifier_percentage (223).
        Formless Phantom grants -30% damage received while target is stunned.
        """
        formless_phantom = self._make_effect(
            "abl.sith_inquisitor.skill.utility.formless_phantom",
            [Modifier(stat="STAT_cbt_damage_received_if_target_stunned_modifier_percentage", value=-0.30, is_percent=True)]
        )
        # Utility passive is on the target receiving damage
        self.target.effects["formless_phantom"] = formless_phantom

        # Not stunned
        buckets_normal = {}
        mods = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_target_debuffs(self.target, (), "abl.strike", 1, 1, buckets_normal, mods, caster=self.caster)
        self.assertEqual(buckets_normal, {})

        # Stunned: target has stun debuff
        stun_debuff = self._make_effect("debuff.force_choke", [], tags=["tag.abl.debuff.stun"])
        self.target.effects["stun"] = stun_debuff

        # Stat 223 has no verified bucket: it must stop the run instead of guessing.
        with self.assertRaisesRegex(RuntimeError, "UNPREDICTED DAMAGE MODIFIER"):
            handle_target_debuffs(self.target, (), "abl.strike", 1, 1, {}, mods, caster=self.caster)

    def test_damage_done_modifier_fixed(self):
        """Tests STAT_cbt_damage_done_modifier_fixed is a no-op (verified in game, Pull and Pummel)."""
        fixed_mod = self._make_effect(
            "test.fixed.damage",
            [Modifier(stat="STAT_cbt_damage_done_modifier_fixed", value=0.20, is_percent=True)]
        )
        self.caster.effects["fixed"] = fixed_mod

        buckets = {}
        mods = {'total_multiplier': 1.0, 'bonus_crit_chance': 0.0, 'bonus_crit_modifier': 0.0, 'bonus_armor_pen': 0.0}
        handle_caster_buffs(self.caster, self.target, (), "abl.shot", 2, 1, buckets, mods)
        self.assertEqual(buckets, {})


if __name__ == '__main__':
    unittest.main()
