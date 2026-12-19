"""Mobile responsive layout and mobile Pyodide worker-cap checks."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class MobileUiTests(unittest.TestCase):
    def test_simulator_ui_has_mobile_responsive_shell(self):
        html = (ROOT / "tools/simulator_ui.html").read_text(encoding="utf-8")
        self.assertIn('viewport-fit=cover', html)
        self.assertIn('@media (max-width: 900px)', html)
        self.assertIn('@media (max-width: 520px)', html)
        self.assertIn('id="mobileNav"', html)
        self.assertIn('id="mobileTabSetup"', html)
        self.assertIn('id="mobileRunBtn"', html)
        self.assertIn('id="mobileTabResults"', html)
        self.assertIn('id="openRotationBuilderMobileBtn"', html)
        self.assertIn('function setMobileView(view)', html)
        self.assertIn('setMobileView("results")', html)
        self.assertIn('setMobileView("setup")', html)
        self.assertIn('class="tab-lbl-short"', html)
        self.assertIn('id="mobileBreakdownSort"', html)
        self.assertIn('class="m-card-list"', html)
        self.assertIn('desktop-only-table', html)
        self.assertIn('/simulating/i.test(txt)', html)
        self.assertNotIn('/simulat/i.test(txt)', html)
        self.assertIn('_lastPickerResizeW', html)
        self.assertIn('(function initMobileShell() {\n    setMobileView("results");', html.replace('\r\n', '\n'))

    def test_rotation_builder_and_secondary_pages_have_mobile_rules(self):
        rb_html = (ROOT / "tools/rotation_builder_ui.html").read_text(encoding="utf-8")
        self.assertIn('viewport-fit=cover', rb_html)
        self.assertIn('@media (max-width: 900px)', rb_html)
        self.assertIn('id="rbMobileNav"', rb_html)
        self.assertIn('id="rbMobileLoadToggle"', rb_html)
        self.assertIn('function setRbMobileView(view)', rb_html)

        for rel in (
            "tools/rotation_chart_ui.html",
            "tools/rotation_timeline_ui.html",
            "tools/rotation_map_ui.html",
            "tools/debugger_ui.html",
            "tools/galactic_axiom_ui.html",
        ):
            html = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("@media", html, f"{rel} missing responsive @media rules")

    def test_pyodide_client_caps_default_workers_on_mobile(self):
        js = (ROOT / "tools/web/pyodide_client.js").read_text(encoding="utf-8")
        self.assertIn("const isMobileDevice =", js)
        self.assertIn("window.__swtorsimIsMobile = isMobileDevice;", js)
        self.assertIn("const autoDefaultCores = isMobileDevice ? 1 : hardwareCores;", js)
        self.assertIn("const defaultCores = hasSavedCores ? savedCores : autoDefaultCores;", js)

    def test_dist_bundle_includes_mobile_updates(self):
        dist_index = ROOT / "dist/index.html"
        dist_client = ROOT / "dist/pyodide_client.js"
        if dist_index.is_file():
            html = dist_index.read_text(encoding="utf-8")
            self.assertIn('id="mobileNav"', html)
            self.assertIn('@media (max-width: 900px)', html)
        if dist_client.is_file():
            js = dist_client.read_text(encoding="utf-8")
            self.assertIn("const isMobileDevice =", js)
            self.assertIn("const autoDefaultCores = isMobileDevice ? 1 : hardwareCores;", js)


if __name__ == "__main__":
    unittest.main()
