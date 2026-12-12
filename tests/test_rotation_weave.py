"""Tests for the loop-only "always weave" list of a rotation (engine, builder backend, cast timeline)."""

import os
import unittest
from pathlib import Path

from src.swtorsim.rotation_builder import (
    build_rotation_file_data,
    normalize_rotation_steps,
    normalize_weave_steps,
    run_dry_run_preview,
)
from src.swtorsim.config_load import load_from_run_config
from src.swtorsim.rotation import OptionalAbilityStep, Rotation
from src.swtorsim.run_config import load_run_config
from src.swtorsim.setup import prepare_simulation

ROOT = Path(__file__).resolve().parents[1]
RUN_CONFIG_PATH = ROOT / "data" / "run_config" / "Hatred.json"
SEQUENCE = [
    {"type": "fixed", "ability_id": "opener_a"},
    {"type": "loop_anchor"},
    {"type": "fixed", "ability_id": "loop_a"},
    {"type": "fixed", "ability_id": "loop_b"},
]
WEAVE = [{"ability_id": "weave_x", "rules": {}}]


class _Sim:
    current_time = 0.0
    tracer = None


class _Ability:
    """Instant ability stub: castable when `ready`, records every cast."""

    def __init__(self, name, log, triggers_gcd=True):
        self.name = name
        self.log = log
        self.triggers_gcd = triggers_gcd
        self.ready = True

    def can_cast(self, player, target, sim):
        return self.ready

    def cast(self, player, target, sim):
        self.log.append(self.name)
        return True


class _Player:
    next_gcd = 0.0
    active_channel = None
    active_cast = None

    def __init__(self, log):
        self.ability_db = {
            "opener_a": _Ability("opener_a", log),
            "loop_a": _Ability("loop_a", log),
            "loop_b": _Ability("loop_b", log),
            "weave_x": _Ability("weave_x", log, triggers_gcd=False),
        }


def _run(rotation, player, evaluations):
    sim = _Sim()
    for _ in range(evaluations):
        rotation.evaluate(player, None, sim)


class RotationWeaveEngineTests(unittest.TestCase):
    def test_bare_list_and_dict_without_weave_have_no_weave(self):
        self.assertEqual(Rotation("r", SEQUENCE).weave, [])
        self.assertEqual(Rotation("r", {"sequence": SEQUENCE}).weave, [])

    def test_weave_is_loop_only_and_fires_before_every_loop_step(self):
        log = []
        rot = Rotation("r", {"sequence": SEQUENCE, "weave": WEAVE})
        self.assertEqual(len(rot.sequence), 3)  # weave entries never enter the sequence
        self.assertIsInstance(rot.weave[0], OptionalAbilityStep)
        _run(rot, _Player(log), 9)
        self.assertEqual(
            log,
            ["opener_a", "weave_x", "loop_a", "weave_x", "loop_b", "weave_x", "loop_a", "weave_x", "loop_b"],
        )

    def test_matches_hand_placed_optional_steps(self):
        hand = [
            {"type": "fixed", "ability_id": "opener_a"},
            {"type": "loop_anchor"},
            {"type": "optional", "ability_id": "weave_x", "rules": {}},
            {"type": "fixed", "ability_id": "loop_a"},
            {"type": "optional", "ability_id": "weave_x", "rules": {}},
            {"type": "fixed", "ability_id": "loop_b"},
        ]
        log_hand, log_weave = [], []
        _run(Rotation("hand", hand), _Player(log_hand), 13)
        _run(Rotation("weave", {"sequence": SEQUENCE, "weave": WEAVE}), _Player(log_weave), 13)
        self.assertEqual(log_weave, log_hand)

    def test_unready_weave_is_skipped_without_blocking(self):
        log = []
        player = _Player(log)
        player.ability_db["weave_x"].ready = False
        _run(Rotation("r", {"sequence": SEQUENCE, "weave": WEAVE}), player, 7)
        self.assertEqual(log, ["opener_a", "loop_a", "loop_b", "loop_a"])

    def test_lead_time_applies_to_pending_weave_only_in_loop(self):
        player = _Player([])
        rot = Rotation("r", {"sequence": SEQUENCE, "weave": [{"ability_id": "weave_x", "rules": {}, "lead_time": 0.2}]})
        self.assertEqual(rot.get_next_lead_time(player), 0.0)  # opener step, on GCD
        rot.evaluate(player, None, _Sim())
        self.assertAlmostEqual(rot.get_next_lead_time(player), 0.2)  # off-GCD weave entry is next
        rot.evaluate(player, None, _Sim())
        self.assertEqual(rot.get_next_lead_time(player), 0.0)  # loop_a, on GCD


class _ClipAbility(_Ability):
    """Stub that accepts the ``allow_clip`` keyword the rotation passes while a channel is in flight."""

    def can_cast(self, player, target, sim, allow_clip=False):
        return self.ready and (allow_clip or player.active_channel is None)

    def cast(self, player, target, sim, allow_clip=False):
        self.log.append(self.name + ("+clip" if allow_clip else ""))
        return True


class _Channel:
    started_at = 0.0
    ends_at = 3.0
    total_ticks = 3
    current_tick = 0
    tick_interval = 1.0
    on_frames = False


class RotationWeaveClipTests(unittest.TestCase):
    """A step with an open clip window skips the weave wait instead of being held until the channel ends."""

    def _rotation(self, clip):
        loop_step = {"type": "fixed", "ability_id": "loop_a"}
        if clip is not None:
            loop_step["clip"] = clip
        seq = [{"type": "loop_anchor"}, loop_step]
        return Rotation("r", {"sequence": seq, "weave": WEAVE})

    def _player(self, log):
        player = _Player(log)
        player.ability_db["loop_a"] = _ClipAbility("loop_a", log)
        player.ability_db["weave_x"] = _ClipAbility("weave_x", log, triggers_gcd=False)
        player.active_channel = _Channel()
        return player

    def test_clip_step_skips_the_weave_wait_during_a_channel(self):
        log = []
        _run(self._rotation({}), self._player(log), 1)
        self.assertEqual(log, ["loop_a+clip"])

    def test_clip_window_still_gates_the_skip(self):
        log = []
        _run(self._rotation({"channel_min_ticks": 2}), self._player(log), 1)
        self.assertEqual(log, [])  # window closed: the weave still holds the rotation

    def test_step_without_clip_policy_still_waits_for_the_weave(self):
        log = []
        _run(self._rotation(None), self._player(log), 1)
        self.assertEqual(log, [])


class RotationWeaveLeadTimeTests(unittest.TestCase):
    """Tests that each weave entry and loop off-GCD sequence step honors its own lead_time."""

    def _run_timeline(self, config, abilities, duration=3.0, extra_events=None):
        from src.swtorsim.cast_timeline import CastTimelineRecorder
        from src.swtorsim.engine import Simulation
        from src.swtorsim.entities import Dummy, Player
        from src.swtorsim.events import PlayerReady

        sim = Simulation(verbose=False, seed=1)
        player = Player("Tester")
        target = Dummy("Dummy", 100000)
        player.current_target = target
        cast_log = []

        class _TimedAbility:
            def __init__(self, name, triggers_gcd=True, gcd=1.4, cooldown=0.0):
                self.name = name
                self.fqn = f"abl.test.{name}"
                self.triggers_gcd = triggers_gcd
                self.gcd = gcd
                self.cooldown = cooldown
                self.activation = {"type": "instant", "duration": 0.0}
                self.blueprint = None

            def can_cast(self, p, t, s):
                if self.triggers_gcd and s.current_time < p.next_gcd - 1e-6:
                    return False
                if p.cooldowns.get(self.name, 0.0) > s.current_time + 1e-6:
                    return False
                return True

            def cast(self, p, t, s):
                if not self.can_cast(p, t, s):
                    return False
                if self.triggers_gcd:
                    p.next_gcd = round(s.current_time + self.gcd, 4)
                if self.cooldown > 0.0:
                    p.cooldowns[self.name] = round(s.current_time + self.cooldown, 4)
                cast_log.append((self.name, round(s.current_time, 4)))
                return True

        for aid, kw in abilities.items():
            player.ability_db[aid] = _TimedAbility(aid, **kw)

        player.rotation = Rotation("test", config)
        rec = CastTimelineRecorder(player)
        rec.install()
        if extra_events:
            for at, ev in extra_events(player, target):
                sim.schedule_absolute(at, ev)
        sim.schedule_absolute(0.0, PlayerReady(player, target))
        sim.run_timed(duration)
        return cast_log, rec.finalize(sim.time_origin())

    def test_later_weave_entry_honors_larger_lead_time_when_earlier_entry_fails_rules(self):
        """weave[0] (0.1s, false rule) must not block weave[1] (0.8s, true rule) from firing at -0.8s."""
        config = {
            "weave": [
                {"ability_id": "off_a", "rules": {"caster_has_buff": "Never"}, "lead_time": 0.1},
                {"ability_id": "off_b", "rules": {}, "lead_time": 0.8},
            ],
            "sequence": [
                {"type": "fixed", "ability_id": "opener"},
                {"type": "loop_anchor"},
                {"type": "fixed", "ability_id": "filler"},
            ],
        }
        abilities = {
            "opener": {"triggers_gcd": True, "gcd": 1.4},
            "filler": {"triggers_gcd": True, "gcd": 1.4},
            "off_a": {"triggers_gcd": False, "cooldown": 10.0},
            "off_b": {"triggers_gcd": False, "cooldown": 10.0},
        }
        casts, rows = self._run_timeline(config, abilities, duration=2.0)
        # opener at 0.0 -> next_gcd=1.4 -> off_b fires at 1.4 - 0.8 = 0.6 -> filler at 1.4
        self.assertEqual(casts[:3], [("opener", 0.0), ("off_b", 0.6), ("filler", 1.4)])
        off_b_row = next(r for r in rows if r["ability"] == "off_b")
        self.assertEqual(off_b_row["phase"], "weave")

    def test_smaller_lead_weave_entry_does_not_fire_at_larger_lead_wake(self):
        """When weave[1] (0.8s) fails rules, weave[0] (0.1s) must wait for its own -0.1s window."""
        config = {
            "weave": [
                {"ability_id": "off_a", "rules": {}, "lead_time": 0.1},
                {"ability_id": "off_b", "rules": {"caster_has_buff": "Never"}, "lead_time": 0.8},
            ],
            "sequence": [
                {"type": "fixed", "ability_id": "opener"},
                {"type": "loop_anchor"},
                {"type": "fixed", "ability_id": "filler"},
            ],
        }
        abilities = {
            "opener": {"triggers_gcd": True, "gcd": 1.4},
            "filler": {"triggers_gcd": True, "gcd": 1.4},
            "off_a": {"triggers_gcd": False, "cooldown": 10.0},
            "off_b": {"triggers_gcd": False, "cooldown": 10.0},
        }
        casts, _ = self._run_timeline(config, abilities, duration=2.0)
        self.assertEqual(casts[:3], [("opener", 0.0), ("off_a", 1.3), ("filler", 1.4)])

    def test_uncast_weave_does_not_block_loop_optional_sequence_lead_time(self):
        """Uncast weave entries must not rob a loop optional off-GCD step of its lead_time or mistag its phase."""
        config = {
            "weave": [
                {"ability_id": "off_a", "rules": {"caster_has_buff": "Never"}, "lead_time": 0.1},
                {"ability_id": "off_b", "rules": {"caster_has_buff": "Never"}, "lead_time": 0.8},
            ],
            "sequence": [
                {"type": "fixed", "ability_id": "opener"},
                {"type": "loop_anchor"},
                {"type": "optional", "ability_id": "seq_off", "rules": {}, "lead_time": 0.5},
                {"type": "fixed", "ability_id": "filler"},
            ],
        }
        abilities = {
            "opener": {"triggers_gcd": True, "gcd": 1.4},
            "filler": {"triggers_gcd": True, "gcd": 1.4},
            "off_a": {"triggers_gcd": False, "cooldown": 10.0},
            "off_b": {"triggers_gcd": False, "cooldown": 10.0},
            "seq_off": {"triggers_gcd": False, "cooldown": 10.0},
        }
        casts, rows = self._run_timeline(config, abilities, duration=2.0)
        # opener at 0.0 -> next_gcd=1.4 -> seq_off fires at 1.4 - 0.5 = 0.9 -> filler at 1.4
        self.assertEqual(casts[:3], [("opener", 0.0), ("seq_off", 0.9), ("filler", 1.4)])
        seq_row = next(r for r in rows if r["ability"] == "seq_off")
        self.assertEqual(seq_row["phase"], "rotation")

    def test_same_lead_weave_entries_skip_failed_and_fire_second_early(self):
        """Two weave entries sharing lead_time=0.2: if the first fails rules, the second still fires at -0.2s."""
        config = {
            "weave": [
                {"ability_id": "off_a", "rules": {"caster_has_buff": "Never"}, "lead_time": 0.2},
                {"ability_id": "off_b", "rules": {}, "lead_time": 0.2},
            ],
            "sequence": [
                {"type": "fixed", "ability_id": "opener"},
                {"type": "loop_anchor"},
                {"type": "fixed", "ability_id": "filler"},
            ],
        }
        abilities = {
            "opener": {"triggers_gcd": True, "gcd": 1.4},
            "filler": {"triggers_gcd": True, "gcd": 1.4},
            "off_a": {"triggers_gcd": False, "cooldown": 10.0},
            "off_b": {"triggers_gcd": False, "cooldown": 10.0},
        }
        casts, _ = self._run_timeline(config, abilities, duration=2.0)
        self.assertEqual(casts[:3], [("opener", 0.0), ("off_b", 1.2), ("filler", 1.4)])

    def test_weave_rule_becoming_true_mid_gcd_still_fires_at_its_lead_time(self):
        """A weave entry whose rule turns true mid-GCD (before its lead wake) still fires at its lead_time."""
        from types import SimpleNamespace
        from src.swtorsim.events import Event

        class _GrantBuff(Event):
            def __init__(self, p):
                super().__init__("GrantBuff")
                self.p = p

            def resolve(self, sim):
                self.p.effects["Ready"] = SimpleNamespace(name="Ready", stacks=1, expires_at=None, is_expired=False)

        config = {
            "weave": [
                {"ability_id": "off_a", "rules": {"caster_has_buff": "Ready"}, "lead_time": 0.2},
                {"ability_id": "off_b", "rules": {"caster_has_buff": "Never"}, "lead_time": 0.8},
            ],
            "sequence": [
                {"type": "fixed", "ability_id": "opener"},
                {"type": "loop_anchor"},
                {"type": "fixed", "ability_id": "filler"},
            ],
        }
        abilities = {
            "opener": {"triggers_gcd": True, "gcd": 1.4},
            "filler": {"triggers_gcd": True, "gcd": 1.4},
            "off_a": {"triggers_gcd": False, "cooldown": 10.0},
            "off_b": {"triggers_gcd": False, "cooldown": 10.0},
        }
        casts, _ = self._run_timeline(
            config,
            abilities,
            duration=2.0,
            extra_events=lambda p, _t: [(0.9, _GrantBuff(p))],
        )
        # Buff arrives at 0.9s (after 0.6s wake, before 1.2s wake) -> off_a fires at 1.2s (-0.2s)
        self.assertEqual(casts[:3], [("opener", 0.0), ("off_a", 1.2), ("filler", 1.4)])


class RotationWeaveBuilderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._previous_cwd = Path.cwd()
        os.chdir(ROOT)

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls._previous_cwd)

    def test_file_round_trip(self):
        weave = [{"ability_id": "laze_target", "rules": {"caster_energy_above": 20}, "lead_time": 0.2}]
        data = build_rotation_file_data(SEQUENCE, [], weave=weave)
        self.assertEqual(data, {"weave": weave, "sequence": SEQUENCE})
        steps, _warnings = normalize_rotation_steps(data)
        self.assertEqual(steps, SEQUENCE)
        self.assertEqual(normalize_weave_steps(data), weave)

    def test_no_weave_keeps_bare_array(self):
        self.assertEqual(build_rotation_file_data(SEQUENCE, [], weave=[]), SEQUENCE)
        self.assertEqual(normalize_weave_steps(SEQUENCE), [])

    def test_normalize_drops_invalid_entries_and_fills_rules(self):
        raw = {"weave": ["laze_target", {"rules": {}}, {"ability_id": "laze_target"}]}
        self.assertEqual(normalize_weave_steps(raw), [{"ability_id": "laze_target", "rules": {}}])

    @unittest.skipUnless(RUN_CONFIG_PATH.exists(), "Hatred run config not available")
    def test_preview_marks_weave_casts_and_matches_hand_placed_steps(self):
        cfg = load_run_config(str(RUN_CONFIG_PATH))
        inputs = load_from_run_config(cfg)
        _sim, player, _target = prepare_simulation(
            [{"type": "fixed", "ability_id": "thrash"}], inputs.stats_config, inputs.loadout_blueprints,
            cfg.dummy_hp, inputs.debuff_module, verbose=False, seed=1,
        )
        off_gcd = "recklessness"
        self.assertFalse(player.ability_db[off_gcd].triggers_gcd)
        base = {
            "spec_path": cfg.spec_path,
            "choices": cfg.choices,
            "tactical_fqn": cfg.tactical_fqn,
            "legendary_fqns": cfg.legendary_fqns,
            "relic_fqns": cfg.relic_fqns,
            "duration": 30.0,
        }
        woven = run_dry_run_preview(dict(
            base,
            rotation=[{"type": "fixed", "ability_id": "thrash"}],
            weave=[{"ability_id": off_gcd, "rules": {}}],
        ))
        hand = run_dry_run_preview(dict(
            base,
            rotation=[
                {"type": "optional", "ability_id": off_gcd, "rules": {}},
                {"type": "fixed", "ability_id": "thrash"},
            ],
        ))
        weave_rows = [c for c in woven["casts"] if c["phase"] == "weave"]
        self.assertGreater(len(weave_rows), 0)
        self.assertTrue(all(c["slug"] == off_gcd and c["step_index"] == 1 for c in weave_rows))
        self.assertTrue(all(c["slug"] == "thrash" for c in woven["casts"] if c["phase"] == "rotation"))
        self.assertEqual(
            [(c["time"], c["slug"]) for c in woven["casts"]],
            [(c["time"], c["slug"]) for c in hand["casts"]],
        )
        self.assertEqual(woven["total_damage"], hand["total_damage"])


if __name__ == "__main__":
    unittest.main()
