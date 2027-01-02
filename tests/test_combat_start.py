"""Combat start (events.py :: start_combat): the first landed damage or the first lasting debuff-slot effect of the
player on the enemy, whichever comes first; the player's in_combat flag follows the same moment."""

import contextlib
import io
import unittest
from pathlib import Path

import src.swtorsim.config_load as cl
import src.swtorsim.run_config as rc
import src.swtorsim.setup as su
from src.swtorsim.abilities import Branch, Effect
from src.swtorsim.events import ApplyDamageLand

ROOT = Path(__file__).resolve().parents[1]


def _prepare(config, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        cfg = rc.load_run_config(str(ROOT / f"data/run_config/{config}.json"), environment="live")
        _rot, stats, bps, debuffs = cl.load_from_run_config(cfg)
        sim, player, dummy = su.prepare_simulation([], stats, bps, 6000000, debuffs, seed=1, **kwargs)
    sim.verbose = False
    return sim, player, dummy


def _record_enter_combat(sim):
    times = []
    dispatch = sim.triggers.dispatch

    def spy(event, *args, **kwargs):
        if event == "on_enter_combat":
            times.append(sim.current_time)
        return dispatch(event, *args, **kwargs)

    sim.triggers.dispatch = spy
    return times


def _cast(sim, player, dummy, key):
    with contextlib.redirect_stdout(io.StringIO()):
        return player.ability_db[key].cast(player, dummy, sim)


class CombatStartTests(unittest.TestCase):
    def _check_same_clock(self, sim, player, entered):
        self.assertTrue(player.in_combat)
        self.assertEqual(entered, [sim.combat_start_time])
        self.assertEqual(sim.tracker.combat_start_time, sim.combat_start_time)

    def test_rail_shot_starts_combat_at_the_press(self):
        # Log: EnterCombat 0.00, AbilityActivate 0.03, damage 0.59.
        sim, player, dummy = _prepare("Advanced_Prototype")
        entered = _record_enter_combat(sim)
        hp = dummy.hp
        self.assertTrue(_cast(sim, player, dummy, "rail_shot"))
        self.assertEqual(sim.combat_start_time, 0.0)
        self.assertEqual(dummy.hp, hp)
        sim.run_until(1.0)
        self.assertLess(dummy.hp, hp)
        self._check_same_clock(sim, player, entered)

    def test_thermal_detonator_starts_combat_when_the_bomb_attaches(self):
        # Log: pressed before combat, EnterCombat 0.00, effect gained 0.02, damage 3.39.
        sim, player, dummy = _prepare("Advanced_Prototype")
        entered = _record_enter_combat(sim)
        hp = dummy.hp
        self.assertTrue(_cast(sim, player, dummy, "thermal_detonator"))
        self.assertIsNone(sim.combat_start_time)
        self.assertFalse(player.in_combat)
        sim.run_until(2.0)
        self.assertGreater(sim.combat_start_time, 0.0)
        self.assertEqual(dummy.hp, hp)
        self._check_same_clock(sim, player, entered)
        sim.run_until(6.0)
        self.assertLess(dummy.hp, hp)

    def _assert_starts_on_the_hit(self, config, key, load=None):
        sim, player, dummy = _prepare(config)
        entered = _record_enter_combat(sim)
        hp = dummy.hp
        if load is not None:
            self.assertTrue(_cast(sim, player, dummy, load))
            sim.run_until(20.0)
        pressed = sim.current_time
        self.assertTrue(_cast(sim, player, dummy, key))
        self.assertIsNone(sim.combat_start_time)
        self.assertFalse(player.in_combat)
        while sim.combat_start_time is None and sim.queue and sim.queue[0][0] < pressed + 5.0:
            self.assertEqual(dummy.hp, hp)
            sim.run_until(sim.queue[0][0])
        self.assertIsNotNone(sim.combat_start_time)
        self.assertGreater(sim.combat_start_time, pressed)
        self.assertLess(dummy.hp, hp)
        self._check_same_clock(sim, player, entered)

    def test_dual_saber_throw_starts_combat_on_the_hit(self):
        self._assert_starts_on_the_hit("Carnage", "dual_saber_throw")

    def test_shoulder_cannon_missile_starts_combat_on_the_hit(self):
        # Log: EnterCombat 0.00, damage 0.02, no activation line inside the fight.
        self._assert_starts_on_the_hit(
            "Advanced_Prototype", "personal_heavy_ordnance_salvo", load="personal_heavy_ordnance"
        )

    def test_only_the_players_debuff_slot_effects_on_an_enemy_count(self):
        sim, player, dummy = _prepare("Carnage")
        debuff = Effect(number=1, entry=True, duration=5.0, slot_type="conSlotEffectNegative", is_hidden=True)
        carrier = Effect(number=1, entry=True, duration=5.0, slot_type="conSlotEffectOther", is_hidden=True)
        self.assertTrue(debuff._starts_combat(sim, player, dummy))
        self.assertFalse(carrier._starts_combat(sim, player, dummy))
        self.assertFalse(debuff._starts_combat(sim, player, player))
        self.assertFalse(debuff._starts_combat(sim, dummy, dummy))
        sim.loading = True
        self.assertFalse(debuff._starts_combat(sim, player, dummy))

    def test_pre_combat_attack_starts_combat_only_if_it_reaches_the_enemy(self):
        # Pre-combat AoEs are out of range (0 targets); a single-target attack lands and follows the normal rule.
        for key, expected in (("flame_sweep", None), ("rail_shot", 0.0)):
            with self.subTest(key):
                sim, player, dummy = _prepare("Advanced_Prototype", pre_combat=[{"ability": key}, {"wait": 2.0}])
                sim.run_until(1.9)
                self.assertGreater(player.next_gcd, 0.0)
                self.assertEqual(sim.combat_start_time, expected)
                self.assertEqual(player.in_combat, expected is not None)

    def test_out_of_combat_pre_pull_step_runs_after_an_out_of_range_attack(self):
        # The press used to set in_combat, so Recharge and Reload (needs out of combat) was skipped.
        sim, player, dummy = _prepare(
            "Advanced_Prototype", pre_combat=[{"ability": "flame_sweep"}, {"ability": "recharge_and_reload"}]
        )
        sim.run_until(3.0)
        self.assertEqual(sim.pre_combat_runner.skipped, [])
        self.assertIsNotNone(player.active_channel)

    def test_after_exit_combat_only_a_direct_hit_re_enters(self):
        sim, player, dummy = _prepare("Carnage")
        ApplyDamageLand(player, dummy, 10, False, "Hit").resolve(sim)
        player.in_combat = False
        sim.current_time = 5.0
        ApplyDamageLand(player, dummy, 10, False, "Dot", is_periodic=True).resolve(sim)
        self.assertFalse(player.in_combat)
        ApplyDamageLand(player, dummy, 10, False, "Hit").resolve(sim)
        self.assertTrue(player.in_combat)
        self.assertEqual(sim.combat_start_time, 0.0)


if __name__ == "__main__":
    unittest.main()
