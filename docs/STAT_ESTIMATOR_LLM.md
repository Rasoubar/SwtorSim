# SWTOR Deterministic Stat Estimator — Technical Specification (LLM Handoff)

## 1. Purpose & Entry Points
- **Primary implementation:** `SwtorSim/tools/estimate_stats.py` (single-file CLI + importable Python module, ~2,660 LOC).
- **Test suite:** `SwtorSim/tests/test_estimate_stats.py` (28/28 `unittest` tests passing).
- **Goal:** Deterministically invert a single SWTOR combat fight (Parsely `.htm`/`.html` export or raw SWTOR `.txt` log) into exact character stats (`Critical Rating`, `C0`, `Sheet Crit Chance`, `Alacrity`, `Accuracy`, `Bonus Damage`, `Mastery`, `Power`, `Zeal`/`Fortune` guild perks) with **zero AI** and **no cross-fight hit pooling** (gear swaps between fights are possible).
- **Target game version:** Level 85 (`DEFAULT_LEVEL = 85`, `DEFAULT_RELIC_PROC = 5988.0`, `KNOWN_RELIC_PROCS = (5988.0, 4220.0)`), IR 380 + Aug 318 leaderboard stat budget mirrored from `tools/build_leaderboard_rules.py` / `functions/_lib/legality.js`.
- **Execution modes:**
  - **Engine-backed (default):** Hydrates `SwtorSim` (`src.swtorsim.*`, `data/extractor/live/parsed`) via `build_engine_context(fight, level)`.
  - **Standalone (`--no-engine`):** Degrades gracefully if `SwtorSim` or `data/extractor/` is absent; uses empirical zero-variance detection and `_FALLBACK_*` constants.

---

## 2. Core Data Structures
- `HitRecord`: `(t, ability, dmg, raw_dmg, is_crit, is_miss, dtype, hp_pct, sub30, pbuffs: dict[str, int], tdebuffs: dict[str, int])`.
- `ParsedFight`: `(source_path, source_format, player_name, discipline, duration, target_name, target_max_hp, hits, reported_gear_rating, observed_buffs, observed_debuffs, observed_abilities, cast_times)`.
- `eng` (`dict` from `build_engine_context`):
  - `bonus_damage_multiplier`: baseline `%` BD multiplier (e.g. `1.05` from class buff; duplicate class-buff passives in blueprints are skipped via `_CLASS_BUFF_TOKENS`).
  - `passive_alacrity`, `base_tick_by_name`, `offhand_abilities`, `passive_crit_dmg_by_name`, `passive_crit_chance_by_name`.
  - `crit_chance_buffs`: blueprint-discovered pure crit-chance buffs (`delta_p >= 0.20`, zero damage/crit-damage contamination in the same effect).
  - `fixed_damage_meta`: zero-variance Force/Tech abilities (`attack_type in (3, 4)` and `abs(shp_max - shp_min) < 1e-6`, `coeff > 0`) with `{coeff, shp, mit, damage_type, bonus_armor_pen, total_mult}`.
  - `_player`, `_dummy`, `_base_player_effects`, `_base_dummy_effects`, `_effects_by_name`, `_action_data_by_name`, `_hit_mod_cache`.

---

## 3. Exact Mathematical Pipeline (`estimate_stats`)

### Stage 0: Combat Curves (`load_level_curves(level)`)
SWTOR DR curve (from `src/swtorsim/combat_curves.py` or built-in L85/L80 constants):
$$\text{DR}(R, \text{cap}, \text{div}, L) = \text{cap} \cdot \left(1 - \left(1 - \frac{0.01}{\text{cap}}\right)^{\frac{R}{L \cdot \text{div}}}\right)$$
Exact inverse `inv_dr(pct, cap, div, L)` and delta-inversion `invert_dr_delta(delta_pct, proc_rating, cap, div, L)` via bisection.
- L85 constants: `std_health = 21810.0`, `crit` (`cap=0.30, div=2.41`), `alacrity` (`cap=0.30, div=3.20`), `accuracy` (`cap=0.30, div=3.20`), `mastery` (`cap=0.20, div=12.93`).

### Stage 1A: Log Parsing & Timeline Reconstruction
- `parse_parsely_html(path)` parses Parsely Log View (`Table 44` event log) + metadata header.
- `parse_raw_txt_log(path, fight_index=None)` splits fights on `EnterCombat`/`ExitCombat` or idle gaps, handles `[=]` self-target shorthand, pre-pull `Operation Debuffs`, `ModifyCharges`, `ApplyEffect`/`RemoveEffect`, and `DisciplineChanged`.

### Stage 1B: Engine Hydration & Per-Hit Modifier Evaluation
- `build_engine_context(fight, level)` loads discipline base abilities/passives + any skill-tree choice or gear/implant FQN (`gear_abilities_talents.json`) whose name appears in `observed_buffs | observed_debuffs | observed_abilities`.
- `evaluate_hit_modifiers(eng, ability_name, sub30, pbuffs, tdebuffs)` instantiates active player/dummy effects for that hit, sets `dummy.current_hp` (`0.20` if `sub30` else `0.90`), and calls `combat_math.handle_modifiers` + `combat_math.handle_mitigation` (memoized in `_hit_mod_cache`). Returns `{bonus_crit_chance, bonus_crit_modifier, bonus_armor_pen, total_multiplier, mit}`.

### Fights and Proc Pairs
- `fight_segments(raw_events)`: the only place that splits a log (`WIPE_PAUSE_S`). Fight numbers follow from it.
- `_against_plain_hits(pairs, gain)`: pairs with another proc in `pbuffs` have `base = gain / (r - 1) - other`; `_cluster_support` prefers clusters with two or more pairs. Proc ratios above `1 + PROC_MAX_GAIN` are dropped.
- `legal_build_from_hits`: a build within `BUILD_TRUSTED_ERR` of the hits replaces a Bonus Damage more than `BUILD_BONUS_MAX_OFF` away.

### Stage 1B2: Unknown Buffs (`measure_unknown_buffs`, `remove_unknown_buffs`)
- Fixed-damage hits, known modifiers divided out, are grouped by health share, crit terms and relic / adrenal state. For each `(buff, stacks)` that `_effects_by_name` lacks, the median log difference with / without is its factor; the buff that explains most is removed first, then the rest is measured again.
- `_class_buff_damage_sign` reads all player-class abilities: `0` = cannot change damage (skipped), `+1 / -1` = only that direction is accepted, `None` = not a class buff (boss, NPC).
- Every hit is divided by the factors, then the whole estimate runs on the corrected fight. If the engine build solver matches only the untouched fight, that result is kept (`meta.unknown_buffs` empty).

### Stage 1C: Critical Multiplier, Crit Rating, and Supercrit Inversion
1. **Zero-variance selection:** `fixed_damage_meta.keys()` (engine) or `detect_zero_variance_abilities(hits)` (empirical fallback).
2. **Matched Crit/Normal pairing:** Groups zero-variance hits by `(ability, sub30, canonical_pbuffs, canonical_tdebuffs)` excluding `AUTOCRIT_BUFFS` and `Critical Surge`. Computes per-ability $C_0 = (\text{crit}/\text{normal} - 1) - \text{passive\_crit\_dmg\_by\_name}[ab]$. Guards against stray single pairs (`TestCritPairingAndComparison`) and unseen all-fight crit-damage effects.
   When a single pair with fewer than `CRIT_PAIR_WEAK_HITS` hits wins, `_pooled_crit_pairs` compares normals with the most common crit size across buff states (known modifiers divided out, `active_cc <= MS_SAFE_ACTIVE_CC`) and replaces it if they disagree by more than 0.4%, unless most of the ability's own pooled pairs confirm it or fewer than two pooled pairs agree.
3. **Critical Surge DR slope:** Pairs hits with/without `Critical Surge` under identical state to measure $\Delta C = C_{\text{proc}} - C_0$, then solves $R_{\text{crit}}$ via `invert_dr_delta(dC, relic_proc, ...)`.
4. **C0 overflow guard:** If `crit_from_c0` overflows `max_feasible_tertiary(budget) - other_tert` (indicating an unmodeled passive crit-damage offset), prefers `crit_from_dr_slope` or emits `passive_surge_candidates` (`+5%`, `+10%`, `+15%`, `+30%`).
5. **Generalized Supercrit inversion:** (a buff the engine knows but that changes none of the fixed-damage abilities is skipped) For any blueprint-discovered crit-chance buff with $\Delta p \ge 0.20$ (e.g. `Shadowcraft` `+1.0`, `Recklessness` `+0.60`), pairs supercrit hits ON vs OFF under identical state:
   $$R_{\text{sc}} = \frac{1 + C_0 (p + \Delta p)}{1 + C_0 \cdot \max(1, p)}$$
   Solves both branches ($p < 1$ and $p \ge 1$) and disambiguates using per-hit `active_above_sheet = hm["bonus_crit_chance"]` so $p_{\text{sheet}} = p - \text{active\_above\_sheet} \in [0.15, 0.65]$.

### Stage 1D: Alacrity & Accuracy
- **Alacrity:** Extracts instant-cast GCD mode (`1.5 / (1 + alac)`) and periodic DoT tick intervals (`base_tick / (1 + alac)` from `base_tick_by_name`). Subtracts `eng["passive_alacrity"]`, then inverts DR curve for both `no_zeal` and `with_zeal (+0.05)`.
- **Steady ticks (`_steady_tick`):** gaps within `TICK_WINDOW` of the usual one form a run; the first gap of a run is dropped, the rest is averaged, abilities weighted by covered time. The GCD tier clamps from below; the next shorter tier counts only when the ticks are within `GCD_TIER_REACH` of what it needs.
- **Build search:** `_stims_in_log` limits the stims to the logged one; builds within `SHEET_CC_TIGHT` of the measured sheet crit chance win unless their hit error is more than `SHEET_CC_MAX_EXTRA_ERR` worse. An older relic tier is only accepted below `RELIC_TIER_MAX_ERR`.
- **Accuracy:** Excludes `offhand_abilities` misses. `0` non-offhand misses -> `>= 110%` floor (`inv_dr(0.10, ...)`). Otherwise estimates from empirical non-offhand miss rate.

### Stage 1E: Bonus Damage, Mastery, Power, and Phase 1 Fortune
- **`bd_mult`:** Measured via `_measure_bonus_damage_multiplier(..., eng=eng)` using `Mastery Surge` ratio + per-hit `evaluate_hit_modifiers`; falls back to `eng["bonus_damage_multiplier"]`.
- **Bonus Damage (`force_tech_bonus_damage`) priority chain:**
  1. `Attack Adrenal` ratio (`+1005` Polybiotic / `+725` Kyrprax Power -> `+0.23 * P_adr`).
  2. `Power Surge` ratio (`+0.23 * relic_proc`).
  3. `Mastery Surge` ratio (`+0.20 * 1.05 * relic_proc`). Pairs with `active_cc <= MS_SAFE_ACTIVE_CC` are preferred; otherwise the supercrit gain `(1 + C0 * max(1, p + dp)) / (1 + C0 * max(1, p))` is divided out (`mastery_surge_supercrit_corrected`), and that ratio is not used to measure Mastery.
  4. `engine_base_damage_normal_hits` fallback: per zero-variance normal hit, uses `evaluate_hit_modifiers` (`denom = hm["mit"] * hm["total_multiplier"]`) to invert $\text{BD} = (D / \text{denom} - \text{shp} \cdot \text{std\_health}) / \text{coeff}$.
- **Mastery:**
  0. `_operations_mastery_perk`: factor on Mastery from `(ms_ratio - 1) * base / (0.20 * proc)` with `base` from Power Surge and / or the adrenal (within 1% of each other, not below full gear). It goes into `stat_budget["mastery_perk"]`; everything uses `mastery_mult(budget)` instead of 1.05. `mastery_buffed` = in the fight, `mastery_sheet` = unbuffed x 1.05.
  0. `legal_build_from_bonus_damage`: replaces (1) when it leaves Power above the legal maximum + `LEGAL_POWER_SLACK` and `solve_joint_build` matches the Bonus Damage within 1%. Order otherwise: (2) is preferred. (1) is used when (2) is missing, outside the plausible range, or more than `MASTERY_CONFLICT_RATING` away (`offense.mastery_conflict`, warning in the report). (1) is always reported as `mastery_from_relic_shift`.
  1. `mastery_surge_supercrit_shift`: inverts `Mastery` from the `Mastery Surge` supercrit ratio shift via `invert_dr_delta`.
  2. `supercrit_sheet_crit_inversion` (no `Mastery Surge` needed): $\text{mast\_cc} = p_{\text{sheet}} - (0.05 + 0.05 + \text{comp} + \text{crit\_pct\_from\_rtg} + \text{bonus\_cc})$, then `inv_dr(mast_cc, ...)`.
- **Recursive Phase 1 Fortune (`+5%` Crit guild perk):**
  - Without `Mastery Surge`: if inverted unbuffed Mastery `> max_feasible_mastery(budget) + 500` (at L85 IR 380, the full legal Mastery band spans only `0.76%` crit, so `+5%` Fortune explodes Mastery to `~56k+`), recurses with `bonus_cc = +0.05`; if unbuffed Mastery snaps inside `max_feasible_mastery(budget) + 500` and `zeal_inference != "with_zeal_5pct"`, sets `fortune_inference = "inferred_fortune_5pct"`.
  - With `Mastery Surge`: if `sheet_crit_from_supercrit - base_sheet_no_fortune` is in `[0.04, 0.06]` and `zeal_inference != "with_zeal_5pct"`, sets `fortune_inference = "measured_fortune_5pct"`.
- **Power:** `power_plus_ft = (BD / bd_mult - 0.20 * mastery_buffed) / 0.23`; `power_est = power_plus_ft - 11740.0` (L85 IR 380 Force/Tech Power).

### Stage 2: Exact Leaderboard Stat-Budget Feasibility & Multi-Fight Comparison
- `is_stat_combination_feasible(mastery, power, tertiary, budget)` / `max_feasible_tertiary` / `max_feasible_mastery`: exact enumeration over 14 augments, 2 crystals, and Versatile/Proficient stims (`tolerance = 25`).
- Resolves `zeal_inference` (`no_zeal` vs `with_zeal_5pct`), flags empirical crit-rate overflow (`possible_fortune_5pct` when no Phase 1 crit signal exists), and supplies clearly labeled budget fallbacks only when Stage 1 has no signal.
- `compare_fights(results)`: groups fights by player (never pooling raw hits) and warns on Crit Rating (`>75`) or Alacrity (`>0.4%`) disagreements or unseen passive crit-damage offsets.

### Stage 3: Hidden Setup Search (level 85, engine only, runs once)
- `eliminate_unlogged_options(fight, eng)`: per open tier (`unresolved_tree_tiers`) and the tactical (`candidate_tacticals`, only when none was logged), drops options whose must-log effect (`_must_log_rules`) had `>= SETUP_MIN_CHANCES` triggers and never appeared. Rules with conditions, unusual triggers, extra targets or a cast-triggered debuff are skipped, which only keeps the option.
- `_SetupEvidence`: groups hits by `(ability, modifier state)`; `score(changes)` fits Bonus Damage + weapon damage (robust least squares, weapon prior `3951 +-10%`), one crit multiplier and one crit chance per setup, and returns `(chi2 - 2 logL, chi2 / dof)`. **Every setup must be scored on the same hits:** the supercrit cutoff uses the unchanged modifiers (otherwise talents that add crit chance win by dropping hits).
- `search_hidden_setup(...)`: options with the same effect on every hit form one class; full product up to `SETUP_MAX_COMBOS`, else one-slot-at-a-time search. Changes of several options are combined by multiplying damage factors and adding crit terms (approximation).
- A class is dropped when it is `SETUP_MIN_RATIO x max(1, misfit)` worse than the best and `misfit <= SETUP_MAX_MISFIT`. `found` = one option left. Found talents / tactical go into the usual single rerun; hidden implants are varied but decided by `solve_builds_with_engine`. Tiers settled by `_infer_invisible_tree_choices` come first and are kept.
- Output: `meta.hidden_setup` (`slots[].fits / ruled_out_by_log / ruled_out_by_hits / testable`), `meta.inferred_tactical`.

---

## 4. Known Failure Modes & Root Causes (Extension Backlog)

| # | Failure Mode | Root Cause in Current Code | Exact Hook / Fix Path |
|---|---|---|---|
| 1 | **Hidden talents / tacticals often stay open** | Stage 3 needs a trace: no must-log effect and no measurable change = cannot be told apart. Procs whose own effect is hidden are not simulated for candidates. | Stage 3; a better damage model for boss fights (lower `misfit`) would let the hit test run more often. |
| 2 | **Dynamic player-stat buffs (e.g. `Penetrating Death` armor pen) ignored in `evaluate_hit_modifiers`** | `evaluate_hit_modifiers` attaches `pbuffs` to `player.effects` and calls `handle_modifiers` + `handle_mitigation`, but does **not** re-run `player.recalculate_stats()` or extract `STAT_cbt_armor_penetration` (`0.125`/stack) from `ActiveEffect` branches into `mods["bonus_armor_pen"]`. | In `evaluate_hit_modifiers`, aggregate `STAT_cbt_armor_penetration` (and any `modify_stat` player-stat buffs) from active `pbuffs` into `mods["bonus_armor_pen"]` before `handle_mitigation`. |
| 3 | **Same-millisecond buff consumption ordering** | SWTOR logs sometimes emit `RemoveEffect` for a consumed proc (e.g. `Hungering Blade`, `Recklessness`) on the exact same timestamp (`0.000s`) *before* the `Damage` line it buffed, or emit `ApplyEffect` (`Shadowcraft` on stealth-break) before/after the triggering hit. | Track `(prev_stacks, remove_ts)` in parsers; for known on-hit-consumed buffs removed at `t == hit.t`, preserve `prev_stacks` on that hit. |
| 4 | **White-damage / weapon-heavy specs have sparse zero-variance hits** | `fixed_damage_meta` strictly excludes weapon attacks (`attack_type in (1, 2)`) and variable `shp_min < shp_max` abilities. Specs like Carnage, Rage, Marksman, Fury have few Force/Tech zero-variance ticks. | Add a secondary paired-window median estimator over weapon hits (using IR 380 `Main_hand_min/max` midpoint & variance bounds) gated behind low zero-variance pair count. |
| 5 | **Hardcoded Alacrity buff exclusion & off-GCD filtering** | GCD estimation filters a static list of Alacrity buff names instead of discovering Alacrity-modifying effects (`STAT_cbt_alacrity_rating` / `alacrity_percentage`) and `gcd == 0` abilities from blueprints. | Extend `build_engine_context` to populate `alacrity_buffs: set[str]` and `off_gcd_abilities: set[str]` from blueprints, mirroring `crit_chance_buffs`. |
| 6 | **100%-crit / no-proc / short fights** | Without normal hits on zero-variance abilities or relic/adrenal procs, Stage 1 has no direct ratio for `C0` or `BD`. | Empirical crit fallback has high variance on `<100` hits; `engine_base_damage_normal_hits` requires accurate passive/armor-pen modeling (#1 and #2). |
| 7 | **Off-IR weapon Force/Tech Power split** | `power_est` subtracts constant `11740.0` (`max_force_tech_power` at IR 380) from `power_plus_force_tech_power`. | `power_plus_force_tech_power` remains exact; only the `Power` vs `Force/Tech Power` split drifts if mainhand/offhand IR != 380. |
| 8 | **Cross-spec live validation coverage** | Validated on Hatred Assassin (`Player 3`), Dirty Fighting (tests), Bodyguard Mercenary (`Swampert`), and 28 synthetic tests; not yet batch-tested across all 24 disciplines. | Run batch regression across live Level 85 logs for all 24 specs to catch blueprint name/effect mapping gaps. |

---

## 5. Strict Invariants (Do Not Violate When Modifying)
1. **Never alter `combat_math.py`'s critical damage multiplier formula.**
2. **Never use magnitude heuristics** (`val / 100 if val > 1 else val`); honor `mod.is_percent` and blueprint decimal fractions.
3. **Never pool hits across separate fights** inside `estimate_stats` (use `compare_fights` for cross-fight checks).
4. **Never override Stage 1 direct measurements with Stage 2 budget caps**; Stage 2 is strictly for Zeal/Fortune disambiguation, feasibility warnings, and clearly labeled no-signal fallbacks.
5. **Zeal (+5% Alacrity) and Fortune (+5% Crit) are mutually exclusive guild set perks.**
