"""Boss HP range on the simulator page: its small calculations, and that normal runs do not depend on it."""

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
        source = "\n".join(_function(n) for n in ("rangePoints", "rangeBest", "rangeAverages"))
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


class HpRangeIsOptionalTests(unittest.TestCase):
    def test_range_is_off_until_switched_on(self):
        self.assertIn("let HP_RANGE_ON = false;", HTML)
        self.assertIn('<div class="range-box" id="hpRangeBox" hidden>', HTML)

    def test_normal_run_only_branches_when_the_range_is_on(self):
        self.assertIn("if (HP_RANGE_ON) return runHpRange();", _function("runSimulation"))
        self.assertNotRegex(_function("buildPayloadFromForm"), "hpRange|HP_RANGE")

    def test_range_leaves_the_other_results_alone(self):
        body = _function("runHpRange")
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
