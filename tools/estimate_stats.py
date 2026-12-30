"""Deterministic SWTOR player stat estimator from Parsely HTML exports or raw combat logs (.txt).

Uses pure log-timeline reconstruction and combat-math curve inversion (no AI):
  Stage 1 (Direct Log Inversion):
    - Auto-detects zero-variance abilities from repeated hits under identical buff/debuff states.
    - Critical Multiplier & Critical Rating from matched Crit/Normal pairs and Critical Surge DR slope.
    - Supercrit / autocrit cross-check (e.g. Shadowcraft) for pre-buff crit chance.
    - Alacrity from GCD mode and periodic DoT tick intervals (with and without 5% guild Zeal).
    - Bonus Damage, Mastery, and Power+Force/Tech Power from Attack Adrenal and Mastery Surge ratios.
    - Accuracy floor (or empirical estimate when misses occur).
  Stage 2 (Soft Tier-Budget & Zeal Cross-Check):
    - Uses minimal tier lookup tables (relic proc values and rough DPS tertiary budgets) to infer
      relic tier, distinguish Zeal vs. no-Zeal, and provide a clearly labeled fallback when a stat
      has no direct signal in the log — never overriding direct Stage 1 measurements.

Usage:
    .\\tools\\pyclean.exe tools\\estimate_stats.py "path\\to\\Parsely - Log View.htm"
    .\\tools\\pyclean.exe tools\\estimate_stats.py "path\\to\\combat_log.txt" --fight 1 --json
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import re
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


# ---------------------------------------------------------------------------
# Minimal game-tier constants (Stage 1 lookup + Stage 2 soft sanity check)
# ---------------------------------------------------------------------------

DEFAULT_LEVEL = 85
DEFAULT_RELIC_PROC = 5988.0
# Two standard deviations of the Alacrity Rating read from DoT ticks (measured: 0.26 percentage points = ~150 rating)
ALACRITY_NOISE_RATING = 300.0
# Two Mastery readings further apart than this cannot both be noise: 2000 Mastery = 0.6% crit chance, while the relic
# shift was at most ~850 off. The sheet crit chance then most likely contains an unknown crit buff.
MASTERY_CONFLICT_RATING = 2000.0
# Power this far above the most any legal gear gives cannot be measurement error of Bonus Damage
LEGAL_POWER_SLACK = 1000.0
# Guild perks Operations / Flashpoint Mastery I-III (abl.gld.perk.operations_increase_stats_*), added to the 5% class buff
OPERATIONS_MASTERY_PERKS = (0.04, 0.06, 0.08)
OPERATIONS_MASTERY_TOLERANCE = 0.008
# Most a relic proc can add to a hit: 5988 Power on the Bonus Damage of low gear
PROC_MAX_GAIN = 0.20
# A build this close to the hits (percent, typical hit) knows Bonus Damage better than a single proc ratio
BUILD_TRUSTED_ERR = 0.5
BUILD_BONUS_MAX_OFF = 0.03
# Temporary crit chance up to which a hit stays below 100% even with the best sheet crit chance (~47%) + Mastery Surge
MS_SAFE_ACTIVE_CC = 0.5001  # game data stores 0.2 as 0.20000000298

# An older relic is only read from the Critical Surge ratio when it explains the crit multiplier this well
RELIC_TIER_MAX_ERR = 0.015
# Known relic proc amounts (IR 380 current cap, plus IR 344 legacy relics at Level 85)
KNOWN_RELIC_PROCS: tuple[float, ...] = (5988.0, 4220.0)

# Plausible unbuffed Mastery floor at Level 80-85 (rejects noisy non-supercrit Mastery Surge clusters)
MIN_PLAUSIBLE_MASTERY_UNBUFFED = 8000.0

# Known Attack Adrenal flat Power values
ADRENAL_POWER: dict[str, float] = {
    "Advanced Polybiotic Attack Adrenal": 1005.0,
    "Advanced Kyrprax Attack Adrenal": 725.0,
}

# Known Critical Adrenal buff names (temporary Critical Rating spike; excluded from baseline Crit/Supercrit pairs)
CRITICAL_ADRENAL_NAMES: frozenset[str] = frozenset({
    "Advanced Polybiotic Critical Adrenal",
    "Advanced Kyrprax Critical Adrenal",
})

# Exact .tor-verified Level 85 (IR 380 + Aug 318) fallback stat budget (matching tools/build_leaderboard_rules.py)
_FALLBACK_BUDGET_L85: dict[str, Any] = {
    "gear_mastery": 1829 * 10 + 1829 * 2,
    "gear_power": 1310 * 10 + 683 * 2 + 423 * 2,
    "gear_tertiary": 918 * 10,
    "base_mastery": 1150,
    "base_power": 218,
    "max_force_tech_power": 11740,
    "tolerance": 25,
    "augment_slots": 14,
    "augments": {
        "tertiary": {"mastery": 0, "power": 212, "tertiary": 162},
        "mastery": {"mastery": 162, "power": 212, "tertiary": 0},
    },
    "crystal_slots": 2,
    "crystal_stat": 41,
    "stims": [
        {"id": "versatile", "mastery": 264, "power": 109, "tertiary": 0},
        {"id": "proficient", "mastery": 0, "power": 0, "tertiary": 373},
    ],
}


def load_stat_budget(level: int = DEFAULT_LEVEL) -> dict[str, Any]:
    """Loads exact .tor-derived Level 85 leaderboard stat_budget (from tools/build_leaderboard_rules.py)."""
    _ = level
    try:
        import importlib.util

        blr_path = REPO_ROOT / "tools" / "build_leaderboard_rules.py"
        if blr_path.is_file():
            spec = importlib.util.spec_from_file_location("_blr", blr_path)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                rules = mod.build_leaderboard_rules(env="live", swtorsim_root=REPO_ROOT)
                budget = rules.get("stat_budget")
                if isinstance(budget, dict) and "gear_tertiary" in budget:
                    return budget
    except Exception:
        pass
    return dict(_FALLBACK_BUDGET_L85)


def is_stat_combination_feasible(
    mastery: float,
    power: float,
    tertiary: float,
    budget: dict[str, Any],
) -> bool:
    """Exact Python mirror of functions/_lib/legality.js :: isStatCombinationFeasible.

    Checks whether (mastery, power, tertiary) is achievable with <= 14 augments,
    <= 2 crystals, and 1 stim (Versatile or Proficient) under `budget`.
    """
    tol = float(budget.get("tolerance", 0) or 0)
    base_mst = float(budget["gear_mastery"]) + float(budget["base_mastery"])
    base_pwr = float(budget["gear_power"]) + float(budget["base_power"])
    base_tert = float(budget["gear_tertiary"])
    aug_slots = int(budget.get("augment_slots", 14) or 14)
    mst_aug = budget["augments"]["mastery"]
    tert_aug = budget["augments"]["tertiary"]
    c_slots = int(budget.get("crystal_slots", 2) or 2)
    c_val = float(budget.get("crystal_stat", 41) or 41)
    stims = budget.get("stims") or [{"mastery": 0, "power": 0, "tertiary": 0}]

    for stim in stims:
        s_mst = float(stim.get("mastery", 0))
        s_pwr = float(stim.get("power", 0))
        s_tert = float(stim.get("tertiary", 0))
        for k_mst in range(aug_slots + 1):
            k_tert = aug_slots - k_mst
            aug_mst = k_mst * float(mst_aug["mastery"]) + k_tert * float(tert_aug["mastery"])
            aug_pwr = k_mst * float(mst_aug["power"]) + k_tert * float(tert_aug["power"])
            aug_tert = k_mst * float(mst_aug["tertiary"]) + k_tert * float(tert_aug["tertiary"])
            for c_tert in range(c_slots + 1):
                for c_mst in range(c_slots - c_tert + 1):
                    c_pwr = c_slots - c_tert - c_mst
                    max_mst = base_mst + aug_mst + s_mst + c_mst * c_val + tol
                    max_pwr = base_pwr + aug_pwr + s_pwr + c_pwr * c_val + tol
                    max_tert = base_tert + aug_tert + s_tert + c_tert * c_val + tol
                    if mastery <= max_mst and power <= max_pwr and tertiary <= max_tert:
                        return True
    return False


def max_feasible_mastery(budget: dict[str, Any]) -> float:
    """Returns the exact maximum legal unbuffed Mastery under `budget` (all Mastery augments + Versatile stim + crystals)."""
    tol = float(budget.get("tolerance", 0) or 0)
    base_mst = float(budget["gear_mastery"]) + float(budget["base_mastery"])
    aug_slots = int(budget.get("augment_slots", 14) or 14)
    mst_aug = float(budget["augments"]["mastery"]["mastery"])
    c_slots = int(budget.get("crystal_slots", 2) or 2)
    c_val = float(budget.get("crystal_stat", 41) or 41)
    stims = budget.get("stims") or [{"mastery": 0}]
    max_stim_mst = max(float(s.get("mastery", 0)) for s in stims)
    return base_mst + aug_slots * mst_aug + max_stim_mst + c_slots * c_val + tol


def mastery_mult(budget: dict[str, Any]) -> float:
    """Factor on Mastery in the fight: 5% class buff, plus the Operations Mastery guild perk when it was measured."""
    return 1.05 + float(budget.get("mastery_perk", 0.0) or 0.0)


def solve_discrete_mastery_power(
    budget: dict[str, Any],
    min_tertiary: float,
    force_bonus_damage: Optional[float] = None,
    bd_mult: float = 1.05,
    bd_rel_tol: float = 0.03,
) -> Optional[dict[str, Any]]:
    """Stage 2 discrete IR 380 gear/augment/crystal/stim brute-force solver for (Mastery, Power).

    Enumerates all ~270 legal IR 380 + Aug 318 recipes (0..14 Mastery vs Tertiary augments,
    2 crystals, Versatile / Proficient / None stim) consistent with `min_tertiary` and (when
    available) `force_bonus_damage`. Returns None for sub-380 / tank / mismatched builds.
    """
    if min_tertiary < 9500.0:
        # 10 IR 380 pieces alone provide 9,180 tertiary; skip sub-380 / tank / low-tertiary builds.
        return None
    if force_bonus_damage is None and min_tertiary < 10200.0:
        # Without Bonus Damage confirmation, only fire when tertiary clearly proves near-IR-380 gear.
        return None

    tol = float(budget.get("tolerance", 0) or 0)
    base_mst = float(budget["gear_mastery"]) + float(budget["base_mastery"])
    base_pwr = float(budget["gear_power"]) + float(budget["base_power"])
    base_tert = float(budget["gear_tertiary"])
    max_ftp = float(budget.get("max_force_tech_power", 0.0) or 0.0)
    aug_slots = int(budget.get("augment_slots", 14) or 14)
    mst_aug = budget["augments"]["mastery"]
    tert_aug = budget["augments"]["tertiary"]
    c_slots = int(budget.get("crystal_slots", 2) or 2)
    c_val = float(budget.get("crystal_stat", 41) or 41)
    stims = list(budget.get("stims") or []) + [{"id": "none", "mastery": 0, "power": 0, "tertiary": 0}]

    matches: list[dict[str, Any]] = []
    for stim in stims:
        s_id = str(stim.get("id", "unknown"))
        s_mst = float(stim.get("mastery", 0))
        s_pwr = float(stim.get("power", 0))
        s_tert = float(stim.get("tertiary", 0))
        for k_mst in range(aug_slots + 1):
            k_tert = aug_slots - k_mst
            aug_mst = k_mst * float(mst_aug["mastery"]) + k_tert * float(tert_aug["mastery"])
            aug_pwr = k_mst * float(mst_aug["power"]) + k_tert * float(tert_aug["power"])
            aug_tert = k_mst * float(mst_aug["tertiary"]) + k_tert * float(tert_aug["tertiary"])
            for c_tert in range(c_slots + 1):
                for c_mst in range(c_slots - c_tert + 1):
                    c_pwr = c_slots - c_tert - c_mst
                    max_tert = base_tert + aug_tert + s_tert + c_tert * c_val + tol
                    if max_tert < min_tertiary - 150.0:
                        continue
                    mst_unbuf = base_mst + aug_mst + s_mst + c_mst * c_val
                    mst_buf = mst_unbuf * mastery_mult(budget)
                    pwr = base_pwr + aug_pwr + s_pwr + c_pwr * c_val
                    pred_bd = (0.20 * mst_buf + 0.23 * (pwr + max_ftp)) * bd_mult
                    bd_err = 0.0
                    if force_bonus_damage is not None:
                        bd_err = abs(pred_bd - force_bonus_damage)
                        if bd_err / max(1.0, pred_bd) > bd_rel_tol:
                            continue
                    matches.append({
                        "stim": s_id,
                        "mastery_augs": k_mst,
                        "tertiary_augs": k_tert,
                        "mastery_unbuffed": mst_unbuf,
                        "mastery_buffed": mst_buf,
                        "power": pwr,
                        "power_plus_ftp": pwr + max_ftp,
                        "pred_bd": pred_bd,
                        "bd_err": bd_err,
                        "max_tert": max_tert,
                    })

    if not matches:
        return None
    matches.sort(key=lambda x: (x["bd_err"], abs(x["max_tert"] - min_tertiary)))
    best = matches[0]
    return {
        "recipe_count": len(matches),
        "best_stim": best["stim"],
        "best_mastery_augs": best["mastery_augs"],
        "best_mastery_buffed": round(best["mastery_buffed"]),
        "best_mastery_unbuffed": round(best["mastery_unbuffed"]),
        "best_power": round(best["power"]),
        "best_power_plus_ftp": round(best["power_plus_ftp"]),
        "best_pred_bd": round(best["pred_bd"], 1),
        "mastery_buffed_range": [round(min(x["mastery_buffed"] for x in matches)), round(max(x["mastery_buffed"] for x in matches))],
        "mastery_unbuffed_range": [round(min(x["mastery_unbuffed"] for x in matches)), round(max(x["mastery_unbuffed"] for x in matches))],
        "power_range": [round(min(x["power"] for x in matches)), round(max(x["power"] for x in matches))],
    }


def _build_passive_implant_combos(eng: dict[str, Any]) -> list[tuple[dict[str, Any], ...]]:
    """Generates valid combinations (0 .. remaining legendary slots) of invisible passive implants for the class."""
    cands = eng.get("candidate_passive_implants") or []
    obs_leg = eng.get("observed_legendary_fqns") or []
    open_slots = max(0, 2 - len(obs_leg))
    combos: list[tuple[dict[str, Any], ...]] = [()]
    if open_slots >= 1 and cands:
        for i in range(len(cands)):
            combos.append((cands[i],))
    if open_slots >= 2 and len(cands) >= 2:
        for i in range(len(cands)):
            for j in range(i + 1, len(cands)):
                combos.append((cands[i], cands[j]))
    return combos


# A sheet crit chance measured on supercrits is exact to about 0.05%; builds further off than this are only used when
# no closer one fits the hits about as well. Without it 1400 extra Mastery can stand in for a hidden +3% Bonus Damage implant.
SHEET_CC_TIGHT = 0.0015
SHEET_CC_MAX_EXTRA_ERR = 0.3  # percent hit error a build with the right crit chance may be worse


def _stims_in_log(fight: ParsedFight, budget: dict[str, Any]) -> list[dict[str, Any]]:
    """The stims a build may use: the one the log names, else all of them and none."""
    stims = list(budget.get("stims") or [])
    worn = [b.lower() for b in fight.observed_buffs if b.endswith(" Stim")]
    named = [s for s in stims if any(str(s.get("id", "")).lower() in b.split() for b in worn)]
    return named if len(named) == 1 else stims + [{"id": "none", "mastery": 0, "power": 0, "tertiary": 0}]


def solve_builds_with_engine(
    fight: ParsedFight,
    eng: dict[str, Any],
    budget: dict[str, Any],
    curves: dict[str, Any],
    *,
    alac_no_zeal: Optional[float] = None,
    alac_with_zeal: Optional[float] = None,
    acc_rating: Optional[float] = None,
    crit_rating_hint: Optional[float] = None,
    crit_window_hint: Optional[tuple[int, int]] = None,
    ms_relic_proc: float = DEFAULT_RELIC_PROC,
    ps_relic_proc: float = DEFAULT_RELIC_PROC,
    cs_relic_proc: float = DEFAULT_RELIC_PROC,
    bd_mult: float = 1.05,
    force_bonus_damage_hint: Optional[float] = None,
    sheet_crit_from_supercrit_hint: Optional[float] = None,
    comp_surge: float = 0.01,
    bonus_crit_chance_override: float = 0.0,
    is_tank: bool = False,
    hit_rel_tol: float = 0.015,
    crit_pad: float = 250.0,
    tert_tol: float = 150.0,
) -> dict[str, Any]:
    """Two-tier engine raw-hit gear & build solver (IR 380 discrete recipes + Any-IR continuous hit fitter).

    1. Tests candidate invisible passive legendary implants (e.g. Force Training, Locked and Loaded,
       Berserker's) and target armor modes (L85 target/dummy vs L80 ship dummy when on a training dummy).
    2. Precomputes each hit's exact SwtorSim engine modifiers + per-hit `validate_all` branch `(coeff, shp)`.
    3. Scores all legal discrete IR 380 + Aug 318 `(guild_perk x stim x augment_split x crystal_split)`
       builds directly against raw zero-variance log hits (normals, crits, supercrits, procs, adrenals).
    4. When 0 IR 380 discrete builds fit (sub-380 / mixed gear), runs an Any-IR continuous hit fitter
       (`custom_ir_fit`) to determine exact Bonus Damage, passive implants, and supercrit-pinned Mastery.
    """
    if is_tank:
        return {"status": "skipped", "reason": "tank_discipline", "candidate_count": 0, "hits_used": 0}
    fixed_meta = eng.get("fixed_damage_meta") or {}
    if not fixed_meta:
        return {"status": "skipped", "reason": "no_zero_var_blueprints", "candidate_count": 0, "hits_used": 0}
    if alac_no_zeal is None or acc_rating is None:
        return {"status": "skipped", "reason": "missing_alac_or_acc_constraint", "candidate_count": 0, "hits_used": 0}

    level = int(curves.get("level", DEFAULT_LEVEL))
    std_h = float(curves["std_health"])
    mast_div, mast_cap = curves["mastery"]
    crit_div, crit_cap = curves["crit"]

    crit_cc_buffs: dict[str, float] = (
        dict(eng.get("crit_chance_buffs") or {}) or dict(_FALLBACK_CRIT_CHANCE_BUFFS)
    )
    skip_external_raid = {"Bloodthirst", "Inspiration", "Unlimited Power"}

    raw_zv_hits = [
        h for h in fight.hits
        if not h.is_miss and h.dmg > 0 and h.ability in fixed_meta
        and not (skip_external_raid & set(h.pbuffs.keys()))
        and not (CRITICAL_ADRENAL_NAMES & set(h.pbuffs.keys()))
        and not ((AUTOCRIT_BUFFS - set(crit_cc_buffs.keys())) & set(h.pbuffs.keys()))
    ]
    if len(raw_zv_hits) < 5:
        return {"status": "skipped", "reason": "too_few_clean_hits", "candidate_count": 0, "hits_used": len(raw_zv_hits)}

    # Sample up to 240 evenly spaced hits (keeping true fight distribution so rare proc-boundary ticks don't dominate p90)
    if len(raw_zv_hits) > 240:
        step_all = max(1, len(raw_zv_hits) // 240)
        sampled_hits = raw_zv_hits[::step_all][:240]
    else:
        sampled_hits = raw_zv_hits

    try:
        from src.swtorsim.entities import dummy_base_armor
        l85_armor = float(dummy_base_armor(level))
        l80_armor = float(dummy_base_armor(80))
    except Exception:
        l85_armor, l80_armor = 19054.0, 17225.0

    is_dummy_fight = (
        "dummy" in (fight.target_name or "").lower()
        or "Operation Debuffs" in fight.observed_debuffs
        or any("Operation Debuffs" in h.tdebuffs for h in sampled_hits)
    )
    has_armored_hits = any(fixed_meta[h.ability].get("damage_type", 1) in (1, 2) for h in sampled_hits)
    armor_modes: list[tuple[str, Optional[float]]] = [("L85_target", None)]
    if is_dummy_fight and has_armored_hits and level == 85 and abs(l85_armor - l80_armor) > 1.0:
        armor_modes.append(("L80_dummy", l80_armor))

    imp_combos = _build_passive_implant_combos(eng)
    mult_key = eng.get("_mult_key")

    def _precompute_rows(imp_combo: tuple[dict[str, Any], ...], armor_override: Optional[float]) -> tuple[float, list[dict[str, Any]]]:
        eff_dict: dict[str, Any] = {}
        for imp in imp_combo:
            cdata = _load_tree_choice_passive_effects(eng, [imp["fqn"]])
            eff_dict.update(cdata.get("effects") or {})

        def _run() -> tuple[float, list[dict[str, Any]]]:
            player = eng.get("_player")
            if mult_key and player is not None:
                cur_bd_mult = float(player.stats.get(mult_key, bd_mult) or bd_mult)
            else:
                cur_bd_mult = bd_mult
            rows: list[dict[str, Any]] = []
            effects_by_name = eng.get("_effects_by_name") or {}
            for h in sampled_hits:
                hm = evaluate_hit_modifiers(
                    eng, h.ability, h.sub30, h.pbuffs, h.tdebuffs,
                    dummy_base_armor_override=armor_override,
                    carried_pbuffs=h.carried_pbuffs,
                    pbuff_ids=h.pbuff_ids,
                    synthetic_effects=h.synthetic_effects,
                )
                if hm is None:
                    continue
                meta = fixed_meta[h.ability]
                m_factor = float(hm["mit"]) * float(hm["total_multiplier"])
                if m_factor <= 0.0:
                    continue
                h_coeff = float(hm.get("coeff") or meta["coeff"])
                h_shp = float(hm.get("shp") or meta["shp"])
                ms_on = MASTERY_SURGE_NAME in h.pbuffs
                ps_on = POWER_SURGE_NAME in h.pbuffs
                cs_on = CRITICAL_SURGE_NAME in h.pbuffs
                adr_pwr = sum(pwr for name, pwr in ADRENAL_POWER.items() if name in h.pbuffs)
                extra_cc = max(0.0, float(hm["bonus_crit_chance"]) - 0.05)
                for bname, dp in crit_cc_buffs.items():
                    if bname in h.pbuffs and bname.lower() not in effects_by_name:
                        extra_cc += float(dp)
                rows.append({
                    "obs": float(h.dmg),
                    "base_shp": h_shp * std_h,
                    "coeff": h_coeff,
                    "m_factor": m_factor,
                    "is_crit": bool(h.is_crit),
                    "bc_mod": float(hm["bonus_crit_modifier"]),
                    "extra_cc": extra_cc,
                    "ms_on": ms_on,
                    "ps_on": ps_on,
                    "cs_on": cs_on,
                    "adr_pwr": float(adr_pwr),
                })
            return cur_bd_mult, rows

        return _eval_with_choice_effects(eng, eff_dict, _run)

    tol = float(budget.get("tolerance", 0) or 0)
    base_mst = float(budget["gear_mastery"]) + float(budget["base_mastery"])
    base_pwr = float(budget["gear_power"]) + float(budget["base_power"])
    base_tert = float(budget["gear_tertiary"])
    max_ftp = float(budget.get("max_force_tech_power", 0.0) or 0.0)
    aug_slots = int(budget.get("augment_slots", 14) or 14)
    mst_aug = budget["augments"]["mastery"]
    tert_aug = budget["augments"]["tertiary"]
    c_slots = int(budget.get("crystal_slots", 2) or 2)
    c_val = float(budget.get("crystal_stat", 41) or 41)
    stims = _stims_in_log(fight, budget)

    if bonus_crit_chance_override >= 0.04:
        perks: list[tuple[str, float, float]] = [("fortune", float(alac_no_zeal), bonus_crit_chance_override)]
    else:
        perks = [("none", float(alac_no_zeal), 0.0), ("fortune", float(alac_no_zeal), 0.05)]
        if alac_with_zeal is not None and abs(float(alac_with_zeal) - float(alac_no_zeal)) >= 1.0:
            perks.append(("zeal", float(alac_with_zeal), 0.0))

    if crit_window_hint is not None:
        c_lo_hint = max(0.0, float(crit_window_hint[0]) - 15.0)
        c_hi_hint = float(crit_window_hint[1]) + 15.0
        c_target = 0.5 * (float(crit_window_hint[0]) + float(crit_window_hint[1]))
    elif crit_rating_hint is not None:
        c_lo_hint = max(0.0, float(crit_rating_hint) - crit_pad)
        c_hi_hint = float(crit_rating_hint) + crit_pad
        c_target = float(crit_rating_hint)
    else:
        c_lo_hint, c_hi_hint = 0.0, 99999.0
        c_target = None

    min_plausible_sc_cc = 0.15
    if c_target is not None:
        min_plausible_sc_cc = max(0.15, 0.05 + 0.05 + comp_surge + calc_dr(c_target, crit_cap, crit_div, level) + 0.06)
    use_sc_cc = (
        sheet_crit_from_supercrit_hint is not None
        and min_plausible_sc_cc <= float(sheet_crit_from_supercrit_hint) <= 0.70
    )

    precomputed_sets: list[tuple[tuple[dict[str, Any], ...], str, float, list[dict[str, Any]]]] = []
    for imp_combo in imp_combos:
        for armor_label, armor_ov in armor_modes:
            cur_mult, rows = _precompute_rows(imp_combo, armor_ov)
            if len(rows) >= 5:
                precomputed_sets.append((imp_combo, armor_label, cur_mult, rows))

    if not precomputed_sets:
        return {"status": "skipped", "reason": "too_few_clean_hits", "candidate_count": 0, "hits_used": 0}

    matches: list[dict[str, Any]] = []
    for imp_combo, armor_label, cur_bd_mult, eval_rows in precomputed_sets:
        imp_names = [x["name"] for x in imp_combo]
        imp_fqns = [x["fqn"] for x in imp_combo]
        # Small Occam penalty (0.08% per inferred invisible implant + 0.05% for L80 dummy fallback)
        # so extra invisible items are only chosen when they genuinely cut raw-hit error!
        occam_pen = 0.08 * len(imp_combo) + (0.05 if armor_label != "L85_target" else 0.0)

        ms_bd_add = (0.20 * (ms_relic_proc * mastery_mult(budget))) * cur_bd_mult
        ps_bd_add = (0.23 * ps_relic_proc) * cur_bd_mult

        for perk_name, alac_req, fortune_cc in perks:
            for stim in stims:
                s_id = str(stim.get("id", "unknown"))
                s_mst = float(stim.get("mastery", 0))
                s_pwr = float(stim.get("power", 0))
                s_tert = float(stim.get("tertiary", 0))
                for k_mst in range(aug_slots + 1):
                    k_tert = aug_slots - k_mst
                    aug_mst = k_mst * float(mst_aug["mastery"]) + k_tert * float(tert_aug["mastery"])
                    aug_pwr = k_mst * float(mst_aug["power"]) + k_tert * float(tert_aug["power"])
                    aug_tert = k_mst * float(mst_aug["tertiary"]) + k_tert * float(tert_aug["tertiary"])
                    for c_tert in range(c_slots + 1):
                        for c_mst in range(c_slots - c_tert + 1):
                            c_pwr = c_slots - c_tert - c_mst
                            max_tert = base_tert + aug_tert + s_tert + c_tert * c_val + tol
                            crit_avail = max_tert - alac_req - float(acc_rating)
                            if crit_avail < c_lo_hint - tert_tol:
                                continue
                            if c_target is not None and c_lo_hint <= c_target <= min(crit_avail + tert_tol, c_hi_hint):
                                crit_use = min(crit_avail, c_target) if crit_avail >= c_lo_hint else crit_avail
                            else:
                                crit_use = min(crit_avail, c_hi_hint)
                            if crit_use < 0.0:
                                continue
                            mst_unbuf = base_mst + aug_mst + s_mst + c_mst * c_val
                            mst_buf = mst_unbuf * mastery_mult(budget)
                            pwr = base_pwr + aug_pwr + s_pwr + c_pwr * c_val

                            base_m_cc = calc_dr(mst_buf, mast_cap, mast_div, level)
                            base_c_pct = calc_dr(crit_use, crit_cap, crit_div, level)
                            pred_sheet_cc = 0.05 + 0.05 + comp_surge + base_m_cc + base_c_pct + fortune_cc
                            sc_cc_tol = 0.015 if is_dummy_fight else 0.025
                            if use_sc_cc and abs(pred_sheet_cc - float(sheet_crit_from_supercrit_hint)) > sc_cc_tol:  # type: ignore[arg-type]
                                continue

                            base_bd = (0.20 * mst_buf + 0.23 * (pwr + max_ftp)) * cur_bd_mult
                            ms_m_cc = calc_dr(mst_buf + ms_relic_proc * mastery_mult(budget), mast_cap, mast_div, level)
                            cs_c_pct = calc_dr(crit_use + cs_relic_proc, crit_cap, crit_div, level)

                            errs: list[float] = []
                            for hr in eval_rows:
                                bd_h = base_bd
                                if hr["ms_on"]:
                                    bd_h += ms_bd_add
                                if hr["ps_on"]:
                                    bd_h += ps_bd_add
                                if hr["adr_pwr"] > 0.0:
                                    bd_h += 0.23 * hr["adr_pwr"] * cur_bd_mult
                                pred_n = (hr["base_shp"] + hr["coeff"] * bd_h) * hr["m_factor"]
                                if hr["is_crit"]:
                                    c_pct = cs_c_pct if hr["cs_on"] else base_c_pct
                                    m_cc = ms_m_cc if hr["ms_on"] else base_m_cc
                                    c0_h = 0.50 + comp_surge + c_pct + hr["bc_mod"]
                                    p_h = 0.05 + 0.05 + comp_surge + m_cc + c_pct + fortune_cc + hr["extra_cc"]
                                    mult_c = (1.0 + c0_h * p_h) if p_h > 1.0 else (1.0 + c0_h)
                                    pred = pred_n * mult_c
                                else:
                                    pred = pred_n
                                errs.append(abs(pred - hr["obs"]) / hr["obs"])

                            med_err = statistics.median(errs)
                            inliers_08 = [e for e in errs if e <= 0.008]
                            inlier_share = len(inliers_08) / max(1, len(errs))
                            raid_inlier_ok = (
                                not is_dummy_fight
                                and len(inliers_08) >= 25
                                and inlier_share >= 0.40
                            )
                            if med_err > hit_rel_tol and not raid_inlier_ok:
                                continue
                            sorted_errs = sorted(errs)
                            p90_err = sorted_errs[int(0.90 * (len(sorted_errs) - 1))]
                            slack = max_tert - (crit_use + alac_req + float(acc_rating))
                            if med_err <= hit_rel_tol:
                                rank_score = med_err * 100.0 + 0.15 * (p90_err * 100.0) + occam_pen + (abs(slack) / 4000.0)
                            else:
                                inlier_med = statistics.median(inliers_08)
                                rank_score = 3.0 + inlier_med * 100.0 + (1.0 - inlier_share) * 4.0 + occam_pen + (abs(slack) / 4000.0)
                            matches.append({
                                "guild_perk": perk_name,
                                "stim": s_id,
                                "mastery_augs": k_mst,
                                "tertiary_augs": k_tert,
                                "crystals": {"crit": c_tert, "mastery": c_mst, "power": c_pwr},
                                "inferred_passive_implants": imp_names,
                                "inferred_passive_implant_fqns": imp_fqns,
                                "target_armor_mode": armor_label,
                                "bd_mult": round(cur_bd_mult, 4),
                                "pred_bd": round(base_bd, 1),
                                "crit_rating": round(crit_use),
                                "mastery_buffed": round(mst_buf),
                                "mastery_unbuffed": round(mst_unbuf),
                                "power": round(pwr),
                                "power_plus_ftp": round(pwr + max_ftp),
                                "median_hit_err_pct": round(med_err * 100.0, 3),
                                "p90_hit_err_pct": round(p90_err * 100.0, 3),
                                "inlier_hit_share_pct": round(inlier_share * 100.0, 1),
                                "tertiary_slack": round(slack),
                                "_rank_score": rank_score,
                                "_cc_off": abs(pred_sheet_cc - float(sheet_crit_from_supercrit_hint)) if use_sc_cc else 0.0,  # type: ignore[arg-type]
                            })

    hits_count = len(precomputed_sets[0][3])
    if matches:
        tight = [x for x in matches if x["_cc_off"] <= SHEET_CC_TIGHT]
        closest = min(x["median_hit_err_pct"] for x in matches)
        if tight and min(x["median_hit_err_pct"] for x in tight) <= closest + SHEET_CC_MAX_EXTRA_ERR:
            matches = tight
        matches.sort(key=lambda x: (x["_rank_score"], x["median_hit_err_pct"], abs(x["tertiary_slack"])))
        for m_item in matches:
            m_item.pop("_rank_score", None)
            m_item.pop("_cc_off", None)
        best = matches[0]
        # Filter summary options to builds within +0.35% median hit error of the best fit
        near_best = [x for x in matches if x["median_hit_err_pct"] <= best["median_hit_err_pct"] + 0.35]
        return {
            "status": "matched",
            "candidate_count": len(matches),
            "near_best_count": len(near_best),
            "hits_used": hits_count,
            "best_build": best,
            "inferred_passive_implants": best["inferred_passive_implants"],
            "target_armor_mode": best["target_armor_mode"],
            "guild_perk_options": sorted({x["guild_perk"] for x in near_best}),
            "stim_options": sorted({x["stim"] for x in near_best}),
            "mastery_buffed_range": [min(x["mastery_buffed"] for x in near_best), max(x["mastery_buffed"] for x in near_best)],
            "power_range": [min(x["power"] for x in near_best), max(x["power"] for x in near_best)],
            "crit_rating_range": [min(x["crit_rating"] for x in near_best), max(x["crit_rating"] for x in near_best)],
        }

    # Tier B: Continuous / Any-IR Engine Hit Fitter for sub-380 or mixed-IR gear!
    custom_ir_fit: Optional[dict[str, Any]] = None
    if crit_rating_hint is not None:
        c_rtg = float(crit_rating_hint)
        base_c_pct = calc_dr(c_rtg, crit_cap, crit_div, level)
        cs_c_pct = calc_dr(c_rtg + cs_relic_proc, crit_cap, crit_div, level)
        max_mst_unbuf = max_feasible_mastery(budget)
        best_custom: Optional[dict[str, Any]] = None

        for imp_combo, armor_label, cur_bd_mult, eval_rows in precomputed_sets:
            occam_pen = 0.08 * len(imp_combo) + (0.05 if armor_label != "L85_target" else 0.0)
            ms_bd_add = (0.20 * (ms_relic_proc * mastery_mult(budget))) * cur_bd_mult
            ps_bd_add = (0.23 * ps_relic_proc) * cur_bd_mult

            # First solve implied base_bd from normal + non-supercrit hits (using a nominal 13% Mastery crit prior)
            bd_est_samples: list[float] = []
            for hr in eval_rows:
                if hr["is_crit"]:
                    c_pct = cs_c_pct if hr["cs_on"] else base_c_pct
                    c0_h = 0.50 + comp_surge + c_pct + hr["bc_mod"]
                    p_nom = 0.05 + 0.05 + comp_surge + 0.13 + c_pct + hr["extra_cc"]
                    if p_nom > 0.98:
                        continue  # skip supercrit-sensitive hits for initial BD seed
                    mult_c = 1.0 + c0_h
                else:
                    mult_c = 1.0
                denom = hr["m_factor"] * mult_c * hr["coeff"]
                if denom <= 0.0:
                    continue
                bd_tot = (hr["obs"] / (hr["m_factor"] * mult_c) - hr["base_shp"]) / hr["coeff"]
                if hr["ms_on"]:
                    bd_tot -= ms_bd_add
                if hr["ps_on"]:
                    bd_tot -= ps_bd_add
                if hr["adr_pwr"] > 0.0:
                    bd_tot -= 0.23 * hr["adr_pwr"] * cur_bd_mult
                if 2000.0 <= bd_tot <= 22000.0:
                    bd_est_samples.append(bd_tot)

            if len(bd_est_samples) < 3:
                if force_bonus_damage_hint is not None:
                    fitted_bd = float(force_bonus_damage_hint) * (cur_bd_mult / max(1e-6, bd_mult))
                else:
                    continue
            else:
                fitted_bd = statistics.median(bd_est_samples)

            # Grid-search Mastery across [9000 .. max_mst_unbuf] if supercrit hits exist
            mst_grid = list(range(9000, int(round(max_mst_unbuf)) + 500, 400))
            grid_errs: list[tuple[float, float, int]] = []
            for m_unbuf in mst_grid:
                m_buf = float(m_unbuf) * mastery_mult(budget)
                base_m_cc = calc_dr(m_buf, mast_cap, mast_div, level)
                ms_m_cc = calc_dr(m_buf + ms_relic_proc * mastery_mult(budget), mast_cap, mast_div, level)
                errs_g: list[float] = []
                for hr in eval_rows:
                    bd_h = fitted_bd
                    if hr["ms_on"]:
                        bd_h += ms_bd_add
                    if hr["ps_on"]:
                        bd_h += ps_bd_add
                    if hr["adr_pwr"] > 0.0:
                        bd_h += 0.23 * hr["adr_pwr"] * cur_bd_mult
                    pred_n = (hr["base_shp"] + hr["coeff"] * bd_h) * hr["m_factor"]
                    if hr["is_crit"]:
                        c_pct = cs_c_pct if hr["cs_on"] else base_c_pct
                        m_cc = ms_m_cc if hr["ms_on"] else base_m_cc
                        c0_h = 0.50 + comp_surge + c_pct + hr["bc_mod"]
                        p_h = 0.05 + 0.05 + comp_surge + m_cc + c_pct + bonus_crit_chance_override + hr["extra_cc"]
                        mult_c = (1.0 + c0_h * p_h) if p_h > 1.0 else (1.0 + c0_h)
                        pred = pred_n * mult_c
                    else:
                        pred = pred_n
                    errs_g.append(abs(pred - hr["obs"]) / hr["obs"])
                med_g = statistics.median(errs_g)
                p90_g = sorted(errs_g)[int(0.90 * (len(errs_g) - 1))]
                grid_errs.append((med_g, p90_g, m_unbuf))

            grid_errs.sort(key=lambda x: (x[0], x[1]))
            best_med, best_p90, best_m_unbuf = grid_errs[0]
            worst_med = max(x[0] for x in grid_errs)
            if best_med > 0.020:
                continue
            # Only report Mastery from the grid if supercrit hits actually created >= 0.25% error curvature
            mastery_pinned = (worst_med - best_med) >= 0.0025
            cand_score = best_med * 100.0 + 0.15 * (best_p90 * 100.0) + occam_pen
            if best_custom is None or cand_score < best_custom["_score"]:
                m_buf_best = round(best_m_unbuf * mastery_mult(budget)) if mastery_pinned else None
                pwr_ftp_best = round((fitted_bd / cur_bd_mult - 0.20 * m_buf_best) / 0.23) if m_buf_best is not None else None
                best_custom = {
                    "_score": cand_score,
                    "fitted_bonus_damage": round(fitted_bd, 1),
                    "bd_mult": round(cur_bd_mult, 4),
                    "inferred_passive_implants": [x["name"] for x in imp_combo],
                    "inferred_passive_implant_fqns": [x["fqn"] for x in imp_combo],
                    "target_armor_mode": armor_label,
                    "fitted_mastery_buffed": m_buf_best,
                    "fitted_mastery_unbuffed": best_m_unbuf if mastery_pinned else None,
                    "fitted_power_plus_ftp": pwr_ftp_best,
                    "median_hit_err_pct": round(best_med * 100.0, 3),
                    "p90_hit_err_pct": round(best_p90 * 100.0, 3),
                }

        if best_custom is not None:
            best_custom.pop("_score", None)
            custom_ir_fit = best_custom

    return {
        "status": "no_ir380_match",
        "reason": "no_ir380_build_matched_raw_hits",
        "candidate_count": 0,
        "hits_used": hits_count,
        "custom_ir_fit": custom_ir_fit,
    }


def solve_joint_build(
    budget: dict[str, Any],
    curves: dict[str, Any],
    *,
    crit_rating: Optional[float] = None,
    crit_window: Optional[tuple[int, int]] = None,
    alac_no_zeal: Optional[float] = None,
    alac_with_zeal: Optional[float] = None,
    acc_rating: Optional[float] = None,
    force_bonus_damage: Optional[float] = None,
    bd_mult: float = 1.05,
    sheet_crit_from_supercrit: Optional[float] = None,
    comp_surge: float = 0.01,
    bonus_crit_chance_override: float = 0.0,
    is_tank: bool = False,
    bd_rel_tol: float = 0.03,
    cc_abs_tol: float = 0.015,
    tert_tol: float = 150.0,
) -> dict[str, Any]:
    """Constraint-guided joint discrete IR 380 build solver.

    Uses all easy/tight Stage 1 measurements (Crit Rating / window, Alacrity no-Zeal vs Zeal,
    Accuracy floor, Bonus Damage, supercrit sheet Crit Chance) to prune all discrete
    (guild_perk x stim x augment_split x crystal_split) IR 380 + Aug 318 builds simultaneously.
    Never guesses when 0 IR 380 builds satisfy the hard constraints (reports status='no_ir380_match').
    """
    if is_tank:
        return {"status": "skipped", "reason": "tank_discipline", "candidate_count": 0}
    if crit_rating is None or alac_no_zeal is None or acc_rating is None:
        return {"status": "skipped", "reason": "missing_tertiary_constraints", "candidate_count": 0}

    level = int(curves.get("level", DEFAULT_LEVEL))
    mast_div, mast_cap = curves["mastery"]
    crit_div, crit_cap = curves["crit"]

    crit_lo = float(crit_window[0]) if crit_window is not None else float(crit_rating)
    crit_hi = float(crit_window[1]) if crit_window is not None else float(crit_rating)
    crit_mid = 0.5 * (crit_lo + crit_hi)
    crit_pct = calc_dr(crit_mid, crit_cap, crit_div, level)

    tol = float(budget.get("tolerance", 0) or 0)
    base_mst = float(budget["gear_mastery"]) + float(budget["base_mastery"])
    base_pwr = float(budget["gear_power"]) + float(budget["base_power"])
    base_tert = float(budget["gear_tertiary"])
    max_ftp = float(budget.get("max_force_tech_power", 0.0) or 0.0)
    aug_slots = int(budget.get("augment_slots", 14) or 14)
    mst_aug = budget["augments"]["mastery"]
    tert_aug = budget["augments"]["tertiary"]
    c_slots = int(budget.get("crystal_slots", 2) or 2)
    c_val = float(budget.get("crystal_stat", 41) or 41)
    stims = list(budget.get("stims") or []) + [{"id": "none", "mastery": 0, "power": 0, "tertiary": 0}]

    # Guild perks are mutually exclusive: none, zeal (+5% Alacrity), fortune (+5% Crit Chance)
    if bonus_crit_chance_override >= 0.04:
        perks: list[tuple[str, float, float]] = [("fortune", float(alac_no_zeal), bonus_crit_chance_override)]
    else:
        perks = [("none", float(alac_no_zeal), 0.0), ("fortune", float(alac_no_zeal), 0.05)]
        if alac_with_zeal is not None and abs(float(alac_with_zeal) - float(alac_no_zeal)) >= 1.0:
            perks.append(("zeal", float(alac_with_zeal), 0.0))

    # Ignore physically impossible supercrit sheet-CC values (e.g., negative from double-counted active CC)
    use_sc_cc = (
        sheet_crit_from_supercrit is not None
        and 0.15 <= float(sheet_crit_from_supercrit) <= 0.70
    )

    matches: list[dict[str, Any]] = []
    for perk_name, alac_req, fortune_cc in perks:
        req_tert = crit_lo + alac_req + float(acc_rating)
        for stim in stims:
            s_id = str(stim.get("id", "unknown"))
            s_mst = float(stim.get("mastery", 0))
            s_pwr = float(stim.get("power", 0))
            s_tert = float(stim.get("tertiary", 0))
            for k_mst in range(aug_slots + 1):
                k_tert = aug_slots - k_mst
                aug_mst = k_mst * float(mst_aug["mastery"]) + k_tert * float(tert_aug["mastery"])
                aug_pwr = k_mst * float(mst_aug["power"]) + k_tert * float(tert_aug["power"])
                aug_tert = k_mst * float(mst_aug["tertiary"]) + k_tert * float(tert_aug["tertiary"])
                for c_tert in range(c_slots + 1):
                    for c_mst in range(c_slots - c_tert + 1):
                        c_pwr = c_slots - c_tert - c_mst
                        max_tert = base_tert + aug_tert + s_tert + c_tert * c_val + tol
                        if max_tert < req_tert - tert_tol:
                            continue
                        mst_unbuf = base_mst + aug_mst + s_mst + c_mst * c_val
                        mst_buf = mst_unbuf * mastery_mult(budget)
                        pwr = base_pwr + aug_pwr + s_pwr + c_pwr * c_val
                        pred_bd = (0.20 * mst_buf + 0.23 * (pwr + max_ftp)) * bd_mult
                        bd_rel_err = 0.0
                        if force_bonus_damage is not None:
                            bd_rel_err = abs(pred_bd - force_bonus_damage) / max(1.0, pred_bd)
                            if bd_rel_err > bd_rel_tol:
                                continue
                        pred_cc = 0.05 + 0.05 + comp_surge + calc_dr(mst_buf, mast_cap, mast_div, level) + crit_pct + fortune_cc
                        cc_abs_err = 0.0
                        if use_sc_cc:
                            cc_abs_err = abs(pred_cc - float(sheet_crit_from_supercrit))  # type: ignore[arg-type]
                            if cc_abs_err > cc_abs_tol:
                                continue
                        slack = max_tert - (crit_mid + alac_req + float(acc_rating))
                        # Normalized composite score: BD fit + supercrit CC fit + mild preference for tight tertiary utilization
                        score = (
                            (bd_rel_err / 0.005)
                            + (cc_abs_err / 0.003)
                            + (max(0.0, slack) / 1500.0)
                            + (max(0.0, -slack) / 250.0)
                        )
                        matches.append({
                            "guild_perk": perk_name,
                            "stim": s_id,
                            "mastery_augs": k_mst,
                            "tertiary_augs": k_tert,
                            "crystals": {"crit": c_tert, "mastery": c_mst, "power": c_pwr},
                            "mastery_unbuffed": round(mst_unbuf),
                            "mastery_buffed": round(mst_buf),
                            "power": round(pwr),
                            "power_plus_ftp": round(pwr + max_ftp),
                            "pred_bd": round(pred_bd, 1),
                            "bd_err_pct": round(bd_rel_err * 100.0, 2) if force_bonus_damage is not None else None,
                            "pred_sheet_cc_pct": round(pred_cc * 100.0, 2),
                            "cc_err_pct": round(cc_abs_err * 100.0, 2) if use_sc_cc else None,
                            "max_tertiary": round(max_tert),
                            "tertiary_slack": round(slack),
                            "score": round(score, 4),
                        })

    if not matches:
        return {
            "status": "no_ir380_match",
            "reason": "no_legal_ir380_build_fits_constraints",
            "candidate_count": 0,
            "constraints_used": {
                "crit_rating": round(crit_mid),
                "has_bd": force_bonus_damage is not None,
                "has_supercrit_cc": use_sc_cc,
            },
        }

    matches.sort(key=lambda x: (x["score"], abs(x["tertiary_slack"])))
    best = matches[0]
    seen_sig: set[tuple[str, str, int]] = set()
    top_builds: list[dict[str, Any]] = []
    for item in matches:
        sig = (item["guild_perk"], item["stim"], item["mastery_augs"])
        if sig in seen_sig:
            continue
        seen_sig.add(sig)
        top_builds.append(item)
        if len(top_builds) >= 5:
            break

    return {
        "status": "matched",
        "candidate_count": len(matches),
        "best_build": best,
        "guild_perk_options": sorted({x["guild_perk"] for x in matches}),
        "stim_options": sorted({x["stim"] for x in matches}),
        "mastery_buffed_range": [min(x["mastery_buffed"] for x in matches), max(x["mastery_buffed"] for x in matches)],
        "mastery_unbuffed_range": [min(x["mastery_unbuffed"] for x in matches), max(x["mastery_unbuffed"] for x in matches)],
        "power_range": [min(x["power"] for x in matches), max(x["power"] for x in matches)],
        "top_builds": top_builds,
        "constraints_used": {
            "crit_rating": round(crit_mid),
            "has_bd": force_bonus_damage is not None,
            "has_supercrit_cc": use_sc_cc,
        },
    }


def max_feasible_tertiary(
    budget: dict[str, Any],
    mastery: Optional[float] = None,
    power: Optional[float] = None,
) -> float:
    """Returns the exact maximum legal Crit+Alac+Acc under `budget` given optional observed Mastery/Power."""
    tol = float(budget.get("tolerance", 0) or 0)
    base_mst = float(budget["gear_mastery"]) + float(budget["base_mastery"])
    base_pwr = float(budget["gear_power"]) + float(budget["base_power"])
    base_tert = float(budget["gear_tertiary"])
    aug_slots = int(budget.get("augment_slots", 14) or 14)
    mst_aug = budget["augments"]["mastery"]
    tert_aug = budget["augments"]["tertiary"]
    c_slots = int(budget.get("crystal_slots", 2) or 2)
    c_val = float(budget.get("crystal_stat", 41) or 41)
    stims = budget.get("stims") or [{"mastery": 0, "power": 0, "tertiary": 0}]

    best = 0.0
    m_req = mastery if mastery is not None else 0.0
    p_req = power if power is not None else 0.0

    for stim in stims:
        s_mst = float(stim.get("mastery", 0))
        s_pwr = float(stim.get("power", 0))
        s_tert = float(stim.get("tertiary", 0))
        for k_mst in range(aug_slots + 1):
            k_tert = aug_slots - k_mst
            aug_mst = k_mst * float(mst_aug["mastery"]) + k_tert * float(tert_aug["mastery"])
            aug_pwr = k_mst * float(mst_aug["power"]) + k_tert * float(tert_aug["power"])
            aug_tert = k_mst * float(mst_aug["tertiary"]) + k_tert * float(tert_aug["tertiary"])
            for c_tert in range(c_slots + 1):
                for c_mst in range(c_slots - c_tert + 1):
                    c_pwr = c_slots - c_tert - c_mst
                    max_mst = base_mst + aug_mst + s_mst + c_mst * c_val + tol
                    max_pwr = base_pwr + aug_pwr + s_pwr + c_pwr * c_val + tol
                    max_tert = base_tert + aug_tert + s_tert + c_tert * c_val + tol
                    if m_req <= max_mst and p_req <= max_pwr and max_tert > best:
                        best = max_tert
    if best <= 0.0:
        # If observed Mastery/Power slightly exceeded the cap (measurement noise), fall back to unconstrained cap
        return max_feasible_tertiary(budget, mastery=None, power=None)
    return best

# Buffs that grant guaranteed/large crit-chance spikes (excluded from base Crit/Normal pairs)
AUTOCRIT_BUFFS: frozenset[str] = frozenset({
    "Shadowcraft",
    "Recklessness",
    "Force Potency",
    "Laze Target",
    "Smuggler's Luck",
    "Explosive Fuel",
    "Battle Focus",
    "Supercharged Gas",
    "Supercharged Cell",
    "Berserk",
    "Zen",
    "Precision",
    "Furious Power",
    "Tactical Overdrive",
})

# Minimal fallback map of pure crit-chance buffs (delta_p) used only when --no-engine is set
_FALLBACK_CRIT_CHANCE_BUFFS: dict[str, float] = {
    "Shadowcraft": 1.0,
    "Laze Target": 1.0,
    "Smuggler's Luck": 1.0,
    "Recklessness": 0.60,
    "Force Potency": 0.60,
}

# Stat identifiers for pure crit-chance vs. damage/crit-damage contamination checks
_CRIT_CHANCE_STAT_KEYS: frozenset[str] = frozenset({
    "116", "122", "133", "135", "137",
    "STAT_cbt_melee_critical_chance",
    "STAT_cbt_ranged_critical_chance",
    "STAT_cbt_force_critical_chance",
    "STAT_cbt_tech_critical_chance",
    "STAT_cbtCriticalChance",
})

# Authoritative Alacrity / cast-speed / instant-reduction stat IDs (verified in src/extractor/mod_stats.py)
_ALACRITY_STAT_KEYS: frozenset[str] = frozenset({
    "255", "256", "257", "274",
    "STAT_rtg_spell_haste",
    "STAT_rtg_alacrity",
    "Alacrity Rating",
    "STAT_cbt_spell_casting_reduction_percentage",
    "STAT_cbt_spell_channeling_reduction_percentage",
    "stat_cbt_instant_reduction_percentage",
})

# Fallback temporary Alacrity bursts excluded when measuring steady-state DoT tick intervals
_FALLBACK_ALACRITY_BUFFS: frozenset[str] = frozenset({
    "Polarity Shift",
    "Mental Alacrity",
    "Supercharged Gas",
    "Supercharged Cell",
    "Berserk",
    "Zen",
    "Bloodthirst",
    "Inspiration",
    "Adrenaline Probe",
})
_DMG_OR_CRIT_DMG_STAT_KEYS: frozenset[str] = frozenset({
    "46", "79", "117", "123", "134", "136", "138",
    "220", "221", "250", "389", "393", "395", "397", "399",
    "405", "407", "409", "411", "449", "450", "454",
    "STAT_cbt_damage_done_modifier_percentage",
    "STAT_cbt_melee_critical_damage",
    "STAT_cbt_ranged_critical_damage",
    "STAT_cbt_force_critical_damage",
    "STAT_cbt_tech_critical_damage",
    "STAT_cbtCriticalDamage",
})

# Non-damage movement/cosmetic buffs ignored when matching identical damage states
IGNORED_PBUFFS: frozenset[str] = frozenset({
    "Sprint",
    "Stealth",
    "Force Cloak",
    "Force Speed",
})

# Relic / adrenal buff names recognized by the solver
CRITICAL_SURGE_NAME = "Critical Surge"
MASTERY_SURGE_NAME = "Mastery Surge"
POWER_SURGE_NAME = "Power Surge"

# Fallback curve constants if combat_curves.json is unavailable
_FALLBACK_CURVES = {
    "crit": (2.41, 0.30),
    "alacrity": (3.20, 0.30),
    "accuracy": (3.20, 0.30),
    "mastery": (12.93, 0.20),
    "std_health": {80: 19335, 85: 21810},
}


# ---------------------------------------------------------------------------
# Combat curve math (exact inverse of src/swtorsim/combat_math.py :: calc_dr)
# ---------------------------------------------------------------------------

def load_level_curves(level: int) -> dict[str, Any]:
    """Loads DR curve (divisor, cap) pairs and StandardHealth for `level` from combat_curves.json."""
    for env in ("live", "pts"):
        p = REPO_ROOT / "data" / "extractor" / env / "combat_curves.json"
        if not p.exists():
            continue
        data = json.loads(p.read_text(encoding="utf-8"))
        mods = data.get("modDerivedStatModifiers", {})

        def _row(source: str, target: Optional[str] = None) -> tuple[float, float]:
            groups = mods.get(source, [])
            grp = groups[0]
            if target is not None:
                for g in groups:
                    if target in g.get("targets", []):
                        grp = g
                        break
            lvls = grp["levels"]
            key = str(level) if str(level) in lvls else str(max(int(k) for k in lvls if k.isdigit()))
            row = lvls[key]
            return float(row["divisor"]), float(row["cap"])

        sh_tbl = data.get("cbtStandardDamage", {}).get("player", {})
        sh_key = str(level) if str(level) in sh_tbl else str(max(int(k) for k in sh_tbl if k.isdigit()))
        return {
            "level": level,
            "crit": _row("STAT_rtg_critical_chance", "STAT_cbt_force_critical_damage"),
            "alacrity": _row("STAT_rtg_spell_haste"),
            "accuracy": _row("STAT_rtg_accuracy"),
            "mastery": _row("STAT_att_mastery"),
            "std_health": int(sh_tbl[sh_key]),
        }

    return {
        "level": level,
        "crit": _FALLBACK_CURVES["crit"],
        "alacrity": _FALLBACK_CURVES["alacrity"],
        "accuracy": _FALLBACK_CURVES["accuracy"],
        "mastery": _FALLBACK_CURVES["mastery"],
        "std_health": _FALLBACK_CURVES["std_health"].get(level, 21810),
    }


def calc_dr(rating: float, cap: float, divisor: float, level: int) -> float:
    """Forward SWTOR diminishing-returns curve."""
    if rating <= 0.0:
        return 0.0
    base_ratio = 1.0 - (0.01 / cap)
    return cap * (1.0 - (base_ratio ** ((1.0 / divisor) * (rating / level))))


def inv_dr(pct: float, cap: float, divisor: float, level: int) -> float:
    """Exact inverse of calc_dr: returns rating required to reach `pct`."""
    if pct <= 0.0:
        return 0.0
    if pct >= cap:
        return float("inf")
    base_ratio = 1.0 - (0.01 / cap)
    exp = math.log(1.0 - (pct / cap)) / math.log(base_ratio)
    return exp * divisor * level


def invert_dr_delta(
    delta_pct: float,
    delta_rating: float,
    cap: float,
    divisor: float,
    level: int,
    max_rating: float = 150000.0,
) -> Optional[float]:
    """Closed-form analytic solution to calc_dr(R + delta_rating) - calc_dr(R) == delta_pct for R >= 0."""
    if delta_pct <= 0.0 or delta_rating <= 0.0:
        return None
    d_at_zero = calc_dr(delta_rating, cap, divisor, level)
    if delta_pct > d_at_zero:
        return None
    base_ratio = 1.0 - (0.01 / cap)
    d = (level * divisor) / math.log(base_ratio)  # negative decay scale
    denom = cap * (1.0 - math.exp(delta_rating / d))
    if denom <= 0.0:
        return None
    ratio = delta_pct / denom
    if ratio <= 0.0 or ratio > 1.0:
        return None
    r = d * math.log(ratio)
    if not math.isfinite(r) or r < 0.0 or r > max_rating:
        return None
    return r


def compute_crit_rating_window(
    pairs: list[dict[str, Any]],
    c0: float,
    eng: Optional[dict[str, Any]],
    comp_surge: float,
    crit_cap: float,
    crit_div: float,
    level: int,
) -> Optional[tuple[int, int]]:
    """Computes exact integer-rounding [lo, hi] Crit Rating bounds across matched Crit/Normal pairs.

    Permits both nearest-integer rounding (delta=0.5) and truncating display (delta=0.0),
    intersecting all pairs in the winning C0 cluster.
    """
    cluster_pairs: list[tuple[float, float, float]] = []
    for pair in pairs:
        bonus = 0.0
        if eng is not None:
            hm = evaluate_hit_modifiers(
                eng, pair["ability"], pair["sub30"], pair["pbuffs"], pair["tdebuffs"],
                pbuff_ids=pair.get("pbuff_ids", frozenset()),
                synthetic_effects=pair.get("synthetic_effects", frozenset()),
            )
            bonus = hm["bonus_crit_modifier"] if hm is not None else eng["passive_crit_dmg_by_name"].get(pair["ability"], 0.0)
        if abs((pair["ratio"] - bonus) - (1.0 + c0)) <= 0.004:
            x = float(pair["a_val"])
            y = float(pair["b_val"])
            if x > 1.0 and y > 1.0:
                cluster_pairs.append((x, y, bonus))
    if not cluster_pairs:
        return None

    windows: list[tuple[int, int]] = []
    for delta in (0.0, 0.5):
        low_r = max((y - delta) / (x + 1.0 - delta) - bonus for x, y, bonus in cluster_pairs)
        high_r = min((y + 1.0 - delta) / (x - delta) - bonus for x, y, bonus in cluster_pairs)
        if low_r > high_r:
            continue
        pct_lo = low_r - 1.5 - comp_surge
        pct_hi = high_r - 1.5 - comp_surge
        if pct_hi <= 0.0 or pct_lo >= crit_cap:
            continue
        r_lo = math.ceil(inv_dr(max(0.0, pct_lo), crit_cap, crit_div, level))
        r_hi = math.floor(inv_dr(min(crit_cap - 1e-9, pct_hi), crit_cap, crit_div, level))
        if r_lo <= r_hi:
            windows.append((r_lo, r_hi))
    if not windows:
        return None
    return (min(w[0] for w in windows), max(w[1] for w in windows))


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class HitRecord:
    t: float
    ability: str
    dmg: int
    raw_dmg: int
    is_crit: bool
    is_miss: bool
    dtype: str
    hp_pct: float
    sub30: bool
    pbuffs: dict[str, int]
    tdebuffs: dict[str, int]
    carried_pbuffs: frozenset[str] = frozenset()
    pbuff_ids: frozenset[tuple[str, str]] = frozenset()
    synthetic_effects: frozenset[tuple[str, int]] = frozenset()


@dataclass
class ParsedFight:
    source_path: str
    source_format: str
    player_name: str = ""
    discipline: str = ""
    reported_gear_rating: Optional[int] = None
    duration: float = 0.0
    target_name: str = ""
    target_max_hp: int = 0
    hits: list[HitRecord] = field(default_factory=list)
    heals: list[HitRecord] = field(default_factory=list)
    ability_casts: list[tuple[float, str]] = field(default_factory=list)
    buff_events: list[tuple[float, str, str, str, int]] = field(default_factory=list)
    gcd_histogram: dict[float, int] = field(default_factory=dict)
    observed_buffs: Counter = field(default_factory=Counter)
    observed_debuffs: Counter = field(default_factory=Counter)
    own_observed_debuffs: Optional[Counter] = None


# ---------------------------------------------------------------------------
# Parsely HTML parser
# ---------------------------------------------------------------------------

def _strip_tags(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s)).strip()


def _clean_entity_name(s: str) -> str:
    return re.sub(r"\s+\d{10,}$", "", s).strip()


def _parse_html_table(table_html: str) -> list[list[str]]:
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", table_html, re.S)
    out: list[list[str]] = []
    for r in rows:
        cells = [_strip_tags(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r, re.S)]
        if cells:
            out.append(cells)
    return out


# Tank discipline slugs (DPS tertiary budget fallback & DPS Zeal inference do not apply to tanks)
_TANK_SPEC_SLUGS: frozenset[str] = frozenset({
    "darkness",
    "immortal",
    "shield_tech",
    "kinetic_combat",
    "defense",
    "shield_specialist",
})


def _is_tank_discipline(discipline: str) -> bool:
    if not discipline or "/" not in discipline:
        return False
    _, spec_raw = discipline.split("/", 1)
    return _norm_slug(spec_raw) in _TANK_SPEC_SLUGS


# Healer discipline slugs (use isolated Heal-event path when healing is primary; 0 Accuracy rating)
_HEALER_SPEC_SLUGS: frozenset[str] = frozenset({
    "bodyguard",
    "combat_medic",
    "corruption",
    "seer",
    "medicine",
    "medic",
    "sawbones",
})


def _is_healer_discipline(discipline: str) -> bool:
    if not discipline or "/" not in discipline:
        return False
    _, spec_raw = discipline.split("/", 1)
    return _norm_slug(spec_raw) in _HEALER_SPEC_SLUGS


def parse_parsely_html(path: Path) -> ParsedFight:
    """Parses a saved Parsely Log View .htm/.html file into a ParsedFight."""
    html = path.read_text(encoding="utf-8", errors="replace")
    tables = [m.group(1) for m in re.finditer(r"<table[^>]*>(.*?)</table>", html, re.S)]

    fight = ParsedFight(source_path=str(path), source_format="parsely_html")
    log_rows: list[list[str]] = []

    for tbl in tables:
        rows = _parse_html_table(tbl)
        if not rows:
            continue
        hdr = [c.strip() for c in rows[0]]
        if hdr[:3] == ["Point of View", "Type", "Gear Rating"] and len(rows) >= 2:
            meta = rows[1]
            fight.player_name = meta[0]
            fight.discipline = meta[1]
            try:
                fight.reported_gear_rating = int(re.sub(r"[^\d]", "", meta[2]))
            except ValueError:
                pass
        elif hdr[:3] == ["GCD", "Count", "Frequency"]:
            for r in rows[1:]:
                try:
                    g = float(r[0])
                    c = int(r[1])
                    if c > 0:
                        fight.gcd_histogram[g] = c
                except (ValueError, IndexError):
                    pass
        elif len(hdr) >= 6 and hdr[0] == "Timestamp" and hdr[1] == "Elapsed Time" and hdr[5] == "Effect":
            log_rows = rows[1:]

    if not log_rows:
        raise ValueError(f"Could not locate Parsely combat log table in {path}")

    # Determine primary target (most frequently damaged non-player entity)
    tgt_counts: Counter = Counter()
    for cells in log_rows:
        if len(cells) < 6:
            continue
        if "ApplyEffect : Damage" in cells[5]:
            tgt = _clean_entity_name(cells[3])
            if tgt and tgt != fight.player_name:
                tgt_counts[tgt] += 1
    if tgt_counts:
        fight.target_name = tgt_counts.most_common(1)[0][0]

    # Infer target max HP from dummy HP buff (e.g., "10,000,000 Health", "6,000,000 Health")
    dummy_hp = 0
    for cells in log_rows:
        if len(cells) < 6:
            continue
        m_hp = re.search(r"([\d,]+)\s+Health", cells[5])
        if m_hp:
            val = int(m_hp.group(1).replace(",", ""))
            if val >= 500_000:
                dummy_hp = val
                break

    # First pass to get total damage if dummy_hp wasn't explicitly named
    total_dmg_pass = 0
    max_t = 0.0
    for cells in log_rows:
        if len(cells) < 6:
            continue
        try:
            t = float(cells[1])
        except ValueError:
            continue
        if t > max_t:
            max_t = t
        if t >= 0 and _clean_entity_name(cells[3]) == fight.target_name:
            eff = cells[5].replace("&lt;", "<").replace("&gt;", ">")
            m_d = re.search(r"ApplyEffect\s*:\s*Damage\s*\((\d+)", eff)
            if m_d:
                total_dmg_pass += int(m_d.group(1))
    fight.duration = max_t
    if dummy_hp <= 0:
        dummy_hp = max(total_dmg_pass, 1)
    fight.target_max_hp = dummy_hp

    # Second pass: chronological timeline reconstruction
    player_buffs: dict[str, int] = {}
    last_removed_pbuffs: dict[str, tuple[float, int]] = {}
    active_cast_tokens: dict[str, dict[str, Any]] = {}
    target_debuffs: dict[str, int] = {}
    cum_dmg = 0

    for cells in log_rows:
        if len(cells) < 6:
            continue
        try:
            t = float(cells[1])
        except ValueError:
            continue
        src_name = _clean_entity_name(cells[2])
        tgt_name = _clean_entity_name(cells[3])
        act_name = _clean_entity_name(cells[4])
        eff = cells[5].replace("&lt;", "<").replace("&gt;", ">")

        if "Event : AbilityActivate" in eff and src_name == fight.player_name and t >= 0:
            fight.ability_casts.append((t, act_name))
            active_cast_tokens[act_name] = {
                "t_act": t,
                "snap_pb": dict(player_buffs),
                "activate_consumed": {},
                "hit_consumed": {},
                "last_hit_t": None,
            }
            continue

        # Damage event (including misses/deflects/dodges/resists)
        if "ApplyEffect : Damage" in eff and src_name == fight.player_name and tgt_name == fight.target_name and t >= 0:
            is_miss = bool(re.search(r"-(miss|deflect|dodge|parry|resist)\b", eff, re.I))
            m_dmg = re.search(r"ApplyEffect\s*:\s*Damage\s*\((\d+)(\*?)(?:\s+~(\d+))?\s*([a-zA-Z]*)", eff)
            if m_dmg:
                dmg = int(m_dmg.group(1))
                is_crit = m_dmg.group(2) == "*"
                raw_dmg = int(m_dmg.group(3)) if m_dmg.group(3) else dmg
                dtype = m_dmg.group(4) or ""
                if dmg == 0 and is_miss:
                    is_crit = False
                hp_pct = max(0.0, (dummy_hp - cum_dmg) / dummy_hp)
                cum_dmg += dmg
                eff_pb = dict(player_buffs)
                carried_set: set[str] = set()
                for rk, (rt, rch) in last_removed_pbuffs.items():
                    if abs(t - rt) <= 0.001 and rk not in eff_pb and rk not in _EXTERNAL_PBUFF_SIG_KEYS:
                        eff_pb[rk] = rch
                        carried_set.add(rk)
                tok = active_cast_tokens.get(act_name)
                if tok is not None:
                    tok["last_hit_t"] = t
                    if 0.0 <= (t - tok["t_act"]) <= 1.2:
                        for rk, rch in tok["activate_consumed"].items():
                            if rk not in eff_pb and rk not in _EXTERNAL_PBUFF_SIG_KEYS:
                                eff_pb[rk] = rch
                                carried_set.add(rk)
                    for rk, (rt_h, rch) in tok["hit_consumed"].items():
                        if 0.0 <= (t - rt_h) <= 0.45 and rk not in eff_pb and rk not in _EXTERNAL_PBUFF_SIG_KEYS:
                            eff_pb[rk] = rch
                            carried_set.add(rk)
                fight.hits.append(HitRecord(
                    t=t,
                    ability=act_name,
                    dmg=dmg,
                    raw_dmg=raw_dmg,
                    is_crit=is_crit,
                    is_miss=is_miss,
                    dtype=dtype,
                    hp_pct=hp_pct,
                    sub30=(hp_pct <= 0.30),
                    pbuffs=eff_pb,
                    tdebuffs=dict(target_debuffs),
                    carried_pbuffs=frozenset(carried_set),
                ))
            continue

        # Heal event (for healer-discipline fallback path)
        if "ApplyEffect : Heal" in eff and src_name == fight.player_name and t >= 0:
            m_heal = re.search(r"ApplyEffect\s*:\s*Heal\s*\((\d+)(\*?)", eff)
            if m_heal:
                val = int(m_heal.group(1))
                is_crit = m_heal.group(2) == "*"
                if val > 0:
                    eff_pb = dict(player_buffs)
                    carried_set_h: set[str] = set()
                    for rk, (rt, rch) in last_removed_pbuffs.items():
                        if abs(t - rt) <= 0.001 and rk not in eff_pb and rk not in _EXTERNAL_PBUFF_SIG_KEYS:
                            eff_pb[rk] = rch
                            carried_set_h.add(rk)
                    tok = active_cast_tokens.get(act_name)
                    if tok is not None:
                        tok["last_hit_t"] = t
                        if 0.0 <= (t - tok["t_act"]) <= 1.2:
                            for rk, rch in tok["activate_consumed"].items():
                                if rk not in eff_pb and rk not in _EXTERNAL_PBUFF_SIG_KEYS:
                                    eff_pb[rk] = rch
                                    carried_set_h.add(rk)
                    fight.heals.append(HitRecord(
                        t=t,
                        ability=act_name,
                        dmg=val,
                        raw_dmg=val,
                        is_crit=is_crit,
                        is_miss=False,
                        dtype="heal",
                        hp_pct=1.0,
                        sub30=False,
                        pbuffs=eff_pb,
                        tdebuffs={f"__heal_tgt:{tgt_name}": 1},
                        carried_pbuffs=frozenset(carried_set_h),
                    ))
            continue

        # Effect tracking
        m_app = re.match(r"^(ApplyEffect|ModifyCharges|RemoveEffect)\s*:\s*(.+)$", eff)
        if m_app:
            kind = m_app.group(1)
            body = _clean_entity_name(m_app.group(2))
            if body.startswith("Damage") or body.startswith("Heal"):
                continue
            m_ch = re.match(r"^(.*?)\s*\((\d+)\s+charges?\)$", body)
            if m_ch:
                ename = m_ch.group(1).strip()
                charges = int(m_ch.group(2))
            else:
                ename = re.sub(r"\s*\(\s*\)$", "", body).strip()
                charges = 1
            if tgt_name == fight.player_name:
                fight.buff_events.append((t, kind, ename, "", charges))
                if kind == "RemoveEffect":
                    prev_ch = player_buffs.pop(ename, None)
                    if prev_ch is not None:
                        last_removed_pbuffs[ename] = (t, prev_ch)
                        if t >= 0 and ename not in _EXTERNAL_PBUFF_SIG_KEYS:
                            for tok in active_cast_tokens.values():
                                if 0.0 <= (t - tok["t_act"]) <= 0.015 and ename in tok["snap_pb"]:
                                    tok["activate_consumed"][ename] = prev_ch
                                elif tok["last_hit_t"] is not None and 0.0 <= (t - tok["last_hit_t"]) <= 0.005:
                                    tok["hit_consumed"][ename] = (t, prev_ch)
                else:
                    player_buffs[ename] = charges
                    last_removed_pbuffs.pop(ename, None)
                    if t >= 0:
                        fight.observed_buffs[ename] += 1
            elif tgt_name == fight.target_name:
                if kind == "RemoveEffect":
                    target_debuffs.pop(ename, None)
                else:
                    target_debuffs[ename] = charges
                    if t >= 0:
                        fight.observed_debuffs[ename] += 1

    return fight


# ---------------------------------------------------------------------------
# Raw SWTOR combat log (.txt) parser
# ---------------------------------------------------------------------------

def _extract_bracket_blocks(line: str) -> tuple[list[str], str]:
    blocks: list[str] = []
    n = len(line)
    i = 0
    while i < n and len(blocks) < 5:
        if line[i] == "[":
            depth = 1
            j = i + 1
            while j < n and depth > 0:
                if line[j] == "[":
                    depth += 1
                elif line[j] == "]":
                    depth -= 1
                j += 1
            blocks.append(line[i + 1 : j - 1])
            i = j
        else:
            i += 1
    return blocks, line[i:].strip()


def _parse_ts_sec(ts_str: str) -> float:
    parts = ts_str.strip().split(":")
    if len(parts) != 3:
        return 0.0
    return int(parts[0]) * 3600.0 + int(parts[1]) * 60.0 + float(parts[2])


def _strip_brace_id(s: str) -> str:
    return re.sub(r"\s*\{\d+\}(?::\d+)?\s*$", "", s).strip()


def _parse_txt_actor(raw: str) -> tuple[str, Optional[int], Optional[int]]:
    if not raw:
        return "", None, None
    parts = raw.split("|")
    ident = parts[0].strip()
    hp_val, max_hp = None, None
    if len(parts) >= 3:
        m = re.match(r"^\((\d+)/(\d+)\)$", parts[2].strip())
        if m:
            hp_val, max_hp = int(m.group(1)), int(m.group(2))
    if ident.startswith("@"):
        name = ident.split("#", 1)[0].lstrip("@").strip()
        return name, hp_val, max_hp
    return _strip_brace_id(ident), hp_val, max_hp


@lru_cache(maxsize=1)
def _read_raw_events(path_str: str, _mtime_ns: int, _size: int) -> tuple[list[tuple], str]:
    """Raw log lines as event tuples plus the logging player (cached: several fights of one log are read once)."""
    path = Path(path_str)
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    raw_events: list[tuple[float, str, str, Optional[int], Optional[int], str, str, str, str]] = []

    day_offset = 0.0
    prev_t: Optional[float] = None
    player_name = ""

    for line in lines:
        if not line.startswith("["):
            continue
        blocks, rem = _extract_bracket_blocks(line)
        if len(blocks) < 5:
            continue
        t = _parse_ts_sec(blocks[0]) + day_offset
        if prev_t is not None and t < prev_t - 43200.0:
            day_offset += 86400.0
            t += 86400.0
        prev_t = t

        src_name, src_hp, src_max_hp = _parse_txt_actor(blocks[1])
        if blocks[2].strip() == "=":
            tgt_name, tgt_hp, tgt_max_hp = src_name, src_hp, src_max_hp
        else:
            tgt_name, tgt_hp, tgt_max_hp = _parse_txt_actor(blocks[2])
        if blocks[1].startswith("@") and not player_name:
            player_name = src_name
        act_name = _strip_brace_id(blocks[3])

        eff_block = blocks[4]
        if ":" in eff_block:
            ev_kind, ev_val = [x.strip() for x in eff_block.split(":", 1)]
        else:
            ev_kind, ev_val = eff_block.strip(), ""
        ev_kind = _strip_brace_id(ev_kind)
        m_eid = re.search(r"\{(\d+)\}", ev_val)
        ev_id = m_eid.group(1) if m_eid else ""
        ev_val = _strip_brace_id(ev_val)
        raw_events.append((t, src_name, tgt_name, tgt_hp, tgt_max_hp, act_name, ev_kind, ev_val, rem, ev_id))
    return raw_events, player_name


# Combat that starts again after this many seconds without any damage is a new pull.
WIPE_PAUSE_S = 20.0


def fight_segments(raw_events: list[tuple]) -> list[tuple[int, int]]:
    """First and last event index of every fight.

    A fight runs from EnterCombat to ExitCombat of the logging player; a combat drop of up to 4 s (stealth) is part of
    it. Dying logs no ExitCombat: a new EnterCombat after a pause without damage is the next pull, and the fight before
    it ended with the last damage. After a revive in the middle of a fight there is no such pause, so it goes on.
    """
    segments: list[tuple[int, int]] = []
    start: Optional[int] = None
    last_damage: Optional[int] = None
    for i, ev in enumerate(raw_events):
        if ev[6] == "ApplyEffect" and ev[7] == "Damage":
            last_damage = i
        elif ev[6] == "Event" and ev[7] == "EnterCombat":
            if start is None:
                start = i
            elif last_damage is not None and last_damage > start and ev[0] - raw_events[last_damage][0] >= WIPE_PAUSE_S:
                segments.append((start, last_damage))
                start = i
        elif ev[6] == "Event" and ev[7] == "ExitCombat" and start is not None:
            segments.append((start, i))
            start = None
    if start is not None:
        segments.append((start, last_damage if last_damage is not None and last_damage > start else len(raw_events) - 1))
    merged: list[tuple[int, int]] = []
    for s, e in segments:
        if merged and raw_events[s][0] - raw_events[merged[-1][1]][0] <= 4.0:
            merged[-1] = (merged[-1][0], e)
        else:
            merged.append((s, e))
    return merged


def list_txt_players(path: Path, fight_index: Optional[int] = None) -> list[str]:
    """Lists all @Player names seen in a raw SWTOR .txt log (optionally scoped to one fight)."""
    stat = path.stat()
    raw_events, _ = _read_raw_events(str(path), stat.st_mtime_ns, stat.st_size)
    text = path.read_text(encoding="utf-8", errors="replace")
    all_players = set(re.findall(r"\[@([^#|]+)#\d+\|", text))
    if not all_players:
        return []
    if fight_index is None:
        return sorted(all_players)
    merged = fight_segments(raw_events)
    if not merged:
        return sorted(all_players)
    s_i, e_i = merged[max(0, min(fight_index - 1, len(merged) - 1))]
    active = {ev[1] for ev in raw_events[s_i : e_i + 1] if ev[1] in all_players}
    return sorted(active) if active else sorted(all_players)


def parse_raw_txt_log(
    path: Path,
    fight_index: Optional[int] = None,
    player_name: Optional[str] = None,
) -> ParsedFight:
    """Parses a raw SWTOR combat log (.txt) into a ParsedFight (selecting longest fight & log owner by default)."""
    stat = path.stat()
    raw_events, default_player = _read_raw_events(str(path), stat.st_mtime_ns, stat.st_size)
    target_player = default_player
    if player_name:
        want = player_name.lstrip("@").strip().lower()
        known = list_txt_players(path)
        matched = next((p for p in known if p.lower() == want), None)
        target_player = matched if matched is not None else player_name.lstrip("@").strip()
    player_name = target_player

    merged = fight_segments(raw_events)
    if not merged:
        merged = [(0, len(raw_events) - 1)] if raw_events else []
    if not merged:
        raise ValueError(f"No combat events found in {path}")

    if fight_index is not None:
        chosen = merged[max(0, min(fight_index - 1, len(merged) - 1))]
    else:
        chosen = max(merged, key=lambda seg: seg[1] - seg[0])

    seg_start, seg_end = chosen
    t0 = raw_events[seg_start][0]

    # Include pre-pull buff state up to 60s before fight start
    pre_start = seg_start
    while pre_start > 0 and (t0 - raw_events[pre_start - 1][0]) <= 60.0:
        pre_start -= 1

    fight = ParsedFight(
        source_path=str(path),
        source_format="raw_txt",
        player_name=player_name,
        duration=max(0.0, raw_events[seg_end][0] - t0),
        own_observed_debuffs=Counter(),
    )

    # Parse DisciplineChanged for player_name (class/spec + reported IR)
    for ev in raw_events[: seg_end + 1]:
        if ev[6] == "DisciplineChanged" and ev[1] == player_name:
            # ev[7] looks like "Mercenary {id}/Bodyguard {id}" -> clean both halves
            parts = [_strip_brace_id(p) for p in ev[7].split("/")]
            if len(parts) == 2 and parts[0] and parts[1]:
                fight.discipline = f"{parts[0]} / {parts[1]}"
            m_ir = re.search(r"\((\d+)\)", ev[8])
            if m_ir and int(m_ir.group(1)) > 0:
                fight.reported_gear_rating = int(m_ir.group(1))

    tgt_counts: Counter = Counter()
    for ev in raw_events[seg_start : seg_end + 1]:
        if ev[6] == "ApplyEffect" and ev[7] == "Damage" and ev[1] == player_name and ev[2] != player_name:
            tgt_counts[ev[2]] += 1
    if tgt_counts:
        fight.target_name = tgt_counts.most_common(1)[0][0]

    player_buffs: dict[str, int] = {}
    player_buffs_by_id: dict[tuple[str, str], int] = {}
    last_removed_pbuffs: dict[str, tuple[float, int]] = {}
    active_cast_tokens: dict[str, dict[str, Any]] = {}
    target_debuffs_by_src: dict[tuple[str, str], int] = {}
    own_active_tdebuffs: set[str] = set()
    max_hp_seen = 0

    # Identify player buffs that appear under >= 2 distinct {effect_id}s in this fight
    # (e.g. Pyrotech Flame Dissipation stacker {..9268} vs +10% elemental buff {..9272}).
    _pbuff_seen_ids: dict[str, set[str]] = defaultdict(set)
    for idx in range(pre_start, seg_end + 1):
        ev_row = raw_events[idx]
        if (
            ev_row[2] == player_name
            and ev_row[6] in ("ApplyEffect", "ModifyCharges", "RemoveEffect")
            and ev_row[7] not in ("Damage", "Heal")
            and ev_row[9]
        ):
            _pbuff_seen_ids[ev_row[7]].add(ev_row[9])
    colliding_pbuff_names: frozenset[str] = frozenset(
        nm for nm, ids in _pbuff_seen_ids.items() if len(ids) >= 2
    )
    _shared_raid_td_prefixes = _CANONICAL_RAID_TDEBUFF_PREFIXES + (
        "Shattered",
        "Trauma",
        "Weakened",
        "Unsteady",
        "Impaired",
    )

    def _snapshot_hit_tdebuffs() -> dict[str, int]:
        # Per-caster debuffs (`from_actor: caster`, e.g. Deathmark, Scorch, Bleeding (Deadly Saber))
        # come strictly from `player_name`, while shared raid debuffs union across all active raid sources
        # so one teammate's RemoveEffect never deletes another teammate's active raid debuff or class DoT.
        out_td: dict[str, int] = {}
        for (s_actor, d_nm), ch_v in target_debuffs_by_src.items():
            if s_actor == player_name:
                out_td[d_nm] = ch_v
        for (s_actor, d_nm), ch_v in target_debuffs_by_src.items():
            if s_actor != player_name and d_nm not in out_td and d_nm.startswith(_shared_raid_td_prefixes):
                out_td[d_nm] = max(out_td.get(d_nm, 0), ch_v)
        return out_td

    # Carry truly permanent (>60s / indefinite) player buffs (stims, class buffs, stances/cells/forms, Guard)
    # applied earlier in the log before `pre_start` (>60s before pull), while expiring any short-duration
    # combat procs across prior global ExitCombat / Death boundaries (which otherwise lack RemoveEffect
    # for out-of-range raid teammates).
    _permanent_exact = frozenset({
        "Coordination", "Lucky Shots", "Mark of Power", "Force Valor",
        "Unnatural Might", "Force Might", "Hunter's Boon", "Fortification", "Trooper's Fortitude",
        "Guard", "Protected", "Satiated",
        "Dark Charge", "Lightning Charge", "Surging Charge",
        "Combat Technique", "Force Technique", "Shadow Technique",
        "Combustible Gas Cylinder", "High Velocity Gas Cylinder", "Ion Gas Cylinder",
        "Plasma Cell", "Armor Piercing Cell", "Ion Cell",
        "Shii-Cho Form", "Soresu Form", "Shien Form", "Ataru Form", "Juyo Form",
    })
    for idx in range(0, pre_start):
        _, _, tgt_name, _, _, _, ev_kind, ev_val, rem, ev_id = raw_events[idx]
        if ev_kind == "Event" and ev_val in ("ExitCombat", "Death"):
            for p_drop in list(player_buffs.keys()):
                if p_drop not in _permanent_exact and not p_drop.endswith(" Stim"):
                    player_buffs.pop(p_drop, None)
                    for k_id in [k for k in player_buffs_by_id if k[0] == p_drop]:
                        player_buffs_by_id.pop(k_id, None)
            continue
        if (
            tgt_name == player_name
            and ev_kind in ("ApplyEffect", "ModifyCharges", "RemoveEffect")
            and ev_val not in ("Damage", "Heal")
        ):
            if ev_kind == "RemoveEffect":
                player_buffs_by_id.pop((ev_val, ev_id), None)
                if not any(k[0] == ev_val for k in player_buffs_by_id):
                    player_buffs.pop(ev_val, None)
            elif ev_val in _permanent_exact or ev_val.endswith(" Stim"):
                m_ch = re.search(r"\((\d+)(?:\s+charges?(?:\s*\{\d+\})?)?\)", rem)
                ch_v = int(m_ch.group(1)) if m_ch else 1
                player_buffs_by_id[(ev_val, ev_id)] = ch_v
                player_buffs[ev_val] = ch_v

    seeded_fight_entry = False
    for idx in range(pre_start, seg_end + 1):
        t_abs, src_name, tgt_name, tgt_hp, tgt_max_hp, act_name, ev_kind, ev_val, rem, ev_id = raw_events[idx]
        t = t_abs - t0
        in_fight = idx >= seg_start
        if in_fight and not seeded_fight_entry:
            seeded_fight_entry = True
            for b_act in player_buffs:
                fight.observed_buffs[b_act] += 1
            if fight.own_observed_debuffs is not None:
                for d_act in own_active_tdebuffs:
                    fight.own_observed_debuffs[d_act] += 1

        if tgt_name == fight.target_name and tgt_max_hp and tgt_max_hp > max_hp_seen:
            max_hp_seen = tgt_max_hp

        if in_fight and ev_kind == "Event" and ev_val == "AbilityActivate" and src_name == player_name:
            fight.ability_casts.append((t, act_name))
            active_cast_tokens[act_name] = {
                "t_act": t,
                "snap_pb": dict(player_buffs),
                "activate_consumed": {},
                "hit_consumed": {},
                "last_hit_t": None,
            }
            continue

        if in_fight and ev_kind == "ApplyEffect" and ev_val == "Damage" and src_name == player_name and tgt_name == fight.target_name:
            is_miss = bool(re.search(r"-(miss|deflect|dodge|parry|resist)\b", rem, re.I))
            m_dmg = re.search(r"\((\d+)(\*?)(?:\s+~(\d+))?\s*([a-zA-Z]*)", rem)
            if m_dmg:
                dmg = int(m_dmg.group(1))
                is_crit = m_dmg.group(2) == "*"
                raw_dmg = int(m_dmg.group(3)) if m_dmg.group(3) else dmg
                dtype = m_dmg.group(4) or ""
                if dmg == 0 and is_miss:
                    is_crit = False
                hp_pct = (tgt_hp / tgt_max_hp) if (tgt_hp is not None and tgt_max_hp) else 1.0
                eff_pb = dict(player_buffs)
                carried_set: set[str] = set()
                for rk, (rt, rch) in last_removed_pbuffs.items():
                    if abs(t - rt) <= 0.001 and rk not in eff_pb and rk not in _EXTERNAL_PBUFF_SIG_KEYS:
                        eff_pb[rk] = rch
                        carried_set.add(rk)
                tok = active_cast_tokens.get(act_name)
                if tok is not None:
                    tok["last_hit_t"] = t
                    if 0.0 <= (t - tok["t_act"]) <= 1.2:
                        for rk, rch in tok["activate_consumed"].items():
                            if rk not in eff_pb and rk not in _EXTERNAL_PBUFF_SIG_KEYS:
                                eff_pb[rk] = rch
                                carried_set.add(rk)
                    for rk, (rt_h, rch) in tok["hit_consumed"].items():
                        if 0.0 <= (t - rt_h) <= 0.45 and rk not in eff_pb and rk not in _EXTERNAL_PBUFF_SIG_KEYS:
                            eff_pb[rk] = rch
                            carried_set.add(rk)
                fight.hits.append(HitRecord(
                    t=t,
                    ability=act_name,
                    dmg=dmg,
                    raw_dmg=raw_dmg,
                    is_crit=is_crit,
                    is_miss=is_miss,
                    dtype=dtype,
                    hp_pct=hp_pct,
                    sub30=(hp_pct <= 0.30),
                    pbuffs=eff_pb,
                    tdebuffs=_snapshot_hit_tdebuffs(),
                    carried_pbuffs=frozenset(carried_set),
                    pbuff_ids=frozenset(
                        (bn, eid) for (bn, eid) in player_buffs_by_id if bn in colliding_pbuff_names
                    ) if colliding_pbuff_names else frozenset(),
                ))
            continue

        if in_fight and ev_kind == "ApplyEffect" and ev_val == "Heal" and src_name == player_name:
            m_heal = re.search(r"\((\d+)(\*?)", rem)
            if m_heal:
                val = int(m_heal.group(1))
                is_crit = m_heal.group(2) == "*"
                if val > 0:
                    hp_pct = (tgt_hp / tgt_max_hp) if (tgt_hp is not None and tgt_max_hp) else 1.0
                    eff_pb = dict(player_buffs)
                    carried_set_h: set[str] = set()
                    for rk, (rt, rch) in last_removed_pbuffs.items():
                        if abs(t - rt) <= 0.001 and rk not in eff_pb and rk not in _EXTERNAL_PBUFF_SIG_KEYS:
                            eff_pb[rk] = rch
                            carried_set_h.add(rk)
                    tok = active_cast_tokens.get(act_name)
                    if tok is not None:
                        tok["last_hit_t"] = t
                        if 0.0 <= (t - tok["t_act"]) <= 1.2:
                            for rk, rch in tok["activate_consumed"].items():
                                if rk not in eff_pb and rk not in _EXTERNAL_PBUFF_SIG_KEYS:
                                    eff_pb[rk] = rch
                                    carried_set_h.add(rk)
                    fight.heals.append(HitRecord(
                        t=t,
                        ability=act_name,
                        dmg=val,
                        raw_dmg=val,
                        is_crit=is_crit,
                        is_miss=False,
                        dtype="heal",
                        hp_pct=hp_pct,
                        sub30=(hp_pct <= 0.30),
                        pbuffs=eff_pb,
                        tdebuffs={f"__heal_tgt:{tgt_name}": 1},
                        carried_pbuffs=frozenset(carried_set_h),
                        pbuff_ids=frozenset(
                            (bn, eid) for (bn, eid) in player_buffs_by_id if bn in colliding_pbuff_names
                        ) if colliding_pbuff_names else frozenset(),
                    ))
            continue

        if ev_kind in ("ApplyEffect", "ModifyCharges", "RemoveEffect") and ev_val not in ("Damage", "Heal"):
            m_ch = re.search(r"\((\d+)(?:\s+charges?(?:\s*\{\d+\})?)?\)", rem)
            charges = int(m_ch.group(1)) if m_ch else 1
            if tgt_name == player_name:
                fight.buff_events.append((t, ev_kind, ev_val, ev_id, charges))
                if ev_kind == "RemoveEffect":
                    prev_ch = player_buffs_by_id.pop((ev_val, ev_id), None)
                    if prev_ch is None and not ev_id:
                        for k_id in [k for k in player_buffs_by_id if k[0] == ev_val]:
                            prev_ch = player_buffs_by_id.pop(k_id, None)
                    rem_vals = [v for (bn, _), v in player_buffs_by_id.items() if bn == ev_val]
                    if rem_vals:
                        player_buffs[ev_val] = max(rem_vals)
                    else:
                        prev_any = player_buffs.pop(ev_val, None)
                        if prev_ch is None:
                            prev_ch = prev_any
                        if prev_ch is not None:
                            last_removed_pbuffs[ev_val] = (t, prev_ch)
                            if in_fight and ev_val not in _EXTERNAL_PBUFF_SIG_KEYS:
                                for tok in active_cast_tokens.values():
                                    if 0.0 <= (t - tok["t_act"]) <= 0.015 and ev_val in tok["snap_pb"]:
                                        tok["activate_consumed"][ev_val] = prev_ch
                                    elif tok["last_hit_t"] is not None and 0.0 <= (t - tok["last_hit_t"]) <= 0.005:
                                        tok["hit_consumed"][ev_val] = (t, prev_ch)
                else:
                    player_buffs_by_id[(ev_val, ev_id)] = charges
                    player_buffs[ev_val] = max(v for (bn, _), v in player_buffs_by_id.items() if bn == ev_val)
                    last_removed_pbuffs.pop(ev_val, None)
                    if in_fight:
                        fight.observed_buffs[ev_val] += 1
            elif tgt_name == fight.target_name:
                if ev_kind == "RemoveEffect":
                    target_debuffs_by_src.pop((src_name, ev_val), None)
                    if src_name == player_name:
                        own_active_tdebuffs.discard(ev_val)
                else:
                    target_debuffs_by_src[(src_name, ev_val)] = charges
                    if src_name == player_name:
                        own_active_tdebuffs.add(ev_val)
                    if in_fight:
                        fight.observed_debuffs[ev_val] += 1
                        if src_name == player_name and fight.own_observed_debuffs is not None:
                            fight.own_observed_debuffs[ev_val] += 1

    fight.target_max_hp = max_hp_seen
    return fight


def load_log(
    path: Path,
    fight_index: Optional[int] = None,
    player_name: Optional[str] = None,
) -> ParsedFight:
    suffix = path.suffix.lower()
    if suffix in (".htm", ".html"):
        return parse_parsely_html(path)
    return parse_raw_txt_log(path, fight_index=fight_index, player_name=player_name)


def list_txt_fights(path: Path) -> list[dict[str, Any]]:
    """Lists combat segments in a raw SWTOR .txt log (merging stealth-outs <= 4s)."""
    stat = path.stat()
    raw_events, player_name = _read_raw_events(str(path), stat.st_mtime_ns, stat.st_size)
    merged = fight_segments(raw_events)

    out = []
    for i, (s, e) in enumerate(merged, 1):
        tgts = Counter(
            ev[2] for ev in raw_events[s : e + 1]
            if ev[6] == "ApplyEffect" and ev[7] == "Damage" and ev[1] == player_name and ev[2] != player_name
        )
        top_tgt, hits = tgts.most_common(1)[0] if tgts else ("", 0)
        out.append({
            "fight": i,
            "duration_s": round(max(0.0, raw_events[e][0] - raw_events[s][0]), 1),
            "target": top_tgt,
            "hits": hits,
            "events": e - s + 1,
        })
    return out


# ---------------------------------------------------------------------------
# SwtorSim Engine Context (discipline blueprints, passive mods, tick intervals, offhand flags)
# ---------------------------------------------------------------------------

def _norm_slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.strip().lower()).strip("_")


def _blueprint_effects(bp: Any) -> list[Any]:
    """Effects of a loaded blueprint (`AbilityBlueprint.effects` is a dict keyed by effect number)."""
    effects = getattr(bp, "effects", None) or []
    return list(effects.values()) if isinstance(effects, dict) else list(effects)


def _action_get(action: Any, key: str, default: Any = None) -> Any:
    """Reads an action field (`Branch.actions` holds plain dicts)."""
    return action.get(key, default) if isinstance(action, dict) else getattr(action, key, default)


def _measure_bonus_damage_multiplier(
    hits: list[HitRecord],
    fixed_damage_meta: dict[str, dict[str, Any]],
    ms_clean_ratio: float,
    relic_proc: float,
    engine_mult: float,
    eng: Optional[dict[str, Any]] = None,
    mst_mult: float = 1.05,
) -> Optional[float]:
    """Bonus Damage multiplier (e.g. 1.10) read from the log, or None if it cannot be measured.

    Normal hits give the effective Bonus Damage (0.1 * standard health included); Mastery Surge raises it by
    proc * 1.05 * 0.20 * multiplier. Uses per-hit evaluate_hit_modifiers when `eng` is provided so active
    buffs/debuffs (e.g. Deathmark, Penetrating Death, sub30) are accounted for automatically.
    """
    adrenal_names = set(ADRENAL_POWER.keys())
    values: list[float] = []
    for h in hits:
        meta = fixed_damage_meta.get(h.ability)
        if not meta or h.is_miss or h.is_crit or h.dmg <= 0:
            continue
        if MASTERY_SURGE_NAME in h.pbuffs or POWER_SURGE_NAME in h.pbuffs or (adrenal_names & set(h.pbuffs.keys())):
            continue
        hm = evaluate_hit_modifiers(
            eng, h.ability, h.sub30, h.pbuffs, h.tdebuffs,
            carried_pbuffs=h.carried_pbuffs,
            pbuff_ids=h.pbuff_ids,
            synthetic_effects=h.synthetic_effects,
        ) if eng is not None else None
        if hm is not None:
            h_coeff = float(hm.get("coeff") or meta["coeff"])
            denom = hm["mit"] * hm["total_multiplier"] * h_coeff
        else:
            if h.sub30:
                continue
            denom = meta["mit"] * meta["total_mult"] * meta["coeff"]
        if denom > 0.0:
            values.append(h.dmg / denom)
    if len(values) < 5 or relic_proc <= 0.0:
        return None
    # Largest group within 0.2%: abilities whose multiplier does not fit the hit fall outside it.
    values.sort()
    best: list[float] = []
    for i, low in enumerate(values):
        group = [v for v in values[i:] if v <= low * 1.002]
        if len(group) > len(best):
            best = group
    if len(best) < 5:
        return None
    measured = (ms_clean_ratio - 1.0) * statistics.median(best) / (relic_proc * mst_mult * 0.20)
    # The engine misses at most a passive BD implant (+3%..+5%). A value >= +7% above engine_mult means an
    # unaccounted damage-done/taken buff (e.g. unseen raid debuff or out-of-range teammate stack buff).
    return round(measured, 2) if engine_mult - 0.02 <= measured <= engine_mult + 0.065 else None


_RAID_DEBUFF_PREFIX_TO_CANONICAL: tuple[tuple[str, str], ...] = (
    ("Sundered", "Sundered (Physical)"),
    ("Armor Reduced", "Sundered (Physical)"),
    ("Shattered", "Sundered (Physical)"),
    ("Beat Down", "Beat Down (Physical)"),
    ("Marked", "Marked (Physical)"),
    ("Vulnerable", "Vulnerable (Force)"),
    ("Susceptible", "Susceptible (Tech)"),
    ("Assailable", "Assailable (Mental)"),
    ("Overwhelmed", "Overwhelmed (Mental)"),
)


def evaluate_hit_modifiers(
    eng: Optional[dict[str, Any]],
    ability: str,
    sub30: bool,
    pbuffs: dict[str, int],
    tdebuffs: Any,
    dummy_base_armor_override: Optional[float] = None,
    carried_pbuffs: frozenset[str] = frozenset(),
    pbuff_ids: frozenset[tuple[str, str]] = frozenset(),
    synthetic_effects: frozenset[tuple[str, int]] = frozenset(),
) -> Optional[dict[str, float]]:
    """Evaluates SwtorSim's exact handle_modifiers + handle_mitigation + validate_all branch selection."""
    if eng is None:
        return None
    action_data = eng.get("_action_data_by_name", {}).get(ability)
    if not action_data:
        return None

    # Engine cast-lifecycle filter for cast-carried buffs (docs/engine_mechanics.md §6.2.10, §7.5, §10.5):
    #   - Periodic DoT ticks (`_periodic_only_names`) resolve at tick time, never inheriting activate buffs.
    #   - Instant abilities run `on_ability_post_activate` BEFORE entry effects, stripping pure post-activate
    #     spenders (`_post_activate_strip_buffs`, e.g. Tactical Advantage on Toxic Haze) before Hit 1, whereas
    #     `on_damage_dealt` removers (Energize, Pulverize, Priming Bolts) and 0s-cast buffs (Convection,
    #     Zeroing Shots, Lethal Takedown) apply across all direct hits of that cast.
    strip_carried: set[str] = set()
    if carried_pbuffs:
        periodic_only = eng.get("_periodic_only_names") or frozenset()
        if ability in periodic_only:
            strip_carried.update(carried_pbuffs)
        else:
            act_type = (eng.get("_activation_type_by_name") or {}).get(ability, "instant")
            if act_type == "instant":
                pa_strip = eng.get("_post_activate_strip_buffs") or frozenset()
                for ck in carried_pbuffs:
                    if ck.lower() in pa_strip:
                        strip_carried.add(ck)

    pb_key = tuple(sorted(
        (k, v) for k, v in pbuffs.items()
        if k not in IGNORED_PBUFFS and k not in strip_carried
    ))
    pb_ids_key = tuple(sorted(
        (bn, eid) for bn, eid in pbuff_ids
        if bn not in IGNORED_PBUFFS and bn not in strip_carried
    )) if pbuff_ids else ()
    syn_key = tuple(sorted(synthetic_effects)) if synthetic_effects else ()
    td_dict = tdebuffs if isinstance(tdebuffs, dict) else {k: 1 for k in tdebuffs}
    td_names = tuple(sorted(td_dict.keys()))
    self_stacks = int(td_dict.get(ability, 1)) if ability in td_dict else 1
    armor_key = round(float(dummy_base_armor_override), 1) if dummy_base_armor_override is not None else None
    cache_key = (ability, self_stacks, bool(sub30), pb_key, pb_ids_key, syn_key, td_names, armor_key)
    cache = eng.setdefault("_hit_mod_cache", {})
    if cache_key in cache:
        return cache[cache_key]

    try:
        from src.swtorsim.combat_math import handle_mitigation, handle_modifiers
        from src.swtorsim.effects import ActiveEffect, EffectCollection
        from src.swtorsim.requirements import validate_all
    except Exception:
        return None

    player = eng.get("_player")
    dummy = eng.get("_dummy")
    effects_by_name = eng.get("_effects_by_name", {})
    raid_debuffs = eng.get("_raid_debuff_effects", {})
    fixed_branches = eng.get("_fixed_branches_by_name", {}).get(ability)
    base_p = eng.get("_base_player_effects")
    base_d = eng.get("_base_dummy_effects")
    if player is None or dummy is None or base_p is None or base_d is None:
        return None

    skip_stat_procs = (
        {CRITICAL_SURGE_NAME, MASTERY_SURGE_NAME, POWER_SURGE_NAME}
        | set(ADRENAL_POWER.keys())
        | set(CRITICAL_ADRENAL_NAMES)
    )
    orig_dummy_base_armor = dummy.base_stats.get("Armor")
    player.effects = EffectCollection(base_p.copy() if hasattr(base_p, "copy") else dict(base_p))
    dummy.effects = EffectCollection(base_d.copy() if hasattr(base_d, "copy") else dict(base_d))
    dummy.hp = int(max(1, dummy.max_hp * (0.20 if sub30 else 0.80)))
    dummy_armor_dirty = False
    if dummy_base_armor_override is not None:
        dummy.base_stats["Armor"] = float(dummy_base_armor_override)
        dummy_armor_dirty = True

    base_p_names = eng.get("_base_player_effect_names") or frozenset()
    pa_siblings = eng.get("_post_activate_called_siblings") or {}
    same_name_id_map = eng.get("_same_name_id_map") or {}
    same_name_colliding = eng.get("_same_name_colliding_names") or frozenset()
    by_fqn_eff = eng.get("_by_fqn_eff") or {}
    pb_ids_by_name: dict[str, list[str]] = defaultdict(list)
    for bn_i, eid_i in pb_ids_key:
        pb_ids_by_name[bn_i.lower()].append(eid_i)
    try:
        for bname, stacks in pb_key:
            if bname in skip_stat_procs or (bname.lower() in base_p_names and stacks <= 1):
                continue
            bn_l = bname.lower()
            if bn_l in same_name_colliding and bn_l in pb_ids_by_name:
                # Disambiguated same-name effects (e.g. Flame Dissipation stacker vs +10% elemental buff):
                # activate ONLY the exact blueprint Effect(s) mapped from the active {effect_id}(s).
                for eid_cur in pb_ids_by_name[bn_l]:
                    mapped = same_name_id_map.get((bn_l, eid_cur))
                    if not mapped:
                        continue
                    bp_m, eff_m = mapped
                    try:
                        ae_m = ActiveEffect.from_effect(
                            ability=bp_m, effect=eff_m, current_time=0.0, expires_at=None,
                            caster=player, target=player, sim=None,
                        )
                        if stacks > 1 and getattr(eff_m, "stack_charge", None):
                            if int(stacks) > getattr(ae_m, "max_stacks", 1):
                                ae_m.max_stacks = int(stacks)
                            ae_m.stacks = int(stacks)
                        player.effects[f"__log_p:{bname}:{eid_cur}"] = ae_m
                    except Exception:
                        continue
                continue
            cands = effects_by_name.get(bn_l)
            if not cands:
                continue
            bp, eff = cands[0]
            try:
                ae = ActiveEffect.from_effect(
                    ability=bp, effect=eff, current_time=0.0, expires_at=None,
                    caster=player, target=player, sim=None,
                )
                if stacks > 1:
                    if int(stacks) > getattr(ae, "max_stacks", 1):
                        ae.max_stacks = int(stacks)
                    ae.stacks = int(stacks)
                player.effects[f"__log_p:{bname}"] = ae
            except Exception:
                continue

        # Attach blueprint-synthesized hidden timed effects (is_hidden=True, duration>0)
        # and name-only Parsely transition effects active at this hit's timestamp.
        for syn_fqn, syn_num in syn_key:
            mapped_syn = by_fqn_eff.get((syn_fqn, syn_num))
            if not mapped_syn:
                continue
            bp_s, eff_s = mapped_syn
            try:
                ae_syn = ActiveEffect.from_effect(
                    ability=bp_s, effect=eff_s, current_time=0.0, expires_at=None,
                    caster=player, target=player, sim=None,
                )
                player.effects[f"__log_syn:{syn_fqn}:{syn_num}"] = ae_syn
            except Exception:
                continue

        # Attach hidden post-activate sibling effects called by active buffs when their conditions pass
        # (e.g. Energize Branch 3 -> hidden Energize_3 +50% Force Crit Damage on Shock when Recklessness is up).
        ab_fqn_cur = action_data.get("ability_fqn", "")
        ab_tags_cur = action_data.get("tags") or frozenset()
        for bname, _ in pb_key:
            for sib in pa_siblings.get(bname.lower(), ()):
                sib_specs = sib["ability_specs"]
                sib_tags = sib["trigger_tags"]
                if sib_specs and ab_fqn_cur not in sib_specs:
                    continue
                if sib_tags and not (ab_tags_cur & sib_tags):
                    continue
                cond = sib["conditions"]
                if cond:
                    try:
                        if not validate_all(cond, player, dummy):
                            continue
                    except Exception:
                        continue
                try:
                    ae_sib = ActiveEffect.from_effect(
                        ability=sib["bp"], effect=sib["sib_eff"], current_time=0.0, expires_at=None,
                        caster=player, target=player, sim=None,
                    )
                    player.effects[f"__log_pa_sib:{bname}:{getattr(sib['sib_eff'], 'number', 0)}"] = ae_sib
                except Exception:
                    continue

        for dname in td_names:
            if dname == "Operation Debuffs" or dname.endswith(" Health"):
                continue
            cands = effects_by_name.get(dname.lower())
            if cands:
                bp, eff = cands[0]
                try:
                    ae = ActiveEffect.from_effect(
                        ability=bp, effect=eff, current_time=0.0, expires_at=None,
                        caster=player, target=dummy, sim=None,
                    )
                    st = td_dict.get(dname, 1)
                    if st > 1:
                        if int(st) > getattr(ae, "max_stacks", 1):
                            ae.max_stacks = int(st)
                        ae.stacks = int(st)
                    dummy.effects[f"__log_t:{dname}"] = ae
                except Exception:
                    pass
            # Also map canonical cross-class raid debuffs in multi-player Operation logs
            for pref, canon_key in _RAID_DEBUFF_PREFIX_TO_CANONICAL:
                if dname.startswith(pref) and canon_key in raid_debuffs and canon_key not in dummy.effects:
                    dummy.effects[canon_key] = raid_debuffs[canon_key]
                    if canon_key == "Sundered (Physical)":
                        dummy_armor_dirty = True
                    break

        if dummy_armor_dirty:
            dummy.recalculate_stats()
        player.recalculate_stats()

        # Resolve per-hit conditional damage branch via requirements.validate_all (e.g. Deathmark +15% DoT branches)
        use_ad = action_data
        hit_coeff: Optional[float] = None
        hit_shp: Optional[float] = None
        stack_mult = 1.0
        if fixed_branches:
            tick_cands = [fb for fb in fixed_branches if fb["is_tick"]]
            ordered_cands = tick_cands if tick_cands else fixed_branches
            for fb in ordered_cands:
                cond = getattr(fb["branch"], "conditions", None)
                if cond:
                    try:
                        if not validate_all(cond, player, dummy):
                            continue
                    except Exception:
                        continue
                use_ad = fb["action_data"]
                hit_coeff = fb["coeff"]
                hit_shp = fb["shp"]
                if fb.get("scales_with_stacks"):
                    stack_mult = float(max(1, int(td_dict.get(ability, 1))))
                break

        dmg_type = use_ad.get("damage_type", 1)
        mods = handle_modifiers(player, dummy, use_ad, damage_type=dmg_type)
        mit = handle_mitigation(player, dummy, 1.0, dmg_type, mods)
        total_arpen = float(mods.get("bonus_armor_pen", 0.0)) + float(player.stats.get("Armor Penetration", 0.0))
        out: dict[str, float] = {
            "bonus_crit_chance": float(mods.get("bonus_crit_chance", 0.0)),
            "bonus_crit_modifier": float(mods.get("bonus_crit_modifier", 0.0)),
            "bonus_armor_pen": total_arpen,
            "total_multiplier": float(mods.get("total_multiplier", 1.0)) * stack_mult,
            "mit": float(mit),
        }
        if hit_coeff is not None and hit_shp is not None:
            out["coeff"] = float(hit_coeff)
            out["shp"] = float(hit_shp)
        cache[cache_key] = out
        return out
    except Exception:
        return None
    finally:
        if orig_dummy_base_armor is not None:
            dummy.base_stats["Armor"] = orig_dummy_base_armor
        player.effects = EffectCollection(base_p.copy() if hasattr(base_p, "copy") else dict(base_p))
        dummy.effects = EffectCollection(base_d.copy() if hasattr(base_d, "copy") else dict(base_d))
        try:
            if dummy_armor_dirty:
                dummy.recalculate_stats()
            player.recalculate_stats()
        except Exception:
            pass


def _recompute_engine_mitigation(eng: dict[str, Any], level: int) -> None:
    """Recomputes armor mitigation factors in `fixed_damage_meta` for `level`."""
    try:
        from src.swtorsim.combat_math import handle_mitigation
    except Exception:
        return
    player = eng.get("_player")
    dummy = eng.get("_dummy")
    if player is None or dummy is None:
        return
    player.level = level
    eng.get("_hit_mod_cache", {}).clear()
    for meta in eng.get("fixed_damage_meta", {}).values():
        dmg_type = meta.get("damage_type", 1)
        mods = {"bonus_armor_pen": meta.get("bonus_armor_pen", 0.0)}
        try:
            meta["mit"] = handle_mitigation(player, dummy, 1.0, dmg_type, mods)
        except Exception:
            pass


def _is_gear_fqn_valid_for_class(fqn: str, cls_raw: str, is_tank: bool = False) -> bool:
    """Checks whether a tactical or legendary implant FQN is wearable by `cls_raw`."""
    try:
        from src.swtorsim.run_config import CLASS_FQN_KEYWORDS
        keywords = CLASS_FQN_KEYWORDS.get(cls_raw.strip().lower())
    except Exception:
        keywords = None
    if ".generic." in fqn:
        if ".generic.tank." in fqn and not is_tank:
            return False
        if ".generic.healer." in fqn:
            return False
        return True
    if not keywords:
        return True
    parts = fqn.split(".")
    # e.g. abl.itm.legendary.inq_con.sin_shad.force_training -> parts[4] == 'sin_shad' must match adv-class keywords
    if fqn.startswith("abl.itm.legendary.") and len(parts) >= 6:
        adv_seg = parts[4]
        adv_keywords = [k for k in keywords if k not in ("inq_con", "war_kni", "bh_tr", "bou_tro", "age_smu")]
        if adv_keywords and adv_seg not in adv_keywords:
            return False
    if fqn.startswith("abl.itm.tactical.sow.") and len(parts) >= 7:
        adv_seg = parts[5]
        adv_keywords = [k for k in keywords if k not in ("inq_con", "war_kni", "bh_tr", "bou_tro", "age_smu")]
        if adv_keywords and adv_seg not in adv_keywords:
            return False
    return any(k in fqn for k in keywords)


def _discover_passive_legendary_candidates(
    gear_map: dict[str, str],
    parsed_dir: Path,
    cls_raw: str,
    is_tank: bool,
    observed_legendary_fqns: list[str],
) -> list[dict[str, str]]:
    """Discovers purely-invisible offensive passive legendary implants wearable by `cls_raw`."""
    obs_set = set(observed_legendary_fqns)
    out: list[dict[str, str]] = []
    seen_fqn: set[str] = set()
    for gname, gfqn in sorted(gear_map.items()):
        if not gfqn.startswith("abl.itm.legendary.") or gfqn in obs_set or gfqn in seen_fqn:
            continue
        if not _is_gear_fqn_valid_for_class(gfqn, cls_raw, is_tank=is_tank):
            continue
        p = parsed_dir / Path(*gfqn.split("."))
        cand = p.parent / (p.name + ".json")
        if not cand.exists():
            continue
        try:
            txt = cand.read_text(encoding="utf-8")
            d = json.loads(txt)
        except Exception:
            continue
        if d.get("type") != "passive":
            continue
        # Skip implants that emit a visible positive buff (would be in observed_buffs when active)
        has_vis_buff = any(
            not e.get("is_hidden", False) and e.get("slot_type") == "conSlotEffectPositive"
            for e in d.get("effects", [])
        )
        if has_vis_buff:
            continue
        # Keep implants that modify offensive damage / bonus damage / mastery / crit / alacrity
        if any(tok in txt for tok in ("damage_bonus", "damage_done", "critical_chance", "critical_damage", "STAT_att_mastery")):
            clean_name = re.sub(r"\s+Package$", "", gname, flags=re.I).strip()
            out.append({"name": clean_name, "fqn": gfqn})
            seen_fqn.add(gfqn)
    return out


def build_engine_context(
    fight: ParsedFight,
    level: int = 85,
    extra_tree_fqns: Optional[list[str]] = None,
    extra_gear_fqns: Optional[list[str]] = None,
) -> Optional[dict[str, Any]]:
    """Hydrates a SwtorSim Player + Dummy for the fight's discipline to query exact combat math.

    Returns None gracefully if discipline is unknown or cannot be resolved in data/extractor.
    """
    if not fight.discipline or "/" not in fight.discipline:
        return None

    cls_raw, spec_raw = [p.strip() for p in fight.discipline.split("/", 1)]
    cls_slug, spec_slug = _norm_slug(cls_raw), _norm_slug(spec_raw)

    env = "live"
    disc_path = REPO_ROOT / "data" / "extractor" / env / "disciplines" / cls_slug / f"{spec_slug}.json"
    if not disc_path.exists():
        # Match by filename slug first, then by internal JSON `tab_name` / `package_name`
        # (resolves GOM slug aliases like powertech/firebug=Pyrotech, specialist/*=Vanguard/*,
        # shadow/combat=Kinetic Combat, operative/medic=Medicine across all 48 disciplines).
        disc_root = REPO_ROOT / "data" / "extractor" / env / "disciplines"
        if not disc_root.exists():
            return None
        found = None
        all_disc_files = sorted(disc_root.rglob("*.json"))
        for p in all_disc_files:
            if _norm_slug(p.stem) == spec_slug and _norm_slug(p.parent.name) == cls_slug:
                found = p
                break
        if found is None:
            for p in all_disc_files:
                try:
                    meta = json.loads(p.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if _norm_slug(meta.get("tab_name", "")) == cls_slug and _norm_slug(meta.get("package_name", "")) == spec_slug:
                    found = p
                    break
        if found is None:
            return None
        disc_path = found

    try:
        from src.swtorsim.class_buffs import apply_class_buffs
        from src.swtorsim.combat_math import handle_mitigation, handle_modifiers
        from src.swtorsim.config_load import (
            load_complete_loadout,
            load_training_dummy_armor_debuffs,
        )
        from src.swtorsim.entities import Dummy, Player
        from src.swtorsim.run_config import get_training_dummy_armor_debuff_path
        from src.swtorsim.settings import set_data_environment
    except Exception:
        return None

    set_data_environment(env)
    parsed_dir = REPO_ROOT / "data" / "extractor" / env / "parsed"
    disc_data = json.loads(disc_path.read_text(encoding="utf-8"))

    # Gather unconditional discipline FQNs + only skill-tree / gear items observed on THIS player.
    # In multi-player raw .txt raid logs, `own_observed_debuffs` scopes loadout ownership strictly to
    # debuffs applied by `player_name`, preventing teammates' tactical/tree debuffs from cross-contaminating.
    own_debuffs = fight.own_observed_debuffs if fight.own_observed_debuffs is not None else fight.observed_debuffs
    observed_counts: Counter = Counter()
    for k, cnt in fight.observed_buffs.items():
        observed_counts[k.lower()] += int(cnt)
    for k, cnt in own_debuffs.items():
        observed_counts[k.lower()] += int(cnt)
    for h in fight.hits:
        observed_counts[h.ability.lower()] += 1
    for h in fight.heals:
        observed_counts[h.ability.lower()] += 1
    for _, a in fight.ability_casts:
        observed_counts[a.lower()] += 1
    observed_names = set(observed_counts.keys())

    try:
        from src.swtorsim.config_load import _referenced_ability_fqns as _ref_abl_fqns
    except Exception:
        def _ref_abl_fqns(_node: Any) -> list[str]:  # type: ignore[misc]
            return []

    def _load_parsed_dict(fqn: str) -> Optional[dict[str, Any]]:
        p = parsed_dir / Path(*fqn.split("."))
        cand = p.parent / (p.name + ".json")
        if not cand.exists():
            return None
        try:
            return json.loads(cand.read_text(encoding="utf-8"))
        except Exception:
            return None

    selected_fqns: list[str] = []
    baseline_names: set[str] = set()
    for entry in disc_data.get("active_abilities", []):
        fqn = entry if isinstance(entry, str) else entry.get("fqn")
        if fqn:
            selected_fqns.append(fqn)
            bd = _load_parsed_dict(fqn)
            if bd is not None:
                b_nm = str(bd.get("name", "") or "").strip().lower()
                if b_nm and bd.get("type") == "active":
                    baseline_names.add(b_nm)
                for eff in bd.get("effects", []):
                    if not (eff.get("entry") and eff.get("is_hidden")):
                        e_nm = str(eff.get("name", "") or "").strip().lower()
                        if e_nm:
                            baseline_names.add(e_nm)

    def _is_pure_hidden_passive(d: Optional[dict[str, Any]]) -> bool:
        if d is None or d.get("type") != "passive":
            return False
        if _ref_abl_fqns(d):
            return False
        effs = d.get("effects") or []
        return all(bool(e.get("entry")) and bool(e.get("is_hidden")) for e in effs)

    def _fqn_match_score(fqn: str, allow_baseline_names: bool = True, _depth: int = 0) -> int:
        d = _load_parsed_dict(fqn)
        if d is None:
            return 0
        if _depth == 0 and _is_pure_hidden_passive(d):
            return 0
        best_cnt = 0
        # Passive blueprints never log their top-level blueprint name directly unless called as a sub-ability.
        if d.get("type") == "active" or _depth > 0:
            nm = str(d.get("name", "") or "").strip().lower()
            if nm and (allow_baseline_names or nm not in baseline_names) and nm in observed_names:
                best_cnt = max(best_cnt, observed_counts[nm])
        for eff in d.get("effects", []):
            # Pure entry+hidden listeners (e.g. Berserk_1, Traumatize_1) never emit combat log lines.
            if _depth == 0 and d.get("type") == "passive" and eff.get("entry") and eff.get("is_hidden"):
                continue
            enm = str(eff.get("name", "") or "").strip().lower()
            if enm and (allow_baseline_names or enm not in baseline_names) and enm in observed_names:
                best_cnt = max(best_cnt, observed_counts[enm])
        if _depth < 2:
            for ref_fqn in _ref_abl_fqns(d):
                best_cnt = max(
                    best_cnt,
                    _fqn_match_score(ref_fqn, allow_baseline_names=allow_baseline_names, _depth=_depth + 1),
                )
        return best_cnt

    def _fqn_name_in_observed(fqn: str, allow_baseline_names: bool = True) -> bool:
        return _fqn_match_score(fqn, allow_baseline_names=allow_baseline_names) > 0

    def _fqn_display_name(fqn: str) -> str:
        d = _load_parsed_dict(fqn)
        return str(d.get("name", "") or "") if d is not None else ""

    extra_fqn_set = set(extra_tree_fqns or ())
    chosen_tree_fqns: list[str] = []
    observed_tree_choices: list[dict[str, Any]] = []
    unresolved_tree_tiers: list[dict[str, Any]] = []
    for tier_id, choices in (disc_data.get("skill_tree") or {}).items():
        if not isinstance(choices, dict):
            continue
        tier_resolved = False
        tier_choices: list[dict[str, Any]] = []
        for slot_id, fqn_list in choices.items():
            fqns = [f for f in (fqn_list if isinstance(fqn_list, list) else [fqn_list]) if isinstance(f, str)]
            if not fqns:
                continue
            ch_name = _fqn_display_name(fqns[0]) or fqns[0].rsplit(".", 1)[-1]
            tier_choices.append({
                "slot": str(slot_id),
                "name": ch_name,
                "fqns": fqns,
            })
            is_extra = any(f in extra_fqn_set for f in fqns)
            if not tier_resolved and (is_extra or any(_fqn_name_in_observed(f) for f in fqns)):
                for f in fqns:
                    selected_fqns.append(f)
                    chosen_tree_fqns.append(f)
                if not is_extra:
                    observed_tree_choices.append({
                        "tier": str(tier_id),
                        "slot": str(slot_id),
                        "name": ch_name,
                        "fqns": fqns,
                    })
                tier_resolved = True
        if not tier_resolved and tier_choices:
            unresolved_tree_tiers.append({"tier": str(tier_id), "choices": tier_choices})

    # Also include observed tactical / legendary implants from gear_abilities_talents.json
    # (checks item catalog name AND non-baseline visible effect / sub-ability names, never pure-hidden
    # passives whose blueprint name collides with baseline abilities like Marauder's "Berserk").
    is_tank_spec = _is_tank_discipline(fight.discipline)
    extra_gear_set = set(extra_gear_fqns or ())
    gear_map_path = REPO_ROOT / "data" / "extractor" / env / "gear_abilities_talents.json"
    observed_gear_fqns: list[str] = []
    observed_legendary_fqns: list[str] = []
    candidate_passive_implants: list[dict[str, str]] = []
    candidate_tacticals: list[dict[str, Any]] = []
    if gear_map_path.exists():
        gear_map = json.loads(gear_map_path.read_text(encoding="utf-8"))
        matched_tacticals: list[tuple[int, str]] = []
        matched_legendaries: list[tuple[int, str]] = []
        matched_other_gear: list[str] = []
        seen_gear_fqns: set[str] = set()
        for gname, gfqn in gear_map.items():
            if gfqn in seen_gear_fqns:
                continue
            if gfqn not in extra_gear_set and not _is_gear_fqn_valid_for_class(gfqn, cls_raw, is_tank=is_tank_spec):
                continue
            gd = _load_parsed_dict(gfqn)
            pure_hidden = _is_pure_hidden_passive(gd)
            short = re.sub(r"\s+Package$", "", gname, flags=re.I).strip().lower()
            score = 0
            if gfqn in extra_gear_set:
                score = 1_000_000
            elif gname.lower() in observed_names:
                score = max(1, observed_counts[gname.lower()])
            elif not pure_hidden and short not in baseline_names and short in observed_names:
                score = max(1, observed_counts[short])
            else:
                score = _fqn_match_score(gfqn, allow_baseline_names=False)
            if score > 0:
                seen_gear_fqns.add(gfqn)
                if gfqn in extra_gear_set:
                    matched_other_gear.append(gfqn)
                elif gfqn.startswith("abl.itm.tactical."):
                    matched_tacticals.append((score, gfqn))
                elif gfqn.startswith("abl.itm.legendary."):
                    matched_legendaries.append((score, gfqn))
                else:
                    matched_other_gear.append(gfqn)

        # Enforce physical character slot caps (at most 1 tactical and 2 legendary implants)
        matched_tacticals.sort(key=lambda x: (-x[0], x[1]))
        matched_legendaries.sort(key=lambda x: (-x[0], x[1]))
        final_gear = (
            [f for f in matched_other_gear]
            + [f for _, f in matched_tacticals[:1]]
            + [f for _, f in matched_legendaries[:2]]
        )
        for gfqn in final_gear:
            if gfqn not in observed_gear_fqns:
                selected_fqns.append(gfqn)
                observed_gear_fqns.append(gfqn)
                if gfqn.startswith("abl.itm.legendary."):
                    observed_legendary_fqns.append(gfqn)
        if not any(f.startswith("abl.itm.tactical.") for f in final_gear):
            tac_names: dict[str, str] = {}
            for gname, gfqn in sorted(gear_map.items()):
                if (
                    gfqn.startswith("abl.itm.tactical.")
                    and _is_gear_fqn_valid_for_class(gfqn, cls_raw, is_tank=is_tank_spec)
                    and _load_parsed_dict(gfqn) is not None
                ):
                    tac_names.setdefault(gfqn, gname)
            candidate_tacticals = [{"name": n, "fqns": [f]} for f, n in tac_names.items()]
        candidate_passive_implants = _discover_passive_legendary_candidates(
            gear_map, parsed_dir, cls_raw, is_tank_spec, observed_legendary_fqns
        )

    import contextlib
    import io

    try:
        from src.swtorsim.abilities import Ability
        from src.swtorsim.config_load import called_ability_fqns
        from src.swtorsim.effects import ActiveEffect, EffectCollection
        with contextlib.redirect_stdout(io.StringIO()):
            blueprints = load_complete_loadout(selected_fqns, parsed_dir=str(parsed_dir))
    except Exception:
        return None

    # Hydrate minimal Player & Dummy at `level` matching setup.py :: prepare_simulation 2-pass lifecycle
    base_stats = {
        "Mastery": 0.0,
        "Endurance": 0.0,
        "Power": 0.0,
        "Force Power": 0.0,
        "Tech Power": 0.0,
        "Critical Rating": 0.0,
        "Alacrity Rating": 0.0,
        "Accuracy Rating": 0.0,
        "Armor Penetration": 0.0,
        "Defense Rating": 0.0,
        "Shield Rating": 0.0,
        "Absorb Rating": 0.0,
        "Main_hand_min": 0.0,
        "Main_hand_max": 0.0,
        "Off_hand_min": 0.0,
        "Off_hand_max": 0.0,
    }
    active_abilities_db: dict[str, Any] = {}
    passive_bps_db: dict[str, Any] = {}
    for fqn_k, bp in blueprints.items():
        if getattr(bp, "type", None) == "active" and not str(fqn_k).startswith("tal."):
            try:
                active_abilities_db[fqn_k] = Ability(bp)
            except Exception:
                pass
        else:
            passive_bps_db[fqn_k] = bp

    player = Player(cls_raw, abilities=active_abilities_db, passives=passive_bps_db)
    player.level = level
    player.base_stats = dict(base_stats)
    dummy = Dummy("Dummy", hp=max(1, fight.target_max_hp or 10_000_000), level=level)
    dummy.recalculate_stats()

    # Pass 1: register passive abilities in `player.passive_db` (for `has_ability` conditions) + flat `stat_changes`
    _CLASS_BUFF_TOKENS = (
        "mark_of_power", "force_valor", "unnatural_might", "force_might",
        "coordination", "lucky_shots", "hunters_boon", "fortification",
    )
    called_fqns = called_ability_fqns(blueprints)
    for fqn_k, bp in passive_bps_db.items():
        try:
            p_abl = Ability(bp)
            player.passive_db[fqn_k] = p_abl
            if getattr(p_abl, "name", None):
                player.passive_db[p_abl.name.strip().lower().replace(" ", "_")] = p_abl
        except Exception:
            pass
        bp_fqn_l = str(getattr(bp, "fqn", "") or "").lower()
        if any(tok in bp_fqn_l for tok in _CLASS_BUFF_TOKENS):
            continue
        stat_changes = getattr(bp, "stat_changes", None)
        if stat_changes:
            try:
                player.effects[f"{bp.fqn}:stat_changes"] = ActiveEffect.from_stat_changes(
                    {"name": bp.name, "fqn": bp.fqn, "stat_changes": stat_changes, "tags": list(getattr(bp, "tags", None) or [])}
                )
            except Exception:
                pass

    # Pass 2: attach permanent entry effects on non-called passives
    for fqn_k, bp in passive_bps_db.items():
        if fqn_k in called_fqns:
            continue
        bp_fqn_l = str(getattr(bp, "fqn", "") or "").lower()
        if any(tok in bp_fqn_l for tok in _CLASS_BUFF_TOKENS):
            continue
        for eff in _blueprint_effects(bp):
            if getattr(eff, "entry", False):
                try:
                    ae = ActiveEffect.from_effect(
                        ability=bp, effect=eff, current_time=0.0, expires_at=None,
                        caster=player, target=player, sim=None,
                    )
                    player.effects[f"{getattr(bp, 'fqn', bp.name)}:{getattr(eff, 'number', 1)}"] = ae
                except Exception:
                    pass

    # Apply universal class buffs + hidden permanent companion bonuses
    try:
        apply_class_buffs(player)
    except Exception:
        pass
    player.recalculate_stats()

    # Load canonical raid debuff effects (applied permanently if Operation Debuffs module is active,
    # or dynamically per hit in multi-player Operation logs inside evaluate_hit_modifiers).
    raid_debuff_effects: dict[str, Any] = {}
    try:
        debuff_path = get_training_dummy_armor_debuff_path(env)
        raid_debuff_effects = load_training_dummy_armor_debuffs(debuff_path=debuff_path)
    except Exception:
        raid_debuff_effects = {}

    if "Operation Debuffs" in fight.observed_debuffs or any("Operation Debuffs" in h.tdebuffs for h in fight.hits):
        for k, eff in raid_debuff_effects.items():
            dummy.effects[k] = eff
        dummy.recalculate_stats()

    # Extract per-ability metadata from blueprints: base tick intervals, offhand flags, passive crit mods, damage actions
    base_tick_by_name: dict[str, float] = {}
    offhand_abilities: set[str] = set()
    off_gcd_abilities: set[str] = set()
    alacrity_buffs: set[str] = set()
    passive_crit_dmg_by_name: dict[str, float] = {}
    passive_crit_chance_by_name: dict[str, float] = {}
    crit_chance_buffs: dict[str, float] = {}
    fixed_damage_meta: dict[str, dict[str, Any]] = {}
    heal_fixed_meta: dict[str, dict[str, Any]] = {}
    variable_heal_names: set[str] = set()
    fixed_branches_by_name: dict[str, list[dict[str, Any]]] = defaultdict(list)
    action_data_by_name: dict[str, dict[str, Any]] = {}
    effects_by_name: dict[str, list[tuple[Any, Any]]] = defaultdict(list)
    variable_damage_names: set[str] = set()
    ft_attack_types: list[int] = []

    for bp in blueprints.values():
        bp_name = getattr(bp, "name", "") or ""
        bp_tags = set(getattr(bp, "tags", ()) or ())
        if bp_name and getattr(bp, "type", None) != "passive" and getattr(bp, "triggers_gcd", True) is False:
            off_gcd_abilities.add(bp_name)
        for eff in _blueprint_effects(bp):
            eff_name = getattr(eff, "name", "") or bp_name
            eff_tags = bp_tags | set(getattr(eff, "tags", ()) or ())
            if eff_name and not getattr(eff, "is_hidden", False):
                effects_by_name[eff_name.lower()].append((bp, eff))
            elif eff_name and not getattr(eff, "entry", False):
                effects_by_name[eff_name.lower()].append((bp, eff))
            tick = float(getattr(eff, "tick_interval", 0.0) or 0.0)
            if tick > 0.0:
                if eff_name:
                    base_tick_by_name[eff_name] = tick
                if bp_name and bp_name not in base_tick_by_name:
                    base_tick_by_name[bp_name] = tick

            # Discover pure crit-chance buffs (delta_p >= 0.20 on a branch with no damage/crit-damage mod
            # on that same branch — e.g. Shadowcraft, Recklessness, Laze Target, Berserk, Zen)
            # and temporary Alacrity buffs (positive modify_stat/modify_meta_stat on _ALACRITY_STAT_KEYS with duration > 0).
            eff_cc_max = 0.0
            eff_has_alac_mod = False
            eff_dur = float(getattr(eff, "duration", 0.0) or 0.0)
            for br in getattr(eff, "branches", []) or []:
                br_cc_max = 0.0
                br_has_dmg_mod = False
                for act in getattr(br, "actions", []) or []:
                    at = _action_get(act, "action_type", None)
                    if at == "modify_stat":
                        st = str(_action_get(act, "stat", ""))
                        amt = float(_action_get(act, "amount_min", 0.0) or 0.0)
                        if st in _CRIT_CHANCE_STAT_KEYS:
                            if amt > br_cc_max:
                                br_cc_max = amt
                        elif st in _DMG_OR_CRIT_DMG_STAT_KEYS:
                            br_has_dmg_mod = True
                        if st in _ALACRITY_STAT_KEYS and amt > 0.0:
                            eff_has_alac_mod = True
                    elif at == "modify_meta_stat":
                        ints = _action_get(act, "ints", {}) or {}
                        floats = _action_get(act, "floats", {}) or {}
                        st = str(ints.get("stat", ""))
                        amt = float(floats.get("amount", 0.0) or 0.0)
                        if st in _CRIT_CHANCE_STAT_KEYS:
                            if amt > br_cc_max:
                                br_cc_max = amt
                        elif st in _DMG_OR_CRIT_DMG_STAT_KEYS:
                            br_has_dmg_mod = True
                        if st in _ALACRITY_STAT_KEYS and amt > 0.0:
                            eff_has_alac_mod = True
                if br_cc_max >= 0.20 and not br_has_dmg_mod and br_cc_max > eff_cc_max:
                    eff_cc_max = br_cc_max
            if eff_name and eff_cc_max >= 0.20:
                if eff_name not in crit_chance_buffs or eff_cc_max > crit_chance_buffs[eff_name]:
                    crit_chance_buffs[eff_name] = eff_cc_max
            if eff_name and eff_has_alac_mod and eff_dur > 0.0 and not getattr(eff, "is_hidden", False):
                alacrity_buffs.add(eff_name)

            for br in getattr(eff, "branches", []) or []:
                for act in getattr(br, "actions", []) or []:
                    at_cur = _action_get(act, "action_type", None)
                    if at_cur == "heal":
                        fl_h = _action_get(act, "floats", {}) or {}
                        in_h = _action_get(act, "ints", {}) or {}
                        h_shp_min = float(fl_h.get("standard_health_percent_min", 0.0) or _action_get(act, "standard_health_percent_min", 0.0) or 0.0)
                        h_shp_max = float(fl_h.get("standard_health_percent_max", 0.0) or _action_get(act, "standard_health_percent_max", 0.0) or 0.0)
                        h_coeff = float(fl_h.get("healing_power_coefficient", 0.0) or _action_get(act, "healing_power_coefficient", 0.0) or 0.0)
                        h_sp_type = int(in_h.get("spell_type", 2) or 2)
                        h_atk_type = 4 if h_sp_type == 2 else 3
                        h_ad = {
                            "ability_fqn": getattr(bp, "fqn", ""),
                            "attack_type": h_atk_type,
                            "damage_type": 1,
                            "tags": frozenset(eff_tags),
                            "hand": "main",
                        }
                        try:
                            h_mods = handle_modifiers(player, dummy, h_ad, damage_type=1)
                        except Exception:
                            h_mods = {}
                        h_log_name = eff_name or bp_name
                        for nm_h in (bp_name, eff_name):
                            if not nm_h:
                                continue
                            action_data_by_name.setdefault(nm_h, h_ad)
                            bc_m = float(h_mods.get("bonus_crit_modifier", 0.0))
                            bc_c = float(h_mods.get("bonus_crit_chance", 0.0))
                            if nm_h not in passive_crit_dmg_by_name or bc_m < passive_crit_dmg_by_name[nm_h]:
                                passive_crit_dmg_by_name[nm_h] = bc_m
                            if nm_h not in passive_crit_chance_by_name or bc_c < passive_crit_chance_by_name[nm_h]:
                                passive_crit_chance_by_name[nm_h] = bc_c
                        if h_log_name:
                            is_fixed_h = (h_coeff > 0.0 and h_shp_min > 0.0 and abs(h_shp_max - h_shp_min) < 1e-6)
                            if is_fixed_h:
                                trigs_h = [t.get("trigger") for t in (getattr(br, "triggers", []) or [])]
                                heal_fixed_meta[h_log_name] = {
                                    "coeff": h_coeff,
                                    "shp": h_shp_min,
                                    "mit": 1.0,
                                    "total_mult": float(h_mods.get("total_multiplier", 1.0)),
                                    "bonus_crit_modifier": float(h_mods.get("bonus_crit_modifier", 0.0)),
                                    "is_tick": "on_tick" in trigs_h,
                                }
                            else:
                                variable_heal_names.add(h_log_name)
                        continue
                    if at_cur != "damage":
                        continue
                    hand = _action_get(act, "hand", "main") or "main"
                    if hand == "off":
                        if bp_name:
                            offhand_abilities.add(bp_name)
                        if eff_name:
                            offhand_abilities.add(eff_name)
                        continue
                    attack_type = _action_get(act, "attack_type", 1)
                    damage_type = _action_get(act, "damage_type", None)
                    if damage_type is None:
                        damage_type = 2 if attack_type in (1, 2) else 1
                    action_data = {
                        "ability_fqn": getattr(bp, "fqn", ""),
                        "attack_type": attack_type,
                        "damage_type": damage_type,
                        "tags": frozenset(eff_tags),
                        "hand": "main",
                    }
                    try:
                        mods = handle_modifiers(player, dummy, action_data, damage_type=damage_type)
                        mit = handle_mitigation(player, dummy, 1.0, damage_type, mods)
                    except Exception:
                        continue

                    # Log lines report effect name (e.g. "Crushed (Eradicate)") rather than parent bp name ("Eradicate")
                    log_name = eff_name or bp_name
                    for nm in {bp_name, eff_name}:
                        if not nm:
                            continue
                        # Keep the lowest passive crit_mod if multiple branches exist
                        bc_mod = float(mods.get("bonus_crit_modifier", 0.0))
                        bc_cc = float(mods.get("bonus_crit_chance", 0.0))
                        if nm not in passive_crit_dmg_by_name or bc_mod < passive_crit_dmg_by_name[nm]:
                            passive_crit_dmg_by_name[nm] = bc_mod
                        if nm not in passive_crit_chance_by_name or bc_cc < passive_crit_chance_by_name[nm]:
                            passive_crit_chance_by_name[nm] = bc_cc

                    shp_min = float(_action_get(act, "shp_min", 0.0) or 0.0)
                    shp_max = float(_action_get(act, "shp_max", 0.0) or 0.0)
                    coeff = float(_action_get(act, "coeff", 0.0) or 0.0)
                    if attack_type in (3, 4) and coeff > 0.0:
                        ft_attack_types.append(attack_type)
                    if log_name:
                        action_data_by_name.setdefault(log_name, action_data)
                    for nm_ad in (bp_name, eff_name):
                        if nm_ad:
                            action_data_by_name.setdefault(nm_ad, action_data)
                    if log_name:
                        is_fixed_ft = (
                            attack_type in (3, 4)
                            and coeff > 0.0
                            and shp_min > 0.0
                            and abs(shp_max - shp_min) < 1e-6
                        )
                        if is_fixed_ft:
                            trigs = [t.get("trigger") for t in (getattr(br, "triggers", []) or [])]
                            is_tick_br = "on_tick" in trigs
                            sc_meta = getattr(eff, "stack_charge", None) or {}
                            scales_stacks = bool(sc_meta.get("scales_with_stack_charge", False)) if isinstance(sc_meta, dict) else False
                            fixed_branches_by_name[log_name].append({
                                "bp": bp,
                                "eff": eff,
                                "branch": br,
                                "action_data": action_data,
                                "coeff": coeff,
                                "shp": shp_min,
                                "is_tick": is_tick_br,
                                "scales_with_stacks": scales_stacks,
                            })
                            cand_meta = {
                                "coeff": coeff,
                                "shp": shp_min,
                                "mit": mit,
                                "damage_type": damage_type,
                                "bonus_armor_pen": float(mods.get("bonus_armor_pen", 0.0)),
                                "total_mult": float(mods.get("total_multiplier", 1.0)),
                                "is_tick": is_tick_br,
                                "branch_key": (round(coeff, 5), round(shp_min, 5)),
                            }
                            existing = fixed_damage_meta.get(log_name)
                            if existing is None:
                                cand_meta["branch_keys"] = {cand_meta["branch_key"]}
                                cand_meta["branches"] = [(coeff, shp_min, is_tick_br)]
                                fixed_damage_meta[log_name] = cand_meta
                            else:
                                existing.setdefault("branch_keys", {existing["branch_key"]}).add(cand_meta["branch_key"])
                                existing.setdefault("branches", [(existing["coeff"], existing["shp"], existing.get("is_tick", False))])
                                if not any(abs(c - coeff) < 1e-5 and abs(s - shp_min) < 1e-5 for c, s, _ in existing["branches"]):
                                    existing["branches"].append((coeff, shp_min, is_tick_br))
                                # Prefer `on_tick` branch over `on_apply` for periodic DoT log names
                                # (the vast majority of ticks logged under `log_name` are DoT ticks).
                                if is_tick_br and not existing.get("is_tick", False):
                                    cand_meta["branch_keys"] = existing["branch_keys"]
                                    cand_meta["branches"] = existing["branches"]
                                    fixed_damage_meta[log_name] = cand_meta
                        else:
                            variable_damage_names.add(log_name)

    for vname in variable_damage_names:
        fixed_damage_meta.pop(vname, None)
        fixed_branches_by_name.pop(vname, None)
    for vhname in variable_heal_names:
        heal_fixed_meta.pop(vhname, None)

    mult_key = (
        "F_Bonus_Damage_Multiplier"
        if ft_attack_types.count(3) > ft_attack_types.count(4)
        else "T_Bonus_Damage_Multiplier"
    )

    passive_instant_alac = 0.0
    try:
        passive_instant_alac = float(player.instant_reduction_bonus())
    except Exception:
        pass

    # Discover all conditional marker tags (apply_conditional_meta_stat_mod) across loaded blueprints
    # so marker debuffs/buffs like Deathmark or Befall never silently merge ON and OFF in _buff_sig
    # even if their effect itself has no direct modify_stat / modify_meta_stat action.
    conditional_tags: set[str] = set()
    for bp in blueprints.values():
        for eff in _blueprint_effects(bp):
            for br in getattr(eff, "branches", []) or []:
                for act in getattr(br, "actions", []) or []:
                    if _action_get(act, "action_type", None) == "apply_conditional_meta_stat_mod":
                        ints = _action_get(act, "ints", {}) or {}
                        strs = _action_get(act, "strings", {}) or {}
                        ctag = strs.get("conditional_tag") or ints.get("conditional_tag")
                        if isinstance(ctag, str) and ctag:
                            conditional_tags.add(ctag)
    conditional_effect_names: set[str] = set()
    for ename_l, cands in effects_by_name.items():
        for bp, eff in cands:
            etags = set(getattr(bp, "tags", ()) or ()) | set(getattr(eff, "tags", ()) or ())
            if conditional_tags and (etags & conditional_tags):
                conditional_effect_names.add(ename_l)
                break
            has_custom = any(
                _action_get(act, "action_type", None) == "custom"
                for br in (getattr(eff, "branches", []) or [])
                for act in (getattr(br, "actions", []) or [])
            )
            if has_custom:
                conditional_effect_names.add(ename_l)
                break

    # Discover engine cast-lifecycle buff-consumption rules from blueprints (docs/engine_mechanics.md §6.2.10):
    #   1) `activation_type_by_name`: "instant" / "cast" / "channel" per ability/effect log name.
    #   2) `periodic_only_names`: names whose damage actions run exclusively on `on_tick`.
    #   3) `post_activate_strip_buffs`: buffs whose `on_ability_(post_)activate` branch removes/decrements
    #      the buff WITHOUT calling a sibling effect and WITHOUT modifying cast time (stat 62).
    #   4) `post_activate_called_siblings`: hidden stat-modifying sibling effects called at `on_ability_post_activate`
    #      (e.g. Energize Branch 3 -> Energize_3 +50% Shock crit dmg when Recklessness is active).
    activation_type_by_name: dict[str, str] = {}
    has_direct_dmg_names: set[str] = set()
    has_tick_dmg_names: set[str] = set()
    post_activate_strip_buffs: set[str] = set()
    post_activate_called_siblings: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for bp in blueprints.values():
        bp_name = getattr(bp, "name", "") or ""
        act_obj = getattr(bp, "activation", None)
        if isinstance(act_obj, dict):
            act_t_str = str(act_obj.get("type") or "instant").lower()
        else:
            act_t_str = str(getattr(act_obj, "type", None) or "instant").lower()
        if bp_name and getattr(bp, "type", None) == "active":
            activation_type_by_name[bp_name] = act_t_str
        eff_by_num = {getattr(e, "number", idx_e + 1): e for idx_e, e in enumerate(_blueprint_effects(bp))}
        for eff in _blueprint_effects(bp):
            eff_name = getattr(eff, "name", "") or bp_name
            if eff_name and getattr(bp, "type", None) == "active":
                activation_type_by_name.setdefault(eff_name, act_t_str)
            eff_modifies_cast_time = False
            for br in getattr(eff, "branches", []) or []:
                trigs = getattr(br, "triggers", []) or []
                trig_names = [
                    (t.get("trigger") if isinstance(t, dict) else getattr(t, "trigger", None))
                    for t in trigs
                ]
                acts = getattr(br, "actions", []) or []
                for act in acts:
                    at = _action_get(act, "action_type", None)
                    if at == "damage":
                        if "on_tick" in trig_names:
                            if eff_name:
                                has_tick_dmg_names.add(eff_name)
                        else:
                            if eff_name:
                                has_direct_dmg_names.add(eff_name)
                            if bp_name:
                                has_direct_dmg_names.add(bp_name)
                    elif at in ("modify_stat", "modify_meta_stat"):
                        st_s = str(
                            _action_get(act, "stat", "")
                            or (_action_get(act, "ints", {}) or {}).get("stat", "")
                        )
                        if st_s in ("62", "STAT_abl_time_casting"):
                            eff_modifies_cast_time = True

            # Inspect `on_ability_(post_)activate` branches on visible buffs
            if eff_name and not (getattr(eff, "entry", False) and getattr(eff, "is_hidden", False)):
                pa_removes = False
                pa_calls_sibling = False
                on_dmg_removes = False
                for br in getattr(eff, "branches", []) or []:
                    trigs = getattr(br, "triggers", []) or []
                    trig_names = [
                        (t.get("trigger") if isinstance(t, dict) else getattr(t, "trigger", None))
                        for t in trigs
                    ]
                    acts = getattr(br, "actions", []) or []
                    br_removes = False
                    called_nums: list[int] = []
                    for act in acts:
                        at = _action_get(act, "action_type", None)
                        if at == "remove_effect":
                            br_removes = True
                        elif at == "modify_stack_charge":
                            fl = _action_get(act, "floats", {}) or {}
                            in_d = _action_get(act, "ints", {}) or {}
                            amt_sc = float(fl.get("amount", 0.0) or in_d.get("amount", 0.0) or _action_get(act, "amount", 0.0) or 0.0)
                            if amt_sc < 0.0:
                                br_removes = True
                        elif at in ("call_effect", "apply_effect"):
                            c_num = _action_get(act, "effect", None)
                            if isinstance(c_num, int):
                                called_nums.append(c_num)
                    if "on_damage_dealt" in trig_names or "on_damage_taken" in trig_names:
                        if br_removes:
                            on_dmg_removes = True
                    if "on_ability_post_activate" in trig_names or "on_ability_activate" in trig_names:
                        if br_removes:
                            pa_removes = True
                        if called_nums:
                            pa_calls_sibling = True
                            # Collect trigger ability filters (`ability_spec` or `tags`) for hidden stat-mod siblings
                            ab_specs: set[str] = set()
                            tr_tags: set[str] = set()
                            for t in trigs:
                                t_ints = (t.get("ints") if isinstance(t, dict) else getattr(t, "ints", None)) or {}
                                spec_v = t_ints.get("ability_spec")
                                if isinstance(spec_v, str) and spec_v.startswith("abl."):
                                    ab_specs.add(spec_v)
                                t_tgs = (t.get("tags") if isinstance(t, dict) else getattr(t, "tags", None)) or ()
                                tr_tags.update(x for x in t_tgs if isinstance(x, str))
                            for c_num in called_nums:
                                sib_eff = eff_by_num.get(c_num)
                                if sib_eff is not None and getattr(sib_eff, "is_hidden", False):
                                    has_sm = any(
                                        _action_get(a_s, "action_type", None) in (
                                            "modify_stat", "modify_meta_stat",
                                            "apply_conditional_stat_mod", "apply_conditional_meta_stat_mod",
                                        )
                                        for br_s in (getattr(sib_eff, "branches", []) or [])
                                        for a_s in (getattr(br_s, "actions", []) or [])
                                    )
                                    if has_sm:
                                        post_activate_called_siblings[eff_name.lower()].append({
                                            "bp": bp,
                                            "sib_eff": sib_eff,
                                            "conditions": getattr(br, "conditions", None),
                                            "ability_specs": frozenset(ab_specs),
                                            "trigger_tags": frozenset(tr_tags),
                                        })
                if pa_removes and not on_dmg_removes and not pa_calls_sibling and not eff_modifies_cast_time:
                    post_activate_strip_buffs.add(eff_name.lower())

    periodic_only_names = frozenset(
        k for k, v in fixed_damage_meta.items() if v.get("is_tick")
    ) | frozenset(has_tick_dmg_names - has_direct_dmg_names)

    # Index every loaded (bp.fqn, eff.number) -> (bp, eff) and disambiguate same-name colliding
    # visible effects (e.g. Flame Dissipation eff 2 stacker vs eff 3 +10% elemental damage buff).
    by_fqn_eff: dict[tuple[str, int], tuple[Any, Any]] = {}
    for bp in list(player.ability_db.values()) + list(player.passive_db.values()):
        bp_fqn_k = str(getattr(bp, "fqn", "") or "")
        for eff in _blueprint_effects(bp):
            e_num = getattr(eff, "number", None)
            if bp_fqn_k and isinstance(e_num, int):
                by_fqn_eff[(bp_fqn_k, e_num)] = (bp, eff)

    same_name_id_map: dict[tuple[str, str], tuple[Any, Any]] = {}
    same_name_colliding_names: set[str] = set()
    if fight.buff_events:
        # Collect per-(name_lower, effect_id) log signatures
        ids_by_name: dict[str, set[str]] = defaultdict(set)
        id_has_stacks: dict[tuple[str, str], bool] = defaultdict(bool)
        # Detect simultaneous RemoveEffect(id_A) + ApplyEffect(id_B) for the same name (<= 0.05s)
        rem_times_by_name: dict[str, list[tuple[float, str]]] = defaultdict(list)
        app_times_by_name: dict[str, list[tuple[float, str]]] = defaultdict(list)
        for ev_t, ev_k, ev_nm, ev_eid, ev_ch in fight.buff_events:
            if not ev_eid:
                continue
            nm_l = ev_nm.lower()
            ids_by_name[nm_l].add(ev_eid)
            if ev_k == "ModifyCharges" or ev_ch > 1:
                id_has_stacks[(nm_l, ev_eid)] = True
            if ev_k == "RemoveEffect":
                rem_times_by_name[nm_l].append((ev_t, ev_eid))
            elif ev_k == "ApplyEffect":
                app_times_by_name[nm_l].append((ev_t, ev_eid))

        for nm_l, obs_ids in ids_by_name.items():
            if len(obs_ids) < 2:
                continue
            vis_cands = [
                (bp_c, eff_c) for (bp_c, eff_c) in effects_by_name.get(nm_l, ())
                if not getattr(eff_c, "entry", False) and not getattr(eff_c, "is_hidden", False)
            ]
            # Deduplicate by (bp.fqn, eff.number)
            seen_ce: set[tuple[str, int]] = set()
            uniq_cands: list[tuple[Any, Any]] = []
            for bp_c, eff_c in vis_cands:
                ck = (str(getattr(bp_c, "fqn", "")), int(getattr(eff_c, "number", 0)))
                if ck not in seen_ce:
                    seen_ce.add(ck)
                    uniq_cands.append((bp_c, eff_c))
            if len(uniq_cands) < 2:
                continue

            # Rule 1: Blueprint `call_effect(B) + remove_effect(A)` transition on same-name effects
            assigned: dict[str, tuple[Any, Any]] = {}
            by_bp_num = {(str(getattr(b, "fqn", "")), int(getattr(e, "number", 0))): (b, e) for b, e in uniq_cands}
            # Find observed (id_A -> id_B) simultaneous remove+apply pairs
            obs_transitions: Counter = Counter()
            for rt, r_id in rem_times_by_name.get(nm_l, ()):
                for at, a_id in app_times_by_name.get(nm_l, ()):
                    if a_id != r_id and abs(at - rt) <= 0.05:
                        obs_transitions[(r_id, a_id)] += 1
            if obs_transitions:
                best_pair, _ = obs_transitions.most_common(1)[0]
                src_id, dst_id = best_pair
                for bp_c, eff_c in uniq_cands:
                    fqn_c = str(getattr(bp_c, "fqn", ""))
                    for br_c in getattr(eff_c, "branches", []) or []:
                        acts_c = getattr(br_c, "actions", []) or []
                        has_rem = any(_action_get(a, "action_type", None) == "remove_effect" for a in acts_c)
                        if not has_rem:
                            continue
                        for a in acts_c:
                            if _action_get(a, "action_type", None) in ("call_effect", "apply_effect"):
                                c_num = _action_get(a, "effect", None)
                                if isinstance(c_num, int) and (fqn_c, c_num) in by_bp_num:
                                    assigned[src_id] = (bp_c, eff_c)
                                    assigned[dst_id] = by_bp_num[(fqn_c, c_num)]
                                    break

            # Rule 2: Stacking vs non-stacking structural match for any remaining IDs
            def _eff_is_stacking(eff_obj: Any) -> bool:
                if getattr(eff_obj, "stack_charge", None):
                    return True
                for br_o in getattr(eff_obj, "branches", []) or []:
                    for tr_o in getattr(br_o, "triggers", []) or []:
                        tn = tr_o.get("trigger") if isinstance(tr_o, dict) else getattr(tr_o, "trigger", None)
                        if tn in ("on_stack_charge_increased", "on_stack_charge_decreased"):
                            return True
                return False

            stack_cands = [(b, e) for b, e in uniq_cands if _eff_is_stacking(e)]
            nonstack_cands = [(b, e) for b, e in uniq_cands if not _eff_is_stacking(e)]
            for eid in obs_ids:
                if eid in assigned:
                    continue
                if id_has_stacks.get((nm_l, eid), False) and len(stack_cands) == 1:
                    assigned[eid] = stack_cands[0]
                elif not id_has_stacks.get((nm_l, eid), False) and len(nonstack_cands) == 1:
                    assigned[eid] = nonstack_cands[0]

            if len(assigned) >= 2:
                same_name_colliding_names.add(nm_l)
                for eid, pair_be in assigned.items():
                    same_name_id_map[(nm_l, eid)] = pair_be

    return {
        "bonus_damage_multiplier": float(player.stats.get(mult_key, 1.0) or 1.0),
        "discipline": fight.discipline,
        "discipline_file": str(disc_path.relative_to(REPO_ROOT)),
        "passive_alacrity": float(player.stats.get("Alacrity", 0.0)) + passive_instant_alac,
        "base_tick_by_name": base_tick_by_name,
        "offhand_abilities": offhand_abilities,
        "off_gcd_abilities": off_gcd_abilities,
        "alacrity_buffs": alacrity_buffs,
        "passive_crit_dmg_by_name": passive_crit_dmg_by_name,
        "passive_crit_chance_by_name": passive_crit_chance_by_name,
        "crit_chance_buffs": crit_chance_buffs,
        "conditional_effect_names": frozenset(conditional_effect_names),
        "fixed_damage_meta": fixed_damage_meta,
        "heal_fixed_meta": heal_fixed_meta,
        "chosen_tree_count": len(chosen_tree_fqns),
        "observed_tree_choices": list(observed_tree_choices),
        "unresolved_tree_tiers": unresolved_tree_tiers,
        "observed_gear_count": len(observed_gear_fqns),
        "observed_gear_fqns": list(observed_gear_fqns),
        "observed_legendary_fqns": list(observed_legendary_fqns),
        "candidate_passive_implants": list(candidate_passive_implants),
        "candidate_tacticals": candidate_tacticals,
        "_mult_key": mult_key,
        "_parsed_dir": str(parsed_dir),
        "_tree_bp_cache": {},
        "_player": player,
        "_dummy": dummy,
        "_base_player_effects": player.effects.copy(),
        "_base_player_effect_names": frozenset(
            str(getattr(ae, "name", "") or "").lower()
            for ae in player.effects.values()
            if getattr(ae, "name", None)
        ),
        "_base_dummy_effects": dummy.effects.copy(),
        "_raid_debuff_effects": raid_debuff_effects,
        "_fixed_branches_by_name": dict(fixed_branches_by_name),
        "_effects_by_name": dict(effects_by_name),
        "_by_fqn_eff": by_fqn_eff,
        "_same_name_id_map": same_name_id_map,
        "_same_name_colliding_names": frozenset(same_name_colliding_names),
        "_action_data_by_name": action_data_by_name,
        "_activation_type_by_name": activation_type_by_name,
        "_periodic_only_names": periodic_only_names,
        "_post_activate_strip_buffs": frozenset(post_activate_strip_buffs),
        "_post_activate_called_siblings": dict(post_activate_called_siblings),
        "_hit_mod_cache": {},
    }


def _synthesize_hidden_and_transition_effects(fight: ParsedFight, eng: dict[str, Any]) -> None:
    """Synthesizes active [t, t + duration] windows for unlogged hidden timed stat-mod effects
    and name-only Parsely transitions directly from SwtorSim's loaded GOM blueprints."""
    player = eng.get("_player")
    if player is None or (not fight.hits and not fight.heals):
        return

    stat_mod_ats = frozenset({
        "modify_stat", "modify_meta_stat",
        "apply_conditional_stat_mod", "apply_conditional_meta_stat_mod",
    })
    all_bps = list(getattr(player, "ability_db", {}).values()) + list(getattr(player, "passive_db", {}).values())
    fqn_to_ab_name: dict[str, str] = {}
    for bp in all_bps:
        fqn_s = str(getattr(bp, "fqn", "") or "")
        nm_s = str(getattr(bp, "name", "") or "")
        if fqn_s and nm_s:
            fqn_to_ab_name[fqn_s] = nm_s

    casts_by_name: dict[str, list[float]] = defaultdict(list)
    for t_c, ab_c in fight.ability_casts:
        casts_by_name[ab_c.lower()].append(t_c)

    app_by_name: dict[str, list[float]] = defaultdict(list)
    rem_by_name: dict[str, list[float]] = defaultdict(list)
    for t_e, ev_k, ev_nm, _, _ in fight.buff_events:
        if ev_k == "ApplyEffect":
            app_by_name[ev_nm.lower()].append(t_e)
        elif ev_k == "RemoveEffect":
            rem_by_name[ev_nm.lower()].append(t_e)

    # Collect active intervals: (bp.fqn, eff.number) -> list[(t_start, t_end)]
    windows: dict[tuple[str, int], list[tuple[float, float]]] = defaultdict(list)
    seen_bps: set[str] = set()
    for bp in all_bps:
        bp_fqn = str(getattr(bp, "fqn", "") or "")
        if not bp_fqn or bp_fqn in seen_bps:
            continue
        seen_bps.add(bp_fqn)
        bp_name = str(getattr(bp, "name", "") or "")
        effs = _blueprint_effects(bp)
        for eff in effs:
            if not getattr(eff, "is_hidden", False) or getattr(eff, "entry", False):
                continue
            dur = float(getattr(eff, "duration", 0.0) or 0.0)
            if dur <= 0.0:
                continue
            has_sm = any(
                _action_get(a, "action_type", None) in stat_mod_ats
                for br in (getattr(eff, "branches", []) or [])
                for a in (getattr(br, "actions", []) or [])
            )
            if not has_sm:
                continue
            e_num = int(getattr(eff, "number", 0))
            key = (bp_fqn, e_num)

            # Inspect every caller branch in this blueprint that applies/calls `eff`
            for ce in effs:
                ce_entry = bool(getattr(ce, "entry", False))
                ce_hidden = bool(getattr(ce, "is_hidden", False))
                ce_name_l = str(getattr(ce, "name", "") or "").lower()
                for br in getattr(ce, "branches", []) or []:
                    calls_e = any(
                        _action_get(a, "action_type", None) in ("apply_effect", "call_effect")
                        and _action_get(a, "effect", None) == e_num
                        for a in (getattr(br, "actions", []) or [])
                    )
                    if not calls_e:
                        continue
                    # Abstain when the caller branch has conditions we cannot deterministically verify
                    if getattr(br, "conditions", None):
                        continue
                    trigs = getattr(br, "triggers", []) or []
                    trig_names = [
                        (t.get("trigger") if isinstance(t, dict) else getattr(t, "trigger", None))
                        for t in trigs
                    ]
                    if ce_entry and getattr(bp, "type", None) in ("active", "ability") and bp_name and (
                        not trig_names or "on_apply" in trig_names
                    ):
                        for tc in casts_by_name.get(bp_name.lower(), ()):
                            windows[key].append((tc, tc + dur))
                    if "on_ability_activate" in trig_names or "on_ability_post_activate" in trig_names:
                        for tr in trigs:
                            t_ints = (tr.get("ints") if isinstance(tr, dict) else getattr(tr, "ints", None)) or {}
                            spec_v = t_ints.get("ability_spec")
                            if isinstance(spec_v, str) and spec_v in fqn_to_ab_name:
                                for tc in casts_by_name.get(fqn_to_ab_name[spec_v].lower(), ()):
                                    windows[key].append((tc, tc + dur))
                    if not ce_entry and not ce_hidden and ce_name_l:
                        if "on_apply" in trig_names or "on_effect_received" in trig_names:
                            for te in app_by_name.get(ce_name_l, ()):
                                windows[key].append((te, te + dur))
                        if "on_remove" in trig_names or "on_pre_remove" in trig_names:
                            for te in rem_by_name.get(ce_name_l, ()):
                                windows[key].append((te, te + dur))

    # Name-only (Parsely HTML) fallback for same-name colliding visible transitions
    # (e.g. Flame Dissipation eff 2 stacker -> eff 3 +10% elemental damage for 20s when removed at max stacks).
    if fight.source_format != "raw_txt" and fight.buff_events:
        last_stacks: dict[str, int] = {}
        rem_after_stacks: dict[str, list[float]] = defaultdict(list)
        for t_e, ev_k, ev_nm, ev_eid, ev_ch in fight.buff_events:
            if ev_eid:
                continue
            nm_l = ev_nm.lower()
            if ev_k in ("ApplyEffect", "ModifyCharges"):
                last_stacks[nm_l] = max(last_stacks.get(nm_l, 0), ev_ch)
            elif ev_k == "RemoveEffect":
                if last_stacks.get(nm_l, 0) >= 2:
                    rem_after_stacks[nm_l].append(t_e)
                last_stacks[nm_l] = 0
        seen_tr_bps: set[str] = set()
        for bp in all_bps:
            bp_fqn = str(getattr(bp, "fqn", "") or "")
            if not bp_fqn or bp_fqn in seen_tr_bps:
                continue
            seen_tr_bps.add(bp_fqn)
            effs = _blueprint_effects(bp)
            eff_by_n = {int(getattr(e, "number", 0)): e for e in effs}
            for eff in effs:
                if getattr(eff, "entry", False) or getattr(eff, "is_hidden", False):
                    continue
                nm_l = str(getattr(eff, "name", "") or "").lower()
                if not nm_l or nm_l not in rem_after_stacks:
                    continue
                for br in getattr(eff, "branches", []) or []:
                    acts = getattr(br, "actions", []) or []
                    if not any(_action_get(a, "action_type", None) == "remove_effect" for a in acts):
                        continue
                    for a in acts:
                        if _action_get(a, "action_type", None) in ("call_effect", "apply_effect"):
                            c_num = _action_get(a, "effect", None)
                            dst = eff_by_n.get(c_num) if isinstance(c_num, int) else None
                            if dst is not None and str(getattr(dst, "name", "") or "").lower() == nm_l:
                                dst_dur = float(getattr(dst, "duration", 0.0) or 0.0)
                                if dst_dur > 0.0:
                                    for tr_t in rem_after_stacks[nm_l]:
                                        windows[(bp_fqn, int(c_num))].append((tr_t, tr_t + dst_dur))

    if not windows:
        return

    # Merge overlapping intervals per synthetic effect for fast lookup
    merged_windows: dict[tuple[str, int], list[tuple[float, float]]] = {}
    for k, ivs in windows.items():
        if not ivs:
            continue
        ivs_sorted = sorted(ivs)
        m_ivs: list[tuple[float, float]] = [ivs_sorted[0]]
        for s_t, e_t in ivs_sorted[1:]:
            if s_t <= m_ivs[-1][1]:
                m_ivs[-1] = (m_ivs[-1][0], max(m_ivs[-1][1], e_t))
            else:
                m_ivs.append((s_t, e_t))
        merged_windows[k] = m_ivs

    for hit_list in (fight.hits, fight.heals):
        for h in hit_list:
            active_syn: set[tuple[str, int]] = set(h.synthetic_effects)
            for k, ivs in merged_windows.items():
                for s_t, e_t in ivs:
                    if s_t <= h.t <= e_t:
                        active_syn.add(k)
                        break
            if active_syn:
                h.synthetic_effects = frozenset(active_syn)


_TREE_CLASS_BUFF_TOKENS: tuple[str, ...] = (
    "mark_of_power", "force_valor", "unnatural_might", "force_might",
    "coordination", "lucky_shots", "hunters_boon", "fortification",
)


def _load_tree_choice_passive_effects(eng: dict[str, Any], fqns: list[str]) -> dict[str, Any]:
    """Loads passive ActiveEffects and passive Alacrity delta for a candidate skill-tree choice."""
    key = tuple(fqns)
    cache = eng.setdefault("_tree_bp_cache", {})
    if key in cache:
        return cache[key]

    empty = {"effects": {}, "delta_alac": 0.0}
    parsed_dir = eng.get("_parsed_dir")
    player = eng.get("_player")
    if not parsed_dir or player is None:
        cache[key] = empty
        return empty

    import contextlib
    import io

    try:
        from src.swtorsim.config_load import load_complete_loadout
        from src.swtorsim.effects import ActiveEffect
        with contextlib.redirect_stdout(io.StringIO()):
            bps = load_complete_loadout(list(fqns), parsed_dir=parsed_dir)
    except Exception:
        cache[key] = empty
        return empty

    eff_dict: dict[str, Any] = {}
    for bp in bps.values():
        if getattr(bp, "type", None) != "passive":
            continue
        bp_fqn_l = str(getattr(bp, "fqn", "") or "").lower()
        if any(tok in bp_fqn_l for tok in _TREE_CLASS_BUFF_TOKENS):
            continue
        stat_changes = getattr(bp, "stat_changes", None)
        if stat_changes:
            try:
                eff_dict[f"__cand_tree:{bp.fqn}:stat_changes"] = ActiveEffect.from_stat_changes(
                    {"name": bp.name, "fqn": bp.fqn, "stat_changes": stat_changes}
                )
            except Exception:
                pass
        for eff in _blueprint_effects(bp):
            if getattr(eff, "entry", False):
                try:
                    ae = ActiveEffect.from_effect(
                        ability=bp, effect=eff, current_time=0.0, expires_at=None,
                        caster=player, target=player, sim=None,
                    )
                    eff_dict[f"__cand_tree:{getattr(bp, 'fqn', bp.name)}:{getattr(eff, 'number', 1)}"] = ae
                except Exception:
                    pass

    delta_alac = 0.0
    if eff_dict:
        from src.swtorsim.effects import EffectCollection
        base_p = eng.get("_base_player_effects", {})
        try:
            player.effects = EffectCollection(base_p.copy() if hasattr(base_p, "copy") else dict(base_p))
            player.recalculate_stats()
            alac_before = float(player.stats.get("Alacrity", 0.0)) + float(player.instant_reduction_bonus())
            player.effects.update(eff_dict)
            player.recalculate_stats()
            alac_after = float(player.stats.get("Alacrity", 0.0)) + float(player.instant_reduction_bonus())
            delta_alac = max(0.0, alac_after - alac_before)
        except Exception:
            delta_alac = 0.0
        finally:
            player.effects = EffectCollection(base_p.copy() if hasattr(base_p, "copy") else dict(base_p))
            try:
                player.recalculate_stats()
            except Exception:
                pass

    out = {"effects": eff_dict, "delta_alac": delta_alac}
    cache[key] = out
    return out


def _eval_with_choice_effects(eng: dict[str, Any], eff_dict: dict[str, Any], fn):
    """Temporarily activates `eff_dict` on `eng` base player effects, runs `fn()`, and restores cleanly."""
    if not eff_dict:
        return fn()
    from src.swtorsim.effects import EffectCollection
    orig_base = eng["_base_player_effects"]
    orig_cache = eng.get("_hit_mod_cache", {})
    player = eng["_player"]
    try:
        merged = EffectCollection(orig_base.copy() if hasattr(orig_base, "copy") else dict(orig_base))
        merged.update(eff_dict)
        eng["_base_player_effects"] = merged
        eng["_hit_mod_cache"] = {}
        player.effects = merged.copy()
        player.recalculate_stats()
        return fn()
    finally:
        eng["_base_player_effects"] = orig_base
        eng["_hit_mod_cache"] = orig_cache
        player.effects = EffectCollection(orig_base.copy() if hasattr(orig_base, "copy") else dict(orig_base))
        try:
            player.recalculate_stats()
        except Exception:
            pass


def _infer_invisible_tree_choices(
    fight: ParsedFight,
    eng: dict[str, Any],
    cn_pairs: list[dict[str, Any]],
    crit_method: str,
    alacrity_info: dict[str, Any],
    force_bonus_damage: Optional[float],
    bonus_damage_method: str,
    curves: dict[str, Any],
    stat_budget: dict[str, Any],
    acc_for_sum: Optional[float],
    other_tert: float,
    comp_surge: float,
    unconstrained_max_tert: float,
    is_tank: bool,
    passive_alacrity_override: float,
    crit_rating_est: Optional[float],
    stage2: dict[str, Any],
    mastery_unbuffed: Optional[float],
    power_est: Optional[float],
    c0_base: Optional[float] = None,
    bonus_crit_chance_total: float = 0.0,
) -> list[dict[str, Any]]:
    """Infers purely passive unresolved skill-tree choices via strictly ordered residual channels."""
    unresolved = eng.get("unresolved_tree_tiers") or []
    if not unresolved:
        return []

    inferred: list[dict[str, Any]] = []
    resolved_tiers: set[str] = set()
    level = curves["level"]
    crit_div, crit_cap = curves["crit"]
    alac_div, alac_cap = curves["alacrity"]

    # ------------------------------------------------------------------
    # Channel A: Crit-Damage Residuals (C0 spread collapse or overflow resolution)
    # ------------------------------------------------------------------
    if cn_pairs:
        def _score_cn_pairs() -> tuple[list[float], list[float]]:
            bcs: list[float] = []
            adjs: list[float] = []
            for p in cn_pairs:
                hm = evaluate_hit_modifiers(eng, p["ability"], p["sub30"], p["pbuffs"], p["tdebuffs"])
                bc = hm["bonus_crit_modifier"] if hm is not None else 0.0
                bcs.append(bc)
                adjs.append(p["ratio"] - bc)
            return bcs, adjs

        base_bcs, base_adjs = _score_cn_pairs()
        base_spread = max(base_adjs) - min(base_adjs)
        is_overflow = (crit_method == "c0_overflow_passive_surge_suspected")

        if is_overflow or base_spread >= 0.04:
            for tier_info in unresolved:
                tid = tier_info["tier"]
                if tid in resolved_tiers:
                    continue
                scored: list[dict[str, Any]] = []
                for ch in tier_info["choices"]:
                    cdata = _load_tree_choice_passive_effects(eng, ch["fqns"])
                    if not cdata["effects"]:
                        scored.append({"choice": ch, "changed": False, "spread": base_spread, "overflow_ok": False})
                        continue
                    c_bcs, c_adjs = _eval_with_choice_effects(eng, cdata["effects"], _score_cn_pairs)
                    changed = any(abs(a - b) > 1e-5 for a, b in zip(c_bcs, base_bcs))
                    spread = max(c_adjs) - min(c_adjs)
                    med_adj = statistics.median(c_adjs)
                    rem = (med_adj - 1.0) - 0.50 - comp_surge
                    ov_ok = False
                    if is_overflow and changed and spread <= 0.015 and 0.0 < rem < crit_cap:
                        r_cand = inv_dr(rem, crit_cap, crit_div, level)
                        if math.isfinite(r_cand) and (r_cand + other_tert) <= unconstrained_max_tert:
                            ov_ok = True
                    scored.append({
                        "choice": ch,
                        "changed": changed,
                        "spread": spread,
                        "overflow_ok": ov_ok,
                    })

                if not any(s["changed"] for s in scored):
                    continue

                # Case A1: Cross-ability C0 spread collapse (unique winner)
                winners_a1 = [
                    s for s in scored
                    if s["changed"] and base_spread >= 0.04 and s["spread"] < 0.015 and s["spread"] <= base_spread - 0.03
                ]
                if len(winners_a1) == 1:
                    w = winners_a1[0]
                    others_ok = all(s["spread"] >= 0.03 for s in scored if s is not w)
                    if others_ok:
                        inferred.append({
                            "tier": tid,
                            "slot": w["choice"]["slot"],
                            "name": w["choice"]["name"],
                            "fqns": w["choice"]["fqns"],
                            "channel": "crit_damage_residual",
                            "detail": f"C0 spread {base_spread*100:.1f}% -> {w['spread']*100:.2f}%",
                        })
                        resolved_tiers.add(tid)
                        continue

                # Case A2: C0 overflow resolution (unique winner)
                winners_a2 = [s for s in scored if s["overflow_ok"]]
                if len(winners_a2) == 1:
                    w = winners_a2[0]
                    inferred.append({
                        "tier": tid,
                        "slot": w["choice"]["slot"],
                        "name": w["choice"]["name"],
                        "fqns": w["choice"]["fqns"],
                        "channel": "crit_damage_residual",
                        "detail": f"resolved C0 overflow (spread {w['spread']*100:.2f}%)",
                    })
                    resolved_tiers.add(tid)

    # ------------------------------------------------------------------
    # Channel B: Passive Alacrity Residuals (overflows even with Zeal)
    # ------------------------------------------------------------------
    total_alac_pct = alacrity_info.get("total_alacrity_pct")
    if (
        not is_tank
        and passive_alacrity_override == 0.0
        and total_alac_pct is not None
        and total_alac_pct > 0.0
        and crit_rating_est is not None
        and acc_for_sum is not None
        and stage2.get("leaderboard_feasible_no_zeal") is False
        and stage2.get("leaderboard_feasible_with_zeal") is False
    ):
        total_alac = total_alac_pct / 100.0
        base_pass_alac = float(eng.get("passive_alacrity", 0.0))
        m_chk = max(0.0, mastery_unbuffed - 500.0) if mastery_unbuffed is not None else 0.0
        p_chk = max(0.0, power_est - 500.0) if power_est is not None else 0.0
        for tier_info in unresolved:
            tid = tier_info["tier"]
            if tid in resolved_tiers:
                continue
            winners_b: list[tuple[dict[str, Any], float]] = []
            for ch in tier_info["choices"]:
                cdata = _load_tree_choice_passive_effects(eng, ch["fqns"])
                da = float(cdata.get("delta_alac", 0.0))
                if da < 0.01:
                    continue
                r_no_z = round(inv_dr(max(0.0, total_alac - (base_pass_alac + da)), alac_cap, alac_div, level))
                r_z = round(inv_dr(max(0.0, total_alac - (base_pass_alac + da) - 0.05), alac_cap, alac_div, level))
                feas = (
                    is_stat_combination_feasible(m_chk, p_chk, round(crit_rating_est + r_no_z + acc_for_sum), stat_budget)
                    or is_stat_combination_feasible(m_chk, p_chk, round(crit_rating_est + r_z + acc_for_sum), stat_budget)
                )
                if feas:
                    winners_b.append((ch, da))
            if len(winners_b) == 1:
                w_ch, w_da = winners_b[0]
                inferred.append({
                    "tier": tid,
                    "slot": w_ch["slot"],
                    "name": w_ch["name"],
                    "fqns": w_ch["fqns"],
                    "channel": "passive_alacrity_residual",
                    "detail": f"+{w_da*100:.1f}% passive Alacrity resolves tertiary overflow",
                })
                resolved_tiers.add(tid)

    # ------------------------------------------------------------------
    # Channel C: Normal-Hit Damage Residuals (requires independently pinned Bonus Damage)
    # ------------------------------------------------------------------
    fixed_meta = eng.get("fixed_damage_meta") or {}
    if (
        bonus_damage_method in ("attack_adrenal_ratio", "power_surge_ratio", "mastery_surge_ratio")
        and force_bonus_damage is not None
        and fixed_meta
    ):
        adrenal_names = set(ADRENAL_POWER.keys())
        clean_hits = [
            h for h in fight.hits
            if not h.is_miss and not h.is_crit and h.dmg > 0
            and h.ability in fixed_meta
            and MASTERY_SURGE_NAME not in h.pbuffs
            and POWER_SURGE_NAME not in h.pbuffs
            and not (adrenal_names & set(h.pbuffs.keys()))
        ]
        if len(clean_hits) >= 5:
            std_h = curves["std_health"]
            base_mults: list[Optional[float]] = []
            for h in clean_hits:
                hm = evaluate_hit_modifiers(eng, h.ability, h.sub30, h.pbuffs, h.tdebuffs)
                base_mults.append((hm["mit"] * hm["total_multiplier"]) if hm is not None else None)

            def _hit_err(h: HitRecord, m_val: float) -> float:
                meta = fixed_meta[h.ability]
                pred = (meta["shp"] * std_h + meta["coeff"] * force_bonus_damage) * m_val
                return abs(pred - h.dmg) / h.dmg

            for tier_info in unresolved:
                tid = tier_info["tier"]
                if tid in resolved_tiers:
                    continue
                choice_mults: list[tuple[dict[str, Any], list[Optional[float]]]] = []
                for ch in tier_info["choices"]:
                    cdata = _load_tree_choice_passive_effects(eng, ch["fqns"])
                    if not cdata["effects"]:
                        choice_mults.append((ch, base_mults))
                        continue
                    def _eval_clean() -> list[Optional[float]]:
                        out_m: list[Optional[float]] = []
                        for h in clean_hits:
                            hm = evaluate_hit_modifiers(eng, h.ability, h.sub30, h.pbuffs, h.tdebuffs)
                            out_m.append((hm["mit"] * hm["total_multiplier"]) if hm is not None else None)
                        return out_m
                    choice_mults.append((ch, _eval_with_choice_effects(eng, cdata["effects"], _eval_clean)))

                winners_c: list[tuple[dict[str, Any], float, float]] = []
                for idx_c, (ch, m_cand) in enumerate(choice_mults):
                    aff_idx = [
                        i for i in range(len(clean_hits))
                        if base_mults[i] is not None and m_cand[i] is not None
                        and base_mults[i] > 0.0 and abs(m_cand[i] / base_mults[i] - 1.0) >= 0.01
                    ]
                    if len(aff_idx) < 3:
                        continue
                    err_cand = statistics.median(_hit_err(clean_hits[i], m_cand[i]) for i in aff_idx)  # type: ignore[arg-type]
                    err_base = statistics.median(_hit_err(clean_hits[i], base_mults[i]) for i in aff_idx)  # type: ignore[arg-type]
                    if err_cand > 0.012 or err_base < 0.030:
                        continue
                    others_worse = True
                    for idx_o, (_, m_other) in enumerate(choice_mults):
                        if idx_o == idx_c:
                            continue
                        err_o = statistics.median(
                            _hit_err(clean_hits[i], m_other[i])  # type: ignore[arg-type]
                            for i in aff_idx if m_other[i] is not None
                        )
                        if err_o < 0.025:
                            others_worse = False
                            break
                    if others_worse:
                        winners_c.append((ch, err_base, err_cand))

                if len(winners_c) == 1:
                    w_ch, eb, ec = winners_c[0]
                    inferred.append({
                        "tier": tid,
                        "slot": w_ch["slot"],
                        "name": w_ch["name"],
                        "fqns": w_ch["fqns"],
                        "channel": "normal_hit_damage_residual",
                        "detail": f"normal-hit error {eb*100:.1f}% -> {ec*100:.2f}%",
                    })
                    resolved_tiers.add(tid)

    # ------------------------------------------------------------------
    # Channel A3: Variable-Ability Crit-Damage Passives (post-Stage-1, requires locked Crit Rating)
    # Catches large (>= +15%) crit-multiplier tree passives on non-zero-variance abilities
    # (e.g. Darkness T27 Energized Shock +50% on both natural crits and Energize autocrits,
    # Sniper Targeted Ambush / Shatter Snipe / Energy Barrel +20%) without touching Stage 1 Crit Rating.
    # ------------------------------------------------------------------
    if crit_rating_est is not None and c0_base is not None:
        crit_pct_rtg = calc_dr(crit_rating_est, crit_cap, crit_div, level)
        c0_rating_part = 0.50 + comp_surge + crit_pct_rtg
        mast_div, mast_cap = curves["mastery"]
        est_m_cc = (
            calc_dr(mastery_unbuffed * mastery_mult(stat_budget), mast_cap, mast_div, level)
            if mastery_unbuffed is not None
            else calc_dr(20000.0, mast_cap, mast_div, level)
        )
        p_sheet_est = 0.05 + 0.05 + comp_surge + est_m_cc + crit_pct_rtg + bonus_crit_chance_total

        forbid_var_cc = {CRITICAL_SURGE_NAME}
        adrenal_set = set(ADRENAL_POWER.keys())
        action_db = eng.get("_action_data_by_name") or {}
        crit_cc_buffs = dict(eng.get("crit_chance_buffs") or {}) or dict(_FALLBACK_CRIT_CHANCE_BUFFS)
        effects_by_name = eng.get("_effects_by_name") or {}

        # Group normal hits by (mit*mult, stat_procs) and crits by (mit*mult, stat_procs, extra_cc)
        # so autocrit procs like Energize (+100% CC, 0% dmg mult) pair against exact same-mitigation normals!
        var_ab_obs: dict[str, tuple[float, float, int, int, HitRecord]] = {}
        hits_by_ab: dict[str, list[HitRecord]] = defaultdict(list)
        for h in fight.hits:
            if h.is_miss or h.dmg <= 0 or h.ability not in action_db:
                continue
            if forbid_var_cc & set(h.pbuffs.keys()):
                continue
            hits_by_ab[h.ability].append(h)

        for ab_name, ab_hits in hits_by_ab.items():
            norm_by_mkey: dict[tuple, list[int]] = defaultdict(list)
            crit_by_ckey: dict[tuple, list[tuple[int, HitRecord]]] = defaultdict(list)
            for h in ab_hits:
                hm = evaluate_hit_modifiers(eng, ab_name, h.sub30, h.pbuffs, h.tdebuffs)
                if hm is None:
                    continue
                mkey = (
                    round(float(hm["mit"]) * float(hm["total_multiplier"]), 4),
                    MASTERY_SURGE_NAME in h.pbuffs,
                    POWER_SURGE_NAME in h.pbuffs,
                    bool(adrenal_set & set(h.pbuffs.keys())),
                )
                if not h.is_crit:
                    norm_by_mkey[mkey].append(h.dmg)
                else:
                    extra_cc = max(0.0, float(hm["bonus_crit_chance"]) - 0.05)
                    for bname, dp in crit_cc_buffs.items():
                        if bname in h.pbuffs and bname.lower() not in effects_by_name:
                            extra_cc += float(dp)
                    ckey = (mkey, round(extra_cc, 4), round(float(hm["bonus_crit_modifier"]), 4))
                    crit_by_ckey[ckey].append((h.dmg, h))

            # Pick the best-populated (mkey, extra_cc, base_bc) crit cluster that has matching normal hits
            best_cluster: Optional[tuple[int, float, float, int, int, HitRecord]] = None
            for (mkey, ex_cc, _), c_list in crit_by_ckey.items():
                n_list = norm_by_mkey.get(mkey) or []
                if len(n_list) >= 3 and len(c_list) >= 3:
                    med_n = statistics.median(n_list)
                    med_c = statistics.median(v for v, _ in c_list)
                    if med_n > 0:
                        weight = min(len(n_list), len(c_list))
                        cand_tup = (weight, med_c / med_n, ex_cc, len(n_list), len(c_list), c_list[0][1])
                        if best_cluster is None or cand_tup[0] > best_cluster[0]:
                            best_cluster = cand_tup
            if best_cluster is not None:
                _, obs_ratio, ex_cc, nn, nc, sample_h = best_cluster
                var_ab_obs[ab_name] = (obs_ratio, ex_cc, nn, nc, sample_h)

        if var_ab_obs:
            base_bc_by_ab: dict[str, float] = {}
            for ab, (_, _, _, _, sh) in var_ab_obs.items():
                hm = evaluate_hit_modifiers(eng, ab, sh.sub30, sh.pbuffs, sh.tdebuffs)
                base_bc_by_ab[ab] = float(hm["bonus_crit_modifier"]) if hm is not None else 0.0

            def _pred_var_ratio(bc_val: float, ex_cc: float) -> float:
                p_tot = p_sheet_est + ex_cc
                if p_tot > 1.0:
                    return 1.0 + (c0_rating_part + bc_val) * p_tot
                return 1.0 + c0_rating_part + bc_val

            for tier_info in unresolved:
                tid = tier_info["tier"]
                if tid in resolved_tiers:
                    continue
                cand_bc_list: list[tuple[dict[str, Any], dict[str, float]]] = []
                for ch in tier_info["choices"]:
                    cdata = _load_tree_choice_passive_effects(eng, ch["fqns"])
                    if not cdata["effects"]:
                        cand_bc_list.append((ch, dict(base_bc_by_ab)))
                        continue
                    def _eval_var_bc() -> dict[str, float]:
                        out_bc: dict[str, float] = {}
                        for ab, (_, _, _, _, sh) in var_ab_obs.items():
                            hm = evaluate_hit_modifiers(eng, ab, sh.sub30, sh.pbuffs, sh.tdebuffs)
                            out_bc[ab] = float(hm["bonus_crit_modifier"]) if hm is not None else 0.0
                        return out_bc
                    cand_bc_list.append((ch, _eval_with_choice_effects(eng, cdata["effects"], _eval_var_bc)))

                winners_a3: list[tuple[dict[str, Any], str, float, float, float]] = []
                for idx_c, (ch, bc_map) in enumerate(cand_bc_list):
                    aff_abs = [
                        ab for ab in var_ab_obs
                        if (bc_map[ab] - base_bc_by_ab[ab]) >= 0.145
                    ]
                    if not aff_abs:
                        continue
                    best_ab = max(aff_abs, key=lambda a: min(var_ab_obs[a][2], var_ab_obs[a][3]))
                    obs_r, ex_cc, _, _, _ = var_ab_obs[best_ab]
                    pred_base_r = _pred_var_ratio(base_bc_by_ab[best_ab], ex_cc)
                    pred_cand_r = _pred_var_ratio(bc_map[best_ab], ex_cc)
                    err_base = abs(obs_r - pred_base_r)
                    err_cand = abs(obs_r - pred_cand_r)
                    tol_cand = 0.065 if (p_sheet_est + ex_cc) > 1.0 else 0.045
                    if err_cand > tol_cand or err_base < 0.10:
                        continue
                    others_worse = all(
                        abs(obs_r - _pred_var_ratio(o_map[best_ab], ex_cc)) >= 0.10
                        for idx_o, (_, o_map) in enumerate(cand_bc_list)
                        if idx_o != idx_c
                    )
                    if others_worse:
                        winners_a3.append((ch, best_ab, obs_r, pred_base_r, pred_cand_r))

                if len(winners_a3) == 1:
                    w_ch, w_ab, obs_r, pb_r, pc_r = winners_a3[0]
                    inferred.append({
                        "tier": tid,
                        "slot": w_ch["slot"],
                        "name": w_ch["name"],
                        "fqns": w_ch["fqns"],
                        "channel": "variable_ability_crit_damage_residual",
                        "detail": f"{w_ab} crit/norm {obs_r:.3f}x matches {pc_r:.3f}x (base {pb_r:.3f}x)",
                    })
                    resolved_tiers.add(tid)

    # ------------------------------------------------------------------
    # Channel D: Timestamp Tick-Interval Compression Passives (STAT_eff_time_tick = 67, <= -50%)
    # Catches DoT tick-compression passives (e.g. Hatred T39 Eradication Ray -90% Demolish tick time)
    # purely from consecutive periodic hit timestamps with zero damage-math coupling.
    # ------------------------------------------------------------------
    base_ticks = eng.get("base_tick_by_name") or {}
    parsed_dir_str = eng.get("_parsed_dir")
    if base_ticks and parsed_dir_str:
        pdir = Path(parsed_dir_str)
        # Precompute consecutive hit intervals per ability (0.02s < dt < 5.0s)
        ab_intervals: dict[str, list[float]] = defaultdict(list)
        last_t_by_ab: dict[str, float] = {}
        for h in fight.hits:
            if h.is_miss or h.dmg <= 0:
                continue
            prev_t = last_t_by_ab.get(h.ability)
            if prev_t is not None:
                dt = h.t - prev_t
                if 0.02 < dt < 5.0:
                    ab_intervals[h.ability].append(dt)
            last_t_by_ab[h.ability] = h.t

        if ab_intervals:
            player_obj = eng.get("_player")
            tag_to_abilities: dict[str, set[str]] = defaultdict(set)
            if player_obj is not None:
                for bp in list(getattr(player_obj, "ability_db", {}).values()) + list(getattr(player_obj, "passive_db", {}).values()):
                    b_obj = getattr(bp, "blueprint", bp)
                    bp_nm = getattr(b_obj, "name", "") or ""
                    bp_tgs = set(getattr(b_obj, "tags", ()) or ())
                    for eff in _blueprint_effects(b_obj):
                        enm = getattr(eff, "name", "") or bp_nm
                        etgs = bp_tgs | set(getattr(eff, "tags", ()) or ())
                        for tg in etgs:
                            if enm:
                                tag_to_abilities[tg].add(enm)
                            if bp_nm:
                                tag_to_abilities[tg].add(bp_nm)
                    fqn_s = getattr(b_obj, "fqn", "") or ""
                    if fqn_s:
                        if bp_nm:
                            tag_to_abilities[fqn_s].add(bp_nm)
                        for eff in _blueprint_effects(b_obj):
                            enm = getattr(eff, "name", "") or ""
                            if enm:
                                tag_to_abilities[fqn_s].add(enm)

            for tier_info in unresolved:
                tid = tier_info["tier"]
                if tid in resolved_tiers:
                    continue
                winners_d: list[tuple[dict[str, Any], str, float, float]] = []
                for ch in tier_info["choices"]:
                    tick_mods: list[tuple[float, list[str]]] = []
                    for fqn in ch["fqns"]:
                        cp = (pdir / Path(*fqn.split("."))).with_suffix(".json")
                        if not cp.exists():
                            continue
                        try:
                            cd = json.loads(cp.read_text(encoding="utf-8"))
                        except Exception:
                            continue
                        for eff in cd.get("effects", []):
                            for br in eff.get("branches", []):
                                for act in br.get("actions", []):
                                    if act.get("action_type") == "modify_meta_stat":
                                        st_id = (act.get("ints") or {}).get("stat")
                                        amt = float((act.get("floats") or {}).get("amount", 0.0) or 0.0)
                                        if st_id == 67 and amt <= -0.50:
                                            tick_mods.append((amt, list(act.get("tags") or [])))
                    if not tick_mods:
                        continue
                    matched_ch = False
                    for amt, mod_tags in tick_mods:
                        cand_abs = sorted({ab for tg in mod_tags for ab in tag_to_abilities.get(tg, ())})
                        for ab in cand_abs:
                            b_tick = float(base_ticks.get(ab, 0.0) or 0.0)
                            dts = ab_intervals.get(ab) or []
                            if b_tick >= 0.9 and len(dts) >= 4:
                                med_dt = statistics.median(dts)
                                if med_dt <= 0.45 * b_tick:
                                    winners_d.append((ch, ab, med_dt, b_tick))
                                    matched_ch = True
                                    break
                        if matched_ch:
                            break
                if len(winners_d) == 1:
                    w_ch, w_ab, med_dt, b_tick = winners_d[0]
                    inferred.append({
                        "tier": tid,
                        "slot": w_ch["slot"],
                        "name": w_ch["name"],
                        "fqns": w_ch["fqns"],
                        "channel": "tick_interval_compression",
                        "detail": f"{w_ab} median tick {med_dt:.2f}s << base {b_tick:.2f}s",
                    })
                    resolved_tiers.add(tid)

    return inferred

# Player stat procs / raid buffs not modeled inside evaluate_hit_modifiers
_EXTERNAL_PBUFF_SIG_KEYS: frozenset[str] = frozenset({
    CRITICAL_SURGE_NAME,
    MASTERY_SURGE_NAME,
    POWER_SURGE_NAME,
    "Bloodthirst",
    "Inspiration",
    "Unlimited Power",
    *ADRENAL_POWER.keys(),
    *CRITICAL_ADRENAL_NAMES,
})

# Canonical cross-class raid target debuff prefixes (tracked explicitly in live multi-player raid logs)
_CANONICAL_RAID_TDEBUFF_PREFIXES: tuple[str, ...] = (
    "Assailable",
    "Vulnerable",
    "Sundered",
    "Armor Reduced",
    "Beat Down",
    "Marked",
    "Overwhelmed",
    "Susceptible",
    "Operation Debuffs",
)


def _buff_sig(
    hit: HitRecord,
    exclude_pbuffs: frozenset[str] = frozenset(),
    exclude_tdebuffs: frozenset[str] = frozenset(),
    eng: Optional[dict[str, Any]] = None,
) -> tuple:
    # Preserve the ticking DoT's own stack count (e.g. Bleeding (Deadly Saber) 1..3x)
    # while collapsing charge-consumption debuffs like Deathmark (15..1) to presence.
    self_stacks = hit.tdebuffs.get(hit.ability, 1) if hit.ability in hit.tdebuffs else 1
    if eng is not None:
        pb_clean = {k: v for k, v in hit.pbuffs.items() if k not in exclude_pbuffs}
        td_clean = {k: v for k, v in hit.tdebuffs.items() if k not in exclude_tdebuffs}
        hm = evaluate_hit_modifiers(
            eng, hit.ability, hit.sub30, pb_clean, td_clean,
            carried_pbuffs=(hit.carried_pbuffs - exclude_pbuffs) if hit.carried_pbuffs else frozenset(),
            pbuff_ids=frozenset((bn, eid) for bn, eid in hit.pbuff_ids if bn not in exclude_pbuffs) if hit.pbuff_ids else frozenset(),
            synthetic_effects=hit.synthetic_effects,
        )
        if hm is not None:
            cond_names = eng.get("conditional_effect_names") or frozenset()
            mod_sig = (
                round(hm["mit"] * hm["total_multiplier"], 6),
                round(hm["bonus_crit_modifier"], 5),
                round(hm["bonus_crit_chance"], 5),
                round(float(hm.get("coeff", 0.0)), 5),
            )
            ext_pb = tuple(sorted(
                (k, pb_clean[k]) for k in pb_clean
                if k in _EXTERNAL_PBUFF_SIG_KEYS or k.lower() in cond_names
            ))
            # Keep presence of canonical raid debuffs AND every debuff belonging to this player's own
            # discipline (not stack count, except self_stacks above) so marker debuffs like Deathmark
            # (15..1 charges) or scripted debuffs can NEVER silently merge ON and OFF, while still
            # collapsing unrelated teammate DoTs in multi-player raids.
            own_effects = eng.get("_effects_by_name") or {}
            ext_td = tuple(sorted(
                k for k in td_clean
                if k != hit.ability
                and not k.endswith(" Health")
                and (
                    k.startswith(_CANONICAL_RAID_TDEBUFF_PREFIXES)
                    or k.startswith("__heal_tgt:")
                    or k.lower() in cond_names
                    or k.lower() in own_effects
                )
            ))
            return (hit.ability, self_stacks, mod_sig, ext_pb, ext_td)

    skip_p = IGNORED_PBUFFS | exclude_pbuffs
    pb = tuple(sorted((k, v) for k, v in hit.pbuffs.items() if k not in skip_p))
    pb_ids = tuple(sorted((bn, eid) for bn, eid in hit.pbuff_ids if bn not in skip_p))
    td = tuple(sorted(k for k in hit.tdebuffs.keys() if k not in exclude_tdebuffs))
    return (hit.ability, self_stacks, hit.sub30, pb, pb_ids, tuple(sorted(hit.synthetic_effects)), td)


def detect_zero_variance_abilities(hits: list[HitRecord]) -> set[str]:
    """Identifies abilities whose repeated hits under identical state almost always have <= 1 dmg spread."""
    groups: dict[tuple, list[int]] = defaultdict(list)
    for h in hits:
        if h.is_miss or h.dmg <= 0:
            continue
        key = (h.ability, h.is_crit, _buff_sig(h))
        groups[key].append(h.dmg)

    ab_zero_groups: Counter = Counter()
    ab_var_groups: Counter = Counter()
    for (ab, _, _), vals in groups.items():
        if len(vals) < 2:
            continue
        spread = max(vals) - min(vals)
        if spread <= 1:
            ab_zero_groups[ab] += 1
        elif spread / max(1, min(vals)) > 0.015:
            ab_var_groups[ab] += 1

    zero_var: set[str] = set()
    for ab, n_zero in ab_zero_groups.items():
        total = n_zero + ab_var_groups[ab]
        if n_zero >= 1 and (n_zero / total) >= 0.70:
            zero_var.add(ab)
    return zero_var


def _dominant_tight_hits(hits: list[HitRecord], min_share: float = 0.60) -> Optional[list[HitRecord]]:
    """Extracts the largest tight damage mode (within max(2, 0.4%)) if it holds >= `min_share` of `hits`."""
    if len(hits) < 2:
        return None
    ordered = sorted(hits, key=lambda x: x.dmg)
    best: list[HitRecord] = []
    i = 0
    for j in range(len(ordered)):
        while ordered[j].dmg - ordered[i].dmg > max(2, 0.004 * ordered[i].dmg):
            i += 1
        if (j - i + 1) > len(best):
            best = ordered[i : j + 1]
    if len(best) >= 2 and (len(best) / len(hits)) >= min_share:
        return best
    return None


def _collect_matched_ratios(
    hits: list[HitRecord],
    abilities: set[str],
    side_fn,
    exclude_pbuffs: frozenset[str] = frozenset(),
    exclude_tdebuffs: frozenset[str] = frozenset(),
    forbid_pbuffs: frozenset[str] = frozenset(),
    eng: Optional[dict[str, Any]] = None,
    exact_zero_var: bool = False,
) -> list[dict[str, Any]]:
    """Collects matched B/A damage ratios under identical state signatures."""
    groups: dict[tuple, dict[str, list[HitRecord]]] = defaultdict(lambda: {"A": [], "B": []})
    for h in hits:
        if h.is_miss or h.dmg <= 0 or h.ability not in abilities:
            continue
        if forbid_pbuffs and (forbid_pbuffs & set(h.pbuffs.keys())):
            continue
        side = side_fn(h)
        if side not in ("A", "B"):
            continue
        key = _buff_sig(h, exclude_pbuffs=exclude_pbuffs, exclude_tdebuffs=exclude_tdebuffs, eng=eng)
        groups[key][side].append(h)

    pairs: list[dict[str, Any]] = []
    for key, bucket in groups.items():
        if not bucket["A"] or not bucket["B"]:
            continue
        a_hits = bucket["A"]
        b_hits = bucket["B"]
        a_vals = [x.dmg for x in a_hits]
        b_vals = [x.dmg for x in b_hits]
        a_noisy = (max(a_vals) - min(a_vals)) > max(2, 0.005 * min(a_vals))
        b_noisy = (max(b_vals) - min(b_vals)) > max(2, 0.005 * min(b_vals))
        if a_noisy or b_noisy:
            # On blueprint-verified zero-variance abilities, rescue large raid buckets from 1-2 stray
            # boss-shield / transition ticks when a single dominant tight mode holds >= 60% of hits
            # and the kept A/B hits overlap in combat time.
            if not exact_zero_var:
                continue
            if a_noisy:
                dom_a = _dominant_tight_hits(a_hits)
                if dom_a is None:
                    continue
                a_hits = dom_a
                a_vals = [x.dmg for x in a_hits]
            if b_noisy:
                dom_b = _dominant_tight_hits(b_hits)
                if dom_b is None:
                    continue
                b_hits = dom_b
                b_vals = [x.dmg for x in b_hits]
            if len(a_hits) >= 2 and len(b_hits) >= 2:
                if min(x.t for x in a_hits) > max(x.t for x in b_hits) or min(x.t for x in b_hits) > max(x.t for x in a_hits):
                    continue
        rep = a_hits[0]
        a_mean = sum(a_vals) / len(a_vals)
        b_mean = sum(b_vals) / len(b_vals)
        pairs.append({
            "ability": rep.ability,
            "sub30": rep.sub30,
            "pbuffs": {k: v for k, v in rep.pbuffs.items() if k not in exclude_pbuffs},
            "pbuff_ids": frozenset((bn, eid) for bn, eid in rep.pbuff_ids if bn not in exclude_pbuffs),
            "synthetic_effects": rep.synthetic_effects,
            "tdebuffs": tuple(sorted(k for k in rep.tdebuffs.keys() if k not in exclude_tdebuffs)),
            "ratio": b_mean / a_mean,
            "a_val": a_mean,
            "b_val": b_mean,
            "n_a": len(a_vals),
            "n_b": len(b_vals),
        })
    return pairs


# A crit / normal cluster needs this share of the best-supported cluster's hits to count (drops stray pairs).
MIN_CRIT_CLUSTER_SUPPORT = 0.25


def _pick_crit_cluster(
    pairs: list[dict[str, Any]], eng: Optional[dict[str, Any]]
) -> tuple[Optional[float], float, list[str]]:
    """Base crit multiplier from crit / normal pairs: (multiplier, known bonus crit damage in it, abilities).

    Each ability's known bonus crit damage (e.g. +15% on Thermal Detonator) comes off before pairs are compared.
    The lowest cluster is the non-supercrit one, but only if enough hits support it: a single mismatched pair
    must not win.
    """
    normalized: list[dict[str, Any]] = []
    for pair in pairs:
        bonus = 0.0
        if eng is not None:
            hm = evaluate_hit_modifiers(
                eng, pair["ability"], pair["sub30"], pair["pbuffs"], pair["tdebuffs"],
                pbuff_ids=pair.get("pbuff_ids", frozenset()),
                synthetic_effects=pair.get("synthetic_effects", frozenset()),
            )
            bonus = hm["bonus_crit_modifier"] if hm is not None else eng["passive_crit_dmg_by_name"].get(pair["ability"], 0.0)
        normalized.append({**pair, "ratio": pair["ratio"] - bonus, "bonus": bonus})
    clusters = [c for c in _cluster_ratios(normalized, tol=0.004) if 1.40 <= c["median"] <= 2.10]
    if not clusters:
        return None, 0.0, []
    need = MIN_CRIT_CLUSTER_SUPPORT * max(c["weight"] for c in clusters)
    best = next(c for c in clusters if c["weight"] >= need)
    known = min(x["bonus"] for x in best["pairs"])
    return best["median"] + known, known, best["abilities"]


# A single crit / normal pair with fewer hits than this is checked against the crits of all buff states.
CRIT_PAIR_WEAK_HITS = 4


def _crit_buff_names_ability(eng: dict[str, Any], buff: str, ability: str) -> bool:
    """True when any effect of that name raises the crit chance of a tag / ability the log name belongs to.

    Several effects can share a name (Berserk has five); evaluate_hit_modifiers only attaches the first.
    """
    data = (eng.get("_action_data_by_name") or {}).get(ability) or {}
    own = set(data.get("tags") or ()) | {data.get("ability_fqn")}
    for _, eff in (eng.get("_effects_by_name") or {}).get(buff.lower()) or ():
        for br in getattr(eff, "branches", []) or []:
            for act in getattr(br, "actions", []) or []:
                stat = str((_action_get(act, "ints", {}) or {}).get("stat", ""))
                if stat in _CRIT_CHANCE_STAT_KEYS and own & set(_action_get(act, "tags", ()) or ()):
                    return True
    return False


def _pooled_crit_pairs(fight: ParsedFight, eng: dict[str, Any], abilities: set[str]) -> list[dict[str, Any]]:
    """Crit / normal pairs across buff states: known modifiers are divided out, so one normal hit meets every crit.

    Only the most common crit size of a state is used (at least 3 hits and half of them), so an odd hit cannot win.
    Hits that may be above 100% crit chance are left out.
    """
    skip = {CRITICAL_SURGE_NAME} | set(CRITICAL_ADRENAL_NAMES) | set(_SETUP_EXTERNAL_BUFFS)
    fixed = eng.get("fixed_damage_meta") or {}
    states: dict[tuple, dict[bool, list[tuple[float, HitRecord]]]] = defaultdict(lambda: {False: [], True: []})
    for h in fight.hits:
        if h.is_miss or h.dmg <= 0 or h.ability not in abilities or h.ability not in fixed or skip & set(h.pbuffs):
            continue
        hm = evaluate_hit_modifiers(
            eng, h.ability, h.sub30, h.pbuffs, h.tdebuffs,
            carried_pbuffs=h.carried_pbuffs, pbuff_ids=h.pbuff_ids, synthetic_effects=h.synthetic_effects,
        )
        if hm is None or float(hm["bonus_crit_chance"]) - 0.05 > MS_SAFE_ACTIVE_CC:
            continue
        coeff = float(hm.get("coeff") or fixed[h.ability]["coeff"])
        scale = float(hm["mit"]) * float(hm["total_multiplier"]) * coeff
        if scale <= 0.0:
            continue
        shp = float(hm.get("shp") or fixed[h.ability]["shp"])
        procs = tuple(sorted(({MASTERY_SURGE_NAME, POWER_SURGE_NAME} | set(ADRENAL_POWER)) & set(h.pbuffs)))
        key = (h.ability, round(shp / coeff, 3), procs, round(float(hm["bonus_crit_modifier"]), 4))
        states[key][h.is_crit].append((h.dmg / scale, h))
    pairs: list[dict[str, Any]] = []
    for sides in states.values():
        crits = sorted(v for v, _ in sides[True])
        best: list[float] = []
        for i, low in enumerate(crits):
            group = [v for v in crits[i:] if v <= low * 1.001]
            if len(group) > len(best):
                best = group
        if len(best) < 3 or len(best) < 0.5 * len(crits):
            continue
        for value, h in sides[False]:
            ratio = statistics.median(best) / value
            pairs.append({
                "ability": h.ability, "sub30": h.sub30, "pbuffs": dict(h.pbuffs), "pbuff_ids": h.pbuff_ids,
                "synthetic_effects": h.synthetic_effects, "tdebuffs": tuple(sorted(h.tdebuffs)),
                "ratio": ratio, "a_val": float(h.dmg), "b_val": h.dmg * ratio, "n_a": 1, "n_b": len(best),
            })
    return pairs


def _cluster_ratios(pairs: list[dict[str, Any]], tol: float = 0.0025) -> list[dict[str, Any]]:
    """Groups ratio observations within `tol` into sorted clusters (ascending by median ratio)."""
    if not pairs:
        return []
    ordered = sorted(pairs, key=lambda p: p["ratio"])
    clusters: list[list[dict[str, Any]]] = [[ordered[0]]]
    for p in ordered[1:]:
        if abs(p["ratio"] - clusters[-1][-1]["ratio"]) <= tol:
            clusters[-1].append(p)
        else:
            clusters.append([p])

    out = []
    for cl in clusters:
        vals = [x["ratio"] for x in cl]
        weight = sum(x["n_a"] + x["n_b"] for x in cl)
        out.append({
            "median": statistics.median(vals),
            "mean": sum(vals) / len(vals),
            "count": len(cl),
            "weight": weight,
            "abilities": sorted({x["ability"] for x in cl}),
            "pairs": cl,
        })
    return out


# ---------------------------------------------------------------------------
# Stage 1 + Stage 2 Estimator
# ---------------------------------------------------------------------------

# Gaps within this share of the usual gap belong to one application of a DoT / HoT.
TICK_WINDOW = 0.07
# A shorter global cooldown tier than the most common one counts when it holds this share of the casts and the ticks
# are at most this far below what it needs. On its own it proves nothing: a late cast shortens the gap to the next one.
GCD_TIER_MIN_SHARE = 0.20
GCD_TIER_REACH = 0.006


def _steady_tick(streams: list[list[float]], usual: float) -> tuple[Optional[float], int]:
    """Mean gap between steady ticks and how many gaps it rests on.

    The first tick after a (re)application is logged late, so the gap behind it is 0.1-0.2 s short; it is left out.
    """
    total, count = 0.0, 0
    for times in streams:
        run = [times[0]]
        for prev, cur in zip(times, times[1:]):
            if abs(cur - prev - usual) <= TICK_WINDOW * usual:
                run.append(cur)
                continue
            if len(run) > 2:
                total, count = total + run[-1] - run[1], count + len(run) - 2
            run = [cur]
        if len(run) > 2:
            total, count = total + run[-1] - run[1], count + len(run) - 2
    return (total / count if count else None), count


def _estimate_alacrity(
    fight: ParsedFight,
    curves: dict[str, Any],
    passive_alacrity: float = 0.0,
    base_tick_by_name: Optional[dict[str, float]] = None,
    alacrity_buffs: Optional[set[str]] = None,
    off_gcd_abilities: Optional[set[str]] = None,
) -> dict[str, Any]:
    """Estimates Alacrity % and Rating from GCD mode and periodic DoT tick intervals."""
    level = curves["level"]
    alac_div, alac_cap = curves["alacrity"]
    alac_burst_set = (set(alacrity_buffs) if alacrity_buffs else set()) | set(_FALLBACK_ALACRITY_BUFFS)
    off_gcd_set = off_gcd_abilities or set()

    # 1. GCD mode (filtering out off-GCD abilities discovered from blueprints)
    gcd_mode: Optional[float] = None
    gcd_counts: Counter = Counter()
    if fight.gcd_histogram:
        in_band = {g: c for g, c in fight.gcd_histogram.items() if 1.15 <= g <= 1.55}
        if in_band:
            gcd_counts.update(in_band)
            gcd_mode = max(in_band.items(), key=lambda kv: kv[1])[0]
    if gcd_mode is None and len(fight.ability_casts) >= 5:
        on_gcd_casts = [c for c in fight.ability_casts if c[1] not in off_gcd_set]
        casts_use = on_gcd_casts if len(on_gcd_casts) >= 5 else fight.ability_casts
        deltas = [
            round(casts_use[i][0] - casts_use[i - 1][0], 2)
            for i in range(1, len(casts_use))
            if 1.15 <= (casts_use[i][0] - casts_use[i - 1][0]) <= 1.55
        ]
        if deltas:
            gcd_counts.update(deltas)
            gcd_mode = Counter(deltas).most_common(1)[0][0]

    # Snap GCD tier (1.5, 1.4, 1.3, 1.2)
    gcd_tier: Optional[float] = None
    gcd_min_alac: Optional[float] = None
    if gcd_mode is not None:
        gcd_tier = round(gcd_mode, 1)
        if 1.1 <= gcd_tier <= 1.5:
            gcd_min_alac = max(0.0, 1.5 / gcd_tier - 1.0)

    # 2. Periodic tick intervals across all abilities (prefer steady-state ticks outside temporary Alacrity bursts).
    # For heals, group by (ability, __heal_tgt) so multi-target HoTs on 8 raid members never interleave timestamps.
    use_events = fight.heals if (not fight.hits and fight.heals) else fight.hits
    is_heal_stream = (use_events is fight.heals)
    by_ab_clean: dict[tuple[str, str], list[float]] = defaultdict(list)
    by_ab_all: dict[tuple[str, str], list[float]] = defaultdict(list)
    for h in use_events:
        tgt_k = ""
        if is_heal_stream:
            tgt_k = next((k for k in h.tdebuffs if k.startswith("__heal_tgt:")), "")
        key_t = (h.ability, tgt_k)
        by_ab_all[key_t].append(h.t)
        if not (alac_burst_set & set(h.pbuffs.keys())):
            by_ab_clean[key_t].append(h.t)

    # Merge deltas per ability across all targets so multi-target HoTs pool cleanly
    deltas_by_ab: dict[str, list[float]] = defaultdict(list)
    streams_by_ab: dict[str, list[list[float]]] = defaultdict(list)
    for (ab, tgt_k), times_all in by_ab_all.items():
        clean_t = by_ab_clean[(ab, tgt_k)]
        times = clean_t if len(clean_t) >= 4 else times_all
        if len(times) < 2:
            continue
        streams_by_ab[ab].append(times)
        for i in range(1, len(times)):
            dt = times[i] - times[i - 1]
            if 0.55 <= dt <= 3.15:
                deltas_by_ab[ab].append(dt)

    tick_candidates: list[dict[str, Any]] = []
    for ab, deltas in deltas_by_ab.items():
        if len(deltas) < 8:
            continue
        med = statistics.median(deltas)
        # Check consistency: at least 45% of deltas within 0.12s of median
        close = sum(1 for d in deltas if abs(d - med) <= 0.12)
        if close / len(deltas) < 0.45:
            continue
        # Match to blueprint base tick first (if engine context has it), else canonical (3.0s, 2.0s, 1.0s)
        best_base = None
        bp_base = (base_tick_by_name or {}).get(ab)
        candidate_bases = (bp_base,) if (bp_base and bp_base > 0.0) else (3.0, 2.0, 1.0)
        for base_t in candidate_bases:
            alac = base_t / med - 1.0
            if 0.0 <= alac <= 0.28:
                if gcd_min_alac is None or (alac >= gcd_min_alac - 0.015 and alac <= gcd_min_alac + 0.10):
                    best_base = base_t
                    break
        if best_base is not None:
            steady, n_steady = _steady_tick(streams_by_ab[ab], med)
            if steady is None or n_steady < 5:
                steady, n_steady = med, 0
            tick_candidates.append({
                "ability": ab,
                "base_tick": best_base,
                "median_tick": round(med, 4),
                "steady_tick": round(steady, 4),
                "steady_gaps": n_steady,
                "alacrity_pct": best_base / steady - 1.0,
                "n_deltas": len(deltas),
            })

    # Prefer 3.0s / 2.0s DoTs over 1.0s DoTs (less 0.1s frame quantization bias)
    long_ticks = [c for c in tick_candidates if c["base_tick"] >= 2.0]
    chosen_ticks = long_ticks if long_ticks else tick_candidates

    total_alac: Optional[float] = None
    alac_method = "none"
    if chosen_ticks:
        # Every ability weighs by the time its steady gaps cover (one odd gap shifts a short record more)
        weights = [max(1, c["steady_gaps"]) * c["base_tick"] for c in chosen_ticks]
        scaled = sum(w * c["steady_tick"] / c["base_tick"] for w, c in zip(weights, chosen_ticks)) / sum(weights)
        total_alac = max(0.0, 1.0 / scaled - 1.0)
        # The global cooldown cannot be shorter than Alacrity allows, so its tier is a hard lower limit. In raids late
        # casts can make the next longer tier more common; the shorter one counts if the ticks are already close to it.
        if gcd_min_alac is not None and total_alac < gcd_min_alac:
            total_alac = gcd_min_alac
        elif gcd_tier is not None:
            shorter = round(gcd_tier - 0.1, 1)
            seen = sum(n for g, n in gcd_counts.items() if abs(g - shorter) <= 0.031)
            needed = 1.5 / shorter - 1.0
            if needed - GCD_TIER_REACH <= total_alac < needed and seen >= max(5, GCD_TIER_MIN_SHARE * sum(gcd_counts.values())):
                gcd_tier, total_alac = shorter, needed
        alac_method = "dot_tick_intervals"
    elif gcd_min_alac is not None:
        total_alac = gcd_min_alac
        alac_method = "gcd_tier_floor"

    res: dict[str, Any] = {
        "gcd_mode": gcd_mode,
        "gcd_tier": gcd_tier,
        "total_alacrity_pct": round(total_alac * 100.0, 2) if total_alac is not None else None,
        "method": alac_method,
        "tick_evidence": chosen_ticks[:5],
        "rating_no_zeal": None,
        "rating_with_zeal": None,
    }
    if total_alac is not None:
        r_no_zeal = inv_dr(max(0.0, total_alac - passive_alacrity), alac_cap, alac_div, level)
        r_zeal = inv_dr(max(0.0, total_alac - passive_alacrity - 0.05), alac_cap, alac_div, level)
        res["rating_no_zeal"] = round(r_no_zeal)
        res["rating_with_zeal"] = round(r_zeal)
    return res


def _estimate_accuracy(
    fight: ParsedFight,
    curves: dict[str, Any],
    has_companion_bonus: bool,
    offhand_abilities: Optional[set[str]] = None,
) -> dict[str, Any]:
    level = curves["level"]
    acc_div, acc_cap = curves["accuracy"]
    off_set = offhand_abilities or set()
    # Filter out dual-wield offhand-capable weapon abilities when computing mainhand/F/T Accuracy
    non_offhand_hits = [h for h in fight.hits if h.ability not in off_set]
    eval_hits = non_offhand_hits if len(non_offhand_hits) >= 10 else fight.hits
    excluded_offhand_misses = sum(1 for h in fight.hits if h.is_miss and h.ability in off_set)

    total = len(eval_hits)
    misses = sum(1 for h in eval_hits if h.is_miss)
    comp = 0.01 if has_companion_bonus else 0.0
    floor_rating = round(inv_dr(max(0.0, 0.10 - comp), acc_cap, acc_div, level))
    if misses == 0:
        return {
            "total_hits": total,
            "misses": 0,
            "excluded_offhand_misses": excluded_offhand_misses,
            "miss_pct": 0.0,
            "accuracy_pct_min": 110.0,
            "rating_min": floor_rating,
            "method": "zero_miss_floor",
        }
    hit_rate = (total - misses) / max(1, total)
    est_acc = 1.0 + 0.10 - (1.0 - hit_rate)
    est_rtg = round(inv_dr(max(0.0, est_acc - 1.0 - comp), acc_cap, acc_div, level))
    return {
        "total_hits": total,
        "misses": misses,
        "excluded_offhand_misses": excluded_offhand_misses,
        "miss_pct": round(100.0 * misses / max(1, total), 2),
        "accuracy_pct_est": round(est_acc * 100.0, 2),
        "rating_est": est_rtg,
        "rating_min": floor_rating,
        "method": "empirical_miss_rate",
    }


def _snap_relic_proc(raw_proc: float, tol: float = 0.005) -> tuple[float, bool]:
    """Snaps `raw_proc` to KNOWN_RELIC_PROCS if within relative tolerance `tol`, else rounds to 0.1."""
    nearest = min(KNOWN_RELIC_PROCS, key=lambda p: abs(raw_proc - p))
    if abs(raw_proc - nearest) / nearest <= tol:
        return (nearest, True)
    return (round(raw_proc, 1), False)


def _estimate_engine_normal_bd(
    fight: ParsedFight,
    eng: Optional[dict[str, Any]],
    curves: dict[str, Any],
) -> Optional[float]:
    """Solves Force/Tech Bonus Damage directly from clean zero-variance normal hits via per-hit combat_math."""
    if eng is None or not eng.get("fixed_damage_meta"):
        return None
    adrenal_names = set(ADRENAL_POWER.keys())
    fbd_samples: list[float] = []
    for h in fight.hits:
        if h.is_miss or h.is_crit or h.dmg <= 0:
            continue
        if MASTERY_SURGE_NAME in h.pbuffs or POWER_SURGE_NAME in h.pbuffs or (adrenal_names & set(h.pbuffs.keys())):
            continue
        meta = eng["fixed_damage_meta"].get(h.ability)
        if not meta:
            continue
        hm = evaluate_hit_modifiers(eng, h.ability, h.sub30, h.pbuffs, h.tdebuffs)
        if hm is not None:
            denom = hm["mit"] * hm["total_multiplier"]
            h_coeff = float(hm.get("coeff") or meta["coeff"])
            h_shp = float(hm.get("shp") or meta["shp"])
        else:
            if h.sub30:
                continue
            denom = meta["mit"] * meta["total_mult"]
            h_coeff = float(meta["coeff"])
            h_shp = float(meta["shp"])
        if denom <= 0.0 or h_coeff <= 0.0:
            continue
        est = (h.dmg / denom - h_shp * curves["std_health"]) / h_coeff
        if 1000.0 <= est <= 25000.0:
            fbd_samples.append(est)
    return statistics.median(fbd_samples) if fbd_samples else None


def _estimate_crit_from_predicted_normals(
    fight: ParsedFight,
    eng: dict[str, Any],
    force_bonus_damage: float,
    curves: dict[str, Any],
    comp_surge: float,
    crit_cap: float,
    crit_div: float,
    level: int,
    other_tert: float,
    unconstrained_max_tert: float,
) -> Optional[dict[str, Any]]:
    """Fallback Crit Rating from zero-variance crits divided by engine-predicted normal damage.

    Used only when no direct Crit/Normal pairs exist (e.g., 100% crit rate on zero-var abilities
    or disjoint buff states) and Bonus Damage was independently pinned by Adrenal / PS / MS.
    """
    fixed_meta = eng.get("fixed_damage_meta") or {}
    if not fixed_meta or force_bonus_damage <= 0.0:
        return None
    std_h = curves["std_health"]
    skip_pb = frozenset({CRITICAL_SURGE_NAME, MASTERY_SURGE_NAME, POWER_SURGE_NAME}) | set(ADRENAL_POWER.keys()) | AUTOCRIT_BUFFS

    norm_errs_by_ab: dict[str, list[float]] = defaultdict(list)
    for h in fight.hits:
        if h.is_miss or h.is_crit or h.dmg <= 0 or h.ability not in fixed_meta:
            continue
        if skip_pb & set(h.pbuffs.keys()):
            continue
        hm = evaluate_hit_modifiers(eng, h.ability, h.sub30, h.pbuffs, h.tdebuffs)
        if hm is None:
            continue
        meta = fixed_meta[h.ability]
        h_coeff = float(hm.get("coeff") or meta["coeff"])
        h_shp = float(hm.get("shp") or meta["shp"])
        pred = (h_shp * std_h + h_coeff * force_bonus_damage) * hm["mit"] * hm["total_multiplier"]
        if pred > 0.0:
            norm_errs_by_ab[h.ability].append(abs(pred - h.dmg) / h.dmg)

    syn_pairs: list[dict[str, Any]] = []
    for h in fight.hits:
        if h.is_miss or not h.is_crit or h.dmg <= 0 or h.ability not in fixed_meta:
            continue
        if skip_pb & set(h.pbuffs.keys()):
            continue
        n_errs = norm_errs_by_ab.get(h.ability)
        if n_errs and statistics.median(n_errs) > 0.015:
            continue
        hm = evaluate_hit_modifiers(eng, h.ability, h.sub30, h.pbuffs, h.tdebuffs)
        if hm is None:
            continue
        meta = fixed_meta[h.ability]
        h_coeff = float(hm.get("coeff") or meta["coeff"])
        h_shp = float(hm.get("shp") or meta["shp"])
        pred = (h_shp * std_h + h_coeff * force_bonus_damage) * hm["mit"] * hm["total_multiplier"]
        if pred <= 0.0:
            continue
        bc = hm["bonus_crit_modifier"]
        adj_ratio = (h.dmg / pred) - bc
        if 1.45 <= adj_ratio <= 2.10:
            syn_pairs.append({
                "ability": h.ability,
                "ratio": adj_ratio,
                "bonus": bc,
                "n_a": 1,
                "n_b": 1,
            })

    if len(syn_pairs) < 3:
        return None
    clusters = _cluster_ratios(syn_pairs, tol=0.006)
    if not clusters:
        return None
    top_w = max(c["weight"] for c in clusters)
    supported = [c for c in clusters if len(c["pairs"]) >= 3 and c["weight"] >= MIN_CRIT_CLUSTER_SUPPORT * top_w]
    if not supported:
        return None
    best = supported[0]
    vals = [x["ratio"] for x in best["pairs"]]
    if (max(vals) - min(vals)) > 0.015:
        return None
    known_bc = min(x["bonus"] for x in best["pairs"])
    c0_val = (best["median"] + known_bc) - 1.0
    cd_from_rtg = max(0.0, c0_val - 0.50 - comp_surge - known_bc)
    if not (0.0 < cd_from_rtg < crit_cap):
        return None
    rtg = inv_dr(cd_from_rtg, crit_cap, crit_div, level)
    if not math.isfinite(rtg) or (rtg + other_tert) > unconstrained_max_tert:
        return None
    return {
        "c0": c0_val,
        "engine_passive_crit_dmg": known_bc,
        "crit_rating": rtg,
        "crit_pct_from_rtg": cd_from_rtg,
        "n_hits": len(best["pairs"]),
    }


def _estimate_healer_stats(
    fight: ParsedFight,
    eng: Optional[dict[str, Any]],
    level_override: Optional[int],
    relic_proc_override: Optional[float],
    passive_alacrity: float,
    bonus_crit_chance: float,
    has_companion_bonus: bool,
) -> dict[str, Any]:
    """Isolated healer estimation path from `fight.heals` (Crit, Alacrity, Bonus Healing, Zeal check)."""
    heals = [h for h in fight.heals if h.dmg > 0]
    all_heal_abs = {h.ability for h in heals}
    heal_fixed = (eng.get("heal_fixed_meta") or {}) if eng is not None else {}
    bp_zv = set(heal_fixed.keys()) & all_heal_abs
    if bp_zv:
        zero_var = bp_zv
        zero_var_source = "engine_heal_blueprints"
    else:
        zero_var = detect_zero_variance_abilities(heals)
        zero_var_source = "empirical_heal_log" if zero_var else "none"
    target_abs = zero_var if zero_var else all_heal_abs
    used_zv = bool(zero_var)
    is_bp_zv = (zero_var_source == "engine_heal_blueprints")

    # 1. Matched Heal Ratios (per-target via __heal_tgt so target healing-received mods cancel!)
    cn_pairs = _collect_matched_ratios(
        heals, target_abs,
        side_fn=lambda h: "B" if h.is_crit else "A",
        forbid_pbuffs=frozenset({CRITICAL_SURGE_NAME}) | AUTOCRIT_BUFFS | CRITICAL_ADRENAL_NAMES,
        eng=eng, exact_zero_var=is_bp_zv,
    )
    if not used_zv and len(cn_pairs) < 3:
        cn_pairs = []
    base_crit_mult, eng_passive_cd, _ = _pick_crit_cluster(cn_pairs, eng)
    c0: Optional[float] = (base_crit_mult - 1.0) if base_crit_mult is not None else None

    cs_pairs = _collect_matched_ratios(
        heals, target_abs,
        side_fn=lambda h: ("B" if CRITICAL_SURGE_NAME in h.pbuffs else "A") if h.is_crit else None,
        exclude_pbuffs=frozenset({CRITICAL_SURGE_NAME}),
        forbid_pbuffs=AUTOCRIT_BUFFS | CRITICAL_ADRENAL_NAMES,
        eng=eng,
    )
    cs_clusters = _cluster_ratios(cs_pairs, tol=0.004)
    valid_cs = [c for c in cs_clusters if c["median"] > 1.01]
    if len(valid_cs) >= 2:
        top_w = max(c["weight"] for c in valid_cs)
        supp = [c for c in valid_cs if c["weight"] >= MIN_CRIT_CLUSTER_SUPPORT * top_w or len(c["abilities"]) >= 2 or c["count"] >= 3]
        if supp:
            valid_cs = supp
    cs_clean_ratio: Optional[float] = valid_cs[0]["median"] if valid_cs else None

    # Power Surge, Mastery Surge, and Attack Adrenal on heals
    adrenal_used: Optional[str] = None
    adrenal_power = 0.0
    adrenal_ratio: Optional[float] = None
    for adr_name, pwr in ADRENAL_POWER.items():
        if fight.observed_buffs.get(adr_name, 0) > 0:
            ap = _collect_matched_ratios(
                heals, target_abs,
                side_fn=lambda h, b=adr_name: ("B" if b in h.pbuffs else "A") if not h.is_crit else None,
                exclude_pbuffs=frozenset({adr_name}),
                forbid_pbuffs=frozenset({CRITICAL_SURGE_NAME}) | AUTOCRIT_BUFFS | CRITICAL_ADRENAL_NAMES,
                eng=eng,
            )
            acl = [c for c in _cluster_ratios(ap, tol=0.003) if 1.005 <= c["median"] <= 1.060]
            if acl:
                adrenal_used = adr_name
                adrenal_power = pwr
                adrenal_ratio = max(acl, key=lambda c: c["weight"])["median"]
                break

    ps_pairs = _collect_matched_ratios(
        heals, target_abs,
        side_fn=lambda h: ("B" if POWER_SURGE_NAME in h.pbuffs else "A") if not h.is_crit else None,
        exclude_pbuffs=frozenset({POWER_SURGE_NAME}), eng=eng,
    )
    ps_cl = [c for c in _cluster_ratios(ps_pairs, tol=0.003) if 1.025 <= c["median"] <= 1.250]
    ps_ratio: Optional[float] = max(ps_cl, key=lambda c: c["weight"])["median"] if ps_cl else None

    ms_pairs = _collect_matched_ratios(
        heals, target_abs,
        side_fn=lambda h: ("B" if MASTERY_SURGE_NAME in h.pbuffs else "A") if not h.is_crit else None,
        exclude_pbuffs=frozenset({MASTERY_SURGE_NAME}), eng=eng,
    )
    ms_cl = [c for c in _cluster_ratios(ms_pairs, tol=0.003) if 1.025 <= c["median"] <= 1.200]
    ms_clean_ratio: Optional[float] = min(ms_cl, key=lambda c: c["median"])["median"] if ms_cl else None

    comp_surge = 0.01 if has_companion_bonus else 0.0
    inferred_level = level_override if level_override is not None else DEFAULT_LEVEL
    curves = load_level_curves(inferred_level)
    crit_div, crit_cap = curves["crit"]
    stat_budget = load_stat_budget(inferred_level)
    unconstrained_max_tert = max_feasible_tertiary(stat_budget)

    # Relic proc inference
    inferred_relic_proc = relic_proc_override if relic_proc_override is not None else DEFAULT_RELIC_PROC
    level_inference_source = "override" if relic_proc_override is not None else "default_ir380"
    if relic_proc_override is None and c0 is not None and cs_clean_ratio is not None:
        dc_obs_tmp = (cs_clean_ratio - 1.0) * (1.0 + c0)
        best_p, best_e = DEFAULT_RELIC_PROC, float("inf")
        for proc in KNOWN_RELIC_PROCS:
            rs = invert_dr_delta(dc_obs_tmp, proc, crit_cap, crit_div, inferred_level)
            if rs is not None:
                es = abs((c0 - 0.50 - eng_passive_cd - calc_dr(rs, crit_cap, crit_div, inferred_level)) - comp_surge)
                if es < best_e:
                    best_e, best_p = es, proc
        inferred_relic_proc = best_p
        if math.isfinite(best_e):
            level_inference_source = f"log_inferred (surge_err={best_e*100:.3f}%)"

    # Alacrity from GCDs + per-target HoT tick intervals
    eng_passive_alac = eng["passive_alacrity"] if eng is not None else 0.0
    eff_pass_alac = passive_alacrity if passive_alacrity > 0.0 else eng_passive_alac
    heal_only_fight = ParsedFight(
        source_path=fight.source_path, source_format=fight.source_format,
        player_name=fight.player_name, discipline=fight.discipline,
        reported_gear_rating=fight.reported_gear_rating, duration=fight.duration,
        target_name=fight.target_name, target_max_hp=fight.target_max_hp,
        hits=[], heals=heals, ability_casts=fight.ability_casts,
        gcd_histogram=fight.gcd_histogram, observed_buffs=fight.observed_buffs,
        observed_debuffs=fight.observed_debuffs, own_observed_debuffs=fight.own_observed_debuffs,
    )
    alacrity_info = _estimate_alacrity(
        heal_only_fight, curves,
        passive_alacrity=eff_pass_alac,
        base_tick_by_name=(eng["base_tick_by_name"] if eng is not None else None),
        alacrity_buffs=(eng.get("alacrity_buffs") if eng is not None else None),
        off_gcd_abilities=(eng.get("off_gcd_abilities") if eng is not None else None),
    )

    # Critical Rating from heal C0 + Critical Surge DR slope
    crit_rating_est: Optional[float] = None
    crit_from_c0: Optional[float] = None
    crit_from_dr_slope: Optional[float] = None
    crit_pct_from_rtg: Optional[float] = None
    implied_bonus_surge: Optional[float] = None
    crit_method = "none"
    crit_rating_window: Optional[tuple[int, int]] = None

    if c0 is not None:
        crit_from_c0 = inv_dr(max(0.0, c0 - 0.50 - comp_surge - eng_passive_cd), crit_cap, crit_div, inferred_level)
        if cs_clean_ratio is not None:
            dc_obs = (cs_clean_ratio - 1.0) * (1.0 + c0)
            r_slope = invert_dr_delta(dc_obs, inferred_relic_proc, crit_cap, crit_div, inferred_level)
            if r_slope is not None:
                imp_s = c0 - 0.50 - eng_passive_cd - calc_dr(r_slope, crit_cap, crit_div, inferred_level)
                if imp_s >= -0.01:
                    crit_from_dr_slope = r_slope
                    implied_bonus_surge = imp_s
        if crit_from_dr_slope is not None and crit_from_c0 is not None and abs(crit_from_c0 - crit_from_dr_slope) <= 150.0:
            crit_rating_est = 0.5 * (crit_from_c0 + crit_from_dr_slope)
            crit_method = "heal_crit_mult_and_relic_dr_slope"
        elif crit_from_dr_slope is not None:
            crit_rating_est = crit_from_dr_slope
            crit_method = "heal_relic_dr_slope"
        elif crit_from_c0 is not None and math.isfinite(crit_from_c0) and crit_from_c0 <= unconstrained_max_tert:
            crit_rating_est = crit_from_c0
            crit_method = "heal_crit_normal_ratio"
        if crit_rating_est is not None:
            crit_pct_from_rtg = calc_dr(crit_rating_est, crit_cap, crit_div, inferred_level)
            if is_bp_zv and cn_pairs:
                crit_rating_window = compute_crit_rating_window(
                    cn_pairs, c0 - eng_passive_cd, eng, comp_surge, crit_cap, crit_div, inferred_level,
                )

    # Bonus Healing (Force/Tech): +0.17 per Power, +0.14 per Mastery, 0.05 * StandardHealth baseline
    force_bonus_healing: Optional[float] = None
    bonus_healing_method = "none"
    if adrenal_ratio is not None and adrenal_ratio > 1.0:
        eff_bh = (adrenal_power * 0.17) / (adrenal_ratio - 1.0)
        force_bonus_healing = max(0.0, eff_bh - 0.05 * curves["std_health"])
        bonus_healing_method = "heal_attack_adrenal_ratio"
    elif ps_ratio is not None and ps_ratio > 1.0:
        eff_bh = (inferred_relic_proc * 0.17) / (ps_ratio - 1.0)
        force_bonus_healing = max(0.0, eff_bh - 0.05 * curves["std_health"])
        bonus_healing_method = "heal_power_surge_ratio"
    elif ms_clean_ratio is not None and ms_clean_ratio > 1.0:
        eff_bh = (inferred_relic_proc * 1.05 * 0.14) / (ms_clean_ratio - 1.0)
        force_bonus_healing = max(0.0, eff_bh - 0.05 * curves["std_health"])
        bonus_healing_method = "heal_mastery_surge_ratio"
    elif heal_fixed:
        # Direct engine normal-heal fallback when no Power/Mastery Surge or Adrenal contrast exists
        bh_samples: list[float] = []
        skip_bh_buffs = frozenset({POWER_SURGE_NAME, MASTERY_SURGE_NAME}) | frozenset(ADRENAL_POWER.keys())
        for h in heals:
            if h.is_crit or h.ability not in heal_fixed:
                continue
            if any(b in h.pbuffs for b in skip_bh_buffs):
                continue
            meta_h = heal_fixed[h.ability]
            c_h = float(meta_h.get("coeff", 0.0))
            m_h = float(meta_h.get("total_mult", 1.0))
            if c_h > 0.0 and m_h > 0.0:
                bh_val = (float(h.dmg) / m_h - float(meta_h.get("shp", 0.0)) * curves["std_health"]) / c_h
                if 1000.0 <= bh_val <= 30000.0:
                    bh_samples.append(bh_val)
        if len(bh_samples) >= 5:
            force_bonus_healing = statistics.median(bh_samples)
            bonus_healing_method = "engine_normal_heal_direct"

    # Stage 2 healer tertiary check (healers run 0 Accuracy -> all tertiary goes to Crit + Alacrity)
    alac_no_z = alacrity_info.get("rating_no_zeal")
    alac_z = alacrity_info.get("rating_with_zeal")
    lo_b = float(stat_budget["gear_tertiary"]) + 0.55 * (unconstrained_max_tert - float(stat_budget["gear_tertiary"]))
    hi_b = unconstrained_max_tert
    mid_b = 0.5 * (lo_b + hi_b)
    stage2: dict[str, Any] = {
        "tier_tertiary_band": [round(lo_b), round(hi_b)],
        "max_feasible_tertiary": round(hi_b),
        "leaderboard_feasible_no_zeal": None,
        "leaderboard_feasible_with_zeal": None,
        "zeal_inference": "unknown",
        "fortune_inference": "override" if bonus_crit_chance > 0.0 else "not_indicated",
        "tertiary_sum_no_zeal": None,
        "tertiary_sum_with_zeal": None,
        "crit_budget_fallback": None,
        "empirical_crit_fallback": None,
        "discrete_mastery_power": None,
        "joint_build_solver": {"status": "skipped", "reason": "healer_discipline", "candidate_count": 0},
        "engine_build_solver": {"status": "skipped", "reason": "healer_discipline", "candidate_count": 0, "hits_used": 0},
    }
    if crit_rating_est is not None and alac_no_z is not None and alac_z is not None:
        s_no_z = round(crit_rating_est + alac_no_z)
        s_z = round(crit_rating_est + alac_z)
        stage2["tertiary_sum_no_zeal"] = s_no_z
        stage2["tertiary_sum_with_zeal"] = s_z
        f_no_z = is_stat_combination_feasible(0.0, 0.0, s_no_z, stat_budget)
        f_z = is_stat_combination_feasible(0.0, 0.0, s_z, stat_budget)
        stage2["leaderboard_feasible_no_zeal"] = f_no_z
        stage2["leaderboard_feasible_with_zeal"] = f_z
        if s_no_z == s_z:
            stage2["zeal_inference"] = "unknown"
        elif not f_no_z and f_z:
            stage2["zeal_inference"] = "with_zeal_5pct"
        elif f_no_z and s_no_z >= lo_b and s_z < lo_b:
            stage2["zeal_inference"] = "no_zeal"
        elif abs(s_no_z - mid_b) < abs(s_z - mid_b):
            stage2["zeal_inference"] = "likely_no_zeal"
        else:
            stage2["zeal_inference"] = "likely_with_zeal_5pct"

    return {
        "meta": {
            "source_path": fight.source_path,
            "source_format": fight.source_format,
            "player": fight.player_name,
            "discipline": fight.discipline,
            "reported_gear_rating": fight.reported_gear_rating,
            "duration_s": round(fight.duration, 2),
            "total_hits": len(fight.hits),
            "total_heals": len(heals),
            "estimation_mode": "healer_heal_events",
            "zero_variance_abilities": sorted(zero_var),
            "zero_variance_source": zero_var_source,
            "used_zero_variance": used_zv,
            "inferred_level": inferred_level,
            "level_inference_source": level_inference_source,
            "relic_proc_used": inferred_relic_proc,
            "ms_relic_proc_used": inferred_relic_proc,
            "ps_relic_proc_used": inferred_relic_proc,
            "observed_relic_proc": None,
            "adrenal_used": adrenal_used,
            "engine_used": eng is not None,
            "engine_discipline_file": eng["discipline_file"] if eng is not None else None,
            "engine_passive_alacrity_pct": round(eng_passive_alac * 100.0, 2) if eng is not None else 0.0,
            "observed_gear_fqns": eng.get("observed_gear_fqns", []) if eng is not None else [],
            "observed_tree_choices": eng.get("observed_tree_choices", []) if eng is not None else [],
            "inferred_passive_implants": [],
            "inferred_tree_choices": [],
        },
        "crit": {
            "rating": round(crit_rating_est) if crit_rating_est is not None else None,
            "rating_window": list(crit_rating_window) if crit_rating_window is not None else None,
            "rating_from_crit_mult": round(crit_from_c0) if (crit_from_c0 is not None and math.isfinite(crit_from_c0)) else None,
            "rating_from_relic_dr_slope": round(crit_from_dr_slope) if crit_from_dr_slope is not None else None,
            "crit_pct_from_rating": round(crit_pct_from_rtg * 100.0, 2) if crit_pct_from_rtg is not None else None,
            "base_crit_multiplier_pct": round(c0 * 100.0, 3) if c0 is not None else None,
            "engine_passive_crit_dmg_pct": round(eng_passive_cd * 100.0, 2),
            "passive_surge_candidates": [],
            "implied_bonus_surge_pct": round(implied_bonus_surge * 100.0, 3) if implied_bonus_surge is not None else None,
            "sheet_crit_chance_pct": None,
            "autocrit_buff": None,
            "autocrit_ratio": None,
            "pre_autocrit_crit_chance_pct": None,
            "active_bonus_crit_chance_pct": None,
            "sheet_crit_from_supercrit_pct": None,
            "method": crit_method,
            "crit_normal_pairs": len(cn_pairs),
            "critical_surge_pairs": len(cs_pairs),
            "critical_surge_clean_ratio": round(cs_clean_ratio, 5) if cs_clean_ratio is not None else None,
            "critical_surge_super_ratio": None,
        },
        "alacrity": alacrity_info,
        "accuracy": {
            "total_hits": 0,
            "misses": 0,
            "excluded_offhand_misses": 0,
            "miss_pct": 0.0,
            "accuracy_pct_min": 100.0,
            "rating_min": 0,
            "method": "healer_zero_accuracy",
        },
        "offense": {
            "force_tech_bonus_damage": None,
            "bonus_damage_method": "none",
            "force_tech_bonus_healing": round(force_bonus_healing, 1) if force_bonus_healing is not None else None,
            "bonus_healing_method": bonus_healing_method,
            "bonus_damage_multiplier": 1.0,
            "bonus_damage_multiplier_method": "none",
            "mastery_buffed": None,
            "mastery_unbuffed": None,
            "mastery_crit_pct": None,
            "power_plus_force_tech_power": None,
            "power_est": None,
            "power_surge_ratio": round(ps_ratio, 5) if ps_ratio is not None else None,
            "adrenal_ratio": round(adrenal_ratio, 5) if adrenal_ratio is not None else None,
            "mastery_surge_clean_ratio": round(ms_clean_ratio, 5) if ms_clean_ratio is not None else None,
            "mastery_surge_super_ratio": None,
            "mastery_method": "none",
        },
        "stage2_budget_check": stage2,
    }


# ---------------------------------------------------------------------------
# Buffs the game data does not explain (boss mechanics, group buffs), measured inside the fight
# ---------------------------------------------------------------------------
UNKNOWN_BUFF_MIN_EFFECT = 0.008
UNKNOWN_BUFF_TOLERANCE = 0.008
UNKNOWN_BUFF_MIN_HITS = 4
UNKNOWN_BUFF_MIN_AGREEMENT = 0.6
UNKNOWN_BUFF_MAX_COUNT = 8


_PLAYER_CLASS_DIRS = (
    "agent", "bounty_hunter", "jedi_consular", "jedi_knight", "sith_inquisitor", "sith_warrior", "smuggler", "trooper",
)
_OFFENSIVE_STAT_RE = re.compile(r"damage_done|damage_bonus|bonus_damage|critical|att_mastery|att_power|_power|penetration", re.I)


@lru_cache(maxsize=2)
def _class_ability_texts(parsed_dir: str) -> tuple[str, ...]:
    """Raw JSON text of every ability of the player classes (read once per run)."""
    return tuple(
        p.read_text(encoding="utf-8")
        for c in _PLAYER_CLASS_DIRS for p in sorted((Path(parsed_dir) / "abl" / c).rglob("*.json"))
    )


@lru_cache(maxsize=4096)
def _class_buff_damage_sign(parsed_dir: str, name: str) -> Optional[int]:
    """What the game files say a class buff does to damage: 1 raises, -1 lowers, 0 nothing; None = not a class buff."""
    seen = False
    signs: set[int] = set()
    for text in _class_ability_texts(parsed_dir):
        if json.dumps(name) not in text:
            continue
        data = json.loads(text)
        for eff in data.get("effects", []):
            if eff.get("is_hidden") or (eff.get("name") or data.get("name")) != name:
                continue
            seen = True
            for br in eff.get("branches", []):
                for act in br.get("actions", []):
                    stat = str(act.get("stat") or (act.get("ints") or {}).get("stat") or "")
                    if not (stat in _DMG_OR_CRIT_DMG_STAT_KEYS or stat in _CRIT_CHANCE_STAT_KEYS or _OFFENSIVE_STAT_RE.search(stat)):
                        continue
                    amount = act.get("amount_percent") or act.get("amount_min") or (act.get("floats") or {}).get("amount") or 0.0
                    signs.add(-1 if float(amount) < 0.0 else 1)
    if not seen:
        return None
    return 0 if not signs else (signs.pop() if len(signs) == 1 else None)


def measure_unknown_buffs(fight: ParsedFight, eng: dict[str, Any]) -> list[dict[str, Any]]:
    """Damage factor of every buff on the player that the engine does not know, from this fight alone.

    The known modifiers are divided out of every fixed-damage hit. Hits in the same crit and relic-proc state then differ
    only by unknown buffs, so with / without gives the factor directly; no stat has to be assumed. The buff that explains most is taken
    out first, then the rest is measured again, so buffs that merely overlap with it are not blamed as well.
    """
    fixed = eng.get("fixed_damage_meta") or {}
    known = eng.get("_effects_by_name") or {}
    stat_buffs = (
        {CRITICAL_SURGE_NAME, MASTERY_SURGE_NAME, POWER_SURGE_NAME}
        | set(ADRENAL_POWER) | set(CRITICAL_ADRENAL_NAMES) | set(AUTOCRIT_BUFFS) | set(IGNORED_PBUFFS)
        | set(eng.get("crit_chance_buffs") or {})
    )
    hits: list[HitRecord] = []
    value: list[float] = []
    state: list[tuple] = []
    for h in fight.hits:
        if h.is_miss or h.dmg <= 0 or h.ability not in fixed:
            continue
        hm = evaluate_hit_modifiers(
            eng, h.ability, h.sub30, h.pbuffs, h.tdebuffs,
            carried_pbuffs=h.carried_pbuffs, pbuff_ids=h.pbuff_ids, synthetic_effects=h.synthetic_effects,
        )
        coeff = float((hm or {}).get("coeff") or fixed[h.ability]["coeff"])
        scale = float(hm["mit"]) * float(hm["total_multiplier"]) * coeff if hm else 0.0
        if scale <= 0.0:
            continue
        shp = float(hm.get("shp") or fixed[h.ability]["shp"])
        hits.append(h)
        value.append(math.log(h.dmg / scale))
        # Everything known that cannot be divided out: health share, crit terms, relic procs and adrenals
        state.append((
            round(shp / coeff, 3), h.is_crit,
            (round(hm["bonus_crit_modifier"], 4), round(hm["bonus_crit_chance"], 4)) if h.is_crit else None,
            tuple(sorted(stat_buffs & set(h.pbuffs))),
        ))
    features = [
        {(b, n) for b, n in h.pbuffs.items() if b not in stat_buffs and b.lower() not in known} for h in hits
    ]
    counts = Counter(f for fs in features for f in fs)
    signs = {
        f: _class_buff_damage_sign(eng["_parsed_dir"], f[0]) for f, n in counts.items()
        if UNKNOWN_BUFF_MIN_HITS <= n <= len(hits) - UNKNOWN_BUFF_MIN_HITS
    }
    candidates = sorted(f for f, sign in signs.items() if sign != 0)
    if not candidates:
        return []
    cells: dict[tuple, list[int]] = defaultdict(list)
    for i, key in enumerate(state):
        cells[key].append(i)
    groups = [ix for ix in cells.values() if len(ix) >= 2]

    def _spread() -> float:
        total = 0.0
        for ix in groups:
            mid = statistics.median(value[i] for i in ix)
            total += sum(min(abs(value[i] - mid), 0.05) for i in ix)
        return total

    found: list[dict[str, Any]] = []
    while len(found) < UNKNOWN_BUFF_MAX_COUNT:
        before = _spread()
        best: Optional[tuple[float, tuple[str, int], float, int]] = None
        for feat in candidates:
            if any(f["name"] == feat[0] and f["stacks"] == feat[1] for f in found):
                continue
            diffs: list[tuple[float, int]] = []
            for ix in groups:
                on = [value[i] for i in ix if feat in features[i]]
                off = [value[i] for i in ix if not any(b == feat[0] for b, _ in features[i])]
                if on and off:
                    mid = statistics.median(off)
                    # At most as many votes as hits without the buff to compare against
                    diffs += [(v - mid, 1) for v in sorted(on)[:: max(1, math.ceil(len(on) / len(off)))]]
            weight = sum(w for _, w in diffs)
            if weight < UNKNOWN_BUFF_MIN_HITS:
                continue
            effect = statistics.median(d for d, _ in diffs)
            agree = sum(w for d, w in diffs if abs(d - effect) <= max(UNKNOWN_BUFF_TOLERANCE, 0.15 * abs(effect)))
            if abs(effect) < UNKNOWN_BUFF_MIN_EFFECT or agree < UNKNOWN_BUFF_MIN_AGREEMENT * weight:
                continue
            if signs[feat] is not None and signs[feat] * effect < 0.0:
                continue
            on_all = [i for i in range(len(hits)) if feat in features[i]]
            for i in on_all:
                value[i] -= effect
            gain = before - _spread()
            for i in on_all:
                value[i] += effect
            if best is None or gain > best[0]:
                best = (gain, feat, effect, weight)
        # The gain has to be more than the odd hit: at least the buff's own size on the hits that proved it.
        if best is None or best[0] < 0.5 * UNKNOWN_BUFF_MIN_HITS * abs(best[2]):
            break
        _, feat, effect, weight = best
        for i, fs in enumerate(features):
            if feat in fs:
                value[i] -= effect
        found.append({
            "name": feat[0], "stacks": feat[1], "factor": round(math.exp(effect), 4),
            "hits_with": counts[feat], "hits_compared": weight,
        })
    return found


def remove_unknown_buffs(fight: ParsedFight, buffs: list[dict[str, Any]]) -> ParsedFight:
    """Copy of the fight with the measured factors divided out of every hit (the original stays as logged)."""
    factors = {(b["name"], b["stacks"]): float(b["factor"]) for b in buffs}
    out: list[HitRecord] = []
    for h in fight.hits:
        on = [k for k in h.pbuffs.items() if k in factors]
        if on:
            scale = math.prod(factors[k] for k in on)
            gone = {b for b, _ in on}
            h = replace(
                h, dmg=round(h.dmg / scale), raw_dmg=round(h.raw_dmg / scale),
                pbuffs={b: n for b, n in h.pbuffs.items() if b not in gone},
            )
        out.append(h)
    return replace(fight, hits=out)


# ---------------------------------------------------------------------------
# Hidden setup search: rule out what the log would have shown, then brute-force what is left
# ---------------------------------------------------------------------------
# A slot is only decided when the best setup beats every rival by SETUP_MIN_RATIO x the fit's own error level and that
# error level (chi2 per degree of freedom) is at most SETUP_MAX_MISFIT. Measured on 154 real player fights (2026-12-29):
# the known talent was never thrown out in 64 tests; of 64 talents planted into real hits 12 were found, 1 was dropped.
SETUP_MIN_RATIO = 6.0
SETUP_MAX_MISFIT = 6.0
SETUP_MAX_COMBOS = 400
# An effect that must show in the log counts as absent after this many chances (and < 0.1% odds of no proc).
SETUP_MIN_CHANCES = 3
SETUP_MAX_MISS_ODDS = 0.001
# Hits above this passive crit chance may supercrit; they are left out of the crit evidence for every setup alike.
SETUP_MAX_BONUS_CC = 0.30
SETUP_REL_FLOOR = 0.006
# Average main-hand damage of the level 85 IR 380 weapon, used as a soft guide (+-10%) for the fitted weapon damage.
SETUP_WEAPON_AVG = 3951.0
_SETUP_EXTERNAL_BUFFS = frozenset({"Bloodthirst", "Inspiration", "Unlimited Power"})


def _load_parsed_ability(eng: dict[str, Any], fqn: str) -> Optional[dict[str, Any]]:
    """Reads one parsed ability / talent JSON (cached per engine context)."""
    cache = eng.setdefault("_parsed_json_cache", {})
    if fqn not in cache:
        p = Path(eng["_parsed_dir"]) / Path(*fqn.split("."))
        p = p.parent / (p.name + ".json")
        try:
            cache[fqn] = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache[fqn] = None
    return cache[fqn]


def _loaded_blueprints(eng: dict[str, Any]) -> list[Any]:
    """Every distinct blueprint loaded on the engine player."""
    player = eng["_player"]
    seen: dict[int, Any] = {}
    for item in list(player.ability_db.values()) + list(player.passive_db.values()):
        bp = getattr(item, "blueprint", item)
        seen.setdefault(id(bp), bp)
    return list(seen.values())


def _must_log_rules(data: Optional[dict[str, Any]]) -> list[tuple[dict[str, Any], float, frozenset[str]]]:
    """(trigger, proc chance, log names) for effects of a passive that have to appear in the log once triggered.

    Anything with a condition, an unusual trigger or a second target is skipped: a skipped rule only means the
    option stays on the list.
    """
    rules: list[tuple[dict[str, Any], float, frozenset[str]]] = []
    if not data or data.get("type") != "passive" or data.get("conditions"):
        return rules
    effects = {e.get("number"): e for e in data.get("effects", [])}

    def _names(eff: dict[str, Any]) -> tuple[set[str], bool]:
        """Names the called effect writes, and whether it is written on the player (a buff)."""
        if eff.get("conditions") or eff.get("is_hidden"):
            return set(), False
        slot = eff.get("slot_type")
        if slot not in ("conSlotEffectPositive", "conSlotEffectNegative") or not eff.get("name"):
            return set(), False
        out = {str(eff["name"]).lower()}
        for br in eff.get("branches", []):
            if br.get("conditions") or any(str(o.get("type", "")).startswith("aoe") for o in br.get("target_overrides") or []):
                continue
            if any(t.get("trigger") == "on_apply" for t in br.get("triggers", [])) and any(
                a.get("action_type") == "damage" for a in br.get("actions", [])
            ):
                return out | {str(data.get("name", "")).lower()}, False
        return (out, slot == "conSlotEffectPositive") if float(eff.get("duration") or 0.0) > 0.0 else (set(), False)

    for eff in effects.values():
        if not eff.get("entry") or eff.get("conditions"):
            continue
        for br in eff.get("branches", []):
            if br.get("conditions"):
                continue
            names: set[str] = set()
            on_self = True
            for act in br.get("actions", []):
                if act.get("action_type") == "call_effect" and not act.get("conditions") and act.get("effect") in effects:
                    nm, is_self = _names(effects[act["effect"]])
                    if nm:
                        names |= nm
                        on_self = on_self and is_self
            if not names:
                continue
            for trig in br.get("triggers", []):
                kind = trig.get("trigger")
                if set(trig) - {"trigger", "ints", "floats", "tags", "intervals", "effResults"}:
                    continue
                if trig.get("effResults") not in (None, ["effResultCrit"]):
                    continue
                floats = trig.get("floats") or {}
                chance = float(floats.get("proc_chance_percent", 100.0))
                if set(floats) - {"proc_chance_percent"} or not 0.0 < chance <= 100.0:
                    continue
                ints = trig.get("ints") or {}
                if kind in ("on_damage_dealt", "on_pre_damage_dealt"):
                    # 5 / 1 / 1 = any damage type, weapon and spell type
                    if (ints.get("damage_type"), ints.get("weapon_mode"), ints.get("spell_type")) != (5, 1, 1):
                        continue
                elif kind in ("on_ability_post_activate", "on_ability_activate"):
                    # A cast may go to another target than the parsed one, so only a buff on the player counts.
                    if not on_self:
                        continue
                else:
                    continue
                rules.append((trig, chance / 100.0, frozenset(names)))
    return rules


def eliminate_unlogged_options(fight: ParsedFight, eng: dict[str, Any]) -> list[dict[str, Any]]:
    """For each slot the log does not name, drops the options that would have been logged.

    Returns [{"slot", "choices", "ruled_out"}] for the open skill-tree tiers and, if no tactical was seen, "tactical".
    """
    names = {str(k).lower() for k in fight.observed_buffs} | {str(k).lower() for k in fight.observed_debuffs}
    names |= {str(k).lower() for k in (fight.own_observed_debuffs or {})}
    hits: Counter = Counter()
    crits: Counter = Counter()
    casts: Counter = Counter(a.lower() for _, a in fight.ability_casts)
    for h in fight.hits:
        names |= {b.lower() for b in h.pbuffs}
        if not h.is_miss and h.dmg > 0:
            hits[h.ability.lower()] += 1
            crits[h.ability.lower()] += int(h.is_crit)
    names |= set(hits) | set(casts) | {h.ability.lower() for h in fight.heals}

    # Tags every damage effect behind a log name shares, and the abilities behind a cast name
    hit_tags: dict[str, set[str]] = {}
    cast_fqns: dict[str, set[str]] = defaultdict(set)
    fqn_tags: dict[str, set[str]] = {}
    for bp in _loaded_blueprints(eng):
        fqn = str(getattr(bp, "fqn", "") or "")
        bp_name = str(getattr(bp, "name", "") or "").lower()
        bp_tags = set(getattr(bp, "tags", ()) or ())
        if getattr(bp, "type", None) == "active":
            cast_fqns[bp_name].add(fqn)
            fqn_tags[fqn] = bp_tags
        for eff in _blueprint_effects(bp):
            if not any(
                _action_get(a, "action_type", None) == "damage"
                for br in (getattr(eff, "branches", []) or []) for a in (getattr(br, "actions", []) or [])
            ):
                continue
            tags = bp_tags | set(getattr(eff, "tags", ()) or ()) | {fqn}
            for nm in {bp_name, str(getattr(eff, "name", "") or "").lower()} - {""}:
                hit_tags[nm] = (hit_tags[nm] & tags) if nm in hit_tags else set(tags)

    def _chances(trig: dict[str, Any]) -> int:
        tags = set(trig.get("tags") or [])
        if "damage" in trig["trigger"]:
            src = crits if trig.get("effResults") else hits
            return sum(n for a, n in src.items() if tags & hit_tags.get(a, set()))
        spec = (trig.get("ints") or {}).get("ability_spec")
        if isinstance(spec, str):
            return sum(n for a, n in casts.items() if cast_fqns.get(a) == {spec})
        return sum(n for a, n in casts.items() if cast_fqns.get(a) and all(tags & fqn_tags[f] for f in cast_fqns[a]))

    def _why_ruled_out(fqns: list[str]) -> Optional[str]:
        for fqn in fqns:
            for trig, chance, shown in _must_log_rules(_load_parsed_ability(eng, fqn)):
                if shown & names:
                    continue
                n = _chances(trig)
                if n >= SETUP_MIN_CHANCES and (1.0 - chance) ** n < SETUP_MAX_MISS_ODDS:
                    return f"{n} chances, never logged"
        return None

    slots = [(t["tier"], t["choices"]) for t in eng.get("unresolved_tree_tiers") or []]
    if eng.get("candidate_tacticals"):
        slots.append(("tactical", eng["candidate_tacticals"]))
    out: list[dict[str, Any]] = []
    for slot, choices in slots:
        left, ruled = [], []
        for ch in choices:
            why = _why_ruled_out(ch["fqns"])
            if why:
                ruled.append({"name": ch["name"], "reason": why})
            else:
                left.append(ch)
        # All ruled out = our idea of the slot is wrong, so nothing is claimed about it.
        out.append({"slot": slot, "choices": left or list(choices), "ruled_out": ruled if left else []})
    return out


class _SetupEvidence:
    """Average hit, crit size and crit rate of every ability, scored against a setup's modifiers.

    Bonus Damage, weapon damage, the crit multiplier and the crit chance are fitted anew for each setup, so a talent is
    only credited for what those four numbers cannot explain.
    """

    def __init__(self, fight: ParsedFight, eng: dict[str, Any], curves: dict[str, Any], budget: dict[str, Any]) -> None:
        self.eng = eng
        self.std_health = float(curves["std_health"])
        self.ftp_bd = 0.23 * float(budget.get("max_force_tech_power", 0.0) or 0.0)
        self.mastery_mult = mastery_mult(budget)
        formulas = self._damage_formulas()
        known = eng.get("_effects_by_name") or {}
        crit_procs = {CRITICAL_SURGE_NAME} | set(CRITICAL_ADRENAL_NAMES)
        raid_prefixes = tuple(p for p, _ in _RAID_DEBUFF_PREFIX_TO_CANONICAL)
        grouped: dict[tuple, tuple[list[int], list[int]]] = defaultdict(lambda: ([], []))
        for h in fight.hits:
            if h.is_miss or h.dmg <= 0 or h.ability not in formulas or _SETUP_EXTERNAL_BUFFS & set(h.pbuffs):
                continue
            crit_proc = bool(crit_procs & set(h.pbuffs))
            if crit_proc and h.is_crit:
                continue
            pb = tuple(sorted((k, v) for k, v in h.pbuffs.items() if k.lower() in known and k not in ADRENAL_POWER))
            td = tuple(sorted((k, v) for k, v in h.tdebuffs.items() if k.lower() in known or k.startswith(raid_prefixes)))
            procs = (
                MASTERY_SURGE_NAME in h.pbuffs,
                POWER_SURGE_NAME in h.pbuffs,
                sum(p for n, p in ADRENAL_POWER.items() if n in h.pbuffs),
            )
            key = (h.ability, h.sub30, pb, td, h.carried_pbuffs, h.pbuff_ids, h.synthetic_effects, procs, crit_proc)
            grouped[key][int(h.is_crit)].append(h.dmg)
        # Off-hand hits share the main-hand log name but are only a few percent of its size.
        top: Counter = Counter()
        for key, (normals, crits) in grouped.items():
            top[key[0]] = max([top[key[0]], *normals, *crits])
        self.groups: list[tuple[tuple, tuple, list[int], list[int]]] = []
        for key, (normals, crits) in grouped.items():
            formula = formulas[key[0]]
            if formula[0] in (1, 2):
                cut = 0.15 * top[key[0]]
                normals, crits = [v for v in normals if v >= cut], [v for v in crits if v >= cut]
            self.groups.append((key, formula, normals, crits))
        spread: dict[str, list[float]] = defaultdict(list)
        for key, _, normals, crits in self.groups:
            for vals in (normals, crits):
                if len(vals) >= 3:
                    mean = statistics.mean(vals)
                    spread[key[0]] += [(v / mean - 1.0) * math.sqrt(len(vals) / (len(vals) - 1)) for v in vals]
        self.rel_sd = {
            a: max(0.002, math.sqrt(sum(x * x for x in v) / len(v))) for a, v in spread.items() if len(v) >= 5
        }
        self.base = self._modifiers()
        self.base_mult = self._bd_mult()
        # A few unlike states per ability (first, most / fewest buffs, most debuffs, execute range), tried before all
        by_ability: dict[str, list[int]] = defaultdict(list)
        for i, (key, *_) in enumerate(self.groups):
            if self.base[i] is not None:
                by_ability[key[0]].append(i)
        self.by_ability = dict(by_ability)
        self.samples = {
            a: sorted({
                ix[0],
                max(ix, key=lambda i: len(self.groups[i][0][2])),
                min(ix, key=lambda i: len(self.groups[i][0][2])),
                max(ix, key=lambda i: len(self.groups[i][0][3])),
                max(ix, key=lambda i: self.groups[i][0][1]),
            })
            for a, ix in self.by_ability.items()
        }

    def _damage_formulas(self) -> dict[str, tuple[int, float, float, bool, float]]:
        """log name -> (attack type, coefficient, average health part, varies, weapon part) for one-formula abilities."""
        found: dict[str, set[tuple[int, float, float, bool, float]]] = defaultdict(set)
        for bp in _loaded_blueprints(self.eng):
            bp_name = str(getattr(bp, "name", "") or "")
            for eff in _blueprint_effects(bp):
                for br in getattr(eff, "branches", []) or []:
                    for act in getattr(br, "actions", []) or []:
                        if _action_get(act, "action_type", None) != "damage" or _action_get(act, "hand", "main") == "off":
                            continue
                        num = {
                            k: float(_action_get(act, k, 0.0) or 0.0) for k in ("coeff", "shp_min", "shp_max", "amp")
                        }
                        formula = (
                            int(_action_get(act, "attack_type", 1) or 1),
                            round(num["coeff"], 5),
                            round(0.5 * (num["shp_min"] + num["shp_max"]), 6),
                            abs(num["shp_max"] - num["shp_min"]) > 1e-6,
                            round(num["amp"], 5),
                        )
                        for nm in {str(getattr(eff, "name", "") or "") or bp_name, bp_name}:
                            found[nm].add(formula)
        out = {n: next(iter(v)) for n, v in found.items() if n and len(v) == 1}
        # Fixed-damage abilities may have several branches: evaluate_hit_modifiers returns the active one per hit.
        for n, meta in (self.eng.get("fixed_damage_meta") or {}).items():
            out[n] = (3, float(meta["coeff"]), float(meta["shp"]), False, 0.0)
        return {n: f for n, f in out.items() if f[1] > 0.0 or f[4] > -1.0}

    def _bd_mult(self) -> float:
        return float(self.eng["_player"].stats.get(self.eng.get("_mult_key"), 1.05) or 1.05)

    def _modifiers(self, which: Optional[list[int]] = None) -> list[Optional[tuple]]:
        out: list[Optional[tuple]] = []
        for i in range(len(self.groups)) if which is None else which:
            ability, sub30, pb, td, carried, ids, synthetic, _, _ = self.groups[i][0]
            hm = evaluate_hit_modifiers(
                self.eng, ability, sub30, dict(pb), dict(td),
                carried_pbuffs=carried, pbuff_ids=ids, synthetic_effects=synthetic,
            )
            factor = float(hm["mit"]) * float(hm["total_multiplier"]) if hm else 0.0
            out.append(
                (factor, float(hm["bonus_crit_modifier"]), float(hm["bonus_crit_chance"]), hm.get("coeff"), hm.get("shp"))
                if hm and factor > 0.0 else None
            )
        return out

    def option_change(self, fqns: list[str]) -> Optional[tuple]:
        """Per-group (damage factor, crit size, crit chance) change + Bonus Damage factor, or None if nothing changes."""
        effects: dict[str, Any] = {}
        for fqn in fqns:
            effects.update(_load_tree_choice_passive_effects(self.eng, [fqn])["effects"] or {})
        if not effects:
            return None
        unchanged = (1.0, 0.0, 0.0)

        def _changes(which: list[int]) -> dict[int, tuple[float, float, float]]:
            found = {}
            for i, m in zip(which, self._modifiers(which)):
                b = self.base[i]
                if m and b:
                    diff = (round(m[0] / b[0], 4), round(m[1] - b[1], 4), round(m[2] - b[2], 4))
                    if abs(diff[0] - 1.0) >= 1e-3 or abs(diff[1]) >= 1e-3 or abs(diff[2]) >= 1e-3:
                        found[i] = diff
            return found

        def _run() -> tuple[dict[int, tuple[float, float, float]], float]:
            hit = _changes([i for ix in self.samples.values() for i in ix])
            touched = {self.groups[i][0][0] for i in hit}
            return _changes([i for a in touched for i in self.by_ability[a]]), self._bd_mult()

        changed, mult = _eval_with_choice_effects(self.eng, effects, _run)
        change = tuple(changed.get(i, unchanged) for i in range(len(self.groups)))
        bd_factor = round(mult / self.base_mult, 4)
        if abs(bd_factor - 1.0) < 1e-3 and not changed:
            return None
        return change, bd_factor

    def score(self, changes: list[Optional[tuple]]) -> Optional[tuple[float, float]]:
        """(score, misfit) of a setup: lower score = better explanation; misfit = chi2 per degree of freedom.

        Every setup is judged on the same hits: which groups count depends on the unchanged modifiers only.
        """
        mult = self.base_mult
        for ch in changes:
            mult *= ch[1] if ch else 1.0
        normals: list[tuple[float, float, float, float]] = []  # (value - known part, coeff, weapon share, sigma)
        crits: list[tuple[float, float, float, float, float, float]] = []
        rates: list[tuple[int, int, float]] = []
        has_weapon = False
        for i, ((ability, *_, procs, crit_proc), formula, n_vals, c_vals) in enumerate(self.groups):
            base = self.base[i]
            if base is None:
                continue
            factor, crit_add, cc_add = base[0], base[1], base[2]
            for ch in changes:
                if ch:
                    factor *= ch[0][i][0]
                    crit_add += ch[0][i][1]
                    cc_add += ch[0][i][2]
            attack_type, coeff, shp, varies, amp = formula
            coeff, shp = float(base[3] or coeff), float(base[4] or shp)
            is_weapon = attack_type in (1, 2)
            has_weapon = has_weapon or is_weapon
            rel = self.rel_sd.get(ability) or (0.10 if (is_weapon or varies) else 0.004)
            proc_bd = 0.20 * DEFAULT_RELIC_PROC * self.mastery_mult * procs[0] + 0.23 * DEFAULT_RELIC_PROC * procs[1] + 0.23 * procs[2]
            known = shp * self.std_health + coeff * (proc_bd - (self.ftp_bd if is_weapon else 0.0)) * mult
            weapon = (1.0 + amp) if is_weapon else 0.0
            if n_vals:
                val = statistics.mean(n_vals) / factor
                normals.append((val - known, coeff, weapon, val * math.hypot(rel / math.sqrt(len(n_vals)), SETUP_REL_FLOOR)))
            if base[2] <= SETUP_MAX_BONUS_CC:
                if c_vals:
                    sig = 1.8 * math.hypot(rel / math.sqrt(len(c_vals)), SETUP_REL_FLOOR)
                    crits.append((statistics.mean(c_vals) / factor, known, coeff, weapon, crit_add, sig))
                if not crit_proc:
                    rates.append((len(c_vals), len(n_vals), cc_add))
        if len(normals) < 3:
            return None
        if has_weapon:
            normals.append((SETUP_WEAPON_AVG, 0.0, 1.0, 0.10 * SETUP_WEAPON_AVG))

        # Bonus Damage and weapon damage: least squares, with far-off groups weighted down
        weights = [1.0] * len(normals)
        bonus = weapon_dmg = 0.0
        resid: list[float] = []
        for _ in range(8):
            cc = cw = ww = cy = wy = 0.0
            for (y, c, w, sig), wt in zip(normals, weights):
                wt = wt / (sig * sig)
                cc += wt * c * c
                cw += wt * c * w
                ww += wt * w * w
                cy += wt * c * y
                wy += wt * w * y
            det = cc * ww - cw * cw
            if ww > 0.0 and det > 1e-9 * cc * ww:
                bonus, weapon_dmg = (cy * ww - cw * wy) / det, (cc * wy - cw * cy) / det
            else:
                bonus, weapon_dmg = (cy / cc if cc > 0.0 else 0.0), 0.0
            resid = [(y - c * bonus - w * weapon_dmg) / sig for y, c, w, sig in normals]
            weights = [1.0 / max(1.0, abs(z) / 2.0) for z in resid]
        chi2 = sum(min(z * z, 25.0) for z in resid)

        # Crit multiplier: one shared value
        sizes = [
            (val / (known + c * bonus + w * weapon_dmg) - 1.0 - add, sig)
            for val, known, c, w, add, sig in crits if known + c * bonus + w * weapon_dmg > 0.0
        ]
        if sizes:
            shared = statistics.median(x for x, _ in sizes)
            for _ in range(6):
                wts = [1.0 / (sig * sig) / max(1.0, abs(x - shared) / sig / 2.0) for x, sig in sizes]
                shared = sum(w * x for w, (x, _) in zip(wts, sizes)) / sum(wts)
            chi2 += sum(min(((x - shared) / sig) ** 2, 25.0) for x, sig in sizes)

        # Crit chance: one shared value, scored by how likely the crit counts are
        log_like = 0.0
        if rates:
            log_like = max(
                sum(
                    k * math.log(p) + n * math.log(1.0 - p)
                    for k, n, p in ((k, n, min(0.995, base_cc / 100.0 - 0.05 + add)) for k, n, add in rates)
                )
                for base_cc in range(20, 71)
            )
        return chi2 - 2.0 * log_like, chi2 / max(1, len(normals) + len(sizes) - 3)


def search_hidden_setup(
    fight: ParsedFight,
    eng: dict[str, Any],
    curves: dict[str, Any],
    budget: dict[str, Any],
    known: Optional[dict[str, list[str]]] = None,
) -> dict[str, Any]:
    """Elimination first, then a brute-force search over all open tiers, the tactical and hidden implants together.

    `known` maps a slot to the FQNs another check already settled. Never guesses: a slot is "found" only when one
    option is left; otherwise every option that still fits is listed.
    """
    known = known or {}
    slots = eliminate_unlogged_options(fight, eng)
    evidence = _SetupEvidence(fight, eng, curves, budget)

    # Options with the same effect on every hit cannot be told apart, so they are tried once, as one class.
    classes: list[tuple[str, list[tuple[Optional[tuple], list[dict[str, Any]]]]]] = []
    implants = [
        {"name": " + ".join(i["name"] for i in combo) or "none", "fqns": [i["fqn"] for i in combo]}
        for combo in _build_passive_implant_combos(eng)
    ]
    for slot, choices in [(s["slot"], s["choices"]) for s in slots] + [("implants", implants)]:
        if slot in known:
            choices = [c for c in choices if c["fqns"] == known[slot]] or choices
        by_change: dict[Optional[tuple], list[dict[str, Any]]] = {}
        for ch in choices:
            by_change.setdefault(evidence.option_change(ch["fqns"]), []).append(ch)
        classes.append((slot, list(by_change.items())))
    active = [(slot, cls) for slot, cls in classes if len(cls) > 1]

    scores: dict[tuple[int, ...], Optional[tuple[float, float]]] = {}

    def _try(ix: tuple[int, ...]) -> float:
        if ix not in scores:
            scores[ix] = evidence.score([cls[i][0] for (_, cls), i in zip(active, ix)])
        res = scores[ix]
        return res[0] if res is not None else math.inf

    def _climb(ix: tuple[int, ...], fixed: int = -1) -> tuple[int, ...]:
        """Changes one slot at a time until nothing improves (slot `fixed` stays)."""
        for _ in range(4):
            start = ix
            for j, (_, cls) in enumerate(active):
                if j != fixed:
                    ix = min((ix[:j] + (q,) + ix[j + 1:] for q in range(len(cls))), key=_try)
            if ix == start:
                break
        return ix

    combos = math.prod(len(cls) for _, cls in active)
    if active and combos <= SETUP_MAX_COMBOS:
        for ix in itertools.product(*(range(len(cls)) for _, cls in active)):
            _try(ix)
    elif active:
        top = _climb((0,) * len(active))
        for j, (_, cls) in enumerate(active):
            for q in range(len(cls)):
                _climb(top[:j] + (q,) + top[j + 1:], fixed=j)
    valid = {ix: s for ix, s in scores.items() if s is not None}
    best = min(valid, key=lambda ix: valid[ix][0]) if valid else None
    misfit = valid[best][1] if best is not None else None
    usable = misfit is not None and misfit <= SETUP_MAX_MISFIT
    margin = SETUP_MIN_RATIO * max(1.0, misfit) if misfit is not None else math.inf

    report: list[dict[str, Any]] = []
    ruled_by_slot = {s["slot"]: s["ruled_out"] for s in slots}
    active_ix = {slot: j for j, (slot, _) in enumerate(active)}
    for slot, cls in classes:
        left = [ch for _, chs in cls for ch in chs]
        by_hits: list[str] = []
        if usable and slot in active_ix:
            j = active_ix[slot]
            lead = [min((s[0] for ix, s in valid.items() if ix[j] == q), default=math.inf) - valid[best][0] for q in range(len(cls))]
            left = [ch for q, (_, chs) in enumerate(cls) if lead[q] < margin for ch in chs]
            by_hits = [ch["name"] for q, (_, chs) in enumerate(cls) if lead[q] >= margin for ch in chs]
        report.append({
            "slot": slot,
            "status": "settled_elsewhere" if slot in known else ("found" if len(left) == 1 else "open"),
            "fits": [ch["name"] for ch in left],
            "fqns": list(left[0]["fqns"]) if len(left) == 1 else [],
            "ruled_out_by_log": ruled_by_slot.get(slot, []),
            "ruled_out_by_hits": by_hits,
            "testable": slot in active_ix,
        })
    return {
        "setups_possible": combos if active else 1,
        "setups_tried": len(scores),
        "misfit": round(misfit, 2) if misfit is not None else None,
        "hits_usable": usable,
        "slots": report,
    }


def _cluster_support(cluster: dict[str, Any]) -> tuple[bool, int]:
    """Two pairs that agree beat a single pair, however many hits that one has on one side."""
    return cluster["count"] >= 2, cluster["weight"]


def _proc_gain(pbuffs: dict[str, int]) -> float:
    """Bonus Damage (before the % multiplier) that the active relic procs and adrenals add."""
    gain = 0.20 * DEFAULT_RELIC_PROC * 1.05 if MASTERY_SURGE_NAME in pbuffs else 0.0
    gain += 0.23 * DEFAULT_RELIC_PROC if POWER_SURGE_NAME in pbuffs else 0.0
    return gain + 0.23 * sum(p for name, p in ADRENAL_POWER.items() if name in pbuffs)


def _against_plain_hits(pairs: list[dict[str, Any]], gain: float) -> list[dict[str, Any]]:
    """With / without pairs of one proc, as if no other proc had been active.

    A second relic raises the hit on both sides, so the same gain looks smaller and the base (Bonus Damage) larger by
    exactly that relic. Pairs without another proc are used alone when there are any; otherwise its share is taken out.
    """
    plain = [p for p in pairs if _proc_gain(p["pbuffs"]) == 0.0]
    if any(1.0 + 0.3 * PROC_MAX_GAIN * gain / 1377.0 < p["ratio"] <= 1.0 + PROC_MAX_GAIN for p in plain):
        return plain
    out = []
    for p in pairs:
        if p["ratio"] > 1.0:
            base = gain / (p["ratio"] - 1.0) - _proc_gain(p["pbuffs"])
            if base > 0.0:
                out.append({**p, "ratio": 1.0 + gain / base})
    return out


def _operations_mastery_perk(
    ms_ratio: float,
    ps_ratio: Optional[float],
    adrenal: Optional[tuple[float, float]],
    budget: dict[str, Any],
    bd_mult: float,
) -> float:
    """Extra Mastery bonus (0.04 / 0.06 / 0.08) from the Operations or Flashpoint Mastery guild perk, else 0.

    The perk is hidden. Each relic / adrenal gain is its own Bonus Damage divided by the same base, so Mastery Surge
    against Power Surge or an adrenal gives the factor on Mastery. A weaker power relic would look the same: the base
    must be one that full gear has, and with both sources they have to agree.
    """
    proc = DEFAULT_RELIC_PROC
    bases = []
    if ps_ratio is not None:
        bases.append(0.23 * proc / (ps_ratio - 1.0))
    if adrenal is not None:
        bases.append(0.23 * adrenal[1] / (adrenal[0] - 1.0))
    if not bases or max(bases) > 1.01 * min(bases):
        return 0.0
    lowest = (
        0.20 * (float(budget["gear_mastery"]) + float(budget["base_mastery"])) * 1.05
        + 0.23 * (
            float(budget["gear_power"]) + float(budget["base_power"]) + float(budget.get("max_force_tech_power", 0.0) or 0.0)
            + int(budget.get("augment_slots", 14) or 14) * min(float(a["power"]) for a in budget["augments"].values())
        )
        + 0.1 * load_level_curves(DEFAULT_LEVEL)["std_health"] / bd_mult
    )
    if bases[0] < 0.995 * lowest:
        return 0.0
    factor = (ms_ratio - 1.0) * bases[0] / (0.20 * proc)
    return next((p for p in OPERATIONS_MASTERY_PERKS if abs(factor - 1.05 - p) <= OPERATIONS_MASTERY_TOLERANCE), 0.0)


def estimate_stats(
    fight: ParsedFight,
    level_override: Optional[int] = None,
    relic_proc_override: Optional[float] = None,
    passive_alacrity: float = 0.0,
    bonus_crit_chance: float = 0.0,
    has_companion_bonus: bool = True,
    use_engine: bool = True,
    _extra_tree_fqns: Optional[list[str]] = None,
    _extra_gear_fqns: Optional[list[str]] = None,
    _unknown_buffs: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Runs Stage 1 (direct log inversion + optional SwtorSim engine context) + Stage 2 (soft budget check)."""
    all_abilities = {h.ability for h in fight.hits if not h.is_miss and h.dmg > 0}

    # Load SwtorSim engine blueprints first so exact fixed-damage abilities (shp_min == shp_max) are known upfront
    eng = (
        build_engine_context(
            fight, level=level_override or 85, extra_tree_fqns=_extra_tree_fqns, extra_gear_fqns=_extra_gear_fqns
        )
        if use_engine
        else None
    )
    if eng is not None:
        _synthesize_hidden_and_transition_effects(fight, eng)
    # Boss and group buffs the engine does not know: measured inside this fight and taken out of every hit.
    # With / without cannot tell "+11% with it" from "-10% without it", so legal gear decides: if only the untouched
    # hits match an IR 380 build, they are kept.
    unknown_buffs: list[dict[str, Any]] = list(_unknown_buffs or [])
    if eng is not None and _unknown_buffs is None:
        unknown_buffs = measure_unknown_buffs(fight, eng)
        if unknown_buffs:
            def _run(which: ParsedFight, buffs: list[dict[str, Any]]) -> tuple[dict[str, Any], bool]:
                res = estimate_stats(
                    which,
                    level_override=level_override,
                    relic_proc_override=relic_proc_override,
                    passive_alacrity=passive_alacrity,
                    bonus_crit_chance=bonus_crit_chance,
                    has_companion_bonus=has_companion_bonus,
                    use_engine=use_engine,
                    _extra_tree_fqns=_extra_tree_fqns,
                    _extra_gear_fqns=_extra_gear_fqns,
                    _unknown_buffs=buffs,
                )
                solver = (res.get("stage2_budget_check") or {}).get("engine_build_solver") or {}
                return res, solver.get("status") == "matched"

            corrected, legal = _run(remove_unknown_buffs(fight, unknown_buffs), unknown_buffs)
            if legal:
                return corrected
            untouched, legal = _run(fight, [])
            return untouched if legal else corrected
    bp_zero_var = (set(eng["fixed_damage_meta"].keys()) & all_abilities) if eng is not None else set()

    # Isolated healer fallback path: triggered ONLY on healer disciplines when healing is primary
    # (never touches DPS or Tank estimation).
    if _is_healer_discipline(fight.discipline) and len(fight.heals) >= 20:
        zv_dmg_hits = sum(1 for h in fight.hits if not h.is_miss and h.dmg > 0 and h.ability in bp_zero_var)
        if len(fight.hits) < 40 or zv_dmg_hits < 15 or len(fight.heals) >= 2 * len(fight.hits):
            return _estimate_healer_stats(
                fight=fight,
                eng=eng,
                level_override=level_override,
                relic_proc_override=relic_proc_override,
                passive_alacrity=passive_alacrity,
                bonus_crit_chance=bonus_crit_chance,
                has_companion_bonus=has_companion_bonus,
            )
    if bp_zero_var:
        zero_var = bp_zero_var
        zero_var_source = "engine_blueprints"
    else:
        zero_var = detect_zero_variance_abilities(fight.hits)
        zero_var_source = "empirical_log" if zero_var else "none"
    target_abilities = zero_var if zero_var else all_abilities
    used_zero_var = bool(zero_var)

    # ------------------------------------------------------------------
    # 1. Collect raw ratios from the log (level-independent!)
    # ------------------------------------------------------------------

    is_bp_zv = (zero_var_source == "engine_blueprints")

    # 1a. Crit / Normal (no Critical Surge, no autocrit buffs)
    cn_pairs = _collect_matched_ratios(
        fight.hits,
        target_abilities,
        side_fn=lambda h: "B" if h.is_crit else "A",
        forbid_pbuffs=frozenset({CRITICAL_SURGE_NAME}) | AUTOCRIT_BUFFS | CRITICAL_ADRENAL_NAMES,
        eng=eng,
        exact_zero_var=is_bp_zv,
    )
    # Guard against noisy 1-2 pair weapon-variance ratios when no zero-variance abilities exist in the fight
    if not used_zero_var and len(cn_pairs) < 3:
        cn_pairs = []
    base_crit_mult, engine_passive_crit_dmg, c0_abilities = _pick_crit_cluster(cn_pairs, eng)
    if eng is not None and is_bp_zv and base_crit_mult is not None:
        lone = [
            q for q in cn_pairs
            if q["ability"] in c0_abilities and abs(q["ratio"] - base_crit_mult) <= 0.004
        ]
        # Two pairs that agree are proof enough; one normal and one or two crits are not.
        if len(lone) == 1 and lone[0]["n_a"] + lone[0]["n_b"] < CRIT_PAIR_WEAK_HITS:
            pooled = _pooled_crit_pairs(fight, eng, target_abilities)
            p_mult, p_known, p_abilities = _pick_crit_cluster(pooled, eng)
            # The ability's own crits come first: other abilities may carry hidden crit damage (Hungering Force on DoTs).
            own = [abs(q["ratio"] - lone[0]["ratio"]) <= 0.004 for q in pooled if q["ability"] == lone[0]["ability"]]
            confirmed = bool(own) and sum(own) > 0.5 * len(own)
            agreeing = sum(q["ability"] in p_abilities and abs(q["ratio"] - (p_mult or 0.0)) <= 0.004 for q in pooled)
            if p_mult is not None and agreeing >= 2 and not confirmed and abs(p_mult - base_crit_mult) > 0.004:
                cn_pairs = pooled
                base_crit_mult, engine_passive_crit_dmg, c0_abilities = p_mult, p_known, p_abilities
    c0: Optional[float] = (base_crit_mult - 1.0) if base_crit_mult is not None else None

    # 1b. Critical Surge ON / OFF (on crits, excluding autocrit buffs)
    # Note: keep strict intra-bucket consistency (exact_zero_var=False) on time-windowed proc ratios
    # so transient unmodeled raid buffs during a 6s proc window never skew a proc ratio.
    cs_pairs = _collect_matched_ratios(
        fight.hits,
        target_abilities,
        side_fn=lambda h: ("B" if CRITICAL_SURGE_NAME in h.pbuffs else "A") if h.is_crit else None,
        exclude_pbuffs=frozenset({CRITICAL_SURGE_NAME}),
        forbid_pbuffs=AUTOCRIT_BUFFS | CRITICAL_ADRENAL_NAMES,
        eng=eng,
    )
    cs_clusters = _cluster_ratios(cs_pairs, tol=0.004)
    # Non-supercrit Critical Surge ratio is the lowest supported cluster > 1.01
    # (drop stray low-weight clusters < 25% of top cluster weight so 1 outlier pair cannot corrupt DR slope).
    valid_cs = [c for c in cs_clusters if c["median"] > 1.01]
    if len(valid_cs) >= 2:
        top_cs_w = max(c["weight"] for c in valid_cs)
        supported_cs = [
            c for c in valid_cs
            if c["weight"] >= MIN_CRIT_CLUSTER_SUPPORT * top_cs_w
            or len(c["abilities"]) >= 2
            or c["count"] >= 3
            or c["weight"] >= 8
        ]
        if supported_cs:
            valid_cs = supported_cs
    cs_clean_ratio: Optional[float] = valid_cs[0]["median"] if valid_cs else None
    cs_super_ratio: Optional[float] = valid_cs[-1]["median"] if len(valid_cs) >= 2 else None

    # 1c. Any pure crit-chance buff (e.g. Shadowcraft +100%, Laze Target +100%, Recklessness +60%, Escalating Terror +25%)
    # Discovered automatically from SwtorSim blueprints (with minimal fallback when --no-engine).
    cand_cc_buffs: dict[str, float] = (
        dict(eng["crit_chance_buffs"]) if (eng is not None and eng.get("crit_chance_buffs")) else dict(_FALLBACK_CRIT_CHANCE_BUFFS)
    )
    sc_pairs: list[dict[str, Any]] = []
    sc_clusters: list[dict[str, Any]] = []
    autocrit_buff_used: Optional[str] = None
    autocrit_delta_p: Optional[float] = None
    # Prefer larger delta_p buffs first (stronger supercrit signal), requiring ratio > 1.005.
    # Only evaluate `ac_buff` on abilities whose crit chance it actually increases (e.g. Charged Gauntlets
    # buffs Rail Shot, NOT Burning/Scorch DoTs; Laze Target buffs Snipe/Ambush, NOT Corrosive Dart).
    eng_eff_map = (eng.get("_effects_by_name") or {}) if eng is not None else {}
    for ac_buff, delta_p in sorted(cand_cc_buffs.items(), key=lambda kv: (-kv[1], kv[0])):
        if fight.observed_buffs.get(ac_buff, 0) <= 0:
            continue
        elig_sc_abilities = set(target_abilities)
        if eng is not None and ac_buff.lower() in eng_eff_map:
            filtered_elig: set[str] = set()
            judged = False
            for ab_sc in target_abilities:
                hm_off = evaluate_hit_modifiers(eng, ab_sc, False, {}, {})
                hm_on = evaluate_hit_modifiers(eng, ab_sc, False, {ac_buff: 1}, {})
                if hm_off is not None and hm_on is not None:
                    judged = True
                    if (float(hm_on["bonus_crit_chance"]) - float(hm_off["bonus_crit_chance"])) >= 0.15:
                        filtered_elig.add(ab_sc)
                    elif _crit_buff_names_ability(eng, ac_buff, ab_sc):
                        filtered_elig.add(ab_sc)
            if filtered_elig:
                elig_sc_abilities = filtered_elig
            elif judged:
                # The engine knows the buff and it changes none of these abilities (Charged Gauntlets -> Rail Shot,
                # Recklessness -> direct Force attacks, not DoTs): any ratio would be chance, so try the next buff.
                elig_sc_abilities = set()
        if not elig_sc_abilities:
            continue
        other_ac = (AUTOCRIT_BUFFS | set(cand_cc_buffs.keys())) - {ac_buff}
        pairs = _collect_matched_ratios(
            fight.hits,
            elig_sc_abilities,
            side_fn=lambda h, b=ac_buff: ("B" if b in h.pbuffs else "A") if h.is_crit else None,
            exclude_pbuffs=frozenset({ac_buff}),
            forbid_pbuffs=frozenset({CRITICAL_SURGE_NAME}) | CRITICAL_ADRENAL_NAMES | (other_ac & AUTOCRIT_BUFFS),
            eng=eng,
        )
        clusters = [c for c in _cluster_ratios(pairs, tol=0.004) if c["median"] > 1.005]
        if clusters:
            sc_pairs = pairs
            sc_clusters = clusters
            autocrit_buff_used = ac_buff
            autocrit_delta_p = delta_p
            break

    # 1d. Attack Adrenal ON / OFF (crits or normals under identical state)
    adrenal_used: Optional[str] = None
    adrenal_power = 0.0
    adrenal_pairs: list[dict[str, Any]] = []
    for adr_name, pwr in ADRENAL_POWER.items():
        if fight.observed_buffs.get(adr_name, 0) > 0:
            adrenal_pairs = _collect_matched_ratios(
                fight.hits,
                target_abilities,
                side_fn=lambda h, b=adr_name: ("B" if b in h.pbuffs else "A") if h.is_crit else None,
                exclude_pbuffs=frozenset({adr_name}),
                forbid_pbuffs=frozenset({CRITICAL_SURGE_NAME}) | AUTOCRIT_BUFFS,
                eng=eng,
            )
            if not adrenal_pairs:
                adrenal_pairs = _collect_matched_ratios(
                    fight.hits,
                    target_abilities,
                    side_fn=lambda h, b=adr_name: ("B" if b in h.pbuffs else "A") if not h.is_crit else None,
                    exclude_pbuffs=frozenset({adr_name}),
                    eng=eng,
                )
            if adrenal_pairs:
                adrenal_used = adr_name
                adrenal_power = pwr
                break
    adrenal_pairs = _against_plain_hits(adrenal_pairs, 0.23 * adrenal_power) if adrenal_pairs else adrenal_pairs
    adrenal_clusters = [c for c in _cluster_ratios(adrenal_pairs, tol=0.0015) if 1.006 <= c["median"] <= 1.050]
    # Modal cluster (most pairs / weight) within physical L85 Adrenal band [0.6%..5.0%]
    adrenal_ratio: Optional[float] = (
        max(adrenal_clusters, key=_cluster_support)["median"] if adrenal_clusters else None
    )

    # 1e. Mastery Surge ON / OFF (try crits first, fall back to normals for single-fight Bonus Damage)
    ms_pairs = _collect_matched_ratios(
        fight.hits,
        target_abilities,
        side_fn=lambda h: ("B" if MASTERY_SURGE_NAME in h.pbuffs else "A") if h.is_crit else None,
        exclude_pbuffs=frozenset({MASTERY_SURGE_NAME}),
        forbid_pbuffs=AUTOCRIT_BUFFS,
        eng=eng,
    )
    ms_norm_pairs = _collect_matched_ratios(
        fight.hits,
        target_abilities,
        side_fn=lambda h: ("B" if MASTERY_SURGE_NAME in h.pbuffs else "A") if not h.is_crit else None,
        exclude_pbuffs=frozenset({MASTERY_SURGE_NAME}),
        eng=eng,
    )
    ms_pairs = _against_plain_hits(ms_pairs, 0.20 * DEFAULT_RELIC_PROC * 1.05)
    ms_norm_pairs = _against_plain_hits(ms_norm_pairs, 0.20 * DEFAULT_RELIC_PROC * 1.05)
    # Above 100% crit chance the extra chance becomes crit damage, and Mastery Surge adds crit chance too. Such pairs
    # overstate the Bonus Damage part, so pairs safely below 100% are used alone whenever there are any.
    for pair in ms_pairs:
        hm = evaluate_hit_modifiers(
            eng, pair["ability"], pair["sub30"], pair["pbuffs"], pair["tdebuffs"],
            pbuff_ids=pair["pbuff_ids"], synthetic_effects=pair["synthetic_effects"],
        ) if eng is not None else None
        pair["active_cc"] = max(0.0, float(hm["bonus_crit_chance"]) - 0.05) if hm is not None else 0.0
    ms_pairs_all = ms_pairs
    ms_below = [p for p in ms_pairs if p["active_cc"] <= MS_SAFE_ACTIVE_CC]
    if any(1.05 <= c["median"] <= 1.15 for c in _cluster_ratios(ms_below, tol=0.002)):
        ms_pairs = ms_below
    ms_clusters = _cluster_ratios(ms_pairs, tol=0.002)
    valid_ms_band = [c for c in ms_clusters if 1.05 <= c["median"] <= 1.15]
    valid_ms = valid_ms_band if valid_ms_band else [
        c for c in ms_clusters if 1.02 < c["median"] <= 1.0 + PROC_MAX_GAIN
    ]
    # Drop stray 1-pair outliers (< 25% of top cluster weight) before picking the lowest non-supercrit cluster.
    if len(valid_ms) >= 2:
        top_ms_w = max(c["weight"] for c in valid_ms)
        supported_ms = [
            c for c in valid_ms
            if c["weight"] >= 0.25 * top_ms_w
            or len(c["abilities"]) >= 2
            or c["count"] >= 3
            or c["weight"] >= 8
        ]
        if supported_ms:
            valid_ms = supported_ms
    # Lowest supported cluster is non-supercrit Mastery Surge (pure Bonus Damage);
    # supercrit Mastery Surge sits +0.2%..+3.0% above clean ratio (pick highest-weight cluster in that band).
    ms_clean_ratio: Optional[float] = valid_ms[0]["median"] if valid_ms else None
    ms_super_candidates = (
        [c for c in _cluster_ratios(ms_pairs_all, tol=0.002) if (ms_clean_ratio + 0.002) < c["median"] <= (ms_clean_ratio + 0.030)]
        if ms_clean_ratio is not None
        else []
    )
    ms_super_ratio: Optional[float] = (
        max(ms_super_candidates, key=lambda c: c["weight"])["median"] if ms_super_candidates else None
    )
    if ms_clean_ratio is None and ms_norm_pairs:
        ms_norm_clusters = [
            c for c in _cluster_ratios(ms_norm_pairs, tol=0.002) if 1.02 < c["median"] <= 1.0 + PROC_MAX_GAIN
        ]
        if ms_norm_clusters:
            ms_clean_ratio = max(ms_norm_clusters, key=_cluster_support)["median"]
    ms_clean_active_cc = statistics.median(p["active_cc"] for p in valid_ms[0]["pairs"]) if valid_ms else 0.0
    ms_supercrit_corrected = False

    # 1f. Power Surge (Serendipitous Assault) ON / OFF (normals or crits, for single-fight Bonus Damage)
    ps_pairs = _collect_matched_ratios(
        fight.hits,
        target_abilities,
        side_fn=lambda h: ("B" if POWER_SURGE_NAME in h.pbuffs else "A") if not h.is_crit else None,
        exclude_pbuffs=frozenset({POWER_SURGE_NAME}),
        eng=eng,
    )
    if not ps_pairs:
        ps_pairs = _collect_matched_ratios(
            fight.hits,
            target_abilities,
            side_fn=lambda h: ("B" if POWER_SURGE_NAME in h.pbuffs else "A") if h.is_crit else None,
            exclude_pbuffs=frozenset({POWER_SURGE_NAME}),
            forbid_pbuffs=AUTOCRIT_BUFFS,
            eng=eng,
        )
    ps_pairs = _against_plain_hits(ps_pairs, 0.23 * DEFAULT_RELIC_PROC)
    ps_clusters = [c for c in _cluster_ratios(ps_pairs, tol=0.002) if 1.035 <= c["median"] <= 1.0 + PROC_MAX_GAIN]
    ps_ratio: Optional[float] = max(ps_clusters, key=_cluster_support)["median"] if ps_clusters else None

    # ------------------------------------------------------------------
    # 2. Level 85 curves + Relic Proc inference directly from log signals
    # ------------------------------------------------------------------
    # Operations Mastery (guild perk, no buff in the log): Mastery Surge gains more than the power relic and the adrenal
    # allow for a 5% Mastery bonus.
    mastery_perk = 0.0
    if ms_clean_ratio is not None and valid_ms and ms_clean_active_cc <= MS_SAFE_ACTIVE_CC and level_override in (None, DEFAULT_LEVEL):
        ps_hits = max((c["weight"] for c in ps_clusters if c["median"] == ps_ratio), default=0)
        mastery_perk = _operations_mastery_perk(
            ms_clean_ratio, ps_ratio if ps_hits >= 6 else None,
            (adrenal_ratio, adrenal_power) if adrenal_ratio is not None else None,
            load_stat_budget(DEFAULT_LEVEL),
            eng["bonus_damage_multiplier"] if eng is not None else 1.05,
        ) if valid_ms[0]["weight"] >= 6 else 0.0
    mst_mult = 1.05 + mastery_perk
    observed_relic_proc: Optional[float] = None
    observed_ms_proc: Optional[float] = None
    observed_ps_proc: Optional[float] = None
    eff_bd_plus_sh: Optional[float] = None
    if adrenal_ratio is not None and adrenal_ratio > 1.0:
        eff_bd_plus_sh = (adrenal_power * 0.23) / (adrenal_ratio - 1.0)
        max_legal_proc = max(KNOWN_RELIC_PROCS) * 1.025
        if ms_clean_ratio is not None and ms_clean_ratio > 1.0:
            # Exact adrenal-calibrated Mastery Surge proc (no relic-tier assumption needed):
            # Mastery Surge adds proc * 1.05 (5% class buff), 0.20 BD per Mastery.
            cand_ms_proc = ((ms_clean_ratio - 1.0) * eff_bd_plus_sh / 0.20) / mst_mult
            if cand_ms_proc <= max_legal_proc:
                observed_ms_proc = cand_ms_proc
        if ps_ratio is not None and ps_ratio > 1.0:
            # Exact adrenal-calibrated Power Surge proc (+0.23 BD per Power)
            cand_ps_proc = (ps_ratio - 1.0) * eff_bd_plus_sh / 0.23
            if cand_ps_proc <= max_legal_proc:
                observed_ps_proc = cand_ps_proc
        observed_relic_proc = observed_ms_proc if observed_ms_proc is not None else observed_ps_proc

    comp_surge = 0.01 if has_companion_bonus else 0.0
    inferred_level = level_override if level_override is not None else DEFAULT_LEVEL
    curves = load_level_curves(inferred_level)
    crit_div, crit_cap = curves["crit"]
    mast_div, mast_cap = curves["mastery"]
    stat_budget = {**load_stat_budget(inferred_level), "mastery_perk": mastery_perk}
    unconstrained_max_tert = max_feasible_tertiary(stat_budget)

    if eng is not None and level_override is not None and level_override != DEFAULT_LEVEL:
        _recompute_engine_mitigation(eng, inferred_level)
    eng_normal_bd = _estimate_engine_normal_bd(fight, eng, curves)

    ms_relic_proc: Optional[float] = None
    ps_relic_proc: Optional[float] = None

    if relic_proc_override is not None:
        inferred_relic_proc = relic_proc_override
        ms_relic_proc = relic_proc_override
        ps_relic_proc = relic_proc_override
        level_inference_source = "override"
    elif observed_relic_proc is not None:
        # Snap to a known canonical relic proc only if within 0.5% (so IR 380=5988 and IR 344=4220 snap cleanly,
        # while intermediate relics like IR 360=4932 / IR 374=5440 / IR 378=5880 keep their exact measured proc).
        if observed_ms_proc is not None:
            ms_relic_proc, _ = _snap_relic_proc(observed_ms_proc, tol=0.005)
        if observed_ps_proc is not None:
            ps_relic_proc, _ = _snap_relic_proc(observed_ps_proc, tol=0.005)
        nearest = min(KNOWN_RELIC_PROCS, key=lambda p: abs(observed_relic_proc - p))
        rel_err = abs(observed_relic_proc - nearest) / nearest
        if rel_err <= 0.005:
            inferred_relic_proc = nearest
            level_inference_source = f"log_inferred (ms_proc_err={rel_err*100:.2f}%)"
        else:
            inferred_relic_proc = round(observed_relic_proc, 1)
            level_inference_source = f"adrenal_calibrated_relic ({inferred_relic_proc:.0f})"
        if ms_relic_proc is None:
            ms_relic_proc = inferred_relic_proc
        if ps_relic_proc is None:
            ps_relic_proc = inferred_relic_proc
    elif c0 is not None and cs_clean_ratio is not None:
        # Score known relic procs against Critical Surge DR-slope consistency at Level 85
        dc_obs_tmp = (cs_clean_ratio - 1.0) * (1.0 + c0)
        best_proc = DEFAULT_RELIC_PROC
        best_err = float("inf")
        for proc in KNOWN_RELIC_PROCS:
            r_slope = invert_dr_delta(dc_obs_tmp, proc, crit_cap, crit_div, inferred_level)
            if r_slope is not None:
                err_surge = abs((c0 - 0.50 - calc_dr(r_slope, crit_cap, crit_div, inferred_level)) - comp_surge)
                if err_surge < best_err:
                    best_err = err_surge
                    best_proc = proc
        if best_err > RELIC_TIER_MAX_ERR:
            best_proc = DEFAULT_RELIC_PROC  # none of the known relics explains the ratio: a stray hit, not an old relic
        inferred_relic_proc = best_proc
        ms_relic_proc = best_proc
        ps_relic_proc = best_proc
        level_inference_source = (
            f"log_inferred (surge_err={best_err*100:.3f}%)" if math.isfinite(best_err) else "default_ir380"
        )
    elif eng_normal_bd is not None and (
        (ms_clean_ratio is not None and ms_clean_ratio > 1.02)
        or (ps_ratio is not None and ps_ratio > 1.02)
    ):
        # Engine-calibrated per-relic proc sizes when no Attack Adrenal was used:
        # Distinguishes early/mixed-tier relics (e.g. IR 344 MS=4220 + IR 352 PS=4630) without disturbing IR 380 logs.
        bd_mult_eng = eng["bonus_damage_multiplier"] if eng is not None else 1.0
        eff_eng = (eng_normal_bd + 0.1 * curves["std_health"]) / max(1e-6, bd_mult_eng)
        raw_ms = (((ms_clean_ratio - 1.0) * eff_eng / 0.20) / mst_mult) if (ms_clean_ratio and ms_clean_ratio > 1.02) else None
        raw_ps = ((ps_ratio - 1.0) * eff_eng / 0.23) if (ps_ratio and ps_ratio > 1.02) else None
        sub_tier_ms = (raw_ms is not None and 1500.0 <= raw_ms < 5250.0)
        sub_tier_ps = (raw_ps is not None and 1500.0 <= raw_ps < 5250.0)
        if sub_tier_ms or sub_tier_ps:
            if raw_ms is not None and 1500.0 <= raw_ms <= 6500.0:
                ms_relic_proc, _ = _snap_relic_proc(raw_ms, tol=0.015)
                observed_ms_proc = raw_ms
            if raw_ps is not None and 1500.0 <= raw_ps <= 6500.0:
                ps_relic_proc, _ = _snap_relic_proc(raw_ps, tol=0.015)
                observed_ps_proc = raw_ps
            inferred_relic_proc = ms_relic_proc if ms_relic_proc is not None else (ps_relic_proc or DEFAULT_RELIC_PROC)
            observed_relic_proc = observed_ms_proc if observed_ms_proc is not None else observed_ps_proc
            parts = []
            if ms_relic_proc is not None:
                parts.append(f"MS={ms_relic_proc:.0f}")
            if ps_relic_proc is not None:
                parts.append(f"PS={ps_relic_proc:.0f}")
            level_inference_source = f"engine_calibrated_relics ({', '.join(parts)})"
        else:
            inferred_relic_proc = DEFAULT_RELIC_PROC
            ms_relic_proc = DEFAULT_RELIC_PROC
            ps_relic_proc = DEFAULT_RELIC_PROC
            level_inference_source = "default_ir380"
    else:
        inferred_relic_proc = DEFAULT_RELIC_PROC
        ms_relic_proc = DEFAULT_RELIC_PROC
        ps_relic_proc = DEFAULT_RELIC_PROC
        level_inference_source = "default_ir380"

    if ms_relic_proc is None:
        ms_relic_proc = inferred_relic_proc
    if ps_relic_proc is None:
        ps_relic_proc = inferred_relic_proc

    eng_passive_alac = eng["passive_alacrity"] if eng is not None else 0.0
    effective_passive_alac = passive_alacrity if passive_alacrity > 0.0 else eng_passive_alac

    # ------------------------------------------------------------------
    # 2b. Alacrity & Accuracy (needed by the crit budget check)
    # ------------------------------------------------------------------
    alacrity_info = _estimate_alacrity(
        fight,
        curves,
        passive_alacrity=effective_passive_alac,
        base_tick_by_name=(eng["base_tick_by_name"] if eng is not None else None),
        alacrity_buffs=(eng.get("alacrity_buffs") if eng is not None else None),
        off_gcd_abilities=(eng.get("off_gcd_abilities") if eng is not None else None),
    )
    accuracy_info = _estimate_accuracy(
        fight,
        curves,
        has_companion_bonus=has_companion_bonus,
        offhand_abilities=(eng["offhand_abilities"] if eng is not None else None),
    )

    # ------------------------------------------------------------------
    # 3. Critical Rating, Multiplier, and Supercrit Cross-Check
    # ------------------------------------------------------------------
    crit_from_c0: Optional[float] = None
    crit_from_dr_slope: Optional[float] = None
    dc_obs: Optional[float] = None
    implied_bonus_surge: Optional[float] = None

    if c0 is not None:
        cd_from_rtg = max(0.0, c0 - 0.50 - comp_surge - engine_passive_crit_dmg)
        crit_from_c0 = inv_dr(cd_from_rtg, crit_cap, crit_div, inferred_level)

    if c0 is not None and cs_clean_ratio is not None and inferred_relic_proc is not None:
        dc_obs = (cs_clean_ratio - 1.0) * (1.0 + c0)
        crit_from_dr_slope = invert_dr_delta(dc_obs, inferred_relic_proc, crit_cap, crit_div, inferred_level)
        if crit_from_dr_slope is not None:
            implied_bonus_surge = c0 - 0.50 - calc_dr(crit_from_dr_slope, crit_cap, crit_div, inferred_level)

    # Primary Crit Rating estimate: prefer C0 + DR-slope agreement; fall back to whichever is available
    crit_rating_est: Optional[float] = None
    crit_method = "none"
    passive_surge_candidates: list[dict[str, Any]] = []

    other_tert = (alacrity_info.get("rating_with_zeal") or 0.0) + (
        accuracy_info.get("rating_est") or accuracy_info.get("rating_min") or 0.0
    )

    if crit_from_c0 is not None and crit_from_dr_slope is not None:
        if abs(crit_from_c0 - crit_from_dr_slope) <= 150.0:
            crit_rating_est = 0.5 * (crit_from_c0 + crit_from_dr_slope)
            crit_method = "crit_mult_and_relic_dr_slope"
        else:
            # Guard against supercrit-contaminated Critical Surge clusters (e.g. Hatred DoTs at ~95-100% CC
            # where Critical Surge crosses 100%, doubling dc_obs and driving crit_from_dr_slope artificially low).
            cs_supercrit_contaminated = False
            if (
                eng is not None
                and valid_cs
                and math.isfinite(crit_from_c0)
                and crit_from_c0 + other_tert <= unconstrained_max_tert
                and crit_from_dr_slope < crit_from_c0 - 400.0
            ):
                cs_cc_vals = []
                for pair in valid_cs[0].get("pairs", []):
                    hm = evaluate_hit_modifiers(
                eng, pair["ability"], pair["sub30"], pair["pbuffs"], pair["tdebuffs"],
                pbuff_ids=pair.get("pbuff_ids", frozenset()),
                synthetic_effects=pair.get("synthetic_effects", frozenset()),
            )
                    if hm is not None:
                        cs_cc_vals.append(hm["bonus_crit_chance"])
                if cs_cc_vals and statistics.median(cs_cc_vals) >= 0.40:
                    cs_supercrit_contaminated = True
            if cs_supercrit_contaminated:
                crit_rating_est = crit_from_c0
                crit_method = "crit_normal_ratio"
            elif (
                (implied_bonus_surge is not None and implied_bonus_surge < -0.01)
                or (crit_from_dr_slope + other_tert > unconstrained_max_tert)
            ) and math.isfinite(crit_from_c0) and crit_from_c0 + other_tert <= unconstrained_max_tert:
                # Physically impossible DR slope (negative bonus surge or exceeds tertiary cap) -> keep C0
                crit_rating_est = crit_from_c0
                crit_method = "crit_normal_ratio"
            else:
                # DR slope is immune to unknown passive +crit damage on the ability!
                crit_rating_est = crit_from_dr_slope
                crit_method = "relic_dr_slope_only"
    elif crit_from_c0 is not None:
        if math.isfinite(crit_from_c0) and crit_from_c0 + other_tert <= unconstrained_max_tert:
            crit_rating_est = crit_from_c0
            crit_method = "crit_normal_ratio"
        else:
            # Overflow guard: C0 without DR-slope exceeds exact leaderboard tertiary ceiling
            crit_method = "c0_overflow_passive_surge_suspected"
            for offset in (0.05, 0.10, 0.15, 0.30):
                rem = c0 - 0.50 - comp_surge - engine_passive_crit_dmg - offset
                if 0.0 < rem < crit_cap:
                    r_cand = inv_dr(rem, crit_cap, crit_div, inferred_level)
                    if r_cand + other_tert <= unconstrained_max_tert:
                        passive_surge_candidates.append({
                            "assumed_passive_crit_dmg_pct": round(offset * 100.0, 1),
                            "rating": round(r_cand),
                            "crit_pct_from_rating": round(rem * 100.0, 2),
                        })

    crit_pct_from_rtg = (
        calc_dr(crit_rating_est, crit_cap, crit_div, inferred_level)
        if crit_rating_est is not None
        else None
    )
    crit_rating_window: Optional[tuple[int, int]] = (
        compute_crit_rating_window(cn_pairs, c0, eng, comp_surge, crit_cap, crit_div, inferred_level)
        if (c0 is not None and cn_pairs and crit_method in ("crit_mult_and_relic_dr_slope", "crit_normal_ratio"))
        else None
    )

    # Supercrit cross-check from any pure crit-chance buff (delta_p from blueprint or fallback)
    p_supercrit_pre_buff: Optional[float] = None
    sc_top_ratio: Optional[float] = None
    sc_active_bonus_cc: Optional[float] = None
    sheet_crit_from_supercrit: Optional[float] = None
    if c0 is not None and sc_clusters and autocrit_delta_p is not None and autocrit_delta_p > 0.0:
        # Pick the highest-weight cluster (typically the spec's primary DoTs / direct abilities)
        top_sc = max(sc_clusters, key=lambda c: c["weight"])
        sc_top_ratio = top_sc["median"]

        # Query SwtorSim engine for exact active bonus_crit_chance on the pre-buff hits in this cluster
        if eng is not None and top_sc["pairs"]:
            cc_vals = []
            for pair in top_sc["pairs"]:
                hm = evaluate_hit_modifiers(
                eng, pair["ability"], pair["sub30"], pair["pbuffs"], pair["tdebuffs"],
                pbuff_ids=pair.get("pbuff_ids", frozenset()),
                synthetic_effects=pair.get("synthetic_effects", frozenset()),
            )
                if hm is not None:
                    cc_vals.append(hm["bonus_crit_chance"])
            if cc_vals:
                sc_active_bonus_cc = statistics.median(cc_vals)

        # r(p) peaks at p=1.0: for r < r_peak there are two roots (p_lt1 < 1.0 and p_ge1 > 1.0).
        p_ge1 = ((c0 * autocrit_delta_p) / (sc_top_ratio - 1.0) - 1.0) / c0
        p_lt1 = (sc_top_ratio * (1.0 + c0) - 1.0) / c0 - autocrit_delta_p

        if sc_active_bonus_cc is not None:
            # handle_modifiers already includes the +5% class buff (Coordination) from apply_class_buffs,
            # while sheet crit chance ALSO includes that +5%, so subtract (sc_active_bonus_cc - 0.05).
            active_above_sheet = max(0.0, sc_active_bonus_cc - 0.05)
            # Disambiguate using active bonus_crit_chance: real sheet crit chance is in ~15%..65%
            sheet_ge1 = p_ge1 - active_above_sheet
            sheet_lt1 = p_lt1 - active_above_sheet
            ge1_ok = (p_ge1 >= 1.0) and (0.15 <= sheet_ge1 <= 0.65)
            lt1_ok = (p_lt1 < 1.0) and (0.15 <= sheet_lt1 <= 0.65)
            if ge1_ok and not lt1_ok:
                p_supercrit_pre_buff = p_ge1
            elif lt1_ok and not ge1_ok:
                p_supercrit_pre_buff = p_lt1
            elif ge1_ok and lt1_ok:
                # Near the p=1.0 peak both are close; pick the one closer to ~38% typical sheet crit
                p_supercrit_pre_buff = p_ge1 if abs(sheet_ge1 - 0.38) <= abs(sheet_lt1 - 0.38) else p_lt1
            else:
                p_supercrit_pre_buff = p_ge1 if (1.0 <= p_ge1 <= 1.35) else p_lt1
            sheet_crit_from_supercrit = p_supercrit_pre_buff - active_above_sheet
            sc_active_bonus_cc = active_above_sheet
            min_phys_sc = (0.05 + 0.05 + comp_surge + crit_pct_from_rtg + 0.06) if crit_pct_from_rtg is not None else 0.15
            if not (min_phys_sc <= sheet_crit_from_supercrit <= 0.65):
                sheet_crit_from_supercrit = None
        else:
            # No engine context: accept right-branch root only in physically plausible SWTOR band
            p_supercrit_pre_buff = p_ge1 if (1.0 <= p_ge1 <= 1.35) else p_lt1

    # Only Mastery Surge pairs near or above 100% crit chance: take the crit part out of the ratio before it is read as
    # Bonus Damage. The proc's crit gain barely depends on Mastery, so the middle of the legal range is close enough.
    if (
        ms_clean_ratio is not None and ms_clean_active_cc > MS_SAFE_ACTIVE_CC
        and c0 is not None and sheet_crit_from_supercrit is not None and ms_relic_proc is not None
    ):
        lo_mst = float(stat_budget["gear_mastery"]) + float(stat_budget["base_mastery"])
        mid_mst = 0.5 * (lo_mst + max_feasible_mastery(stat_budget)) * mst_mult
        dp_ms = (
            calc_dr(mid_mst + ms_relic_proc * mst_mult, mast_cap, mast_div, inferred_level)
            - calc_dr(mid_mst, mast_cap, mast_div, inferred_level)
        )
        p_ms = sheet_crit_from_supercrit + ms_clean_active_cc
        crit_gain = (1.0 + c0 * max(1.0, p_ms + dp_ms)) / (1.0 + c0 * max(1.0, p_ms))
        if crit_gain > 1.0 and ms_clean_ratio / crit_gain > 1.02:
            ms_clean_ratio /= crit_gain
            ms_supercrit_corrected = True

    # ------------------------------------------------------------------
    # 4. Bonus Damage, Mastery, and Power + Force/Tech Power
    # ------------------------------------------------------------------
    force_bonus_damage: Optional[float] = None
    bonus_damage_method = "none"
    # % Bonus Damage multiplier: scales the stat part of a hit, not its standard-health part.
    bd_mult = eng["bonus_damage_multiplier"] if eng is not None else 1.0
    bd_mult_method = "engine" if eng is not None else "none"
    if eng is not None and ms_clean_ratio is not None and ms_clean_ratio > 1.0 and ms_relic_proc is not None:
        measured_mult = _measure_bonus_damage_multiplier(
            fight.hits, eng["fixed_damage_meta"], ms_clean_ratio, ms_relic_proc, bd_mult, eng=eng, mst_mult=mst_mult
        )
        if measured_mult is not None:
            bd_mult, bd_mult_method = measured_mult, "measured"
    if eff_bd_plus_sh is not None:
        force_bonus_damage = eff_bd_plus_sh * bd_mult - 0.1 * curves["std_health"]
        bonus_damage_method = "attack_adrenal_ratio"
    elif ps_ratio is not None and ps_ratio > 1.0 and ps_relic_proc is not None:
        # Single-fight Power Surge (+proc Power -> +0.23 * proc Bonus Damage)
        eff_ps = (ps_relic_proc * 0.23) / (ps_ratio - 1.0)
        force_bonus_damage = eff_ps * bd_mult - 0.1 * curves["std_health"]
        bonus_damage_method = "power_surge_ratio"
    elif ms_clean_ratio is not None and ms_clean_ratio > 1.0 and ms_relic_proc is not None:
        # Single-fight Mastery Surge (+1.05 * proc Mastery -> +0.21 * proc Bonus Damage)
        eff_ms = (ms_relic_proc * mst_mult * 0.20) / (ms_clean_ratio - 1.0)
        force_bonus_damage = eff_ms * bd_mult - 0.1 * curves["std_health"]
        bonus_damage_method = "mastery_surge_ratio"
    elif eng_normal_bd is not None:
        force_bonus_damage = eng_normal_bd
        bonus_damage_method = "engine_base_damage_normal_hits"

    # Fallback Crit Rating when no direct Crit/Normal pairs existed (e.g. 100% crit rate or disjoint states)
    # and Bonus Damage was independently pinned by Adrenal / Power Surge / Mastery Surge.
    if (
        c0 is None
        and crit_rating_est is None
        and eng is not None
        and force_bonus_damage is not None
        and bonus_damage_method in ("attack_adrenal_ratio", "power_surge_ratio", "mastery_surge_ratio")
    ):
        syn_crit = _estimate_crit_from_predicted_normals(
            fight=fight,
            eng=eng,
            force_bonus_damage=force_bonus_damage,
            curves=curves,
            comp_surge=comp_surge,
            crit_cap=crit_cap,
            crit_div=crit_div,
            level=inferred_level,
            other_tert=other_tert,
            unconstrained_max_tert=unconstrained_max_tert,
        )
        if syn_crit is not None:
            c0 = syn_crit["c0"]
            engine_passive_crit_dmg = syn_crit["engine_passive_crit_dmg"]
            crit_from_c0 = syn_crit["crit_rating"]
            crit_rating_est = syn_crit["crit_rating"]
            crit_pct_from_rtg = syn_crit["crit_pct_from_rtg"]
            crit_method = "engine_predicted_normal_crit_ratio"

    mastery_buffed: Optional[float] = None
    mastery_unbuffed: Optional[float] = None
    mastery_crit_pct: Optional[float] = None
    power_plus_fp: Optional[float] = None
    power_est: Optional[float] = None
    mastery_method = "none"
    inferred_fortune_bonus: float = 0.0
    phase1_fortune_status: Optional[str] = None
    max_mst_cap = max_feasible_mastery(stat_budget)

    def _try_ms_super_inversion(ratio_u: Optional[float], from_autocrit: bool) -> bool:
        nonlocal mastery_buffed, mastery_unbuffed, mastery_crit_pct, power_plus_fp, power_est, mastery_method
        if (
            ms_supercrit_corrected  # the clean ratio already assumes a Mastery, so it cannot measure one
            or c0 is None
            or ms_clean_ratio is None
            or ratio_u is None
            or ratio_u <= ms_clean_ratio + 0.002
            or ms_relic_proc is None
        ):
            return False
        if from_autocrit and autocrit_delta_p is not None:
            p_pre = p_supercrit_pre_buff if p_supercrit_pre_buff is not None else 0.35
            p_ref = max(1.0, p_pre + autocrit_delta_p)
        else:
            p_ref = max(1.0, p_supercrit_pre_buff) if p_supercrit_pre_buff is not None else 1.0
        super_bump = ratio_u / ms_clean_ratio - 1.0
        dp_ms = super_bump * (1.0 + c0 * p_ref) / c0
        d_mastery = ms_relic_proc * mst_mult
        m_solved = invert_dr_delta(dp_ms, d_mastery, mast_cap, mast_div, inferred_level)
        if m_solved is not None and MIN_PLAUSIBLE_MASTERY_UNBUFFED <= (m_solved / mst_mult) <= (max_mst_cap + 1000.0):
            mastery_buffed = m_solved
            mastery_unbuffed = m_solved / mst_mult
            mastery_crit_pct = calc_dr(mastery_buffed, mast_cap, mast_div, inferred_level)
            mastery_method = "mastery_surge_supercrit_shift"
            if force_bonus_damage is not None:
                power_plus_fp = (force_bonus_damage / bd_mult - 0.20 * mastery_buffed) / 0.23
                max_ftp = float(stat_budget.get("max_force_tech_power", 0.0) or 0.0)
                if max_ftp > 0.0:
                    power_est = max(0.0, power_plus_fp - max_ftp)
            return True
        return False

    # Try non-autocrit supercrit MS cluster first; if absent OR rejected by plausibility guard,
    # fall through to multi-path autocrit MS contrasts (Zen, Berserk, Shadowcraft, Recklessness).
    if not _try_ms_super_inversion(ms_super_ratio, from_autocrit=False):
        if (
            ms_clean_ratio is not None
            and ms_clean_ratio > 1.02
            and autocrit_buff_used is not None
            and sc_top_ratio is not None
            and sc_top_ratio > 1.005
        ):
            b_name = autocrit_buff_used
            other_ac = (AUTOCRIT_BUFFS | set(cand_cc_buffs.keys())) - {b_name}
            forbid_mp = frozenset({CRITICAL_SURGE_NAME}) | (other_ac & AUTOCRIT_BUFFS)
            mp_contrasts: list[dict[str, Any]] = []
            for path_fn, divisor in (
                (lambda h, b=b_name: ("B" if (b in h.pbuffs and MASTERY_SURGE_NAME in h.pbuffs) else ("A" if (b in h.pbuffs and MASTERY_SURGE_NAME not in h.pbuffs) else None)) if h.is_crit else None, 1.0),
                (lambda h, b=b_name: ("B" if (b in h.pbuffs and MASTERY_SURGE_NAME in h.pbuffs) else ("A" if (b not in h.pbuffs and MASTERY_SURGE_NAME not in h.pbuffs) else None)) if h.is_crit else None, sc_top_ratio),
                (lambda h, b=b_name: ("B" if (b in h.pbuffs and MASTERY_SURGE_NAME in h.pbuffs) else ("A" if (b not in h.pbuffs and MASTERY_SURGE_NAME in h.pbuffs) else None)) if h.is_crit else None, sc_top_ratio / ms_clean_ratio),
            ):
                raw_p = _collect_matched_ratios(
                    fight.hits,
                    target_abilities,
                    side_fn=path_fn,
                    exclude_pbuffs=frozenset({b_name, MASTERY_SURGE_NAME}),
                    forbid_pbuffs=forbid_mp,
                    eng=eng,
                )
                for item in raw_p:
                    u_val = item["ratio"] / divisor
                    if (ms_clean_ratio + 0.002) < u_val <= (ms_clean_ratio + 0.030):
                        mp_contrasts.append({**item, "ratio": u_val})
            if mp_contrasts:
                mp_clusters = _cluster_ratios(mp_contrasts, tol=0.002)
                if mp_clusters:
                    mp_ratio = max(mp_clusters, key=lambda c: c["weight"])["median"]
                    if _try_ms_super_inversion(mp_ratio, from_autocrit=True):
                        ms_super_ratio = mp_ratio

    # Mastery from the sheet crit chance measured on supercrits. It is preferred over the Mastery Surge shift above:
    # 1000 Mastery is 0.30% crit chance, but only 0.08% of the relic's crit gain, so damage rounding costs ~100 Mastery
    # here and several hundred there. Its weakness is a crit buff the tool does not know, which the shift is immune to;
    # so the shift stays in use when this value is impossible or thousands away from it.
    # Fortune: at L85 IR 380 all legal Mastery spans only ~0.76% crit chance, so an unmodeled +5% perk explodes Mastery
    # past max_mst_cap; taking 5% off snaps it back inside.
    ms_shift_mastery = mastery_buffed
    tier_min_mastery = (float(stat_budget["gear_mastery"]) + float(stat_budget["base_mastery"])) * mst_mult - 100.0
    mastery_conflict: Optional[dict[str, float]] = None
    if sheet_crit_from_supercrit is not None and crit_pct_from_rtg is not None:
        m_cc_est = sheet_crit_from_supercrit - (0.05 + 0.05 + comp_surge + bonus_crit_chance + crit_pct_from_rtg)
        sheet_fortune = False
        m_unbuffed_raw = (
            inv_dr(m_cc_est, mast_cap, mast_div, inferred_level) / mst_mult
            if (0.03 <= m_cc_est < mast_cap)
            else (float("inf") if m_cc_est >= mast_cap else 0.0)
        )
        if bonus_crit_chance == 0.0 and m_unbuffed_raw > (max_mst_cap + 500.0):
            m_cc_with_f = m_cc_est - 0.05
            if 0.03 <= m_cc_with_f < mast_cap:
                m_unbuffed_f = inv_dr(m_cc_with_f, mast_cap, mast_div, inferred_level) / mst_mult
                if m_unbuffed_f <= (max_mst_cap + 500.0):
                    m_cc_est = m_cc_with_f
                    sheet_fortune = True
        sheet_mastery = (
            inv_dr(m_cc_est, mast_cap, mast_div, inferred_level) if 0.03 <= m_cc_est < mast_cap else None
        )
        use_sheet = sheet_mastery is not None
        if ms_shift_mastery is not None:
            use_sheet = (
                sheet_mastery is not None
                and MIN_PLAUSIBLE_MASTERY_UNBUFFED <= sheet_mastery / mst_mult <= max_mst_cap + 500.0
                and (
                    abs(sheet_mastery - ms_shift_mastery) <= MASTERY_CONFLICT_RATING
                    # Far apart, but only this one is possible in full gear of the tier: the relic reading is the odd one.
                    or (tier_min_mastery <= sheet_mastery <= max_mst_cap * mst_mult + 100.0 and ms_shift_mastery < tier_min_mastery)
                )
            )
            if not use_sheet:
                mastery_conflict = {
                    "sheet_crit_mastery": round(sheet_mastery) if sheet_mastery is not None else None,
                    "mastery_surge_mastery": round(ms_shift_mastery),
                }
        if use_sheet and sheet_mastery is not None:
            if sheet_fortune:
                inferred_fortune_bonus = 0.05
                # The relic shift does not depend on the perk, so its agreement confirms the +5%.
                phase1_fortune_status = (
                    "measured_fortune_5pct" if ms_shift_mastery is not None else "inferred_fortune_5pct"
                )
            mastery_buffed = sheet_mastery
            mastery_unbuffed = mastery_buffed / mst_mult
            mastery_crit_pct = m_cc_est
            mastery_method = "supercrit_sheet_crit_inversion"
            if force_bonus_damage is not None:
                power_plus_fp = (force_bonus_damage / bd_mult - 0.20 * mastery_buffed) / 0.23
                max_ftp = float(stat_budget.get("max_force_tech_power", 0.0) or 0.0)
                if max_ftp > 0.0:
                    power_est = max(0.0, power_plus_fp - max_ftp)

    # ------------------------------------------------------------------
    # 6. Stage 2: Exact Leaderboard Stat-Budget Feasibility, Zeal & Fortune Check
    # ------------------------------------------------------------------
    # Uses exact .tor-derived coupled (Mastery, Power, Tertiary) ceiling from build_leaderboard_rules.py
    # and legality.js :: isStatCombinationFeasible. Always an upper bound (<= max), so mixed/lower-IR gear passes.
    coupled_max_tert = max_feasible_tertiary(
        stat_budget,
        mastery=mastery_unbuffed,
        power=power_est,
    )
    # Typical full-tertiary DPS floor (gear_tertiary + ~60% of max augment/stim tertiary) for Zeal tie-breaking
    lo_b = float(stat_budget["gear_tertiary"]) + 0.55 * (unconstrained_max_tert - float(stat_budget["gear_tertiary"]))
    hi_b = coupled_max_tert
    mid_b = 0.5 * (lo_b + hi_b)

    stage2: dict[str, Any] = {
        "tier_tertiary_band": [round(lo_b), round(hi_b)],
        "max_feasible_tertiary": round(coupled_max_tert),
        "leaderboard_feasible_no_zeal": None,
        "leaderboard_feasible_with_zeal": None,
        "zeal_inference": "unknown",
        "fortune_inference": "override" if bonus_crit_chance > 0.0 else "not_indicated",
        "tertiary_sum_no_zeal": None,
        "tertiary_sum_with_zeal": None,
        "crit_budget_fallback": None,
        "empirical_crit_fallback": None,
    }

    acc_for_sum = accuracy_info.get("rating_est") or accuracy_info.get("rating_min")
    alac_no_zeal = alacrity_info.get("rating_no_zeal")
    alac_zeal = alacrity_info.get("rating_with_zeal")
    # Allow measurement uncertainty (~500) on log-inverted Mastery/Power when testing hard feasibility overflow
    m_chk = max(0.0, mastery_unbuffed - 500.0) if mastery_unbuffed is not None else 0.0
    p_chk = max(0.0, power_est - 500.0) if power_est is not None else 0.0

    is_tank = _is_tank_discipline(fight.discipline)
    if acc_for_sum is not None and not is_tank:
        if crit_rating_est is not None and alac_no_zeal is not None and alac_zeal is not None:
            sum_no_zeal = round(crit_rating_est + alac_no_zeal + acc_for_sum)
            sum_zeal = round(crit_rating_est + alac_zeal + acc_for_sum)
            stage2["tertiary_sum_no_zeal"] = sum_no_zeal
            stage2["tertiary_sum_with_zeal"] = sum_zeal
            feas_no_zeal = is_stat_combination_feasible(m_chk, p_chk, sum_no_zeal, stat_budget)
            feas_zeal = is_stat_combination_feasible(m_chk, p_chk, sum_zeal, stat_budget)
            stage2["leaderboard_feasible_no_zeal"] = feas_no_zeal
            stage2["leaderboard_feasible_with_zeal"] = feas_zeal

            # Exact upper-bound gate first: if no_zeal exceeds the legal cap and zeal is feasible -> with_zeal_5pct!
            if sum_no_zeal == sum_zeal:
                stage2["zeal_inference"] = "unknown"
            elif not feas_no_zeal and feas_zeal:
                stage2["zeal_inference"] = "with_zeal_5pct"
            elif feas_no_zeal and sum_no_zeal >= lo_b and sum_zeal < lo_b:
                stage2["zeal_inference"] = "no_zeal"
            elif feas_zeal and sum_zeal >= lo_b and not feas_no_zeal:
                stage2["zeal_inference"] = "with_zeal_5pct"
            elif abs(sum_no_zeal - mid_b) < abs(sum_zeal - mid_b):
                stage2["zeal_inference"] = "likely_no_zeal"
            else:
                stage2["zeal_inference"] = "likely_with_zeal_5pct"
        elif crit_rating_est is None and alac_no_zeal is not None:
            # Budget fallback only when Stage 1 had no direct Crit Rating signal
            stage2["crit_budget_fallback"] = {
                "if_no_zeal": max(0, round(mid_b - alac_no_zeal - acc_for_sum)),
                "if_with_zeal": max(0, round(mid_b - alac_zeal - acc_for_sum)) if alac_zeal is not None else None,
            }

            # Fortune (+5% guild crit chance) overflow check on empirical non-proc crit rate:
            # Uses exact leaderboard max_feasible_tertiary ceiling (with alac_no_zeal, since Zeal & Fortune are exclusive).
            clean_hits = [
                h for h in fight.hits
                if not h.is_miss and h.dmg > 0
                and CRITICAL_SURGE_NAME not in h.pbuffs
                and not (AUTOCRIT_BUFFS & set(h.pbuffs.keys()))
            ]
            if len(clean_hits) >= 20:
                emp_cc = sum(1 for h in clean_hits if h.is_crit) / len(clean_hits)
                est_m_cc = mastery_crit_pct if mastery_crit_pct is not None else 0.137
                base_cc_floor = 0.05 + 0.05 + comp_surge + est_m_cc + bonus_crit_chance
                rem_no_f = emp_cc - base_cc_floor
                rem_with_f = emp_cc - (base_cc_floor + 0.05)
                r_no_f = inv_dr(rem_no_f, crit_cap, crit_div, inferred_level) if 0.0 < rem_no_f < crit_cap else (float("inf") if rem_no_f >= crit_cap else 0.0)
                r_with_f = inv_dr(rem_with_f, crit_cap, crit_div, inferred_level) if 0.0 < rem_with_f < crit_cap else (float("inf") if rem_with_f >= crit_cap else 0.0)
                max_crit_slot_no_zeal = hi_b - acc_for_sum - alac_no_zeal
                max_crit_slot_any = hi_b - acc_for_sum - min(alac_no_zeal, alac_zeal if alac_zeal is not None else alac_no_zeal)
                stage2["empirical_crit_fallback"] = {
                    "sample_hits": len(clean_hits),
                    "empirical_crit_pct": round(emp_cc * 100.0, 2),
                    "rating_no_fortune": round(r_no_f) if math.isfinite(r_no_f) else None,
                    "rating_with_fortune_5pct": round(r_with_f) if math.isfinite(r_with_f) else None,
                }
                if (
                    bonus_crit_chance == 0.0
                    and (not math.isfinite(r_no_f) or r_no_f > max_crit_slot_any)
                    and math.isfinite(r_with_f)
                    and 0.0 <= r_with_f <= max_crit_slot_no_zeal
                ):
                    stage2["fortune_inference"] = "possible_fortune_5pct"

    # Phase 1 Fortune (+5% guild crit perk) direct residual & recursive feasibility check
    # (Zeal +5% Alacrity and Fortune +5% Crit are mutually exclusive guild set perks.)
    # "Zeal" from the stat budget is a guess that Alacrity noise alone can cause; a crit chance measured on supercrits
    # that shows the +5% wins as long as the budget is exceeded by no more than that noise.
    if (
        bonus_crit_chance == 0.0
        and stage2["zeal_inference"] in ("with_zeal_5pct", "likely_with_zeal_5pct")
        and stage2["tertiary_sum_no_zeal"] is not None
        and stage2["tertiary_sum_no_zeal"] <= unconstrained_max_tert + ALACRITY_NOISE_RATING
        and sheet_crit_from_supercrit is not None and crit_pct_from_rtg is not None and mastery_crit_pct is not None
        and (
            phase1_fortune_status is not None
            or 0.04 <= sheet_crit_from_supercrit
            - (0.05 + 0.05 + comp_surge + mastery_crit_pct + crit_pct_from_rtg) <= 0.06
        )
    ):
        stage2["zeal_inference"] = "no_zeal"
    if bonus_crit_chance == 0.0 and stage2["zeal_inference"] != "with_zeal_5pct":
        if phase1_fortune_status is not None:
            stage2["fortune_inference"] = phase1_fortune_status
        elif (
            mastery_method == "mastery_surge_supercrit_shift"
            and sheet_crit_from_supercrit is not None
            and crit_pct_from_rtg is not None
            and mastery_crit_pct is not None
        ):
            base_sheet_no_f = 0.05 + 0.05 + comp_surge + mastery_crit_pct + crit_pct_from_rtg
            residual_cc = sheet_crit_from_supercrit - base_sheet_no_f
            if 0.04 <= residual_cc <= 0.06:
                inferred_fortune_bonus = 0.05
                stage2["fortune_inference"] = "measured_fortune_5pct"

    # Stage 2 discrete IR 380 brute-force fallback for (Mastery, Power) when Stage 1 had no supercrit Mastery signal.
    # Never overrides Stage 1; only fires when tertiary + Bonus Damage match legal IR 380 discrete recipes.
    stage2["discrete_mastery_power"] = None
    if (
        mastery_buffed is None
        and inferred_level == DEFAULT_LEVEL
        and stage2.get("tertiary_sum_no_zeal") is not None
    ):
        min_tert_s2 = (
            stage2["tertiary_sum_with_zeal"]
            if stage2["zeal_inference"] in ("with_zeal_5pct", "likely_with_zeal_5pct")
            and stage2.get("tertiary_sum_with_zeal") is not None
            else stage2["tertiary_sum_no_zeal"]
        )
        disc_mp = solve_discrete_mastery_power(
            stat_budget,
            min_tertiary=float(min_tert_s2),
            force_bonus_damage=force_bonus_damage,
            bd_mult=bd_mult,
        )
        if disc_mp is not None:
            stage2["discrete_mastery_power"] = disc_mp
            mastery_buffed = float(disc_mp["best_mastery_buffed"])
            mastery_unbuffed = float(disc_mp["best_mastery_unbuffed"])
            mastery_crit_pct = calc_dr(mastery_buffed, mast_cap, mast_div, inferred_level)
            power_est = float(disc_mp["best_power"])
            power_plus_fp = float(disc_mp["best_power_plus_ftp"])
            mastery_method = "stage2_discrete_gear_solver"

    # Unified constraint-guided joint discrete IR 380 build solver (additive summary across perk x stim x augments)
    stage2["joint_build_solver"] = solve_joint_build(
        stat_budget,
        curves,
        crit_rating=crit_rating_est,
        crit_window=crit_rating_window,
        alac_no_zeal=alac_no_zeal,
        alac_with_zeal=alac_zeal,
        acc_rating=acc_for_sum,
        force_bonus_damage=force_bonus_damage,
        bd_mult=bd_mult,
        sheet_crit_from_supercrit=sheet_crit_from_supercrit,
        comp_surge=comp_surge,
        bonus_crit_chance_override=bonus_crit_chance,
        is_tank=is_tank,
    ) if inferred_level == DEFAULT_LEVEL else {"status": "skipped", "reason": "non_85_level", "candidate_count": 0}

    # Authoritative Engine Raw-Hit Build Solver: scores discrete IR 380 builds (+ invisible passive implants
    # and target armor modes) directly against raw zero-variance log hits, falling back to Any-IR hit fitting.
    ebs_res = solve_builds_with_engine(
        fight,
        eng,
        stat_budget,
        curves,
        alac_no_zeal=alac_no_zeal,
        alac_with_zeal=alac_zeal,
        acc_rating=acc_for_sum,
        crit_rating_hint=crit_rating_est,
        crit_window_hint=crit_rating_window,
        ms_relic_proc=ms_relic_proc,
        ps_relic_proc=ps_relic_proc,
        cs_relic_proc=inferred_relic_proc,
        bd_mult=bd_mult,
        force_bonus_damage_hint=force_bonus_damage,
        sheet_crit_from_supercrit_hint=sheet_crit_from_supercrit,
        comp_surge=comp_surge,
        bonus_crit_chance_override=bonus_crit_chance,
        is_tank=is_tank,
    ) if (eng is not None and inferred_level == DEFAULT_LEVEL) else {"status": "skipped", "reason": "no_engine_or_non_85", "candidate_count": 0, "hits_used": 0}
    stage2["engine_build_solver"] = ebs_res

    inferred_passive_implants: list[str] = []
    if ebs_res.get("status") == "matched" and ebs_res.get("best_build"):
        eb_best = ebs_res["best_build"]
        inferred_passive_implants = list(eb_best.get("inferred_passive_implants") or [])
        eb_mult = float(eb_best.get("bd_mult", bd_mult))
        if abs(eb_mult - bd_mult) > 1e-4 and bd_mult_method == "engine":
            if eff_bd_plus_sh is not None:
                force_bonus_damage = eff_bd_plus_sh * eb_mult - 0.1 * curves["std_health"]
            elif force_bonus_damage is not None and bd_mult > 0.0:
                force_bonus_damage = (force_bonus_damage + 0.1 * curves["std_health"]) * (eb_mult / bd_mult) - 0.1 * curves["std_health"]
            bd_mult = eb_mult
            bd_mult_method = "engine_plus_inferred_implant"
        # Promote exact raw-hit-verified discrete IR 380 Mastery & Power when Stage 1 had no direct supercrit Mastery,
        # or when a noisy Mastery Surge supercrit slope landed below the IR 380 gear floor despite <= 0.5% raw-hit fit.
        ir380_mst_floor = (float(stat_budget["gear_mastery"]) + float(stat_budget["base_mastery"])) * mst_mult - 500.0
        noisy_subfloor_ms = (
            mastery_method == "mastery_surge_supercrit_shift"
            and mastery_buffed is not None
            and mastery_buffed < ir380_mst_floor
            and eb_best["median_hit_err_pct"] <= 0.5
        )
        if (eb_best["median_hit_err_pct"] <= 1.2 and mastery_method in ("none", "stage2_discrete_gear_solver")) or noisy_subfloor_ms:
            mastery_buffed = float(eb_best["mastery_buffed"])
            mastery_unbuffed = float(eb_best["mastery_unbuffed"])
            mastery_crit_pct = calc_dr(mastery_buffed, mast_cap, mast_div, inferred_level)
            power_est = float(eb_best["power"])
            power_plus_fp = float(eb_best["power_plus_ftp"])
            mastery_method = "engine_raw_hit_discrete_solver"
        perk_opts = ebs_res.get("guild_perk_options") or []
        if len(perk_opts) == 1 and stage2["zeal_inference"].startswith("likely_"):
            if perk_opts[0] == "zeal":
                stage2["zeal_inference"] = "with_zeal_5pct"
            elif perk_opts[0] in ("none", "fortune"):
                stage2["zeal_inference"] = "no_zeal"
                if perk_opts[0] == "fortune" and stage2["fortune_inference"] == "not_indicated":
                    inferred_fortune_bonus = 0.05
                    stage2["fortune_inference"] = "engine_hit_solver_fortune_5pct"
    elif ebs_res.get("custom_ir_fit"):
        cfit = ebs_res["custom_ir_fit"]
        inferred_passive_implants = list(cfit.get("inferred_passive_implants") or [])
        c_mult = float(cfit.get("bd_mult", bd_mult))
        if abs(c_mult - bd_mult) > 1e-4 and bd_mult_method == "engine":
            bd_mult = c_mult
            bd_mult_method = "engine_plus_inferred_implant"
        if force_bonus_damage is None and cfit.get("fitted_bonus_damage") is not None:
            force_bonus_damage = float(cfit["fitted_bonus_damage"])
            bonus_damage_method = "engine_raw_hit_custom_ir_fit"
        if mastery_buffed is None and cfit.get("fitted_mastery_buffed") is not None:
            mastery_buffed = float(cfit["fitted_mastery_buffed"])
            mastery_unbuffed = float(cfit["fitted_mastery_unbuffed"])
            mastery_crit_pct = calc_dr(mastery_buffed, mast_cap, mast_div, inferred_level)
            if cfit.get("fitted_power_plus_ftp") is not None:
                power_plus_fp = float(cfit["fitted_power_plus_ftp"])
                max_ftp = float(stat_budget.get("max_force_tech_power", 0.0) or 0.0)
                if max_ftp > 0.0:
                    power_est = max(0.0, power_plus_fp - max_ftp)
            mastery_method = "engine_raw_hit_custom_ir_fit"

    # Bonus Damage from a proc rests on a few pairs of hits, the build search on up to 240. When a legal build fits those
    # closely and the two disagree, the pairs were not alike.
    eb_fit = ebs_res.get("best_build") or {}
    if (
        ebs_res.get("status") == "matched" and force_bonus_damage is not None and eb_fit.get("pred_bd")
        and float(eb_fit.get("median_hit_err_pct") or 0.0) <= BUILD_TRUSTED_ERR
        and float(eb_fit.get("inlier_hit_share_pct") or 0.0) >= 60.0
        and abs(force_bonus_damage / float(eb_fit["pred_bd"]) - 1.0) > BUILD_BONUS_MAX_OFF
    ):
        force_bonus_damage = float(eb_fit["pred_bd"])
        bonus_damage_method = "legal_build_from_hits"
        if mastery_buffed is not None:
            power_plus_fp = (force_bonus_damage / float(eb_fit["bd_mult"]) - 0.20 * mastery_buffed) / 0.23
            power_est = max(0.0, power_plus_fp - float(stat_budget.get("max_force_tech_power", 0.0) or 0.0))

    # Mastery from the relic shift alone can be far off, and Power takes up all of the error. Power beyond any legal gear
    # proves it; the few legal builds that give the measured Bonus Damage then tell both better.
    legal_power = (
        float(stat_budget["gear_power"]) + float(stat_budget["base_power"])
        + int(stat_budget.get("augment_slots", 14) or 14) * max(float(a["power"]) for a in stat_budget["augments"].values())
        + max([float(s.get("power", 0)) for s in stat_budget.get("stims") or []] or [0.0])
        + int(stat_budget.get("crystal_slots", 2) or 2) * float(stat_budget.get("crystal_stat", 41) or 41)
    )
    joint = stage2.get("joint_build_solver") or {}
    if (
        mastery_method == "mastery_surge_supercrit_shift"
        and power_est is not None and power_est > legal_power + LEGAL_POWER_SLACK
        and joint.get("status") == "matched" and joint.get("best_build")
        and (joint["best_build"].get("bd_err_pct") or 0.0) <= 1.0
    ):
        mastery_buffed = float(joint["best_build"]["mastery_buffed"])
        mastery_unbuffed = float(joint["best_build"]["mastery_unbuffed"])
        mastery_crit_pct = calc_dr(mastery_buffed, mast_cap, mast_div, inferred_level)
        power_est = float(joint["best_build"]["power"])
        power_plus_fp = power_est + float(stat_budget.get("max_force_tech_power", 0.0) or 0.0)
        mastery_method = "legal_build_from_bonus_damage"

    # Tier 3: Invisible skill-tree passive residual matching (runs at most once, never guesses on ties)
    # Tier 4: elimination + brute-force search over all slots the log does not name (level 85 only).
    hidden_setup: Optional[dict[str, Any]] = None
    if eng is not None and _extra_tree_fqns is None:
        inferred_tree = _infer_invisible_tree_choices(
            fight=fight,
            eng=eng,
            cn_pairs=cn_pairs,
            crit_method=crit_method,
            alacrity_info=alacrity_info,
            force_bonus_damage=force_bonus_damage,
            bonus_damage_method=bonus_damage_method,
            curves=curves,
            stat_budget=stat_budget,
            acc_for_sum=acc_for_sum,
            other_tert=other_tert,
            comp_surge=comp_surge,
            unconstrained_max_tert=unconstrained_max_tert,
            is_tank=is_tank,
            passive_alacrity_override=passive_alacrity,
            crit_rating_est=crit_rating_est,
            stage2=stage2,
            mastery_unbuffed=mastery_unbuffed,
            power_est=power_est,
            c0_base=c0,
            bonus_crit_chance_total=bonus_crit_chance + inferred_fortune_bonus,
        )
        inferred_tactical: Optional[str] = None
        extra_gear: list[str] = []
        if inferred_level == DEFAULT_LEVEL:
            hidden_setup = search_hidden_setup(
                fight, eng, curves, stat_budget, known={i["tier"]: i["fqns"] for i in inferred_tree}
            )
            for s in hidden_setup["slots"]:
                if s["status"] != "found" or s["slot"] == "implants":
                    continue  # hidden implants are decided by solve_builds_with_engine
                if s["slot"] == "tactical":
                    inferred_tactical = s["fits"][0]
                    extra_gear = list(s["fqns"])
                    continue
                tier = next(t for t in eng["unresolved_tree_tiers"] if t["tier"] == s["slot"])
                pick = next(c for c in tier["choices"] if c["fqns"] == s["fqns"])
                inferred_tree.append({
                    "tier": s["slot"], "slot": pick["slot"], "name": pick["name"], "fqns": pick["fqns"],
                    "channel": "setup_search" if s["ruled_out_by_hits"] else "elimination",
                    "detail": "only option left; ruled out: "
                    + ", ".join([x["name"] for x in s["ruled_out_by_log"]] + s["ruled_out_by_hits"]),
                })
        if inferred_tree or extra_gear:
            extra_fqns = [f for item in inferred_tree for f in item["fqns"]]
            rerun = estimate_stats(
                fight,
                level_override=level_override,
                relic_proc_override=relic_proc_override,
                passive_alacrity=passive_alacrity,
                bonus_crit_chance=bonus_crit_chance,
                has_companion_bonus=has_companion_bonus,
                use_engine=use_engine,
                _extra_tree_fqns=extra_fqns,
                _extra_gear_fqns=extra_gear,
                _unknown_buffs=unknown_buffs,
            )
            rerun["meta"]["inferred_tree_choices"] = inferred_tree
            rerun["meta"]["inferred_tactical"] = inferred_tactical
            rerun["meta"]["hidden_setup"] = hidden_setup
            return rerun

    # Sheet Force/Tech Crit Chance assembly (when both Crit Rating and Mastery are known, or directly from supercrit)
    sheet_crit_chance_pct: Optional[float] = None
    if crit_pct_from_rtg is not None and mastery_crit_pct is not None:
        # 5% base + 5% class buff + 1% companion (if enabled) + Mastery + Crit Rating + optional/inferred Fortune
        sheet_crit_chance_pct = (
            0.05 + 0.05 + comp_surge + mastery_crit_pct + crit_pct_from_rtg + bonus_crit_chance + inferred_fortune_bonus
        ) * 100.0
    elif sheet_crit_from_supercrit is not None:
        sheet_crit_chance_pct = sheet_crit_from_supercrit * 100.0

    return {
        "meta": {
            "source_path": fight.source_path,
            "source_format": fight.source_format,
            "player": fight.player_name,
            "discipline": fight.discipline,
            "reported_gear_rating": fight.reported_gear_rating,
            "duration_s": round(fight.duration, 2),
            "total_hits": len(fight.hits),
            "zero_variance_abilities": sorted(zero_var),
            "zero_variance_source": zero_var_source,
            "used_zero_variance": used_zero_var,
            "inferred_level": inferred_level,
            "level_inference_source": level_inference_source,
            "relic_proc_used": inferred_relic_proc,
            "ms_relic_proc_used": ms_relic_proc,
            "ps_relic_proc_used": ps_relic_proc,
            "observed_relic_proc": round(observed_relic_proc, 1) if observed_relic_proc is not None else None,
            "adrenal_used": adrenal_used,
            "engine_used": eng is not None,
            "engine_discipline_file": eng["discipline_file"] if eng is not None else None,
            "engine_passive_alacrity_pct": round(eng_passive_alac * 100.0, 2) if eng is not None else 0.0,
            "observed_gear_fqns": eng.get("observed_gear_fqns", []) if eng is not None else [],
            "observed_tree_choices": eng.get("observed_tree_choices", []) if eng is not None else [],
            "inferred_passive_implants": inferred_passive_implants,
            "inferred_tree_choices": [],
            "inferred_tactical": None,
            "hidden_setup": hidden_setup,
            "unknown_buffs": unknown_buffs,
        },
        "crit": {
            "rating": round(crit_rating_est) if crit_rating_est is not None else None,
            "rating_window": list(crit_rating_window) if crit_rating_window is not None else None,
            "rating_from_crit_mult": round(crit_from_c0) if (crit_from_c0 is not None and math.isfinite(crit_from_c0)) else None,
            "rating_from_relic_dr_slope": round(crit_from_dr_slope) if crit_from_dr_slope is not None else None,
            "crit_pct_from_rating": round(crit_pct_from_rtg * 100.0, 2) if crit_pct_from_rtg is not None else None,
            "base_crit_multiplier_pct": round(c0 * 100.0, 3) if c0 is not None else None,
            "engine_passive_crit_dmg_pct": round(engine_passive_crit_dmg * 100.0, 2),
            "passive_surge_candidates": passive_surge_candidates,
            "implied_bonus_surge_pct": round(implied_bonus_surge * 100.0, 3) if implied_bonus_surge is not None else None,
            "sheet_crit_chance_pct": round(sheet_crit_chance_pct, 2) if sheet_crit_chance_pct is not None else None,
            "autocrit_buff": autocrit_buff_used,
            "autocrit_ratio": round(sc_top_ratio, 5) if sc_top_ratio is not None else None,
            "pre_autocrit_crit_chance_pct": round(p_supercrit_pre_buff * 100.0, 2) if p_supercrit_pre_buff is not None else None,
            "active_bonus_crit_chance_pct": round(sc_active_bonus_cc * 100.0, 2) if sc_active_bonus_cc is not None else None,
            "sheet_crit_from_supercrit_pct": round(sheet_crit_from_supercrit * 100.0, 2) if sheet_crit_from_supercrit is not None else None,
            "method": crit_method,
            "crit_normal_pairs": len(cn_pairs),
            "critical_surge_pairs": len(cs_pairs),
            "critical_surge_clean_ratio": round(cs_clean_ratio, 5) if cs_clean_ratio is not None else None,
            "critical_surge_super_ratio": round(cs_super_ratio, 5) if cs_super_ratio is not None else None,
        },
        "alacrity": alacrity_info,
        "accuracy": accuracy_info,
        "offense": {
            "force_tech_bonus_damage": round(force_bonus_damage, 1) if force_bonus_damage is not None else None,
            "bonus_damage_method": bonus_damage_method,
            "bonus_damage_multiplier": round(bd_mult, 4),
            "bonus_damage_multiplier_method": bd_mult_method,
            "mastery_buffed": round(mastery_buffed) if mastery_buffed is not None else None,
            "mastery_unbuffed": round(mastery_unbuffed) if mastery_unbuffed is not None else None,
            "mastery_sheet": round(mastery_unbuffed * 1.05) if mastery_unbuffed is not None else None,
            "operations_mastery_perk": mastery_perk,
            "mastery_crit_pct": round(mastery_crit_pct * 100.0, 2) if mastery_crit_pct is not None else None,
            "power_plus_force_tech_power": round(power_plus_fp) if power_plus_fp is not None else None,
            "power_est": round(power_est) if power_est is not None else None,
            "power_surge_ratio": round(ps_ratio, 5) if ps_ratio is not None else None,
            "adrenal_ratio": round(adrenal_ratio, 5) if adrenal_ratio is not None else None,
            "mastery_surge_clean_ratio": round(ms_clean_ratio, 5) if ms_clean_ratio is not None else None,
            "mastery_surge_super_ratio": round(ms_super_ratio, 5) if ms_super_ratio is not None else None,
            "mastery_method": mastery_method,
            "mastery_surge_supercrit_corrected": ms_supercrit_corrected,
            "mastery_from_relic_shift": round(ms_shift_mastery) if ms_shift_mastery is not None else None,
            "mastery_conflict": mastery_conflict,
        },
        "stage2_budget_check": stage2,
    }


# Fights agree when Crit Rating is within this many points / total Alacrity within this many percentage points.
CRIT_AGREE_RATING = 75.0
ALACRITY_AGREE_PCT = 0.4


def _largest_agreeing_group(values: dict[int, float], tol: float) -> list[int]:
    """Indices of the largest set of values that lie within +/- tol of one of them."""
    best: list[int] = []
    for center in values.values():
        group = [i for i, v in values.items() if abs(v - center) <= tol]
        if len(group) > len(best):
            best = group
    return best


def compare_fights(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Checks fights of the same player against each other: consensus Crit / Alacrity plus warnings per player."""
    by_player: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for res in results:
        by_player[(res["meta"]["player"] or "Unknown").lstrip("@")].append(res)

    out: list[dict[str, Any]] = []
    for player, fights in by_player.items():
        warnings: list[str] = []
        label = [f.get("label") or f"fight {i + 1}" for i, f in enumerate(fights)]

        crit = {i: float(f["crit"]["rating"]) for i, f in enumerate(fights) if f["crit"]["rating"] is not None}
        agree = _largest_agreeing_group(crit, CRIT_AGREE_RATING)
        # One fight is no consensus, and two groups of the same size are a tie.
        rest = _largest_agreeing_group({i: v for i, v in crit.items() if i not in agree}, CRIT_AGREE_RATING)
        crit_ok = len(agree) >= 2 and len(rest) < len(agree)
        crit_consensus = statistics.median([crit[i] for i in agree]) if crit_ok else None
        for i, f in enumerate(fights):
            if i in crit and (i in agree and crit_ok):
                continue
            if i not in crit:
                match = next(
                    (c for c in f["crit"]["passive_surge_candidates"]
                     if crit_consensus is not None and abs(c["rating"] - crit_consensus) <= CRIT_AGREE_RATING), None)
                if match is not None:
                    warnings.append(
                        f"{label[i]}: fits the other fights' Crit Rating with an unseen "
                        f"+{match['assumed_passive_crit_dmg_pct']:g}% crit damage effect (~{match['rating']})")
                elif f["crit"]["base_crit_multiplier_pct"] is not None:
                    warnings.append(f"{label[i]}: crit damage does not fit the gear budget; no Crit Rating taken")
            elif crit_consensus is not None:
                warnings.append(f"{label[i]}: Crit Rating ~{crit[i]:.0f} disagrees with ~{crit_consensus:.0f} in the other fights")
        if len(crit) >= 2 and not crit_ok:
            warnings.append("Crit Rating differs between fights with no clear majority: "
                            + ", ".join(f"{label[i]} ~{v:.0f}" for i, v in crit.items()))

        alac = {i: float(f["alacrity"]["total_alacrity_pct"]) for i, f in enumerate(fights)
                if f["alacrity"]["total_alacrity_pct"] is not None}
        a_agree = _largest_agreeing_group(alac, ALACRITY_AGREE_PCT)
        a_rest = _largest_agreeing_group({i: v for i, v in alac.items() if i not in a_agree}, ALACRITY_AGREE_PCT)
        alac_ok = len(a_agree) >= 2 and len(a_rest) < len(a_agree)
        alac_consensus = statistics.median([alac[i] for i in a_agree]) if alac_ok else None
        if alac_consensus is not None:
            warnings += [f"{label[i]}: Alacrity {v:.2f}% disagrees with {alac_consensus:.2f}% in the other fights"
                         for i, v in alac.items() if i not in a_agree]
        elif len(alac) >= 2:
            warnings.append("Alacrity differs between fights with no clear majority: "
                            + ", ".join(f"{label[i]} {v:.2f}%" for i, v in alac.items()))
        nearest = min(a_agree, key=lambda i: abs(alac[i] - alac_consensus)) if alac_consensus is not None else None
        out.append({
            "player": player,
            "fights": len(fights),
            "crit_rating": round(crit_consensus) if crit_consensus is not None else None,
            "crit_fights": len(agree) if crit_ok else 0,
            "total_alacrity_pct": round(alac_consensus, 2) if alac_consensus is not None else None,
            "alacrity_fights": len(a_agree) if alac_ok else 0,
            "alacrity_rating_no_zeal": fights[nearest]["alacrity"]["rating_no_zeal"] if nearest is not None else None,
            "alacrity_rating_with_zeal": fights[nearest]["alacrity"]["rating_with_zeal"] if nearest is not None else None,
            "warnings": warnings,
        })
    return out


def format_comparison(results: list[dict[str, Any]], summary: list[dict[str, Any]]) -> str:
    """ASCII report for several fights: one line per fight, then consensus and warnings per player."""
    lines = ["=" * 72, "Fight comparison", "=" * 72]
    for i, r in enumerate(results, 1):
        crit = r["crit"]["rating"]
        alac = r["alacrity"]["total_alacrity_pct"]
        lines.append(
            f"{r.get('label') or f'fight {i}'} | {r['meta']['player'] or 'Unknown'} | {r['meta']['discipline'] or '?'} | "
            f"crit {crit if crit is not None else 'n/a'} | alacrity {f'{alac:.2f}%' if alac is not None else 'n/a'}")
    for s in summary:
        lines.append("-" * 72)
        n = s["fights"]
        if s["crit_rating"] is not None:
            lines.append(f"[OK]   {s['player']}: Crit Rating ~{s['crit_rating']} ({s['crit_fights']} of {n} fights agree)")
        if s["total_alacrity_pct"] is not None:
            lines.append(
                f"[OK]   {s['player']}: Alacrity ~{s['total_alacrity_pct']:.2f}% ({s['alacrity_fights']} of {n} fights agree), "
                f"rating ~{s['alacrity_rating_no_zeal']} (no Zeal) / ~{s['alacrity_rating_with_zeal']} (with 5% Zeal)")
        lines += [f"[WARN] {s['player']}: {w}" for w in s["warnings"]]
    lines.append("=" * 72)
    return "\n".join(lines)


def format_report(result: dict[str, Any]) -> str:
    """Formats the estimation dictionary into an ASCII-safe terminal report."""
    m = result["meta"]
    c = result["crit"]
    al = result["alacrity"]
    ac = result["accuracy"]
    of = result["offense"]
    s2 = result["stage2_budget_check"]

    lines: list[str] = []
    lines.append("=" * 72)
    lines.append("SWTOR Deterministic Stat Estimator")
    if s2["fortune_inference"] == "measured_fortune_5pct":
        lines.append("[INFO] Stage 2 Fortune Check: +5% Fortune directly measured from supercrit sheet-crit residual")
    elif s2["fortune_inference"] == "inferred_fortune_5pct":
        lines.append("[INFO] Stage 2 Fortune Check: +5% Fortune inferred (Mastery overflowed L85 cap without it)")
    elif s2["fortune_inference"] == "possible_fortune_5pct":
        ef = s2.get("empirical_crit_fallback") or {}
        lines.append(
            f"[INFO] Stage 2 Fortune Check: empirical CC {ef.get('empirical_crit_pct')}% exceeds tier rating cap "
            f"-> fits with +5% Fortune (~{ef.get('rating_with_fortune_5pct')} Crit Rating)"
        )

    lines.append("=" * 72)
    hdr = f"Player: {m['player'] or 'Unknown'}"
    if m["discipline"]:
        hdr += f" | Spec: {m['discipline']}"
    if m["reported_gear_rating"]:
        hdr += f" | Reported IR: {m['reported_gear_rating']} (untrusted)"
    lines.append(hdr)
    ev_summary = (
        f"Heals: {m.get('total_heals', 0)} | Hits: {m['total_hits']}"
        if m.get("estimation_mode") == "healer_heal_events"
        else f"Hits: {m['total_hits']}"
    )
    lines.append(
        f"Level: {m['inferred_level']} [{m['level_inference_source']}] | "
        f"Relic proc: {m['relic_proc_used']:.0f}"
        + (f" (measured: {m['observed_relic_proc']:.1f})" if m["observed_relic_proc"] is not None else "")
        + f" | {ev_summary} ({m['duration_s']}s)"
    )
    if m.get("engine_used"):
        lines.append(
            f"SwtorSim Engine: [OK] loaded {m['engine_discipline_file']} "
            f"(passive alacrity: {m['engine_passive_alacrity_pct']:.1f}%)"
        )
    if m.get("unknown_buffs"):
        lines.append("[INFO] Unknown buffs taken out: " + ", ".join(
            f"{b['name']}{' x' + str(b['stacks']) if b['stacks'] > 1 else ''} {100.0 * (b['factor'] - 1.0):+.1f}%"
            for b in m["unknown_buffs"]
        ))
    if m.get("inferred_tree_choices"):
        tree_str = ", ".join(
            f"T{x['tier']} {x['name']} ({x['channel']}: {x['detail']})"
            for x in m["inferred_tree_choices"]
        )
        lines.append(f"[INFO] Inferred Skill Tree: {tree_str}")
    if m.get("inferred_passive_implants"):
        lines.append(f"[INFO] Inferred Implants:   {', '.join(m['inferred_passive_implants'])} (from raw-hit residual fit)")
    if m.get("inferred_tactical"):
        lines.append(f"[INFO] Inferred Tactical:   {m['inferred_tactical']} (from the setup search)")
    if m.get("hidden_setup"):
        hs = m["hidden_setup"]
        narrowed = [
            s for s in hs["slots"]
            if s["status"] == "open" and s["slot"] != "implants" and (s["ruled_out_by_log"] or s["ruled_out_by_hits"])
        ]
        for s in narrowed:
            label = "Tactical" if s["slot"] == "tactical" else f"T{s['slot']}"
            left = ", ".join(s["fits"]) if len(s["fits"]) <= 4 else f"{len(s['fits'])} options"
            out = ", ".join([o["name"] for o in s["ruled_out_by_log"]] + s["ruled_out_by_hits"])
            lines.append(f"[INFO] {label}: not {out}; still possible: {left}")
        unknown = [
            "Tactical" if s["slot"] == "tactical" else f"T{s['slot']}"
            for s in hs["slots"] if s["status"] == "open" and s["slot"] != "implants" and s not in narrowed
        ]
        if unknown:
            lines.append(f"[INFO] Not visible in this log: {', '.join(unknown)}")
    lines.append(
        f"Zero-variance abilities ({len(m['zero_variance_abilities'])}, {m.get('zero_variance_source', 'empirical_log')}): "
        f"{', '.join(m['zero_variance_abilities']) or 'None'}"
    )
    lines.append("-" * 72)

    # Critical
    if c["rating"] is not None:
        lines.append(
            f"[OK]   Critical Rating:     ~{c['rating']} "
            f"(+{c['crit_pct_from_rating']:.2f}% chance & mult | method: {c['method']})"
        )
        lines.append(
            f"       Crit Multiplier:     {c['base_crit_multiplier_pct']:.2f}% "
            f"(from C0 -> {c['rating_from_crit_mult']}, from DR slope -> {c['rating_from_relic_dr_slope']})"
        )
        if c["implied_bonus_surge_pct"] is not None:
            lines.append(f"       Implied Bonus Surge: +{c['implied_bonus_surge_pct']:.2f}% over 50% base")
        if c["sheet_crit_chance_pct"] is not None:
            lines.append(f"       Sheet Force/Tech CC: ~{c['sheet_crit_chance_pct']:.2f}%")
        if c["pre_autocrit_crit_chance_pct"] is not None:
            lines.append(
                f"       Pre-{c['autocrit_buff']} CC: {c['pre_autocrit_crit_chance_pct']:.2f}% "
                f"(ratio {c['autocrit_ratio']:.5f})"
            )
    else:
        cands = c.get("passive_surge_candidates") or []
        if cands:
            cand_str = ", ".join(f"+{x['assumed_passive_crit_dmg_pct']:.0f}% -> ~{x['rating']}" for x in cands)
            lines.append(
                f"[WARN] Critical Rating:     C0 ({c['base_crit_multiplier_pct']:.2f}%) exceeds tier budget "
                f"(unseen +crit dmg suspected: {cand_str})"
            )
        else:
            fb = s2.get("crit_budget_fallback")
            if fb:
                lines.append(
                    f"[WARN] Critical Rating:     No direct signal; budget fallback ~{fb['if_no_zeal']} "
                    f"(no Zeal) / ~{fb['if_with_zeal']} (with Zeal)"
                )
            else:
                lines.append("[WARN] Critical Rating:     Insufficient signals in log")

    # Alacrity
    if al["total_alacrity_pct"] is not None:
        zeal_tag = s2["zeal_inference"]
        lines.append(
            f"[OK]   Alacrity:            ~{al['total_alacrity_pct']:.2f}% "
            f"(GCD {al['gcd_tier']}s | {al['method']})"
        )
        lines.append(
            f"       Alacrity Rating:     ~{al['rating_no_zeal']} (no Zeal) / "
            f"~{al['rating_with_zeal']} (with 5% Zeal) -> budget check: {zeal_tag}"
        )
    else:
        lines.append("[WARN] Alacrity:            Insufficient GCD / tick signals")

    # Accuracy
    off_note = f" ({ac['excluded_offhand_misses']} offhand misses excluded)" if ac.get("excluded_offhand_misses") else ""
    if ac["misses"] == 0:
        lines.append(f"[OK]   Accuracy:            >= {ac['accuracy_pct_min']:.1f}% (>= {ac['rating_min']} rating; 0 misses){off_note}")
    else:
        lines.append(
            f"[WARN] Accuracy:            ~{ac['accuracy_pct_est']:.2f}% (~{ac['rating_est']} rating; "
            f"{ac['misses']}/{ac['total_hits']} misses){off_note}"
        )

    # Offense (Bonus Damage / Bonus Healing, Mastery, Power)
    if of.get("force_tech_bonus_healing") is not None:
        lines.append(
            f"[OK]   Bonus Healing (F/T): ~{of['force_tech_bonus_healing']:.0f} (from {of.get('bonus_healing_method', 'heal_ratio')})"
        )
    if of["force_tech_bonus_damage"] is not None:
        if of.get("bonus_damage_method") == "attack_adrenal_ratio":
            bd_src = f"from {m['adrenal_used']} ratio {of['adrenal_ratio']:.5f}"
        else:
            bd_src = f"from {of.get('bonus_damage_method')}"
        lines.append(f"[OK]   Bonus Damage (F/T):  ~{of['force_tech_bonus_damage']:.0f} ({bd_src})")
    elif of.get("force_tech_bonus_healing") is None:
        lines.append("[INFO] Bonus Damage (F/T):  No Attack Adrenal contrast found")

    if of["mastery_buffed"] is not None:
        if of.get("mastery_method") == "engine_raw_hit_discrete_solver" and (s2.get("engine_build_solver") or {}).get("best_build"):
            ebs_m = s2["engine_build_solver"]
            eb_m = ebs_m["best_build"]
            mr = ebs_m["mastery_buffed_range"]
            lines.append(
                f"[OK]   Mastery (Engine):    ~{of['mastery_buffed']} buffed [{mr[0]}..{mr[1]}] "
                f"(~{of['mastery_unbuffed']} unbuffed, stim={eb_m['stim']}, augs={eb_m['mastery_augs']}M/{eb_m['tertiary_augs']}T, "
                f"hit err {eb_m['median_hit_err_pct']:.2f}%)"
            )
        elif of.get("mastery_method") == "stage2_discrete_gear_solver" and s2.get("discrete_mastery_power"):
            dmp = s2["discrete_mastery_power"]
            mr = dmp["mastery_buffed_range"]
            lines.append(
                f"[INFO] Mastery (Stage 2):   ~{of['mastery_buffed']} buffed [{mr[0]}..{mr[1]}] "
                f"(~{of['mastery_unbuffed']} unbuffed, stim={dmp['best_stim']}, {dmp['recipe_count']} IR380 recipes)"
            )
        else:
            lines.append(
                f"[OK]   Mastery:             ~{of['mastery_buffed']} buffed (~{of['mastery_unbuffed']} unbuffed, "
                f"+{of['mastery_crit_pct']:.2f}% crit)"
            )
    else:
        lines.append("[INFO] Mastery:             No Mastery Surge supercrit shift found")
    if of.get("operations_mastery_perk") and of.get("mastery_sheet") is not None:
        lines.append(
            f"[INFO] Guild perk Operations Mastery: +{100.0 * of['operations_mastery_perk']:.0f}% in this fight; "
            f"character sheet Mastery ~{of['mastery_sheet']}"
        )
    if of.get("mastery_conflict"):
        sheet_mst = of["mastery_conflict"]["sheet_crit_mastery"]
        lines.append(
            "[WARN] Mastery is uncertain: the measured crit chance gives "
            + (f"~{sheet_mst}" if sheet_mst is not None else "an impossible value")
            + f", the relic ~{of['mastery_conflict']['mastery_surge_mastery']} (used). A crit buff may be missing."
        )

    if of["power_plus_force_tech_power"] is not None:
        pwr_split = f" (~{of['power_est']} Power)" if of.get("power_est") is not None else ""
        lines.append(f"[OK]   Power + F/T Power:   ~{of['power_plus_force_tech_power']}{pwr_split}")

    # Stage 2 summary
    if s2["tertiary_sum_no_zeal"] is not None:
        lines.append("-" * 72)
        lines.append(
            f"[INFO] Stage 2 Tertiary Sum: {s2['tertiary_sum_no_zeal']} (no Zeal) / "
            f"{s2['tertiary_sum_with_zeal']} (5% Zeal) | "
            f"L{m['inferred_level']} max feasible: {s2['max_feasible_tertiary']} -> {s2['zeal_inference']}"
        )

    jbs = s2.get("joint_build_solver") or {}
    if jbs.get("status") == "matched" and jbs.get("best_build"):
        bb = jbs["best_build"]
        bd_note = f", BD err {bb['bd_err_pct']:.2f}%" if bb.get("bd_err_pct") is not None else ""
        cc_note = f", CC err {bb['cc_err_pct']:.2f}%" if bb.get("cc_err_pct") is not None else ""
        lines.append(
            f"[INFO] Joint Build Solver:  {jbs['candidate_count']} IR380 builds fit "
            f"(perks={','.join(jbs['guild_perk_options'])} | stims={','.join(jbs['stim_options'])})"
        )
        lines.append(
            f"       Best Fit: perk={bb['guild_perk']}, stim={bb['stim']}, "
            f"augs={bb['mastery_augs']}M/{bb['tertiary_augs']}T, "
            f"Mst={bb['mastery_buffed']} ({bb['mastery_unbuffed']} unbuffed), "
            f"Pwr={bb['power']} (slack {bb['tertiary_slack']:+d}{bd_note}{cc_note})"
        )
    elif jbs.get("status") == "no_ir380_match":
        lines.append("[INFO] Joint Build Solver:  0 legal IR380 builds fit all constraints (likely sub-380 or unmodeled buff)")

    ebs = s2.get("engine_build_solver") or {}
    if ebs.get("status") == "matched" and ebs.get("best_build"):
        eb = ebs["best_build"]
        imp_note = f", implants=+{','.join(eb['inferred_passive_implants'])}" if eb.get("inferred_passive_implants") else ""
        lines.append(
            f"[OK]   Engine Hit Solver:   {ebs['candidate_count']} IR380 builds fit {ebs['hits_used']} raw hits "
            f"(perks={','.join(ebs['guild_perk_options'])} | stims={','.join(ebs['stim_options'])}{imp_note})"
        )
        lines.append(
            f"       Best Hit Fit: perk={eb['guild_perk']}, stim={eb['stim']}, "
            f"augs={eb['mastery_augs']}M/{eb['tertiary_augs']}T, "
            f"Crit={eb['crit_rating']}, Mst={eb['mastery_buffed']}, Pwr={eb['power']} "
            f"(median err {eb['median_hit_err_pct']:.2f}%, p90 {eb['p90_hit_err_pct']:.2f}%)"
        )
    elif ebs.get("status") == "no_ir380_match":
        cfit = ebs.get("custom_ir_fit")
        if cfit:
            imp_note = f", implants=+{','.join(cfit['inferred_passive_implants'])}" if cfit.get("inferred_passive_implants") else ""
            mst_note = f", Mst~{cfit['fitted_mastery_buffed']}" if cfit.get("fitted_mastery_buffed") else ""
            lines.append(
                f"[INFO] Engine Hit Solver:   Sub-380 / custom gear fit across {ebs['hits_used']} raw hits -> "
                f"BD~{cfit['fitted_bonus_damage']:.0f}{mst_note}{imp_note} "
                f"(median err {cfit['median_hit_err_pct']:.2f}%, p90 {cfit['p90_hit_err_pct']:.2f}%)"
            )
        else:
            lines.append(
                f"[INFO] Engine Hit Solver:   0 legal IR380 builds matched {ebs['hits_used']} raw hits within 1.5%"
            )

    if s2["fortune_inference"] == "measured_fortune_5pct":
        lines.append("[INFO] Stage 2 Fortune Check: +5% Fortune directly measured from supercrit sheet-crit residual")
    elif s2["fortune_inference"] == "inferred_fortune_5pct":
        lines.append("[INFO] Stage 2 Fortune Check: +5% Fortune inferred (Mastery overflowed L85 cap without it)")
    elif s2["fortune_inference"] == "possible_fortune_5pct":
        ef = s2.get("empirical_crit_fallback") or {}
        lines.append(
            f"[INFO] Stage 2 Fortune Check: empirical CC {ef.get('empirical_crit_pct')}% exceeds tier rating cap "
            f"-> fits with +5% Fortune (~{ef.get('rating_with_fortune_5pct')} Crit Rating)"
        )

    lines.append("=" * 72)
    return "\n".join(lines)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic SWTOR stat estimator from Parsely HTML or raw .txt combat logs.")
    parser.add_argument("log_path", type=Path, nargs="+", help="Saved Parsely .htm/.html or raw SWTOR .txt combat log(s). Several logs are compared.")
    parser.add_argument("--fight", type=int, default=None, help="1-based fight index for raw .txt logs (default: longest).")
    parser.add_argument("--player", type=str, default=None, help="Player name to inspect in a multi-player raw .txt raid log.")
    parser.add_argument("--all-players", action="store_true", help="Estimate stats for every player in the chosen fight of a raw .txt raid log.")
    parser.add_argument("--list-fights", action="store_true", help="List combat segments in a raw .txt log and exit.")
    parser.add_argument("--compare", action="store_true", help="Compare all fights of the log(s) and warn when a player's stats disagree.")
    parser.add_argument("--min-duration", type=float, default=45.0, help="Shortest fight in seconds used by --compare (default: 45).")
    parser.add_argument("--level", type=int, default=None, help="Override character level (e.g. 80 or 85).")
    parser.add_argument("--relic-proc", type=float, default=None, help="Override relic proc rating (e.g. 4220 or 5988).")
    parser.add_argument("--passive-alacrity", type=float, default=0.0, help="Known spec passive alacrity fraction (e.g. 0.03).")
    parser.add_argument("--bonus-crit-chance", type=float, default=0.0, help="Extra flat crit chance fraction (e.g. 0.05 for guild Fortune perk).")
    parser.add_argument("--no-companion-bonus", action="store_true", help="Assume no +1%% Legacy Companion bonuses.")
    parser.add_argument("--no-engine", action="store_true", help="Disable SwtorSim engine context (spec-agnostic ratio mode only).")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON output.")
    args = parser.parse_args(argv)

    if args.list_fights:
        for path in args.log_path:
            for f in list_txt_fights(path):
                print(f"Fight {f['fight']:2d} | {f['duration_s']:6.1f}s | {f['hits']:4d} hits | target: {f['target'] or 'N/A'}")
        return 0

    def run(path: Path, fight_index: Optional[int], player_name: Optional[str] = None) -> dict[str, Any]:
        return estimate_stats(
            load_log(path, fight_index=fight_index, player_name=player_name or args.player),
            level_override=args.level,
            relic_proc_override=args.relic_proc,
            passive_alacrity=args.passive_alacrity,
            bonus_crit_chance=args.bonus_crit_chance,
            has_companion_bonus=not args.no_companion_bonus,
            use_engine=not args.no_engine,
        )

    if args.all_players:
        path = args.log_path[0]
        players = list_txt_players(path, fight_index=args.fight) if path.suffix.lower() == ".txt" else [None]
        all_res: list[dict[str, Any]] = []
        for pname in players:
            f = load_log(path, fight_index=args.fight, player_name=pname)
            if len(f.hits) < 10 and len(f.heals) < 20:
                continue
            all_res.append(estimate_stats(
                f,
                level_override=args.level,
                relic_proc_override=args.relic_proc,
                passive_alacrity=args.passive_alacrity,
                bonus_crit_chance=args.bonus_crit_chance,
                has_companion_bonus=not args.no_companion_bonus,
                use_engine=not args.no_engine,
            ))
        if args.json:
            print(json.dumps(all_res, indent=2))
        else:
            print("=" * 96)
            print(f"All-Player Raid Summary ({path.name})")
            print("-" * 96)
            print(f"{'Player':16s} {'Spec':25s} {'IR':>4s} {'Crit':>6s} {'Alac':>7s} {'BD':>7s} {'Mastery':>9s} {'Method'}")
            print("-" * 96)
            for r in all_res:
                m, c, al, of = r["meta"], r["crit"], r["alacrity"], r["offense"]
                ir_s = str(m["reported_gear_rating"] or "-")
                cr_s = str(c["rating"]) if c["rating"] is not None else "-"
                al_s = f"{al['total_alacrity_pct']:.2f}%" if al["total_alacrity_pct"] is not None else "-"
                bd_s = (
                    f"{of['force_tech_bonus_damage']:.0f}"
                    if of["force_tech_bonus_damage"] is not None
                    else (f"H:{of['force_tech_bonus_healing']:.0f}" if of.get("force_tech_bonus_healing") is not None else "-")
                )
                ms_s = str(of["mastery_buffed"]) if of["mastery_buffed"] is not None else "-"
                mm_s = of["mastery_method"] if of["mastery_buffed"] is not None else ""
                print(f"{(m['player'] or '?')[:16]:16s} {(m['discipline'] or '?')[:25]:25s} {ir_s:>4s} {cr_s:>6s} {al_s:>7s} {bd_s:>7s} {ms_s:>9s} {mm_s}")
            print("=" * 96)
        return 0

    if args.compare or len(args.log_path) > 1:
        results: list[dict[str, Any]] = []
        for path in args.log_path:
            if args.compare and args.fight is None and path.suffix.lower() == ".txt":
                picks = [(f["fight"], f"{path.stem} #{f['fight']} {f['target']}") for f in list_txt_fights(path)
                         if f["duration_s"] >= args.min_duration and f["hits"] > 0]
            else:
                picks = [(args.fight, path.stem)]
            for fight_index, fight_label in picks:
                results.append({"label": fight_label, **run(path, fight_index)})
        if not results:
            print("[FAIL] No fight long enough to compare.")
            return 1
        summary = compare_fights(results)
        print(json.dumps({"summary": summary, "fights": results}, indent=2) if args.json else format_comparison(results, summary))
        return 0

    result = run(args.log_path[0], args.fight)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(format_report(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
