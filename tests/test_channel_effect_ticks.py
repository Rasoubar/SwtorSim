"""Channels are timers; the channel's own passive effect ("during channel") ticks itself on the channel's clock.

Covers abilities.py :: Ability._start_channel / channel_tick_interval / finish_channel / cleanup_channel_effects and
events.py :: ChannelEffectTick / ChannelEndEvent, on real extracted abilities:
- the effect lasts exactly as long as the channel (natural end, clip, ability_cancel during a tick, interrupt);
- tick counts come from the channel's length and the effect's own tick (Force Lightning 3, Lightning Barrage 3,
  Penetrating Blasts under a 10% channel-speed bonus 5);
- a tick landing a hair after the end (4-decimal length rounding) still counts, before the channel ends;
- only the applied channel effect ticks (Force Choke: 3 hits / 3 Rage per cast, not 5);
- ground channels keep the effect on the caster but hit the enemy.
These cover the exact-time rules (frame timing off); the 0.1 s frame rules are in tests/test_frame_timing.py.
"""

import os
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]

from src.swtorsim import abilities as A
from src.swtorsim import events as E
from src.swtorsim.config_load import load_complete_loadout
from src.swtorsim.modifiers import Modifier
from src.swtorsim.setup import prepare_simulation

PTS = str(ROOT / "data" / "extractor" / "pts" / "parsed")
FORCE_LIGHTNING = "abl.sith_inquisitor.force_lightning"
FORCE_LIGHTNING_EFFECT = f"{FORCE_LIGHTNING}:1"
SHOCK = "abl.sith_inquisitor.shock"
LIGHTNING_BARRAGE = "tal.sith_inquisitor.skill.madness.lightning_barrage"
FORCE_STORM = "abl.sith_inquisitor.force_storm"
PENETRATING_BLASTS = "abl.agent.skill.marksmanship.penetrating_blasts"
FORCE_CHOKE = "abl.sith_warrior.force_choke"


def _setup(fqns, class_name, parsed_dir=None, alacrity=0.0):
    kwargs = {"parsed_dir": parsed_dir} if parsed_dir else {}
    loadout = load_complete_loadout(list(fqns), **kwargs)
    sim, player, target = prepare_simulation([], {"class_name": class_name, "level": 80, "stats": {}}, loadout,
                                             10_000_000, {}, verbose=False, seed=1)
    player.stats["Alacrity"] = alacrity
    sim.frame_timing = False  # exact-time rules; frame timing is on by default
    return sim, player, target


class _Recorder:
    """Records hits of one ability, on_channeling_ended dispatches, and channel-effect presence at each hit."""

    def __init__(self, sim, player, target, abl_fqn, effect_key=None, holder=None):
        self.sim, self.player, self.target = sim, player, target
        self.abl_fqn = abl_fqn
        self.effect_key = effect_key
        self.holder = holder or target
        self.hits = []  # (time, target name, effect present)
        self.ended = []  # (time, is_successful)
        self._orig_damage = A.handle_damage_action
        self._orig_dispatch = sim.triggers.dispatch

    def __enter__(self):
        rec = self

        def damage(sim_, caster, tgt, action, source_name, delay, ability=None, context=None):
            if getattr(ability, "fqn", None) == rec.abl_fqn:
                present = rec.effect_key in rec.holder.effects if rec.effect_key else None
                rec.hits.append((round(sim_.current_time, 6), getattr(tgt, "name", None), present))
            return rec._orig_damage(sim_, caster, tgt, action, source_name, delay, ability=ability, context=context)

        def dispatch(name, sim_, context, *a, **k):
            if name == "on_channeling_ended" and context.get("ability_spec") == rec.abl_fqn:
                rec.ended.append((round(sim_.current_time, 6), context.get("is_successful")))
            return rec._orig_dispatch(name, sim_, context, *a, **k)

        A.handle_damage_action = damage
        self.sim.triggers.dispatch = dispatch
        return self

    def __exit__(self, *exc):
        A.handle_damage_action = self._orig_damage
        self.sim.triggers.dispatch = self._orig_dispatch
        return False


class ChannelEffectTickTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._previous_cwd = Path.cwd()
        os.chdir(ROOT)

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls._previous_cwd)

    def _cast(self, sim, player, target, fqn, allow_clip=False):
        ability = player.ability_db.get(fqn)
        self.assertIsNotNone(ability, fqn)
        self.assertTrue(ability.cast(player, target, sim, allow_clip=allow_clip), f"{fqn} did not cast")
        return ability

    # --- the effect lasts exactly as long as the channel -------------------------------------------------------

    def test_force_lightning_effect_lasts_the_channel_and_ticks_three_times(self):
        sim, player, target = _setup([FORCE_LIGHTNING], "sorcerer")
        with _Recorder(sim, player, target, FORCE_LIGHTNING, FORCE_LIGHTNING_EFFECT) as rec:
            self._cast(sim, player, target, FORCE_LIGHTNING)
            channel = player.active_channel
            self.assertEqual((channel.total_ticks, channel.tick_interval), (3, 1.0))
            self.assertIn(FORCE_LIGHTNING_EFFECT, target.effects)
            sim.run_until(5.0, target)
        self.assertEqual([t for t, _, _ in rec.hits], [0.0, 1.0, 2.0, 3.0])
        self.assertTrue(all(present for _, _, present in rec.hits), "effect missing at a hit")
        self.assertNotIn(FORCE_LIGHTNING_EFFECT, target.effects, "the channel's end must remove its effect")
        self.assertEqual(rec.ended, [(3.0, True)])
        self.assertEqual(channel.current_tick, 3)
        self.assertIsNone(player.active_channel)

    def test_clip_removes_the_effect_and_stops_the_ticks(self):
        sim, player, target = _setup([FORCE_LIGHTNING, SHOCK], "sorcerer")
        with _Recorder(sim, player, target, FORCE_LIGHTNING, FORCE_LIGHTNING_EFFECT) as rec:
            self._cast(sim, player, target, FORCE_LIGHTNING)
            sim.run_until(1.5, target)
            self._cast(sim, player, target, SHOCK, allow_clip=True)
            self.assertNotIn(FORCE_LIGHTNING_EFFECT, target.effects)
            sim.run_until(5.0, target)
        self.assertEqual([t for t, _, _ in rec.hits], [0.0, 1.0])
        self.assertEqual(rec.ended, [(1.5, False)])

    def test_ability_cancel_during_a_tick_ends_the_channel_and_resumes_the_rotation(self):
        sim, player, target = _setup([FORCE_LIGHTNING], "sorcerer")
        player._sim_ref = sim  # set in real runs when the character's passives load; handle_ability_cancel uses it
        decisions = []
        orig_next = E.schedule_next_decision
        orig_branches = A.Effect.execute_triggered_branches

        def branches(effect, trigger_name, sim_, caster, tgt, *a, **k):
            result = orig_branches(effect, trigger_name, sim_, caster, tgt, *a, **k)
            if trigger_name == "on_tick" and k.get("tick_number") == 2:
                A.handle_ability_cancel(caster, caster, {})  # e.g. a failed resource check on tick 2
            return result

        E.schedule_next_decision = lambda p, t, s: decisions.append(round(s.current_time, 6))
        A.Effect.execute_triggered_branches = branches
        try:
            with _Recorder(sim, player, target, FORCE_LIGHTNING, FORCE_LIGHTNING_EFFECT) as rec:
                self._cast(sim, player, target, FORCE_LIGHTNING)
                sim.run_until(5.0, target)
        finally:
            E.schedule_next_decision = orig_next
            A.Effect.execute_triggered_branches = orig_branches
        self.assertEqual([t for t, _, _ in rec.hits], [0.0, 1.0, 2.0])
        self.assertEqual(rec.ended, [(2.0, False)])
        self.assertNotIn(FORCE_LIGHTNING_EFFECT, target.effects)
        self.assertIn(2.0, decisions, "the rotation must resume after the cancelled channel")
        self.assertIsNone(player.active_channel)

    def test_interrupt_ends_the_channel_like_a_clip(self):
        sim, player, target = _setup([FORCE_LIGHTNING], "sorcerer")
        with _Recorder(sim, player, target, FORCE_LIGHTNING, FORCE_LIGHTNING_EFFECT) as rec:
            self._cast(sim, player, target, FORCE_LIGHTNING)
            sim.run_until(1.5, target)
            self.assertTrue(player.interrupt(sim))
            self.assertNotIn(FORCE_LIGHTNING_EFFECT, target.effects)
            sim.run_until(5.0, target)
        self.assertEqual([t for t, _, _ in rec.hits], [0.0, 1.0])
        self.assertEqual(rec.ended, [(1.5, False)])
        self.assertIsNone(player.active_channel)

    # --- tick counts: the channel's length and the effect's own tick, on one clock -----------------------------

    def test_last_tick_a_hair_after_the_rounded_end_still_counts_before_the_end(self):
        # 3.0 / 1.0723 = 2.797724... -> length rounded to 2.7977; the third tick (3 x 0.932575) lands 0.000024 s later.
        sim, player, target = _setup([FORCE_LIGHTNING], "sorcerer", alacrity=0.0723)
        with _Recorder(sim, player, target, FORCE_LIGHTNING, FORCE_LIGHTNING_EFFECT) as rec:
            self._cast(sim, player, target, FORCE_LIGHTNING)
            self.assertAlmostEqual(player.active_channel.duration, 2.7977)
            self.assertGreater(3 * player.active_channel.tick_interval, player.active_channel.duration)
            sim.run_until(5.0, target)
        self.assertEqual(len(rec.hits), 4)
        self.assertTrue(all(present for _, _, present in rec.hits))
        self.assertEqual(rec.ended, [(2.7977, True)])
        self.assertEqual(rec.hits[-1][0], 2.7977, "the due tick runs at the end, before the channel ends")

    def test_lightning_barrage_gives_three_ticks_in_the_shortened_channel(self):
        sim, player, target = _setup([FORCE_LIGHTNING, LIGHTNING_BARRAGE], "sorcerer", parsed_dir=PTS)
        with _Recorder(sim, player, target, FORCE_LIGHTNING, FORCE_LIGHTNING_EFFECT) as rec:
            self._cast(sim, player, target, FORCE_LIGHTNING)
            channel = player.active_channel
            self.assertAlmostEqual(channel.duration, 2.01)
            self.assertAlmostEqual(channel.tick_interval, 0.67, places=6)
            self.assertEqual(channel.total_ticks, 3)
            sim.run_until(5.0, target)
        self.assertEqual(len(rec.hits), 4)
        self.assertEqual(rec.ended, [(2.01, True)])

    def test_channel_speed_bonus_speeds_the_ticks_with_the_channel(self):
        """Sniper Volley's 10% channel-speed bonus (stat 257): Penetrating Blasts keeps its 5 ticks [log]."""
        sim, player, target = _setup([PENETRATING_BLASTS], "sniper")
        bonus = Modifier(stat="STAT_cbt_spell_channeling_reduction_percentage", value=0.1,
                         targets=frozenset({PENETRATING_BLASTS}))
        player.effects["test:sniper_volley"] = SimpleNamespace(is_expired=False,
                                                               get_effective_modifiers=lambda: [bonus])
        with _Recorder(sim, player, target, PENETRATING_BLASTS) as rec:
            self._cast(sim, player, target, PENETRATING_BLASTS)
            channel = player.active_channel
            self.assertAlmostEqual(channel.duration, round(2.0 / 1.1, 4))
            self.assertAlmostEqual(channel.tick_interval, 0.4 / 1.1)
            self.assertEqual(channel.total_ticks, 5)
            sim.run_until(5.0, target)
        self.assertEqual(channel.current_tick, 5)
        self.assertEqual(rec.ended, [(round(2.0 / 1.1, 4), True)])

    # --- only the applied channel effect ticks; ticks hit the channel's target ---------------------------------

    def test_force_choke_has_no_ticking_channel_effect_and_hits_three_times(self):
        """Its ticks come from its own 2 s DoT (not run by the channel any more): 3 hits and 3 Rage, not 5."""
        sim, player, target = _setup([FORCE_CHOKE], "juggernaut")
        restores = []
        orig_gain = A.handle_resource_gain_action

        def gain(*a, **k):
            if getattr(k.get("ability"), "fqn", None) == FORCE_CHOKE:
                restores.append(round(a[0].current_time, 6))
            return orig_gain(*a, **k)

        A.handle_resource_gain_action = gain
        try:
            with _Recorder(sim, player, target, FORCE_CHOKE) as rec:
                self._cast(sim, player, target, FORCE_CHOKE)
                self.assertEqual(player.active_channel.total_ticks, 0)
                sim.run_until(8.0, target)
        finally:
            A.handle_resource_gain_action = orig_gain
        self.assertEqual(len(rec.hits), 3, rec.hits)
        self.assertEqual(len(restores), 3, restores)
        self.assertEqual(rec.ended, [(1.5, True)])

    def test_ground_channel_effect_sits_on_the_caster_and_hits_the_enemy(self):
        sim, player, target = _setup([FORCE_STORM], "sorcerer")
        effect_key = f"{FORCE_STORM}:1"
        with _Recorder(sim, player, target, FORCE_STORM, effect_key, holder=player) as rec:
            self._cast(sim, player, target, FORCE_STORM)
            holders = [k for k, (h, _, inst) in enumerate(player.active_channel.attached_effects)
                       if h is player and A._is_channel_bound(inst)]
            self.assertTrue(holders, "Force Storm's channel effect should sit on the caster")
            sim.run_until(5.0, target)
        tick_hits = [h for h in rec.hits if h[0] > 0.0]
        self.assertTrue(tick_hits)
        self.assertTrue(all(name == target.name for _, name, _ in tick_hits), tick_hits)
        self.assertFalse(any(A._is_channel_bound(e) for k, e in player.effects.items() if k.startswith(FORCE_STORM)))


if __name__ == "__main__":
    unittest.main()
