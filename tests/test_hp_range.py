"""Boss HP range and rotation compare on the simulator page: their calculations, and that normal runs do not depend on them."""

import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "tools" / "simulator_ui.html").read_text(encoding="utf-8")


def _function(name: str) -> str:
    """The source of one top-level function of the page (its closing brace is indented by two spaces)."""
    return re.search(rf"^  (?:async )?function {name}\(.*?^  }}$", HTML, re.S | re.M).group(0)


def _js_runtime() -> tuple[str, dict[str, str]] | None:
    """Node, or the one inside VS Code when Node is not installed."""
    node = shutil.which("node")
    if node:
        return node, dict(os.environ)
    code = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "Code.exe"
    if code.is_file():
        return str(code), {**os.environ, "ELECTRON_RUN_AS_NODE": "1"}
    return None


class HpRangeCalculationTests(unittest.TestCase):
    def _run(self, expression: str):
        runtime = _js_runtime()
        if runtime is None:
            self.skipTest("no JavaScript runtime on this computer")
        source = "\n".join(_function(n) for n in ("rangePoints", "rangeBest", "rangeAverages", "abilityDifferences", "abilityRates"))
        out = subprocess.run(
            [runtime[0], "-e", f"{source}\nprocess.stdout.write(JSON.stringify({expression}));"],
            env=runtime[1], capture_output=True, text=True, timeout=60, check=True,
        )
        return json.loads(out.stdout)

    def test_points_include_both_ends_without_drift(self):
        points = self._run("rangePoints(5, 10, 0.25)")
        self.assertEqual((len(points), points[0], points[1], points[-1]), (21, 5_000_000, 5_250_000, 10_000_000))
        self.assertEqual(self._run("rangePoints(0.1, 0.7, 0.1)"), [i * 100_000 for i in range(1, 8)])

    def test_points_never_pass_the_end(self):
        self.assertEqual(self._run("rangePoints(5, 6, 0.4)"), [5_000_000, 5_400_000, 5_800_000])

    def test_bad_ranges_have_no_points(self):
        self.assertEqual(self._run("[rangePoints(6, 5, 1), rangePoints(5, 6, 0), rangePoints(NaN, 6, 1)]"), [[], [], []])

    def test_lead_inside_the_noise_is_not_clear(self):
        close = self._run("rangeBest([{dps: 100, ci: 30}, {dps: 140, ci: 30}])")
        self.assertEqual((close["index"], close["lead"], close["clear"]), (1, 40, False))
        self.assertTrue(self._run("rangeBest([{dps: 100, ci: 30}, {dps: 145, ci: 30}])")["clear"])

    def test_no_winner_while_a_rotation_is_missing(self):
        self.assertIsNone(self._run("rangeBest([{dps: 100, ci: 1}, null])"))
        self.assertIsNone(self._run("rangeBest([{dps: 100, ci: 1}])"))

    def test_average_only_uses_hp_values_every_rotation_finished(self):
        avg = self._run(
            "rangeAverages([{cells: [{dps: 10, ci: 2}, {dps: 20, ci: 4}, {dps: 900, ci: 6}]},"
            " {cells: [{dps: 30, ci: 1}, {dps: 50, ci: 3}, null]}], 3)"
        )
        self.assertEqual(avg, {"count": 2, "cells": [{"dps": 15, "ci": 3}, {"dps": 40, "ci": 2}]})

    def test_ability_differences_biggest_first_and_unused_abilities(self):
        rows = self._run(
            "abilityDifferences([{cells: [{abilities: [{name: 'A', dps: 100, casts: 4, hits: 8}, {name: 'B', dps: 50, casts: 0, hits: 6}]}]},"
            " {cells: [{abilities: [{name: 'A', dps: 110, casts: 5, hits: 9}]}]}], 1)"
        )
        self.assertEqual([(r["name"], r["gap"]) for r in rows], [("B", 50), ("A", 10)])
        self.assertIsNone(rows[0]["cells"][1])
        self.assertEqual(rows[1]["cells"][1], {"dps": 110, "casts": 5, "hits": 9})

    def test_ability_differences_average_only_hp_values_every_rotation_finished(self):
        cell = "{abilities: [{name: 'A', dps: %d, casts: 2, hits: 2}]}"
        rows = self._run(
            f"abilityDifferences([{{cells: [{cell % 10}, {cell % 30}, {cell % 900}]}}, {{cells: [{cell % 20}, {cell % 20}, null]}}], 3)"
        )
        self.assertEqual([c["dps"] for c in rows[0]["cells"]], [20, 20])
        self.assertEqual(self._run(f"abilityDifferences([{{cells: [{cell % 10}]}}, {{cells: [null]}}], 1)"), [])

    def test_ability_rates_are_per_minute(self):
        rates = self._run("abilityRates({duration: 120, breakdown: [{name: 'Tick', dps: 5, casts: null, hits: 60}]})")
        self.assertEqual(rates, [{"name": "Tick", "dps": 5, "casts": 0, "hits": 30}])


class HpRangeIsOptionalTests(unittest.TestCase):
    def test_range_is_off_until_switched_on(self):
        self.assertIn("let HP_RANGE_ON = false;", HTML)
        self.assertIn("let COMPARE_ON = false;", HTML)
        self.assertIn('<div class="range-box" id="compareBox" hidden>', HTML)
        self.assertIn('<div class="range-box" id="hpRangeBox" hidden>', HTML)

    def test_normal_run_only_branches_when_range_or_compare_is_on(self):
        self.assertIn("if (isMultiRun()) return runMultiRun();", _function("runSimulation"))
        self.assertIn("return HP_RANGE_ON || COMPARE_ON;", _function("isMultiRun"))
        self.assertNotRegex(_function("buildPayloadFromForm"), "hpRange|HP_RANGE|COMPARE")

    def test_compare_works_in_every_mode(self):
        self.assertNotIn("COMPARE_ON", _function("setSimMode"))
        self.assertNotIn("HP_RANGE_ON", _function("setCompare"))
        self.assertNotIn("(Compare)", HTML)

    def test_normal_batches_keep_their_own_fight_count(self):
        self.assertIn('id="iterationsInput" value="50"', HTML)
        self.assertIn('let OTHER_ITERATIONS = "20";', HTML)
        self.assertIn("iterations: normalIterations(),", _function("buildPayloadFromForm"))

    def test_looking_at_one_seed_is_never_a_comparison(self):
        self.assertIn("setCompare(false);", _function("applySeedAndRun"))

    def test_range_leaves_the_other_results_alone(self):
        body = _function("runMultiRun")
        for name in ("ACTIVE_RESULT", "RUN_HISTORY", "PINNED_BASELINE", "renderAllResultPanels"):
            self.assertNotIn(name, body)

    def test_range_is_a_mode_of_its_own_and_the_others_turn_it_off(self):
        self.assertIn("onclick=\"setSimMode('RANGE')\"", HTML)
        body = _function("setSimMode")
        self.assertIn('HP_RANGE_ON = mode === "RANGE";', body)
        self.assertIn('CURRENT_MODE = HP_RANGE_ON ? "BATCH" : mode;', body)

    def test_the_result_tab_is_always_there(self):
        self.assertIn("switchTab('tabHpRange')", HTML)
        self.assertIn('id="tabHpRange"', HTML)


if __name__ == "__main__":
    unittest.main()
