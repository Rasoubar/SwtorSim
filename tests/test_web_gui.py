"""Unit and integration tests for the SwtorSim Web GUI server and API."""

import io
import json
import unittest

from src.swtorsim.web_gui import (
    SIM_UI_HTML_PATH,
    SimulatorRequestHandler,
    execute_simulation_from_payload,
    get_class_gear_options,
    get_simulator_catalog,
    load_run_config_bundle,
    preview_character_stats,
)


class _InMemoryHandler(SimulatorRequestHandler):
    """In-memory harness for testing SimulatorRequestHandler without TCP sockets."""

    def __init__(self, method: str, path: str, body: dict | None = None):
        self.command = method
        self.path = path
        raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
        self.headers = {"Content-Length": str(len(raw_body))}
        self.rfile = io.BytesIO(raw_body)
        self.wfile = io.BytesIO()
        self.status_code = None
        self.response_headers = {}

    def send_response(self, code: int, message: str | None = None) -> None:
        self.status_code = code

    def send_header(self, keyword: str, value: str) -> None:
        self.response_headers[keyword] = value

    def end_headers(self) -> None:
        pass


class TestWebGui(unittest.TestCase):
    def test_catalog_discovery(self):
        catalog = get_simulator_catalog()
        self.assertEqual(catalog.get("environment"), "live")
        self.assertIn("run_configs", catalog)
        self.assertIn("disciplines", catalog)
        self.assertIn("builds", catalog)
        self.assertIn("choices_files", catalog)
        self.assertIn("rotations", catalog)
        self.assertIn("relics", catalog)
        self.assertTrue(len(catalog["run_configs"]) > 0)
        self.assertTrue(len(catalog["builds"]) > 0)
        self.assertTrue(len(catalog["relics"]) > 0)

        pts_catalog = get_simulator_catalog(env="pts")
        self.assertEqual(pts_catalog.get("environment"), "pts")
        self.assertTrue(len(pts_catalog["disciplines"]) > 0)
        self.assertTrue(len(pts_catalog["relics"]) > 0)

    def test_class_gear_options_and_run_config_bundle(self):
        bundle = load_run_config_bundle("tests/fixtures/run_config/Hatred.json")
        self.assertEqual(bundle["class_name"].lower(), "assassin")
        self.assertIn("Mastery", bundle["stats"])
        self.assertTrue(len(bundle["gear_options"]["tacticals"]) > 0)
        self.assertTrue(len(bundle["gear_options"]["legendaries"]) >= 2)

        gear = get_class_gear_options("data/extractor/live/disciplines/assassin/hatred.json")
        self.assertEqual(gear["class_name"].lower(), "assassin")
        self.assertIn("23", gear["skill_tree_levels"])

    def test_preview_character_stats_with_override(self):
        bundle = load_run_config_bundle("tests/fixtures/run_config/Hatred.json")
        rc = bundle["run_config"]

        base_preview = preview_character_stats(rc)
        cs_base = base_preview["computed_player_stats"]
        self.assertEqual(cs_base["gcd_seconds"], 1.4)
        self.assertGreater(cs_base["crit_chance_pct"], 20.0)

        # Override Alacrity Rating to 6048 (L85 1.3s GCD build threshold) and Offhand
        override_payload = dict(rc)
        override_payload["stats_override"] = {
            "Alacrity Rating": 6048,
        }
        override_payload["off_hand"] = {"min": 3161, "max": 4741}
        override_preview = preview_character_stats(override_payload)
        cs_over = override_preview["computed_player_stats"]
        self.assertEqual(cs_over["gcd_seconds"], 1.3)
        self.assertGreater(cs_over["alacrity_pct"], cs_base["alacrity_pct"])
        self.assertEqual(cs_over["off_hand_min"], 3161.0)
        self.assertEqual(cs_over["off_hand_max"], 4741.0)
        self.assertTrue(cs_over["has_offhand_weapon"])
        self.assertFalse(cs_base["has_offhand_weapon"])

    def test_execute_simulation_test_and_batch_modes(self):
        bundle = load_run_config_bundle("tests/fixtures/run_config/Hatred.json")
        rc = dict(bundle["run_config"])
        rc["dummy_hp"] = 500_000
        rc["duration"] = 45
        rc["seed"] = 42

        # 1. Single TEST Run
        rc["mode"] = "TEST"
        res_test = execute_simulation_from_payload(rc)
        self.assertEqual(res_test["mode"], "TEST")
        self.assertGreater(res_test["dps"], 1000.0)
        self.assertGreater(len(res_test["breakdown"]), 0)
        self.assertGreater(len(res_test["buffs"]), 0)
        self.assertGreater(len(res_test["combat_log"]), 0)

        # Same-tick ordering: an ability's cast must be logged before its damage.
        first_cast = {}
        first_dmg = {}
        for i, ev in enumerate(res_test["combat_log"]):
            bucket = first_cast if ev["category"] == "cast" else first_dmg
            bucket.setdefault(ev["ability"], i)
        self.assertGreater(len(first_cast), 0)
        for name, cast_idx in first_cast.items():
            if name in first_dmg:
                self.assertLess(cast_idx, first_dmg[name], f"{name}: damage logged before cast")

        # 2. Monte Carlo BATCH Run
        rc["mode"] = "BATCH"
        rc["iterations"] = 4
        res_batch = execute_simulation_from_payload(rc)
        self.assertEqual(res_batch["mode"], "BATCH")
        self.assertEqual(res_batch["iterations"], 4)
        self.assertEqual(len(res_batch["all_dps"]), 4)
        self.assertGreater(res_batch["avg_dps"], 1000.0)
        self.assertGreater(len(res_batch["histogram_bins"]), 0)
        self.assertGreater(len(res_batch["breakdown"]), 0)

    def test_http_request_handler_routes(self):
        self.assertTrue(SIM_UI_HTML_PATH.is_file())

        # GET /
        h_index = _InMemoryHandler("GET", "/")
        h_index.do_GET()
        self.assertEqual(h_index.status_code, 200)
        html_text = h_index.wfile.getvalue().decode("utf-8")
        self.assertIn("Combat Simulator Dashboard", html_text)
        self.assertIn('data-stat="Off_hand_min"', html_text)
        self.assertIn('data-stat="Off_hand_max"', html_text)

        # GET /api/catalog
        h_cat = _InMemoryHandler("GET", "/api/catalog")
        h_cat.do_GET()
        self.assertEqual(h_cat.status_code, 200)
        cat_data = json.loads(h_cat.wfile.getvalue().decode("utf-8"))
        self.assertIn("run_configs", cat_data)

        # GET /api/progress
        h_prog = _InMemoryHandler("GET", "/api/progress")
        h_prog.do_GET()
        self.assertEqual(h_prog.status_code, 200)
        prog_data = json.loads(h_prog.wfile.getvalue().decode("utf-8"))
        self.assertIn("completed", prog_data)
        self.assertIn("total", prog_data)
        self.assertIn("pct", prog_data)

        # GET /api/run_config
        h_rc = _InMemoryHandler(
            "GET", "/api/run_config?path=tests/fixtures/run_config/Hatred.json"
        )
        h_rc.do_GET()
        self.assertEqual(h_rc.status_code, 200)
        rc_bundle = json.loads(h_rc.wfile.getvalue().decode("utf-8"))
        self.assertIn("run_config", rc_bundle)

        # POST /api/simulate
        sim_payload = dict(rc_bundle["run_config"])
        sim_payload["mode"] = "TEST"
        sim_payload["dummy_hp"] = 300_000
        sim_payload["duration"] = 20
        h_sim = _InMemoryHandler("POST", "/api/simulate", body=sim_payload)
        h_sim.do_POST()
        self.assertEqual(h_sim.status_code, 200)
        sim_res = json.loads(h_sim.wfile.getvalue().decode("utf-8"))
        self.assertEqual(sim_res["mode"], "TEST")
        self.assertGreater(sim_res["dps"], 0.0)

    def test_pts_environment_and_level_scaling(self):
        # 1. PTS bundle returns PTS spec_path
        pts_bundle = load_run_config_bundle("tests/fixtures/run_config/Hatred.json", env="pts")
        self.assertIn("pts", pts_bundle["run_config"]["spec_path"])

        # 2. Level 80 vs 85 in PTS preview shows DR scaling
        p80_payload = dict(pts_bundle["run_config"])
        p80_payload["environment"] = "pts"
        p80_payload["level"] = 80
        p80_preview = preview_character_stats(p80_payload)

        p85_payload = dict(pts_bundle["run_config"])
        p85_payload["environment"] = "pts"
        p85_payload["level"] = 85
        p85_preview = preview_character_stats(p85_payload)

        # Same ratings at level 85 suffer higher DR divisor (lower crit/alacrity %)
        self.assertGreater(
            p80_preview["computed_player_stats"]["crit_chance_pct"],
            p85_preview["computed_player_stats"]["crit_chance_pct"],
        )
        self.assertGreater(
            p80_preview["computed_player_stats"]["alacrity_pct"],
            p85_preview["computed_player_stats"]["alacrity_pct"],
        )

        # 3. Simulate with PTS environment executes successfully
        p85_payload["mode"] = "TEST"
        p85_payload["dummy_hp"] = 300_000
        p85_payload["duration"] = 20
        sim_res = execute_simulation_from_payload(p85_payload)
        self.assertEqual(sim_res["environment"], "pts")
        self.assertGreater(sim_res["dps"], 0.0)


if __name__ == "__main__":
    unittest.main()
