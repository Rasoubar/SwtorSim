"""Unit tests for tools/estimate_stats.py (deterministic SWTOR stat estimator)."""

import contextlib
import io
import tempfile
import unittest
from collections import Counter
from dataclasses import replace
from pathlib import Path

from tools.estimate_stats import (
    HitRecord,
    ParsedFight,
    build_engine_context,
    calc_dr,
    compare_fights,
    detect_zero_variance_abilities,
    estimate_stats,
    evaluate_hit_modifiers,
    inv_dr,
    invert_dr_delta,
    is_stat_combination_feasible,
    load_level_curves,
    load_stat_budget,
    list_txt_players,
    max_feasible_tertiary,
    main as estimator_main,
    parse_raw_txt_log,
    solve_discrete_mastery_power,
)


def _make_synthetic_fight(
    level: int = 85,
    relic_proc: float = 5988.0,
    crit_rating: float = 2900.0,
    alac_rating: float = 5900.0,
    zeal: bool = False,
    mastery_unbuffed: float = 23200.0,
    power_plus_fp: float = 30000.0,
    reported_ir: int = 380,
    include_crit_signals: bool = True,
    misses: int = 0,
) -> ParsedFight:
    """Builds an exact synthetic ParsedFight from SWTOR combat math formulas."""
    curves = load_level_curves(level)
    crit_div, crit_cap = curves["crit"]
    alac_div, alac_cap = curves["alacrity"]
    mast_div, mast_cap = curves["mastery"]
    std_hp = curves["std_health"]

    c_rtg = calc_dr(crit_rating, crit_cap, crit_div, level)
    c_rtg_cs = calc_dr(crit_rating + relic_proc, crit_cap, crit_div, level)
    c0 = 0.50 + 0.01 + c_rtg
    c1 = 0.50 + 0.01 + c_rtg_cs

    m_buffed = mastery_unbuffed * 1.05
    dm_buffed = relic_proc * 1.05
    m_cc = calc_dr(m_buffed, mast_cap, mast_div, level)
    m_cc_ms = calc_dr(m_buffed + dm_buffed, mast_cap, mast_div, level)

    fbd = 0.20 * m_buffed + 0.23 * power_plus_fp
    eff_base = 0.1 * std_hp + fbd
    coeff = 0.50  # zero-variance Force DoT (coeff/shp == 10.0)

    alac_total = calc_dr(alac_rating, alac_cap, alac_div, level) + (0.05 if zeal else 0.0)
    tick_dt = 3.0 / (1.0 + alac_total)
    gcd_val = round(1.5 / (1.0 + alac_total), 2)
    gcd_tier = min(1.5, max(1.2, round(gcd_val + 0.049, 1)))

    # Base Force crit chance + 65% DoT passives (Languishing + Befall + Escalating) -> supercrit
    p_dot = 0.05 + 0.05 + 0.01 + m_cc + c_rtg + 0.65
    p_dot_ms = 0.05 + 0.05 + 0.01 + m_cc_ms + c_rtg + 0.65

    hits: list[HitRecord] = []
    t = 1.0

    def _add(ab: str, dmg_f: float, is_crit: bool, pb: dict[str, int], count: int = 2) -> None:
        nonlocal t
        for _ in range(count):
            hits.append(HitRecord(
                t=t,
                ability=ab,
                dmg=int(round(dmg_f)),
                raw_dmg=int(round(dmg_f)),
                is_crit=is_crit,
                is_miss=False,
                dtype="internal",
                hp_pct=0.80,
                sub30=False,
                pbuffs=dict(pb),
                tdebuffs={"Operation Debuffs": 1},
            ))
            t += tick_dt

    base_dmg = coeff * eff_base
    ms_dmg = coeff * (eff_base + 0.20 * dm_buffed)
    adr_dmg = coeff * (eff_base + 0.23 * 1005.0)

    # Non-supercrit DoT (no Escalating Terror)
    if include_crit_signals:
        _add("DotA", base_dmg, False, {}, count=2)
        _add("DotA", base_dmg * (1.0 + c0), True, {}, count=3)
        _add("DotA", base_dmg * (1.0 + c1), True, {"Critical Surge": 1}, count=3)
        _add("DotA", ms_dmg * (1.0 + c0), True, {"Mastery Surge": 1}, count=3)
    else:
        _add("DotA", base_dmg * (1.0 + c0), True, {}, count=6)

    # Supercritting DoT (with Escalating Terror) + Shadowcraft + Attack Adrenal + Mastery Surge
    mult_et = 1.0 + c0 * max(1.0, p_dot)
    mult_et_ms = 1.0 + c0 * max(1.0, p_dot_ms)
    mult_sc = 1.0 + c0 * (p_dot + 1.0)

    _add("DotB", base_dmg * mult_et, True, {"Escalating Terror": 1}, count=6)
    _add("DotB", adr_dmg * mult_et, True, {"Escalating Terror": 1, "Advanced Polybiotic Attack Adrenal": 1}, count=4)
    _add("DotB", ms_dmg * mult_et_ms, True, {"Escalating Terror": 1, "Mastery Surge": 1}, count=4)
    if include_crit_signals:
        _add("DotB", base_dmg * mult_sc, True, {"Escalating Terror": 1, "Shadowcraft": 1}, count=3)

    for _ in range(misses):
        hits.append(HitRecord(
            t=t,
            ability="DotA",
            dmg=0,
            raw_dmg=0,
            is_crit=False,
            is_miss=True,
            dtype="internal",
            hp_pct=0.80,
            sub30=False,
            pbuffs={},
            tdebuffs={"Operation Debuffs": 1},
        ))
        t += tick_dt

    obs_buffs: Counter = Counter()
    for h in hits:
        for b in h.pbuffs:
            obs_buffs[b] += 1

    return ParsedFight(
        source_path="<synthetic>",
        source_format="synthetic",
        player_name="TestPlayer",
        discipline="Assassin / Hatred",
        reported_gear_rating=reported_ir,
        duration=t,
        target_name="Operations Training Dummy",
        target_max_hp=10_000_000,
        hits=hits,
        gcd_histogram={gcd_tier: 50},
        observed_buffs=obs_buffs,
    )


class TestEstimateStats(unittest.TestCase):
    def test_curve_round_trips(self):
        for lvl in (80, 85):
            curves = load_level_curves(lvl)
            c_div, c_cap = curves["crit"]
            for rating in (500.0, 2835.0, 6200.0):
                pct = calc_dr(rating, c_cap, c_div, lvl)
                self.assertAlmostEqual(inv_dr(pct, c_cap, c_div, lvl), rating, places=4)
                proc = 5988.0 if lvl == 85 else 4220.0
                delta = calc_dr(rating + proc, c_cap, c_div, lvl) - pct
                recovered = invert_dr_delta(delta, proc, c_cap, c_div, lvl)
                self.assertIsNotNone(recovered)
                self.assertAlmostEqual(recovered, rating, delta=0.5)

    def test_synthetic_level85_no_zeal_and_untrusted_ir(self):
        # Deliberately pass a bogus reported IR (310) to prove Parsely IR is not trusted over log signals
        fight = _make_synthetic_fight(
            level=85,
            relic_proc=5988.0,
            crit_rating=2900.0,
            alac_rating=5900.0,
            zeal=False,
            mastery_unbuffed=23200.0,
            power_plus_fp=30000.0,
            reported_ir=310,
        )
        res = estimate_stats(fight)
        self.assertEqual(res["meta"]["inferred_level"], 85)
        self.assertEqual(res["meta"]["relic_proc_used"], 5988.0)
        self.assertAlmostEqual(res["crit"]["rating"], 2900, delta=15)
        self.assertEqual(res["crit"]["method"], "crit_mult_and_relic_dr_slope")
        self.assertAlmostEqual(res["alacrity"]["rating_no_zeal"], 5900, delta=25)
        self.assertEqual(res["stage2_budget_check"]["zeal_inference"], "no_zeal")
        self.assertAlmostEqual(res["offense"]["mastery_unbuffed"], 23200, delta=550)
        self.assertAlmostEqual(res["offense"]["power_plus_force_tech_power"], 30000, delta=550)
        self.assertEqual(res["accuracy"]["misses"], 0)

    def test_synthetic_level85_with_zeal(self):
        fight = _make_synthetic_fight(
            level=85,
            relic_proc=5988.0,
            crit_rating=5300.0,
            alac_rating=3500.0,
            zeal=True,
        )
        res = estimate_stats(fight)
        self.assertAlmostEqual(res["crit"]["rating"], 5300, delta=20)
        self.assertAlmostEqual(res["alacrity"]["rating_with_zeal"], 3500, delta=25)
        self.assertEqual(res["stage2_budget_check"]["zeal_inference"], "with_zeal_5pct")

    def test_level85_legacy_and_intermediate_relic_inference(self):
        # Level 85 character wearing a legacy IR 344 relic (4220): snaps to 4220 at Level 85.
        fight_legacy = _make_synthetic_fight(
            level=85,
            relic_proc=4220.0,
            crit_rating=3200.0,
            alac_rating=5900.0,
            zeal=False,
            mastery_unbuffed=23200.0,
            power_plus_fp=30000.0,
            reported_ir=360,
        )
        res_legacy = estimate_stats(fight_legacy)
        self.assertEqual(res_legacy["meta"]["inferred_level"], 85)
        self.assertEqual(res_legacy["meta"]["relic_proc_used"], 4220.0)
        self.assertAlmostEqual(res_legacy["crit"]["rating"], 3200, delta=20)

        # Level 85 character wearing an intermediate IR relic (5100): measured directly from log.
        fight_mid = _make_synthetic_fight(
            level=85,
            relic_proc=5100.0,
            crit_rating=3000.0,
            alac_rating=5900.0,
            zeal=False,
            mastery_unbuffed=23200.0,
            power_plus_fp=30000.0,
            reported_ir=370,
        )
        res_mid = estimate_stats(fight_mid)
        self.assertEqual(res_mid["meta"]["inferred_level"], 85)
        self.assertAlmostEqual(res_mid["meta"]["relic_proc_used"], 5100.0, delta=35.0)
        self.assertAlmostEqual(res_mid["crit"]["rating"], 3000, delta=25)

    def test_no_crit_signal_uses_budget_fallback_only(self):
        fight = _make_synthetic_fight(
            level=85,
            relic_proc=5988.0,
            crit_rating=2900.0,
            alac_rating=5900.0,
            include_crit_signals=False,
        )
        res = estimate_stats(fight)
        self.assertIsNone(res["crit"]["rating"])
        self.assertIsNotNone(res["stage2_budget_check"]["crit_budget_fallback"])
        self.assertGreater(res["stage2_budget_check"]["crit_budget_fallback"]["if_no_zeal"], 2000)

    def test_empirical_miss_rate_accuracy(self):
        fight = _make_synthetic_fight(level=85, misses=3)
        res = estimate_stats(fight)
        self.assertEqual(res["accuracy"]["misses"], 3)
        self.assertEqual(res["accuracy"]["method"], "empirical_miss_rate")
        self.assertLess(res["accuracy"]["accuracy_pct_est"], 110.0)

    def test_raw_txt_log_parser(self):
        log_lines = [
            "[12:00:00.000] [@Hero#1|(0,0,0,0)|(100/100)] [] [] [Event {1}: EnterCombat {2}] ()",
            "[12:00:00.100] [@Hero#1|(0,0,0,0)|(100/100)] [Dummy {99}:1|(0,0,0,0)|(10000000/10000000)] [DotX {10}] [ApplyEffect {3}: Damage {4}] (1000 internal) <1000>",
            "[12:00:02.700] [@Hero#1|(0,0,0,0)|(100/100)] [Dummy {99}:1|(0,0,0,0)|(9999000/10000000)] [DotX {10}] [ApplyEffect {3}: Damage {4}] (1000 internal) <1000>",
            "[12:00:05.300] [@Hero#1|(0,0,0,0)|(100/100)] [Dummy {99}:1|(0,0,0,0)|(9998000/10000000)] [DotX {10}] [ApplyEffect {3}: Damage {4}] (1622* internal) <1622>",
            "[12:00:07.900] [@Hero#1|(0,0,0,0)|(100/100)] [Dummy {99}:1|(0,0,0,0)|(9996378/10000000)] [DotX {10}] [ApplyEffect {3}: Damage {4}] (1622* internal) <1622>",
            "[12:00:10.000] [@Hero#1|(0,0,0,0)|(100/100)] [] [] [Event {1}: ExitCombat {5}] ()",
        ]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "sample.txt"
            p.write_text("\n".join(log_lines), encoding="utf-8")
            fight = parse_raw_txt_log(p)
            self.assertEqual(fight.player_name, "Hero")
            self.assertEqual(len(fight.hits), 4)
            zv = detect_zero_variance_abilities(fight.hits)
            self.assertIn("DotX", zv)
            res = estimate_stats(fight, level_override=85)
            self.assertAlmostEqual(res["crit"]["base_crit_multiplier_pct"], 62.2, delta=0.1)

    def test_raw_txt_self_target_equals_shorthand(self):
        # Real SWTOR .txt logs write [=] when target == source (e.g., Critical Surge self-buff).
        log_lines = [
            "[12:00:00.000] [@Hero#1|(0,0,0,0)|(100/100)] [] [] [Event {1}: EnterCombat {2}] ()",
            "[12:00:00.100] [@Hero#1|(0,0,0,0)|(100/100)] [Dummy {99}:1|(0,0,0,0)|(10000000/10000000)] [DotX {10}] [ApplyEffect {3}: Damage {4}] (10000 internal) <10000>",
            "[12:00:02.700] [@Hero#1|(0,0,0,0)|(100/100)] [Dummy {99}:1|(0,0,0,0)|(9990000/10000000)] [DotX {10}] [ApplyEffect {3}: Damage {4}] (10000 internal) <10000>",
            "[12:00:05.300] [@Hero#1|(0,0,0,0)|(100/100)] [Dummy {99}:1|(0,0,0,0)|(9980000/10000000)] [DotX {10}] [ApplyEffect {3}: Damage {4}] (16224* internal) <16224>",
            "[12:00:07.900] [@Hero#1|(0,0,0,0)|(100/100)] [Dummy {99}:1|(0,0,0,0)|(9963776/10000000)] [DotX {10}] [ApplyEffect {3}: Damage {4}] (16224* internal) <16224>",
            "[12:00:08.000] [@Hero#1|(0,0,0,0)|(100/100)] [=] [Critical Surge {20}] [ApplyEffect {3}: Critical Surge {20}] ()",
            "[12:00:10.500] [@Hero#1|(0,0,0,0)|(100/100)] [Dummy {99}:1|(0,0,0,0)|(9947552/10000000)] [DotX {10}] [ApplyEffect {3}: Damage {4}] (17403* internal) <17403>",
            "[12:00:13.100] [@Hero#1|(0,0,0,0)|(100/100)] [Dummy {99}:1|(0,0,0,0)|(9930149/10000000)] [DotX {10}] [ApplyEffect {3}: Damage {4}] (17403* internal) <17403>",
            "[12:00:14.000] [@Hero#1|(0,0,0,0)|(100/100)] [=] [Critical Surge {20}] [RemoveEffect {6}: Critical Surge {20}] ()",
            "[12:00:15.000] [@Hero#1|(0,0,0,0)|(100/100)] [] [] [Event {1}: ExitCombat {5}] ()",
        ]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "self_buff.txt"
            p.write_text("\n".join(log_lines), encoding="utf-8")
            fight = parse_raw_txt_log(p)
            self.assertEqual(fight.observed_buffs["Critical Surge"], 1)
            res = estimate_stats(fight, level_override=85, relic_proc_override=5988.0)
            self.assertAlmostEqual(res["crit"]["rating"], 2836, delta=20)
            self.assertEqual(res["crit"]["method"], "crit_mult_and_relic_dr_slope")

    def test_fortune_overflow_detection(self):
        # 50.0% empirical crit rate at L85 (1.4s GCD -> ~2226 Alac, ~7312 max Crit slot)
        # requires ~11170 Crit Rating without Fortune (overflow!), but ~6830 with +5% Fortune (fits!).
        hits: list[HitRecord] = []
        t = 0.0
        for i in range(40):
            is_c = (i < 20)  # 20/40 = 50.0% empirical crit rate
            # Vary damage widely so zero-variance Crit/Normal doesn't fire (simulating no Stage 1 crit signal)
            dmg = (16000 + (i * 137) % 900) if is_c else (10000 + (i * 113) % 700)
            hits.append(HitRecord(
                t=t, ability="VarHit", dmg=dmg, raw_dmg=dmg, is_crit=is_c, is_miss=False,
                dtype="energy", hp_pct=0.80, sub30=False, pbuffs={}, tdebuffs={},
            ))
            t += 1.4
        fight = ParsedFight(
            source_path="<fortune>", source_format="synthetic", player_name="Lucky",
            duration=t, target_name="Dummy", target_max_hp=10_000_000,
            hits=hits, gcd_histogram={1.4: 40},
        )
        res = estimate_stats(fight, level_override=85)
        self.assertIsNone(res["crit"]["rating"])
        self.assertEqual(res["stage2_budget_check"]["fortune_inference"], "possible_fortune_5pct")
        self.assertIsNotNone(res["stage2_budget_check"]["empirical_crit_fallback"]["rating_with_fortune_5pct"])

    def test_engine_context_hatred_and_c0_overflow_guard(self):
        # 1. Verify SwtorSim engine hydrates Hatred Assassin cleanly
        fight = _make_synthetic_fight(level=85, crit_rating=2900.0, alac_rating=5900.0)
        res = estimate_stats(fight, use_engine=True)
        self.assertTrue(res["meta"]["engine_used"])
        self.assertIn("hatred.json", res["meta"]["engine_discipline_file"])
        self.assertAlmostEqual(res["crit"]["rating"], 2900, delta=15)

        # 2. Verify C0 overflow guard when a passive +15% crit dmg is present without Critical Surge DR slope
        hits: list[HitRecord] = []
        t = 0.0
        for i in range(6):
            dmg = 10000 if i < 3 else 17917  # 79.17% crit mult (e.g. +15% passive + 13.17% rating)
            hits.append(HitRecord(
                t=t, ability="BurnDot", dmg=dmg, raw_dmg=dmg, is_crit=(i >= 3), is_miss=False,
                dtype="elemental", hp_pct=0.80, sub30=False, pbuffs={}, tdebuffs={},
            ))
            t += 2.76
        ov_fight = ParsedFight(
            source_path="<overflow>", source_format="synthetic", player_name="Merc",
            duration=t, target_name="Dummy", target_max_hp=10_000_000,
            hits=hits, gcd_histogram={1.4: 20},
        )
        res2 = estimate_stats(ov_fight, level_override=80, use_engine=False)
        self.assertIsNone(res2["crit"]["rating"])
        self.assertEqual(res2["crit"]["method"], "c0_overflow_passive_surge_suspected")
        cands = {c["assumed_passive_crit_dmg_pct"]: c["rating"] for c in res2["crit"]["passive_surge_candidates"]}
        self.assertIn(15.0, cands)
        self.assertAlmostEqual(cands[15.0], 3286, delta=50)

    def test_leaderboard_stat_budget_feasibility_and_power_surge_bd(self):
        # 1. Exact L85 IR 380 + Aug 318 leaderboard stat_budget feasibility (mirrors legality.js)
        b85 = load_stat_budget(85)
        self.assertTrue(is_stat_combination_feasible(23098, 18498, 11903, b85))   # L85_13gcd_yellow
        self.assertTrue(is_stat_combination_feasible(23362, 18607, 11530, b85))   # L85_14gcd_red
        self.assertFalse(is_stat_combination_feasible(23362, 18607, 12500, b85))  # illegal tertiary overflow
        # Coupling: higher Mastery leaves fewer tertiary augments -> tighter max_feasible_tertiary
        max_t_low_m = max_feasible_tertiary(b85, mastery=23098, power=18498)
        max_t_high_m = max_feasible_tertiary(b85, mastery=24500, power=18498)
        self.assertGreater(max_t_low_m, max_t_high_m)

        # 2. Single-fight Power Surge Bonus-Damage inversion (no Attack Adrenal needed)
        hits: list[HitRecord] = []
        t = 0.0
        # L80: SH=19335 -> 0.1*SH=1933.5; FBD=9400 -> eff=11333.5; Power Surge +4220 -> +970.6 BD
        for i in range(6):
            has_ps = (i >= 3)
            dmg = int(round(0.20 * (11333.5 + (970.6 if has_ps else 0.0))))
            hits.append(HitRecord(
                t=t, ability="BurnDot", dmg=dmg, raw_dmg=dmg, is_crit=False, is_miss=False,
                dtype="elemental", hp_pct=0.80, sub30=False,
                pbuffs=({"Power Surge": 1} if has_ps else {}), tdebuffs={},
            ))
            t += 2.76
        ps_fight = ParsedFight(
            source_path="<ps_bd>", source_format="synthetic", player_name="Merc",
            duration=t, target_name="Dummy", target_max_hp=10_000_000,
            hits=hits, gcd_histogram={1.4: 20},
        )
        res = estimate_stats(ps_fight, level_override=80, relic_proc_override=4220.0, use_engine=False)
        self.assertEqual(res["offense"]["bonus_damage_method"], "power_surge_ratio")
        self.assertAlmostEqual(res["offense"]["force_tech_bonus_damage"], 9400.0, delta=60.0)


class TestEngineContextDirtyFighting(unittest.TestCase):
    """Engine data the estimator reads for a dual-wield Tech spec (it was silently empty before 2026-12-22)."""

    TICK_VITAL_SHOT = 5241
    TICK_VITAL_SHOT_MASTERY = 5718

    def _fight(self) -> ParsedFight:
        debuffs = {"Operation Debuffs": 1}
        hits: list[HitRecord] = []
        for i in range(24):
            surge = i % 3 == 2
            hits.append(HitRecord(
                t=i * 2.6, ability="Vital Shot",
                dmg=self.TICK_VITAL_SHOT_MASTERY if surge else self.TICK_VITAL_SHOT,
                raw_dmg=0, is_crit=False, is_miss=False, dtype="internal", hp_pct=0.8, sub30=False,
                pbuffs=({"Mastery Surge": 1} if surge else {}), tdebuffs=dict(debuffs),
            ))
        for i in range(4):
            hits.append(HitRecord(
                t=1.0 + i, ability="Dirty Blast", dmg=0, raw_dmg=0, is_crit=False, is_miss=True,
                dtype="energy", hp_pct=0.8, sub30=False, pbuffs={}, tdebuffs=dict(debuffs),
            ))
        return ParsedFight(
            source_path="<df>", source_format="synthetic", player_name="Slinger",
            discipline="Gunslinger / Dirty Fighting", duration=65.0, target_name="Dummy",
            target_max_hp=10_000_000, hits=hits, gcd_histogram={1.3: 20},
        )

    def test_blueprint_effects_and_actions_are_read(self):
        ctx = build_engine_context(self._fight(), 85)
        self.assertIsNotNone(ctx)
        self.assertIn("Dirty Blast", ctx["offhand_abilities"])
        self.assertAlmostEqual(ctx["fixed_damage_meta"]["Vital Shot"]["coeff"], 0.3075, places=4)

    def test_class_buffs_reach_the_engine_player(self):
        ctx = build_engine_context(self._fight(), 85)
        self.assertAlmostEqual(ctx["bonus_damage_multiplier"], 1.05, places=4)

    def test_pre_pull_operation_debuffs_count(self):
        fight = self._fight()
        self.assertNotIn("Operation Debuffs", fight.observed_debuffs)
        with_debuff = build_engine_context(fight, 85)["fixed_damage_meta"]["Vital Shot"]["total_mult"]
        for h in fight.hits:
            h.tdebuffs.clear()
        without = build_engine_context(fight, 85)["fixed_damage_meta"]["Vital Shot"]["total_mult"]
        self.assertGreater(with_debuff, without)

    def test_multiplier_is_measured_and_offhand_misses_excluded(self):
        res = estimate_stats(self._fight(), level_override=85, relic_proc_override=5988.0)
        self.assertEqual(res["offense"]["bonus_damage_multiplier_method"], "measured")
        self.assertAlmostEqual(res["offense"]["bonus_damage_multiplier"], 1.10, places=4)
        self.assertAlmostEqual(res["offense"]["force_tech_bonus_damage"], 13037.0, delta=40.0)
        self.assertEqual(res["accuracy"]["excluded_offhand_misses"], 4)

    def test_implausible_measurement_falls_back_to_the_engine(self):
        # Operation Debuffs applied before the log started: never seen, so the measured value is ~12% too high.
        fight = self._fight()
        for h in fight.hits:
            h.tdebuffs.clear()
        res = estimate_stats(fight, level_override=85, relic_proc_override=5988.0)
        self.assertEqual(res["offense"]["bonus_damage_multiplier_method"], "engine")
        self.assertAlmostEqual(res["offense"]["bonus_damage_multiplier"], 1.05, places=4)

    def test_help_renders(self):
        with contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit) as cm:
            estimator_main(["--help"])
        self.assertEqual(cm.exception.code, 0)
        self.assertIn("+1% Legacy", out.getvalue())

    def test_blueprint_zero_variance_works_with_single_hit_pair_and_excludes_variable(self):
        # Creeping Terror has only 1 normal + 1 crit hit (empirical detector would miss it),
        # while Eradicate is variable (shp_min != shp_max) even though its DoT "Crushed (Eradicate)" is fixed.
        hits = [
            HitRecord(t=1.0, ability="Creeping Terror", dmg=10000, raw_dmg=10000, is_crit=False, is_miss=False,
                      dtype="internal", hp_pct=0.90, sub30=False, pbuffs={}, tdebuffs={}),
            HitRecord(t=3.6, ability="Creeping Terror", dmg=16224, raw_dmg=16224, is_crit=True, is_miss=False,
                      dtype="internal", hp_pct=0.89, sub30=False, pbuffs={}, tdebuffs={}),
            HitRecord(t=5.0, ability="Eradicate", dmg=20000, raw_dmg=20000, is_crit=False, is_miss=False,
                      dtype="kinetic", hp_pct=0.88, sub30=False, pbuffs={}, tdebuffs={}),
            HitRecord(t=6.0, ability="Crushed (Eradicate)", dmg=6500, raw_dmg=6500, is_crit=False, is_miss=False,
                      dtype="kinetic", hp_pct=0.87, sub30=False, pbuffs={}, tdebuffs={}),
        ]
        fight = ParsedFight(
            source_path="<bp_zv>", source_format="synthetic", player_name="Sin",
            discipline="Assassin / Hatred", duration=10.0, target_name="Dummy",
            target_max_hp=10_000_000, hits=hits,
        )
        self.assertEqual(detect_zero_variance_abilities(hits), set())
        res = estimate_stats(fight, level_override=85, use_engine=True)
        self.assertEqual(res["meta"]["zero_variance_source"], "engine_blueprints")
        self.assertIn("Creeping Terror", res["meta"]["zero_variance_abilities"])
        self.assertIn("Crushed (Eradicate)", res["meta"]["zero_variance_abilities"])
        self.assertNotIn("Eradicate", res["meta"]["zero_variance_abilities"])
        self.assertAlmostEqual(res["crit"]["base_crit_multiplier_pct"], 62.24, delta=0.05)

    def test_generalized_crit_buff_supercrit_inversion_recklessness(self):
        # Verify +60% Recklessness (from the Madness blueprints: direct Force attacks only)
        # inverts pre-buff crit chance p = 55.0% when p + 0.60 = 115.0% supercrits.
        c0 = 0.65  # base crit mult 1.65x
        base = 10000.0
        crit_no_reck = int(round(base * (1.0 + c0)))                # 16500
        crit_with_reck = int(round(base * (1.0 + c0 * (0.55 + 0.60))))  # 17475
        hits = [
            HitRecord(t=1.0, ability="Force Storm", dmg=int(base), raw_dmg=int(base), is_crit=False, is_miss=False,
                      dtype="energy", hp_pct=0.90, sub30=False, pbuffs={}, tdebuffs={}),
            HitRecord(t=4.0, ability="Force Storm", dmg=crit_no_reck, raw_dmg=crit_no_reck, is_crit=True, is_miss=False,
                      dtype="energy", hp_pct=0.89, sub30=False, pbuffs={}, tdebuffs={}),
            HitRecord(t=7.0, ability="Force Storm", dmg=crit_with_reck, raw_dmg=crit_with_reck, is_crit=True, is_miss=False,
                      dtype="energy", hp_pct=0.88, sub30=False, pbuffs={"Recklessness": 2}, tdebuffs={}),
        ]
        fight = ParsedFight(
            source_path="<reck>", source_format="synthetic", player_name="Sin",
            discipline="Sorcerer / Madness", duration=10.0, target_name="Dummy",
            target_max_hp=10_000_000, hits=hits, observed_buffs=Counter({"Recklessness": 1}),
        )
        res = estimate_stats(fight, level_override=85, use_engine=True)
        self.assertEqual(res["crit"]["autocrit_buff"], "Recklessness")
        self.assertAlmostEqual(res["crit"]["pre_autocrit_crit_chance_pct"], 55.0, delta=0.2)

    def test_per_hit_active_effects_disambiguate_and_invert_mastery_without_ms(self):
        # Hatred Assassin DoT with Languishing Lashes (+20%), Escalating Terror (+25%), Befall (+20%) = +65% active CC.
        # Sheet CC = 35.9% (5 + 5 + 1 + 11.24% crit + 13.66% mastery -> ~24600 buffed Mastery) -> p = 100.9%.
        # No Mastery Surge at all: Mastery is inverted directly from supercrit sheet crit!
        c0 = 0.62235
        base = 10000.0
        pb_dot = {"Languishing Lashes": 1, "Escalating Terror": 1}
        td_dot = {"Befall": 1, "Operation Debuffs": 1}
        hits = [
            # Non-supercrit normal/crit on Lightning Charge (no DoT crit buffs) to pin C0 = 62.235%
            HitRecord(t=1.0, ability="Lightning Charge", dmg=10000, raw_dmg=10000, is_crit=False, is_miss=False,
                      dtype="energy", hp_pct=0.90, sub30=False, pbuffs={}, tdebuffs={"Operation Debuffs": 1}),
            HitRecord(t=2.0, ability="Lightning Charge", dmg=16224, raw_dmg=16224, is_crit=True, is_miss=False,
                      dtype="energy", hp_pct=0.89, sub30=False, pbuffs={}, tdebuffs={"Operation Debuffs": 1}),
            # Supercrit Shadowcraft ON/OFF on Crushed (Eradicate) with +65% active DoT crit bonuses
            HitRecord(t=3.0, ability="Crushed (Eradicate)", dmg=int(round(base * (1.0 + c0 * 1.009))), raw_dmg=16280,
                      is_crit=True, is_miss=False, dtype="kinetic", hp_pct=0.88, sub30=False,
                      pbuffs=dict(pb_dot), tdebuffs=dict(td_dot)),
            HitRecord(t=4.0, ability="Crushed (Eradicate)", dmg=int(round(base * (1.0 + c0 * 2.009))), raw_dmg=22503,
                      is_crit=True, is_miss=False, dtype="kinetic", hp_pct=0.87, sub30=False,
                      pbuffs={**pb_dot, "Shadowcraft": 1}, tdebuffs=dict(td_dot)),
        ]
        fight = ParsedFight(
            source_path="<active_eff>", source_format="synthetic", player_name="Sin",
            discipline="Assassin / Hatred", duration=10.0, target_name="Dummy",
            target_max_hp=10_000_000, hits=hits,
            observed_buffs=Counter({"Languishing Lashes": 2, "Escalating Terror": 2, "Shadowcraft": 1}),
            observed_debuffs=Counter({"Befall": 2, "Operation Debuffs": 4}),
        )
        res = estimate_stats(fight, level_override=85, use_engine=True)
        self.assertAlmostEqual(res["crit"]["active_bonus_crit_chance_pct"], 65.0, delta=0.1)
        self.assertAlmostEqual(res["crit"]["sheet_crit_from_supercrit_pct"], 35.9, delta=0.2)
        self.assertEqual(res["offense"]["mastery_method"], "supercrit_sheet_crit_inversion")
        self.assertAlmostEqual(res["offense"]["mastery_buffed"], 24600, delta=450)

    def test_phase1_recursive_fortune_without_mastery_surge(self):
        # Same Hatred Assassin supercrit setup as above, but with +5% Fortune guild perk:
        # Sheet CC = 40.9% (35.9% + 5.0% Fortune) -> p = 105.9% (205.9% under Shadowcraft).
        # Without Fortune, inverting Mastery explodes past the IR 380 cap (~25.7k); recursive
        # Phase 1 Fortune detection snaps unbuffed Mastery cleanly back inside the legal box.
        c0 = 0.62235
        base = 10000.0
        pb_dot = {"Languishing Lashes": 1, "Escalating Terror": 1}
        td_dot = {"Befall": 1, "Operation Debuffs": 1}
        hits = [
            HitRecord(t=1.0, ability="Lightning Charge", dmg=10000, raw_dmg=10000, is_crit=False, is_miss=False,
                      dtype="energy", hp_pct=0.90, sub30=False, pbuffs={}, tdebuffs={"Operation Debuffs": 1}),
            HitRecord(t=2.0, ability="Lightning Charge", dmg=16224, raw_dmg=16224, is_crit=True, is_miss=False,
                      dtype="energy", hp_pct=0.89, sub30=False, pbuffs={}, tdebuffs={"Operation Debuffs": 1}),
            HitRecord(t=3.0, ability="Crushed (Eradicate)", dmg=int(round(base * (1.0 + c0 * 1.059))), raw_dmg=16591,
                      is_crit=True, is_miss=False, dtype="kinetic", hp_pct=0.88, sub30=False,
                      pbuffs=dict(pb_dot), tdebuffs=dict(td_dot)),
            HitRecord(t=4.0, ability="Crushed (Eradicate)", dmg=int(round(base * (1.0 + c0 * 2.059))), raw_dmg=22814,
                      is_crit=True, is_miss=False, dtype="kinetic", hp_pct=0.87, sub30=False,
                      pbuffs={**pb_dot, "Shadowcraft": 1}, tdebuffs=dict(td_dot)),
        ]
        fight = ParsedFight(
            source_path="<fortune_no_ms>", source_format="synthetic", player_name="Sin",
            discipline="Assassin / Hatred", duration=10.0, target_name="Dummy",
            target_max_hp=10_000_000, hits=hits,
            observed_buffs=Counter({"Languishing Lashes": 2, "Escalating Terror": 2, "Shadowcraft": 1}),
            observed_debuffs=Counter({"Befall": 2, "Operation Debuffs": 4}),
        )
        res = estimate_stats(fight, level_override=85, use_engine=True)
        self.assertEqual(res["stage2_budget_check"]["fortune_inference"], "inferred_fortune_5pct")
        self.assertAlmostEqual(res["crit"]["sheet_crit_chance_pct"], 40.9, delta=0.2)
        self.assertEqual(res["offense"]["mastery_method"], "supercrit_sheet_crit_inversion")
        self.assertAlmostEqual(res["offense"]["mastery_buffed"], 24600, delta=450)

    def test_engine_normal_hit_bd_uses_per_hit_active_modifiers(self):
        # Verify engine_base_damage_normal_hits evaluates per-hit modifiers (e.g. sub30 execute
        # bonus 1.75x vs static 1.40x on Crushed (Eradicate)) instead of static fixed_damage_meta,
        # recovering exact Force Bonus Damage (~12500) even when all normal hits occur below 30% HP.
        stub_fight = ParsedFight(
            source_path="<bd_per_hit>", source_format="synthetic", player_name="Sin",
            discipline="Assassin / Hatred", duration=10.0, target_name="Dummy",
            target_max_hp=10_000_000, hits=[],
            observed_debuffs=Counter({"Operation Debuffs": 4}),
        )
        eng = build_engine_context(stub_fight, 85)
        self.assertIsNotNone(eng)
        curves = load_level_curves(85)
        meta = eng["fixed_damage_meta"]["Crushed (Eradicate)"]
        td = {"Operation Debuffs": 1}
        hm = evaluate_hit_modifiers(eng, "Crushed (Eradicate)", True, {}, td)
        self.assertIsNotNone(hm)
        self.assertGreater(hm["total_multiplier"], meta["total_mult"] * 1.20)  # sub30 execute bonus active
        bd_true = 12500.0
        dmg_tick = int(round((meta["shp"] * curves["std_health"] + meta["coeff"] * bd_true) * hm["total_multiplier"] * hm["mit"]))
        hits = [
            HitRecord(t=float(i + 1), ability="Crushed (Eradicate)", dmg=dmg_tick, raw_dmg=dmg_tick,
                      is_crit=False, is_miss=False, dtype="kinetic", hp_pct=0.20, sub30=True,
                      pbuffs={}, tdebuffs=dict(td))
            for i in range(4)
        ]
        fight = ParsedFight(
            source_path="<bd_per_hit>", source_format="synthetic", player_name="Sin",
            discipline="Assassin / Hatred", duration=10.0, target_name="Dummy",
            target_max_hp=10_000_000, hits=hits,
            observed_debuffs=Counter({"Operation Debuffs": 4}),
        )
        res = estimate_stats(fight, level_override=85, use_engine=True)
        self.assertEqual(res["offense"]["bonus_damage_method"], "engine_base_damage_normal_hits")
        self.assertAlmostEqual(res["offense"]["force_tech_bonus_damage"], bd_true, delta=30.0)

    def test_evaluate_hit_modifiers_applies_dynamic_armor_penetration(self):
        # Verify dynamic player-stat buffs (Penetrating Death: +12.5% armor pen/stack via STAT_cbt_armor_penetration)
        # update handle_mitigation in evaluate_hit_modifiers and cleanly restore player state afterward.
        stub_fight = ParsedFight(
            source_path="<arpen>", source_format="synthetic", player_name="Sin",
            discipline="Assassin / Hatred", duration=10.0, target_name="Dummy",
            target_max_hp=10_000_000, hits=[],
            observed_buffs=Counter({"Penetrating Death": 4}),
            observed_debuffs=Counter({"Operation Debuffs": 4}),
        )
        eng = build_engine_context(stub_fight, 85)
        self.assertIsNotNone(eng)
        hm_base = evaluate_hit_modifiers(eng, "Crushed (Eradicate)", False, {}, {"Operation Debuffs": 1})
        hm_pd1 = evaluate_hit_modifiers(eng, "Crushed (Eradicate)", False, {"Penetrating Death": 1}, {"Operation Debuffs": 1})
        hm_pd2 = evaluate_hit_modifiers(eng, "Crushed (Eradicate)", False, {"Penetrating Death": 2}, {"Operation Debuffs": 1})
        self.assertIsNotNone(hm_base)
        self.assertIsNotNone(hm_pd1)
        self.assertIsNotNone(hm_pd2)
        self.assertAlmostEqual(hm_base["bonus_armor_pen"], 0.0, places=4)
        self.assertAlmostEqual(hm_pd1["bonus_armor_pen"], 0.125, places=4)
        self.assertAlmostEqual(hm_pd2["bonus_armor_pen"], 0.25, places=4)
        self.assertGreater(hm_pd1["mit"], hm_base["mit"] * 1.04)
        self.assertGreater(hm_pd2["mit"], hm_pd1["mit"] * 1.04)
        # Ensure base player Armor Penetration was cleanly restored after evaluation
        self.assertAlmostEqual(eng["_player"].stats.get("Armor Penetration", 0.0), 0.0, places=4)

    def test_blueprint_alacrity_buffs_and_off_gcd_filtering(self):
        # Verify build_engine_context discovers off-GCD abilities (e.g. Recklessness) and temporary Alacrity bursts
        # (e.g. Polarity Shift on Lightning Sorcerer) + passive Alacrity, and _estimate_alacrity filters them out.
        sin_fight = ParsedFight(
            source_path="<offgcd>", source_format="synthetic", player_name="Sin",
            discipline="Assassin / Hatred", duration=30.0, target_name="Dummy",
            target_max_hp=10_000_000,
            hits=[
                # 14 clean 3.0s ticks at 15.4% Alacrity (2.60s interval) + 6 burst ticks under Polarity Shift (2.20s)
                *[HitRecord(t=1.0 + i * 2.60, ability="Creeping Terror", dmg=10000, raw_dmg=10000,
                            is_crit=False, is_miss=False, dtype="internal", hp_pct=0.90, sub30=False,
                            pbuffs={}, tdebuffs={"Operation Debuffs": 1}) for i in range(14)],
                *[HitRecord(t=40.0 + i * 2.20, ability="Creeping Terror", dmg=10000, raw_dmg=10000,
                            is_crit=False, is_miss=False, dtype="internal", hp_pct=0.80, sub30=False,
                            pbuffs={"Polarity Shift": 1}, tdebuffs={"Operation Debuffs": 1}) for i in range(6)],
            ],
            ability_casts=[
                (1.00, "Death Field"),
                (1.25, "Recklessness"),     # off-GCD ability splitting a 1.30s GCD!
                (2.30, "Creeping Terror"),
                (3.60, "Discharge"),
                (3.85, "Recklessness"),     # off-GCD ability splitting a 1.30s GCD!
                (4.90, "Eradicate"),
                (6.20, "Execution"),
                (7.50, "Leeching Strike"),
            ],
        )
        eng_sin = build_engine_context(sin_fight, 85)
        self.assertIsNotNone(eng_sin)
        self.assertIn("Recklessness", eng_sin["off_gcd_abilities"])
        res = estimate_stats(sin_fight, level_override=85, use_engine=True)
        self.assertAlmostEqual(res["alacrity"]["gcd_mode"], 1.30, delta=0.02)
        self.assertAlmostEqual(res["alacrity"]["total_alacrity_pct"], 15.38, delta=0.3)

        # Lightning Sorcerer: Polarity Shift + Focal Lightning discovered from blueprints
        sorc_fight = ParsedFight(
            source_path="<sorc>", source_format="synthetic", player_name="Sorc",
            discipline="Sorcerer / Lightning", duration=10.0, target_name="Dummy",
            target_max_hp=10_000_000, hits=[],
        )
        eng_sorc = build_engine_context(sorc_fight, 85)
        self.assertIsNotNone(eng_sorc)
        self.assertIn("Polarity Shift", eng_sorc["alacrity_buffs"])
        self.assertIn("Polarity Shift", eng_sorc["off_gcd_abilities"])

        # Arsenal Mercenary: passive +3% Alacrity (High Velocity Gas Cylinder via instant_reduction_bonus)
        merc_fight = ParsedFight(
            source_path="<merc>", source_format="synthetic", player_name="Merc",
            discipline="Mercenary / Arsenal", duration=10.0, target_name="Dummy",
            target_max_hp=10_000_000, hits=[],
        )
        eng_merc = build_engine_context(merc_fight, 85)
        self.assertIsNotNone(eng_merc)
        self.assertAlmostEqual(eng_merc["passive_alacrity"], 0.03, delta=0.002)

    def test_adrenal_calibrated_intermediate_relic_and_crit_window(self):
        # Verify IR 374 intermediate relic (5440) is calibrated directly from Attack Adrenal + Mastery Surge
        # (not snapped to 5988), analytic invert_dr_delta is exact, and crit rating_window tightly brackets truth.
        fight = _make_synthetic_fight(
            level=85, relic_proc=5440.0, crit_rating=2900.0, alac_rating=5800.0,
            mastery_unbuffed=23200.0, power_plus_fp=30000.0, reported_ir=374,
        )
        res = estimate_stats(fight, level_override=85, use_engine=False)
        self.assertIn("adrenal_calibrated_relic", res["meta"]["level_inference_source"])
        self.assertAlmostEqual(res["meta"]["relic_proc_used"], 5440.0, delta=25.0)
        win = res["crit"]["rating_window"]
        self.assertIsNotNone(win)
        self.assertLessEqual(win[0], 2900)
        self.assertGreaterEqual(win[1], 2900)
        self.assertLessEqual(win[1] - win[0], 40)

        # Analytic invert_dr_delta machine-precision check
        curves = load_level_curves(85)
        m_div, m_cap = curves["mastery"]
        dp = calc_dr(24500.0 + 5712.0, m_cap, m_div, 85) - calc_dr(24500.0, m_cap, m_div, 85)
        self.assertAlmostEqual(invert_dr_delta(dp, 5712.0, m_cap, m_div, 85), 24500.0, places=6)

    def test_multipath_supercrit_mastery_surge_under_autocrit_window(self):
        # Verify multi-path supercrit MS contrast (base -> Shadowcraft+MS divided by B) recovers Mastery
        # even when no direct (Shadowcraft -> Shadowcraft+MS) pair exists on the same ability.
        curves = load_level_curves(85)
        c_div, c_cap = curves["crit"]
        m_div, m_cap = curves["mastery"]
        std_h = curves["std_health"]
        c0 = 0.50 + 0.01 + calc_dr(2900.0, c_cap, c_div, 85)
        m_buf = 24500.0
        m_cc = calc_dr(m_buf, m_cap, m_div, 85)
        p_sheet = 0.05 + 0.05 + 0.01 + calc_dr(2900.0, c_cap, c_div, 85) + m_cc
        proc = 5988.0
        d_m = proc * 1.05
        dp_ms = calc_dr(m_buf + d_m, m_cap, m_div, 85) - m_cc
        bd = 12500.0
        coeff, shp = 1.0, 0.10
        base_n = coeff * bd + shp * std_h
        base_ms = coeff * (bd + d_m * 0.20 * 1.05) + shp * std_h
        # Ability A: normal, crit, crit+MS (gives C0 and L), crit+Shadowcraft (gives B)
        # Ability B: crit (base) and crit+Shadowcraft+MS ONLY (no Shadowcraft-alone on B -> forces Path 2!)
        p_over = p_sheet + 1.0
        hits = [
            HitRecord(t=1.0, ability="Dot A", dmg=int(round(base_n)), raw_dmg=int(round(base_n)),
                      is_crit=False, is_miss=False, dtype="internal", hp_pct=0.90, sub30=False, pbuffs={}, tdebuffs={}),
            HitRecord(t=2.0, ability="Dot A", dmg=int(round(base_n)), raw_dmg=int(round(base_n)),
                      is_crit=False, is_miss=False, dtype="internal", hp_pct=0.90, sub30=False, pbuffs={}, tdebuffs={}),
            HitRecord(t=3.0, ability="Dot A", dmg=int(round(base_n * (1.0 + c0))), raw_dmg=int(round(base_n * (1.0 + c0))),
                      is_crit=True, is_miss=False, dtype="internal", hp_pct=0.90, sub30=False, pbuffs={}, tdebuffs={}),
            HitRecord(t=4.0, ability="Dot A", dmg=int(round(base_ms * (1.0 + c0))), raw_dmg=int(round(base_ms * (1.0 + c0))),
                      is_crit=True, is_miss=False, dtype="internal", hp_pct=0.90, sub30=False, pbuffs={"Mastery Surge": 1}, tdebuffs={}),
            HitRecord(t=5.0, ability="Dot A", dmg=int(round(base_n * (1.0 + c0 * p_over))), raw_dmg=int(round(base_n * (1.0 + c0 * p_over))),
                      is_crit=True, is_miss=False, dtype="internal", hp_pct=0.90, sub30=False, pbuffs={"Shadowcraft": 1}, tdebuffs={}),
            # Ability B: base crit and Shadowcraft+MS crit (only Path 2 can extract U!)
            HitRecord(t=6.0, ability="Dot B", dmg=int(round(base_n * (1.0 + c0))), raw_dmg=int(round(base_n * (1.0 + c0))),
                      is_crit=True, is_miss=False, dtype="internal", hp_pct=0.90, sub30=False, pbuffs={}, tdebuffs={}),
            HitRecord(t=7.0, ability="Dot B", dmg=int(round(base_n * (1.0 + c0))), raw_dmg=int(round(base_n * (1.0 + c0))),
                      is_crit=True, is_miss=False, dtype="internal", hp_pct=0.90, sub30=False, pbuffs={}, tdebuffs={}),
            HitRecord(t=8.0, ability="Dot B", dmg=int(round(base_ms * (1.0 + c0 * (p_over + dp_ms)))), raw_dmg=int(round(base_ms * (1.0 + c0 * (p_over + dp_ms)))),
                      is_crit=True, is_miss=False, dtype="internal", hp_pct=0.90, sub30=False, pbuffs={"Shadowcraft": 1, "Mastery Surge": 1}, tdebuffs={}),
        ]
        fight = ParsedFight(
            source_path="<mp_ms>", source_format="synthetic", player_name="Tester",
            discipline="", duration=10.0, target_name="Dummy", target_max_hp=10_000_000,
            hits=hits, observed_buffs=Counter({"Shadowcraft": 2, "Mastery Surge": 2}),
        )
        res = estimate_stats(fight, level_override=85, relic_proc_override=5988.0, use_engine=False)
        self.assertEqual(res["offense"]["mastery_method"], "mastery_surge_supercrit_shift")
        self.assertAlmostEqual(res["offense"]["mastery_buffed"], m_buf, delta=400)

    def test_engine_calibrates_mixed_sub_tier_relics_without_adrenal(self):
        # Verify mixed early-L85 relics (MS=4220 + PS=4630) with NO Attack Adrenal are calibrated
        # independently from engine zero-variance normal hits instead of defaulting to 5988.
        stub = ParsedFight(
            source_path="<mixed_relics>", source_format="synthetic", player_name="Sniper",
            discipline="Sniper / Virulence", duration=30.0, target_name="Dummy",
            target_max_hp=10_000_000, hits=[],
            observed_debuffs=Counter({"Operation Debuffs": 10}),
        )
        eng = build_engine_context(stub, 85)
        self.assertIsNotNone(eng)
        curves = load_level_curves(85)
        std_h = curves["std_health"]
        meta = eng["fixed_damage_meta"]["Corrosive Dart"]
        hm = evaluate_hit_modifiers(eng, "Corrosive Dart", False, {}, {"Operation Debuffs": 1})
        mult = hm["mit"] * hm["total_multiplier"]
        bd_true = 10000.0
        bd_mult = eng["bonus_damage_multiplier"]  # 1.05
        ms_proc_true = 4220.0
        ps_proc_true = 4630.0
        c0 = 0.6268

        def _tick(bd_val: float, crit: bool) -> int:
            raw = (meta["shp"] * std_h + meta["coeff"] * bd_val) * mult
            return int(round(raw * (1.0 + c0 if crit else 1.0)))

        td = {"Operation Debuffs": 1}
        hits = [
            *[HitRecord(t=float(i + 1), ability="Corrosive Dart", dmg=_tick(bd_true, False), raw_dmg=_tick(bd_true, False),
                        is_crit=False, is_miss=False, dtype="internal", hp_pct=0.90, sub30=False, pbuffs={}, tdebuffs=dict(td)) for i in range(4)],
            *[HitRecord(t=float(i + 5), ability="Corrosive Dart", dmg=_tick(bd_true, True), raw_dmg=_tick(bd_true, True),
                        is_crit=True, is_miss=False, dtype="internal", hp_pct=0.88, sub30=False, pbuffs={}, tdebuffs=dict(td)) for i in range(4)],
            *[HitRecord(t=float(i + 10), ability="Corrosive Dart", dmg=_tick(bd_true + ms_proc_true * 1.05 * 0.20 * bd_mult, True),
                        raw_dmg=0, is_crit=True, is_miss=False, dtype="internal", hp_pct=0.85, sub30=False,
                        pbuffs={"Mastery Surge": 1}, tdebuffs=dict(td)) for i in range(4)],
            *[HitRecord(t=float(i + 15), ability="Corrosive Dart", dmg=_tick(bd_true + ps_proc_true * 0.23 * bd_mult, False),
                        raw_dmg=0, is_crit=False, is_miss=False, dtype="internal", hp_pct=0.82, sub30=False,
                        pbuffs={"Power Surge": 1}, tdebuffs=dict(td)) for i in range(4)],
        ]
        fight = ParsedFight(
            source_path="<mixed_relics>", source_format="synthetic", player_name="Sniper",
            discipline="Sniper / Virulence", duration=30.0, target_name="Dummy",
            target_max_hp=10_000_000, hits=hits,
            observed_buffs=Counter({"Mastery Surge": 4, "Power Surge": 4}),
            observed_debuffs=Counter({"Operation Debuffs": 16}),
        )
        res = estimate_stats(fight, level_override=85, use_engine=True)
        self.assertIn("engine_calibrated_relics", res["meta"]["level_inference_source"])
        self.assertEqual(res["meta"]["ms_relic_proc_used"], 4220.0)
        self.assertAlmostEqual(res["meta"]["ps_relic_proc_used"], ps_proc_true, delta=35.0)
        self.assertAlmostEqual(res["offense"]["force_tech_bonus_damage"], bd_true, delta=35.0)

    def test_spurious_low_mastery_supercrit_cluster_is_rejected(self):
        # Verify a noisy secondary Mastery Surge cluster (+1.5% jump -> ~400-5600 unbuffed Mastery)
        # is rejected by MIN_PLAUSIBLE_MASTERY_UNBUFFED instead of reporting bogus Mastery.
        hits = [
            HitRecord(t=1.0, ability="Dot A", dmg=10000, raw_dmg=10000, is_crit=False, is_miss=False,
                      dtype="internal", hp_pct=0.90, sub30=False, pbuffs={}, tdebuffs={"DebuffA": 1}),
            HitRecord(t=2.0, ability="Dot A", dmg=10000, raw_dmg=10000, is_crit=False, is_miss=False,
                      dtype="internal", hp_pct=0.90, sub30=False, pbuffs={}, tdebuffs={"DebuffA": 1}),
            HitRecord(t=3.0, ability="Dot A", dmg=16017, raw_dmg=16017, is_crit=True, is_miss=False,
                      dtype="internal", hp_pct=0.90, sub30=False, pbuffs={}, tdebuffs={"DebuffA": 1}),
            HitRecord(t=4.0, ability="Dot A", dmg=int(round(16017 * 1.0775)), raw_dmg=17258, is_crit=True, is_miss=False,
                      dtype="internal", hp_pct=0.90, sub30=False, pbuffs={"Mastery Surge": 1}, tdebuffs={"DebuffA": 1}),
            # Noisy second state (+1.45% higher MS ratio -> would invert to ~5600 unbuffed Mastery without guard)
            HitRecord(t=5.0, ability="Dot B", dmg=10000, raw_dmg=10000, is_crit=False, is_miss=False,
                      dtype="internal", hp_pct=0.80, sub30=False, pbuffs={}, tdebuffs={"DebuffB": 1}),
            HitRecord(t=6.0, ability="Dot B", dmg=16017, raw_dmg=16017, is_crit=True, is_miss=False,
                      dtype="internal", hp_pct=0.80, sub30=False, pbuffs={}, tdebuffs={"DebuffB": 1}),
            HitRecord(t=7.0, ability="Dot B", dmg=int(round(16017 * 1.0931)), raw_dmg=17508, is_crit=True, is_miss=False,
                      dtype="internal", hp_pct=0.80, sub30=False, pbuffs={"Mastery Surge": 1}, tdebuffs={"DebuffB": 1}),
        ]
        fight = ParsedFight(
            source_path="<bogus_ms>", source_format="synthetic", player_name="Op",
            discipline="", duration=10.0, target_name="Dummy", target_max_hp=10_000_000,
            hits=hits, observed_buffs=Counter({"Mastery Surge": 2}),
        )
        res = estimate_stats(fight, level_override=85, relic_proc_override=5988.0, use_engine=False)
        self.assertIsNone(res["offense"]["mastery_buffed"])
        self.assertEqual(res["offense"]["mastery_method"], "none")

    def test_engine_modifier_pairing_collapses_irrelevant_raid_buffs_and_separates_stacking_dots(self):
        # In an 8-man raid, every tick carries a unique combination of healer HoTs and other raiders' DoTs.
        # Naive string _buff_sig produces 0 pairs; engine-evaluated modifier pairing collapses irrelevant
        # buffs/debuffs while keeping stacking DoTs (Bleeding (Deadly Saber) 1x vs 3x) separated.
        curves = load_level_curves(85)
        c_div, c_cap = curves["crit"]
        crit_true = 6238.0
        # Annihilation passive bleed crit dmg is +5% (0.05) + 1% companion + 50% base
        stub = ParsedFight(
            source_path="<anni>", source_format="synthetic", player_name="Mara",
            discipline="Marauder / Annihilation", duration=20.0, target_name="Boss",
            target_max_hp=50_000_000, hits=[],
        )
        eng = build_engine_context(stub, 85)
        self.assertIsNotNone(eng)
        hm = evaluate_hit_modifiers(eng, "Bleeding (Deadly Saber)", False, {}, {})
        self.assertIsNotNone(hm)
        c_mult = 1.0 + 0.50 + 0.01 + hm["bonus_crit_modifier"] + calc_dr(crit_true, c_cap, c_div, 85)
        base_1x = 4577
        base_3x = base_1x * 3
        hits = [
            # 1-stack Deadly Saber normal & crit with completely different irrelevant HoTs & raid DoTs
            HitRecord(t=1.0, ability="Bleeding (Deadly Saber)", dmg=base_1x, raw_dmg=base_1x,
                      is_crit=False, is_miss=False, dtype="internal", hp_pct=0.90, sub30=False,
                      pbuffs={"Kolto Shell": 6, "Static Barrier": 1},
                      tdebuffs={"Bleeding (Deadly Saber)": 1, "Incendiary Missile": 1, "Weaken Mind": 1}),
            HitRecord(t=3.0, ability="Bleeding (Deadly Saber)", dmg=int(round(base_1x * c_mult)), raw_dmg=0,
                      is_crit=True, is_miss=False, dtype="internal", hp_pct=0.89, sub30=False,
                      pbuffs={"Kolto Pods": 1, "Progressive Scan": 1},
                      tdebuffs={"Bleeding (Deadly Saber)": 1, "Corrosive Dart": 1}),
            # 3-stack Deadly Saber normal & crit with yet another set of irrelevant buffs/debuffs
            HitRecord(t=5.0, ability="Bleeding (Deadly Saber)", dmg=base_3x, raw_dmg=base_3x,
                      is_crit=False, is_miss=False, dtype="internal", hp_pct=0.88, sub30=False,
                      pbuffs={"Roaming Mend": 1},
                      tdebuffs={"Bleeding (Deadly Saber)": 3, "Creeping Terror": 1}),
            HitRecord(t=7.0, ability="Bleeding (Deadly Saber)", dmg=int(round(base_3x * c_mult)), raw_dmg=0,
                      is_crit=True, is_miss=False, dtype="internal", hp_pct=0.87, sub30=False,
                      pbuffs={" Trauma Probe": 1, "Kolto Infusion": 1},
                      tdebuffs={"Bleeding (Deadly Saber)": 3, "Discharge": 1, "Scorch": 1}),
        ]
        fight = ParsedFight(
            source_path="<anni>", source_format="synthetic", player_name="Mara",
            discipline="Marauder / Annihilation", duration=20.0, target_name="Boss",
            target_max_hp=50_000_000, hits=hits,
        )
        # Without engine: 0 pairs because every hit has different buff/debuff names
        res_no_eng = estimate_stats(fight, level_override=85, use_engine=False)
        self.assertEqual(res_no_eng["crit"]["crit_normal_pairs"], 0)
        # With engine: 2 clean pairs (1-stack and 3-stack separated, HoTs/DoTs collapsed) -> exact Crit Rating!
        res_eng = estimate_stats(fight, level_override=85, use_engine=True)
        self.assertEqual(res_eng["crit"]["crit_normal_pairs"], 2)
        self.assertAlmostEqual(res_eng["crit"]["rating"], crit_true, delta=25.0)

    def test_gom_slug_alias_disciplines_resolve_in_engine(self):
        # Verify disciplines whose GOM file stem differs from display name resolve via tab_name/package_name.
        for disc, expected_token in (
            ("Powertech / Pyrotech", "firebug.json"),
            ("Shadow / Kinetic Combat", "combat.json"),
            ("Operative / Medicine", "medic.json"),
        ):
            f = ParsedFight(
                source_path="<alias>", source_format="synthetic", player_name="P",
                discipline=disc, duration=10.0, target_name="Dummy",
                target_max_hp=10_000_000, hits=[],
            )
            eng = build_engine_context(f, 85)
            self.assertIsNotNone(eng, msg=f"Failed to resolve {disc}")
            self.assertTrue(eng["discipline_file"].endswith(expected_token), msg=eng["discipline_file"])

    def test_stage2_discrete_mastery_power_solver_pins_ir380_and_skips_sub380(self):
        budget = load_stat_budget(85)
        # IR 380 DPS (Player 1-like: ~11414 tertiary, ~12527 BD) -> pins Versatile stim (~24530-24700 buffed Mastery)
        res_380 = solve_discrete_mastery_power(budget, min_tertiary=11414.0, force_bonus_damage=12527.0, bd_mult=1.05)
        self.assertIsNotNone(res_380)
        self.assertEqual(res_380["best_stim"], "versatile")
        self.assertGreaterEqual(res_380["best_mastery_buffed"], 24200)
        self.assertLessEqual(res_380["best_mastery_buffed"], 25000)
        self.assertGreaterEqual(res_380["best_power"], 18400)
        # Sub-380 / tank (low BD or low tertiary) -> returns None instead of fabricating IR 380 Mastery
        self.assertIsNone(solve_discrete_mastery_power(budget, min_tertiary=9870.0, force_bonus_damage=8488.0, bd_mult=1.05))
        self.assertIsNone(solve_discrete_mastery_power(budget, min_tertiary=8700.0, force_bonus_damage=12958.0, bd_mult=1.05))

    def test_tank_discipline_skips_dps_crit_fallback_and_zero_alac_zeal_is_unknown(self):
        # Tank spec with 0 Crit pairs must not print a bogus DPS Crit budget fallback
        tank_hits = [
            HitRecord(t=float(i) * 1.5, ability="Dark Charge", dmg=3000, raw_dmg=3000,
                      is_crit=False, is_miss=False, dtype="internal", hp_pct=0.90, sub30=False,
                      pbuffs={}, tdebuffs={})
            for i in range(1, 15)
        ]
        tank_fight = ParsedFight(
            source_path="<tank>", source_format="synthetic", player_name="Tank",
            discipline="Assassin / Darkness", duration=25.0, target_name="Boss",
            target_max_hp=10_000_000, hits=tank_hits,
            ability_casts=[(float(i) * 1.5, "Wither") for i in range(1, 12)],
        )
        res_tank = estimate_stats(tank_fight, level_override=85, use_engine=True)
        self.assertIsNone(res_tank["stage2_budget_check"]["crit_budget_fallback"])
        self.assertEqual(res_tank["stage2_budget_check"]["zeal_inference"], "unknown")

        # DPS spec with 0% Alacrity (sum_no_zeal == sum_zeal) must report zeal_inference == "unknown"
        dps_hits = [
            HitRecord(t=1.0, ability="Dot A", dmg=10000, raw_dmg=10000, is_crit=False, is_miss=False,
                      dtype="internal", hp_pct=0.90, sub30=False, pbuffs={}, tdebuffs={}),
            HitRecord(t=2.0, ability="Dot A", dmg=10000, raw_dmg=10000, is_crit=False, is_miss=False,
                      dtype="internal", hp_pct=0.90, sub30=False, pbuffs={}, tdebuffs={}),
            HitRecord(t=3.0, ability="Dot A", dmg=16000, raw_dmg=16000, is_crit=True, is_miss=False,
                      dtype="internal", hp_pct=0.90, sub30=False, pbuffs={}, tdebuffs={}),
            HitRecord(t=4.0, ability="Dot A", dmg=16000, raw_dmg=16000, is_crit=True, is_miss=False,
                      dtype="internal", hp_pct=0.90, sub30=False, pbuffs={}, tdebuffs={}),
        ]
        dps_fight = ParsedFight(
            source_path="<zero_alac>", source_format="synthetic", player_name="Dps",
            discipline="", duration=20.0, target_name="Dummy", target_max_hp=10_000_000,
            hits=dps_hits, ability_casts=[(float(i) * 1.5, "Shot") for i in range(1, 10)],
        )
        res_dps = estimate_stats(dps_fight, level_override=85, use_engine=False)
        self.assertEqual(res_dps["stage2_budget_check"]["zeal_inference"], "unknown")

    def test_variable_weapon_only_pull_requires_at_least_3_pairs(self):
        # Single variable-variance weapon pair (no zero-var abilities) must not report noisy Crit Rating
        hits = [
            HitRecord(t=1.0, ability="Snipe", dmg=10000, raw_dmg=10000, is_crit=False, is_miss=False,
                      dtype="energy", hp_pct=0.90, sub30=False, pbuffs={}, tdebuffs={}),
            HitRecord(t=2.5, ability="Snipe", dmg=10500, raw_dmg=10500, is_crit=False, is_miss=False,
                      dtype="energy", hp_pct=0.89, sub30=False, pbuffs={}, tdebuffs={}),
            HitRecord(t=4.0, ability="Snipe", dmg=16200, raw_dmg=16200, is_crit=True, is_miss=False,
                      dtype="energy", hp_pct=0.88, sub30=False, pbuffs={}, tdebuffs={}),
        ]
        fight = ParsedFight(
            source_path="<var_only>", source_format="synthetic", player_name="Sniper",
            discipline="Sniper / Marksmanship", duration=10.0, target_name="Dummy",
            target_max_hp=10_000_000, hits=hits,
        )
        res = estimate_stats(fight, level_override=85, use_engine=True)
        self.assertIsNone(res["crit"]["rating"])

    def test_raw_txt_multi_player_selection_and_same_ms_buff_consumption(self):
        sample = "\r\n".join([
            "[12:00:00.000] [@Alpha#1|(0,0,0,0)|(400000/400000)] [] [] [Event {1}: EnterCombat {2}]",
            "[12:00:00.100] [@Beta#2|(0,0,0,0)|(400000/400000)] [] [] [DisciplineChanged {3}: Assassin {4}/Hatred {5}] (380)",
            "[12:00:01.000] [@Beta#2|(0,0,0,0)|(400000/400000)] [=] [Hungering Blade {6}] [ApplyEffect {7}: Hungering Blade {6}] (3)",
            "[12:00:02.000] [@Beta#2|(0,0,0,0)|(400000/400000)] [=] [Hungering Blade {6}] [RemoveEffect {8}: Hungering Blade {6}]",
            "[12:00:02.000] [@Beta#2|(0,0,0,0)|(400000/400000)] [Boss {9}:1|(0,0,0,0)|(9900000/10000000)] [Leeching Strike {10}] [ApplyEffect {7}: Damage {11}] (50000* energy {12}) <50000>",
            "[12:00:05.000] [@Alpha#1|(0,0,0,0)|(400000/400000)] [] [] [Event {1}: ExitCombat {13}]",
        ]) + "\r\n"
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "raid.txt"
            p.write_text(sample, encoding="utf-8")
            players = list_txt_players(p, fight_index=1)
            self.assertEqual(players, ["Alpha", "Beta"])
            fight_beta = parse_raw_txt_log(p, fight_index=1, player_name="beta")
            self.assertEqual(fight_beta.player_name, "Beta")
            self.assertEqual(fight_beta.discipline, "Assassin / Hatred")
            self.assertEqual(len(fight_beta.hits), 1)
            self.assertEqual(fight_beta.hits[0].pbuffs.get("Hungering Blade"), 3)


class TestCritPairingAndComparison(unittest.TestCase):
    """Crit from matched ticks (2026-12-23): stray pairs, per-ability crit damage, unseen effects, fight comparison."""

    CRIT = 5429.0

    def _mult(self, extra: float = 0.0) -> float:
        div, cap = load_level_curves(85)["crit"]
        return 1.51 + calc_dr(self.CRIT, cap, div, 85) + extra

    def _fight(self, ticks, discipline="", stray=False, buffs=()) -> ParsedFight:
        """ticks: (ability, normal damage, extra crit damage). Eight states each, at 15.4% Alacrity."""
        hits: list[HitRecord] = []

        def add(ability, dmg, crit, state):
            hits.append(HitRecord(
                t=len(hits) * 2.6, ability=ability, dmg=round(dmg), raw_dmg=0, is_crit=crit, is_miss=False,
                dtype="internal", hp_pct=0.8, sub30=False, pbuffs={f"State {state}": 1, **{b: 1 for b in buffs}}, tdebuffs={},
            ))

        for ability, normal, extra in ticks:
            for state in range(8):
                for _ in range(2):
                    add(ability, normal, False, state)
                    add(ability, normal * self._mult(extra), True, state)
        if stray:  # one normal tick that had an untracked buff: ratio far too low
            add(ticks[0][0], 5740, False, 99)
            add(ticks[0][0], 8846, True, 99)
        return ParsedFight(
            source_path="<crit>", source_format="synthetic", player_name="@Tester", discipline=discipline,
            duration=len(hits) * 2.6, target_name="Boss", target_max_hp=10_000_000, hits=hits, gcd_histogram={1.3: 20},
        )

    def test_one_stray_pair_does_not_decide_the_crit_rating(self):
        res = estimate_stats(self._fight([("Dot A", 5241, 0.0)], stray=True), use_engine=False)
        self.assertAlmostEqual(res["crit"]["rating"], self.CRIT, delta=25)

    def test_talent_crit_damage_is_removed_per_ability(self):
        # Ordnance Expert (a flat talent bonus): +15% on Thermal Detonator only; Advanced Targeting (a logged buff): +10% on both.
        io = "Mercenary / Innovative Ordnance"
        both = [("Burning (Incendiary Missile)", 5724, 0.10), ("Burning (Thermal Detonator)", 11610, 0.25)]
        for ticks in (both, both[1:]):
            res = estimate_stats(self._fight(ticks, io, buffs=("Advanced Targeting",)))
            self.assertAlmostEqual(res["crit"]["rating"], self.CRIT, delta=25)

    def test_effect_up_all_fight_is_not_reported_as_crit_rating(self):
        res = estimate_stats(self._fight([("Dot A", 5241, 0.05)]), use_engine=False)
        self.assertIsNone(res["crit"]["rating"])
        cands = {c["assumed_passive_crit_dmg_pct"]: c["rating"] for c in res["crit"]["passive_surge_candidates"]}
        self.assertAlmostEqual(cands[5.0], self.CRIT, delta=25)

    @staticmethod
    def _result(label, crit, alacrity=15.4, cands=(), player="@Tester"):
        return {
            "label": label,
            "meta": {"player": player, "discipline": ""},
            "crit": {"rating": crit, "base_crit_multiplier_pct": 70.0,
                     "passive_surge_candidates": [{"assumed_passive_crit_dmg_pct": o, "rating": v} for o, v in cands]},
            "alacrity": {"total_alacrity_pct": alacrity, "rating_no_zeal": 5776, "rating_with_zeal": 3414},
        }

    def test_compare_warns_about_the_fight_that_disagrees(self):
        s = compare_fights([
            self._result("a", 5430), self._result("b", 5423), self._result("c", 3350, alacrity=11.9),
            self._result("d", None, cands=[(5.0, 5421), (10.0, 3355)]),
        ])[0]
        self.assertEqual((s["crit_rating"], s["crit_fights"], s["alacrity_fights"]), (5426, 2, 3))
        text = "\n".join(s["warnings"])
        self.assertIn("c: Crit Rating ~3350 disagrees", text)
        self.assertIn("c: Alacrity 11.90% disagrees", text)
        self.assertIn("d: fits the other fights' Crit Rating with an unseen +5% crit damage", text)
        self.assertEqual(len(s["warnings"]), 3)

    def test_compare_takes_no_side_without_a_majority(self):
        s = compare_fights([self._result("a", 5430), self._result("b", 3350)])[0]
        self.assertIsNone(s["crit_rating"])
        self.assertIn("no clear majority", s["warnings"][0])

    def test_compare_is_silent_when_fights_agree_and_keeps_players_apart(self):
        out = compare_fights([self._result("a", 5430), self._result("b", 5425),
                              self._result("c", 3000, player="@Other"), self._result("d", 3010, player="@Other")])
        self.assertEqual([(s["player"], s["warnings"]) for s in out], [("Tester", []), ("Other", [])])


class TestTier3InvisibleTreeInference(unittest.TestCase):
    """Tests for Tier 3 invisible skill-tree passive residual matching (Channels A, B, C + tie guard)."""

    def test_channel_a_infers_hungering_force_and_collapses_c0_spread(self):
        # Assassin / Hatred T43 Hungering Force adds +10% crit dmg to DoTs (Creeping Terror, Discharge)
        # but +0% to Lightning Charge, and emits no buff in the combat log.
        curves = load_level_curves(85)
        crit_div, crit_cap = curves["crit"]
        true_crit = 2836.0
        c0_base = 0.50 + 0.01 + calc_dr(true_crit, crit_cap, crit_div, 85)
        hits = []
        t = 0.0
        for ab, base_dmg, extra_cd in (("Creeping Terror", 6000, 0.10), ("Lightning Charge", 4000, 0.0)):
            for _ in range(6):
                t += 2.6
                hits.append(HitRecord(t=t, ability=ab, dmg=base_dmg, raw_dmg=base_dmg, is_crit=False, is_miss=False, dtype="internal", hp_pct=0.8, sub30=False, pbuffs={}, tdebuffs={}))
                t += 2.6
                cd = int(round(base_dmg * (1.0 + c0_base + extra_cd)))
                hits.append(HitRecord(t=t, ability=ab, dmg=cd, raw_dmg=cd, is_crit=True, is_miss=False, dtype="internal", hp_pct=0.8, sub30=False, pbuffs={}, tdebuffs={}))

        fight = ParsedFight(
            source_path="<tier3_ch_a>",
            source_format="synthetic",
            player_name="@Hatred",
            discipline="Assassin / Hatred",
            duration=t,
            target_name="Boss",
            target_max_hp=10_000_000,
            hits=hits,
            gcd_histogram={1.4: 25},
        )
        res = estimate_stats(fight, level_override=85, use_engine=True)
        inferred = res["meta"]["inferred_tree_choices"]
        self.assertEqual(len(inferred), 1)
        self.assertEqual(inferred[0]["tier"], "43")
        self.assertEqual(inferred[0]["name"], "Hungering Force")
        self.assertEqual(inferred[0]["channel"], "crit_damage_residual")
        self.assertAlmostEqual(res["crit"]["rating"], true_crit, delta=25)
        from tools.estimate_stats import format_report
        self.assertIn("Inferred Skill Tree: T43 Hungering Force", format_report(res))

    def test_channel_b_passive_alacrity_and_ambiguous_tie_guard(self):
        from unittest.mock import patch
        from tools.estimate_stats import _infer_invisible_tree_choices, load_stat_budget

        curves = load_level_curves(85)
        budget = load_stat_budget(85)
        fight = ParsedFight(source_path="<t3b>", source_format="synthetic", discipline="Assassin / Hatred", duration=60.0)
        eng = {
            "passive_alacrity": 0.0,
            "unresolved_tree_tiers": [
                {
                    "tier": "64",
                    "choices": [
                        {"slot": "1", "name": "Unrelated", "fqns": ["fqn.none"]},
                        {"slot": "2", "name": "Haste Passive", "fqns": ["fqn.haste3"]},
                    ],
                }
            ],
            "fixed_damage_meta": {},
        }
        stage2_overflow = {
            "leaderboard_feasible_no_zeal": False,
            "leaderboard_feasible_with_zeal": False,
        }
        alac_info = {"total_alacrity_pct": 18.5}

        def fake_load(_eng, fqns):
            if fqns == ["fqn.haste3"]:
                return {"effects": {}, "delta_alac": 0.05}
            return {"effects": {}, "delta_alac": 0.0}

        with patch("tools.estimate_stats._load_tree_choice_passive_effects", side_effect=fake_load):
            inferred = _infer_invisible_tree_choices(
                fight=fight, eng=eng, cn_pairs=[], crit_method="crit_normal_ratio",
                alacrity_info=alac_info, force_bonus_damage=None, bonus_damage_method="none",
                curves=curves, stat_budget=budget, acc_for_sum=2862.0, other_tert=6000.0,
                comp_surge=0.01, unconstrained_max_tert=11928.0, is_tank=False,
                passive_alacrity_override=0.0, crit_rating_est=5800.0, stage2=stage2_overflow,
                mastery_unbuffed=None, power_est=None,
            )
        self.assertEqual(len(inferred), 1)
        self.assertEqual(inferred[0]["name"], "Haste Passive")
        self.assertEqual(inferred[0]["channel"], "passive_alacrity_residual")

        # Ambiguous tie: both choices grant +5% passive Alacrity -> must select neither!
        def fake_load_tie(_eng, _fqns):
            return {"effects": {}, "delta_alac": 0.05}

        with patch("tools.estimate_stats._load_tree_choice_passive_effects", side_effect=fake_load_tie):
            tied = _infer_invisible_tree_choices(
                fight=fight, eng=eng, cn_pairs=[], crit_method="crit_normal_ratio",
                alacrity_info=alac_info, force_bonus_damage=None, bonus_damage_method="none",
                curves=curves, stat_budget=budget, acc_for_sum=2862.0, other_tert=6000.0,
                comp_surge=0.01, unconstrained_max_tert=11928.0, is_tank=False,
                passive_alacrity_override=0.0, crit_rating_est=5800.0, stage2=stage2_overflow,
                mastery_unbuffed=None, power_est=None,
            )
        self.assertEqual(tied, [])

    def test_channel_c_normal_hit_damage_residual(self):
        from unittest.mock import patch
        from tools.estimate_stats import _infer_invisible_tree_choices, load_stat_budget

        curves = load_level_curves(85)
        budget = load_stat_budget(85)
        bd = 12000.0
        coeff, shp = 0.50, 0.05
        base_dmg = (shp * curves["std_health"] + coeff * bd) * 1.0
        boosted_dmg = int(round(base_dmg * 1.10))  # +10% passive talent active in observed hits
        hits = [
            HitRecord(t=float(i * 3), ability="Dot X", dmg=boosted_dmg, raw_dmg=boosted_dmg, is_crit=False, is_miss=False, dtype="internal", hp_pct=0.8, sub30=False, pbuffs={}, tdebuffs={})
            for i in range(6)
        ]
        fight = ParsedFight(source_path="<t3c>", source_format="synthetic", discipline="Assassin / Hatred", duration=30.0, hits=hits)
        eng = {
            "passive_alacrity": 0.0,
            "unresolved_tree_tiers": [
                {
                    "tier": "23",
                    "choices": [
                        {"slot": "1", "name": "No Mod", "fqns": ["fqn.none"]},
                        {"slot": "2", "name": "Dot Boost 10%", "fqns": ["fqn.boost10"]},
                    ],
                }
            ],
            "fixed_damage_meta": {"Dot X": {"coeff": coeff, "shp": shp, "mit": 1.0, "total_mult": 1.0}},
            "_base_player_effects": {},
        }

        def fake_load(_eng, fqns):
            if fqns == ["fqn.boost10"]:
                return {"effects": {"k": "boost10"}, "delta_alac": 0.0}
            return {"effects": {}, "delta_alac": 0.0}

        def fake_eval_with(eng_obj, eff_dict, fn):
            orig = eng_obj["_base_player_effects"]
            try:
                eng_obj["_base_player_effects"] = dict(eff_dict)
                return fn()
            finally:
                eng_obj["_base_player_effects"] = orig

        def fake_hit_mods(eng_obj, _ab, _s30, _pb, _td):
            mult = 1.10 if "k" in eng_obj.get("_base_player_effects", {}) else 1.0
            return {"mit": 1.0, "total_multiplier": mult, "bonus_crit_modifier": 0.0, "bonus_crit_chance": 0.0, "bonus_armor_pen": 0.0}

        with (
            patch("tools.estimate_stats._load_tree_choice_passive_effects", side_effect=fake_load),
            patch("tools.estimate_stats._eval_with_choice_effects", side_effect=fake_eval_with),
            patch("tools.estimate_stats.evaluate_hit_modifiers", side_effect=fake_hit_mods),
        ):
            inferred = _infer_invisible_tree_choices(
                fight=fight, eng=eng, cn_pairs=[], crit_method="crit_normal_ratio",
                alacrity_info={}, force_bonus_damage=bd, bonus_damage_method="attack_adrenal_ratio",
                curves=curves, stat_budget=budget, acc_for_sum=2862.0, other_tert=6000.0,
                comp_surge=0.01, unconstrained_max_tert=11928.0, is_tank=False,
                passive_alacrity_override=0.0, crit_rating_est=3000.0, stage2={},
                mastery_unbuffed=None, power_est=None,
            )
        self.assertEqual(len(inferred), 1)
        self.assertEqual(inferred[0]["name"], "Dot Boost 10%")
        self.assertEqual(inferred[0]["channel"], "normal_hit_damage_residual")

    def test_crit_recovered_from_predicted_normals_with_zero_normal_hits(self):
        # 100% crit rate on Creeping Terror (zero normal hits -> cn_pairs is empty),
        # while Power Surge crits independently pin Bonus Damage -> engine predicts normal damage -> recovers Crit Rating!
        from tools.estimate_stats import build_engine_context, evaluate_hit_modifiers

        curves = load_level_curves(85)
        crit_div, crit_cap = curves["crit"]
        true_crit = 3200.0
        true_bd = 12500.0
        ps_proc = 5988.0
        c0_base = 0.50 + 0.01 + calc_dr(true_crit, crit_cap, crit_div, 85)

        probe = ParsedFight(source_path="<p>", source_format="synthetic", discipline="Assassin / Hatred", duration=60.0)
        eng = build_engine_context(probe, level=85)
        meta = eng["fixed_damage_meta"]["Creeping Terror"]
        hm = evaluate_hit_modifiers(eng, "Creeping Terror", False, {}, {})
        bd_mult = eng["bonus_damage_multiplier"]
        mult = hm["mit"] * hm["total_multiplier"]
        bc = hm["bonus_crit_modifier"]

        norm_base = (meta["shp"] * curves["std_health"] + meta["coeff"] * true_bd) * mult
        bd_ps = true_bd + ps_proc * 0.23 * bd_mult
        norm_ps = (meta["shp"] * curves["std_health"] + meta["coeff"] * bd_ps) * mult

        crit_base = int(round(norm_base * (1.0 + c0_base + bc)))
        crit_ps = int(round(norm_ps * (1.0 + c0_base + bc)))

        hits = []
        t = 0.0
        for _ in range(6):
            t += 2.6
            hits.append(HitRecord(t=t, ability="Creeping Terror", dmg=crit_base, raw_dmg=crit_base, is_crit=True, is_miss=False, dtype="internal", hp_pct=0.8, sub30=False, pbuffs={}, tdebuffs={}))
            t += 2.6
            hits.append(HitRecord(t=t, ability="Creeping Terror", dmg=crit_ps, raw_dmg=crit_ps, is_crit=True, is_miss=False, dtype="internal", hp_pct=0.8, sub30=False, pbuffs={"Power Surge": 1}, tdebuffs={}))

        fight = ParsedFight(
            source_path="<zero_normals_crit>",
            source_format="synthetic",
            player_name="@AllCrit",
            discipline="Assassin / Hatred",
            duration=t,
            target_name="Boss",
            target_max_hp=10_000_000,
            hits=hits,
            gcd_histogram={1.4: 20},
            observed_buffs=Counter({"Power Surge": 6}),
        )
        res = estimate_stats(fight, level_override=85, relic_proc_override=ps_proc, use_engine=True)
        self.assertEqual(res["crit"]["crit_normal_pairs"], 0)
        self.assertEqual(res["crit"]["method"], "engine_predicted_normal_crit_ratio")
        self.assertAlmostEqual(res["crit"]["rating"], true_crit, delta=130)


class TestJointBuildSolver(unittest.TestCase):
    """Tests for constraint-guided joint discrete IR 380 build solver."""

    def test_joint_solver_pins_guild_perk_stim_and_augments(self):
        from tools.estimate_stats import load_stat_budget, solve_joint_build

        budget = load_stat_budget(85)
        curves = load_level_curves(85)
        # Construct an exact legal IR 380 build: fortune (+5% CC), versatile stim, 2M/12T augs, 2 crit crystals
        base_mst = budget["gear_mastery"] + budget["base_mastery"]
        base_pwr = budget["gear_power"] + budget["base_power"]
        base_tert = budget["gear_tertiary"]
        max_ftp = budget["max_force_tech_power"]
        k_mst, k_tert = 2, 12
        mst_unbuf = base_mst + k_mst * budget["augments"]["mastery"]["mastery"] + 264
        mst_buf = mst_unbuf * 1.05
        pwr = base_pwr + 14 * budget["augments"]["mastery"]["power"] + 109
        max_tert = base_tert + k_tert * budget["augments"]["tertiary"]["tertiary"] + 2 * 41
        bd_mult = 1.05
        true_bd = (0.20 * mst_buf + 0.23 * (pwr + max_ftp)) * bd_mult

        acc = 2862.0
        alac_no_z = 5806.0
        alac_z = 3436.0
        crit_r = max_tert - acc - alac_no_z
        mast_div, mast_cap = curves["mastery"]
        crit_div, crit_cap = curves["crit"]
        true_cc = 0.05 + 0.05 + 0.01 + calc_dr(mst_buf, mast_cap, mast_div, 85) + calc_dr(crit_r, crit_cap, crit_div, 85) + 0.05

        res = solve_joint_build(
            budget,
            curves,
            crit_rating=crit_r,
            crit_window=(int(crit_r) - 4, int(crit_r) + 4),
            alac_no_zeal=alac_no_z,
            alac_with_zeal=alac_z,
            acc_rating=acc,
            force_bonus_damage=true_bd,
            bd_mult=bd_mult,
            sheet_crit_from_supercrit=true_cc,
            comp_surge=0.01,
        )
        self.assertEqual(res["status"], "matched")
        # Supercrit sheet CC + 5% Fortune eliminates both 'none' and 'zeal'!
        self.assertEqual(res["guild_perk_options"], ["fortune"])
        self.assertEqual(res["best_build"]["guild_perk"], "fortune")
        self.assertEqual(res["best_build"]["stim"], "versatile")
        self.assertAlmostEqual(res["best_build"]["mastery_buffed"], mst_buf, delta=400)

    def test_joint_solver_returns_no_match_and_ignores_impossible_supercrit_cc(self):
        from tools.estimate_stats import load_stat_budget, solve_joint_build

        budget = load_stat_budget(85)
        curves = load_level_curves(85)

        # Clearly sub-380 Bonus Damage -> must report no_ir380_match instead of guessing
        no_match = solve_joint_build(
            budget, curves, crit_rating=2000.0, alac_no_zeal=2300.0, alac_with_zeal=700.0,
            acc_rating=2862.0, force_bonus_damage=8500.0, bd_mult=1.05,
        )
        self.assertEqual(no_match["status"], "no_ir380_match")
        self.assertEqual(no_match["candidate_count"], 0)

        # Physically impossible negative supercrit sheet CC (e.g. -0.1261) must be ignored, not poison search
        safe = solve_joint_build(
            budget, curves, crit_rating=2836.0, alac_no_zeal=5806.0, alac_with_zeal=3436.0,
            acc_rating=2862.0, force_bonus_damage=12521.0, bd_mult=1.05,
            sheet_crit_from_supercrit=-0.1261,
        )
        self.assertEqual(safe["status"], "matched")
        self.assertFalse(safe["constraints_used"]["has_supercrit_cc"])

    def test_engine_build_solver_scores_raw_hits_directly(self):
        from tools.estimate_stats import build_engine_context, evaluate_hit_modifiers, load_stat_budget, solve_builds_with_engine

        budget = load_stat_budget(85)
        curves = load_level_curves(85)
        probe = ParsedFight(source_path="<ebs>", source_format="synthetic", discipline="Assassin / Hatred", duration=60.0)
        eng = build_engine_context(probe, level=85)
        meta = eng["fixed_damage_meta"]["Crushed (Eradicate)"]
        hm = evaluate_hit_modifiers(eng, "Crushed (Eradicate)", False, {}, {})
        m_fac = hm["mit"] * hm["total_multiplier"]
        bc = hm["bonus_crit_modifier"]
        bd_mult = eng["bonus_damage_multiplier"]

        # Exact legal IR 380 build: none, versatile stim, 2M/12T augs, 2 crit crystals
        k_mst, k_tert = 2, 12
        mst_unbuf = budget["gear_mastery"] + budget["base_mastery"] + k_mst * budget["augments"]["mastery"]["mastery"] + 264
        mst_buf = mst_unbuf * 1.05
        pwr = budget["gear_power"] + budget["base_power"] + 14 * budget["augments"]["mastery"]["power"] + 109
        max_tert = budget["gear_tertiary"] + k_tert * budget["augments"]["tertiary"]["tertiary"] + 2 * 41
        acc, alac_no_z, alac_z = 2862.0, 5806.0, 3436.0
        crit_r = max_tert - acc - alac_no_z

        mast_div, mast_cap = curves["mastery"]
        crit_div, crit_cap = curves["crit"]
        base_bd = (0.20 * mst_buf + 0.23 * (pwr + budget["max_force_tech_power"])) * bd_mult
        ms_proc = 5988.0

        hits = []
        t = 0.0
        for is_crit in (False, True):
            for ms_on in (False, True):
                for _ in range(3):
                    t += 2.6
                    bd_h = base_bd + (0.20 * ms_proc * 1.05 * bd_mult if ms_on else 0.0)
                    pred = (meta["shp"] * curves["std_health"] + meta["coeff"] * bd_h) * m_fac
                    if is_crit:
                        cp = calc_dr(crit_r, crit_cap, crit_div, 85)
                        pred *= (1.0 + 0.51 + cp + bc)
                    d = int(round(pred))
                    hits.append(HitRecord(t=t, ability="Crushed (Eradicate)", dmg=d, raw_dmg=d, is_crit=is_crit, is_miss=False, dtype="internal", hp_pct=0.8, sub30=False, pbuffs=({"Mastery Surge": 1} if ms_on else {}), tdebuffs={}))

        fight = ParsedFight(
            source_path="<ebs>", source_format="synthetic", player_name="@Test",
            discipline="Assassin / Hatred", duration=t, target_name="Boss",
            target_max_hp=10_000_000, hits=hits,
        )
        res = solve_builds_with_engine(
            fight, eng, budget, curves,
            alac_no_zeal=alac_no_z, alac_with_zeal=alac_z, acc_rating=acc,
            crit_rating_hint=crit_r, ms_relic_proc=ms_proc, ps_relic_proc=ms_proc,
            cs_relic_proc=ms_proc, bd_mult=bd_mult, comp_surge=0.01,
        )
        self.assertEqual(res["status"], "matched")
        self.assertLess(res["best_build"]["median_hit_err_pct"], 0.5)

    def test_validate_all_branch_selection_and_stack_scaling_in_evaluate_hit_modifiers(self):
        from tools.estimate_stats import build_engine_context, evaluate_hit_modifiers

        # 1. Assassin / Hatred: Crushed (Eradicate) switches coeff 0.3100 -> 0.3565 (+15%) via validate_all when Deathmark is on target
        f_hat = ParsedFight(source_path="<dm>", source_format="synthetic", discipline="Assassin / Hatred", duration=60.0)
        eng_hat = build_engine_context(f_hat, level=85)
        hm_no_dm = evaluate_hit_modifiers(eng_hat, "Crushed (Eradicate)", False, {}, {})
        hm_with_dm = evaluate_hit_modifiers(eng_hat, "Crushed (Eradicate)", False, {}, {"Deathmark": 10})
        self.assertAlmostEqual(hm_no_dm["coeff"], 0.3100, places=4)
        self.assertAlmostEqual(hm_with_dm["coeff"], 0.3565, places=4)

        # 2. Marauder / Annihilation: Bleeding (Deadly Saber) scales total_multiplier by self stack count (scales_with_stack_charge)
        f_anni = ParsedFight(source_path="<ds>", source_format="synthetic", discipline="Marauder / Annihilation", duration=60.0)
        eng_anni = build_engine_context(f_anni, level=85)
        hm_1x = evaluate_hit_modifiers(eng_anni, "Bleeding (Deadly Saber)", False, {}, {"Bleeding (Deadly Saber)": 1})
        hm_3x = evaluate_hit_modifiers(eng_anni, "Bleeding (Deadly Saber)", False, {}, {"Bleeding (Deadly Saber)": 3})
        self.assertAlmostEqual(hm_3x["total_multiplier"] / hm_1x["total_multiplier"], 3.0, places=4)

    def test_effect_name_gear_discovery_and_passive_implant_inference(self):
        from tools.estimate_stats import build_engine_context, evaluate_hit_modifiers, load_stat_budget, solve_builds_with_engine

        # 1. Quick Escalation tactical is discovered from its logged buff name "Hungering Blade"
        f_qe = ParsedFight(
            source_path="<qe>", source_format="synthetic", discipline="Assassin / Hatred",
            duration=60.0, observed_buffs=Counter({"Hungering Blade": 4, "Shadowcraft": 2}),
        )
        eng_qe = build_engine_context(f_qe, level=85)
        self.assertIn("abl.itm.tactical.sow.inq_con.sin_shad.hat_sen.dps_burst_01", eng_qe["observed_gear_fqns"])
        self.assertIn("abl.itm.legendary.inq_con.sin_shad.shadowcraft", eng_qe["observed_legendary_fqns"])
        cand_names = {x["name"] for x in eng_qe["candidate_passive_implants"]}
        self.assertIn("Force Training", cand_names)

        # 2. Simulate hits generated WITH Force Training (+3% Force Bonus Damage -> bd_mult=1.08) and verify solver infers it!
        budget = load_stat_budget(85)
        curves = load_level_curves(85)
        eng_ft = build_engine_context(
            f_qe, level=85,
            extra_gear_fqns=["abl.itm.legendary.inq_con.sin_shad.force_training"],
        )
        self.assertAlmostEqual(eng_ft["bonus_damage_multiplier"], 1.08, places=4)

        k_mst, k_tert = 1, 13
        mst_unbuf = budget["gear_mastery"] + budget["base_mastery"] + k_mst * budget["augments"]["mastery"]["mastery"]
        mst_buf = mst_unbuf * 1.05
        pwr = budget["gear_power"] + budget["base_power"] + 14 * budget["augments"]["mastery"]["power"]
        max_tert = budget["gear_tertiary"] + k_tert * budget["augments"]["tertiary"]["tertiary"] + 373 + 2 * 41
        acc, alac_no_z, alac_z = 2862.0, 5806.0, 3436.0
        crit_r = max_tert - acc - alac_no_z
        crit_div, crit_cap = curves["crit"]
        base_bd = (0.20 * mst_buf + 0.23 * (pwr + budget["max_force_tech_power"])) * 1.08

        hm = evaluate_hit_modifiers(eng_ft, "Lightning Charge", False, {}, {})
        m_fac = hm["mit"] * hm["total_multiplier"]
        hits = []
        t = 0.0
        for is_crit in (False, True):
            for _ in range(5):
                t += 2.6
                pred = (hm["shp"] * curves["std_health"] + hm["coeff"] * base_bd) * m_fac
                if is_crit:
                    pred *= (1.0 + 0.51 + calc_dr(crit_r, crit_cap, crit_div, 85) + hm["bonus_crit_modifier"])
                d = int(round(pred))
                hits.append(HitRecord(t=t, ability="Lightning Charge", dmg=d, raw_dmg=d, is_crit=is_crit, is_miss=False, dtype="energy", hp_pct=0.8, sub30=False, pbuffs={}, tdebuffs={}))

        f_solve = ParsedFight(
            source_path="<ft_solve>", source_format="synthetic", player_name="@Sin",
            discipline="Assassin / Hatred", duration=t, target_name="Boss",
            target_max_hp=10_000_000, hits=hits, observed_buffs=Counter({"Shadowcraft": 2}),
        )
        res = solve_builds_with_engine(
            f_solve, eng_qe, budget, curves,
            alac_no_zeal=alac_no_z, alac_with_zeal=alac_z, acc_rating=acc,
            crit_rating_hint=crit_r, crit_window_hint=(int(crit_r) - 2, int(crit_r) + 2),
            bd_mult=eng_qe["bonus_damage_multiplier"], comp_surge=0.01,
        )
        self.assertEqual(res["status"], "matched")
        self.assertIn("Force Training", res["inferred_passive_implants"])
        self.assertLess(res["best_build"]["median_hit_err_pct"], 0.25)

    def test_engine_build_solver_custom_ir_fit_for_sub380_gear(self):
        from tools.estimate_stats import build_engine_context, evaluate_hit_modifiers, load_stat_budget, solve_builds_with_engine

        budget = load_stat_budget(85)
        curves = load_level_curves(85)
        f_sub = ParsedFight(source_path="<sub380>", source_format="synthetic", discipline="Sniper / Virulence", duration=60.0)
        eng = build_engine_context(f_sub, level=85)
        hm = evaluate_hit_modifiers(eng, "Corrosive Dart", False, {}, {})
        true_bd = 8900.0
        true_crit = 2400.0
        crit_div, crit_cap = curves["crit"]

        hits = []
        t = 0.0
        for is_crit in (False, True):
            for _ in range(5):
                t += 2.8
                pred = (hm["shp"] * curves["std_health"] + hm["coeff"] * true_bd) * hm["mit"] * hm["total_multiplier"]
                if is_crit:
                    pred *= (1.0 + 0.51 + calc_dr(true_crit, crit_cap, crit_div, 85) + hm["bonus_crit_modifier"])
                d = int(round(pred))
                hits.append(HitRecord(t=t, ability="Corrosive Dart", dmg=d, raw_dmg=d, is_crit=is_crit, is_miss=False, dtype="internal", hp_pct=0.8, sub30=False, pbuffs={}, tdebuffs={}))

        f_sub.hits = hits
        res = solve_builds_with_engine(
            f_sub, eng, budget, curves,
            alac_no_zeal=2300.0, alac_with_zeal=700.0, acc_rating=2862.0,
            crit_rating_hint=true_crit, bd_mult=eng["bonus_damage_multiplier"], comp_surge=0.01,
        )
        self.assertEqual(res["status"], "no_ir380_match")
        self.assertIsNotNone(res["custom_ir_fit"])
        self.assertAlmostEqual(res["custom_ir_fit"]["fitted_bonus_damage"], true_bd, delta=25.0)
        self.assertLess(res["custom_ir_fit"]["median_hit_err_pct"], 0.25)

    def test_raid_loadout_isolation_own_observed_debuffs(self):
        import tempfile
        from tools.estimate_stats import build_engine_context, parse_raw_txt_log

        # Teammate (@TankSin) applies Hungering Blade / Trauma (Physical) / Severing Slash to Boss,
        # while @DpsSin only casts Lightning Charge & Creeping Terror.
        lines = [
            "[12:00:00.000] [@DpsSin#1001|(0,0,0,0)|(500000/500000)] [] [] [DisciplineChanged {1}: Assassin {2}/Hatred {3}] (380)",
            "[12:00:00.100] [@TankSin#1002|(0,0,0,0)|(700000/700000)] [] [] [DisciplineChanged {1}: Assassin {2}/Darkness {3}] (376)",
            "[12:00:01.000] [@DpsSin#1001|(0,0,0,0)|(500000/500000)] [] [] [Event {2}: EnterCombat {1}]",
            "[12:00:02.000] [@TankSin#1002|(0,0,0,0)|(700000/700000)] [Boss {99}:1|(0,0,0,0)|(9000000/10000000)] [Severing Slash {10}] [ApplyEffect {2}: Trauma (Physical) {11}]",
            "[12:00:02.100] [@TankSin#1002|(0,0,0,0)|(700000/700000)] [Boss {99}:1|(0,0,0,0)|(9000000/10000000)] [Severing Slash {10}] [ApplyEffect {2}: Vulnerable (Force) {12}]",
            "[12:00:03.000] [@DpsSin#1001|(0,0,0,0)|(500000/500000)] [Boss {99}:1|(0,0,0,0)|(8990000/10000000)] [Creeping Terror {20}] [ApplyEffect {2}: Creeping Terror {20}]",
            "[12:00:03.500] [@DpsSin#1001|(0,0,0,0)|(500000/500000)] [Boss {99}:1|(0,0,0,0)|(8985000/10000000)] [Creeping Terror {20}] [ApplyEffect {2}: Damage {3}] (4500 internal {4})",
            "[12:00:10.000] [@DpsSin#1001|(0,0,0,0)|(500000/500000)] [] [] [Event {2}: ExitCombat {5}]",
        ]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "raid.txt"
            p.write_text("\n".join(lines), encoding="utf-8")
            fight = parse_raw_txt_log(p, player_name="DpsSin")
            # Boss debuffs applied by teammates remain on target_debuffs for mitigation,
            # but must NOT appear in DpsSin's own_observed_debuffs for loadout ownership.
            self.assertIn("Vulnerable (Force)", fight.hits[0].tdebuffs)
            self.assertIn("Trauma (Physical)", fight.observed_debuffs)
            self.assertNotIn("Trauma (Physical)", fight.own_observed_debuffs)
            self.assertIn("Creeping Terror", fight.own_observed_debuffs)
            eng = build_engine_context(fight, level=85)
            self.assertNotIn("abl.itm.tactical.sow.inq_con.sin_shad.utl_debuff_01", eng["observed_gear_fqns"])

    def test_pure_hidden_passive_gear_does_not_collide_with_baseline_abilities(self):
        from tools.estimate_stats import build_engine_context

        # Marauder casting baseline active ability "Berserk" must NOT auto-lock "Berserker's Package"
        # (abl.itm.legendary.generic.dps.berserkers, whose internal blueprint name is "Berserk"),
        # and must keep <= 2 legendary implants.
        f_mara = ParsedFight(
            source_path="<mara>",
            source_format="synthetic",
            player_name="Player 20",
            discipline="Marauder / Annihilation",
            duration=120.0,
            ability_casts=[(1.0, "Berserk"), (2.5, "Rupture")],
            observed_buffs=Counter({
                "Berserk": 4,
                "Berserker's Call": 3,
                "Dispatcher's Challenge": 3,
                "Greased Lightning": 5,
            }),
        )
        eng = build_engine_context(f_mara, level=85)
        self.assertNotIn("abl.itm.legendary.generic.dps.berserkers", eng["observed_gear_fqns"])
        self.assertIn("abl.itm.legendary.war_kni.mar_sen.berserkers_call", eng["observed_legendary_fqns"])
        self.assertIn("abl.itm.legendary.war_kni.mar_sen.dispatcher", eng["observed_legendary_fqns"])
        self.assertLessEqual(len(eng["observed_legendary_fqns"]), 2)

    def test_pre_pull_persistent_buff_carryover_and_transient_expiry(self):
        import tempfile
        from tools.estimate_stats import parse_raw_txt_log

        # Permanent stance/stim applied at t=0 (>60s before pull) + pre-pull buff applied 20s before pull
        # survive into the fight and seed observed_buffs, while stale short procs (Mastery Surge, Boiling Point)
        # from an earlier wipe (>60s before pull without RemoveEffect) are expired cleanly.
        lines = [
            "[12:00:00.000] [@Merc#1|(0,0,0,0)|(500000/500000)] [] [] [DisciplineChanged {1}: Powertech {2}/Pyrotech {3}] (380)",
            "[12:00:00.500] [@Merc#1|(0,0,0,0)|(500000/500000)] [=] [Stim {9}] [ApplyEffect {2}: Advanced Kyrprax Versatile Stim {9}]",
            "[12:00:01.000] [@Merc#1|(0,0,0,0)|(500000/500000)] [=] [Combustible Gas Cylinder {10}] [ApplyEffect {2}: Combustible Gas Cylinder {10}]",
            "[12:00:02.000] [@LogOwner#2|(0,0,0,0)|(500000/500000)] [] [] [Event {2}: EnterCombat {1}]",
            "[12:00:04.000] [@Merc#1|(0,0,0,0)|(500000/500000)] [=] [Relic {12}] [ApplyEffect {2}: Mastery Surge {13}]",
            "[12:00:05.000] [@Merc#1|(0,0,0,0)|(500000/500000)] [=] [Boiling Point {14}] [ApplyEffect {2}: Boiling Point {14}]",
            "[12:00:08.000] [@LogOwner#2|(0,0,0,0)|(500000/500000)] [] [] [Event {2}: ExitCombat {5}]",
            "[12:01:50.000] [@Merc#1|(0,0,0,0)|(500000/500000)] [=] [Shock Trooper {15}] [ApplyEffect {2}: Combat Tech's Damage Bonus {16}]",
            "[12:02:10.000] [@LogOwner#2|(0,0,0,0)|(500000/500000)] [] [] [Event {2}: EnterCombat {1}]",
        ]
        for i in range(6):
            lines.append(
                f"[12:02:{12+i:02d}.000] [@Merc#1|(0,0,0,0)|(500000/500000)] [Boss {{99}}:1|(0,0,0,0)|(9000000/10000000)] "
                f"[Scorch {{20}}] [ApplyEffect {{2}}: Damage {{3}}] (3500 elemental {{4}})"
            )
        lines.append("[12:02:30.000] [@LogOwner#2|(0,0,0,0)|(500000/500000)] [] [] [Event {2}: ExitCombat {5}]")

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "prepull.txt"
            p.write_text("\n".join(lines), encoding="utf-8")
            fight = parse_raw_txt_log(p, player_name="Merc")
            self.assertIn("Advanced Kyrprax Versatile Stim", fight.hits[0].pbuffs)
            self.assertIn("Combustible Gas Cylinder", fight.hits[0].pbuffs)
            self.assertIn("Combat Tech's Damage Bonus", fight.hits[0].pbuffs)
            self.assertIn("Combat Tech's Damage Bonus", fight.observed_buffs)
            self.assertNotIn("Mastery Surge", fight.hits[0].pbuffs)
            self.assertNotIn("Boiling Point", fight.hits[0].pbuffs)

    def test_activate_consumed_proc_and_variable_ability_crit_tree_inference(self):
        import tempfile
        from tools.estimate_stats import build_engine_context, evaluate_hit_modifiers, parse_raw_txt_log

        # Synthesize a Darkness Assassin raw .txt log with Dark Charge zero-var hits + Shock hits
        # where Energize (+100% crit chance) is removed 1ms after AbilityActivate and Shock hits 400ms later,
        # generated WITH T27 Energized Shock (+50% Shock crit damage).
        curves = load_level_curves(85)
        crit_div, crit_cap = curves["crit"]
        mast_div, mast_cap = curves["mastery"]
        true_crit = 1085.0
        true_bd = 7861.0
        c_pct = calc_dr(true_crit, crit_cap, crit_div, 85)
        c0_rtg = 0.50 + 0.01 + c_pct
        p_sheet = 0.05 + 0.05 + 0.01 + calc_dr(20000.0, mast_cap, mast_div, 85) + c_pct

        probe = ParsedFight(source_path="<dk>", source_format="synthetic", discipline="Assassin / Darkness", duration=120.0)
        eng_es = build_engine_context(
            probe, level=85,
            extra_tree_fqns=["abl.sith_inquisitor.skill.darkness.mods.tier1.energized_shock"],
        )
        dc_meta = eng_es["fixed_damage_meta"]["Dark Charge"]
        hm_dc = evaluate_hit_modifiers(eng_es, "Dark Charge", False, {}, {"Vulnerable (Force)": 1})
        dc_norm = int(round((dc_meta["shp"] * curves["std_health"] + dc_meta["coeff"] * true_bd) * hm_dc["mit"] * hm_dc["total_multiplier"]))
        dc_crit = int(round(dc_norm * (1.0 + c0_rtg + hm_dc["bonus_crit_modifier"])))

        shock_norm = 10700
        # Energize gives +100% CC -> p_tot = p_sheet + 1.00; Energized Shock gives +0.50 bc_mod
        shock_super = int(round(shock_norm * (1.0 + (c0_rtg + 0.50) * (p_sheet + 1.0))))

        def _ts(s: float) -> str:
            mm = int(s) // 60
            ss = s - mm * 60
            return f"13:{mm:02d}:{ss:06.3f}"

        lines = [
            "[13:00:00.000] [@OrkipTest#1|(0,0,0,0)|(790000/790000)] [] [] [DisciplineChanged {1}: Assassin {2}/Darkness {3}] (376)",
            "[13:00:00.500] [@OrkipTest#1|(0,0,0,0)|(790000/790000)] [=] [Dark Charge {9}] [ApplyEffect {2}: Dark Charge {9}]",
            "[13:00:01.000] [@OrkipTest#1|(0,0,0,0)|(790000/790000)] [] [] [Event {2}: EnterCombat {1}]",
            "[13:00:01.100] [@RaidMate#2|(0,0,0,0)|(500000/500000)] [Boss {99}:1|(0,0,0,0)|(9900000/10000000)] [Debuff {8}] [ApplyEffect {2}: Vulnerable (Force) {12}]",
        ]
        sec = 2.0
        for _ in range(6):
            lines.append(f"[{_ts(sec)}] [@OrkipTest#1|(0,0,0,0)|(790000/790000)] [Boss {{99}}:1|(0,0,0,0)|(9000000/10000000)] [Dark Charge {{9}}] [ApplyEffect {{2}}: Damage {{3}}] ({dc_norm} energy {{4}})")
            sec += 1.5
            lines.append(f"[{_ts(sec)}] [@OrkipTest#1|(0,0,0,0)|(790000/790000)] [Boss {{99}}:1|(0,0,0,0)|(9000000/10000000)] [Dark Charge {{9}}] [ApplyEffect {{2}}: Damage {{3}}] ({dc_crit}* energy {{4}})")
            sec += 1.5
        for _ in range(4):
            lines.append(f"[{_ts(sec)}] [@OrkipTest#1|(0,0,0,0)|(790000/790000)] [=] [Shock {{30}}] [Event {{2}}: AbilityActivate {{7}}]")
            lines.append(f"[{_ts(sec+0.400)}] [@OrkipTest#1|(0,0,0,0)|(790000/790000)] [Boss {{99}}:1|(0,0,0,0)|(9000000/10000000)] [Shock {{30}}] [ApplyEffect {{2}}: Damage {{3}}] ({shock_norm} energy {{4}})")
            sec += 2.0
            lines.append(f"[{_ts(sec)}] [@OrkipTest#1|(0,0,0,0)|(790000/790000)] [=] [Energize {{31}}] [ApplyEffect {{2}}: Energize {{31}}]")
            lines.append(f"[{_ts(sec+0.500)}] [@OrkipTest#1|(0,0,0,0)|(790000/790000)] [=] [Shock {{30}}] [Event {{2}}: AbilityActivate {{7}}]")
            lines.append(f"[{_ts(sec+0.501)}] [@OrkipTest#1|(0,0,0,0)|(790000/790000)] [=] [Energize {{31}}] [RemoveEffect {{6}}: Energize {{31}}]")
            lines.append(f"[{_ts(sec+0.920)}] [@OrkipTest#1|(0,0,0,0)|(790000/790000)] [Boss {{99}}:1|(0,0,0,0)|(9000000/10000000)] [Shock {{30}}] [ApplyEffect {{2}}: Damage {{3}}] ({shock_super}* energy {{4}})")
            sec += 2.5
        lines.append(f"[{_ts(sec+1.0)}] [@OrkipTest#1|(0,0,0,0)|(790000/790000)] [] [] [Event {{2}}: ExitCombat {{5}}]")

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "orkip.txt"
            p.write_text("\n".join(lines), encoding="utf-8")
            fight = parse_raw_txt_log(p, player_name="OrkipTest")
            shock_crits = [h for h in fight.hits if h.ability == "Shock" and h.is_crit]
            self.assertEqual(len(shock_crits), 4)
            for sc_h in shock_crits:
                self.assertIn("Energize", sc_h.pbuffs)
            res = estimate_stats(fight)
            # Dark Charge permanent passive must NOT be double-applied; Crit & BD remain exact!
            self.assertAlmostEqual(res["crit"]["rating"], true_crit, delta=15)
            self.assertAlmostEqual(res["offense"]["force_tech_bonus_damage"], true_bd, delta=40)
            inferred_names = [x["name"] for x in res["meta"]["inferred_tree_choices"]]
            self.assertIn("Energized Shock", inferred_names)

    def test_transitive_subability_and_tick_compression_tree_inference(self):
        from tools.estimate_stats import build_engine_context

        # 1. Transitive sub-ability lookup: Bodyguard T23 Residual Globules triggers "Residual Globule"
        f_bg = ParsedFight(
            source_path="<bg>", source_format="synthetic",
            discipline="Mercenary / Bodyguard", duration=60.0,
            observed_buffs=Counter({"Residual Globule": 3}),
        )
        eng_bg = build_engine_context(f_bg, level=85)
        obs_tree_names = [x["name"] for x in eng_bg["observed_tree_choices"]]
        self.assertIn("Residual Globules", obs_tree_names)

        # 2. Tick-interval compression: Hatred T39 Eradication Ray compresses Crushed (Eradicate) tick from 1.0s (-90%) -> ~0.10s..0.20s
        curves = load_level_curves(85)
        probe_hat = ParsedFight(
            source_path="<hat_er>", source_format="synthetic",
            discipline="Assassin / Hatred", duration=60.0,
        )
        eng_hat = build_engine_context(probe_hat, level=85)
        meta_ct = eng_hat["fixed_damage_meta"]["Creeping Terror"]
        norm_ct = int(round((meta_ct["shp"] * curves["std_health"] + meta_ct["coeff"] * 12000.0) * meta_ct["mit"] * meta_ct["total_mult"]))
        crit_ct = int(round(norm_ct * 1.68))
        meta_er = eng_hat["fixed_damage_meta"]["Crushed (Eradicate)"]
        norm_er = int(round((meta_er["shp"] * curves["std_health"] + meta_er["coeff"] * 12000.0) * meta_er["mit"] * meta_er["total_mult"]))

        def _make_fight(eradicate_dt: float) -> ParsedFight:
            hits = []
            t = 1.0
            for _ in range(6):
                hits.append(HitRecord(t=t, ability="Creeping Terror", dmg=norm_ct, raw_dmg=norm_ct, is_crit=False, is_miss=False, dtype="internal", hp_pct=0.8, sub30=False, pbuffs={}, tdebuffs={}))
                t += 1.8
                hits.append(HitRecord(t=t, ability="Creeping Terror", dmg=crit_ct, raw_dmg=crit_ct, is_crit=True, is_miss=False, dtype="internal", hp_pct=0.8, sub30=False, pbuffs={}, tdebuffs={}))
                t += 1.8
            for j in range(6):
                hits.append(HitRecord(t=30.0 + j * eradicate_dt, ability="Crushed (Eradicate)", dmg=norm_er, raw_dmg=norm_er, is_crit=False, is_miss=False, dtype="internal", hp_pct=0.8, sub30=False, pbuffs={}, tdebuffs={}))
            return ParsedFight(
                source_path="<hat_er>", source_format="synthetic", player_name="Sin",
                discipline="Assassin / Hatred", duration=45.0, target_name="Dummy",
                target_max_hp=10_000_000, hits=hits,
                gcd_histogram={1.4: 20},
            )

        res_fast = estimate_stats(_make_fight(0.18))
        self.assertIn("Eradication Ray", [x["name"] for x in res_fast["meta"]["inferred_tree_choices"]])

        res_normal = estimate_stats(_make_fight(0.95))
        self.assertNotIn("Eradication Ray", [x["name"] for x in res_normal["meta"]["inferred_tree_choices"]])

    def test_engine_cast_token_multihit_and_post_activate_rules(self):
        import tempfile
        from tools.estimate_stats import build_engine_context, evaluate_hit_modifiers, parse_raw_txt_log

        # 1. Multi-hit single cast: Energize removed 1ms after AbilityActivate (and Pulverize removed on Hit 1)
        #    must stay attached to BOTH direct hits of Cast 1, while Cast 2 (0.9s later without proc) stays clean.
        lines = [
            "[13:00:00.000] [@Sin#1|(0,0,0,0)|(790000/790000)] [] [] [DisciplineChanged {1}: Assassin {2}/Darkness {3}] (376)",
            "[13:00:01.000] [@Sin#1|(0,0,0,0)|(790000/790000)] [] [] [Event {2}: EnterCombat {1}]",
            "[13:00:02.000] [@Sin#1|(0,0,0,0)|(790000/790000)] [=] [Energize {31}] [ApplyEffect {2}: Energize {31}]",
            "[13:00:02.500] [@Sin#1|(0,0,0,0)|(790000/790000)] [=] [Shock {30}] [Event {2}: AbilityActivate {7}]",
            "[13:00:02.501] [@Sin#1|(0,0,0,0)|(790000/790000)] [=] [Energize {31}] [RemoveEffect {6}: Energize {31}]",
            "[13:00:02.900] [@Sin#1|(0,0,0,0)|(790000/790000)] [Boss {99}:1|(0,0,0,0)|(9000000/10000000)] [Shock {30}] [ApplyEffect {2}: Damage {3}] (25000* energy {4})",
            "[13:00:02.950] [@Sin#1|(0,0,0,0)|(790000/790000)] [Boss {99}:1|(0,0,0,0)|(8975000/10000000)] [Shock {30}] [ApplyEffect {2}: Damage {3}] (12500* energy {4})",
            "[13:00:04.000] [@Sin#1|(0,0,0,0)|(790000/790000)] [=] [Shock {30}] [Event {2}: AbilityActivate {7}]",
            "[13:00:04.400] [@Sin#1|(0,0,0,0)|(790000/790000)] [Boss {99}:1|(0,0,0,0)|(8960000/10000000)] [Shock {30}] [ApplyEffect {2}: Damage {3}] (10700 energy {4})",
            "[13:00:06.000] [@Sin#1|(0,0,0,0)|(790000/790000)] [] [] [Event {2}: ExitCombat {5}]",
        ]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "multihit.txt"
            p.write_text("\n".join(lines), encoding="utf-8")
            fight = parse_raw_txt_log(p, player_name="Sin")
            self.assertEqual(len(fight.hits), 3)
            self.assertIn("Energize", fight.hits[0].pbuffs)
            self.assertIn("Energize", fight.hits[1].pbuffs)
            self.assertIn("Energize", fight.hits[1].carried_pbuffs)
            self.assertNotIn("Energize", fight.hits[2].pbuffs)

            # 2. Hidden post-activate sibling: Energize + Recklessness invokes hidden Energize_3 (+50% Shock crit dmg)
            eng_dk = build_engine_context(fight, level=85)
            hm_no_rk = evaluate_hit_modifiers(eng_dk, "Shock", False, {"Energize": 1}, {}, carried_pbuffs=frozenset({"Energize"}))
            hm_with_rk = evaluate_hit_modifiers(eng_dk, "Shock", False, {"Energize": 1, "Recklessness": 2}, {}, carried_pbuffs=frozenset({"Energize"}))
            self.assertAlmostEqual(hm_with_rk["bonus_crit_modifier"] - hm_no_rk["bonus_crit_modifier"], 0.50, places=4)

        # 3. Periodic DoT ticks strip carried buffs (§7.5) & instant post-activate spenders strip carried buffs (§6.2.10)
        f_leth = ParsedFight(source_path="<leth>", source_format="synthetic", discipline="Operative / Lethality", duration=60.0)
        eng_leth = build_engine_context(f_leth, level=85)
        self.assertIn("Corrosive Dart", eng_leth["_periodic_only_names"])
        # Virulence Lethal Takedown on 0s-cast Lethal Shot is NOT stripped (activation.type == 'cast')
        f_vir = ParsedFight(source_path="<vir>", source_format="synthetic", discipline="Sniper / Virulence", duration=60.0)
        eng_vir = build_engine_context(f_vir, level=85)
        self.assertEqual(eng_vir["_activation_type_by_name"].get("Lethal Shot"), "cast")
        hm_ls_base = evaluate_hit_modifiers(eng_vir, "Lethal Shot", False, {}, {})
        hm_ls_lt = evaluate_hit_modifiers(
            eng_vir, "Lethal Shot", False, {"Lethal Takedown": 1}, {},
            carried_pbuffs=frozenset({"Lethal Takedown"}),
        )
        self.assertGreaterEqual(hm_ls_lt["total_multiplier"], hm_ls_base["total_multiplier"])

    def test_raw_txt_brace_stack_counts_percaster_raid_tdebuffs_and_inlier_solver(self):
        import tempfile
        from tools.estimate_stats import build_engine_context, evaluate_hit_modifiers, load_stat_budget, parse_raw_txt_log, solve_builds_with_engine

        # 1. Raw .txt `{id}` stack parsing + per-caster Deathmark isolation + shared raid debuff persistence
        lines = [
            "[12:00:00.000] [@SinA#1|(0,0,0,0)|(500000/500000)] [] [] [DisciplineChanged {1}: Assassin {2}/Hatred {3}] (380)",
            "[12:00:00.100] [@SinB#2|(0,0,0,0)|(500000/500000)] [] [] [DisciplineChanged {1}: Assassin {2}/Hatred {3}] (380)",
            "[12:00:01.000] [@SinA#1|(0,0,0,0)|(500000/500000)] [] [] [Event {2}: EnterCombat {1}]",
            # Both teammates apply Vulnerable (Force); SinB also applies SinB's own Deathmark
            "[12:00:01.200] [@SinB#2|(0,0,0,0)|(500000/500000)] [Boss {99}:1|(0,0,0,0)|(9900000/10000000)] [Eradicate {10}] [ApplyEffect {2}: Vulnerable (Force) {12}]",
            "[12:00:01.300] [@SinA#1|(0,0,0,0)|(500000/500000)] [Boss {99}:1|(0,0,0,0)|(9900000/10000000)] [Eradicate {10}] [ApplyEffect {2}: Vulnerable (Force) {12}]",
            "[12:00:01.400] [@SinB#2|(0,0,0,0)|(500000/500000)] [Boss {99}:1|(0,0,0,0)|(9900000/10000000)] [Death Field {11}] [ApplyEffect {2}: Deathmark {13}] (15 charges {836045448953667})",
            "[12:00:01.500] [@SinA#1|(0,0,0,0)|(500000/500000)] [=] [Hungering Blade {14}] [ApplyEffect {2}: Hungering Blade {14}] (1 charges {836045448953667})",
            "[12:00:01.600] [@SinA#1|(0,0,0,0)|(500000/500000)] [=] [Hungering Blade {14}] [ModifyCharges {8}: Hungering Blade {14}] (3 charges {836045448953667})",
            # SinB's Vulnerable (Force) expires, while SinA's is still active!
            "[12:00:02.000] [@SinB#2|(0,0,0,0)|(500000/500000)] [Boss {99}:1|(0,0,0,0)|(9800000/10000000)] [Eradicate {10}] [RemoveEffect {6}: Vulnerable (Force) {12}]",
            "[12:00:02.500] [@SinA#1|(0,0,0,0)|(500000/500000)] [Boss {99}:1|(0,0,0,0)|(9800000/10000000)] [Crushed (Eradicate) {20}] [ApplyEffect {2}: Damage {3}] (5000 internal {4})",
            # Now SinA applies SinA's own Deathmark, then SinB's Deathmark expires -> SinA's Deathmark MUST remain!
            "[12:00:03.000] [@SinA#1|(0,0,0,0)|(500000/500000)] [Boss {99}:1|(0,0,0,0)|(9700000/10000000)] [Death Field {11}] [ApplyEffect {2}: Deathmark {13}] (15 charges {836045448953667})",
            "[12:00:03.200] [@SinB#2|(0,0,0,0)|(500000/500000)] [Boss {99}:1|(0,0,0,0)|(9700000/10000000)] [Death Field {11}] [RemoveEffect {6}: Deathmark {13}]",
            "[12:00:03.500] [@SinA#1|(0,0,0,0)|(500000/500000)] [Boss {99}:1|(0,0,0,0)|(9700000/10000000)] [Crushed (Eradicate) {20}] [ApplyEffect {2}: Damage {3}] (5750 internal {4})",
            "[12:00:06.000] [@SinA#1|(0,0,0,0)|(500000/500000)] [] [] [Event {2}: ExitCombat {5}]",
        ]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "raid_stacks.txt"
            p.write_text("\n".join(lines), encoding="utf-8")
            fight = parse_raw_txt_log(p, player_name="SinA")
            self.assertEqual(fight.hits[0].pbuffs.get("Hungering Blade"), 3)
            self.assertIn("Vulnerable (Force)", fight.hits[0].tdebuffs)
            self.assertNotIn("Deathmark", fight.hits[0].tdebuffs)
            self.assertEqual(fight.hits[1].tdebuffs.get("Deathmark"), 15)

        # 2. Raid inlier Stage 2 lock: 28 clean hits match IR 380 within 0.05%, while 32 hits have +22% boss burn phase
        budget = load_stat_budget(85)
        curves = load_level_curves(85)
        f_raid = ParsedFight(source_path="<raid_inlier>", source_format="raw_txt", player_name="RaidSin", discipline="Assassin / Hatred", target_name="RaidBoss", duration=120.0)
        eng = build_engine_context(f_raid, level=85)
        hm = evaluate_hit_modifiers(eng, "Lightning Charge", False, {}, {})
        k_mst, k_tert = 2, 12
        mst_buf = (budget["gear_mastery"] + budget["base_mastery"] + k_mst * budget["augments"]["mastery"]["mastery"]) * 1.05
        pwr = budget["gear_power"] + budget["base_power"] + 14 * budget["augments"]["mastery"]["power"]
        max_tert = budget["gear_tertiary"] + k_tert * budget["augments"]["tertiary"]["tertiary"] + 373 + 2 * 41
        acc, alac_no_z, alac_z = 2862.0, 2283.0, 678.0
        crit_r = max_tert - acc - alac_no_z
        bd_m = eng["bonus_damage_multiplier"]
        base_bd = (0.20 * mst_buf + 0.23 * (pwr + budget["max_force_tech_power"])) * bd_m
        clean_n = int(round((hm["shp"] * curves["std_health"] + hm["coeff"] * base_bd) * hm["mit"] * hm["total_multiplier"]))
        burn_n = int(round(clean_n * 1.22))
        hits = []
        for idx_h in range(60):
            d_val = clean_n if idx_h < 28 else burn_n
            hits.append(HitRecord(t=1.0 + idx_h, ability="Lightning Charge", dmg=d_val, raw_dmg=d_val, is_crit=False, is_miss=False, dtype="energy", hp_pct=0.8, sub30=False, pbuffs={}, tdebuffs={}))
        f_raid.hits = hits
        res = solve_builds_with_engine(
            f_raid, eng, budget, curves,
            alac_no_zeal=alac_no_z, alac_with_zeal=alac_z, acc_rating=acc,
            crit_rating_hint=crit_r, bd_mult=bd_m, comp_surge=0.01,
        )
        self.assertEqual(res["status"], "matched")
        self.assertGreaterEqual(res["best_build"]["inlier_hit_share_pct"], 45.0)

    def test_healer_heal_events_path_and_dps_isolation(self):
        import tempfile
        from tools.estimate_stats import (
            build_engine_context, calc_dr, format_report,
            list_txt_players, parse_raw_txt_log,
        )

        # Synthetic Bodyguard healer raid log: 0 boss damage hits, 48 heal events across 2 raid targets
        # (including multi-target Kolto Pods HoT ticks at 7.41% alacrity -> ~0.931s tick interval,
        #  Kolto Shell normals & crits with Warden +10% passive crit dmg, and Power Surge contrast).
        curves = load_level_curves(85)
        crit_div, crit_cap = curves["crit"]
        true_crit = 4300.0
        true_bh = 14000.0
        true_alac = 0.0741  # 1.4s GCD, ~0.931s on 1.0s Kolto Pods tick
        relic_proc = 5988.0

        probe = ParsedFight(source_path="<bg_probe>", source_format="raw_txt", discipline="Mercenary / Bodyguard", duration=60.0)
        eng_bg = build_engine_context(probe, level=85)
        ks_meta = eng_bg["heal_fixed_meta"]["Kolto Shell"]
        kp_meta = eng_bg["heal_fixed_meta"]["Kolto Pods"]
        self.assertAlmostEqual(ks_meta["bonus_crit_modifier"], 0.10, places=4)

        crit_mult = 1.50 + 0.01 + ks_meta["bonus_crit_modifier"] + calc_dr(true_crit, crit_cap, crit_div, 85)
        ks_norm = int(round((ks_meta["shp"] * curves["std_health"] + ks_meta["coeff"] * true_bh) * ks_meta["total_mult"]))
        ks_crit = int(round(ks_norm * crit_mult))
        ks_ps_norm = int(round((ks_meta["shp"] * curves["std_health"] + ks_meta["coeff"] * (true_bh + relic_proc * 0.17)) * ks_meta["total_mult"]))
        kp_norm = int(round((kp_meta["shp"] * curves["std_health"] + kp_meta["coeff"] * true_bh) * kp_meta["total_mult"]))
        kp_crit = int(round(kp_norm * crit_mult))

        def _ts(s: float) -> str:
            m = int(s // 60)
            rem = s - 60 * m
            return f"14:{m:02d}:{rem:06.3f}"

        lines = [
            "[14:00:00.000] [@HealBot#1|(0,0,0,0)|(650000/650000)] [] [] [DisciplineChanged {1}: Mercenary {2}/Bodyguard {3}] (367)",
            "[14:00:01.000] [@HealBot#1|(0,0,0,0)|(650000/650000)] [] [] [Event {2}: EnterCombat {1}]",
        ]
        # Multi-target Kolto Pods HoT ticks on TankA and TankB (staggered by 0.25s to verify per-target de-interleaving!)
        tick_dt = 1.0 / (1.0 + true_alac)
        for i in range(10):
            t_a = 2.0 + i * tick_dt
            t_b = 2.25 + i * tick_dt
            v_a = f"{kp_crit}*" if (i % 2 == 1) else f"{kp_norm}"
            v_b = f"{kp_crit}*" if (i % 2 == 0) else f"{kp_norm}"
            lines.append(f"[{_ts(t_a)}] [@HealBot#1|(0,0,0,0)|(650000/650000)] [@TankA#2|(0,0,0,0)|(700000/800000)] [Kolto Pods {{10}}] [ApplyEffect {{2}}: Heal {{4}}] ({v_a})")
            lines.append(f"[{_ts(t_b)}] [@HealBot#1|(0,0,0,0)|(650000/650000)] [@TankB#3|(0,0,0,0)|(700000/800000)] [Kolto Pods {{10}}] [ApplyEffect {{2}}: Heal {{4}}] ({v_b})")
        # Kolto Shell normals & crits on TankA (with and without overheal formatting)
        t_cur = 15.0
        for i in range(8):
            lines.append(f"[{_ts(t_cur)}] [@HealBot#1|(0,0,0,0)|(650000/650000)] [@TankA#2|(0,0,0,0)|(700000/800000)] [Kolto Shell {{11}}] [ApplyEffect {{2}}: Heal {{4}}] ({ks_norm} (1200))")
            t_cur += 1.4
            lines.append(f"[{_ts(t_cur)}] [@HealBot#1|(0,0,0,0)|(650000/650000)] [@TankA#2|(0,0,0,0)|(700000/800000)] [Kolto Shell {{11}}] [ApplyEffect {{2}}: Heal {{4}}] ({ks_crit}*)")
            t_cur += 1.4
        # Power Surge proc window for Bonus Healing recovery
        lines.append(f"[{_ts(t_cur)}] [@HealBot#1|(0,0,0,0)|(650000/650000)] [=] [Power Surge {{20}}] [ApplyEffect {{2}}: Power Surge {{20}}]")
        for i in range(6):
            t_cur += 0.8
            lines.append(f"[{_ts(t_cur)}] [@HealBot#1|(0,0,0,0)|(650000/650000)] [@TankA#2|(0,0,0,0)|(700000/800000)] [Kolto Shell {{11}}] [ApplyEffect {{2}}: Heal {{4}}] ({ks_ps_norm})")
        lines.append(f"[{_ts(t_cur + 0.5)}] [@HealBot#1|(0,0,0,0)|(650000/650000)] [=] [Power Surge {{20}}] [RemoveEffect {{6}}: Power Surge {{20}}]")
        lines.append(f"[{_ts(t_cur + 2.0)}] [@HealBot#1|(0,0,0,0)|(650000/650000)] [] [] [Event {{2}}: ExitCombat {{5}}]")

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "healer_raid.txt"
            p.write_text("\n".join(lines), encoding="utf-8")
            fight = parse_raw_txt_log(p, player_name="HealBot")
            self.assertEqual(len(fight.hits), 0)
            self.assertEqual(len(fight.heals), 42)
            self.assertIn("__heal_tgt:TankA", fight.heals[0].tdebuffs)

            # Included in --all-players even with 0 offensive hits
            self.assertIn("HealBot", list_txt_players(p))

            res = estimate_stats(fight)
            self.assertEqual(res["meta"]["estimation_mode"], "healer_heal_events")
            self.assertEqual(res["accuracy"]["method"], "healer_zero_accuracy")
            self.assertEqual(res["accuracy"]["rating_min"], 0)
            self.assertAlmostEqual(res["crit"]["rating"], true_crit, delta=25)
            self.assertAlmostEqual(res["alacrity"]["total_alacrity_pct"], true_alac * 100.0, delta=0.35)
            self.assertAlmostEqual(res["offense"]["force_tech_bonus_healing"], true_bh, delta=120)
            self.assertEqual(res["offense"]["bonus_healing_method"], "heal_power_surge_ratio")

            rpt = format_report(res)
            self.assertIn("Heals: 42 | Hits: 0", rpt)
            self.assertIn("Bonus Healing (F/T):", rpt)

        # Guard: DPS discipline with heals never enters healer_heal_events mode
        f_dps = ParsedFight(
            source_path="<dps_guard>", source_format="synthetic", player_name="DpsTest",
            discipline="Mercenary / Arsenal", duration=60.0,
            heals=fight.heals,
        )
        res_dps = estimate_stats(f_dps)
        self.assertNotEqual(res_dps["meta"].get("estimation_mode"), "healer_heal_events")

    def test_same_name_effect_disambiguation_and_hidden_timed_buff_synthesis(self):
        import tempfile
        from tools.estimate_stats import (
            _buff_sig, _synthesize_hidden_and_transition_effects,
            build_engine_context, evaluate_hit_modifiers, parse_raw_txt_log,
        )

        # 1. Same-name colliding visible effects: Pyrotech Flame Dissipation
        #    eff 2 ({4325989844779268}, heat stacker) vs eff 3 ({4325989844779272}, +10% elemental dmg for 20s)
        lines = [
            "[13:00:00.000] [@PyroTest#1|(0,0,0,0)|(790000/790000)] [] [] [DisciplineChanged {1}: Powertech {2}/Pyrotech {3}] (380)",
            "[13:00:01.000] [@PyroTest#1|(0,0,0,0)|(790000/790000)] [] [] [Event {2}: EnterCombat {1}]",
            # Build 5 stacks of eff 2 ({...9268}) — NO +10% elemental damage yet!
            "[13:00:02.000] [@PyroTest#1|(0,0,0,0)|(790000/790000)] [=] [Flame Dissipation {4325989844779008}] [ApplyEffect {2}: Flame Dissipation {4325989844779268}] (1 charges {836045448953667})",
            "[13:00:03.000] [@PyroTest#1|(0,0,0,0)|(790000/790000)] [=] [Flame Dissipation {4325989844779008}] [ModifyCharges {8}: Flame Dissipation {4325989844779268}] (5 charges {836045448953667})",
            "[13:00:04.000] [@PyroTest#1|(0,0,0,0)|(790000/790000)] [Boss {99}:1|(0,0,0,0)|(9000000/10000000)] [Scorch {50}] [ApplyEffect {2}: Damage {3}] (5000 elemental {4})",
            # Trigger eff 3 ({...9272}) AND remove eff 2 ({...9268}) at the same timestamp, then re-apply eff 2 (1 stack)
            "[13:00:05.000] [@PyroTest#1|(0,0,0,0)|(790000/790000)] [=] [Flame Dissipation {4325989844779008}] [ApplyEffect {2}: Flame Dissipation {4325989844779272}]",
            "[13:00:05.000] [@PyroTest#1|(0,0,0,0)|(790000/790000)] [=] [Flame Dissipation {4325989844779008}] [RemoveEffect {6}: Flame Dissipation {4325989844779268}]",
            "[13:00:05.000] [@PyroTest#1|(0,0,0,0)|(790000/790000)] [=] [Flame Dissipation {4325989844779008}] [ApplyEffect {2}: Flame Dissipation {4325989844779268}] (1 charges {836045448953667})",
            "[13:00:07.000] [@PyroTest#1|(0,0,0,0)|(790000/790000)] [Boss {99}:1|(0,0,0,0)|(8990000/10000000)] [Scorch {50}] [ApplyEffect {2}: Damage {3}] (5500 elemental {4})",
            # Expire eff 3 ({...9272}) while eff 2 remains active
            "[13:00:26.000] [@PyroTest#1|(0,0,0,0)|(790000/790000)] [=] [Flame Dissipation {4325989844779008}] [RemoveEffect {6}: Flame Dissipation {4325989844779272}]",
            "[13:00:27.000] [@PyroTest#1|(0,0,0,0)|(790000/790000)] [Boss {99}:1|(0,0,0,0)|(8980000/10000000)] [Scorch {50}] [ApplyEffect {2}: Damage {3}] (5000 elemental {4})",
            "[13:00:30.000] [@PyroTest#1|(0,0,0,0)|(790000/790000)] [] [] [Event {2}: ExitCombat {5}]",
        ]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "pyro_fd.txt"
            p.write_text("\n".join(lines), encoding="utf-8")
            fight = parse_raw_txt_log(p, player_name="PyroTest")
            self.assertEqual(len(fight.hits), 3)
            # Hit 0: only stacker {9268}; Hit 1: both {9268} and +10% {9272}; Hit 2: only {9268}
            self.assertIn(("Flame Dissipation", "4325989844779268"), fight.hits[0].pbuff_ids)
            self.assertNotIn(("Flame Dissipation", "4325989844779272"), fight.hits[0].pbuff_ids)
            self.assertIn(("Flame Dissipation", "4325989844779272"), fight.hits[1].pbuff_ids)
            self.assertNotIn(("Flame Dissipation", "4325989844779272"), fight.hits[2].pbuff_ids)

            eng = build_engine_context(fight, level=85)
            hm0 = evaluate_hit_modifiers(eng, "Scorch", False, fight.hits[0].pbuffs, fight.hits[0].tdebuffs, pbuff_ids=fight.hits[0].pbuff_ids)
            hm1 = evaluate_hit_modifiers(eng, "Scorch", False, fight.hits[1].pbuffs, fight.hits[1].tdebuffs, pbuff_ids=fight.hits[1].pbuff_ids)
            hm2 = evaluate_hit_modifiers(eng, "Scorch", False, fight.hits[2].pbuffs, fight.hits[2].tdebuffs, pbuff_ids=fight.hits[2].pbuff_ids)
            self.assertAlmostEqual(hm1["total_multiplier"] - hm0["total_multiplier"], 0.10, places=4)
            self.assertAlmostEqual(hm2["total_multiplier"], hm0["total_multiplier"], places=4)
            # _buff_sig separates Hit 0 and Hit 1 so Stage 1 ratios never cross-pair them
            self.assertNotEqual(_buff_sig(fight.hits[0], eng=eng), _buff_sig(fight.hits[1], eng=eng))

        # 2. Blueprint-driven hidden timed buff synthesis:
        #    (a) Guardrail abstains on conditional hidden branches (Electro Net_7 has conds=True)
        #    (b) Unconditional hidden timed stat-mod effect (is_hidden=True, dur=10.0) activates on [t, t+10]
        #        and applies cleanly inside evaluate_hit_modifiers, expiring cleanly afterward.
        from types import SimpleNamespace
        f_gun = ParsedFight(
            source_path="<gun_syn>", source_format="raw_txt", player_name="GunTest",
            discipline="Commando / Gunnery", duration=30.0,
            ability_casts=[(5.0, "Electro Net"), (5.0, "Synthetic Trigger")],
            hits=[
                HitRecord(t=2.0, ability="Grav Round", dmg=5000, raw_dmg=5000, is_crit=False, is_miss=False, dtype="kinetic", hp_pct=0.8, sub30=False, pbuffs={}, tdebuffs={}),
                HitRecord(t=10.0, ability="Grav Round", dmg=5000, raw_dmg=5000, is_crit=False, is_miss=False, dtype="kinetic", hp_pct=0.8, sub30=False, pbuffs={}, tdebuffs={}),
                HitRecord(t=20.0, ability="Grav Round", dmg=5000, raw_dmg=5000, is_crit=False, is_miss=False, dtype="kinetic", hp_pct=0.8, sub30=False, pbuffs={}, tdebuffs={}),
            ],
        )
        eng_gun = build_engine_context(f_gun, level=85)
        syn_eff_entry = SimpleNamespace(
            number=1, entry=True, is_hidden=True, duration=0.0, name="Synthetic Trigger_1",
            branches=[SimpleNamespace(triggers=[{"trigger": "on_apply"}], conditions=None, actions=[{"action_type": "call_effect", "effect": 2}])],
        )
        syn_eff_hidden = SimpleNamespace(
            number=2, entry=False, is_hidden=True, duration=10.0, name="Synthetic Trigger_2",
            branches=[SimpleNamespace(triggers=[{"trigger": "on_apply"}], conditions=None, actions=[{"action_type": "modify_meta_stat", "ints": {"stat": 79}, "floats": {"amount": 0.15}}])],
        )
        syn_bp = SimpleNamespace(
            fqn="abl.test.synthetic_hidden", name="Synthetic Trigger", type="active",
            effects={1: syn_eff_entry, 2: syn_eff_hidden},
        )
        eng_gun["_player"].ability_db["abl.test.synthetic_hidden"] = syn_bp
        eng_gun["_by_fqn_eff"][("abl.test.synthetic_hidden", 2)] = (syn_bp, syn_eff_hidden)
        _synthesize_hidden_and_transition_effects(f_gun, eng_gun)
        # Guardrail: conditional Electro Net_7 is NOT falsely synthesized
        self.assertNotIn(("abl.trooper.electro_net", 7), f_gun.hits[1].synthetic_effects)
        # Unconditional hidden timed effect is active ONLY inside [5.0, 15.0]
        self.assertEqual(len(f_gun.hits[0].synthetic_effects), 0)
        self.assertIn(("abl.test.synthetic_hidden", 2), f_gun.hits[1].synthetic_effects)
        self.assertEqual(len(f_gun.hits[2].synthetic_effects), 0)


class HiddenSetupSearchTests(unittest.TestCase):
    """Elimination by missing log names, then the brute-force search over what is left."""

    HUNGERING_BLADE = "abl.itm.tactical.sow.inq_con.sin_shad.hat_sen.dps_burst_01"

    @staticmethod
    def _hit(t, ability, dmg, crit=False, **kw):
        return HitRecord(
            t=t, ability=ability, dmg=dmg, raw_dmg=dmg, is_crit=crit, is_miss=False, dtype="internal",
            hp_pct=0.8, sub30=False, pbuffs=kw.get("pbuffs", {}), tdebuffs=kw.get("tdebuffs", {}),
        )

    def _fight(self, discipline, hits, casts=(), buffs=()):
        from collections import Counter
        return ParsedFight(
            source_path="<setup_search>", source_format="synthetic", player_name="Player 1", discipline=discipline,
            duration=200.0, target_name="Boss", target_max_hp=10_000_000, hits=list(hits),
            ability_casts=list(casts), observed_buffs=Counter(buffs), gcd_histogram={1.4: 25},
        )

    def _simulated(self, discipline, abilities, worn=(), per_ability=12):
        """Fight whose hits come from the engine itself, with the talents / items in `worn` active but not logged."""
        from tools import estimate_stats as es
        curves, budget = load_level_curves(85), es.load_stat_budget(85)
        blank = self._fight(discipline, [self._hit(i, a, 1000) for i, a in enumerate(abilities)])
        eng = es.build_engine_context(blank)
        ev = es._SetupEvidence(blank, eng, curves, budget)
        changes = [ev.option_change([f]) for f in worn]
        hits, t = [], 0.0
        for i, (key, (attack, coeff, shp, _, amp), _, _) in enumerate(ev.groups):
            factor, crit_add, _, c2, s2 = ev.base[i]
            for ch in changes:
                factor *= ch[0][i][0]
                crit_add += ch[0][i][1]
            weapon = attack in (1, 2)
            base = (s2 or shp) * ev.std_health + (c2 or coeff) * (12000.0 - (ev.ftp_bd * ev.base_mult if weapon else 0.0))
            base += (1.0 + amp) * es.SETUP_WEAPON_AVG if weapon else 0.0
            for n in range(per_ability):
                t += 1.4
                crit = n % 5 < 2
                hits.append(self._hit(t, key[0], round(base * factor * ((1.7 + crit_add) if crit else 1.0)), crit))
        return self._fight(discipline, hits), eng, curves, budget

    @staticmethod
    def _slot(result, name):
        return next(s for s in result if s["slot"] == name)

    def test_option_that_never_showed_up_is_ruled_out(self):
        from tools.estimate_stats import build_engine_context, eliminate_unlogged_options
        # Four Leeching Strike crits without the buff the tactical grants on every one of them
        fight = self._fight("Assassin / Hatred", [self._hit(i, "Leeching Strike", 20000, True) for i in range(4)])
        slot = self._slot(eliminate_unlogged_options(fight, build_engine_context(fight)), "tactical")
        self.assertNotIn([self.HUNGERING_BLADE], [c["fqns"] for c in slot["choices"]])
        self.assertTrue(slot["ruled_out"])

    def test_option_without_a_real_chance_stays(self):
        from tools.estimate_stats import build_engine_context, eliminate_unlogged_options
        normals = [self._hit(i, "Leeching Strike", 10000) for i in range(10)]
        crits = [self._hit(20 + i, "Leeching Strike", 20000, True) for i in range(2)]
        for hits in (normals, crits):  # needs a crit; two crits are too few
            fight = self._fight("Assassin / Hatred", hits)
            slot = self._slot(eliminate_unlogged_options(fight, build_engine_context(fight)), "tactical")
            self.assertIn([self.HUNGERING_BLADE], [c["fqns"] for c in slot["choices"]])

    def test_effect_that_needs_a_second_target_is_never_missed(self):
        from tools.estimate_stats import build_engine_context, eliminate_unlogged_options
        fight = self._fight("Assassin / Darkness", [self._hit(i, "Depredating Volts", 9000) for i in range(80)])
        slot = self._slot(eliminate_unlogged_options(fight, build_engine_context(fight)), "23")
        self.assertIn("Chained Volts", [c["name"] for c in slot["choices"]])

    def test_search_finds_a_talent_that_is_never_logged(self):
        from tools.estimate_stats import search_hidden_setup
        abilities = ["Corrosive Dart", "Followthrough", "Penetrating Blasts", "Suppressive Fire", "Takedown"]
        worn = "Energy Barrel"
        probe, eng, curves, budget = self._simulated("Sniper / Marksmanship", abilities)
        tier = next(t for t in eng["unresolved_tree_tiers"] if t["tier"] == "39")
        fqns = next(c["fqns"] for c in tier["choices"] if c["name"] == worn)
        fight, eng, curves, budget = self._simulated("Sniper / Marksmanship", abilities, worn=fqns)
        slot = self._slot(search_hidden_setup(fight, eng, curves, budget)["slots"], "39")
        self.assertEqual((slot["status"], slot["fits"]), ("found", [worn]))
        self.assertTrue(slot["ruled_out_by_hits"])

    def test_options_that_change_nothing_are_listed_not_guessed(self):
        from tools.estimate_stats import search_hidden_setup
        fight, eng, curves, budget = self._simulated(
            "Assassin / Hatred", ["Creeping Terror", "Discharge", "Thrash", "Execution", "Lightning Charge"]
        )
        slot = self._slot(search_hidden_setup(fight, eng, curves, budget)["slots"], "51")
        self.assertEqual(slot["status"], "open")
        self.assertFalse(slot["testable"])
        self.assertEqual(len(slot["fits"]), 3)

    def test_every_setup_is_judged_on_the_same_hits(self):
        """A talent must not look better by pushing hits over the supercrit cutoff and out of the evidence."""
        from tools import estimate_stats as es
        fight, eng, curves, budget = self._simulated("Assassin / Hatred", ["Creeping Terror", "Discharge", "Thrash", "Execution"])
        ev = es._SetupEvidence(fight, eng, curves, budget)
        ev.base = [b and (b[0], b[1], 0.25, b[3], b[4]) for b in ev.base]
        over = tuple((1.0, 0.0, 0.10) for _ in ev.groups)
        same = ev.score([None])
        # +10% crit chance on everything is absorbed by the fitted crit chance, so the score cannot move.
        self.assertAlmostEqual(ev.score([(over, 1.0)])[0], same[0], places=6)

    def test_known_slot_is_kept(self):
        from tools.estimate_stats import search_hidden_setup
        fight, eng, curves, budget = self._simulated("Assassin / Hatred", ["Creeping Terror", "Discharge", "Thrash", "Execution"])
        tier = next(t for t in eng["unresolved_tree_tiers"] if t["tier"] == "43")
        pick = tier["choices"][1]
        res = search_hidden_setup(fight, eng, curves, budget, known={"43": pick["fqns"]})
        slot = self._slot(res["slots"], "43")
        self.assertEqual((slot["status"], slot["fits"]), ("settled_elsewhere", [pick["name"]]))

    def test_report_lists_what_was_ruled_out_and_what_is_unknown(self):
        from tools.estimate_stats import estimate_stats, format_report
        fight, *_ = self._simulated(
            "Assassin / Hatred", ["Creeping Terror", "Discharge", "Thrash", "Execution", "Lightning Charge"]
        )
        fight.hits += [self._hit(300 + i, "Leeching Strike", 20000, True) for i in range(4)]
        report = format_report(estimate_stats(fight, level_override=85))
        self.assertIn("Tactical: not ", report)
        self.assertIn("Not visible in this log: ", report)


class UnknownBuffAndSupercritProcTests(unittest.TestCase):
    """Boss buffs the game data does not know, and Mastery Surge on hits that already sit at 100% crit chance."""

    BD, C0, SHEET = 12000.0, 0.62, 0.42

    def _fight(self, states, buffs=(), debuffs=()):
        """states: (ability, crit, pbuffs, tdebuffs, factor, repeats); damage comes from the engine's own modifiers."""
        from collections import Counter
        from tools import estimate_stats as es
        curves = load_level_curves(85)
        div, cap = curves["mastery"]
        mastery = 24500.0

        def _make(dmg_of):
            hits, t = [], 0.0
            for ability, crit, pb, td, factor, repeats in states:
                for _ in range(repeats):
                    t += 1.1
                    d = dmg_of(ability, crit, pb, td, factor)
                    hits.append(HitRecord(
                        t=t, ability=ability, dmg=d, raw_dmg=d, is_crit=crit, is_miss=False, dtype="internal",
                        hp_pct=0.8, sub30=False, pbuffs=dict(pb), tdebuffs=dict(td),
                    ))
            return ParsedFight(
                source_path="<unknown_buffs>", source_format="synthetic", player_name="Player 1",
                discipline="Assassin / Hatred", duration=t, target_name="Boss", target_max_hp=10_000_000, hits=hits,
                observed_buffs=Counter(buffs), observed_debuffs=Counter(debuffs), gcd_histogram={1.3: 25},
            )

        eng = es.build_engine_context(_make(lambda *_: 1000))
        mult = eng["bonus_damage_multiplier"]

        def _damage(ability, crit, pb, td, factor):
            hm = es.evaluate_hit_modifiers(eng, ability, False, dict(pb), dict(td))
            proc = 5988.0 * 1.05 if es.MASTERY_SURGE_NAME in pb else 0.0
            base = hm["shp"] * curves["std_health"] + hm["coeff"] * (self.BD + 0.20 * proc * mult)
            if crit:
                p = self.SHEET + hm["bonus_crit_chance"] - 0.05
                p += calc_dr(mastery + proc, cap, div, 85) - calc_dr(mastery, cap, div, 85)
                base *= 1.0 + self.C0 * max(1.0, p)
            return round(base * hm["mit"] * hm["total_multiplier"] * factor)

        return _make(_damage), eng

    def test_mastery_surge_on_capped_crits_does_not_lower_bonus_damage(self):
        from tools.estimate_stats import estimate_stats, evaluate_hit_modifiers
        befall, lashes, surge = {"Befall": 1}, {"Languishing Lashes": 1}, {"Mastery Surge": 1}
        terror = {**lashes, "Escalating Terror": 1}
        states = []
        for ab in ("Creeping Terror", "Discharge"):
            states += [
                (ab, False, lashes, befall, 1.0, 6), (ab, True, lashes, befall, 1.0, 6),
                (ab, True, terror, befall, 1.0, 12), (ab, True, {**terror, **surge}, befall, 1.0, 12),
            ]
        fight, eng = self._fight(states, buffs=["Escalating Terror", "Languishing Lashes", "Mastery Surge"], debuffs=["Befall"])
        hm = evaluate_hit_modifiers(eng, "Creeping Terror", False, terror, befall)
        self.assertGreater(self.SHEET + hm["bonus_crit_chance"] - 0.05, 1.0)
        offense = estimate_stats(fight, level_override=85)["offense"]
        self.assertEqual(offense["bonus_damage_method"], "mastery_surge_ratio")
        self.assertTrue(offense["mastery_surge_supercrit_corrected"])
        self.assertAlmostEqual(offense["force_tech_bonus_damage"], self.BD, delta=0.02 * self.BD)

    def test_mastery_surge_below_the_cap_is_left_alone(self):
        from tools.estimate_stats import estimate_stats
        states = []
        for ab in ("Creeping Terror", "Discharge"):
            for crit in (False, True):
                states += [(ab, crit, {}, {}, 1.0, 6), (ab, crit, {"Mastery Surge": 1}, {}, 1.0, 6)]
        fight, _ = self._fight(states, buffs=["Mastery Surge"])
        offense = estimate_stats(fight, level_override=85)["offense"]
        self.assertFalse(offense["mastery_surge_supercrit_corrected"])
        self.assertAlmostEqual(offense["force_tech_bonus_damage"], self.BD, delta=0.01 * self.BD)

    def _mastery_result(self, hidden_crit):
        """Hatred DoTs with and without Mastery Surge, below and above 100% crit chance; true buffed Mastery is 24500."""
        from tools.estimate_stats import estimate_stats
        div, cap = load_level_curves(85)["mastery"]
        # 5% base + 5% class buff + 1% companion + crit rating (C0 - 0.51) + Mastery + anything the tool cannot know
        self.SHEET = 0.11 + (self.C0 - 0.51) + calc_dr(24500.0, cap, div, 85) + hidden_crit
        states, befall, lashes = self._capped_states()
        surge, terror = {"Mastery Surge": 1}, {"Escalating Terror": 1}
        for ab in ("Creeping Terror", "Discharge"):
            states += [
                (ab, True, lashes, befall, 1.0, 6), (ab, True, {**lashes, **surge}, befall, 1.0, 6),
                (ab, True, {**lashes, **terror}, befall, 1.0, 6), (ab, True, {**lashes, **terror, **surge}, befall, 1.0, 6),
            ]
        fight, _ = self._fight(
            states, buffs=["Escalating Terror", "Languishing Lashes", "Mastery Surge"], debuffs=["Befall"]
        )
        return estimate_stats(fight, level_override=85)

    def test_impossible_power_gives_way_to_legal_gear(self):
        """The relic shift said 18576 Mastery, which left 25357 Power; legal gear with that Bonus Damage has about 18500."""
        from unittest.mock import patch
        from tools import estimate_stats as es
        build = {"mastery_buffed": 26402, "mastery_unbuffed": 25145, "power": 18539, "bd_err_pct": 0.1, "guild_perk": "zeal", "stim": "none"}
        joint = {"status": "matched", "best_build": build, "candidate_count": 1, "guild_perk_options": ["zeal"], "stim_options": ["none"]}
        for bonus, expected in ((14500.0, "legal_build_from_bonus_damage"), (self.BD, "mastery_surge_supercrit_shift")):
            with patch.object(self, "BD", bonus), patch.object(es, "solve_joint_build", return_value=joint), patch.object(
                es, "solve_builds_with_engine", return_value={"status": "no_ir380_match", "candidate_count": 0}
            ):
                offense = self._mastery_result(0.05 - 0.012)["offense"]  # hidden crit: only the relic reading is left
            self.assertEqual(offense["mastery_method"], expected)
            if bonus > self.BD:
                self.assertEqual((offense["mastery_buffed"], offense["power_est"]), (26402, 18539))

    def test_mastery_comes_from_the_crit_chance_when_both_readings_agree(self):
        offense = self._mastery_result(0.05)["offense"]  # +5% = guild perk
        self.assertEqual(offense["mastery_method"], "supercrit_sheet_crit_inversion")
        self.assertIsNotNone(offense["mastery_from_relic_shift"])
        self.assertIsNone(offense["mastery_conflict"])
        self.assertAlmostEqual(offense["mastery_buffed"], 24500, delta=150)

    def test_unknown_crit_buff_falls_back_to_the_relic_reading(self):
        from tools.estimate_stats import format_report
        res = self._mastery_result(0.05 - 0.012)  # 1.2% off: ~4000 Mastery
        offense = res["offense"]
        self.assertEqual(offense["mastery_method"], "mastery_surge_supercrit_shift")
        self.assertIsNotNone(offense["mastery_conflict"])
        self.assertAlmostEqual(offense["mastery_buffed"], 24500, delta=1000)
        self.assertIn("Mastery is uncertain", format_report(res))

    def _capped_states(self):
        """Hatred DoTs below and above 100% crit chance; Escalating Terror makes the difference."""
        befall, lashes = {"Befall": 1}, {"Languishing Lashes": 1}
        states = []
        for ab in ("Creeping Terror", "Discharge"):
            states += [
                (ab, False, lashes, befall, 1.0, 6), (ab, True, lashes, befall, 1.0, 6),
                (ab, True, {**lashes, "Escalating Terror": 1}, befall, 1.0, 12),
            ]
        return states, befall, lashes

    def test_crit_buff_is_only_read_from_abilities_it_affects(self):
        """Recklessness (+60%) does nothing for DoTs: a stray ratio must not beat Escalating Terror (+25%)."""
        from tools.estimate_stats import estimate_stats
        states, befall, lashes = self._capped_states()
        stray = {**lashes, "Escalating Terror": 1, "Recklessness": 1}
        states += [("Creeping Terror", True, stray, befall, 1.0973, 1)]
        fight, _ = self._fight(states, buffs=["Escalating Terror", "Languishing Lashes", "Recklessness"], debuffs=["Befall"])
        crit = estimate_stats(fight, level_override=85)["crit"]
        self.assertEqual(crit["autocrit_buff"], "Escalating Terror")
        self.assertAlmostEqual(crit["sheet_crit_from_supercrit_pct"], 100.0 * self.SHEET, delta=0.3)

    def test_two_agreeing_pairs_are_not_overruled(self):
        """A boss mechanic can change the crits of other states; two pairs from different states are proof enough."""
        from tools.estimate_stats import estimate_stats
        surge = {"Mastery Surge": 1}
        states = [
            ("Creeping Terror", False, {}, {}, 1.0, 1), ("Creeping Terror", True, {}, {}, 1.0, 1),
            ("Creeping Terror", False, surge, {}, 1.0, 1), ("Creeping Terror", True, surge, {}, 1.0, 1),
            ("Creeping Terror", True, {"Escalating Terror": 1}, {}, 0.85, 6),
        ]
        fight, _ = self._fight(states, buffs=["Escalating Terror", "Mastery Surge"])
        crit = estimate_stats(fight, level_override=85)["crit"]
        self.assertAlmostEqual(crit["base_crit_multiplier_pct"], 100.0 * self.C0, delta=0.1)

    def test_several_equal_crits_are_not_overruled_by_other_abilities(self):
        """Hidden +10% crit damage on some DoTs must not replace a pair that the ability's own crits confirm."""
        from tools.estimate_stats import estimate_stats
        terror = {"Escalating Terror": 1}
        dots = [
            ("Creeping Terror", False, {}, {}, 1.0, 1), ("Creeping Terror", True, terror, {}, 1.0 + 0.10 / (1.0 + self.C0), 6),
        ]
        same_state = [("Lightning Charge", True, {}, {}, 1.0, 3)]
        other_state = [("Lightning Charge", True, {}, {}, 1.0, 1), ("Lightning Charge", True, terror, {}, 1.0, 3)]
        for crits in (same_state, other_state):
            states = [("Lightning Charge", False, {}, {}, 1.0, 1), *crits, *dots]
            fight, _ = self._fight(states, buffs=["Escalating Terror"])
            crit = estimate_stats(fight, level_override=85)["crit"]
            self.assertAlmostEqual(crit["base_crit_multiplier_pct"], 100.0 * self.C0, delta=0.1)

    def test_crit_buff_with_several_effects_of_one_name_is_recognised(self):
        from collections import Counter
        from tools.estimate_stats import _crit_buff_names_ability, build_engine_context
        fight = ParsedFight(
            source_path="<berserk>", source_format="synthetic", player_name="Player 1", duration=10.0, hits=[],
            discipline="Marauder / Annihilation", target_name="Boss", observed_buffs=Counter(["Berserk"]),
        )
        eng = build_engine_context(fight)
        self.assertTrue(_crit_buff_names_ability(eng, "Berserk", "Bleeding (Deadly Saber)"))
        eng = build_engine_context(replace(fight, discipline="Assassin / Hatred", observed_buffs=Counter(["Recklessness"])))
        self.assertFalse(_crit_buff_names_ability(eng, "Recklessness", "Creeping Terror"))

    def test_one_odd_crit_does_not_set_the_crit_rating(self):
        from tools.estimate_stats import estimate_stats
        # The only crit in a normal hit's own state is 3% off; the crits of two abilities in another state agree.
        terror = {"Escalating Terror": 1}
        states = [
            ("Creeping Terror", False, {}, {}, 1.0, 1), ("Creeping Terror", True, {}, {}, 0.97, 1),
            ("Creeping Terror", True, terror, {}, 1.0, 6),
            ("Discharge", False, {}, {}, 1.0, 1), ("Discharge", True, terror, {}, 1.0, 6),
        ]
        fight, _ = self._fight(states, buffs=["Escalating Terror"])
        crit = estimate_stats(fight, level_override=85)["crit"]
        self.assertAlmostEqual(crit["base_crit_multiplier_pct"], 100.0 * self.C0, delta=0.1)

    def _with_buff(self, name, factor, stacks=1):
        states = []
        for ab in ("Creeping Terror", "Discharge", "Lightning Charge"):
            for crit in (False, True):
                states += [(ab, crit, {}, {}, 1.0, 5), (ab, crit, {name: stacks}, {}, factor, 5)]
        return self._fight(states, buffs=[name])

    def test_unknown_buff_is_measured_and_taken_out(self):
        from tools.estimate_stats import measure_unknown_buffs, remove_unknown_buffs
        fight, eng = self._with_buff("Strange Boss Aura", 1.14, stacks=2)
        found = measure_unknown_buffs(fight, eng)
        self.assertEqual([(b["name"], b["stacks"]) for b in found], [("Strange Boss Aura", 2)])
        self.assertAlmostEqual(found[0]["factor"], 1.14, delta=0.001)
        clean = remove_unknown_buffs(fight, found)
        for ab in ("Creeping Terror", "Discharge"):
            normals = [h.dmg for h in clean.hits if h.ability == ab and not h.is_crit]
            self.assertLessEqual(max(normals) - min(normals), 2)
        self.assertGreater(max(h.dmg for h in fight.hits), max(h.dmg for h in clean.hits))  # original untouched

    def test_buff_without_effect_is_not_reported(self):
        from tools.estimate_stats import measure_unknown_buffs
        fight, eng = self._with_buff("Strange Boss Aura", 1.0)
        self.assertEqual(measure_unknown_buffs(fight, eng), [])

    def test_class_buffs_are_only_blamed_for_what_the_game_files_allow(self):
        from tools.estimate_stats import measure_unknown_buffs
        for name, factor, expected in (("Kolto Shell", 1.14, 0), ("Bloodthirst", 0.9, 0), ("Bloodthirst", 1.07, 1)):
            fight, eng = self._with_buff(name, factor)
            self.assertEqual(len(measure_unknown_buffs(fight, eng)), expected, (name, factor))

    def test_legal_gear_decides_whether_a_buff_is_taken_out(self):
        from unittest.mock import patch
        from tools import estimate_stats as es
        fight, _ = self._with_buff("Strange Boss Aura", 1.14)

        def _solver(untouched_is_legal):
            def _solve(f, *_, **__):
                untouched = any("Strange Boss Aura" in h.pbuffs for h in f.hits)
                return {"status": "matched" if untouched == untouched_is_legal else "no_ir380_match", "candidate_count": 0}
            return _solve

        for untouched_is_legal, expected in ((False, 1), (True, 0)):
            with patch.object(es, "solve_builds_with_engine", side_effect=_solver(untouched_is_legal)):
                res = es.estimate_stats(fight, level_override=85)
            self.assertEqual(len(res["meta"]["unknown_buffs"]), expected)


class AlacrityFromTicksTests(unittest.TestCase):
    """A dummy fight with a known 15.50% on the character sheet read 16.8%."""

    def _fight(self, alacrity, gcd=None, late=0.17, applications=8, casts=None):
        hits, t = [], 0.0
        tick = 3.0 / (1.0 + alacrity)
        for ability in ("Creeping Terror", "Discharge"):
            for _ in range(applications):
                # The first tick after a cast is logged late, the others keep their rhythm.
                for n in range(6):
                    at = t + n * tick + (late if n == 0 else 0.0)
                    hits.append(HitRecord(
                        t=round(at, 3), ability=ability, dmg=1000, raw_dmg=1000, is_crit=False, is_miss=False,
                        dtype="internal", hp_pct=0.8, sub30=False, pbuffs={}, tdebuffs={},
                    ))
                t += 5.4 * tick
        return ParsedFight(
            source_path="<ticks>", source_format="synthetic", player_name="Player 1", discipline="Assassin / Hatred",
            duration=t, hits=hits, gcd_histogram=gcd or {},
        )

    def _read(self, fight):
        from tools.estimate_stats import _estimate_alacrity
        ticks = {"Creeping Terror": 3.0, "Discharge": 3.0}
        return _estimate_alacrity(fight, load_level_curves(85), base_tick_by_name=ticks)

    def test_late_first_tick_does_not_raise_alacrity(self):
        for alacrity in (0.075, 0.155, 0.20):
            self.assertAlmostEqual(self._read(self._fight(alacrity))["total_alacrity_pct"], 100 * alacrity, delta=0.05)

    def test_global_cooldown_is_a_lower_limit(self):
        # 1.3 s needs at least 15.38%
        res = self._read(self._fight(0.150, gcd={1.3: 60, 1.4: 5}))
        self.assertEqual((res["total_alacrity_pct"], res["gcd_tier"]), (15.38, 1.3))
        self.assertAlmostEqual(self._read(self._fight(0.158, gcd={1.3: 60}))["total_alacrity_pct"], 15.8, delta=0.05)

    def test_shorter_cooldown_counts_only_when_the_ticks_are_close_to_it(self):
        close = self._read(self._fight(0.151, gcd={1.4: 40, 1.3: 20}))
        self.assertEqual((close["total_alacrity_pct"], close["gcd_tier"]), (15.38, 1.3))
        # Two casts landing close together in a raid are no proof of 25% Alacrity.
        far = self._read(self._fight(0.155, gcd={1.3: 40, 1.2: 20}))
        self.assertAlmostEqual(far["total_alacrity_pct"], 15.5, delta=0.05)

    def test_stim_named_in_the_log_is_the_only_one_tried(self):
        from collections import Counter
        from tools.estimate_stats import _stims_in_log, load_stat_budget
        budget = load_stat_budget(85)
        fight = self._fight(0.155)
        self.assertEqual({s["id"] for s in _stims_in_log(fight, budget)}, {"versatile", "proficient", "none"})
        fight.observed_buffs = Counter(["Advanced Kyrprax Proficient Stim"])
        self.assertEqual([s["id"] for s in _stims_in_log(fight, budget)], ["proficient"])


class OperationsMasteryPerkTests(unittest.TestCase):
    """The guild perk Operations Mastery III (+8%) writes nothing into the log; the relic gains give it away."""

    PROC = 5988.0

    def _gains(self, factor, mastery=23484.0, power=18498.0, power_proc=PROC):
        """Mastery Surge, Power Surge and adrenal ratios of a player with these unbuffed stats (10% health share)."""
        base = 0.20 * mastery * factor + 0.23 * (power + 11740.0) + 2181.0 / 1.05
        return (
            1.0 + 0.20 * self.PROC * factor / base, 1.0 + 0.23 * power_proc / base, (1.0 + 0.23 * 1005.0 / base, 1005.0),
        )

    def _perk(self, ms, ps, adrenal):
        from tools.estimate_stats import _operations_mastery_perk, load_stat_budget
        return _operations_mastery_perk(ms, ps, adrenal, load_stat_budget(85), 1.05)

    def test_each_rank_is_recognised(self):
        for perk in (0.0, 0.04, 0.06, 0.08):
            ms, ps, adrenal = self._gains(1.05 + perk)
            self.assertEqual(self._perk(ms, ps, adrenal), perk)
            self.assertEqual(self._perk(ms, ps, None), perk)
            self.assertEqual(self._perk(ms, None, adrenal), perk)

    def test_measured_raid_fight(self):
        self.assertEqual(self._perk(1.09435, 1.09603, (1.01614, 1005.0)), 0.08)

    def test_a_weaker_power_relic_is_not_taken_for_the_perk(self):
        ms, ps, adrenal = self._gains(1.05, power_proc=5564.0)  # gives the same ratio as +8% Mastery
        self.assertEqual(self._perk(ms, ps, adrenal), 0.0)  # the adrenal contradicts it
        ms, ps, _ = self._gains(1.05, mastery=20000.0, power=15500.0, power_proc=5564.0)
        self.assertEqual(self._perk(ms, ps, None), 0.0)  # lower gear: not enough to be sure

    def test_without_a_second_source_nothing_is_claimed(self):
        self.assertEqual(self._perk(1.095, None, None), 0.0)

    def test_builds_use_the_perk(self):
        from tools.estimate_stats import load_stat_budget, mastery_mult, solve_discrete_mastery_power
        budget = load_stat_budget(85)
        self.assertAlmostEqual(mastery_mult(budget), 1.05)
        budget = {**budget, "mastery_perk": 0.08}
        self.assertAlmostEqual(mastery_mult(budget), 1.13)
        bonus = (0.20 * 23422.0 * 1.13 + 0.23 * (18498.0 + 11740.0)) * 1.05
        found = solve_discrete_mastery_power(budget, min_tertiary=10000.0, force_bonus_damage=bonus, bd_mult=1.05)
        self.assertAlmostEqual(found["best_mastery_buffed"] / 1.13, 23422.0, delta=100.0)


class FightSplitTests(unittest.TestCase):
    """Dying logs no ExitCombat, so an evening of wipes used to be one fight of 89 minutes."""

    @staticmethod
    def _events(*rows):
        kinds = {"in": ("Event", "EnterCombat"), "out": ("Event", "ExitCombat"), "hit": ("ApplyEffect", "Damage"), "die": ("Event", "Death")}
        return [(float(t), "Player 1", "Boss", None, None, "", *kinds[k], "", "") for t, k in rows]

    def _times(self, *rows):
        from tools.estimate_stats import fight_segments
        events = self._events(*rows)
        return [(events[a][0], events[b][0]) for a, b in fight_segments(events)]

    def test_wipe_ends_the_fight_at_its_last_damage(self):
        self.assertEqual(
            self._times((0, "in"), (5, "hit"), (100, "hit"), (101, "die"), (180, "in"), (185, "hit"), (300, "hit"), (301, "out")),
            [(0.0, 100.0), (180.0, 301.0)],
        )

    def test_revive_during_the_fight_does_not_split_it(self):
        self.assertEqual(
            self._times((0, "in"), (50, "hit"), (51, "die"), (60, "hit"), (68, "hit"), (70, "in"), (120, "hit"), (121, "out")),
            [(0.0, 121.0)],
        )

    def test_stealth_drop_stays_one_fight_and_an_open_end_stops_at_the_last_damage(self):
        self.assertEqual(self._times((0, "in"), (9, "hit"), (10, "out"), (13, "in"), (40, "hit"), (90, "die")), [(0.0, 40.0)])


class OverlappingProcTests(unittest.TestCase):
    """A second relic makes the first look weaker, which read as 10% more Bonus Damage and 6000 more Power."""

    BASE = 14003.0  # Bonus Damage / multiplier + health part of a level 85 Marauder with 12522 Bonus Damage

    @staticmethod
    def _pair(ratio, ability="Force Rend", **pbuffs):
        return {"ability": ability, "ratio": ratio, "pbuffs": pbuffs, "n_a": 2, "n_b": 2}

    def test_pairs_with_another_relic_active_are_put_right(self):
        from tools.estimate_stats import _against_plain_hits
        ms, ps = 0.21 * 5988.0, 0.23 * 5988.0
        shifted = self._pair(1.0 + ps / (self.BASE + ms), **{"Mastery Surge": 1})
        self.assertAlmostEqual(shifted["ratio"], 1.0903, places=3)  # as logged; 1.0983 without the other relic
        self.assertAlmostEqual(_against_plain_hits([shifted], ps)[0]["ratio"], 1.0 + ps / self.BASE, places=6)

    def test_plain_pairs_are_used_alone(self):
        from tools.estimate_stats import _against_plain_hits
        plain = self._pair(1.0983)
        self.assertEqual(_against_plain_hits([self._pair(1.0903, **{"Mastery Surge": 1}), plain], 0.23 * 5988.0), [plain])

    def test_two_agreeing_pairs_beat_one_with_more_hits(self):
        from tools.estimate_stats import _cluster_ratios, _cluster_support
        lone = {**self._pair(1.1732), "n_a": 6, "n_b": 1}
        pairs = [lone, {**self._pair(1.09607), "n_b": 1}, {**self._pair(1.09608, "Scorch"), "n_a": 1}]
        self.assertAlmostEqual(max(_cluster_ratios(pairs, tol=0.002), key=_cluster_support)["median"], 1.09607, places=4)


if __name__ == "__main__":
    unittest.main()
