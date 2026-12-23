"""Cast / channel clipping: a step's optional ``clip`` policy lets it interrupt the cast or channel in flight.

Covers ``rotation.parse_clip_policy`` / ``clip_allowed`` / ``clip_wake_time``, the exact-moment wake in
``events.PlayerReady``, the interrupt in ``Ability.cast(allow_clip=True)`` and ``rotation_builder.normalize_clip``.
Integration runs use Hatred's Seethe (15s channel) and Whirlwind (2s cast, 60s cooldown).
"""

import os
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]

from src.swtorsim.config_load import load_from_run_config
from src.swtorsim.rotation import clip_allowed, clip_wake_time, parse_clip_policy
from src.swtorsim.rotation_builder import normalize_rotation_steps, normalize_weave_steps
from src.swtorsim.run_config import load_run_config
from src.swtorsim.setup import prepare_simulation

# Pinned preset with Whirlwind picked in the skill tree (level 68, choice 2); it is no longer a baseline ability.
RUN_CONFIG_PATH = ROOT / "tests" / "fixtures" / "run_config" / "Hatred_Whirlwind.json"


class ClipPolicyUnitTests(unittest.TestCase):
    def test_absent_or_invalid_policy_disables_clipping(self):
        self.assertIsNone(parse_clip_policy(None))
        self.assertIsNone(parse_clip_policy(True))

    def test_empty_policy_enables_clipping_with_zero_thresholds(self):
        self.assertEqual(
            parse_clip_policy({}), {"channel_min_ticks": 0, "channel_min_seconds": 0.0, "rules": {}}
        )

    def test_channel_window_opens_after_the_requested_ticks(self):
        channel = SimpleNamespace(total_ticks=5, current_tick=1, tick_interval=0.5, started_at=10.0, ends_at=12.5)
        player = SimpleNamespace(active_channel=channel, active_cast=None)
        sim = SimpleNamespace(current_time=10.5)
        policy = parse_clip_policy({"channel_min_ticks": 3})
        self.assertFalse(clip_allowed(policy, player, None, sim))
        self.assertAlmostEqual(clip_wake_time(policy, player, sim), 11.5)
        channel.current_tick = 3
        self.assertTrue(clip_allowed(policy, player, None, sim))
        self.assertIsNone(clip_wake_time(policy, player, sim))

    def test_channel_threshold_above_total_ticks_is_capped(self):
        channel = SimpleNamespace(total_ticks=3, current_tick=3, tick_interval=1.0, started_at=0.0, ends_at=3.0)
        player = SimpleNamespace(active_channel=channel, active_cast=None)
        self.assertTrue(clip_allowed(parse_clip_policy({"channel_min_ticks": 9}), player, None, SimpleNamespace(current_time=3.0)))

    def test_channel_window_opens_after_the_requested_seconds(self):
        channel = SimpleNamespace(total_ticks=5, current_tick=0, tick_interval=0.5, started_at=4.0, ends_at=6.5)
        player = SimpleNamespace(active_channel=channel, active_cast=None)
        policy = parse_clip_policy({"channel_min_seconds": 1.25})
        self.assertFalse(clip_allowed(policy, player, None, SimpleNamespace(current_time=5.0)))
        self.assertAlmostEqual(clip_wake_time(policy, player, SimpleNamespace(current_time=5.0)), 5.25)
        self.assertTrue(clip_allowed(policy, player, None, SimpleNamespace(current_time=5.25)))
        self.assertIsNone(clip_wake_time(policy, player, SimpleNamespace(current_time=5.25)))

    def test_channel_seconds_at_or_beyond_end_never_clips(self):
        channel = SimpleNamespace(total_ticks=4, current_tick=2, tick_interval=0.5, started_at=0.0, ends_at=2.0)
        player = SimpleNamespace(active_channel=channel, active_cast=None)
        policy = parse_clip_policy({"channel_min_seconds": 2.0})
        self.assertFalse(clip_allowed(policy, player, None, SimpleNamespace(current_time=1.99)))
        self.assertIsNone(clip_wake_time(policy, player, SimpleNamespace(current_time=1.99)))

    def test_channel_ticks_and_seconds_both_must_pass(self):
        channel = SimpleNamespace(total_ticks=6, current_tick=1, tick_interval=0.5, started_at=10.0, ends_at=13.0)
        player = SimpleNamespace(active_channel=channel, active_cast=None)
        # Tick 2 lands at 11.0; 1.75s opens at 11.75 -> wakes at 11.75.
        policy = parse_clip_policy({"channel_min_ticks": 2, "channel_min_seconds": 1.75})
        self.assertFalse(clip_allowed(policy, player, None, SimpleNamespace(current_time=10.5)))
        self.assertAlmostEqual(clip_wake_time(policy, player, SimpleNamespace(current_time=10.5)), 11.75)
        channel.current_tick = 2
        self.assertFalse(clip_allowed(policy, player, None, SimpleNamespace(current_time=11.0)))
        self.assertTrue(clip_allowed(policy, player, None, SimpleNamespace(current_time=11.75)))

    def test_timed_cast_is_never_clipped_by_policy(self):
        player = SimpleNamespace(
            active_channel=None, active_cast=object(), active_cast_started_at=0.0, active_cast_duration=2.0
        )
        policy = parse_clip_policy({})
        self.assertFalse(clip_allowed(policy, player, None, SimpleNamespace(current_time=1.0)))
        self.assertIsNone(clip_wake_time(policy, player, SimpleNamespace(current_time=1.0)))

    def test_idle_player_has_no_window(self):
        player = SimpleNamespace(active_channel=None, active_cast=None)
        self.assertFalse(clip_allowed(parse_clip_policy({}), player, None, SimpleNamespace(current_time=0.0)))

    def test_builder_normalizers_keep_the_clip_field(self):
        clip = {"channel_min_ticks": 2, "channel_min_seconds": 1.25, "rules": {"is_casting": True}}
        steps, _ = normalize_rotation_steps(
            [
                {"type": "fixed", "ability_id": "a", "clip": clip},
                {"type": "optional", "ability_id": "b", "rules": {}, "clip": {}},
                {"type": "priority_block", "name": "p", "pool": [{"ability_id": "c", "rules": {}, "clip": clip}]},
                {"type": "fixed", "ability_id": "d"},
            ]
        )
        self.assertEqual(steps[0]["clip"], clip)
        self.assertEqual(steps[1]["clip"], {})
        self.assertEqual(steps[2]["pool"][0]["clip"], clip)
        self.assertNotIn("clip", steps[3])
        weave = normalize_weave_steps([{"ability_id": "w", "rules": {}, "clip": clip}])
        self.assertEqual(weave[0]["clip"], clip)


class ClipWebGuiTestRunTests(unittest.TestCase):
    """The simulator's TEST run wraps every ``Ability.cast`` to log casts; the wrapper must pass ``allow_clip`` on.

    Before the fix ``web_gui._run_single_test_detailed``'s wrapper took only ``(caster, tgt, s)``, so the first clipping
    step raised ``TypeError: _wrapped_cast() got an unexpected keyword argument 'allow_clip'``.
    """

    @classmethod
    def setUpClass(cls):
        import contextlib
        import io

        from src.swtorsim import settings
        from src.swtorsim.web_gui import _run_single_test_detailed

        prev = os.getcwd()
        saved_settings = settings.snapshot_engine_settings()
        os.chdir(ROOT)
        try:
            cfg = load_run_config(str(RUN_CONFIG_PATH))
            cfg.duration = 20
            inputs = load_from_run_config(cfg)
            rotation = {
                "sequence": [
                    {"type": "fixed", "ability_id": "seethe"},
                    {"type": "fixed", "ability_id": "whirlwind", "clip": {"channel_min_ticks": 4}},
                ]
            }
            with contextlib.redirect_stdout(io.StringIO()):
                cls.result = _run_single_test_detailed(
                    cfg,
                    {
                        "rotation_config": rotation,
                        "stats_config": inputs.stats_config,
                        "loadout_blueprints": inputs.loadout_blueprints,
                        "debuff_module": inputs.debuff_module,
                    },
                )
        finally:
            settings.apply_engine_settings(saved_settings)
            os.chdir(prev)

    def test_clipping_step_is_cast_and_logged(self):
        casts = [ev["ability"] for ev in self.result["combat_log"] if ev["category"] == "cast"]
        self.assertIn("Seethe", casts)
        self.assertIn("Whirlwind", casts)
        self.assertLess(casts.index("Seethe"), casts.index("Whirlwind"))

    def test_cast_timeline_marks_the_channel_as_clipped(self):
        seethe = next(c for c in self.result["cast_timeline"]["casts"] if c["ability"] == "Seethe")
        self.assertTrue(seethe["clipped"])
        self.assertEqual(seethe["ticks"], 4)


class ClipIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._previous_cwd = Path.cwd()
        os.chdir(ROOT)
        cls.runs = {}
        for name in ("Hatred", "Lethality"):
            path = RUN_CONFIG_PATH if name == "Hatred" else ROOT / "data" / "run_config" / f"{name}.json"
            config = load_run_config(str(path))
            cls.runs[name] = (config, load_from_run_config(config))

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls._previous_cwd)

    def _run(self, sequence, until=40.0, spec="Hatred", timed_cast="whirlwind"):
        config, inputs = self.runs[spec]
        sim, player, target = prepare_simulation(
            {"sequence": sequence},
            inputs.stats_config,
            inputs.loadout_blueprints,
            config.dummy_hp,
            inputs.debuff_module,
            verbose=False,
            seed=7,
        )
        casts = []  # (time, ability name, channel/cast state at that moment)
        finished = []
        for ability in player.ability_db.values():
            original = ability.cast

            def wrapper(caster, tgt, s, allow_clip=False, _o=original, _a=ability):
                busy = (
                    getattr(caster, "active_channel", None) is not None
                    or getattr(caster, "active_cast", None) is not None
                )
                snapshot = None
                if getattr(caster, "active_channel", None) is not None:
                    snapshot = ("channel", caster.active_channel.current_tick, caster.active_channel.total_ticks,
                                caster.active_channel.started_at, caster.active_channel.tick_interval)
                elif getattr(caster, "active_cast", None) is not None:
                    snapshot = ("cast", caster.active_cast_started_at, caster.active_cast_duration)
                ok = _o(caster, tgt, s, allow_clip=allow_clip)
                if ok:
                    casts.append((s.current_time, _a.name, snapshot if busy else None))
                return ok

            ability.cast = wrapper
        timed = player.ability_db[timed_cast]
        if getattr(timed.blueprint, "conditions", None):
            timed.blueprint.conditions = {}  # Kolto Infusion needs a Finishing Move / Quickening buff; irrelevant here
        effect_runs = []
        original_exec = timed.execute_effect
        timed.execute_effect = lambda *a, **k: (effect_runs.append(a[0]), original_exec(*a, **k))[1]
        sim.run_until(until, target)
        return sim, player, casts, effect_runs

    @staticmethod
    def _times(casts, name):
        return [t for t, n, _ in casts if n == name]

    def test_without_a_clip_policy_the_channel_runs_to_the_end(self):
        _, _, casts, _ = self._run(
            [{"type": "fixed", "ability_id": "seethe"}, {"type": "fixed", "ability_id": "whirlwind"}]
        )
        seethe_start = self._times(casts, "Seethe")[0]
        whirlwind_start = self._times(casts, "Whirlwind")[0]
        self.assertGreater(whirlwind_start, seethe_start + 5.0)

    def test_channel_is_clipped_exactly_after_the_requested_tick(self):
        _, _, casts, _ = self._run(
            [
                {"type": "fixed", "ability_id": "seethe"},
                {"type": "fixed", "ability_id": "whirlwind", "clip": {"channel_min_ticks": 4}},
            ]
        )
        whirlwind_time, _, snapshot = next(c for c in casts if c[1] == "Whirlwind")
        kind, ticks_done, total_ticks, started_at, interval = snapshot
        self.assertEqual(kind, "channel")
        self.assertEqual(ticks_done, 4)  # ticks that ran stay
        self.assertLess(ticks_done, total_ticks)  # ticks that had not run do not
        self.assertAlmostEqual(whirlwind_time, started_at + 4 * interval, places=6)

    def _run_cast(self, clip, until=4.0):
        """Kolto Infusion (timed cast), then Shield Probe (off-GCD) with the given clip policy."""
        return self._run(
            [
                {"type": "fixed", "ability_id": "kolto_infusion"},
                {"type": "fixed", "ability_id": "shield_probe", "clip": clip},
            ],
            until=until,
            spec="Lethality",
            timed_cast="kolto_infusion",
        )

    def test_channel_is_clipped_exactly_after_the_requested_seconds(self):
        _, _, casts, _ = self._run(
            [
                {"type": "fixed", "ability_id": "seethe"},
                {"type": "fixed", "ability_id": "whirlwind", "clip": {"channel_min_seconds": 2.5}},
            ]
        )
        whirlwind_time, _, snapshot = next(c for c in casts if c[1] == "Whirlwind")
        kind, ticks_done, total_ticks, started_at, _ = snapshot
        self.assertEqual(kind, "channel")
        self.assertLess(ticks_done, total_ticks)
        self.assertAlmostEqual(whirlwind_time, started_at + 2.5, places=6)

    def test_channel_seconds_beyond_end_lets_channel_finish(self):
        _, _, casts, _ = self._run(
            [
                {"type": "fixed", "ability_id": "seethe"},
                {"type": "fixed", "ability_id": "recklessness", "clip": {"channel_min_seconds": 99.0}},
            ]
        )
        reck_time, _, snapshot = next(c for c in casts if c[1] == "Recklessness")
        self.assertIsNone(snapshot)  # Seethe ran to completion before Recklessness started
        self.assertGreater(reck_time, self._times(casts, "Seethe")[0] + 10.0)

    def test_clip_does_not_touch_the_gcd(self):
        _, player, casts, _ = self._run(
            [
                {"type": "fixed", "ability_id": "seethe"},
                {"type": "fixed", "ability_id": "recklessness", "clip": {"channel_min_seconds": 0.5}},
            ],
            until=1.0,
        )
        gcd = player.calculate_gcd(
            player.ability_db["seethe"].base_gcd, ability=player.ability_db["seethe"]
        )
        seethe_start = self._times(casts, "Seethe")[0]
        reck_time, _, snapshot = next(c for c in casts if c[1] == "Recklessness")
        self.assertIsNotNone(snapshot)
        self.assertAlmostEqual(reck_time, seethe_start + 0.5, places=6)
        # Recklessness is off-GCD: after the clip the GCD still ends where Seethe put it.
        self.assertAlmostEqual(player.next_gcd, seethe_start + gcd, places=4)

    def test_clip_never_cancels_a_timed_cast(self):
        _, _, casts, effect_runs = self._run_cast({}, until=3.0)
        kolto_start = self._times(casts, "Kolto Infusion")[0]
        probe_time, _, snapshot = next(c for c in casts if c[1] == "Shield Probe")
        self.assertIsNone(snapshot)  # nothing in flight any more: the timed cast completed first
        self.assertGreater(probe_time, kolto_start + 1.0)
        self.assertTrue(effect_runs)  # the cast landed

    def test_on_gcd_clipper_still_waits_for_the_gcd(self):
        _, player, casts, _ = self._run(
            [
                {"type": "fixed", "ability_id": "seethe"},
                {"type": "fixed", "ability_id": "whirlwind", "clip": {"channel_min_seconds": 0.5}},
            ]
        )
        seethe_start = self._times(casts, "Seethe")[0]
        gcd = player.calculate_gcd(
            player.ability_db["seethe"].base_gcd, ability=player.ability_db["seethe"]
        )
        whirlwind_time, _, snapshot = next(c for c in casts if c[1] == "Whirlwind")
        self.assertIsNotNone(snapshot)
        self.assertAlmostEqual(whirlwind_time, seethe_start + gcd, places=4)

    def test_off_grid_seconds_clips_at_exact_requested_time(self):
        _, _, casts, _ = self._run(
            [
                {"type": "fixed", "ability_id": "seethe"},
                {"type": "fixed", "ability_id": "recklessness", "clip": {"channel_min_seconds": 1.25}},
            ],
            until=3.0,
        )
        reck_time, _, snapshot = next(c for c in casts if c[1] == "Recklessness")
        kind, ticks_done, total_ticks, started_at, _ = snapshot
        self.assertEqual(kind, "channel")
        self.assertLess(ticks_done, total_ticks)
        self.assertAlmostEqual(reck_time, started_at + 1.25, places=6)

    def test_combined_tick_and_seconds_gates_wait_for_the_later_one(self):
        _, _, casts, _ = self._run(
            [
                {"type": "fixed", "ability_id": "seethe"},
                {
                    "type": "fixed",
                    "ability_id": "whirlwind",
                    "clip": {"channel_min_ticks": 2, "channel_min_seconds": 2.75},
                },
            ]
        )
        whirlwind_time, _, snapshot = next(c for c in casts if c[1] == "Whirlwind")
        kind, ticks_done, total_ticks, started_at, _ = snapshot
        self.assertEqual(kind, "channel")
        self.assertEqual(ticks_done, 2)
        self.assertLess(ticks_done, total_ticks)
        self.assertAlmostEqual(whirlwind_time, started_at + 2.75, places=6)


class ClipBuilderUiContractTests(unittest.TestCase):
    def test_builder_ui_wires_channel_min_seconds_without_cast_percent(self):
        html = (ROOT / "tools" / "rotation_builder_ui.html").read_text(encoding="utf-8")
        self.assertIn('key: "channel_min_seconds"', html)
        self.assertIn('label: "after time"', html)
        self.assertIn('clip.channel_min_seconds, "any"', html)
        self.assertIn("after ${escapeHtml(clip.channel_min_seconds)}s", html)
        self.assertNotIn("cast_min_progress", html)


if __name__ == "__main__":
    unittest.main()
