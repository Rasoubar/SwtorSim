"""Saved run configs keep a single class key and a single spec key."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.swtorsim.web_gui import (
    load_run_config_bundle,
    normalize_saved_run_config,
    prune_unchanged_stats_override,
)

MARKSMANSHIP_SPEC = "data/extractor/live/disciplines/sniper/marksmanship.json"


class RunConfigClassSpecTests(unittest.TestCase):
    def test_placeholder_pair_is_replaced_from_the_discipline(self):
        body = {
            "class": "",
            "class_name": "",
            "spec": "-- Select Discipline --",
            "spec_name": "-- Select Discipline --",
            "spec_path": MARKSMANSHIP_SPEC,
            "stats_path": "data/builds/L80_14gcd_yellow.json",
        }
        out = normalize_saved_run_config(body)
        self.assertIs(out, body)
        self.assertEqual(list(out)[:2], ["class", "spec"])
        self.assertEqual(out["class"], "Sniper")
        self.assertEqual(out["spec"], "Marksmanship")
        self.assertNotIn("class_name", out)
        self.assertNotIn("spec_name", out)
        self.assertEqual(out["spec_path"], MARKSMANSHIP_SPEC)
        self.assertEqual(out["stats_path"], "data/builds/L80_14gcd_yellow.json")

    def test_explicit_class_and_spec_win_and_name_copies_are_dropped(self):
        body = {
            "spec_path": MARKSMANSHIP_SPEC,
            "class": "Gunslinger",
            "class_name": "Sniper",
            "spec": "Dirty Fighting",
            "spec_name": "Marksmanship",
        }
        out = normalize_saved_run_config(body)
        self.assertEqual(out["class"], "Gunslinger")
        self.assertEqual(out["spec"], "Dirty Fighting")
        self.assertNotIn("class_name", out)
        self.assertNotIn("spec_name", out)
        self.assertEqual(list(out)[:2], ["class", "spec"])

    def test_legacy_name_keys_fold_into_class_and_spec(self):
        body = {"class_name": "Sniper", "spec_name": "Marksmanship", "seed": 42}
        out = normalize_saved_run_config(body)
        self.assertEqual(out, {"class": "Sniper", "spec": "Marksmanship", "seed": 42})

    def test_bundle_does_not_inject_duplicate_keys(self):
        bundle = load_run_config_bundle("data/run_config/Marksmanship.json")
        raw = bundle["run_config"]
        self.assertEqual(raw["class"], "Sniper")
        self.assertEqual(raw["spec"], "Marksmanship")
        self.assertNotIn("class_name", raw)
        self.assertNotIn("spec_name", raw)
        self.assertEqual(bundle["class_name"], "Sniper")
        self.assertEqual(bundle["spec"], "Marksmanship")

    def test_bundle_still_reads_legacy_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "legacy.json"
            path.write_text(
                json.dumps({"class_name": "Sniper", "spec_name": "Marksmanship", "seed": 7}),
                encoding="utf-8",
            )
            bundle = load_run_config_bundle(str(path))
        raw = bundle["run_config"]
        self.assertEqual(bundle["class_name"], "Sniper")
        self.assertEqual(bundle["spec"], "Marksmanship")
        self.assertEqual(raw["class_name"], "Sniper")
        self.assertEqual(raw["spec_name"], "Marksmanship")
        self.assertNotIn("class", raw)
        self.assertNotIn("spec", raw)

    def test_shipped_run_configs_use_one_class_and_one_spec(self):
        files = sorted((ROOT / "data" / "run_config").glob("*.json"))
        self.assertTrue(files)
        for path in files:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("class", data, path.name)
            self.assertIn("spec", data, path.name)
            self.assertNotIn("class_name", data, path.name)
            self.assertNotIn("spec_name", data, path.name)
            self.assertFalse(str(data["class"]).lower().startswith("-- select"), path.name)
            self.assertFalse(str(data["spec"]).lower().startswith("-- select"), path.name)


class RunConfigStatsOverrideTests(unittest.TestCase):
    # A build file of the tests' own: the builds in data/builds are the user's and their numbers change.
    BUILD = {
        "Mastery": 23362,
        "Power": 18607,
        "Force-Tech Power": 11740,
        "Critical Rating": 1000,
        "Alacrity Rating": 2646,
        "Accuracy Rating": 0,
    }

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.build_path = str(Path(tmp.name) / "build.json")
        Path(self.build_path).write_text(json.dumps(self.BUILD), encoding="utf-8")

    def test_matching_override_is_omitted(self):
        body = {
            "stats_path": self.build_path,
            "stats_override": dict(self.BUILD),
            "seed": 1,
        }
        out = prune_unchanged_stats_override(body)
        self.assertIs(out, body)
        self.assertNotIn("stats_override", out)
        self.assertEqual(out["seed"], 1)

    def test_only_changed_stats_are_kept(self):
        body = {
            "stats_path": self.build_path,
            "stats_override": dict(self.BUILD, **{"Critical Rating": 3000}),
        }
        out = prune_unchanged_stats_override(body)
        self.assertEqual(out["stats_override"], {"Critical Rating": 3000})

    def test_whole_number_float_matches_the_file_integer(self):
        body = {
            "stats_path": self.build_path,
            "stats_override": {"Mastery": 23362.0, "Power": 1},
        }
        out = prune_unchanged_stats_override(body)
        self.assertEqual(out["stats_override"], {"Power": 1})

    def test_shared_power_key_matches_split_force_and_tech(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "split.json"
            path.write_text(json.dumps({"Force Power": 50, "Tech Power": 50, "Mastery": 10}), encoding="utf-8")
            body = {
                "stats_path": str(path),
                "stats_override": {"Force-Tech Power": 50, "Mastery": 11},
            }
            out = prune_unchanged_stats_override(body)
        self.assertEqual(out["stats_override"], {"Mastery": 11})

    def test_missing_stats_file_keeps_the_override(self):
        body = {
            "stats_path": "data/builds/does_not_exist.json",
            "stats_override": {"Mastery": 1},
        }
        out = prune_unchanged_stats_override(body)
        self.assertEqual(out["stats_override"], {"Mastery": 1})

    def test_blank_stats_path_keeps_the_override(self):
        body = {"stats_override": {"Mastery": 1}}
        out = prune_unchanged_stats_override(body)
        self.assertEqual(out["stats_override"], {"Mastery": 1})

    def test_empty_override_is_removed(self):
        body = {"stats_path": "data/builds/L85_13gcd_yellow.json", "stats_override": {}}
        out = prune_unchanged_stats_override(body)
        self.assertNotIn("stats_override", out)


# Pinned preset with no ``environment`` field and a ``spec_path`` under pts/ (the shipped configs are live now).
PTS_CONFIG = "tests/fixtures/run_config/Dirty_Fighting.json"


class RunConfigEnvironmentTests(unittest.TestCase):
    """A config without ``environment`` takes it from ``spec_path``."""

    def test_infer_pts_from_spec_path(self):
        from src.swtorsim.run_config import infer_run_config_environment, load_run_config

        raw = json.loads((ROOT / PTS_CONFIG).read_text(encoding="utf-8"))
        self.assertNotIn("environment", raw)
        self.assertEqual(infer_run_config_environment(raw), "pts")
        cfg = load_run_config(str(ROOT / PTS_CONFIG))
        self.assertEqual(cfg.environment, "pts")
        self.assertIn("/pts/", cfg.spec_path.replace("\\", "/"))

    def test_explicit_environment_field_wins(self):
        from src.swtorsim.run_config import infer_run_config_environment

        self.assertEqual(
            infer_run_config_environment({
                "environment": "live",
                "spec_path": "data/extractor/pts/disciplines/juggernaut/vengeance.json",
            }),
            "live",
        )

    def test_bundle_reports_file_environment_even_when_query_is_live(self):
        bundle = load_run_config_bundle(PTS_CONFIG, env="live")
        self.assertEqual(bundle["environment"], "pts")
        self.assertIn("/live/", bundle["run_config"]["spec_path"].replace("\\", "/"))

    def test_cli_applies_stats_override(self):
        import dataclasses

        from src.swtorsim.config_load import load_from_run_config
        from src.swtorsim.run_config import load_run_config

        cfg = load_run_config(str(ROOT / "data/run_config/Vengeance.json"), environment="pts")
        cfg = dataclasses.replace(cfg, stats_override={"Power": 1})
        inputs = load_from_run_config(cfg)
        self.assertEqual(inputs.stats_config["stats"]["Power"], 1)

    def test_cli_runner_forwards_config_seed(self):
        text = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("seed=getattr(config, \"seed\", 42)", text)

    def test_simulator_run_config_picker_defaults_to_empire(self):
        html = (ROOT / "tools/simulator_ui.html").read_text(encoding="utf-8")
        self.assertIn('let START_TAB = "imp";', html)
        self.assertIn('let PICKER_TAB = "imp";', html)
        self.assertNotIn('let START_TAB = "rep";', html)
        self.assertNotIn('let PICKER_TAB = "rep";', html)

    def test_simulator_ui_switches_environment_when_loading_a_preset(self):
        html = (ROOT / "tools/simulator_ui.html").read_text(encoding="utf-8")
        start = html.index("async function applyPresetRunConfig")
        body = html[start : start + 2200]
        self.assertIn("setEnvironment(fileEnv)", body)
        self.assertIn("bundle.environment", body)
        self.assertIn("environment: currentEnvironment === \"pts\" ? \"pts\" : \"live\"", html)

    def test_vengeance_cli_and_ui_single_fight_match(self):
        import contextlib
        import io

        from src.swtorsim.config_load import load_from_run_config
        from src.swtorsim.run_config import load_run_config
        from src.swtorsim.setup import prepare_simulation
        from src.swtorsim.web_gui import execute_simulation_from_payload

        cfg = load_run_config(str(ROOT / "data/run_config/Vengeance.json"), environment="pts")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            inputs = load_from_run_config(cfg)
            sim, _player, target = prepare_simulation(
                inputs.rotation_config,
                inputs.stats_config,
                inputs.loadout_blueprints,
                cfg.dummy_hp,
                inputs.debuff_module,
                verbose=False,
                seed=cfg.seed,
                gcd_stall=cfg.gcd_stall,
                incoming_attack_interval=cfg.incoming_attack_interval,
                incoming_avoid_chance=cfg.incoming_avoid_chance,
                incoming_shield_chance=cfg.incoming_shield_chance,
                target_start_hp_pct=cfg.target_start_hp_pct,
            )
            sim.run_timed(cfg.duration, target)
            payload = json.loads((ROOT / "data/run_config/Vengeance.json").read_text(encoding="utf-8"))
            payload["environment"] = "pts"
            payload["mode"] = "TEST"
            ui = execute_simulation_from_payload(payload)
        elapsed = max(0.0, sim.current_time - (sim.combat_start_time or 0.0))
        cli_dps = sim.tracker.total_damage / elapsed if elapsed else 0.0
        self.assertAlmostEqual(cli_dps, ui["dps"], places=1)


if __name__ == "__main__":
    unittest.main()
