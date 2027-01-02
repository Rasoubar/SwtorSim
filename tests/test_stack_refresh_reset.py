"""Unit tests: stack count behavior on Entity.apply_effect refresh."""

import unittest

from src.swtorsim.abilities import Ability, AbilityBlueprint
from src.swtorsim.engine import Simulation
from src.swtorsim.entities import Dummy, Player


def _make_ability(
    fqn: str,
    initial: int,
    maximum: int,
    scales: bool,
    *,
    duration: float = 18.0,
    tags=None,
    is_by_tag: bool = False,
    relevant_tags=None,
    slot_type: str | None = None,
) -> Ability:
    sc = {
        "initial": initial,
        "max": maximum,
        "nr_occurances": 1,
        "scales_with_stack_charge": scales,
        "is_by_tag": is_by_tag,
    }
    if relevant_tags is not None:
        sc["relevant_tags"] = relevant_tags
    effect_dict = {
        "number": 1,
        "entry": True,
        "name": fqn.split(".")[-1],
        "duration": duration,
        "tags": list(tags or []),
        "stack_charge": sc,
        "branches": [],
    }
    if slot_type is not None:
        effect_dict["slot_type"] = slot_type
    bp = AbilityBlueprint.from_dict({
        "fqn": fqn,
        "name": fqn.split(".")[-1],
        "type": "active",
        "effects": [effect_dict],
    })
    return Ability(bp)


class StackRefreshResetTests(unittest.TestCase):
    """Verifies countdown charge-pool effects reset to initial_stacks on refresh while accumulating effects increment."""

    def test_countdown_pool_resets_to_initial_stacks_on_refresh(self):
        sim = Simulation(verbose=False, seed=1)
        player = Player("sorcerer")
        target = Dummy("Target Dummy", hp=1_000_000)
        ability = _make_ability("abl.test.countdown_pool", initial=6, maximum=6, scales=True)

        ability.execute_effect(1, player, target, sim)
        eff = target.effects.get("abl.test.countdown_pool:1")
        self.assertEqual(eff.stacks, 6)

        eff.modify_stacks(-4)
        self.assertEqual(eff.stacks, 2)

        ability.execute_effect(1, player, target, sim)
        refreshed = target.effects.get("abl.test.countdown_pool:1")
        self.assertEqual(refreshed.stacks, 6)

    def test_accumulating_stack_effect_increments_on_refresh(self):
        sim = Simulation(verbose=False, seed=1)
        player = Player("sorcerer")
        target = Dummy("Target Dummy", hp=1_000_000)
        ability = _make_ability("abl.test.accumulating", initial=1, maximum=3, scales=True)

        ability.execute_effect(1, player, target, sim)
        self.assertEqual(target.effects.get("abl.test.accumulating:1").stacks, 1)

        ability.execute_effect(1, player, target, sim)
        self.assertEqual(target.effects.get("abl.test.accumulating:1").stacks, 2)

        ability.execute_effect(1, player, target, sim)
        self.assertEqual(target.effects.get("abl.test.accumulating:1").stacks, 3)

    def test_is_by_tag_ignores_non_by_tag_effect(self):
        # e.g. Demolish (is_by_tag=True) must not drop or inherit expiry from affliction:6 (is_by_tag=False).
        sim = Simulation(verbose=False, seed=1)
        player = Player("sorcerer")
        target = Dummy("Target Dummy", hp=1_000_000)
        shared_tag = "tag.test.shared_dot"
        non_by_tag = _make_ability(
            "abl.test.non_by_tag", initial=6, maximum=6, scales=True, duration=18.0, tags=[shared_tag], is_by_tag=False
        )
        by_tag = _make_ability(
            "abl.test.by_tag", initial=1, maximum=1, scales=False, duration=6.0, tags=[shared_tag], is_by_tag=True, relevant_tags=shared_tag
        )

        non_by_tag.execute_effect(1, player, target, sim)
        by_tag.execute_effect(1, player, target, sim)

        self.assertIsNotNone(target.effects.get("abl.test.non_by_tag:1"))
        applied = target.effects.get("abl.test.by_tag:1")
        self.assertIsNotNone(applied)
        self.assertAlmostEqual(applied.expires_at, 6.0, places=3)

    def test_is_by_tag_replaces_other_by_tag_effect_with_own_expiry(self):
        sim = Simulation(verbose=False, seed=1)
        player = Player("sorcerer")
        target = Dummy("Target Dummy", hp=1_000_000)
        shared_tag = "tag.test.shared_dot"
        first = _make_ability(
            "abl.test.first", initial=1, maximum=1, scales=False, duration=18.0, tags=[shared_tag], is_by_tag=True, relevant_tags=shared_tag
        )
        second = _make_ability(
            "abl.test.second", initial=1, maximum=1, scales=False, duration=6.0, tags=[shared_tag], is_by_tag=True, relevant_tags=shared_tag
        )

        first.execute_effect(1, player, target, sim)
        second.execute_effect(1, player, target, sim)

        self.assertIsNone(target.effects.get("abl.test.first:1"))
        applied = target.effects.get("abl.test.second:1")
        self.assertIsNotNone(applied)
        self.assertAlmostEqual(applied.expires_at, 6.0, places=3)

    def _switch(self, first_args, second_args, first_uses):
        """Stacks of the second effect after it replaces the first one, which was applied ``first_uses`` times."""
        sim = Simulation(verbose=False, seed=1)
        player = Player("assassin")
        tag = "tag.test.shared_charge"
        common = dict(scales=True, duration=15.0, tags=[tag], is_by_tag=True, relevant_tags=tag,
                      slot_type="conSlotEffectPositive")
        first = _make_ability("abl.test.first", *first_args, **common)
        second = _make_ability("abl.test.second", *second_args, **common)
        for _ in range(first_uses):
            first.execute_effect(1, player, player, sim)
        second.execute_effect(1, player, player, sim)
        self.assertNotIn("abl.test.first:1", player.effects)
        return player.effects["abl.test.second:1"].stacks

    def test_by_tag_replacement_counts_on_from_the_old_stacks(self):
        # Voltage of Lacerate and of Voltaic Slash (1 of 2), and a longer pool to see that exactly one is added.
        self.assertEqual(self._switch((1, 2), (1, 2), first_uses=1), 2)
        self.assertEqual(self._switch((1, 2), (1, 2), first_uses=2), 2)
        self.assertEqual(self._switch((1, 5), (1, 5), first_uses=3), 4)

    def test_by_tag_replacement_with_a_full_pool(self):
        # Dark Protection: Stealth starts at 4 of 4, Harnessed Darkness at 1 of 4.
        self.assertEqual(self._switch((4, 4), (1, 4), first_uses=1), 4)
        self.assertEqual(self._switch((1, 4), (4, 4), first_uses=2), 4)

    def test_by_tag_replacement_of_an_effect_without_stacks_starts_fresh(self):
        self.assertEqual(self._switch((1, 1), (1, 3), first_uses=1), 1)

    def test_is_by_tag_replaces_same_slot_non_by_tag_effect(self):
        # e.g. Virulence Corrosive Dart Eff 2 (is_by_tag=True, conSlotEffectNegative) replaces its 5s linger
        # Eff 5 (is_by_tag=False, conSlotEffectNegative) sharing tag.abl.agent.corrosive_dart_dupe.
        sim = Simulation(verbose=False, seed=1)
        player = Player("sniper")
        target = Dummy("Target Dummy", hp=1_000_000)
        shared_tag = "tag.abl.agent.corrosive_dart_dupe"
        linger = _make_ability(
            "abl.test.linger",
            initial=1,
            maximum=1,
            scales=False,
            duration=5.0,
            tags=[shared_tag],
            is_by_tag=False,
            slot_type="conSlotEffectNegative",
        )
        full_dot = _make_ability(
            "abl.test.full_dot",
            initial=1,
            maximum=1,
            scales=False,
            duration=18.0,
            tags=[shared_tag],
            is_by_tag=True,
            relevant_tags=shared_tag,
            slot_type="conSlotEffectNegative",
        )

        linger.execute_effect(1, player, target, sim)
        self.assertIsNotNone(target.effects.get("abl.test.linger:1"))

        full_dot.execute_effect(1, player, target, sim)
        self.assertIsNone(target.effects.get("abl.test.linger:1"))
        applied = target.effects.get("abl.test.full_dot:1")
        self.assertIsNotNone(applied)
        self.assertAlmostEqual(applied.expires_at, 18.0, places=3)

    def test_is_by_tag_skips_different_slot_type(self):
        # e.g. Demolish / Crushing Darkness (conSlotEffectNegative) must not replace 6-charge hidden trackers
        # like affliction:6 / demolish:5 / crushing_darkness:4 (conSlotEffectOther).
        sim = Simulation(verbose=False, seed=1)
        player = Player("sorcerer")
        target = Dummy("Target Dummy", hp=1_000_000)
        shared_tag = "tag.abl.sith_inquisitor.demolish_and_crushing_darkness_shared_dot"
        tracker = _make_ability(
            "abl.test.charge_tracker",
            initial=6,
            maximum=6,
            scales=True,
            duration=18.0,
            tags=[shared_tag],
            is_by_tag=False,
            slot_type="conSlotEffectOther",
        )
        debuff = _make_ability(
            "abl.test.crushed_dot",
            initial=1,
            maximum=1,
            scales=False,
            duration=6.0,
            tags=[shared_tag],
            is_by_tag=True,
            relevant_tags=shared_tag,
            slot_type="conSlotEffectNegative",
        )

        tracker.execute_effect(1, player, target, sim)
        debuff.execute_effect(1, player, target, sim)

        self.assertIsNotNone(target.effects.get("abl.test.charge_tracker:1"))
        applied = target.effects.get("abl.test.crushed_dot:1")
        self.assertIsNotNone(applied)
        self.assertAlmostEqual(applied.expires_at, 6.0, places=3)

    def test_same_effect_refresh_preserves_trigger_subscription_order(self):
        # Refreshing an active effect must keep its listeners in their original application position
        # rather than unsubscribing and appending them behind newer effects.
        sim = Simulation(verbose=False, seed=1)
        player = Player("powertech")

        def _make_buff(fqn: str) -> Ability:
            bp = AbilityBlueprint.from_dict({
                "fqn": fqn,
                "name": fqn.split(".")[-1],
                "type": "active",
                "effects": [{
                    "number": 1,
                    "entry": True,
                    "name": fqn.split(".")[-1],
                    "duration": 30.0,
                    "stack_charge": {"initial": 1, "max": 5, "nr_occurances": 1},
                    "branches": [{
                        "index": 1,
                        "triggers": [{"trigger": "on_ability_post_activate"}],
                        "actions": [],
                    }],
                }],
            })
            return Ability(bp)

        first = _make_buff("abl.test.first_buff")
        second = _make_buff("abl.test.second_buff")

        first.execute_effect(1, player, player, sim)
        second.execute_effect(1, player, player, sim)

        # Refreshing `first` after `second` is applied must not move `first` behind `second`.
        first.execute_effect(1, player, player, sim)

        owners = [sub["owner_id"] for sub in sim.triggers._listeners.get("on_ability_post_activate", [])]
        self.assertEqual(
            owners,
            [f"{id(player)}:abl.test.first_buff:1", f"{id(player)}:abl.test.second_buff:1"],
        )


if __name__ == "__main__":
    unittest.main()
