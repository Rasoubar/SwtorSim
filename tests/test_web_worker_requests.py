"""Web worker requests must not share state, and a malformed result must not enter the run history."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class WorkerRequestIsolationTests(unittest.TestCase):
    def test_worker_dispatches_synchronously_without_shared_globals(self):
        # runPythonAsync runs later, so a second message could replace globals set for the first one.
        for rel in ("tools/web/sim_worker.js", "dist/sim_worker.js"):
            js = (ROOT / rel).read_text(encoding="utf-8")
            handler = js[js.index("self.onmessage"):]
            self.assertIn("bridgeModule.dispatch(action, payloadStr)", handler, rel)
            self.assertNotIn("globals.set", handler, rel)
            self.assertNotIn("runPythonAsync(", handler, rel)

    def test_simulator_checks_dps_before_storing_a_run(self):
        for rel in ("tools/simulator_ui.html", "dist/index.html"):
            html = (ROOT / rel).read_text(encoding="utf-8")
            check = html.index("!Number.isFinite(result.dps)")
            self.assertLess(check, html.index("ACTIVE_RESULT = result;"), rel)
            self.assertLess(check, html.index("RUN_HISTORY.unshift("), rel)


if __name__ == "__main__":
    unittest.main()
