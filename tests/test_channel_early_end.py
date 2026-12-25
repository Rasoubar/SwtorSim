"""Early end of channels (run config ``enable_channel_early_end``, on by default) [log].

A press of another ability may end a channel one 0.1 s step early; recasting the channel itself always waits for its full
length. With the switch off every channel runs its full length (docs/engine_mechanics.md 6.6).
"""
import contextlib
import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.swtorsim import settings
from src.swtorsim.config_load import load_from_run_config
from src.swtorsim.debug.tracer import CombatTracer
from src.swtorsim.rotation import FixedAbilityStep, OptionalAbilityStep, PriorityBlockStep, Rotation
from src.swtorsim.run_config import load_run_config
from src.swtorsim.tester import Tester


class _Ability:
    triggers_gcd = True

    def __init__(self, name, log, ready=True):
        self.name, self.fqn, self.log, self.ready = name, f"abl.{name}", log, ready

    def can_cast(self, player, target, sim, allow_clip=False):
        return self.ready and (allow_clip or player.active_channel is None)

    def cast(self, player, target, sim, allow_clip=False):
        if not self.can_cast(player, target, sim, allow_clip=allow_clip):
            return False
        self.log.append(self.name)
        return True


class _Tracer:
    def __init__(self):
        self.records = []

    def record_rotation_evaluation(self, **record):
        self.records.append(record)


class SwitchTests(unittest.TestCase):
    """The settings plumbing: on unless a run config or worker snapshot turns it off."""

    def setUp(self):
        self.addCleanup(settings.apply_engine_settings, settings.snapshot_engine_settings())

    def test_on_by_default_in_run_configs(self):
        settings.set_channel_early_end(False)
        self.assertTrue(load_run_config("data/run_config/Madness.json").enable_channel_early_end)
        self.assertTrue(settings.is_channel_early_end_enabled())

    def test_workers_get_the_switch_and_old_snapshots_mean_on(self):
        settings.set_channel_early_end(False)
        snapshot = settings.snapshot_engine_settings()
        settings.set_channel_early_end(True)
        settings.apply_engine_settings(snapshot)
        self.assertFalse(settings.is_channel_early_end_enabled())
        del snapshot["enable_channel_early_end"]
        settings.apply_engine_settings(snapshot)
        self.assertTrue(settings.is_channel_early_end_enabled())


class StepTests(unittest.TestCase):
    """Each step type at the early-end moment of a running Torrent."""

    def setUp(self):
        self.addCleanup(settings.set_channel_early_end, settings.is_channel_early_end_enabled())
        settings.set_channel_early_end(True)
        self.log = []
        self.torrent, self.shock = _Ability("torrent", self.log), _Ability("shock", self.log)
        self.player = SimpleNamespace(
            ability_db={"torrent": self.torrent, "shock": self.shock}, next_gcd=0.0, active_cast=None,
            active_channel=SimpleNamespace(ability=self.torrent), resource=None, pre_combat=None,
        )
        self.sim = SimpleNamespace(current_time=1.5, tracer=None)
        for name, value in (("early_end_reached", True), ("early_end_wake", 1.5)):
            patcher = patch(f"src.swtorsim.rotation.{name}", return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def evaluate(self, step):
        return step.evaluate(self.player, None, self.sim)

    def test_a_fixed_recast_waits_and_another_ability_does_not(self):
        self.assertFalse(self.evaluate(FixedAbilityStep("torrent")))
        self.assertEqual(self.log, [])
        self.assertTrue(self.evaluate(FixedAbilityStep("shock")))
        self.assertEqual(self.log, ["shock"])

    def test_an_optional_recast_waits_instead_of_being_skipped(self):
        step = OptionalAbilityStep("torrent")
        self.assertFalse(self.evaluate(step))
        self.assertFalse(step.skipped)

    def test_a_lower_priority_option_does_not_take_the_press(self):
        pool = [{"ability_id": "torrent"}, {"ability_id": "shock"}]
        for tracer in (None, _Tracer()):
            for optional in (False, True):
                with self.subTest(traced=tracer is not None, optional=optional):
                    self.sim.tracer = tracer
                    self.assertFalse(self.evaluate(PriorityBlockStep("block", pool, optional=optional)))
                    self.assertEqual(self.log, [])

    def test_a_recast_that_cannot_be_cast_does_not_hold_the_block(self):
        self.torrent.ready = False
        self.assertTrue(self.evaluate(PriorityBlockStep("block", [{"ability_id": "torrent"}, {"ability_id": "shock"}])))
        self.assertEqual(self.log, ["shock"])

    def test_a_clip_policy_still_clips_the_same_channel(self):
        with patch("src.swtorsim.rotation.clip_allowed", return_value=True):
            self.assertTrue(self.evaluate(FixedAbilityStep("torrent", clip={})))
        self.assertEqual(self.log, ["torrent"])

    def test_only_another_ability_wakes_the_rotation_early(self):
        self.sim.current_time = 1.4
        for name, wake in (("torrent", None), ("shock", 1.5)):
            with self.subTest(name=name):
                rotation = Rotation("r", [{"type": "fixed", "ability_id": name}])
                self.assertEqual(rotation.next_clip_wake(self.player, self.sim), wake)


class MadnessTests(unittest.TestCase):
    """The saved Madness rotation, which chains Maddening Torrent under Polarity Shift (a 1.576 s channel)."""

    def setUp(self):
        self.addCleanup(settings.apply_engine_settings, settings.snapshot_engine_settings())

    def gaps(self, enabled):
        config = load_run_config("data/run_config/Madness.json")
        settings.set_channel_early_end(enabled)
        inputs = load_from_run_config(config)
        casts = []

        class Tracer(CombatTracer):
            def record_cast_start(self, **kw):
                casts.append((kw["timestamp"], kw["ability_name"]))
                return super().record_cast_start(**kw)

        with contextlib.redirect_stdout(io.StringIO()):
            Tester(
                rotation_config=inputs.rotation_config, stats_config=inputs.stats_config,
                loadout_blueprints=inputs.loadout_blueprints, duration=14, dummy_hp=config.dummy_hp,
                debuff_module=inputs.debuff_module, gcd_stall=0.0,
            ).run_test(show_buffs=False, tracer=Tracer(), config=config)
        pairs = list(zip(casts, casts[1:]))
        torrent = "Maddening Torrent"
        same = {round(b[0] - a[0], 3) for a, b in pairs if a[1] == b[1] == torrent}
        other = {round(b[0] - a[0], 3) for a, b in pairs if a[1] == torrent and b[1] == "Affliction"}
        return same, other

    def test_only_another_ability_ends_torrent_early_and_only_with_the_switch_on(self):
        self.assertEqual(self.gaps(True), ({1.6}, {1.5}))
        self.assertEqual(self.gaps(False), ({1.6}, {1.6}))


if __name__ == "__main__":
    unittest.main()
