"""Heals in the engine (HealHit) with and without the ally of a healing run (docs/feature_plans/13_healing_output.md)."""

import json
import os
import random
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.swtorsim.abilities import Ability, AbilityBlueprint, Branch, Effect, _resolve_target_overrides, execute_single_action
from src.swtorsim.engine import Simulation
from src.swtorsim.entities import Ally, Dummy, Player
from src.swtorsim.events import DamageHit, IncomingAttack
from src.swtorsim.config_load import load_from_run_config
from src.swtorsim.healing_math import bonus_healing, calculate_heal, standard_healing
from src.swtorsim.requirements import validate_all
from src.swtorsim.run_config import TYPICAL_PLAYER_MAX_HEALTH, load_run_config, validate_run_config
from src.swtorsim.setup import prepare_simulation

FRIEND = {"list": [{"type": "is_friend"}]}


def heal(share=0.1, **extra):
    return {"action_type": "heal", "ints": {"spell_type": 3},
            "floats": {"standard_health_percent_min": share, "standard_health_percent_max": share}, **extra}


class TestHealHit(unittest.TestCase):
    def setUp(self):
        self.player = Player("Healer")
        self.player.level = 85
        self.player.stats = {**self.player.stats, "Critical Chance": 0.0}
        self.dummy = Dummy("Target Dummy", hp=1_000_000)
        self.player.current_target = self.dummy
        self.ally = self.player.ally = Ally()
        self.sim = Simulation(verbose=False)
        self.fired = []
        self.sim.triggers.dispatch = lambda event, sim, ctx: self.fired.append((event, ctx))

    def run_heal(self, target, action=None, context=None):
        execute_single_action(self.sim, self.player, target, action or heal(), "Test Heal", context=context)

    def healing_events(self):
        return [event for event, _ in self.fired if "healing" in event]

    def test_heal_on_the_ally(self):
        self.run_heal(self.ally)
        expected = int(0.1 * standard_healing(85) * 1.01)
        self.assertEqual(self.sim.tracker.healing_breakdown,
                         {"Test Heal": {"total_healing": expected, "hit_count": 1, "crit_count": 0, "kinds": {"heal"}}})
        self.assertEqual(self.sim.tracker.total_healing, expected)
        self.assertEqual(self.sim.tracker.total_self_healing, 0)
        self.assertEqual(self.sim.tracker.total_damage, 0)
        self.assertEqual(self.ally.hp_ratio, Ally().hp_ratio)

    def test_triggers_fire_once_in_order(self):
        self.run_heal(self.ally)
        self.assertEqual(self.healing_events(), ["on_pre_healing_dealt", "on_pre_healing_taken",
                                                 "on_healing_taken", "on_healing_dealt"])
        ctx = self.fired[-1][1]
        self.assertIs(ctx["target"], self.ally)
        self.assertIs(ctx["enemy_target"], self.dummy)

    def test_first_heal_on_the_ally_starts_the_fight(self):
        self.sim.current_time = 3.0
        self.run_heal(self.ally)
        self.assertEqual(self.sim.combat_start_time, 3.0)
        self.assertTrue(self.player.in_combat)

    def test_self_heal_is_counted_apart(self):
        self.sim.combat_start_time = 0.0
        self.run_heal(self.player)
        self.assertEqual(self.sim.tracker.total_healing, 0)
        self.assertGreater(self.sim.tracker.total_self_healing, 0)

    def test_self_heal_before_the_fight_starts_nothing_and_is_not_counted(self):
        self.run_heal(self.player)
        self.assertIsNone(self.sim.combat_start_time)
        self.assertEqual(self.sim.tracker.total_self_healing, 0)
        self.assertEqual(len(self.healing_events()), 4)

    def test_no_heal_while_the_character_is_loaded(self):
        self.sim.combat_start_time = 0.0
        self.sim.loading = True
        self.run_heal(self.player)
        self.assertEqual(self.fired, [])
        self.assertEqual(self.sim.tracker.total_self_healing, 0)

    def test_stacks_scale_the_heal(self):
        self.run_heal(self.ally, context={"stack_multiplier": 3})
        self.assertEqual(self.sim.tracker.total_healing, int(0.1 * standard_healing(85) * 1.01 * 3))

    def test_delayed_heal(self):
        self.run_heal(self.ally, heal(delay=0.5))
        self.assertEqual(self.sim.tracker.total_healing, 0)
        self.sim.run_until(1.0)
        self.assertGreater(self.sim.tracker.total_healing, 0)

    def test_enemy_is_never_healed(self):
        self.run_heal(self.dummy)
        self.assertEqual(self.fired, [])

    def test_self_heal_counts_without_an_ally(self):
        self.player.ally = None
        self.sim.combat_start_time = 0.0
        self.run_heal(self.player)
        self.assertGreater(self.sim.tracker.total_self_healing, 0)
        self.assertEqual(len(self.healing_events()), 4)

    def test_nobody_is_healed_when_there_is_no_target(self):
        self.player.ally = None
        self.run_heal(None)
        self.assertEqual(self.fired, [])

    def test_what_is_aimed_at_a_companion_only_does_nothing(self):
        self.sim.combat_start_time = 0.0
        branch = Branch(0, actions=[heal()], target_overrides=[{"type": "companion", "master": 3}])
        self.assertEqual(branch.execute(self.sim, self.player, self.player), (False, True))
        self.assertEqual(self.sim.tracker.total_self_healing, 0)

    def test_what_is_aimed_at_the_caster_and_a_companion_reaches_the_caster(self):
        overrides = [{"type": "caster"}, {"type": "companion"}]
        self.assertIs(_resolve_target_overrides(overrides, self.dummy, self.player), self.player)

    def test_is_enemy_is_true_for_the_dummy_only(self):
        for target, expected in ((self.dummy, True), (self.ally, False), (self.player, False), (None, False)):
            for negated in (False, True):
                conditions = {"list": [{"id": "1", "type": "is_enemy", "negated": negated}], "logic": {"condition": "1"}}
                result = validate_all(conditions, self.player, target, sim=self.sim)
                self.assertEqual(bool(result), expected != negated, (target, negated))

    def test_friend_conditions_ask_about_the_target(self):
        for cond_type in ("is_friend", "is_party_member"):
            for target, expected in ((self.dummy, False), (self.ally, True), (self.player, True)):
                for negated in (False, True):
                    conditions = {"list": [{"id": "1", "type": cond_type, "negated": negated}], "logic": {"condition": "1"}}
                    result = validate_all(conditions, self.player, target, sim=self.sim)
                    self.assertEqual(bool(result), expected != negated, (cond_type, target, negated))

    def test_only_a_debuff_on_the_enemy_starts_the_fight(self):
        debuff = Effect(1, True, duration=10.0, slot_type="conSlotEffectNegative")
        self.assertTrue(debuff._starts_combat(self.sim, self.player, self.dummy))
        self.assertFalse(debuff._starts_combat(self.sim, self.player, self.ally))
        self.assertFalse(debuff._starts_combat(self.sim, self.player, self.player))


class TestAbsorbBubbles(unittest.TestCase):
    """Bubbles count at full size when they go up, apart from heals and damage."""

    TAG = "tag.test.barrier"

    def setUp(self):
        self.player = Player("Healer")
        self.player.level = 85
        self.dummy = Dummy("Target Dummy", hp=1_000_000)
        self.player.current_target = self.dummy
        self.ally = self.player.ally = Ally()
        self.sim = Simulation(verbose=False)
        self.sim.combat_start_time = 0.0
        self.size = round(0.134 * standard_healing(85) + 2.68 * bonus_healing(self.player, 3))

    def bubble(self, number=2, by_tag=False, floats=None):
        floats = floats or {"amount_percent": 1.0, "standard_health_percent_min": 0.134,
                            "standard_health_percent_max": 0.134, "healing_power_coefficient": 2.68}
        stack = {"nr_occurances": 1, "is_by_tag": by_tag, "relevant_tags": self.TAG if by_tag else None}
        return Effect.from_dict({
            "number": number, "name": "Barrier", "duration": 30.0, "tags": [self.TAG], "stack_charge": stack,
            "slot_type": "conSlotEffectPositive",
            "branches": [{"index": 1, "triggers": [{"trigger": "on_pre_damage_taken"}],
                          "actions": [{"action_type": "absorb_damage", "ints": {"spell_type": 3}, "floats": floats}]}],
        })

    def apply(self, target, effect=None):
        ability = Ability(AbilityBlueprint(fqn="abl.test.barrier", name="Test Barrier", type="active",
                                           energy_cost=0.0, base_gcd=1.5, cooldown=0.0))
        (effect or self.bubble()).execute(self.sim, self.player, target, ability=ability)

    def row(self, count, replaced=0):
        return {"Barrier": {"total_absorb": count * self.size, "count": count, "replaced": replaced}}

    def test_ally_and_player_are_kept_apart_from_each_other_and_from_heals(self):
        self.apply(self.ally)
        self.assertEqual(self.sim.tracker.absorb_breakdown, self.row(1))
        self.assertEqual(self.sim.tracker.self_absorb_breakdown, {})
        self.apply(self.player)
        self.assertEqual(self.sim.tracker.self_absorb_breakdown, self.row(1))
        tracker = self.sim.tracker
        self.assertEqual((tracker.total_absorb, tracker.total_self_absorb), (self.size, self.size))
        self.assertEqual((tracker.total_healing, tracker.total_self_healing, tracker.total_damage), (0, 0, 0))

    def test_replaced_early_counts_both_in_full(self):
        self.apply(self.ally)
        self.sim.current_time = 10.0
        self.apply(self.ally)
        self.assertEqual(self.sim.tracker.absorb_breakdown, self.row(2, replaced=1))

    def test_a_bubble_that_ran_out_was_not_replaced(self):
        self.apply(self.ally)
        self.sim.run_until(31.0)
        self.apply(self.ally)
        self.assertEqual(self.sim.tracker.absorb_breakdown, self.row(2))

    def test_two_bubbles_of_one_cast_that_share_a_tag_count_once(self):
        self.apply(self.ally, self.bubble(2, by_tag=True))
        self.apply(self.ally, self.bubble(9, by_tag=True))
        self.assertEqual(self.sim.tracker.absorb_breakdown, self.row(1))
        self.assertEqual(self.sim.tracker.total_absorb, self.size)

    def test_the_live_effect_holds_the_size(self):
        self.apply(self.ally)
        self.assertEqual([e.absorb_pool for e in self.ally.effects.values()], [self.size])

    def test_a_bubble_from_before_the_fight_is_not_counted_as_replaced(self):
        self.sim.combat_start_time = None
        self.apply(self.ally)
        self.sim.combat_start_time = 0.0
        self.apply(self.ally)
        self.assertEqual(self.sim.tracker.absorb_breakdown, self.row(1))

    def test_hits_on_the_owner_do_not_count_the_bubble_again(self):
        self.apply(self.player)
        for _ in range(3):
            IncomingAttack(self.dummy, self.player, 0.0).resolve(self.sim)
        self.assertEqual(self.sim.tracker.self_absorb_breakdown, self.row(1))

    def test_what_is_not_counted(self):
        self.apply(self.dummy)
        self.apply(self.player, self.bubble(floats={"amount_percent": 0.25}))  # Saber Ward: a share of each hit
        self.sim.combat_start_time = None
        self.apply(self.ally)  # before the fight
        self.assertIsNone(self.sim.combat_start_time)
        self.assertEqual((self.sim.tracker.absorb_breakdown, self.sim.tracker.self_absorb_breakdown), ({}, {}))


class TestLeechHit(unittest.TestCase):
    """A damage hit that heals its caster for a share of the damage."""

    def setUp(self):
        self.player = Player("Leecher")
        self.dummy = self.player.current_target = Dummy("Target Dummy", hp=1_000_000)
        self.player.ally = Ally()
        self.sim = Simulation(verbose=False)
        self.fired = []
        self.sim.triggers.dispatch = lambda event, sim, ctx: self.fired.append((event, ctx))

    def hit(self, share=0.5, damage=1001, crit=True):
        action = {"action_type": "damage", "attack_type": 3, "spell_type": 3, "damage_type": 4,
                  "health_steal_percent": share}
        with patch("src.swtorsim.events.calculate_hit", return_value=(damage, crit)):
            DamageHit(self.player, self.dummy, action, "Test Leech").resolve(self.sim)

    def test_heals_the_caster_before_the_damage_and_never_crits(self):
        self.hit()
        tracker = self.sim.tracker
        self.assertEqual(tracker.self_healing_breakdown,
                         {"Test Leech": {"total_healing": 500, "hit_count": 1, "crit_count": 0, "kinds": {"leech"}}})
        self.assertEqual((tracker.total_damage, tracker.total_healing), (1001, 0))
        events = [event for event, _ in self.fired]
        self.assertEqual(events.count("on_healing_taken"), 1)
        self.assertLess(events.index("on_healing_taken"), events.index("on_damage_taken"))
        healed = next(ctx for event, ctx in self.fired if event == "on_healing_taken")
        self.assertIs(healed["target"], self.player)
        self.assertFalse(healed["is_crit"])

    def test_hit_without_leech_heals_nothing(self):
        self.hit(share=0.0)
        self.assertEqual(self.sim.tracker.total_self_healing, 0)

    def test_leeches_without_an_ally(self):
        self.player.ally = None
        self.hit()
        self.assertEqual(self.sim.tracker.total_self_healing, 500)


class TestPlayerMaxHealth(unittest.TestCase):
    """The run config's player_max_health sizes heals that are a share of max health."""

    CONFIG = "data/run_config/Hatred.json"

    def load(self, **fields):
        with open(self.CONFIG, encoding="utf-8") as source:
            raw = {**json.load(source), **fields}
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "config.json")
            with open(path, "w", encoding="utf-8") as target:
                json.dump(raw, target)
            return load_run_config(path)

    def test_default_and_saved_value(self):
        self.assertEqual(self.load().player_max_health, TYPICAL_PLAYER_MAX_HEALTH)
        self.assertEqual(self.load(player_max_health=650000).player_max_health, 650000)

    def test_zero_is_refused(self):
        with self.assertRaisesRegex(ValueError, "player_max_health"):
            validate_run_config(self.load(player_max_health=0))

    def test_reaches_the_player_and_the_heal(self):
        config = self.load(player_max_health=650000)
        inputs = load_from_run_config(config)
        args = (inputs.rotation_config, inputs.stats_config, inputs.loadout_blueprints, 1000, inputs.debuff_module)
        for kwargs, expected in (({"config": config}, 650000), ({"player_max_health": 500000}, 500000),
                                 ({}, TYPICAL_PLAYER_MAX_HEALTH)):
            sim, player, _ = prepare_simulation(*args, verbose=False, **kwargs)
            self.assertEqual((player.max_hp, player.hp), (expected, expected))
            self.assertEqual(sim.tracker.total_self_healing, 0)
            share = {"action_type": "heal", "floats": {"amount_percent": 0.1}}
            self.assertEqual(calculate_heal(player, player, share).amount, int(0.1 * expected * 1.01))


class TestTargeting(unittest.TestCase):
    def setUp(self):
        self.player = Player("Healer")
        self.dummy = self.player.current_target = Dummy("Target Dummy", hp=1000)
        self.ally = self.player.ally = Ally()

    def cast_target(self, rule, target=None):
        ability = SimpleNamespace(targets_enemy=rule == "attackable", blueprint=SimpleNamespace(target_rule=rule))
        return Ability.cast_target(ability, self.player, target or self.dummy)

    def test_cast_target(self):
        self.assertIs(self.cast_target("friendly"), self.ally)
        self.assertIs(self.cast_target("friendly", self.player), self.player)
        self.assertIs(self.cast_target("self"), self.player)
        self.assertIs(self.cast_target("ground"), self.player)
        self.assertIs(self.cast_target("attackable"), self.dummy)
        self.player.ally = None
        self.assertIs(self.cast_target("friendly"), self.player)

    def test_enemy_only_abilities_refuse_the_caster_and_the_ally(self):
        def refused(rule, target):
            ability = SimpleNamespace(blueprint=SimpleNamespace(target_rule=rule))
            return Ability.aimed_at_wrong_target(ability, self.player, target)

        self.assertEqual([refused("attackable", t) for t in (self.dummy, self.player, self.ally, None)], [False, True, True, False])
        for rule in ("self", "friendly", "ground", "any", None):
            self.assertFalse(refused(rule, self.player), rule)

    def test_area_for_friends_finds_the_ally_and_other_areas_the_enemy(self):
        sphere = [{"type": "aoe_sphere"}]
        self.assertIs(_resolve_target_overrides(sphere, self.player, self.player, None, FRIEND), self.ally)
        negated = {"list": [{"type": "is_friend", "negated": True}]}
        for conditions in (None, negated):
            context = {"enemy_target": self.ally}  # as a friendly cast leaves it
            self.assertIs(_resolve_target_overrides(sphere, self.ally, self.player, context, conditions), self.dummy)
        self.player.ally = None
        self.assertIs(_resolve_target_overrides(sphere, self.player, self.player, None, FRIEND), self.dummy)


if __name__ == "__main__":
    unittest.main()
