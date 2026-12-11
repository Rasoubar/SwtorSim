"""CLI to mirror SwtorSim run configs and rotations using dedicatedswtorsextractor's mirror tables.

Examples:
    .\\tools\\pyclean.exe tools/mirror_config.py data/run_config/Arsenal.json --dry-run
    .\\tools\\pyclean.exe tools/mirror_config.py data/run_config/Arsenal.json --check-parity --dry-run
    .\\tools\\pyclean.exe tools/mirror_config.py --all --dry-run
    .\\tools\\pyclean.exe tools/mirror_config.py --sync
    .\\tools\\pyclean.exe tools/mirror_config.py --sync-live <path> --sync-pts <path>
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

SWTORSIM_ROOT = Path(__file__).resolve().parents[1]
if str(SWTORSIM_ROOT) not in sys.path:
    sys.path.insert(0, str(SWTORSIM_ROOT))

from src.swtorsim.config_load import load_json_file
from src.swtorsim.mirror import (
    DEFAULT_MIRROR_OVERRIDES_PATH,
    DEFAULT_MIRRORS_LIVE_PATH,
    DEFAULT_MIRRORS_PATH,
    DEFAULT_MIRRORS_PTS_PATH,
    MirrorIndex,
    is_generated_mirror,
    load_mirror_index,
    mirror_rotation_data,
    mirror_run_config_data,
)

DEFAULT_EXTRACTOR_MIRRORS = (
    Path.home()
    / "Desktop"
    / "dedicatedswtorsextractor"
    / "data"
    / "extracted"
    / "spec_abilities_strict_cascade_mirrors.json"
)


def sync_mirrors_file(source: Path, dest: Path = DEFAULT_MIRRORS_PATH) -> None:
    if not source.is_file():
        raise FileNotFoundError(f"Source mirror table not found: {source}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, dest)
    print(f"[OK] Synced mirror table {source} -> {dest}")


def _run_test_dps(config_path: Path, env: str) -> float:
    import contextlib
    import io
    from src.swtorsim.config_load import load_from_run_config
    from src.swtorsim.run_config import load_run_config
    from src.swtorsim.setup import prepare_simulation

    cfg = load_run_config(str(config_path), environment=env)
    with contextlib.redirect_stdout(io.StringIO()):
        inputs = load_from_run_config(cfg)
        sim, _player, target = prepare_simulation(
            inputs.rotation_config,
            inputs.stats_config,
            inputs.loadout_blueprints,
            cfg.dummy_hp,
            inputs.debuff_module,
            seed=cfg.seed,
            config=cfg,
        )
        sim.verbose = False
        duration = float(getattr(cfg, "duration", 300.0) or 300.0)
        sim.run_timed(duration=duration, target=target)
    combat_start = sim.combat_start_time if sim.combat_start_time is not None else 0.0
    eff_dur = max(0.001, float(sim.current_time) - combat_start)
    return float(sim.tracker.total_damage) / eff_dur


def check_mirror_dps_parity(
    source_cfg_path: Path,
    mirrored_cfg: dict[str, Any],
    mirrored_rot: Any,
    *,
    env: str,
    tolerance_pct: float = 3.0,
) -> tuple[bool, str]:
    """Runs a deterministic single-seed TEST fight on source and mirror and compares DPS."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        tmp_rot = tmp_dir / "mirrored_rotation.json"
        with tmp_rot.open("w", encoding="utf-8", newline="\n") as f:
            json.dump(mirrored_rot, f, indent=2)
        tmp_cfg_data = dict(mirrored_cfg)
        tmp_cfg_data["rotation_path"] = str(tmp_rot)
        tmp_cfg = tmp_dir / "mirrored_config.json"
        with tmp_cfg.open("w", encoding="utf-8", newline="\n") as f:
            json.dump(tmp_cfg_data, f, indent=2)

        src_dps = _run_test_dps(source_cfg_path, env)
        tgt_dps = _run_test_dps(tmp_cfg, env)

    if src_dps <= 0.0 and tgt_dps <= 0.0:
        return True, f"Parity: {src_dps:.2f} vs {tgt_dps:.2f} DPS (0.00% delta)"
    denom = max(abs(src_dps), 1e-9)
    delta_pct = abs(tgt_dps - src_dps) / denom * 100.0
    ok = delta_pct <= tolerance_pct
    return ok, f"Parity: {src_dps:.2f} vs {tgt_dps:.2f} DPS ({delta_pct:.2f}% delta)"


def mirror_one_config(
    config_path: Path,
    mirror_index: MirrorIndex | None = None,
    *,
    mirrors_override_path: Path | str | None = None,
    overrides_path: Path | str | None = DEFAULT_MIRROR_OVERRIDES_PATH,
    config_out: Path | None = None,
    dry_run: bool = False,
    check_parity: bool = False,
    parity_tolerance_pct: float = 3.0,
) -> list[str]:
    cfg_data = load_json_file(str(config_path))
    env = str(cfg_data.get("environment") or "live").strip().lower()
    active_index = mirror_index or load_mirror_index(
        env=env,
        mirrors_path=mirrors_override_path,
        overrides_path=overrides_path,
        root=SWTORSIM_ROOT,
    )

    source_cfg_label = config_path.name
    cfg_result, ctx = mirror_run_config_data(
        cfg_data,
        active_index,
        root=SWTORSIM_ROOT,
        source_label=source_cfg_label,
    )
    mirrored_cfg = cfg_result.data
    warnings = list(cfg_result.warnings)

    target_cfg_path = config_out or (config_path.parent / f"{mirrored_cfg['spec']}.json")
    src_rot_rel = str(cfg_data.get("rotation_path") or "")
    tgt_rot_rel = str(mirrored_cfg.get("rotation_path") or "")

    rot_data_out = None
    if src_rot_rel and tgt_rot_rel:
        src_rot_file = SWTORSIM_ROOT / src_rot_rel
        if src_rot_file.is_file():
            rot_data = load_json_file(str(src_rot_file))
            rot_result = mirror_rotation_data(
                rot_data,
                ctx["maps"],
                active_index,
                target_faction=ctx["target_faction"],
                source_label=src_rot_rel.replace("\\", "/"),
            )
            rot_data_out = rot_result.data
            warnings.extend(rot_result.warnings)
        else:
            warnings.append(f"Source rotation file not found: {src_rot_rel}")

    tag = "[DRY-RUN]" if dry_run else "[OK]"
    print(f"{tag} {config_path.name} -> {target_cfg_path.name} ({mirrored_cfg['class']} / {mirrored_cfg['spec']}, {env})")
    if tgt_rot_rel:
        print(f"      rotation -> {tgt_rot_rel}")

    if check_parity and rot_data_out is not None:
        try:
            parity_ok, parity_msg = check_mirror_dps_parity(
                config_path,
                mirrored_cfg,
                rot_data_out,
                env=env,
                tolerance_pct=parity_tolerance_pct,
            )
            if parity_ok:
                print(f"  [OK] {parity_msg}")
            else:
                warnings.append(parity_msg)
        except Exception as exc:
            warnings.append(f"Parity check failed: {exc}")

    dedup_warnings = list(dict.fromkeys(warnings))
    for w in dedup_warnings:
        print(f"  [WARN] {w}")

    if not dry_run:
        target_cfg_path.parent.mkdir(parents=True, exist_ok=True)
        with target_cfg_path.open("w", encoding="utf-8", newline="\n") as f:
            json.dump(mirrored_cfg, f, indent=2)
            f.write("\n")
        if rot_data_out is not None and tgt_rot_rel:
            tgt_rot_file = SWTORSIM_ROOT / tgt_rot_rel
            tgt_rot_file.parent.mkdir(parents=True, exist_ok=True)
            with tgt_rot_file.open("w", encoding="utf-8", newline="\n") as f:
                json.dump(rot_data_out, f, indent=4)
                f.write("\n")

    return dedup_warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Mirror SwtorSim run configs and rotations across Republic/Empire disciplines."
    )
    parser.add_argument("config", nargs="?", help="Path to a run_config JSON file to mirror.")
    parser.add_argument("--all", action="store_true", help="Mirror all source configs in data/run_config/.")
    parser.add_argument("--config-out", help="Explicit output path for the mirrored run_config JSON.")
    parser.add_argument("--mirrors", default=None, help="Explicit path to mirrors JSON (overrides live/pts auto-select).")
    parser.add_argument("--overrides", default=str(DEFAULT_MIRROR_OVERRIDES_PATH), help="Path to mirror_overrides.json.")
    parser.add_argument(
        "--sync",
        nargs="?",
        const=str(DEFAULT_EXTRACTOR_MIRRORS),
        help="Copy mirror table from dedicatedswtorsextractor into data/mirrors.json before running.",
    )
    parser.add_argument("--sync-live", help="Copy a live mirror table into data/mirrors_live.json.")
    parser.add_argument("--sync-pts", help="Copy a PTS mirror table into data/mirrors_pts.json.")
    parser.add_argument("--dry-run", action="store_true", help="Preview output paths and warnings without writing.")
    parser.add_argument("--check-parity", action="store_true", help="Compare single-seed TEST DPS between source and mirror.")
    parser.add_argument("--parity-tolerance", type=float, default=3.0, help="Max allowed DPS delta %% for parity check.")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if any warning occurs.")
    args = parser.parse_args(argv)

    did_sync = False
    if args.sync:
        sync_mirrors_file(Path(args.sync), Path(args.mirrors) if args.mirrors else DEFAULT_MIRRORS_PATH)
        did_sync = True
    if args.sync_live:
        sync_mirrors_file(Path(args.sync_live), DEFAULT_MIRRORS_LIVE_PATH)
        did_sync = True
    if args.sync_pts:
        sync_mirrors_file(Path(args.sync_pts), DEFAULT_MIRRORS_PTS_PATH)
        did_sync = True

    if did_sync and not args.config and not args.all:
        return 0
    if not args.config and not args.all:
        parser.error("Provide a run_config path, --all, or --sync/--sync-live/--sync-pts.")

    all_warnings: list[str] = []

    if args.all:
        run_cfg_dir = SWTORSIM_ROOT / "data" / "run_config"
        configs = sorted(p for p in run_cfg_dir.glob("*.json") if p.is_file())
        if not configs:
            print("[WARN] No run configs found in data/run_config/.")
            return 0
        for cfg in configs:
            raw = load_json_file(str(cfg))
            if is_generated_mirror(raw):
                print(f"[SKIP] {cfg.name} (generated from {raw.get('_mirrored_from')})")
                continue
            warnings = mirror_one_config(
                cfg,
                mirrors_override_path=args.mirrors,
                overrides_path=args.overrides,
                dry_run=args.dry_run,
                check_parity=args.check_parity,
                parity_tolerance_pct=args.parity_tolerance,
            )
            all_warnings.extend(warnings)
        return 1 if (args.strict and all_warnings) else 0

    cfg_path = Path(args.config)
    if not cfg_path.is_absolute():
        cfg_path = SWTORSIM_ROOT / cfg_path
    if not cfg_path.is_file():
        print(f"[FAIL] Run config not found: {cfg_path}")
        return 1

    out_path = Path(args.config_out) if args.config_out else None
    warnings = mirror_one_config(
        cfg_path,
        mirrors_override_path=args.mirrors,
        overrides_path=args.overrides,
        config_out=out_path,
        dry_run=args.dry_run,
        check_parity=args.check_parity,
        parity_tolerance_pct=args.parity_tolerance,
    )
    return 1 if (args.strict and warnings) else 0


if __name__ == "__main__":
    raise SystemExit(main())
