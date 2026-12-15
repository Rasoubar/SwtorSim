r"""Run every DR-listed spec's run_config and print Spec / DPS.

Usage:
    python3 tools/quick_run_all.py
    .\tools\pyclean.exe tools\quick_run_all.py
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import random
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.swtorsim.config_load import load_from_run_config
from src.swtorsim.run_config import load_run_config
from src.swtorsim.tester import Tester


def _format_dps(dps: float) -> str:
    return f"{dps:,.0f}".replace(",", "'")


def _dps_from_sim(sim: Any) -> float:
    combat_start = sim.combat_start_time if sim.combat_start_time is not None else 0.0
    eff_dur = max(0.001, float(sim.current_time) - combat_start)
    return float(sim.tracker.total_damage) / eff_dur


def _deadlock_message(count: int, iterations: int, seeds: list[Any] | None = None) -> str | None:
    if count <= 0:
        return None
    msg = f"deadlock detected ({count}/{iterations} runs)"
    if seeds:
        shown = seeds[:10]
        extra = "..." if len(seeds) > 10 else ""
        msg += f"; seeds {shown}{extra}"
    return msg


def _run_spec(config_path: str, environment: str = "pts") -> tuple[float, str | None]:
    cfg = load_run_config(config_path, environment=environment)
    random.seed(getattr(cfg, "seed", None))
    mode = (getattr(cfg, "mode", "TEST") or "TEST").upper()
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
            seed=getattr(cfg, "seed", 42),
            gcd_stall=getattr(cfg, "gcd_stall", 0.0),
            incoming_attack_interval=getattr(cfg, "incoming_attack_interval", 0.0),
            incoming_avoid_chance=getattr(cfg, "incoming_avoid_chance", 0.0),
            incoming_shield_chance=getattr(cfg, "incoming_shield_chance", 0.0),
        )
        if mode == "BATCH":
            iterations = int(getattr(cfg, "iterations", 50) or 50)
            harvested = tester._run_parallel_tests(iterations)
            summary = Tester._aggregate_results(harvested)
            deadlock = _deadlock_message(
                int(summary.get("deadlocked_runs_count", 0) or 0),
                iterations,
                list(summary.get("deadlocked_seeds") or []),
            )
            return float(summary["avg_dps"]), deadlock
        if mode == "TEST":
            sim, _player, _target = tester.run_test(show_buffs=False)
            deadlock = None
            if getattr(sim.tracker, "permanent_stall", False):
                deadlock = _deadlock_message(1, 1, [getattr(cfg, "seed", None)])
            return _dps_from_sim(sim), deadlock
        raise ValueError(f"unsupported mode {mode!r}")


def _load_specs(dr_config_path: Path) -> list[dict[str, str]]:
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
    return out


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run all DR-listed run_configs and print Spec / DPS."
    )
    parser.add_argument(
        "--dr-config",
        default="data/diminishing_returns/dr_config.json",
        help="Path to dr_config.json (only the specs list is used).",
    )
    env_group = parser.add_mutually_exclusive_group()
    env_group.add_argument(
        "--pts",
        action="store_true",
        help="Force PTS data (default).",
    )
    env_group.add_argument(
        "--live",
        action="store_true",
        help="Force Live data.",
    )
    args = parser.parse_args()
    environment = "live" if args.live else "pts"

    os.chdir(ROOT)
    dr_path = Path(args.dr_config)
    if not dr_path.is_file():
        print(f"[FAIL] DR config not found: {dr_path}")
        return 2

    specs = _load_specs(dr_path)
    rows: list[tuple[str, str]] = []
    skip = 0
    print(f"[OK] Environment: {environment.upper()}")

    for spec in specs:
        name = spec["name"]
        rel = spec["run_config"].replace("\\", "/")
        abs_path = ROOT / rel
        try:
            if not abs_path.is_file():
                raise FileNotFoundError(f"run_config not found: {rel}")
            dps, deadlock = _run_spec(str(abs_path), environment=environment)
            rows.append((name, _format_dps(dps)))
            print(f"[OK] {name}")
            if deadlock:
                print(f"[WARN] {name}: {deadlock}")
        except Exception as exc:
            print(f"[SKIP] {name}: {exc}")
            skip += 1

    name_w = max(4, max((len(r[0]) for r in rows), default=4))
    dps_w = max(3, max((len(r[1]) for r in rows), default=3))

    header = f"{'Spec':<{name_w}} | {'DPS':>{dps_w}}"
    print(header)
    print("-" * len(header))
    for name, dps in rows:
        print(f"{name:<{name_w}} | {dps:>{dps_w}}")

    print(f"[OK] Done: {len(rows)} ok, {skip} skipped")
    return 0 if skip == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
