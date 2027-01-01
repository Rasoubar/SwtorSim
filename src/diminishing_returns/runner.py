"""Run the sim over a crit sweep and hand the fights to the crit-or-Mastery fit."""

import os
import random
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from multiprocessing import Pool, cpu_count

import numpy as np

from src.diminishing_returns.config import (
    CHART_PAIRS,
    CHECK_PAIR,
    VARIANT_ORDER,
    DrConfig,
    SpecEntry,
    alacrity_rating_of,
    build_stat_name,
    relic_line,
    with_relics,
)
from src.diminishing_returns.fit import Analysis, CritCurves, analyze, clearly_better_range, locked_up_fights
from src.diminishing_returns.raw import RawRun, load_raw, raw_results_path, save_raw
from src.swtorsim.combat_curves import (
    CRITICAL_CHANCE_TARGET,
    CRITICAL_DAMAGE_TARGET,
    CRITICAL_RATING,
    derived_stat,
)
from src.swtorsim.config_load import expand_force_tech_power, load_from_run_config
from src.swtorsim.settings import (
    apply_engine_settings,
    get_data_environment,
    is_projectile_flight_time_enabled,
    set_data_environment,
    set_stem_matching,
)
from src.swtorsim.setup import prepare_simulation

# Fights continue past the plotted max so the curve is not fitted on its edge.
FIT_MARGIN = 1000.0

_STATE: dict = {}


@dataclass
class SpecResult:
    """One spec, ready to plot."""

    name: str
    analysis: Analysis
    alacrity: float
    gear_label: str
    game_version: str
    author: str


def run_specs(dr: DrConfig, names: list[str] | None = None) -> Iterator[SpecResult]:
    """Simulates the selected specs (all by default) and yields each as it finishes."""
    if not dr.specs:
        raise ValueError("DR config has no specs.")
    selected = select_specs(dr, names)
    set_stem_matching(dr.specs[0].run_config.enable_stem_matching)
    return (run_spec(dr, dr.specs[index], index) for index in selected)


def select_specs(dr: DrConfig, names: list[str] | None) -> list[int]:
    """Indices of the named specs. A name may be either half of 'Hatred/Serenity'."""
    if not names:
        return list(range(len(dr.specs)))
    selected: list[int] = []
    for name in names:
        wanted = name.strip().casefold()
        found = [
            index for index, spec in enumerate(dr.specs)
            if wanted == spec.name.casefold() or wanted in spec.name.casefold().split("/")
        ]
        if not found:
            known = ", ".join(spec.name for spec in dr.specs)
            raise ValueError(f"No DR spec named '{name}'. Known specs: {known}.")
        selected.extend(index for index in found if index not in selected)
    return selected


def run_spec(dr: DrConfig, spec: SpecEntry, spec_index: int) -> SpecResult:
    """Simulates one spec under the relic pairs, saves the fights, then fits them."""
    started = time.perf_counter()
    check_count = min(dr.power_crit_check_samples, dr.samples_per_variant)
    print(
        f"\n{spec.name}: {dr.samples_per_variant} fights per chart relic pair, "
        f"{check_count} for the {relic_line(CHECK_PAIR)} check"
    )
    reference = _load_quietly(spec.run_config)
    build_stats = reference.stats_config["stats"]
    crit, mastery, seeds = _sample_design(dr, build_stats, spec_index)
    check_index = np.linspace(0, len(crit) - 1, check_count).round().astype(int)
    indices = {key: np.arange(len(crit)) for key in CHART_PAIRS}
    indices[CHECK_PAIR] = check_index
    dps = _run_variants(dr, spec, crit, mastery, seeds, indices)

    run = RawRun(
        spec_name=spec.name,
        crit=crit,
        mastery=mastery,
        seeds=seeds,
        dps=dps,
        check_index=check_index,
        mastery0=float(build_stats["Mastery"]),
        build_crit=float(build_stats[build_stat_name(dr.sweep_stat)]),
        alacrity=alacrity_rating_of(spec.run_config),
        sweep_min=dr.sweep_min,
        sweep_max=dr.sweep_max,
    )
    path = save_raw(run, raw_results_path(spec.name))
    print(f"Saved fights to {path}")
    result = _fit_result(dr, run)
    print(f"Finished {spec.name} in {time.perf_counter() - started:.1f}s")
    return result


def refit_raw(path: str, dr: DrConfig) -> SpecResult:
    """Fits saved fights again, without simulating."""
    run = load_raw(path)
    print(f"\nRefitting {run.spec_name} from {path} ({len(run.crit)} fights per chart pair)")
    if run.sweep_min != dr.sweep_min or run.sweep_max != dr.sweep_max:
        print(f"  saved sweep is {run.sweep_min:g}..{run.sweep_max:g}; the plot uses that range")
    return _fit_result(dr, run)


def _crit_curves(level: int) -> CritCurves:
    """Caps and divisors calc_dr uses for critical chance and critical damage.

    The curve row is whatever the active data environment has at this level.
    The exponent still divides by this level, including when the row is clamped.
    """
    chance_divisor, chance_cap = derived_stat(CRITICAL_RATING, level, CRITICAL_CHANCE_TARGET)
    damage_divisor, damage_cap = derived_stat(CRITICAL_RATING, level, CRITICAL_DAMAGE_TARGET)
    return CritCurves(
        level=level,
        chance_cap=chance_cap,
        chance_divisor=chance_divisor,
        damage_cap=damage_cap,
        damage_divisor=damage_divisor,
    )


def _crit_curves_for_spec(dr: DrConfig, spec_name: str) -> CritCurves:
    """The critical-rating curve for one spec, read from that spec's data set."""
    spec = next((item for item in dr.specs if item.name == spec_name), None)
    if spec is None:
        names = ", ".join(item.name for item in dr.specs) or "none"
        raise ValueError(
            f"No DR spec named '{spec_name}' to take the critical-rating curve from ({names})."
        )
    previous = get_data_environment()
    set_data_environment(spec.run_config.environment)
    try:
        return _crit_curves(dr.level)
    finally:
        set_data_environment(previous)


def _fit_result(dr: DrConfig, run: RawRun) -> SpecResult:
    """Fits the saved fights and warns about anything the chart cannot show."""
    curves = _crit_curves_for_spec(dr, run.spec_name)
    locked = locked_up_fights(
        run.crit, run.mastery, {key: run.dps[key] for key in CHART_PAIRS},
        run.dps[CHECK_PAIR], run.check_index, run.mastery0, curves,
    )
    if locked.any():
        print(
            f"[WARN] {run.spec_name}: left out {int(locked.sum())} of {len(locked)} fights with less than half "
            "the expected DPS (locked-up rotation)."
        )
    kept = ~locked
    analysis = analyze(
        run.crit[kept], run.mastery[kept], {key: run.dps[key][kept] for key in CHART_PAIRS},
        run.mastery0, run.build_crit, curves, CHART_PAIRS, run.sweep_min, run.sweep_max, dr.seed,
    )
    if analysis.extra_switches:
        places = ", ".join(f"{value:.0f}" for value in analysis.extra_switches)
        print(f"[WARN] {run.spec_name}: the relic pairs also cross at {places} Crit; the chart shows the first switch.")
    check_kept = kept[run.check_index]
    checked = run.check_index[check_kept]
    better = clearly_better_range(
        run.crit[checked], run.mastery[checked], run.dps[CHECK_PAIR][check_kept],
        [run.dps[key][checked] for key in CHART_PAIRS],
        run.mastery0, curves, run.sweep_min, run.sweep_max,
    )
    if better is not None:
        print(
            f"[WARN] {run.spec_name}: {relic_line(CHECK_PAIR)} are clearly better than both chart pairs "
            f"from {better[0]:.0f} to {better[1]:.0f} Crit."
        )
    return SpecResult(
        name=run.spec_name,
        analysis=analysis,
        alacrity=run.alacrity,
        gear_label=dr.gear_label,
        game_version=dr.game_version,
        author=dr.author,
    )


def _sample_design(dr: DrConfig, build_stats: dict, spec_index: int):
    rng = np.random.default_rng([dr.seed, spec_index])
    n = dr.samples_per_variant
    crit = np.linspace(dr.sweep_min, dr.sweep_max + FIT_MARGIN, n)
    mastery = float(build_stats["Mastery"]) + rng.uniform(-dr.jitter_mastery, dr.jitter_mastery, n)
    seeds = rng.integers(0, 2**31, size=n)
    return crit, mastery, seeds


def _run_variants(
    dr: DrConfig, spec: SpecEntry, crit, mastery, seeds, indices: dict[str, np.ndarray]
) -> dict[str, np.ndarray]:
    """DPS per relic pair, for the fights each pair's ``indices`` name."""
    variants = dr.variant_relics()
    rc = spec.run_config
    payload = {
        # Every engine toggle of the spec's run config: spawned workers start from the module defaults.
        "engine_settings": {
            "enable_stem_matching": rc.enable_stem_matching,
            "enable_projectile_flight_time": is_projectile_flight_time_enabled(),  # always on; no run-config option
            "enable_frame_timing": rc.enable_frame_timing,
            "enable_channel_early_end": rc.enable_channel_early_end,
            "unlock_delay": rc.unlock_delay,
            "combat_distance": rc.combat_distance,
            "in_flashpoint_operation": rc.in_flashpoint_operation,
            "environment": rc.environment,
        },
        "gcd_stall": rc.gcd_stall,
        "incoming_attack_interval": rc.incoming_attack_interval,
        "incoming_avoid_chance": rc.incoming_avoid_chance,
        "incoming_shield_chance": rc.incoming_shield_chance,
        "target_start_hp_pct": rc.target_start_hp_pct,
        "duration": spec.run_config.duration,
        "dummy_hp": spec.run_config.dummy_hp,
        "sweep_stat": dr.sweep_stat,
        "variants": [
            (key, with_relics(spec.run_config, variants[key]))
            for key in VARIANT_ORDER
        ],
    }
    tasks = [
        (key, float(crit[i]), float(mastery[i]), int(seeds[i]))
        for key in VARIANT_ORDER
        for i in indices[key]
    ]
    cores = cpu_count() or 1
    chunksize = max(1, len(tasks) // (cores * 8))
    print(f"Using {cores} CPU cores")
    harvested = np.empty(len(tasks))
    started = time.perf_counter()
    report_every = max(1, len(tasks) // 20)
    with Pool(processes=cores, initializer=_initializer, initargs=(payload,)) as pool:
        for index, value in enumerate(pool.imap(_worker, tasks, chunksize=chunksize)):
            harvested[index] = value
            done = index + 1
            if done % report_every == 0 or done == len(tasks):
                elapsed = time.perf_counter() - started
                print(f"  {done}/{len(tasks)} fights  {done / elapsed:,.0f} fights/s", flush=True)

    ends = np.cumsum([len(indices[key]) for key in VARIANT_ORDER])
    return dict(zip(VARIANT_ORDER, np.split(harvested, ends[:-1])))


def _initializer(payload: dict) -> None:
    old = sys.stdout
    sys.stdout = open(os.devnull, "w")
    try:
        apply_engine_settings(payload["engine_settings"])
        _STATE["sim_settings"] = {
            key: payload[key]
            for key in (
                "gcd_stall", "incoming_attack_interval", "incoming_avoid_chance", "incoming_shield_chance",
                "target_start_hp_pct",
            )
        }
        _STATE["duration"] = payload["duration"]
        _STATE["dummy_hp"] = payload["dummy_hp"]
        _STATE["sweep_stat"] = payload["sweep_stat"]
        _STATE["variants"] = {
            key: _load_for_dr(run_config)
            for key, run_config in payload["variants"]
        }
    finally:
        sys.stdout.close()
        sys.stdout = old


def _worker(task) -> float:
    variant_key, sweep_value, mastery, seed = task
    old = sys.stdout
    sys.stdout = open(os.devnull, "w")
    try:
        random.seed(seed)
        inputs = _STATE["variants"][variant_key]
        base = inputs.stats_config
        stats_config = {
            "class_name": base["class_name"],
            "level": base["level"],
            "stats": _fight_stats(
                base["stats"], _STATE["sweep_stat"], sweep_value, mastery
            ),
        }
        sim, _player, target = prepare_simulation(
            inputs.rotation_config,
            stats_config,
            inputs.loadout_blueprints,
            _STATE["dummy_hp"],
            inputs.debuff_module,
            **_STATE["sim_settings"],
        )
        sim.run_timed(_STATE["duration"], target)
        # Fight time starts at the first damage, like every other DPS figure (pre-combat time never counts).
        combat_start = sim.combat_start_time if sim.combat_start_time is not None else 0.0
        elapsed = sim.current_time - combat_start
        if elapsed <= 0.0:
            raise RuntimeError(f"Simulation for seed {seed} ended at time 0.")
        return sim.tracker.total_damage / elapsed
    finally:
        sys.stdout.close()
        sys.stdout = old


_WEAPON_STAT_KEYS = ("Main_hand_min", "Main_hand_max", "Off_hand_min", "Off_hand_max")


def _apply_stats_override(stats: dict, override: dict[str, float]) -> None:
    """Writes the run config's stat replacements onto the build. Weapon ranges stay put."""
    for key, value in override.items():
        if key in _WEAPON_STAT_KEYS:
            continue
        stats[key] = value
    expand_force_tech_power(stats)


def _load_for_dr(run_config):
    """Loads a run config, including its stat overrides. That result is the sweep's base."""
    return load_from_run_config(run_config)


def _fight_stats(base_stats: dict, sweep_stat: str, sweep_value: float, mastery: float) -> dict:
    """The base stats, with the swept rating and the jittered mastery written over them."""
    stats = dict(base_stats)
    stats[build_stat_name(sweep_stat)] = sweep_value
    stats["Mastery"] = mastery
    return stats


def _load_quietly(run_config):
    old = sys.stdout
    sys.stdout = open(os.devnull, "w")
    try:
        return _load_for_dr(run_config)
    finally:
        sys.stdout.close()
        sys.stdout = old
