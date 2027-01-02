"""Unit tests: effects without a stack limit run side by side, hits use only their own effect's tags, and a passive
effect with a duration ends (CHANGELOG 2027-01-01)."""

import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

from src.swtorsim.abilities import Ability, AbilityBlueprint
from src.swtorsim.config_load import load_from_run_config
from src.swtorsim.requirements import effect_time_remaining, get_caster_buff_stacks
from src.swtorsim.run_config import load_run_config
from src.swtorsim.setup import _equip_passive, prepare_simulation

LIVE = ROOT / "data" / "extractor" / "live" / "parsed" / "abl"
DUAL_SABER_THROW = "sith_warrior/dual_saber_throw.json"
CONTRACTED_DEFENSE = "bounty_hunter/skill/shield_tech/mods/tier3/contracted_defense.json"
MADDENING_TORRENT = "sith_inquisitor/skill/madness/force_lightning.json"
SUPERHEATED = "bounty_hunter/skill/firebug/superheated_flame_thrower.json"
FLAME_DISSIPATION = "itm/tactical/sow/bou_tro/pow_vang/pyro_plas/dmg_sust_01.json"
PASSIVE = [{"initializer_type": "eff_initializer__set_passive", "bools": {"is_passive": True}}]
DAMAGE = {"action_type": "damage", "attack_type": 3, "spell_type": 3, "damage_type": 1, "amount_min": 1.0, "amount_max": 1.0}


def _effect(number, *, entry=False, duration=None, limit=None, tags=(), branches=(), passive=False, name=None):
    data = {
        "number": number,
        "entry": entry,
        "name": name or f"Part {number}",
        "tags": list(tags),
        "branches": [dict(b, index=i) for i, b in enumerate(branches, start=2)],
        "effIgnoreAlacrity": True,
    }
    if duration is not None:
        data["duration"] = duration
    if limit is not None:
        data["stack_charge"] = {"nr_occurances": limit}
    if passive:
        data["initializers"] = PASSIVE
    return data


def _ability(name, *effects, type_="active"):
    return Ability(AbilityBlueprint.from_dict({
        "fqn": f"abl.test.{name}", "name": name, "type": type_, "cooldown": 0.0, "effects": list(effects),
    }))


def _call(number):
    return {"action_type": "call_effect", "effect": number, "from_actor": "caster", "to_actor": "target"}


class _LoadedFight(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._previous_cwd = Path.cwd()
        os.chdir(ROOT)

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls._previous_cwd)

    def setUp(self):
        config = load_run_config(str(ROOT / "data" / "run_config" / "Hatred.json"))
        inputs = load_from_run_config(config)
        self.sim, self.player, self.target = prepare_simulation(
            inputs.rotation_config, inputs.stats_config, inputs.loadout_blueprints, config.dummy_hp,
            inputs.debuff_module, verbose=False, seed=7,
        )
        self.sim.frame_timing = False
        self.sim.queue.clear()
        self.sim.current_time = 0.0
        self.events = []
        dispatch = self.sim.triggers.dispatch

        def spy(event, sim, context):
            self.events.append((event, frozenset(context.get("tags") or ())))
            return dispatch(event, sim, context)

        self.sim.triggers.dispatch = spy

    def advance(self, time):
        """Runs the clock to ``time``, also when nothing is scheduled."""
        self.sim.run_until(time)
        self.sim.current_time = time

    def live(self, relative):
        return Ability(AbilityBlueprint.from_file(LIVE / relative))

    def equip(self, relative):
        self.sim.loading = True
        try:
            _equip_passive(self.player, AbilityBlueprint.from_file(LIVE / relative), self.sim)
        finally:
            self.sim.loading = False

    def copies(self, entity, fqn, number):
        return [e for e in entity.effects.values() if e.fqn == fqn and e.number == number and not e.is_expired]

    def hit_tags(self, tag):
        """The tags of every hit so far that carries ``tag``."""
        return [tags for event, tags in self.events if event == "on_damage_dealt" and tag in tags]


class SideBySideEffectTests(_LoadedFight):
    """effStackLimit missing = no limit: every application of a timed effect is its own instance."""

    def test_second_dual_saber_throw_within_its_helper_still_hits(self):
        throw = self.live(DUAL_SABER_THROW)
        throw.execute_effect(1, self.player, self.target, self.sim)
        self.advance(1.0)
        once = len(self.hit_tags("tag.abl.sith_warrior.dual_saber_throw"))
        self.assertGreater(once, 0)
        throw.execute_effect(1, self.player, self.target, self.sim)  # the 1.5 s helper of the first is still up
        self.advance(4.0)
        self.assertEqual(len(self.hit_tags("tag.abl.sith_warrior.dual_saber_throw")), 2 * once)

    def test_each_copy_has_its_own_start_end_and_timer(self):
        log = []
        helper = _ability("helper", _effect(1, entry=True, duration=2.0))
        effect = helper.effects[1]
        run = type(effect).execute_triggered_branches

        def spy(self_, trigger, sim, *args, **kwargs):
            if self_ is effect:
                log.append((trigger, round(sim.current_time, 3)))
            return run(self_, trigger, sim, *args, **kwargs)

        type(effect).execute_triggered_branches = spy
        try:
            helper.execute_effect(1, self.player, self.target, self.sim)
            self.advance(0.5)
            helper.execute_effect(1, self.player, self.target, self.sim)
            self.assertEqual(len(self.copies(self.target, helper.fqn, 1)), 2)
            self.advance(5.0)
        finally:
            type(effect).execute_triggered_branches = run
        self.assertEqual(log, [("on_apply", 0.0), ("on_apply", 0.5), ("on_pre_remove", 2.0), ("on_pre_remove", 2.5)])
        self.assertEqual(self.copies(self.target, helper.fqn, 1), [])

    def test_stack_limit_one_still_refreshes(self):
        buff = _ability("limited", _effect(1, entry=True, duration=2.0, limit=1))
        buff.execute_effect(1, self.player, self.target, self.sim)
        self.advance(0.5)
        buff.execute_effect(1, self.player, self.target, self.sim)
        (only,) = self.copies(self.target, buff.fqn, 1)
        self.assertAlmostEqual(only.expires_at, 2.5)

    def test_permanent_passive_without_limit_still_refreshes(self):
        """Thundering Blast_7: its 25% echo does not grow with every cast in logs."""
        echo = _ability("echo", _effect(1, entry=True, passive=True), type_="passive")
        for _ in range(3):
            echo.execute_effect(1, self.player, self.player, self.sim)
        (only,) = self.copies(self.player, echo.fqn, 1)
        self.assertIsNone(only.expires_at)

    def test_uptime_window_lasts_until_the_last_copy_ends(self):
        buff = _ability("shown", _effect(1, entry=True, duration=2.0, name="Shown Buff"))
        buff.execute_effect(1, self.player, self.player, self.sim)
        self.advance(1.5)
        buff.execute_effect(1, self.player, self.player, self.sim)
        self.advance(6.0)
        windows = self.sim.tracker.effect_history[(self.player.name, "Shown Buff")]
        self.assertEqual([(round(w["start"], 3), round(w["end"], 3)) for w in windows], [(0.0, 3.5)])

    def test_rotation_rules_find_a_copy_by_its_canonical_id(self):
        buff = _ability("keyed", _effect(1, entry=True, duration=2.0))
        buff.execute_effect(1, self.player, self.player, self.sim)
        self.advance(1.5)
        buff.execute_effect(1, self.player, self.player, self.sim)
        self.advance(2.5)  # only the second copy is left
        key = f"{buff.fqn}:1"
        self.assertEqual(get_caster_buff_stacks(self.player, buff_name=key), 1)
        self.assertAlmostEqual(effect_time_remaining(self.player, key, self.sim), 1.0)


class OwnTagsOnlyTests(_LoadedFight):
    """A hit carries the tags of its own effect and ability, never those of the effect that started it."""

    def assert_second_part_has_own_tags(self):
        self.advance(self.sim.current_time + 1.0)
        (tags,) = self.hit_tags("tag.test.hit")
        self.assertNotIn("tag.test.starter", tags)

    def test_effect_started_on_apply(self):
        ability = _ability(
            "chain",
            _effect(1, entry=True, tags=["tag.test.starter"], branches=[{"actions": [_call(2)], "triggers": [{"trigger": "on_apply"}]}]),
            _effect(2, tags=["tag.test.hit"], branches=[{"actions": [DAMAGE], "triggers": [{"trigger": "on_apply"}]}]),
        )
        ability.execute_effect(1, self.player, self.target, self.sim)
        self.assert_second_part_has_own_tags()

    def test_effect_started_by_a_timer(self):
        ability = _ability(
            "timed",
            _effect(1, entry=True, duration=1.0, tags=["tag.test.starter"],
                    branches=[{"actions": [_call(2)], "triggers": [{"trigger": "on_timer_expired", "delay": 1.0}]}]),
            _effect(2, tags=["tag.test.hit"], branches=[{"actions": [DAMAGE], "triggers": [{"trigger": "on_apply"}]}]),
        )
        ability.execute_effect(1, self.player, self.target, self.sim)
        self.advance(2.0)
        self.assert_second_part_has_own_tags()

    def test_proc_does_not_take_the_tags_of_the_hit_that_triggered_it(self):
        proc = _ability(
            "proc",
            _effect(1, entry=True, passive=True, tags=["tag.test.hit"], branches=[
                {"actions": [DAMAGE], "triggers": [{"trigger": "on_ability_post_activate", "tags": ["tag.test.starter"]}]}]),
            type_="passive",
        )
        proc.execute_effect(1, self.player, self.player, self.sim)
        self.sim.triggers.dispatch("on_ability_post_activate", self.sim, {
            "caster": self.player, "target": self.target, "ability_spec": "abl.test.other",
            "tags": frozenset({"tag.test.starter"}), "effect_tags": frozenset({"tag.test.starter"}),
        })
        self.assert_second_part_has_own_tags()

    def test_maddening_torrent_finisher_is_not_a_real_torrent_hit(self):
        """In logs the 1-damage finisher never adds a Dark Echo, which asks for the channel's ``_dd`` tag."""
        torrent = self.live(MADDENING_TORRENT)
        torrent.effects[1].execute_triggered_branches(
            "on_channeling_ended", self.sim, self.player, self.target, context={"is_successful": True}, ability=torrent)
        self.advance(1.0)
        (tags,) = self.hit_tags("tag.abl.sith_inquisitor.force_lightning")
        self.assertIn("tag.abl.sith_inquisitor.force_lightning_madness", tags)
        self.assertIn("tag.abl.sith_inquisitor.force_lightning", tags)
        self.assertNotIn("tag.abl.sith_inquisitor.force_lightning_madness_dd", tags)

    def test_one_step_proc_announcement_is_unchanged(self):
        """The separate 2026-12-04 rule: Searing Wave with 2 Superheated Flamethrower gives Flame Dissipation a stack."""
        self.equip(SUPERHEATED)
        self.equip(FLAME_DISSIPATION)
        superheated = self.player.passive_db["abl.bounty_hunter.skill.firebug.superheated_flame_thrower"]
        for _ in range(2):
            superheated.execute_effect(2, self.player, self.player, self.sim)
        dissipation = "abl.itm.tactical.sow.bou_tro.pow_vang.pyro_plas.dmg_sust_01"
        before = sum(e.stacks for e in self.copies(self.player, dissipation, 2))
        self.sim.triggers.dispatch("on_ability_post_activate", self.sim, {
            "caster": self.player, "target": self.target, "ability_spec": "abl.bounty_hunter.searing_wave", "tags": frozenset(),
        })
        self.assertEqual(sum(e.stacks for e in self.copies(self.player, dissipation, 2)), before + 1)


class PassiveWithDurationTests(_LoadedFight):
    """A passive effect ends when it has a duration (Contracted Defense_3 and its Vanguard version, 12 s)."""

    FQN = "abl.bounty_hunter.skill.shield_tech.mods.tier3.contracted_defense"

    def _heat_blast(self):
        self._damage("tag.abl.bounty_hunter.heat_blast_dd")

    def _damage(self, tag):
        self.sim.triggers.dispatch("on_damage_dealt", self.sim, {
            "caster": self.player, "target": self.target, "ability_spec": "abl.test.hit",
            "tags": frozenset({tag}), "damage_type": 1, "spell_type": 2,
        })

    def _stacks(self):
        return sum(e.stacks for e in self.copies(self.player, self.FQN, 2))

    def test_contracted_defense_helper_runs_out_after_12_seconds(self):
        self.equip(CONTRACTED_DEFENSE)
        self._heat_blast()
        self.assertEqual(len(self.copies(self.player, self.FQN, 3)), 1)
        self.advance(11.9)
        self._damage("tag.abl.bounty_hunter.flame_burst")
        self.assertEqual(self._stacks(), 1)
        self.advance(12.1)
        self.assertEqual(self.copies(self.player, self.FQN, 3), [])
        self._damage("tag.abl.bounty_hunter.flame_burst")
        self.assertEqual(self._stacks(), 1)

    def test_two_helpers_give_two_stacks_per_flame_burst(self):
        """17 of 17 in logs."""
        self.equip(CONTRACTED_DEFENSE)
        self._heat_blast()
        self.advance(5.0)
        self._heat_blast()
        before = self._stacks()
        self._damage("tag.abl.bounty_hunter.flame_burst")
        self.assertEqual(self._stacks(), before + 2)

    def test_passive_without_duration_stays(self):
        lasting = _ability("lasting", _effect(1, entry=True, passive=True), type_="passive")
        lasting.execute_effect(1, self.player, self.player, self.sim)
        self.advance(200.0)
        self.assertEqual(len(self.copies(self.player, lasting.fqn, 1)), 1)


if __name__ == "__main__":
    unittest.main()
