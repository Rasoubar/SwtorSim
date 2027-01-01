"""Crit against Mastery: the fit, the relic switch, the Crit stop and their ranges.

Per relic pair, at the build's Mastery m0,

    DPS(c, m) = S(c) + (m - m0) * M(c)

S and M are linear in 1, x and x^2, where x is the sim's diminishing-return
curve for Critical Rating: DPS holds crit chance times crit damage, which is
x^2. When chance and damage use different curves p and d, the terms are 1, p, d
and p * d. Only the constant of S is free; every other coefficient is held at
zero or above, so a stat never lowers DPS and never loses value to more Crit.

The chart line is the DPS gained per point moved from Mastery to Crit,
dDPS/dc - dDPS/dm, at m0. The relic switch is where both chart pairs give the
same DPS. The Crit stop is where the line of the better pair reaches zero. The
95% ranges come from refitting resampled fights, both pairs together.

A position of +inf means "above the plotted Crit" and -inf "below it".
"""

from dataclasses import dataclass
from itertools import combinations

import numpy as np

RESAMPLES = 1000
GRID_STEP = 1.0
# Standard errors a pair must lead both chart pairs by to count as clearly better.
CLEAR_LEAD_SIGMAS = 3.0
# A fight below this share of the fitted DPS is broken (a locked-up rotation), not unlucky.
LOCKED_UP_SHARE = 0.5
# Mastery is fitted per this many points, which keeps the design well conditioned.
_MASTERY_UNIT = 1000.0


@dataclass(frozen=True)
class CritCurves:
    """Level-85 style caps and divisors for the two critical-rating curves."""

    level: int
    chance_cap: float
    chance_divisor: float
    damage_cap: float
    damage_divisor: float

    @property
    def shared(self) -> bool:
        """True when chance and damage are the same function of rating."""
        return bool(
            np.isclose(self.chance_cap, self.damage_cap)
            and np.isclose(self.chance_divisor, self.damage_divisor)
        )


@dataclass
class PairLine:
    """One relic pair: DPS per point moved from Mastery to Crit, with its 95% limits."""

    key: str
    values: np.ndarray
    low: np.ndarray
    high: np.ndarray


@dataclass
class Position:
    """A Crit Rating with its 95% range."""

    value: float
    low: float
    high: float


@dataclass
class Analysis:
    """Everything the chart needs. ``left`` is the better pair at the low end."""

    grid: np.ndarray
    left: PairLine
    right: PairLine
    switch: Position
    stop: Position
    extra_switches: list[float]


def crit_curve(rating, cap: float, divisor: float, level: int):
    """Returns the diminishing-return value and its derivative with respect to rating.

    This is the same expression as calc_dr, including at zero rating, plus
    d/dr = (cap - value) * (-ln(1 - 0.01/cap)) / (divisor * level).
    """
    rating = np.asarray(rating, dtype=float)
    base = 1.0 - (0.01 / cap)
    powered = base ** (rating / (divisor * level))
    value = cap * (1.0 - powered)
    derivative = (cap * powered) * (-np.log(base)) / (divisor * level)
    return value, derivative


def basis(rating, curves: CritCurves) -> tuple[np.ndarray, np.ndarray]:
    """Fit terms and their derivatives with respect to rating, one column per term."""
    _validate_curves(curves)
    chance, chance_slope = crit_curve(rating, curves.chance_cap, curves.chance_divisor, curves.level)
    one, zero = np.ones_like(chance), np.zeros_like(chance)
    if curves.shared:
        values = (one, chance, chance * chance)
        slopes = (zero, chance_slope, 2.0 * chance * chance_slope)
    else:
        damage, damage_slope = crit_curve(rating, curves.damage_cap, curves.damage_divisor, curves.level)
        values = (one, chance, damage, chance * damage)
        slopes = (zero, chance_slope, damage_slope, chance_slope * damage + chance * damage_slope)
    return np.column_stack(values), np.column_stack(slopes)


def fit_pair(crit, mastery, dps, mastery0: float, curves: CritCurves) -> np.ndarray:
    """Coefficients of one relic pair: the level terms, then the Mastery terms per 1000."""
    design, dps = _design(crit, mastery, dps, mastery0, curves)
    scale = _column_scale(design)
    scaled = design / scale
    return _solve_bounded(scaled.T @ scaled, scaled.T @ dps) / scale


def locked_up_fights(
    crit,
    mastery,
    dps: dict[str, np.ndarray],
    check_dps,
    check_index: np.ndarray,
    mastery0: float,
    curves: CritCurves,
) -> np.ndarray:
    """Marks the fights in which any relic pair did almost no damage.

    A rotation that waits forever on one step leaves a fraction of the normal DPS.
    The whole fight is marked, so all pairs keep the same fights. Check fights are
    measured against the last chart pair, which is close enough at this cutoff.
    """
    values, _ = basis(crit, curves)
    delta = (np.asarray(mastery, dtype=float) - mastery0) / _MASTERY_UNIT
    locked = np.zeros(len(crit), dtype=bool)
    for response in dps.values():
        keep = np.ones(len(crit), dtype=bool)
        # Refit without the marked fights, which pull the first fit down.
        for _ in range(3):
            beta = fit_pair(crit[keep], mastery[keep], response[keep], mastery0, curves)
            half = values.shape[1]
            expected = values @ beta[:half] + delta * (values @ beta[half:])
            keep = response >= LOCKED_UP_SHARE * expected
        locked |= ~keep
    locked[check_index] |= np.asarray(check_dps) < LOCKED_UP_SHARE * expected[check_index]
    return locked


def analyze(
    crit,
    mastery,
    dps: dict[str, np.ndarray],
    mastery0: float,
    build_crit: float,
    curves: CritCurves,
    pairs: tuple[str, str],
    sweep_min: float,
    sweep_max: float,
    seed: int,
    resamples: int = RESAMPLES,
) -> Analysis:
    """Fits both chart pairs and finds the switch, the stop and their 95% ranges.

    Fight i of both pairs has the same crit, mastery and seed, so one resample
    draws the same fights for both.
    """
    grid = np.linspace(sweep_min, sweep_max, int(round((sweep_max - sweep_min) / GRID_STEP)) + 1)
    values, slopes = basis(grid, curves)
    terms = values.shape[1]

    designs, responses = [], []
    for key in pairs:
        design, response = _design(crit, mastery, dps[key], mastery0, curves)
        designs.append(design)
        responses.append(response)
    design = designs[0]
    n = design.shape[0]
    scale = _column_scale(design)
    scaled = design / scale

    def solve(weights):
        weighted = scaled * weights[:, None]
        gram = weighted.T @ scaled
        return [_solve_bounded(gram, weighted.T @ response) / scale for response in responses]

    point = solve(np.ones(n))
    rng = np.random.default_rng(seed)
    sampled = [solve(np.bincount(rng.integers(0, n, n), minlength=n).astype(float)) for _ in range(resamples)]
    boots = [np.array([item[index] for item in sampled]) for index in (0, 1)]

    def line(beta):
        return beta[..., :terms] @ slopes.T - beta[..., terms:] @ values.T / _MASTERY_UNIT

    def level(beta):
        return beta[..., :terms] @ values.T

    # The left pair is the one that leads at the low end of the sweep.
    first = level(point[0]) - level(point[1])
    order = (0, 1) if first[0] > 0.0 else (1, 0)
    left_index, right_index = order

    difference = level(point[left_index]) - level(point[right_index])
    crossings = _falling_zeros(grid, difference)
    switch_value = _switch_position(grid, difference)
    boot_difference = level(boots[left_index]) - level(boots[right_index])
    switch = _position(switch_value, [_switch_position(grid, row) for row in boot_difference])

    lines = []
    for index in order:
        samples = line(boots[index])
        low, high = np.percentile(samples, (2.5, 97.5), axis=0)
        lines.append(PairLine(pairs[index], line(point[index]), low, high))

    def stop_of(betas, switch_at):
        left, right = betas[left_index], betas[right_index]

        def total(position):
            # Along the chart a Crit point costs a Mastery point.
            term_values, _ = basis(np.array([position]), curves)
            lost = (position - build_crit) / _MASTERY_UNIT
            return max(
                float((term_values @ beta[:terms] - lost * (term_values @ beta[terms:]))[0])
                for beta in (left, right)
            )

        return _stop_position(grid, line(left), line(right), switch_at, total)

    stop = _position(
        stop_of(point, switch_value),
        [
            stop_of((boots[0][i], boots[1][i]), _switch_position(grid, boot_difference[i]))
            for i in range(resamples)
        ],
    )
    return Analysis(
        grid=grid,
        left=lines[0],
        right=lines[1],
        switch=switch,
        stop=stop,
        extra_switches=[float(value) for value in crossings[1:]],
    )


def clearly_better_range(
    crit,
    mastery,
    check_dps,
    chart_dps: list[np.ndarray],
    mastery0: float,
    curves: CritCurves,
    sweep_min: float,
    sweep_max: float,
) -> tuple[float, float] | None:
    """Crit range where the checked pair clearly beats every chart pair, or None.

    All DPS arrays are of the same fights (same crit, mastery and seeds), so the
    differences are fitted and shared luck cancels.
    """
    grid = np.linspace(sweep_min, sweep_max, 181)
    values, _ = basis(grid, curves)
    terms = values.shape[1]
    ahead = np.ones(grid.shape[0], dtype=bool)
    for other in chart_dps:
        design, difference = _design(
            crit, mastery, np.asarray(check_dps, dtype=float) - np.asarray(other, dtype=float), mastery0, curves
        )
        scale = _column_scale(design)
        scaled = design / scale
        inverse = np.linalg.pinv(scaled.T @ scaled)
        beta = inverse @ (scaled.T @ difference)
        residual = difference - scaled @ beta
        variance = float(residual @ residual) / (design.shape[0] - design.shape[1])
        features = values / scale[:terms]
        error = np.sqrt(np.maximum(
            np.sum((features @ inverse[:terms, :terms]) * features, axis=1) * variance, 0.0
        ))
        ahead &= features @ beta[:terms] > CLEAR_LEAD_SIGMAS * error
    if not ahead.any():
        return None
    return float(grid[ahead][0]), float(grid[ahead][-1])


def _design(crit, mastery, dps, mastery0, curves):
    crit = np.asarray(crit, dtype=float).reshape(-1)
    mastery = np.asarray(mastery, dtype=float).reshape(-1)
    dps = np.asarray(dps, dtype=float).reshape(-1)
    if not (crit.shape == mastery.shape == dps.shape):
        raise ValueError("crit, mastery, and dps must have the same length.")
    if not np.all(np.isfinite(dps)):
        raise ValueError("dps contains non-finite values.")
    values, _ = basis(crit, curves)
    delta = ((mastery - mastery0) / _MASTERY_UNIT)[:, None]
    design = np.hstack((values, delta * values))
    if crit.shape[0] <= design.shape[1]:
        raise ValueError(f"Need more than {design.shape[1]} samples to fit the crit curves, got {crit.shape[0]}.")
    if np.linalg.matrix_rank(design / _column_scale(design)) < design.shape[1]:
        raise ValueError("Crit-curve design is singular: the fights do not vary Crit and Mastery enough.")
    return design, dps


def _column_scale(design: np.ndarray) -> np.ndarray:
    scale = np.linalg.norm(design, axis=0)
    scale[scale == 0.0] = 1.0
    return scale


def _solve_bounded(gram: np.ndarray, moment: np.ndarray) -> np.ndarray:
    """Least squares with every coefficient but the first at zero or above.

    Solves the normal equations with each possible set of coefficients pinned to
    zero and keeps the best feasible one. The system has at most 8 unknowns.
    """
    size = moment.shape[0]
    plain = np.linalg.solve(gram, moment)
    if np.all(plain[1:] >= 0.0):
        return plain
    best, best_score = None, np.inf
    for pinned_count in range(1, size):
        for pinned in combinations(range(1, size), pinned_count):
            free = [index for index in range(size) if index not in pinned]
            beta = np.zeros(size)
            beta[free] = np.linalg.solve(gram[np.ix_(free, free)], moment[free])
            if np.any(beta[1:] < 0.0):
                continue
            score = float(beta @ gram @ beta - 2.0 * beta @ moment)
            if score < best_score:
                best, best_score = beta, score
    return best


def _falling_zeros(grid: np.ndarray, values: np.ndarray) -> np.ndarray:
    """Positions where values go from positive to zero or below."""
    index = np.flatnonzero((values[:-1] > 0.0) & (values[1:] <= 0.0))
    share = values[index] / (values[index] - values[index + 1])
    return grid[index] + share * (grid[index + 1] - grid[index])


def _switch_position(grid: np.ndarray, difference: np.ndarray) -> float:
    """Where the left pair stops leading. +inf if it never does, -inf if it never led."""
    if difference[0] <= 0.0:
        return -np.inf
    zeros = _falling_zeros(grid, difference)
    return float(zeros[0]) if zeros.size else np.inf


def _stop_position(grid, left_line, right_line, switch: float, total) -> float:
    """Where adding Crit stops paying, along the better pair's line.

    With several places where the line turns negative, the one with the most DPS
    wins. +inf: Crit still pays at the top of the sweep. -inf: it never pays.
    """
    line = np.where(grid < switch, left_line, right_line)
    index = np.flatnonzero((line[:-1] > 0.0) & (line[1:] <= 0.0))
    candidates: list[tuple[float, float]] = []
    for i in index:
        if grid[i] < switch <= grid[i + 1]:
            position = switch
        else:
            position = grid[i] + line[i] / (line[i] - line[i + 1]) * (grid[i + 1] - grid[i])
        candidates.append((float(position), float(position)))
    if line[0] <= 0.0:
        candidates.append((-np.inf, float(grid[0])))
    if line[-1] > 0.0:
        candidates.append((np.inf, float(grid[-1])))
    if len(candidates) == 1:
        return candidates[0][0]
    return max(candidates, key=lambda item: total(item[1]))[0]


def _position(value: float, samples: list[float]) -> Position:
    # "lower" and "higher" take real samples, so infinities never get interpolated.
    low = float(np.quantile(samples, 0.025, method="lower"))
    high = float(np.quantile(samples, 0.975, method="higher"))
    return Position(float(value), low, high)


def _validate_curves(curves: CritCurves) -> None:
    if isinstance(curves.level, bool) or not isinstance(curves.level, int) or curves.level < 1:
        raise ValueError("Crit curve level must be a positive integer.")
    for name, value in (("chance_cap", curves.chance_cap), ("damage_cap", curves.damage_cap)):
        if value <= 0.01:
            raise ValueError(f"{name} must be greater than 0.01.")
    for name, value in (("chance_divisor", curves.chance_divisor), ("damage_divisor", curves.damage_divisor)):
        if value <= 0.0:
            raise ValueError(f"{name} must be positive.")
