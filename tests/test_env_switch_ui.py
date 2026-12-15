"""Header Live/PTS labels: Live is 8.0, and the PTS control cannot be selected."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _open_tag(html: str, element_id: str) -> str:
    start = html.index(f'id="{element_id}"')
    tag_start = html.rfind("<", 0, start)
    return html[tag_start: html.index(">", start) + 1]


class EnvSwitchLabelTests(unittest.TestCase):
    def test_simulator_and_builder_label_live_80_and_disable_pts(self):
        for rel in ("tools/simulator_ui.html", "tools/rotation_builder_ui.html"):
            html = (ROOT / rel).read_text(encoding="utf-8")
            live = _open_tag(html, "envLiveBtn")
            pts = _open_tag(html, "envPtsBtn")
            self.assertIn(">Live (8.0)</button>", html)
            self.assertIn(">PTS</button>", html)
            self.assertNotIn("Live (7.9)", html)
            self.assertNotIn(">8.0</button>", html)
            self.assertIn("setEnvironment('live')", live)
            self.assertIn(" disabled", pts)
            self.assertNotIn("setEnvironment('pts')", pts)

    def test_debugger_labels_live_80_and_disables_pts(self):
        html = (ROOT / "tools/debugger_ui.html").read_text(encoding="utf-8")
        self.assertIn('<option value="live">Live (8.0)</option>', html)
        self.assertIn('<option value="pts" disabled>PTS</option>', html)
        self.assertNotIn("Live (7.9)", html)
        self.assertNotIn("PTS (8.0)", html)
