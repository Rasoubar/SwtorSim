"""Unit tests for the cast-speed (stat 256) and channel-speed (stat 257) bonuses.

Both bonuses are extra Alacrity, added to the Alacrity stat the way the GCD adds the instant-reduction bonus
(stat 274): time = (base x (1 + %mods) + flat mods) / (1 + Alacrity + bonus).
"""

import os
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]

from src.swtorsim.config_load import load_from_run_config
from src.swtorsim.modifiers import Modifier
from src.swtorsim.run_config import load_run_config
from src.swtorsim.setup import prepare_simulation

RUN_CONFIG_PATH = ROOT / "data" / "run_config" / "Hatred.json"
CAST_SPEED = "STAT_cbt_spell_casting_reduction_percentage"
CHANNEL_SPEED = "STAT_cbt_spell_channeling_reduction_percentage"
INSTANT_SPEED = "stat_cbt_instant_reduction_percentage"
TARGET_FQN = "abl.test.cast_ability"


def _effect(*mods, expired=False):
    return SimpleNamespace(is_expired=expired, get_effective_modifiers=lambda: list(mods))


def _ability(fqn=TARGET_FQN, ignore_alacrity=False):
    return SimpleNamespace(fqn=fqn, tags=frozenset(), abl_ignore_alacrity=ignore_alacrity, blueprint=None)


class CastChannelAlacrityBonusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._previous_cwd = Path.cwd()
        os.chdir(ROOT)

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls._previous_cwd)

    def setUp(self):
        config = load_run_config(str(RUN_CONFIG_PATH), environment="pts")
        inputs = load_from_run_config(config)
        _, self.player, _ = prepare_simulation(
            inputs.rotation_config,
            inputs.stats_config,
            inputs.loadout_blueprints,
            config.dummy_hp,
            inputs.debuff_module,
            verbose=False,
            seed=4242,
        )
        self.player.effects.clear()
        self.player.stats["Alacrity"] = 0.0723

    def _polarity_shift(self, value=0.20):
        """A buff giving the same bonus to all three speed stats, as Polarity Shift / Mental Alacrity do."""
        self.player.effects["burst"] = _effect(
            Modifier(stat=CAST_SPEED, value=value),
            Modifier(stat=CHANNEL_SPEED, value=value),
            Modifier(stat=INSTANT_SPEED, value=value),
        )

    def test_without_bonus_only_the_alacrity_stat_scales(self):
        self.assertAlmostEqual(self.player.calculate_cast_time(1.5, ability=_ability()), round(1.5 / 1.0723, 4))
        self.assertAlmostEqual(self.player.calculate_channel_duration(3.0, ability=_ability()), round(3.0 / 1.0723, 4))

    def test_cast_speed_bonus_is_added_to_alacrity(self):
        self._polarity_shift()
        self.assertAlmostEqual(self.player.calculate_cast_time(1.5, ability=_ability()), 1.179)

    def test_channel_speed_bonus_is_added_to_alacrity(self):
        self._polarity_shift()
        self.assertAlmostEqual(self.player.calculate_channel_duration(3.0, ability=_ability()), 2.3579)

    def test_cast_time_matches_the_unrounded_gcd(self):
        self._polarity_shift()
        cast = self.player.calculate_cast_time(1.5, ability=_ability())
        unrounded_gcd = 1.5 / (1.0 + self.player.stats["Alacrity"] + 0.20)
        self.assertAlmostEqual(cast, round(unrounded_gcd, 4))
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability()), 1.2)

    def test_bonuses_from_several_effects_add_up(self):
        self.player.effects["a"] = _effect(Modifier(stat=CAST_SPEED, value=0.20))
        self.player.effects["b"] = _effect(Modifier(stat=CAST_SPEED, value=0.05))
        self.assertAlmostEqual(self.player.calculate_cast_time(1.5, ability=_ability()), round(1.5 / 1.3223, 4))

    def test_targeted_bonus_applies_only_to_its_ability(self):
        self.player.effects["targeted"] = _effect(Modifier(stat=CAST_SPEED, value=0.20, targets=frozenset([TARGET_FQN])))
        self.assertAlmostEqual(self.player.calculate_cast_time(1.5, ability=_ability()), 1.179)
        self.assertAlmostEqual(
            self.player.calculate_cast_time(1.5, ability=_ability(fqn="abl.test.other")), round(1.5 / 1.0723, 4)
        )

    def test_expired_bonus_is_ignored(self):
        self.player.effects["old"] = _effect(Modifier(stat=CAST_SPEED, value=0.20), expired=True)
        self.assertAlmostEqual(self.player.calculate_cast_time(1.5, ability=_ability()), round(1.5 / 1.0723, 4))

    def test_ignore_alacrity_skips_the_bonus_like_the_gcd(self):
        self._polarity_shift()
        self.assertAlmostEqual(self.player.calculate_cast_time(1.5, ability=_ability(ignore_alacrity=True)), 1.5)
        self.assertAlmostEqual(self.player.calculate_channel_duration(3.0, ability=_ability(ignore_alacrity=True)), 3.0)

    def test_cast_time_percentage_mod_still_scales_the_base(self):
        self._polarity_shift()
        self.player.effects["shorter"] = _effect(
            Modifier(stat="STAT_abl_time_casting", value=-0.5, is_percent=True, targets=frozenset([TARGET_FQN]))
        )
        self.assertAlmostEqual(self.player.calculate_cast_time(1.5, ability=_ability()), round(0.75 / 1.2723, 4))


class ConvertedCastGcdTests(unittest.TestCase):
    """A cast whose cast time an effect reduced to 0 (Convection, Power Surge, Tracer Beacon, Lightning Storm)
    takes the shorter of the ordinary GCD and its raw data cast time divided by ((1 + Alacrity + 274) * (1 + 256)),
    rounded up to 0.1 s.

    Measured in game:
    - Sorcerer 10.52% Alacrity: 1.0 s under Polarity (+0.20), 0.9 s under Polarity + 5 Focal (+0.25),
      1.3 s under 5 Focal (+0.05), 1.4 s with no bonus; 2.5 s Chain Lightning stays 1.2 s under Polarity.
    - Sorcerer 0% Alacrity: 1.1 s under Polarity (+0.20), 1.5 s with no bonus.
    - Mercenary 9.32% Alacrity (no Proficient Tracing): 1.1 s under HVGC + Celerity (+0.13); 2.0 s Concussion
      Missile stays 1.3 s (+0.13) and 1.2 s (+0.23).
    - Mercenary 5.08% Alacrity (1401 rating) +0.23: 1.0 s both without Proficient Tracing (2.21 s) and with
      Proficient Tracing (RS -> Power Surge Tracer -> Priming Shot = 2.21 s = 1.2 + 1.0, proving min(...) over
      the <= adjusted_base gate which predicted 1.1 s).
    """

    @classmethod
    def setUpClass(cls):
        cls._previous_cwd = Path.cwd()
        os.chdir(ROOT)
        cls.config = load_run_config(str(RUN_CONFIG_PATH), environment="pts")
        cls.inputs = load_from_run_config(cls.config)

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls._previous_cwd)

    def setUp(self):
        self.sim, self.player, self.dummy = prepare_simulation(
            self.inputs.rotation_config,
            self.inputs.stats_config,
            self.inputs.loadout_blueprints,
            self.config.dummy_hp,
            self.inputs.debuff_module,
            verbose=False,
            seed=4242,
        )
        self.player.effects.clear()
        self.player.stats["Alacrity"] = 0.1052

    def _polarity_shift(self, value=0.20, targets=None):
        kwargs = {"targets": frozenset(targets)} if targets else {}
        self.player.effects["burst"] = _effect(
            Modifier(stat=CAST_SPEED, value=value, **kwargs),
            Modifier(stat=CHANNEL_SPEED, value=value, **kwargs),
            Modifier(stat=INSTANT_SPEED, value=value, **kwargs),
        )

    def test_converted_cast_counts_the_cast_bonus(self):
        self._polarity_shift()
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability()), 1.2)
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability(), converted_cast_time=1.5), 1.0)

    def test_multiplicative_scaling_under_polarity_and_five_focal_stacks(self):
        # Mudk'ip & Player 8: 10.52% Alacrity, Polarity (+0.20) + 5 Focal (+0.05) = +0.25.
        # Ordinary: 1.5 / 1.3552 = 1.1068 -> 1.2; converted: 1.5 / (1.3552 * 1.25) = 0.8855 -> 0.9
        # (additive 1.5 / 1.6052 = 0.9345 would wrongly give 1.0).
        self._polarity_shift(value=0.25)
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability()), 1.2)
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability(), converted_cast_time=1.5), 0.9)

    def test_multiplicative_scaling_on_mercenary_celerity_without_proficient_tracing(self):
        # Swampert: 9.32% Alacrity, HVGC (+0.03) + Supercharged Celerity (+0.10) = +0.13.
        # Ordinary: 1.5 / 1.2232 = 1.2263 -> 1.3; converted: 1.5 / (1.2232 * 1.13) = 1.0852 -> 1.1
        # (measured 2.39 s for RS -> Power Surge Tracer -> RS; additive 1.5 / 1.3532 = 1.1085 -> 1.2).
        self.player.stats["Alacrity"] = 0.0932
        self._polarity_shift(value=0.13)
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability()), 1.3)
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability(), converted_cast_time=1.5), 1.1)

    def test_five_focal_stacks_without_polarity_keeps_1_3_gcd(self):
        # Mudk'ip: 10.52% Alacrity, 5 Focal (+0.05): 1.5 / (1.1552 * 1.05) = 1.2366 -> 1.3 (measured 3.89 s / 3).
        self._polarity_shift(value=0.05)
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability(), converted_cast_time=1.5), 1.3)

    def test_zero_alacrity_under_polarity_gives_1_1_gcd(self):
        # Mudk'ip 0% Alacrity, Polarity (+0.20): 1.5 / (1.20 * 1.20) = 1.0417 -> 1.1.
        self.player.stats["Alacrity"] = 0.0
        self._polarity_shift(value=0.20)
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability(), converted_cast_time=1.5), 1.1)

    def test_long_cast_keeps_the_ordinary_gcd(self):
        # Chain Lightning (2.5 s) under Polarity: 2.5 > 1.5 -> skips Pass 2 -> ordinary 1.2.
        self._polarity_shift()
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability(), converted_cast_time=2.5), 1.2)
        # Concussion Missile (2.0 s) on Swampert (9.32%) under +0.13 and +0.23: 2.0 > 1.5 -> ordinary 1.3 / 1.2.
        self.player.stats["Alacrity"] = 0.0932
        self._polarity_shift(value=0.13)
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability(), converted_cast_time=2.0), 1.3)
        self._polarity_shift(value=0.23)
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability(), converted_cast_time=2.0), 1.2)

    def test_gcd_mod_shorter_than_the_cast_uses_min_of_ordinary_and_cast_term(self):
        # Proficient Tracing (-0.2 s GCD -> 1.3 s base, raw cast 1.5 s):
        # 9.32% + 0.13: ordinary 1.3 / 1.2232 = 1.0628 < cast term 1.5 / (1.2232 * 1.13) = 1.0852 -> 1.1.
        self.player.stats["Alacrity"] = 0.0932
        self._polarity_shift(value=0.13)
        self.player.effects["proficient_tracing"] = _effect(
            Modifier(stat="STAT_abl_time_global_cooldown", value=-0.2, targets=frozenset([TARGET_FQN]))
        )
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability(), converted_cast_time=1.5), 1.1)
        # 5.08% (1401 rating) + 0.23: cast term 1.5 / (1.2808 * 1.23) = 0.9521 < ordinary 1.3 / 1.2808 = 1.0150 -> 1.0
        # (measured RS 0:48.01 -> Power Surge Tracer 0:49.22 -> Priming Shot 0:50.22 = 2.21 s = 1.2 + 1.0).
        self.player.stats["Alacrity"] = 0.0508
        self._polarity_shift(value=0.23)
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability(), converted_cast_time=1.5), 1.0)
        del self.player.effects["proficient_tracing"]
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability(), converted_cast_time=1.5), 1.0)

    def test_without_bonus_nothing_changes(self):
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability(), converted_cast_time=1.5), 1.4)

    def test_targeted_cast_bonus_applies_only_to_its_ability(self):
        # 1.5 / (1 + 0.1052 + 0.10) = 1.245 -> 1.3 for the targeted ability; 1.5 / 1.1052 = 1.357 -> 1.4 otherwise.
        self.player.effects["cast_only"] = _effect(Modifier(stat=CAST_SPEED, value=0.10, targets=frozenset([TARGET_FQN])))
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability(), converted_cast_time=1.5), 1.3)
        self.assertAlmostEqual(
            self.player.calculate_gcd(1.5, ability=_ability(fqn="abl.test.other"), converted_cast_time=1.5), 1.4
        )

    def test_ignore_alacrity_still_skips_every_bonus(self):
        self._polarity_shift()
        self.assertAlmostEqual(
            self.player.calculate_gcd(1.5, ability=_ability(ignore_alacrity=True), converted_cast_time=1.5), 1.5
        )

    def _cast_ability(self, cast_reduced_to_zero, cast_time=1.5):
        abl = next(
            a for a in self.player.ability_db.values()
            if a.triggers_gcd and not a.has_charges and a.cooldown == 0.0 and a.base_gcd == 1.5
        )
        abl.activation = {"type": "cast", "duration": cast_time}
        if cast_reduced_to_zero:
            self.player.effects["convection"] = _effect(
                Modifier(stat="STAT_abl_time_casting", value=-1.0, is_percent=True, targets=frozenset([abl.fqn]))
            )
        self.player.resource.current = self.player.resource.max_value
        self.sim.current_time = 0.0
        self.player.next_gcd = 0.0
        self.assertTrue(abl.cast(self.player, self.dummy, self.sim))
        return self.player.next_gcd

    def test_cast_sets_the_shorter_gcd_for_a_converted_cast(self):
        self._polarity_shift()
        self.assertAlmostEqual(self._cast_ability(cast_reduced_to_zero=True), 1.0)

    def test_cast_keeps_the_ordinary_gcd_for_a_long_converted_cast(self):
        self._polarity_shift()
        self.assertAlmostEqual(self._cast_ability(cast_reduced_to_zero=True, cast_time=2.5), 1.2)

    def test_timed_cast_keeps_the_ordinary_gcd(self):
        self._polarity_shift()
        self.assertAlmostEqual(self._cast_ability(cast_reduced_to_zero=False), 1.2)


class ShortTimedCastGcdTests(unittest.TestCase):
    """A timed cast whose scaled cast time is shorter than the ordinary GCD (e.g. Orbital Strike
    2.0 s - 1.0 s from Sector Ranger = 1.0 s base -> 0.9333 s scaled at 7.15% Alacrity) caps the
    GCD at ceil_0.1(scaled_cast_time) = 1.0 s instead of locking the full 1.4 s GCD.
    """

    @classmethod
    def setUpClass(cls):
        cls._previous_cwd = Path.cwd()
        os.chdir(ROOT)
        cls.config = load_run_config(str(RUN_CONFIG_PATH), environment="pts")
        cls.inputs = load_from_run_config(cls.config)

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls._previous_cwd)

    def setUp(self):
        self.sim, self.player, self.dummy = prepare_simulation(
            self.inputs.rotation_config,
            self.inputs.stats_config,
            self.inputs.loadout_blueprints,
            self.config.dummy_hp,
            self.inputs.debuff_module,
            verbose=False,
            seed=4242,
        )
        self.player.effects.clear()
        self.player.stats["Alacrity"] = 0.0715  # 1.4 s ordinary GCD

    def test_short_scaled_cast_caps_gcd_at_ceil_tenth(self):
        # 1.0 / 1.0715 = 0.9333 -> 1.0 s (not 1.4 s)
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability(), scaled_cast_time=0.9333), 1.0)
        # At 15.4% Alacrity: 1.0 / 1.154 = 0.8666 -> 0.9 s (ordinary 1.3 s)
        self.player.stats["Alacrity"] = 0.154
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability(), scaled_cast_time=0.8666), 0.9)

    def test_long_scaled_cast_keeps_ordinary_gcd(self):
        # 2.0 / 1.0715 = 1.8665 > 1.3999 -> keeps ordinary 1.4 s GCD
        self.assertAlmostEqual(self.player.calculate_gcd(1.5, ability=_ability(), scaled_cast_time=1.8665), 1.4)

    def test_pts_engineering_orbital_strike_with_sector_ranger_uses_1s_gcd(self):
        from src.swtorsim.config_load import load_complete_loadout

        fqns = [
            "abl.agent.skill.engineering.plasma_probe",
            "abl.agent.orbital_strike",
            "tal.agent.skill.engineering.sector_ranger",
            "abl.agent.fragmentation_grenade",
            "abl.agent.skill.engineering.explosive_probe",
        ]
        loadout = load_complete_loadout(fqns, parsed_dir="data/extractor/pts/parsed")
        rot = {
            "sequence": [
                {"type": "fixed", "ability_id": "abl.agent.skill.engineering.plasma_probe"},
                {"type": "fixed", "ability_id": "abl.agent.orbital_strike"},
                {"type": "fixed", "ability_id": "abl.agent.fragmentation_grenade"},
                {"type": "fixed", "ability_id": "abl.agent.skill.engineering.explosive_probe"},
            ],
            "loop_anchor": 0,
        }
        stats = {
            "Class": "Sniper",
            "Discipline": "Engineering",
            "Level": 85,
            "Mastery": 15000,
            "Power": 10000,
            "Critical": 3000,
            "Alacrity": 2150,
            "Accuracy": 2700,
            "Tech Power": 10000,
            "Weapon Damage Min": 3000,
            "Weapon Damage Max": 4000,
        }
        sim, player, _dummy = prepare_simulation(rot, stats, loadout, 10_000_000, {}, verbose=False, seed=42)
        player.stats["Alacrity"] = 0.0715

        casts = []
        for a in set(player.ability_db.values()):
            if a.fqn in fqns:
                def _wrap(ab):
                    orig = ab.cast
                    def _wrapped(caster, target, sim, allow_clip=False):
                        t = sim.current_time
                        ok = orig(caster, target, sim, allow_clip=allow_clip)
                        if ok:
                            casts.append((round(t, 4), ab.name, round(caster.next_gcd, 4)))
                        return ok
                    return _wrapped
                a.cast = _wrap(a)

        sim.run_until(4.5)
        self.assertGreaterEqual(len(casts), 4)
        self.assertEqual(casts[0][:2], (0.0, "Plasma Probe"))
        self.assertEqual(casts[1][:2], (1.4, "Orbital Strike"))
        self.assertAlmostEqual(casts[1][2], 2.4, places=4)
        self.assertEqual(casts[2][:2], (2.4, "Fragmentation Grenade"))
        self.assertAlmostEqual(casts[2][2], 3.8, places=4)
        self.assertEqual(casts[3][:2], (3.8, "Explosive Probe"))


if __name__ == "__main__":
    unittest.main()
