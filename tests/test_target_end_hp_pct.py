"""Unit and integration tests for RunConfig.target_end_hp_pct (ending HP threshold)."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.swtorsim.engine import Simulation
from src.swtorsim.entities import Dummy, Player
from src.swtorsim.events import ApplyDamageLand
from src.swtorsim.run_config import RunConfig, load_run_config, validate_run_config
from src.swtorsim.setup import apply_target_end_hp, apply_target_start_hp
from src.swtorsim.web_gui import execute_simulation_from_payload


def _base_valid_config(**overrides) -> RunConfig:
    cfg = load_run_config(str(ROOT / "data/run_config/Vengeance.json"))
    for k, v in overrides.items():
        setattr(cfg, k, v)
    return cfg


class TestTargetEndHpConfig(unittest.TestCase):
    def test_default_is_zero_when_omitted(self):
        cfg = load_run_config(str(ROOT / "data/run_config/Vengeance.json"))
        self.assertEqual(cfg.target_end_hp_pct, 0.0)
        validate_run_config(cfg)

    def test_load_from_json_reads_target_end_hp_pct(self):
        raw = json.loads((ROOT / "data/run_config/Vengeance.json").read_text(encoding="utf-8"))
        raw["target_start_hp_pct"] = 70
        raw["target_end_hp_pct"] = 30
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "cfg.json"
            p.write_text(json.dumps(raw), encoding="utf-8")
            cfg = load_run_config(str(p))
        self.assertEqual(cfg.target_start_hp_pct, 70.0)
        self.assertEqual(cfg.target_end_hp_pct, 30.0)
        validate_run_config(cfg)

    def test_validation_accepts_valid_ranges(self):
        for start, end in [(100.0, 0.0), (100.0, 30.0), (70.0, 30.0), (30.0, 0.0), (50.0, 49.5)]:
            cfg = _base_valid_config(target_start_hp_pct=start, target_end_hp_pct=end)
            validate_run_config(cfg)

    def test_validation_rejects_out_of_range_and_inverted_thresholds(self):
        bad_cases = [
            (100.0, -1.0, "at least 0"),
            (100.0, 100.0, "less than 100"),
            (100.0, 120.0, "less than 100"),
            (100.0, True, "at least 0"),
            (100.0, False, "at least 0"),
            (30.0, 30.0, "less than target_start_hp_pct"),
            (30.0, 40.0, "less than target_start_hp_pct"),
        ]
        for start, end, expected_substr in bad_cases:
            cfg = _base_valid_config(target_start_hp_pct=start, target_end_hp_pct=end)
            with self.assertRaises(ValueError) as ctx:
                validate_run_config(cfg)
            self.assertIn(
                expected_substr,
                str(ctx.exception),
                f"Expected error containing {expected_substr!r} for ({start}, {end}), got {ctx.exception}",
            )


class TestTargetEndHpEngine(unittest.TestCase):
    def test_apply_target_end_hp_sets_expected_threshold(self):
        d = Dummy("Dummy", hp=10_000_000)
        self.assertEqual(d.end_hp, 0)
        apply_target_end_hp(d, 30.0)
        self.assertEqual(d.end_hp, 3_000_000)
        apply_target_end_hp(d, 0.0)
        self.assertEqual(d.end_hp, 0)

    def test_run_timed_stops_at_end_hp_without_death_triggers(self):
        sim = Simulation(verbose=False)
        caster = Player("Tester", abilities={}, passives={})
        target = Dummy("Dummy", hp=1000)
        apply_target_start_hp(target, 70.0)  # 700 HP
        apply_target_end_hp(target, 30.0)    # 300 HP

        death_events = []
        orig_dispatch = sim.triggers.dispatch
        def _spy_dispatch(trigger_name, *args, **kwargs):
            if trigger_name in ("on_pre_death", "on_death", "on_kill"):
                death_events.append(trigger_name)
            return orig_dispatch(trigger_name, *args, **kwargs)
        sim.triggers.dispatch = _spy_dispatch

        # Schedule 10 hits of 100 damage each at t=1..10s.
        # Hits at t=1,2,3,4 bring HP: 600, 500, 400, 300 -> must stop at t=4.
        for t in range(1, 11):
            sim.schedule_absolute(float(t), ApplyDamageLand(caster, target, 100, False, "Strike"))

        sim.run_timed(duration=100.0, target=target)
        self.assertEqual(target.hp, 300)
        self.assertEqual(sim.current_time, 4.0)
        self.assertEqual(sim.tracker.total_damage, 400)
        self.assertFalse(getattr(target, "is_dead", False))
        self.assertEqual(death_events, [])

    def test_run_until_stops_at_end_hp(self):
        sim = Simulation(verbose=False)
        caster = Player("Tester", abilities={}, passives={})
        target = Dummy("Dummy", hp=1000)
        apply_target_end_hp(target, 50.0)  # 500 HP

        for t in range(1, 11):
            sim.schedule_absolute(float(t), ApplyDamageLand(caster, target, 200, False, "Strike"))

        sim.run_until(100.0, target=target)
        # Hits at t=1 (800), t=2 (600), t=3 (400 <= 500) -> stops at t=3.
        self.assertEqual(target.hp, 400)
        self.assertEqual(sim.current_time, 3.0)

    def test_zero_end_hp_still_fires_death_triggers(self):
        sim = Simulation(verbose=False)
        caster = Player("Tester", abilities={}, passives={})
        target = Dummy("Dummy", hp=200)
        apply_target_end_hp(target, 0.0)

        death_events = []
        orig_dispatch = sim.triggers.dispatch
        def _spy_dispatch(trigger_name, *args, **kwargs):
            if trigger_name in ("on_pre_death", "on_death", "on_kill"):
                death_events.append(trigger_name)
            return orig_dispatch(trigger_name, *args, **kwargs)
        sim.triggers.dispatch = _spy_dispatch

        sim.schedule_absolute(1.0, ApplyDamageLand(caster, target, 200, False, "Execute"))
        sim.schedule_absolute(2.0, ApplyDamageLand(caster, target, 200, False, "Overflow"))

        sim.run_timed(duration=100.0, target=target)
        self.assertEqual(target.hp, 0)
        self.assertEqual(sim.current_time, 1.0)
        self.assertTrue(getattr(target, "is_dead", False))
        self.assertEqual(death_events, ["on_pre_death", "on_death", "on_kill"])


class TestTargetEndHpWebGui(unittest.TestCase):
    def test_web_gui_single_and_batch_respect_end_hp_threshold(self):
        payload = json.loads((ROOT / "data/run_config/Vengeance.json").read_text(encoding="utf-8"))
        payload["mode"] = "TEST"
        payload["dummy_hp"] = 500_000
        payload["target_start_hp_pct"] = 80
        payload["target_end_hp_pct"] = 50
        payload["duration"] = 120

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            res = execute_simulation_from_payload(payload)

        self.assertEqual(res["target_start_hp_pct"], 80.0)
        self.assertEqual(res["target_end_hp_pct"], 50.0)
        self.assertFalse(res["killed_target"])
        # Target started at 400,000 HP and stopped at/below 250,000 HP.
        self.assertLessEqual(res["target_remaining_hp"], 250_000)
        self.assertGreater(res["target_remaining_hp"], 0)
        self.assertGreaterEqual(res["total_damage"], 150_000)

        # BATCH mode propagates target_end_hp_pct and returns it in metadata.
        batch_payload = dict(payload)
        batch_payload["mode"] = "BATCH"
        batch_payload["iterations"] = 2
        with contextlib.redirect_stdout(buf):
            batch_res = execute_simulation_from_payload(batch_payload)
        self.assertEqual(batch_res["target_end_hp_pct"], 50.0)
        self.assertGreaterEqual(batch_res["total_damage"], 150_000)
        self.assertLess(batch_res["total_damage"], 300_000)

    def test_web_gui_rejects_end_ge_start(self):
        payload = json.loads((ROOT / "data/run_config/Vengeance.json").read_text(encoding="utf-8"))
        payload["mode"] = "TEST"
        payload["target_start_hp_pct"] = 30
        payload["target_end_hp_pct"] = 30
        with self.assertRaises(ValueError):
            execute_simulation_from_payload(payload)


class TestTargetEndHpTester(unittest.TestCase):
    def test_tester_single_and_worker_respect_end_hp_threshold(self):
        from src.swtorsim.config_load import load_from_run_config
        from src.swtorsim.tester import Tester

        cfg = _base_valid_config(
            dummy_hp=500_000,
            duration=120,
            target_start_hp_pct=80.0,
            target_end_hp_pct=50.0,
        )
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            inputs = load_from_run_config(cfg)
            tester = Tester(
                rotation_config=inputs.rotation_config,
                stats_config=inputs.stats_config,
                loadout_blueprints=inputs.loadout_blueprints,
                duration=cfg.duration,
                dummy_hp=cfg.dummy_hp,
                debuff_module=inputs.debuff_module,
                enable_stem_matching=cfg.enable_stem_matching,
                seed=cfg.seed,
                target_start_hp_pct=cfg.target_start_hp_pct,
                target_end_hp_pct=cfg.target_end_hp_pct,
            )
            sim, _player, target = tester.run_test(show_buffs=False)

        self.assertEqual(target.start_hp, 400_000)
        self.assertEqual(target.end_hp, 250_000)
        self.assertLessEqual(target.hp, 250_000)
        self.assertGreater(target.hp, 0)
        self.assertFalse(getattr(target, "is_dead", False))

        # Worker task uses engine_settings["target_end_hp_pct"] and produces matching DPS/elapsed.
        worker_res = Tester.execute_single_worker_task((
            0, cfg.duration, cfg.dummy_hp, inputs.rotation_config, inputs.stats_config,
            inputs.loadout_blueprints, inputs.debuff_module, cfg.enable_stem_matching,
            cfg.seed, tester.engine_settings,
        ))
        elapsed = max(0.0, sim.current_time - (sim.combat_start_time or 0.0))
        self.assertAlmostEqual(worker_res["elapsed"], elapsed, places=3)


if __name__ == "__main__":
    unittest.main()
