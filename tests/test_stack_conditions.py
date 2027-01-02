import unittest
from pathlib import Path
from src.swtorsim.abilities import Ability, AbilityBlueprint
from src.swtorsim.effects import ActiveEffect, ActiveChannel
from src.swtorsim.engine import Simulation
from src.swtorsim.entities import Dummy, Player
from src.swtorsim.requirements import validate_all, get_entity_effect_stacks


class StackAndTargetConditionsTests(unittest.TestCase):
    def setUp(self):
        self.base_parsed_dir = Path(__file__).resolve().parent.parent / "data" / "extractor" / "parsed"
        self.player = Player(name="TestPlayer", abilities={}, passives={})
        self.dummy = Dummy(name="TestDummy", hp=1_000_000)
        self.sim = Simulation()
        self.player._sim_ref = self.sim
        self.player.current_target = self.dummy

    def test_if_stack_charge_using_force_barrier_and_supercharge(self):
        """Loads actual Force Barrier and Supercharge blueprints to test if_stack_charge exact-tier matching."""
        fb_path = self.base_parsed_dir / "abl" / "jedi_consular" / "force_barrier.json"
        fb_bp = AbilityBlueprint.from_file(fb_path)
        fb_abl = Ability(fb_bp)

        # Force Barrier Effect 1 defines branches 9-12 for stacks 1-4 on_pre_remove
        eff_1 = fb_abl.effects.get(1)
        self.assertIsNotNone(eff_1)

        branches_by_index = {b.index: b for b in eff_1.branches}
        b9 = branches_by_index.get(9)   # count: 1
        b10 = branches_by_index.get(10) # count: 2
        b11 = branches_by_index.get(11) # count: 3
        b12 = branches_by_index.get(12) # count: 4

        self.assertIsNotNone(b9)
        self.assertIsNotNone(b11)

        # Scenario A: Channel expired at exactly 3 stacks
        ctx_3 = {"stack_multiplier": 3, "current_stacks": 3}
        self.assertFalse(validate_all(b9.conditions, self.player, self.dummy, sim=self.sim, context=ctx_3))
        self.assertFalse(validate_all(b10.conditions, self.player, self.dummy, sim=self.sim, context=ctx_3))
        self.assertTrue(validate_all(b11.conditions, self.player, self.dummy, sim=self.sim, context=ctx_3))
        self.assertFalse(validate_all(b12.conditions, self.player, self.dummy, sim=self.sim, context=ctx_3))

        # Scenario B: Channel expired at 1 stack
        ctx_1 = {"stack_multiplier": 1, "current_stacks": 1}
        self.assertTrue(validate_all(b9.conditions, self.player, self.dummy, sim=self.sim, context=ctx_1))
        self.assertFalse(validate_all(b11.conditions, self.player, self.dummy, sim=self.sim, context=ctx_1))

        # Test Supercharge: find the branch with if_stack_charge count: 10
        sc_path = self.base_parsed_dir / "abl" / "bounty_hunter" / "supercharge.json"
        sc_bp = AbilityBlueprint.from_file(sc_path)
        sc_abl = Ability(sc_bp)
        sc_branch = next(
            b for eff in sc_abl.effects.values() for b in eff.branches
            if any(c.get("type") == "if_stack_charge" for c in (b.conditions or {}).get("list", []))
        )

        self.assertFalse(validate_all(sc_branch.conditions, self.player, self.dummy, sim=self.sim, context={"current_stacks": 9}))
        self.assertTrue(validate_all(sc_branch.conditions, self.player, self.dummy, sim=self.sim, context={"current_stacks": 10}))

    def test_has_effect_at_stack_charge_count_using_shoulder_cannon(self):
        """Loads actual Shoulder Cannon AP blueprint to test comparison-based stack checks on external buffs."""
        sc_path = self.base_parsed_dir / "abl" / "bounty_hunter" / "skill" / "advanced_prototype" / "shoulder_cannon_ap.json"
        sc_bp = AbilityBlueprint.from_file(sc_path)
        sc_abl = Ability(sc_bp)

        eff_1 = sc_abl.effects.get(1)
        self.assertIsNotNone(eff_1)

        branches = {b.index: b for b in eff_1.branches}
        b_gt5 = branches.get(2)  # gt 5
        b_eq5 = branches.get(3)  # eq 5
        b_eq4 = branches.get(4)  # eq 4
        b_eq3 = branches.get(5)  # eq 3

        # Apply Shoulder Cannon charges buff on player with 4 stacks
        charges_buff = ActiveEffect(
            name="Shoulder Cannon Charges",
            fqn="abl.bounty_hunter.shoulder_cannon_buff",
            tags=["tag.abl.bounty_hunter.shoulder_cannon_charges"],
            stacks=4,
        )
        self.player.effects["shoulder_cannon_buff"] = charges_buff

        # With 4 stacks:
        self.assertFalse(validate_all(b_gt5.conditions, self.player, self.dummy, sim=self.sim))
        self.assertFalse(validate_all(b_eq5.conditions, self.player, self.dummy, sim=self.sim))
        self.assertTrue(validate_all(b_eq4.conditions, self.player, self.dummy, sim=self.sim))
        self.assertFalse(validate_all(b_eq3.conditions, self.player, self.dummy, sim=self.sim))

        # Mutate to 7 stacks (loaded via talents):
        charges_buff.stacks = 7

        # With 7 stacks:
        self.assertTrue(validate_all(b_gt5.conditions, self.player, self.dummy, sim=self.sim))
        self.assertFalse(validate_all(b_eq5.conditions, self.player, self.dummy, sim=self.sim))
        self.assertFalse(validate_all(b_eq4.conditions, self.player, self.dummy, sim=self.sim))

    def test_is_target_caster_using_ballistic_shield(self):
        """Loads actual Ballistic Shield blueprint to test self-targeting vs enemy checks."""
        # Ballistic Shield Effect 7: requires Defensive Safeguards utility talent, checks is_target_caster == True
        bs_path = self.base_parsed_dir / "abl" / "agent" / "ballistic_shield.json"
        bs_bp = AbilityBlueprint.from_file(bs_path)
        bs_abl = Ability(bs_bp)
        eff_7 = bs_abl.effects.get(7)
        self.assertIsNotNone(eff_7)

        # Grant talent requirement so is_target_caster condition drives the boolean result
        self.player.passive_blueprints["tal.agent.skill.utility.defensive_safeguards"] = True

        # Targeting player (self) -> True
        self.assertTrue(validate_all(eff_7.conditions, self.player, self.player, sim=self.sim))

        # Targeting dummy (enemy) -> False
        self.assertFalse(validate_all(eff_7.conditions, self.player, self.dummy, sim=self.sim))

    def test_is_casting_using_take_cover_and_infiltrate(self):
        """Loads actual Take Cover and Infiltrate blueprints to test active channel/cast invariants."""
        # Infiltrate: is_casting: false (negated: true) for target; also requires out of combat
        inf_path = self.base_parsed_dir / "abl" / "agent" / "infiltrate.json"
        inf_bp = AbilityBlueprint.from_file(inf_path)
        inf_abl = Ability(inf_bp)
        inf_conds = inf_abl.effects[1].branches[0].conditions

        # Take Cover: checks is_casting for specific ability "abl.agent.snipe"
        tc_path = self.base_parsed_dir / "abl" / "state" / "take_cover.json"
        tc_bp = AbilityBlueprint.from_file(tc_path)
        tc_abl = Ability(tc_bp)
        tc_branch = next(
            b for eff in tc_abl.effects.values() for b in eff.branches
            if any(c.get("type") == "is_casting" and c.get("ability_spec") == "abl.agent.snipe" for c in (b.conditions or {}).get("list", []))
        )
        snipe_cond_item = next(c for c in tc_branch.conditions["list"] if c.get("ability_spec") == "abl.agent.snipe")
        snipe_cond = {"list": [snipe_cond_item], "logic": {"condition": snipe_cond_item["id"]}}

        # State 1: Idle out-of-combat (not casting)
        self.player.in_combat = False
        self.player.active_channel = None
        self.player.is_channeling = False

        # Infiltrate allows stealth because target is NOT casting
        self.assertTrue(validate_all(inf_conds, self.player, self.player, sim=self.sim))
        # Take Cover snipe bonus is False because player is NOT casting snipe
        self.assertFalse(validate_all(snipe_cond, self.player, self.dummy, sim=self.sim))

        # State 2: Actively channeling Snipe
        snipe_mock_bp = AbilityBlueprint(
            name="Snipe",
            fqn="abl.agent.snipe",
            type="active",
            cooldown=0.0,
            base_gcd=1.5,
            energy_cost=20.0,
            triggers_gcd=True,
            entry_effect_ids=[],
        )
        channel = ActiveChannel(
            name="Snipe",
            total_ticks=1,
            tick_interval=1.5,
            tick_cost=0.0,
            ability=Ability(snipe_mock_bp),
            duration=1.5,
            caster=self.player,
            target=self.dummy,
        )
        self.player.active_channel = channel
        self.player.is_channeling = True

        # Infiltrate now rejects because target IS casting
        self.assertFalse(validate_all(inf_conds, self.player, self.player, sim=self.sim))
        # Take Cover snipe condition now evaluates to True!
        self.assertTrue(validate_all(snipe_cond, self.player, self.dummy, sim=self.sim))


if __name__ == "__main__":
    unittest.main()
