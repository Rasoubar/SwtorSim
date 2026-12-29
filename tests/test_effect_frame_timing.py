"""0.1 s server frames for DoT ticks, effect expiries and effect timers (run config enable_frame_timing).

Times come from a live Lethality parse (12.8% Alacrity, 1.4 s GCD): Toxic Haze's 2.66 s tick starts Corrosive Dart_3
(0.1 s); Toxic Blast, 2.8 s after Haze, consumes the Dart through Poison Overload, and Dart_3's end re-applies it.
"""
import heapq
import unittest
from pathlib import Path
from unittest.mock import patch

from src.swtorsim.abilities import Ability, AbilityBlueprint, Effect, handle_modify_active_duration, handle_reset_timer
from src.swtorsim.engine import Simulation
from src.swtorsim.entities import Dummy, Player
from src.swtorsim.events import Event
from src.swtorsim.settings import is_projectile_flight_time_enabled, set_projectile_flight_time

PARSED = Path(__file__).resolve().parent.parent / "data" / "extractor" / "live" / "parsed" / "abl"
DART = "abl.agent.corrosive_dart:2"


class _Call(Event):
    """Runs a function at its time, like a queued press."""

    def __init__(self, fn):
        super().__init__("call")
        self.fn = fn

    def resolve(self, sim):
        self.fn()


class EffectFrameTimingTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(set_projectile_flight_time, is_projectile_flight_time_enabled())
        set_projectile_flight_time(False)

    def make(self, alacrity=0.0, frames=True):
        self.player = Player(name="P", abilities={}, passives={})
        self.dummy = Dummy(name="D", hp=10_000_000)
        self.sim = Simulation(verbose=False, frame_timing=frames)
        self.player._sim_ref = self.dummy._sim_ref = self.sim
        self.player.current_target = self.dummy
        self.player.scale_time_total = lambda base: base / (1.0 + alacrity)
        self.ticks = []

    def dart(self):
        """Corrosive Dart's real DoT effect, applied by the player to the dummy (18 s / 3 s without talents)."""
        ability = Ability(AbilityBlueprint.from_file(PARSED / "agent" / "corrosive_dart.json"))
        effect = ability.blueprint.effects[2]
        real = Effect.execute_triggered_branches

        def spy(this, name, *args, **kwargs):
            if name == "on_tick" and this is effect:
                self.ticks.append(self.sim.current_time)
            return real(this, name, *args, **kwargs)

        patcher = patch.object(Effect, "execute_triggered_branches", spy)
        patcher.start()
        self.addCleanup(patcher.stop)
        return ability, effect

    def run_to(self, time):
        while self.sim.queue and self.sim.queue[0][0] <= time + 1e-9:
            self.sim.current_time, _, event = heapq.heappop(self.sim.queue)
            event.resolve(self.sim)
        self.sim.current_time = time

    def timer(self, duration, fqn="test.timer", number=1):
        ability = Ability(AbilityBlueprint.from_dict({"fqn": fqn, "name": "T", "type": "active", "effects": []}))
        effect = Effect.from_dict({"number": number, "name": "T", "duration": duration, "branches": []})
        return self.player.apply_effect(self.sim, ability, effect, caster=self.player)[1]

    def assertTimes(self, got, want):
        self.assertEqual([round(t, 6) for t in got], want)

    def test_ticks_land_on_the_first_frame_and_rounding_does_not_add_up(self):
        self.make(alacrity=3.0 / 2.66 - 1.0)
        ability, effect = self.dart()
        self.dummy.apply_effect(self.sim, ability, effect, caster=self.player)
        self.run_to(30.0)
        # Exact: 2.66 / 5.32 / 7.98 / 10.64 / 13.30 / 15.96
        self.assertTimes(self.ticks, [2.7, 5.4, 8.0, 10.7, 13.3, 16.0])
        self.assertNotIn(DART, self.dummy.effects)

    def test_switch_off_keeps_exact_times(self):
        self.make(alacrity=3.0 / 2.66 - 1.0, frames=False)
        ability, effect = self.dart()
        _, instance, _ = self.dummy.apply_effect(self.sim, ability, effect, caster=self.player)
        self.assertIsNone(instance.due_at)
        self.run_to(30.0)
        self.assertTimes(self.ticks, [2.66, 5.32, 7.98, 10.64, 13.3, 15.96])

    def test_frames_count_from_the_application(self):
        self.make(alacrity=3.0 / 2.66 - 1.0)
        self.sim.current_time = 1.234
        ability, effect = self.dart()
        self.dummy.apply_effect(self.sim, ability, effect, caster=self.player)
        self.run_to(7.0)
        self.assertTimes(self.ticks, [3.934, 6.634])

    def test_refresh_and_reset_restart_the_frame_count(self):
        self.make(alacrity=3.0 / 2.66 - 1.0)
        ability, effect = self.dart()
        self.dummy.apply_effect(self.sim, ability, effect, caster=self.player)
        self.run_to(4.0)
        self.dummy.apply_effect(self.sim, ability, effect, caster=self.player)
        self.run_to(8.0)
        handle_reset_timer(self.sim, self.player, self.dummy, {},
                           context={"owner_entity": self.dummy, "owner_effect_key": DART})
        self.assertAlmostEqual(self.dummy.effects[DART].due_at, 8.0 + 15.96, places=6)
        self.run_to(40.0)
        self.assertTimes(self.ticks, [2.7, 6.7, 10.7, 13.4, 16.0, 18.7, 21.3, 24.0])

    def test_expiry_lands_on_its_frame_and_moves_with_the_exact_end(self):
        self.make()
        instance = self.timer(2.43)
        self.assertAlmostEqual(instance.expires_at, 2.5)
        handle_modify_active_duration(self.sim, self.player, self.player, {"duration": 1.04},
                                      context={"owner_effect_key": "test.timer:1"})
        self.assertAlmostEqual(instance.due_at, 3.47)
        self.assertAlmostEqual(instance.expires_at, 3.5)
        self.run_to(3.45)
        self.assertIn("test.timer:1", self.player.effects)
        self.run_to(3.5)
        self.assertNotIn("test.timer:1", self.player.effects)

    def test_last_tick_lands_before_a_refresh_on_the_same_frame_despite_float_noise(self):
        self.make(alacrity=3.0 / 2.66 - 1.0)
        ability, effect = self.dart()
        self.sim.current_time = 0.1 + 0.2  # 0.30000000000000004
        self.dummy.apply_effect(self.sim, ability, effect, caster=self.player)
        noisy = 16.3 - 4e-15
        self.assertLess(noisy, 16.3)
        self.sim.schedule_absolute(
            noisy, _Call(lambda: self.dummy.apply_effect(self.sim, ability, effect, caster=self.player)))
        self.run_to(16.5)
        self.assertEqual(len(self.ticks), 6)
        self.assertEqual(self.dummy.effects[DART].ticks_remaining, 6)

    def present_at_press(self, duration, press):
        """True if the timer is still up for a press at ``press`` that was queued before the timer started."""
        self.make()
        seen = []
        self.sim.schedule_absolute(press, _Call(lambda: seen.append("test.timer:1" in self.player.effects)))
        self.timer(duration)
        self.run_to(press)
        return seen[0]

    def test_expiry_due_before_its_frame_runs_before_the_press(self):
        self.assertFalse(self.present_at_press(0.06, 0.1))

    def test_effect_due_exactly_on_its_frame_still_covers_a_press_on_it(self):
        self.assertTrue(self.present_at_press(0.1, 0.1))

    def test_effect_covers_the_press_whichever_was_queued_first(self):
        self.make()
        seen = []
        self.timer(0.1)
        self.sim.schedule_absolute(0.1, _Call(lambda: seen.append("test.timer:1" in self.player.effects)))
        self.run_to(0.1)
        self.assertEqual(seen, [True])

    def order_on_one_frame(self, dues, frames=True):
        """Labels of events queued for 1.0 s in the given order, in the order they run. dues: (label, exact, rank)."""
        self.make(frames=frames)
        ran = []
        for label, exact_due, rank in dues:
            event = _Call(lambda label=label: ran.append(label))
            event.exact_due = exact_due
            event.same_due_rank = rank
            self.sim.schedule_absolute(1.0, event)
        self.run_to(1.0)
        return ran

    def test_events_on_one_frame_run_in_the_order_they_were_due(self):
        dues = [("end 1.00", 1.0, 2), ("press", None, 1), ("tick 0.98", 0.98, 0), ("end 0.95", 0.95, 2),
                ("tick 0.93", 0.93, 0), ("tick 1.00", 1.0, 0)]
        self.assertEqual(self.order_on_one_frame(dues),
                         ["tick 0.93", "end 0.95", "tick 0.98", "tick 1.00", "press", "end 1.00"])
        self.assertEqual(self.order_on_one_frame(dues, frames=False), [label for label, _, _ in dues])

    def test_dot_tick_against_an_effect_ending_on_the_same_frame(self):
        """Tick due 2.66 s, on the 2.7 s frame: it still finds an effect due 2.68 s, not one due 2.64 s."""
        for duration, present in ((2.68, True), (2.64, False)):
            with self.subTest(duration=duration):
                self.make(alacrity=3.0 / 2.66 - 1.0)
                ability, effect = self.dart()
                instance = self.timer(duration * 3.0 / 2.66)  # the helper scales it back
                self.assertAlmostEqual(instance.due_at, duration)
                self.dummy.apply_effect(self.sim, ability, effect, caster=self.player)
                seen = []
                real = Effect.execute_triggered_branches

                def spy(this, name, *args, **kwargs):
                    if name == "on_tick" and this is effect:
                        seen.append("test.timer:1" in self.player.effects)
                    return real(this, name, *args, **kwargs)

                with patch.object(Effect, "execute_triggered_branches", spy):
                    self.run_to(2.75)
                self.assertEqual(seen, [present])

    def test_no_effect_is_exempt_from_the_frames(self):
        """Ataru Form's 0.6 s swing timer follows the same rule as every other timer."""
        self.make()
        for fqn in ("abl.sith_warrior.skill.carnage.ataru_form", "abl.jedi_knight.skill.combat.ataru_form"):
            instance = self.timer(0.524, fqn=fqn, number=2)
            self.assertAlmostEqual(instance.expires_at, 0.6)
            self.assertAlmostEqual(instance.due_at, 0.524)


class LethalityDartReapplyTests(unittest.TestCase):
    """The whole parse sequence through a run config: Shiv > Toxic Haze > Corrosive Dart > Toxic Blast."""

    def dart_applications(self, alacrity_rating, frames=True):
        import json
        import tempfile

        from src.swtorsim.config_load import load_from_run_config
        from src.swtorsim.run_config import load_run_config
        from src.swtorsim.settings import apply_engine_settings, snapshot_engine_settings
        from src.swtorsim.setup import prepare_simulation

        root = Path(__file__).resolve().parent.parent
        config = json.loads((root / "data/run_config/Lethality.json").read_text(encoding="utf-8"))
        stats = json.loads((root / "data/builds/L85_14gcd_red.json").read_text(encoding="utf-8"))
        stats["Alacrity Rating"] = alacrity_rating
        steps = ["shiv", "toxic_haze", "corrosive_dart", "toxic_blast", "shiv", "corrosive_assault"]
        rotation = {"pre_combat": [], "sequence": [{"type": "fixed", "ability_id": a} for a in steps]}
        self.addCleanup(apply_engine_settings, snapshot_engine_settings())
        with tempfile.TemporaryDirectory() as tmp:
            for name, doc in (("stats", stats), ("rotation", rotation)):
                Path(tmp, f"{name}.json").write_text(json.dumps(doc), encoding="utf-8")
            config.update(
                tactical_fqn="abl.itm.tactical.sow.age_smu.op_sco.let_ruf.dmg_burst_01",
                stats_path=str(Path(tmp, "stats.json")), rotation_path=str(Path(tmp, "rotation.json")),
                enable_frame_timing=frames, gcd_stall=0.0,
            )
            Path(tmp, "config.json").write_text(json.dumps(config), encoding="utf-8")
            cfg = load_run_config(str(Path(tmp, "config.json")))
            inputs = load_from_run_config(cfg)
            sim, _player, target = prepare_simulation(
                inputs.rotation_config, inputs.stats_config, inputs.loadout_blueprints, cfg.dummy_hp,
                inputs.debuff_module, verbose=False, seed=1, config=cfg)
        times = []
        real = target.apply_effect

        def spy(s, ability, effect, *args, **kwargs):
            if getattr(ability, "fqn", "") == "abl.agent.corrosive_dart" and effect.number == 2:
                times.append(round(s.current_time, 3))
            return real(s, ability, effect, *args, **kwargs)

        target.apply_effect = spy
        sim.run_timed(duration=5.0, target=target)
        return times

    def test_parse_alacrity_reapplies_the_dart_on_toxic_blasts_frame(self):
        cast, reapplied = self.dart_applications(4445)
        self.assertAlmostEqual(reapplied - cast, 1.3, places=3)  # Dart lands 0.1 s after its press, Blast 1.4 s after

    def test_lower_alacrity_reapplies_one_frame_later(self):
        cast, reapplied = self.dart_applications(2322)
        self.assertAlmostEqual(reapplied - cast, 1.4, places=3)

    def test_exact_times_lose_the_reapply(self):
        self.assertEqual(len(self.dart_applications(4445, frames=False)), 1)


class WeakeningBlastEchoTests(unittest.TestCase):
    """The user's sniper test: Cull 7 GCDs after Weakening Blast ticks 10.0 s into its 10 s debuff."""

    def test_cull_tick_on_the_debuffs_last_frame_is_echoed(self):
        import json
        import tempfile

        from src.swtorsim.config_load import load_from_run_config
        from src.swtorsim.metrics import Metrics
        from src.swtorsim.run_config import load_run_config
        from src.swtorsim.settings import apply_engine_settings, snapshot_engine_settings
        from src.swtorsim.setup import prepare_simulation

        root = Path(__file__).resolve().parent.parent
        config = json.loads((root / "data/run_config/Virulence.json").read_text(encoding="utf-8"))
        stats = json.loads((root / "data/builds/L85_13gcd_yellow.json").read_text(encoding="utf-8"))
        steps = ["corrosive_grenade", "corrosive_dart", "weakening_blast"] + ["rifle_shot"] * 6 + ["cull"]
        rotation = {"pre_combat": [], "sequence": [{"type": "fixed", "ability_id": a} for a in steps]}
        self.addCleanup(apply_engine_settings, snapshot_engine_settings())
        hits = []
        real = Metrics.log_damage

        def spy(this, name, *args, **kwargs):
            hits.append((name, sim.current_time))
            return real(this, name, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            for name, doc in (("stats", stats), ("rotation", rotation)):
                Path(tmp, f"{name}.json").write_text(json.dumps(doc), encoding="utf-8")
            config.update(
                tactical_fqn="abl.itm.tactical.sow.generic.offensive.damage_increase_on_damage_dealt_01",
                stats_path=str(Path(tmp, "stats.json")), rotation_path=str(Path(tmp, "rotation.json")),
                gcd_stall=0.0, enable_frame_timing=True,
            )
            Path(tmp, "config.json").write_text(json.dumps(config), encoding="utf-8")
            cfg = load_run_config(str(Path(tmp, "config.json")))
            inputs = load_from_run_config(cfg)
            sim, _player, target = prepare_simulation(
                inputs.rotation_config, inputs.stats_config, inputs.loadout_blueprints, cfg.dummy_hp,
                inputs.debuff_module, verbose=False, seed=3, config=cfg)
        with patch.object(Metrics, "log_damage", spy):
            sim.run_timed(duration=16.0, target=target)
        culls = [t for name, t in hits if name == "Cull"]
        last_frame = culls[0] + 0.9
        self.assertAlmostEqual(culls[1], last_frame, places=3)
        echoes = [t for name, t in hits if name == "Weakening Blast" and abs(t - last_frame) < 1e-6]
        self.assertGreaterEqual(len(echoes), 2)


if __name__ == "__main__":
    unittest.main()
