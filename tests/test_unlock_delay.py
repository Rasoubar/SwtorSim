"""Unlock delay (src/swtorsim/unlocks.py, run config ``unlock_delay``) [log].

Gaining the buff an ability needs makes it castable 0.2 s later. A cooldown reset costs that only when it comes after the
GCD and any cast bar have ended, because a press for an ability on cooldown is held until then. Cases from the user's dummy
logs of 2026-12-24 and older raw logs.
"""
import contextlib
import io
import unittest
from pathlib import Path
from unittest.mock import patch

from src.swtorsim import settings
from src.swtorsim.abilities import Ability, AbilityBlueprint, handle_cooldown_modification
from src.swtorsim.config_load import load_from_run_config
from src.swtorsim.engine import Simulation
from src.swtorsim.entities import Dummy, Player
from src.swtorsim.events import CastFinishEvent
from src.swtorsim.run_config import load_run_config
from src.swtorsim.setup import prepare_simulation

PARSED = Path(__file__).resolve().parent.parent / "data" / "extractor" / "live" / "parsed" / "abl"
MM = PARSED / "agent" / "skill" / "marksmanship"
FT = "Followthrough"


class _Case(unittest.TestCase):
    def setUp(self):
        self.addCleanup(settings.apply_engine_settings, settings.snapshot_engine_settings())
        settings.set_unlock_delay(0.2)


class SettingTests(_Case):
    def test_default_and_worker_snapshot(self):
        self.assertEqual(load_run_config("data/run_config/Marksmanship.json").unlock_delay, 0.2)
        settings.set_unlock_delay(0.0)
        snapshot = settings.snapshot_engine_settings()
        settings.set_unlock_delay(0.2)
        settings.apply_engine_settings(snapshot)
        self.assertEqual(settings.get_unlock_delay(), 0.0)
        del snapshot["unlock_delay"]
        settings.apply_engine_settings(snapshot)
        self.assertEqual(settings.get_unlock_delay(), 0.2)


class UnlockTests(_Case):
    """Followthrough: 9 s cooldown, needs the Followthrough buff that Snipe and Penetrating Blasts give."""

    def setUp(self):
        super().setUp()
        self.snipe = Ability(AbilityBlueprint.from_file(PARSED / "agent" / "snipe.json"))
        self.ft = Ability(AbilityBlueprint.from_file(MM / "followthrough.json"))
        self.player = Player("P", abilities={"a": self.snipe, "b": self.ft}, resource="Energy")
        self.dummy = Dummy("D", hp=10_000_000)
        self.sim = Simulation(verbose=False)
        self.player.current_target = self.dummy
        self.player._sim_ref = self.dummy._sim_ref = self.sim
        self.buff = self.snipe.blueprint.effects[2]

    def at(self, now, gcd_end=1.5):
        self.sim.current_time, self.player.next_gcd, self.player.gcd_ends_at = now, min(now, gcd_end), gcd_end

    def gain_buff(self):
        self.player.apply_effect(self.sim, self.snipe, self.buff, caster=self.player)

    def reset(self):
        handle_cooldown_modification(self.sim, self.player, {
            "action_type": "modify_cooldown", "floats": {"amount": -1.0}, "bools": {"is_percentage": True},
            "ints": {"ability_spec": self.ft.fqn},
        })

    def castable(self, now):
        self.sim.current_time = now
        return self.ft.can_cast(self.player, self.dummy, self.sim)

    def test_a_reset_while_free_waits(self):
        self.at(1.0)
        self.gain_buff()
        self.player.cooldowns[FT] = 9.0
        self.at(2.0)
        self.reset()
        self.assertFalse(self.castable(2.1))
        self.assertIn("Just unlocked", self.ft.check_cast_eligibility(self.player, self.dummy, self.sim)[1])
        self.assertTrue(self.castable(2.2))

    def test_a_reset_during_the_gcd_does_not(self):
        self.at(1.0)
        self.gain_buff()
        self.player.cooldowns[FT] = 9.0
        self.sim.current_time = 1.4
        self.reset()
        self.player.next_gcd = 1.5
        self.assertTrue(self.castable(1.5))

    def test_a_buff_gained_while_free_waits_and_a_refresh_does_not_restart_it(self):
        self.at(2.0)
        self.gain_buff()
        self.assertFalse(self.castable(2.1))
        self.gain_buff()
        self.assertTrue(self.castable(2.2))

    def test_replacing_the_buff_with_another_abilitys_unlocks_nothing(self):
        """The user's log, 22:32: Ambush > Snipe > Corrosive Dart > Blasts, then Followthrough 0.004 s later."""
        blasts = Ability(AbilityBlueprint.from_file(MM / "penetrating_blasts.json"))
        self.at(1.0)
        self.gain_buff()
        self.at(2.0)
        self.player.apply_effect(self.sim, blasts, blasts.blueprint.effects[3], caster=self.player)
        self.assertTrue(self.castable(2.0))

    def test_the_last_missing_piece_counts(self):
        self.at(1.0)
        self.player.cooldowns[FT] = 9.0
        self.gain_buff()
        self.at(2.0)
        self.reset()
        self.assertFalse(self.castable(2.0))

    def test_an_off_gcd_press_does_not_hide_a_late_unlock(self):
        self.at(1.0)
        self.gain_buff()
        self.player.cooldowns[FT] = 9.0
        self.at(2.0)
        self.player.next_gcd = 2.0  # what Sniper Volley's press leaves
        self.reset()
        self.assertFalse(self.castable(2.1))

    def test_a_cooldown_about_to_end_never_waits_past_its_end(self):
        self.at(1.0)
        self.gain_buff()
        self.player.cooldowns[FT] = 2.05
        self.at(2.0)
        self.reset()
        self.assertTrue(self.castable(2.05))

    def test_a_cooldown_that_runs_out_has_no_wait(self):
        self.at(1.0)
        self.gain_buff()
        self.player.cooldowns[FT] = 3.0
        self.assertTrue(self.castable(3.0))

    def finish_bar(self, now):
        self.at(now)
        self.player.active_cast, self.player.active_cast_started_at = self.snipe, 0.0
        CastFinishEvent(self.player, self.dummy, self.snipe, []).resolve(self.sim)

    def test_a_reset_as_the_cast_bar_ends_has_no_wait_with_the_buff_up(self):
        """Snipe, Snipe, Followthrough: the first Snipe gave the buff, the second only resets the cooldown."""
        self.at(0.5)
        self.gain_buff()
        self.player.cooldowns[FT] = 9.0
        self.finish_bar(1.8)
        self.reset()
        self.assertTrue(self.castable(1.8))

    def test_a_buff_gained_as_the_cast_bar_ends_waits(self):
        """One Snipe, Followthrough (the user's logs, 23:38: 0.17 and 0.28 s after the bar)."""
        self.finish_bar(1.8)
        self.gain_buff()
        self.assertFalse(self.castable(1.9))
        self.assertTrue(self.castable(2.0))

    def test_buff_and_reset_together_as_the_cast_bar_ends_wait(self):
        """Ambush, Followthrough: 0 of 2,099 older casts went off within 0.05 s."""
        self.at(0.5)
        self.player.cooldowns[FT] = 9.0
        self.finish_bar(1.8)
        self.gain_buff()
        self.reset()
        self.assertFalse(self.castable(1.9))
        self.assertTrue(self.castable(2.0))

    def test_a_buff_gained_just_before_the_gcd_ends_still_waits(self):
        self.at(1.4)
        self.gain_buff()
        self.assertFalse(self.castable(1.5))
        self.assertTrue(self.castable(1.6))

    def test_a_near_cooldown_end_does_not_shorten_the_buffs_wait(self):
        self.at(2.0)
        self.player.cooldowns[FT] = 2.05
        self.gain_buff()
        self.reset()
        self.assertFalse(self.castable(2.1))

    def test_zero_turns_it_off(self):
        settings.set_unlock_delay(0.0)
        self.at(2.0)
        self.gain_buff()
        self.assertTrue(self.castable(2.0))


class ProcOrLowHealthTests(_Case):
    """Takedown needs the target below 30% health or a proc (Lethal Takedown): the proc only unlocks it above 30%."""

    def castable_as_the_proc_lands(self, health_pct):
        takedown = Ability(AbilityBlueprint.from_file(PARSED / "agent" / "takedown.json"))
        proc = Ability(AbilityBlueprint.from_file(PARSED / "agent" / "skill" / "virulence" / "lethal_takedown.json"))
        player, dummy = Player("P", abilities={"a": takedown}, resource="Energy"), Dummy("D", hp=1_000_000)
        dummy.hp = 1_000_000 * health_pct / 100
        sim = Simulation(verbose=False)
        player.current_target, player._sim_ref, dummy._sim_ref = dummy, sim, sim
        sim.current_time, player.gcd_ends_at = 2.0, 1.5
        before = takedown.can_cast(player, dummy, sim)
        player.apply_effect(sim, proc, proc.blueprint.effects[2], caster=player)
        now = takedown.can_cast(player, dummy, sim)
        sim.current_time = 2.2
        return before, now, takedown.can_cast(player, dummy, sim)

    def test_the_proc_waits_above_30_percent(self):
        self.assertEqual(self.castable_as_the_proc_lands(80), (False, False, True))

    def test_the_proc_adds_no_wait_when_low_health_already_allowed_it(self):
        self.assertEqual(self.castable_as_the_proc_lands(20), (True, True, True))


class MarksmanshipTests(_Case):
    """The saved Marksmanship fight, where Penetrating Blasts' last tick unlocks Followthrough."""

    def gaps(self, delay):
        config = load_run_config("data/run_config/Marksmanship.json")
        config.gcd_stall = 0.0
        settings.set_unlock_delay(delay)
        inputs = load_from_run_config(config)
        with contextlib.redirect_stdout(io.StringIO()):
            sim, player, target = prepare_simulation(
                inputs.rotation_config, inputs.stats_config, inputs.loadout_blueprints, config.dummy_hp,
                inputs.debuff_module, seed=42,
            )
            sim.verbose = False
            unlocks, gaps, real_cast = [], [], Ability.cast

            def cast(ability, *args, **kwargs):
                ok = real_cast(ability, *args, **kwargs)
                if ok and ability.name == FT and unlocks:
                    gaps.append(round(sim.current_time - unlocks[-1], 3))
                return ok

            class Waits(dict):
                def __setitem__(self, name, until):
                    if name == FT:
                        unlocks.append(sim.current_time)
                    super().__setitem__(name, until)

            player.unlock_waits = Waits()
            with patch.object(Ability, "cast", cast):
                sim.run_timed(duration=120.0, target=target)
        return unlocks, gaps

    def test_followthrough_never_beats_the_delay(self):
        unlocks, gaps = self.gaps(0.2)
        self.assertTrue(unlocks)
        self.assertGreaterEqual(min(gaps), 0.2)


if __name__ == "__main__":
    unittest.main()
