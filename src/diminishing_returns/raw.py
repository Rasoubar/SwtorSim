"""Saved fight results, so a chart can be redrawn without simulating again."""

import json
import os
from dataclasses import dataclass

import numpy as np

from src.diminishing_returns.config import CHART_PAIRS, CHECK_PAIR

RAW_DIR = os.path.join("figures", "dr")
RAW_FORMAT = 2


@dataclass
class RawRun:
    """One spec's fights.

    Fight i of every chart pair has ``crit[i]``, ``mastery[i]`` and ``seeds[i]``.
    The check pair repeats only the fights listed in ``check_index``.
    """

    spec_name: str
    crit: np.ndarray
    mastery: np.ndarray
    seeds: np.ndarray
    dps: dict[str, np.ndarray]
    check_index: np.ndarray
    mastery0: float
    build_crit: float
    alacrity: float
    sweep_min: float
    sweep_max: float


def raw_results_path(spec_name: str, out_dir: str = RAW_DIR) -> str:
    """Path of the saved fights of a spec."""
    stem = spec_name.replace("/", "_").replace(os.sep, "_")
    return os.path.join(out_dir, f"raw_{stem}.npz")


def save_raw(run: RawRun, path: str) -> str:
    """Writes a compressed archive of the fight inputs and DPS."""
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    missing = [key for key in (*CHART_PAIRS, CHECK_PAIR) if key not in run.dps]
    if missing:
        raise ValueError(f"Raw results are missing relic pairs: {', '.join(missing)}.")
    np.savez_compressed(
        path,
        meta=np.array(json.dumps({"format": RAW_FORMAT, "spec_name": run.spec_name})),
        crit=np.asarray(run.crit, dtype=float),
        mastery=np.asarray(run.mastery, dtype=float),
        seeds=np.asarray(run.seeds),
        check_index=np.asarray(run.check_index, dtype=int),
        mastery0=np.float64(run.mastery0),
        build_crit=np.float64(run.build_crit),
        alacrity=np.float64(run.alacrity),
        sweep_min=np.float64(run.sweep_min),
        sweep_max=np.float64(run.sweep_max),
        **{f"dps_{key}": np.asarray(run.dps[key], dtype=float) for key in (*CHART_PAIRS, CHECK_PAIR)},
    )
    return path


def load_raw(path: str) -> RawRun:
    """Loads an archive written by save_raw."""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Raw results not found: {path}")
    with np.load(path) as data:
        meta = json.loads(data["meta"].item())
        if meta.get("format") != RAW_FORMAT:
            raise ValueError(
                f"Raw results in '{path}' are from an older version of this tool. Run the spec again."
            )
        return RawRun(
            spec_name=meta["spec_name"],
            crit=np.asarray(data["crit"], dtype=float),
            mastery=np.asarray(data["mastery"], dtype=float),
            seeds=np.asarray(data["seeds"]),
            dps={key: np.asarray(data[f"dps_{key}"], dtype=float) for key in (*CHART_PAIRS, CHECK_PAIR)},
            check_index=np.asarray(data["check_index"], dtype=int),
            mastery0=float(data["mastery0"]),
            build_crit=float(data["build_crit"]),
            alacrity=float(data["alacrity"]),
            sweep_min=float(data["sweep_min"]),
            sweep_max=float(data["sweep_max"]),
        )
