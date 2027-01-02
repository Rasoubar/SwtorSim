r"""Compare Mastery+Crit on 1.3 yellow vs Mastery+Power on 1.4 red for DR specs.

Uses every run_config listed in dr_config.json. Specs with a non-empty
stats_override are skipped. For the rest, the run_config's own stats_path and
relic_fqns are replaced for the two arms:

  1.3: data/builds/L85_13gcd_yellow.json + Mastery + Crit relics
  1.4: data/builds/L85_14gcd_red.json    + Mastery + Power relics

Relic FQNs default to the Mastery / Crit / Power entries in dr_config.json.
After each spec the script reports rotation stalls and deadlocks for both
the 1.3 and 1.4 arms when they occur. Average stalled time below 1s is ignored.
Deadlocked fights are excluded from the average DPS and the stall figures; an arm
with no other fight shows n/a.

Usage:
    python3 tools/compare_13_14_builds.py
    python tools/compare_13_14_builds.py
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import random
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.swtorsim.config_load import load_from_run_config
from src.swtorsim.run_config import load_run_config
from src.swtorsim.tester import Tester

BUILD_13 = "data/builds/L85_13gcd_yellow.json"
BUILD_14 = "data/builds/L85_14gcd_red.json"

DEFAULT_RELICS = {
    "Mastery": "abl.itm.relic.onhit.primary_stat.scales_with_item_rating",
    "Power": "abl.itm.relic.onhit.dps_power.scales_with_item_rating",
    "Crit": "abl.itm.relic.onhit.dps_critrating.scales_with_item_rating",
}

# Ignore stall reports whose average (BATCH) or total (TEST) stalled time is below this.
MIN_REPORTED_STALL_SECONDS = 1.0


def _format_dps(dps: float) -> str:
    return f"{dps:,.0f}".replace(",", "'")


def _format_delta(delta: float) -> str:
    body = _format_dps(abs(delta))
    if delta > 0:
        return f"+{body}"
    if delta < 0:
        return f"-{body}"
    return body


def _dps_from_sim(sim: Any) -> float:
    combat_start = sim.combat_start_time if sim.combat_start_time is not None else 0.0
    eff_dur = max(0.001, float(sim.current_time) - combat_start)
    return float(sim.tracker.total_damage) / eff_dur


def _format_seeds(seeds: list[Any] | None) -> str:
    if not seeds:
        return ""
    shown = list(seeds)[:10]
    extra = "..." if len(seeds) > 10 else ""
    return f"; seeds {shown}{extra}"


def _batch_dps_and_warnings(
    harvested: list[dict[str, Any]], iterations: int
) -> tuple[float | None, list[str]]:
    """Average DPS and warnings for a BATCH arm, leaving out deadlocked fights."""
    finished = [r for r in harvested if not r.get("permanent_stall", False)]
    deadlocked = [r for r in harvested if r.get("permanent_stall", False)]
    summary = Tester._aggregate_results(finished) if finished else {}
    dps = float(summary["avg_dps"]) if finished else None
    deadlocked_seeds = [r["seed"] for r in deadlocked if r.get("seed") is not None]
    return dps, _stall_deadlock_warnings_from_batch(
        summary, len(finished), len(deadlocked), deadlocked_seeds, iterations
    )


def _stall_deadlock_warnings_from_batch(
    summary: dict[str, Any],
    finished: int,
    deadlocked: int,
    deadlocked_seeds: list[Any],
    iterations: int,
) -> list[str]:
    """Build stall / deadlock warning lines; ``summary`` covers the finished fights."""
    warnings: list[str] = []
    stalled = int(summary.get("stalled_runs_count", 0) or 0)
    if stalled > 0:
        avg = float(summary.get("avg_stalled_time", 0.0) or 0.0)
        if avg >= MIN_REPORTED_STALL_SECONDS:
            msg = f"stalls detected ({stalled}/{finished} runs, avg {avg:.2f}s stalled)"
            msg += _format_seeds(list(summary.get("stalled_seeds") or []))
            warnings.append(msg)
    if deadlocked > 0:
        msg = f"deadlock detected ({deadlocked}/{iterations} runs)"
        msg += _format_seeds(deadlocked_seeds)
        warnings.append(msg)
    return warnings


def _stall_deadlock_warnings_from_sim(sim: Any, seed: Any = None) -> list[str]:
    """Build stall / deadlock warning lines from a single TEST fight."""
    tracker = getattr(sim, "tracker", None)
    if tracker is None:
        return []
    warnings: list[str] = []
    stall_events = list(getattr(tracker, "stall_events", []) or [])
    if stall_events:
        stalled_time = float(getattr(tracker, "total_stalled_time", 0.0) or 0.0)
        if stalled_time >= MIN_REPORTED_STALL_SECONDS:
            stall_word = "stall" if len(stall_events) == 1 else "stalls"
            msg = f"stalls detected ({len(stall_events)} {stall_word}, {stalled_time:.2f}s stalled)"
            if seed is not None:
                msg += f"; seed {seed}"
            warnings.append(msg)
    if getattr(tracker, "permanent_stall", False):
        msg = "deadlock detected (1/1 runs)"
        if seed is not None:
            msg += f"; seeds [{seed}]"
        if stall_events:
            last = stall_events[-1]
            start = float(last.get("start", 0.0) or 0.0)
            step_index = last.get("step_index")
            step_info = last.get("step_info")
            msg += f"; stopped at {start:.2f}s on step #{step_index}: {step_info}"
        warnings.append(msg)
    return warnings


def _run_cfg(cfg: Any) -> tuple[float | None, list[str]]:
    random.seed(getattr(cfg, "seed", None))
    mode = (getattr(cfg, "mode", "TEST") or "TEST").upper()
    seed = getattr(cfg, "seed", 42)
    with contextlib.redirect_stdout(io.StringIO()):
        inputs = load_from_run_config(cfg)
        tester = Tester(
            rotation_config=inputs.rotation_config,
            stats_config=inputs.stats_config,
            loadout_blueprints=inputs.loadout_blueprints,
            duration=getattr(cfg, "duration", 1000.0),
            dummy_hp=cfg.dummy_hp,
            debuff_module=inputs.debuff_module,
            enable_stem_matching=getattr(cfg, "enable_stem_matching", False),
            seed=seed,
            gcd_stall=getattr(cfg, "gcd_stall", 0.0),
            incoming_attack_interval=getattr(cfg, "incoming_attack_interval", 0.0),
            incoming_avoid_chance=getattr(cfg, "incoming_avoid_chance", 0.0),
            incoming_shield_chance=getattr(cfg, "incoming_shield_chance", 0.0),
        )
        if mode == "BATCH":
            iterations = int(getattr(cfg, "iterations", 50) or 50)
            harvested = tester._run_parallel_tests(iterations)
            return _batch_dps_and_warnings(harvested, iterations)
        if mode == "TEST":
            sim, _player, _target = tester.run_test(show_buffs=False)
            deadlocked = getattr(sim.tracker, "permanent_stall", False)
            dps = None if deadlocked else _dps_from_sim(sim)
            return dps, _stall_deadlock_warnings_from_sim(sim, seed)
        raise ValueError(f"unsupported mode {mode!r}")


def _load_dr(dr_config_path: Path) -> tuple[list[dict[str, str]], dict[str, str]]:
    raw = json.loads(dr_config_path.read_text(encoding="utf-8"))
    specs = raw.get("specs")
    if not isinstance(specs, list) or not specs:
        raise ValueError(f"{dr_config_path}: 'specs' must be a non-empty list")
    out: list[dict[str, str]] = []
    for i, row in enumerate(specs):
        if not isinstance(row, dict):
            raise ValueError(f"specs[{i}] must be an object")
        name = row.get("name")
        run_config = row.get("run_config")
        if not name or not run_config:
            raise ValueError(f"specs[{i}] needs 'name' and 'run_config'")
        out.append({"name": str(name), "run_config": str(run_config)})

    relics_raw = raw.get("relics") if isinstance(raw.get("relics"), dict) else {}
    relics = dict(DEFAULT_RELICS)
    for key in ("Mastery", "Power", "Crit"):
        val = relics_raw.get(key)
        if isinstance(val, str) and val.strip():
            relics[key] = val.strip()
    return out, relics


def _has_stats_override(run_config_path: Path) -> bool:
    raw = json.loads(run_config_path.read_text(encoding="utf-8"))
    override = raw.get("stats_override")
    return isinstance(override, dict) and bool(override)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Compare Mastery+Crit / L85_13gcd_yellow vs Mastery+Power / "
            "L85_14gcd_red for DR-listed run_configs without stats_override."
        )
    )
    parser.add_argument(
        "--dr-config",
        default="data/diminishing_returns/dr_config.json",
        help="Path to dr_config.json (specs list + optional relics map).",
    )
    env_group = parser.add_mutually_exclusive_group()
    env_group.add_argument(
        "--pts",
        action="store_true",
        help="Force PTS data.",
    )
    env_group.add_argument(
        "--live",
        action="store_true",
        help="Force Live data (default).",
    )
    return parser


def _environment(args: argparse.Namespace) -> str:
    """Live unless ``--pts`` is passed."""
    return "pts" if args.pts else "live"


def main() -> int:
    args = _parser().parse_args()
    environment = _environment(args)

    os.chdir(ROOT)
    dr_path = Path(args.dr_config)
    if not dr_path.is_file():
        print(f"[FAIL] DR config not found: {dr_path}")
        return 2

    try:
        specs, relics = _load_dr(dr_path)
    except ValueError as exc:
        print(f"[FAIL] {exc}")
        return 2

    relics_13 = [relics["Mastery"], relics["Crit"]]
    relics_14 = [relics["Mastery"], relics["Power"]]

    print(f"[OK] Environment: {environment.upper()}")
    print(f"[OK] 1.3: {BUILD_13} + Mastery/Crit")
    print(f"[OK] 1.4: {BUILD_14} + Mastery/Power")

    rows: list[tuple[str, float | None, float | None]] = []
    skipped_override = 0
    failed = 0
    stalled_arms = 0
    deadlocked_arms = 0

    for spec in specs:
        name = spec["name"]
        rel = spec["run_config"].replace("\\", "/")
        abs_path = ROOT / rel
        try:
            if not abs_path.is_file():
                raise FileNotFoundError(f"run_config not found: {rel}")
            if _has_stats_override(abs_path):
                print(f"[SKIP] {name}: stats_override set")
                skipped_override += 1
                continue

            base = load_run_config(str(abs_path), environment=environment)
            cfg_13 = replace(base, stats_path=BUILD_13, relic_fqns=list(relics_13))
            cfg_14 = replace(base, stats_path=BUILD_14, relic_fqns=list(relics_14))
            dps_13, warn_13 = _run_cfg(cfg_13)
            dps_14, warn_14 = _run_cfg(cfg_14)
            rows.append((name, dps_14, dps_13))
            print(f"[OK] {name}")
            for arm, warnings in (("1.3", warn_13), ("1.4", warn_14)):
                for warning in warnings:
                    print(f"[WARN] {name} {arm}: {warning}")
                    if warning.startswith("stalls detected"):
                        stalled_arms += 1
                    elif warning.startswith("deadlock detected"):
                        deadlocked_arms += 1
        except Exception as exc:
            print(f"[SKIP] {name}: {exc}")
            failed += 1

    name_w = max(4, max((len(r[0]) for r in rows), default=4))
    col_14 = ["n/a" if r[1] is None else _format_dps(r[1]) for r in rows]
    col_13 = ["n/a" if r[2] is None else _format_dps(r[2]) for r in rows]
    col_d = [
        "n/a" if r[1] is None or r[2] is None else _format_delta(r[1] - r[2])
        for r in rows
    ]
    w14 = max(6, max((len(s) for s in col_14), default=6))
    w13 = max(6, max((len(s) for s in col_13), default=6))
    wd = max(4, max((len(s) for s in col_d), default=4))

    header = f"{'Spec':<{name_w}} | {'DPS 14':>{w14}} | {'DPS 13':>{w13}} | {'Diff':>{wd}}"
    print(header)
    print("-" * len(header))
    for (name, _d14, _d13), s14, s13, sd in zip(rows, col_14, col_13, col_d):
        print(f"{name:<{name_w}} | {s14:>{w14}} | {s13:>{w13}} | {sd:>{wd}}")

    print(
        f"[OK] Done: {len(rows)} compared, "
        f"{skipped_override} skipped (stats_override), {failed} failed"
    )
    if stalled_arms or deadlocked_arms:
        print(
            f"[WARN] Rotation issues: {stalled_arms} "
            f"{'arm' if stalled_arms == 1 else 'arms'} stalled, "
            f"{deadlocked_arms} "
            f"{'arm' if deadlocked_arms == 1 else 'arms'} deadlocked"
        )
    else:
        print("[OK] No rotation stalls or deadlocks")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
