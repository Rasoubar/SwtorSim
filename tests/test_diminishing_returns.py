import contextlib
import io
import json
import math
import os
import tempfile
import unittest
from dataclasses import replace
from unittest import mock

import matplotlib.pyplot as plt
import numpy as np

from src.diminishing_returns import fit, plots, runner
from src.diminishing_returns.config import CHART_PAIRS, CHECK_PAIR, load_dr_config
from src.diminishing_returns.main import summary_table
from src.diminishing_returns.raw import RawRun, load_raw, save_raw

CONFIG = "data/diminishing_returns/dr_config.json"
CURVES = fit.CritCurves(level=85, chance_cap=0.3, chance_divisor=2.41, damage_cap=0.3, damage_divisor=2.41)
SPLIT_CURVES = fit.CritCurves(level=85, chance_cap=0.3, chance_divisor=2.41, damage_cap=0.3, damage_divisor=3.2)
PAIRS = ("mastery_crit", "mastery_power")
MASTERY0 = 23000.0
BUILD_CRIT = 3000.0

# Level terms (1, x, x^2), then Mastery terms per 1000, as fit_pair returns them.
# Shaped like Hatred: a relic switch near 4700 Crit and a stop after it.
TRUE = {
    "mastery_crit": np.array([50000.0, 46000.0, 24000.0, 1000.0, 1000.0, 500.0]),
    "mastery_power": np.array([48442.0, 54000.0, 34000.0, 1000.0, 1000.0, 500.0]),
}


def model_dps(beta, crit, mastery, curves=CURVES):
    values, _ = fit.basis(crit, curves)
    half = values.shape[1]
    return values @ beta[:half] + (mastery - MASTERY0) / 1000.0 * (values @ beta[half:])


def fights(n=2000, noise=0.0, seed=1, true=None, sweep_max=9000.0):
    rng = np.random.default_rng(seed)
    crit = np.linspace(0.0, sweep_max + 1000.0, n)
    mastery = MASTERY0 + rng.uniform(-4500.0, 4500.0, n)
    dps = {
        key: model_dps(beta, crit, mastery) + rng.normal(0.0, noise, n)
        for key, beta in (true or TRUE).items()
    }
    return crit, mastery, dps


def analyze(crit, mastery, dps, resamples=100):
    return fit.analyze(
        crit, mastery, dps, MASTERY0, BUILD_CRIT, CURVES, PAIRS, 0.0, 9000.0, seed=7, resamples=resamples
    )


def true_switch_and_stop(true=None):
    true = true or TRUE
    grid = np.arange(0.0, 9000.5, 0.5)
    values, slopes = fit.basis(grid, CURVES)
    left, right = true["mastery_crit"], true["mastery_power"]
    switch = grid[np.argmax(values @ (left[:3] - right[:3]) <= 0.0)]
    lines = [slopes @ beta[:3] - values @ beta[3:] / 1000.0 for beta in (left, right)]
    line = np.where(grid < switch, *lines)
    stop = grid[(grid >= switch) & (line <= 0.0)][0]
    return float(switch), float(stop)


class FitTests(unittest.TestCase):
    def test_exact_data_gives_back_switch_stop_and_line(self):
        analysis = analyze(*fights())
        switch, stop = true_switch_and_stop()
        self.assertAlmostEqual(analysis.switch.value, switch, delta=2.0)
        self.assertAlmostEqual(analysis.stop.value, stop, delta=2.0)
        self.assertEqual((analysis.left.key, analysis.right.key), PAIRS)
        values, slopes = fit.basis(analysis.grid, CURVES)
        beta = TRUE["mastery_crit"]
        expected = slopes @ beta[:3] - values @ beta[3:] / 1000.0
        np.testing.assert_allclose(analysis.left.values, expected, atol=1e-6)

    def test_ranges_contain_the_truth_about_95_percent_of_the_time(self):
        switch, stop = true_switch_and_stop()
        hits = {"switch": 0, "stop": 0}
        trials = 80
        for trial in range(trials):
            analysis = analyze(*fights(n=600, noise=800.0, seed=100 + trial))
            hits["switch"] += analysis.switch.low <= switch <= analysis.switch.high
            hits["stop"] += analysis.stop.low <= stop <= analysis.stop.high
        for name, count in hits.items():
            self.assertGreaterEqual(count / trials, 0.86, name)

    def test_mastery_and_crit_terms_never_go_negative(self):
        crit, mastery, _dps = fights()
        falling = np.array([50000.0, -3000.0, 40000.0, 1500.0, -400.0, 900.0])
        beta = fit.fit_pair(crit, mastery, model_dps(falling, crit, mastery), MASTERY0, CURVES)
        self.assertTrue(np.all(beta[1:] >= 0.0), beta)
        values, _ = fit.basis(np.linspace(0.0, 10000.0, 500), CURVES)
        per_point = values @ beta[3:]
        self.assertTrue(np.all(np.diff(per_point) >= 0.0))

    def test_different_chance_and_damage_curves_use_their_product(self):
        values, slopes = fit.basis(np.array([2000.0]), SPLIT_CURVES)
        self.assertEqual(values.shape, (1, 4))
        self.assertAlmostEqual(values[0, 3], values[0, 1] * values[0, 2])
        step = 0.01
        numeric = (fit.basis([2000.0 + step], SPLIT_CURVES)[0] - fit.basis([2000.0 - step], SPLIT_CURVES)[0]) / (2 * step)
        np.testing.assert_allclose(slopes, numeric, rtol=1e-6, atol=1e-12)

    def test_pairs_that_never_switch(self):
        true = {**TRUE, "mastery_power": TRUE["mastery_crit"] - [3000.0, 0, 0, 0, 0, 0]}
        analysis = analyze(*fights(true=true))
        self.assertEqual((analysis.switch.value, analysis.switch.low, analysis.switch.high), (math.inf,) * 3)
        self.assertEqual([key for key, _x, _y in plots.average_curves(analysis)], ["mastery_crit"])
        crit, low, high = plots.limit_curves(analysis)
        self.assertEqual(len(crit), len(np.unique(crit)))
        self.assertIn("over the whole chart", plots.switch_text(analysis))

    def test_line_that_never_reaches_zero(self):
        true = {key: beta * [1, 1, 1, 0.01, 0.01, 0.01] for key, beta in TRUE.items()}
        analysis = analyze(*fights(true=true))
        self.assertEqual(analysis.stop.value, math.inf)
        self.assertEqual(plots.stop_text(analysis), "Crit stays ahead up to 9000")

    def test_two_places_where_crit_stops_paying_pick_the_one_with_more_dps(self):
        grid = np.linspace(0.0, 100.0, 101)
        left = 20.0 - grid          # zero at 20, before the switch at 50
        right = 80.0 - grid         # zero at 80, after it

        def run(gain_of_later):
            return fit._stop_position(
                grid, left, right, 50.0, lambda c: gain_of_later if c > 50.0 else 0.0
            )

        self.assertAlmostEqual(run(1.0), 80.0)
        self.assertAlmostEqual(run(-1.0), 20.0)


class ChartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.analysis = analyze(*fights(noise=800.0))

    def test_limits_jump_exactly_at_the_ends_of_the_switch_range(self):
        switch = self.analysis.switch
        self.assertLess(switch.low, switch.high)
        crit, low, high = plots.limit_curves(self.analysis)
        doubled = crit[:-1][np.diff(crit) == 0.0]
        np.testing.assert_allclose(doubled, [switch.low, switch.high])
        jumps = np.flatnonzero(np.diff(crit) == 0.0)
        # Upper limit jumps at the lower end of the range, lower limit at its upper end.
        self.assertGreater(high[jumps[0] + 1] - high[jumps[0]], 0.1)
        self.assertAlmostEqual(low[jumps[0] + 1], low[jumps[0]])
        self.assertGreater(low[jumps[1] + 1] - low[jumps[1]], 0.1)
        self.assertAlmostEqual(high[jumps[1] + 1], high[jumps[1]])

    def test_both_lines_cover_the_switch_range(self):
        switch = self.analysis.switch
        (left_key, left_x, _), (right_key, right_x, _) = plots.average_curves(self.analysis)
        self.assertEqual((left_key, right_key), PAIRS)
        self.assertAlmostEqual(left_x[-1], switch.high)
        self.assertAlmostEqual(right_x[0], switch.low)

    def test_figure_labels_switch_and_stop(self):
        result = runner.SpecResult("Test/Spec", self.analysis, 6048.0, "gear", "8.0", "author")
        fig = plots.build_figure(result)
        self.addCleanup(plt.close, fig)
        texts = [text.get_text() for text in fig.axes[0].texts]
        self.assertTrue(any(text.startswith("Relic switch ") for text in texts), texts)
        self.assertTrue(any(text.startswith("Stop Crit ") for text in texts), texts)
        legend = [text.get_text() for text in fig.axes[0].get_legend().get_texts()]
        self.assertEqual(legend, ["Mastery + Crit relics", "Mastery + Power relics"])
        self.assertFalse(set(legend) & set(texts))
        table = summary_table([result])
        self.assertIn("Test/Spec", table)
        self.assertTrue(table.isascii())


class LockedUpTests(unittest.TestCase):
    def test_broken_fights_are_marked_and_normal_noise_is_not(self):
        crit, mastery, dps = fights(n=600, noise=1500.0)
        index = np.arange(0, 600, 3)
        check = dps["mastery_crit"][index].copy()
        dps["mastery_crit"][[10, 11]] *= 0.05
        dps["mastery_power"][400] *= 0.4
        check[5] *= 0.1
        locked = fit.locked_up_fights(crit, mastery, dps, check, index, MASTERY0, CURVES)
        self.assertEqual(np.flatnonzero(locked).tolist(), [10, 11, 15, 400])


class CheckPairTests(unittest.TestCase):
    def test_only_a_clear_lead_over_both_pairs_is_reported(self):
        crit, mastery, dps = fights(n=600, noise=300.0)
        chart = [dps[key] for key in PAIRS]
        best = np.maximum(*[model_dps(TRUE[key], crit, mastery) for key in PAIRS])
        rng = np.random.default_rng(3)

        def check(offset):
            checked = best + offset + rng.normal(0.0, 100.0, crit.shape[0])
            return fit.clearly_better_range(crit, mastery, checked, chart, MASTERY0, CURVES, 0.0, 9000.0)

        self.assertIsNone(check(-500.0))
        found = check(1500.0)
        self.assertIsNotNone(found)
        self.assertLess(found[0], found[1])


class ConfigAndFileTests(unittest.TestCase):
    def load_changed(self, change):
        with open(CONFIG, encoding="utf-8") as handle:
            raw = json.load(handle)
        change(raw)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "dr.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(raw, handle)
            return load_dr_config(path)

    def test_shipped_config_loads(self):
        dr = load_dr_config(CONFIG)
        self.assertEqual(len(dr.specs), 18)
        self.assertEqual(
            (dr.samples_per_variant, dr.power_crit_check_samples, dr.jitter_mastery), (4000, 600, 4500.0)
        )

    def test_config_errors(self):
        with self.assertRaisesRegex(ValueError, "only supports Mastery"):
            self.load_changed(lambda raw: raw["jitter"].update(Power=2000))
        with self.assertRaisesRegex(ValueError, "power_crit_check_samples"):
            self.load_changed(lambda raw: raw.pop("power_crit_check_samples"))

    def test_spec_names_select_either_half(self):
        dr = load_dr_config(CONFIG)
        index = runner.select_specs(dr, ["hatred"])
        self.assertEqual([dr.specs[i].name for i in index], ["Hatred/Serenity"])
        self.assertEqual(index, runner.select_specs(dr, ["Serenity", "Hatred/Serenity"]))
        with self.assertRaisesRegex(ValueError, "No DR spec named"):
            runner.select_specs(dr, ["nothing"])

    def test_saved_fights_load_again_and_old_files_are_refused(self):
        crit, mastery, dps = fights(n=20)
        index = np.arange(0, 20, 2)
        dps[CHECK_PAIR] = dps["mastery_crit"][index]
        run = RawRun("A/B", crit, mastery, np.arange(20), dps, index, MASTERY0, BUILD_CRIT, 6048.0, 0.0, 9000.0)
        with tempfile.TemporaryDirectory() as folder:
            path = save_raw(run, os.path.join(folder, "raw.npz"))
            loaded = load_raw(path)
            np.testing.assert_array_equal(loaded.check_index, index)
            for key in (*CHART_PAIRS, CHECK_PAIR):
                np.testing.assert_array_equal(loaded.dps[key], dps[key])
            old = os.path.join(folder, "old.npz")
            np.savez(old, meta=np.array(json.dumps({"spec_name": "A/B"})))
            with self.assertRaisesRegex(ValueError, "older version"):
                load_raw(old)


class RealRunTests(unittest.TestCase):
    def test_short_hatred_run_saves_fits_and_plots(self):
        dr = load_dr_config(CONFIG)
        dr.samples_per_variant, dr.power_crit_check_samples = 40, 12
        index = runner.select_specs(dr, ["Hatred"])[0]
        spec = dr.specs[index]
        dr.specs[index] = replace(spec, run_config=replace(spec.run_config, duration=30))
        with tempfile.TemporaryDirectory() as folder:
            def in_folder(name, out_dir=None):
                return os.path.join(folder, "raw.npz")

            with mock.patch.object(runner, "raw_results_path", in_folder), contextlib.redirect_stdout(io.StringIO()):
                result = next(iter(runner.run_specs(dr, ["Hatred"])))
                redrawn = runner.refit_raw(os.path.join(folder, "raw.npz"), dr)
            saved = load_raw(os.path.join(folder, "raw.npz"))
            self.assertTrue(os.path.getsize(plots.write_plot(result, folder)) > 0)
        self.assertEqual(len(saved.dps["mastery_crit"]), 40)
        self.assertEqual(len(saved.dps[CHECK_PAIR]), 12)
        self.assertTrue(np.all(saved.dps["mastery_power"] > 1000.0))
        np.testing.assert_array_equal(redrawn.analysis.left.values, result.analysis.left.values)


if __name__ == "__main__":
    unittest.main()
