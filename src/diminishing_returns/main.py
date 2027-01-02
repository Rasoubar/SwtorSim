"""Command line entry for the crit-or-Mastery chart."""

import argparse
import math
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from src.diminishing_returns.config import load_dr_config

DEFAULT_CONFIG = "data/diminishing_returns/dr_config.json"


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(
        description="Simulate Crit against Mastery and plot where to stop adding Crit and which relics to wear."
    )
    parser.add_argument(
        "dr_config",
        nargs="?",
        default=DEFAULT_CONFIG,
        help=f"Path to dr_config.json (default: {DEFAULT_CONFIG}).",
    )
    parser.add_argument(
        "--spec",
        action="append",
        metavar="NAME",
        help="Run only this spec, e.g. Hatred. Repeat for more. Default: all specs.",
    )
    parser.add_argument(
        "--samples",
        type=int,
        default=None,
        help="Override samples_per_variant (fights per chart relic pair) for this run.",
    )
    parser.add_argument(
        "--refit",
        nargs="+",
        metavar="RAW",
        help="Redraw from saved figures/dr/raw_<spec>.npz files, without simulating.",
    )
    args = parser.parse_args(argv)
    if args.samples is not None and args.samples <= 0:
        parser.error("--samples must be a positive integer.")
    if args.refit and (args.spec or args.samples is not None):
        parser.error("--refit takes the specs and fights from the files, so --spec and --samples do not apply.")

    dr = load_dr_config(args.dr_config)
    if args.samples is not None:
        dr.samples_per_variant = args.samples

    from src.diminishing_returns.plots import write_plot
    from src.diminishing_returns.runner import refit_raw, run_specs

    if args.refit:
        results = (refit_raw(path, dr) for path in args.refit)
    else:
        results = run_specs(dr, args.spec)

    rows = []
    for result in results:
        print(f"Saved {write_plot(result)}")
        rows.append(result)
    print(summary_table(rows))


def summary_table(results) -> str:
    """Relic switch and Crit stop of every spec, with their 95% ranges."""
    width = max([len("Spec"), *(len(result.name) for result in results)])
    lines = ["", f"{'Spec':<{width}} | {'Relic switch (95% range)':<34} | Stop Crit (95% range)"]
    lines.append("-" * len(lines[1]))
    for result in results:
        analysis = result.analysis
        lines.append(
            f"{result.name:<{width}} | {_cell(analysis.switch):<34} | {_cell(analysis.stop)}"
        )
    return "\n".join(lines)


def _cell(position) -> str:
    def text(value: float) -> str:
        if math.isinf(value):
            return "above sweep" if value > 0 else "below sweep"
        return f"{value:.0f}"

    return f"{text(position.value)} ({text(position.low)} to {text(position.high)})"


if __name__ == "__main__":
    main()
