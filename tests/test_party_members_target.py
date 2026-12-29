# tests/test_party_members_target.py
import sys
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from src.swtorsim.abilities import (
    Ability,
    AbilityBlueprint,
    Effect,
    Branch,
    _resolve_target_overrides,
)
from src.swtorsim.entities import Player, Dummy
from src.swtorsim.engine import Simulation
from src.swtorsim.events import ApplyDamageLand


class PartyMembersTargetTests(unittest.TestCase):
    """Verifies that party_members target override routes to party (caster in solo)
    and that ally-only buffs like Entertainer do not buff the caster or enemy dummy.
    """

    def setUp(self):
        self.sim = Simulation()
        self.sim.current_time = 0.0

        self.player = Player("TestHero", abilities={}, passives={})
        self.player.level = 80
        self.player.base_stats["Mastery"] = 10000.0
        self.player.base_stats["Power"] = 5000.0
        self.player.base_stats["Tech Power"] = 4000.0
        self.player.base_stats["Standard_health"] = 10000.0
        self.player.base_stats["Main_hand_min"] = 1000.0
        self.player.base_stats["Main_hand_max"] = 1000.0
        self.player.recalculate_stats()

        self.dummy = Dummy("TargetDummy", hp=100000)
        self.player.current_target = self.dummy

        # Locate entertainer.json
        cand1 = ROOT / "data" / "extractor" / "parsed" / "abl" / "itm" / "legendary" / "generic" / "healer" / "entertainer.json"
        cand2 = ROOT.parent / "data" / "parsed" / "abl" / "itm" / "legendary" / "generic" / "healer" / "entertainer.json"
        self.entertainer_path = cand1 if cand1.exists() else cand2

    def test_party_members_resolves_to_caster_in_solo(self):
        """party_members target override resolves to caster in solo sim instead of enemy target."""
        overrides = [{"type": "party_members"}]
        resolved = _resolve_target_overrides(overrides, self.dummy, self.player)
        self.assertIs(resolved, self.player)

    def test_entertainer_does_not_buff_player_or_dummy(self):
        """Entertainer legendary item filters out caster via NOT is_target_caster and does not buff dummy."""
        bp = AbilityBlueprint.from_file(self.entertainer_path)
        abl = Ability(bp)
        self.player.passive_db[abl.fqn] = abl
        abl.execute_effect(1, self.player, self.player, self.sim)

        # Trigger on_enter_combat
        self.sim.triggers.dispatch(
            "on_enter_combat",
            self.sim,
            {"caster": self.player, "target": self.dummy, "actor": self.player},
        )

        # Player must NOT receive the buff (caster is filtered out by NOT is_target_caster)
        self.assertNotIn("Entertainer Bonus", self.player.effects)
        # Dummy must NOT receive the buff
        self.assertNotIn("Entertainer Bonus", self.dummy.effects)

    def test_entertainer_buffs_ally_when_target_is_not_caster(self):
        """When an actual ally is targeted, Effect 2 condition passes and ally receives the buff."""
        ally = Player("AllyHero", abilities={}, passives={})
        ally.base_stats["Mastery"] = 10000.0
        ally.recalculate_stats()

        bp = AbilityBlueprint.from_file(self.entertainer_path)
        abl = Ability(bp)

        # Execute Effect 2 with caster=player, target=ally
        abl.execute_effect(2, self.player, ally, self.sim)

        self.assertIn("Entertainer Bonus", ally.effects)
        self.assertNotIn("Entertainer Bonus", self.player.effects)

    def test_aggressive_ability_enters_combat_when_it_lands(self):
        """An aggressive press alone does not enter combat; its first landed damage does."""
        bp = AbilityBlueprint(
            fqn="abl.test.attack",
            name="Strike",
            type="active",
            energy_cost=0.0,
            base_gcd=1.5,
            cooldown=0.0,
            tags=["tag.abl.utility.aggressive_action"],
            effects={},
        )
        abl = Ability(bp)

        branch = Branch(0, triggers=[{"trigger": "on_enter_combat"}], actions=[])
        self.sim.triggers.subscribe("test_sub", abl, branch, self.player, self.player)

        self.assertFalse(self.player.in_combat)
        abl.cast(self.player, self.dummy, self.sim)
        self.assertFalse(self.player.in_combat)

        ApplyDamageLand(self.player, self.dummy, 100, False, "Strike").resolve(self.sim)
        self.assertTrue(self.player.in_combat)


if __name__ == "__main__":
    unittest.main()
