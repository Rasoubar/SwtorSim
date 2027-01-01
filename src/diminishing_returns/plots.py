"""The crit-or-Mastery chart: one color per relic pair, its 95% band in the same color.

Where the relic switch is uncertain, the band covers both pairs and shades from
one pair's color into the other's.
"""

import math
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import LineCollection
from matplotlib.colors import to_rgb
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Polygon

from src.diminishing_returns.config import format_stat_points, relic_line

FIGURES_DIR = os.path.join("figures", "dr")

PAIR_COLORS = {"mastery_crit": "#d32f2f", "mastery_power": "#1565c0"}
_FILL_ALPHA = 0.2


def write_plot(result, out_dir: str = FIGURES_DIR) -> str:
    """Writes one spec's chart and returns its path."""
    os.makedirs(out_dir, exist_ok=True)
    stem = result.name.replace("/", "_").replace(os.sep, "_")
    path = os.path.join(out_dir, f"crit_vs_mastery_{stem}.png")
    fig = build_figure(result)
    fig.savefig(path, dpi=300)
    plt.close(fig)
    return path


def limit_parts(analysis) -> list[tuple[tuple[str, ...], np.ndarray, np.ndarray, np.ndarray]]:
    """The 95% band in up to three parts: (pair keys, crit, lower limit, upper limit).

    Below the switch range the limits are the left pair's, above it the right
    pair's. Inside it they cover both pairs and the part names both.
    """
    grid = analysis.grid
    left, right = analysis.left, analysis.right
    start, end = _switch_range(analysis)
    parts = []
    for low_x, high_x, pairs in (
        (grid[0], start, (left,)),
        (start, end, (left, right)),
        (end, grid[-1], (right,)),
    ):
        if high_x <= low_x:
            continue
        xs = _span(grid, low_x, high_x)
        low = np.min([np.interp(xs, grid, pair.low) for pair in pairs], axis=0)
        high = np.max([np.interp(xs, grid, pair.high) for pair in pairs], axis=0)
        parts.append((tuple(pair.key for pair in pairs), xs, low, high))
    return parts


def limit_curves(analysis) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Crit, lower limit and upper limit of the whole band.

    Each end of the switch range appears twice in the crit array, so a limit
    that changes there jumps exactly vertically.
    """
    parts = limit_parts(analysis)
    return tuple(np.concatenate([part[index] for part in parts]) for index in (1, 2, 3))


def average_curves(analysis) -> list[tuple[str, np.ndarray, np.ndarray]]:
    """The average lines: (pair key, crit, values). Both cover the switch range."""
    grid = analysis.grid
    start, end = _switch_range(analysis)
    lines = []
    for pair, low_x, high_x in ((analysis.left, grid[0], end), (analysis.right, start, grid[-1])):
        if high_x <= low_x:
            continue
        xs = _span(grid, low_x, high_x)
        lines.append((pair.key, xs, np.interp(xs, grid, pair.values)))
    return lines


def switch_text(analysis) -> str:
    if math.isinf(analysis.switch.value) and analysis.switch.value > 0:
        label = f"{relic_line(analysis.left.key)} over the whole chart"
        if math.isfinite(analysis.switch.low):
            label += f"\n(95% range of a switch starts at {analysis.switch.low:.0f})"
        return label
    return "Relic switch " + _position_text(analysis, analysis.switch)


def stop_text(analysis) -> str:
    value, grid = analysis.stop.value, analysis.grid
    if math.isinf(value):
        side = f"Crit stays ahead up to {grid[-1]:.0f}" if value > 0 else "Crit never pays"
        finite = [x for x in (analysis.stop.low, analysis.stop.high) if math.isfinite(x)]
        if finite:
            side += f"\n(95% range reaches {finite[0]:.0f})"
        return side
    return "Stop Crit " + _position_text(analysis, analysis.stop)


def build_figure(result):
    analysis = result.analysis
    grid = analysis.grid
    fig = plt.figure(figsize=(9, 6.5))
    ax = fig.add_subplot()

    crit, low, high = limit_curves(analysis)
    bottom, top = float(low.min()), float(high.max())
    pad = 0.08 * (top - bottom)
    limits = (min(bottom, 0.0) - pad, max(top, 0.0) + 2.0 * pad)
    _draw_band(ax, analysis, limits)
    lines = average_curves(analysis)
    for key, xs, ys in lines:
        ax.plot(xs, ys, color=PAIR_COLORS[key], linewidth=1.8, zorder=4)
    ax.axhline(0.0, color="black", linewidth=0.8, zorder=1)

    ax.set_xlim(grid[0], grid[-1])
    ax.set_ylim(*limits)
    ax.set_xlabel("Crit Rating")
    ax.set_ylabel("DPS per point moved from Mastery to Crit\n(above 0: take Crit, below 0: take Mastery)")
    ax.grid(alpha=0.4)
    ax.set_axisbelow(True)

    _mark_switch(ax, analysis)
    _mark_stop(ax, analysis)
    ax.legend(
        handles=[
            (
                Patch(facecolor=PAIR_COLORS[key], alpha=_FILL_ALPHA, linewidth=0),
                Line2D([], [], color=PAIR_COLORS[key], linewidth=1.8),
            )
            for key, _xs, _ys in lines
        ],
        labels=[relic_line(key) for key, _xs, _ys in lines],
        title="Line: average, band: 95% confidence",
        title_fontsize="small",
        loc="upper right",
    )

    fig.text(0.5, 0.985, f"Crit or Mastery - {result.name}", ha="center", va="top", fontsize="large")
    fig.text(
        0.5, 0.945,
        f"{result.gear_label}\n{format_stat_points(result.alacrity)} Alacrity",
        ha="center", va="top", fontsize="small",
    )
    fig.text(0.99, 0.01, f"{result.game_version}, by {result.author}", ha="right", va="bottom", fontsize="small")
    fig.tight_layout(rect=(0.0, 0.03, 1.0, 0.9))
    return fig


def _draw_band(ax, analysis, limits: tuple[float, float]) -> None:
    """Fills the 95% band in the pair colors, shading across the switch range.

    The fill is one image clipped to the whole band, so the gradient starts and
    ends in exactly the color and transparency of the band beside it, without a seam.
    """
    crit, low, high = limit_curves(analysis)
    start, end = _switch_range(analysis)
    grid = analysis.grid

    def colors(positions):
        shares = np.clip((positions - start) / max(end - start, 1e-9), 0.0, 1.0)
        return np.array([_blend(analysis.left.key, analysis.right.key, share) for share in shares])

    columns = 4000
    width = (grid[-1] - grid[0]) / columns
    ramp = colors(grid[0] + width * (np.arange(columns) + 0.5))
    image = ax.imshow(
        np.dstack((ramp[None, :, :], np.full((1, columns), _FILL_ALPHA))),
        extent=(grid[0], grid[-1], *limits), aspect="auto", interpolation="nearest", zorder=2,
    )
    outline = np.concatenate((np.column_stack((crit, low)), np.column_stack((crit, high))[::-1]))
    image.set_clip_path(Polygon(outline, transform=ax.transData))

    # The edges take the same colors, the vertical jumps included.
    for values in (low, high):
        points = np.column_stack((crit, values))
        segments = np.stack((points[:-1], points[1:]), axis=1)
        middle = 0.5 * (crit[:-1] + crit[1:])
        ax.add_collection(LineCollection(segments, colors=colors(middle), linewidths=0.9, zorder=3))


def _blend(first: str, second: str, share: float) -> np.ndarray:
    """The color ``share`` of the way from one pair's color to the other's."""
    return (1.0 - share) * np.array(to_rgb(PAIR_COLORS[first])) + share * np.array(to_rgb(PAIR_COLORS[second]))


def _mark_switch(ax, analysis) -> None:
    value = analysis.switch.value
    grid = analysis.grid
    if not math.isfinite(value):
        ax.text(0.5, 0.96, switch_text(analysis), transform=ax.transAxes, ha="center", va="top", fontsize="small")
        return
    ends = [float(np.interp(value, grid, pair.values)) for pair in (analysis.left, analysis.right)]
    ax.plot([value, value], ends, color="black", linestyle=":", linewidth=1.0, zorder=5)
    ax.annotate(
        switch_text(analysis), (value, max(ends)), xytext=(0, 45), textcoords="offset points",
        ha="center", va="bottom", fontsize="small",
        arrowprops={"arrowstyle": "-", "color": "0.5", "linewidth": 0.6},
    )


def _mark_stop(ax, analysis) -> None:
    value = analysis.stop.value
    if not math.isfinite(value):
        ax.text(0.02, 0.03, stop_text(analysis), transform=ax.transAxes, ha="left", va="bottom", fontsize="small")
        return
    # Label below the zero line, on the side with more room.
    left_side = value > 0.5 * (analysis.grid[0] + analysis.grid[-1])
    ax.annotate(
        stop_text(analysis), (value, 0.0),
        xytext=(-30 if left_side else 30, -38), textcoords="offset points",
        ha="right" if left_side else "left", va="top", fontsize="small",
        arrowprops={"arrowstyle": "->", "color": "black", "linewidth": 0.8},
        zorder=6,
    )


def _switch_range(analysis) -> tuple[float, float]:
    """The switch range, clipped to the chart."""
    low, high = analysis.switch.low, analysis.switch.high
    grid = analysis.grid
    return float(np.clip(low, grid[0], grid[-1])), float(np.clip(high, grid[0], grid[-1]))


def _span(grid: np.ndarray, low: float, high: float) -> np.ndarray:
    """Grid points between low and high, with both ends included exactly."""
    inside = grid[(grid > low) & (grid < high)]
    return np.concatenate(([low], inside, [high]))


def _position_text(analysis, position) -> str:
    def text(value: float) -> str:
        if value == math.inf:
            return f"above {analysis.grid[-1]:.0f}"
        if value == -math.inf:
            return f"below {analysis.grid[0]:.0f}"
        return f"{value:.0f}"

    return f"{text(position.value)} ({text(position.low)} to {text(position.high)})"
