import json
import unittest
from pathlib import Path

from src.swtorsim.abilities import Ability, AbilityBlueprint
from src.swtorsim.engine import Simulation
from src.swtorsim.entities import Player, Dummy
from src.swtorsim.combat_math import handle_caster_buffs


class TestQuickEscalationTactical(unittest.TestCase):
    def setUp(self):
        # Load tactical blueprint
        tactical_path = Path("data/extractor/parsed/abl/itm/tactical/sow/inq_con/sin_shad/hat_sen/dps_burst_01.json")
        self.tactical_data = json.loads(tactical_path.read_text(encoding="utf-8"))
        self.tactical_bp = AbilityBlueprint.from_dict(self.tactical_data)
        self.tactical_abl = Ability(self.tactical_bp)

        # Load Leeching Strike blueprint
        ls_path = Path("data/extractor/parsed/abl/sith_inquisitor/skill/hatred/leeching_strike.json")
        self.ls_data = json.loads(ls_path.read_text(encoding="utf-8"))
        self.ls_bp = AbilityBlueprint.from_dict(self.ls_data)
        self.ls_abl = Ability(self.ls_bp)

        self.sim = Simulation()
        self.player = Player(name="HatredSin")
        self.player.stats = {"Melee Critical Chance": 0.10}
        self.dummy = Dummy(name="TargetDummy", hp=1000000)

        self.player.ability_db[self.ls_abl.fqn] = self.ls_abl
        self.player.ability_db[self.ls_abl.name] = self.ls_abl

        # Apply tactical passive entry effect
        for entry_id in self.tactical_abl.entry_effect_ids:
            self.tactical_abl.execute_effect(entry_id, self.player, self.player, self.sim)

    def _calc_leeching_strike_crit_bonus(self) -> float:
        buckets = {}
        modifiers = {"bonus_crit_chance": 0.0, "bonus_crit_modifier": 0.0, "bonus_armor_pen": 0.0}
        handle_caster_buffs(
            caster=self.player,
            target=self.dummy,
            action_tags=self.ls_abl.tags,
            ability_fqn=self.ls_abl.fqn,
            attack_type=1,  # Melee
            damage_type=5,
            buckets=buckets,
            modifiers=modifiers,
        )
        return modifiers["bonus_crit_chance"]

    def _get_hungering_blade_buff(self):
        tactical_buff_tag = "tag.abl.sith_inquisitor.hungering_blade_buff"
        for e in self.player.effects.values():
            if tactical_buff_tag in getattr(e, "tags", ()) and not getattr(e, "is_expired", False):
                return e
        return None

    def test_passive_crit_bonus_applied(self):
        """Passive Effect 1 should grant +25% Melee critical chance to Leeching Strike."""
        bonus_crit = self._calc_leeching_strike_crit_bonus()
        self.assertAlmostEqual(bonus_crit, 0.25, places=3)

    def test_quick_escalation_chain_and_removal(self):
        """Test full chaining: 3 resets with ramping crit bonus, then removal at 4 stacks."""
        ls_name = self.ls_abl.name

        # Initially, only passive 25% crit
        self.assertAlmostEqual(self._calc_leeching_strike_crit_bonus(), 0.25, places=3)
        self.assertIsNone(self._get_hungering_blade_buff())

        # 1st Crit: Put Leeching Strike on cooldown and dispatch on_damage_dealt crit
        self.player.cooldowns[ls_name] = self.sim.current_time + 15.0
        self.assertIn(ls_name, self.player.cooldowns)

        self.sim.triggers.dispatch(
            "on_damage_dealt",
            self.sim,
            {
                "is_crit": True,
                "tags": list(self.ls_abl.tags),
                "damage_type": 5,
                "weapon_mode": 1,
                "spell_type": 1,
                "ability_spec": self.ls_abl.fqn,
            },
        )

        # Cooldown should be reset!
        self.assertNotIn(ls_name, self.player.cooldowns)

        # Buff should be active at stack 1
        buff = self._get_hungering_blade_buff()
        self.assertIsNotNone(buff)
        self.assertEqual(buff.stacks, 1)

        # Total crit bonus should now be 0.25 (passive) + 0.25 (1 stack) = +50%
        self.assertAlmostEqual(self._calc_leeching_strike_crit_bonus(), 0.50, places=3)

        # 2nd Crit: Put Leeching Strike on cooldown and dispatch 2nd crit
        self.player.cooldowns[ls_name] = self.sim.current_time + 15.0
        self.sim.triggers.dispatch(
            "on_damage_dealt",
            self.sim,
            {
                "is_crit": True,
                "tags": list(self.ls_abl.tags),
                "damage_type": 5,
                "weapon_mode": 1,
                "spell_type": 1,
                "ability_spec": self.ls_abl.fqn,
            },
        )

        # Cooldown should be reset again!
        self.assertNotIn(ls_name, self.player.cooldowns)
        buff = self._get_hungering_blade_buff()
        self.assertIsNotNone(buff)
        self.assertEqual(buff.stacks, 2)
        # Total crit bonus: 0.25 (passive) + 0.50 (2 stacks) = +75%
        self.assertAlmostEqual(self._calc_leeching_strike_crit_bonus(), 0.75, places=3)

        # 3rd Crit: Put Leeching Strike on cooldown and dispatch 3rd crit
        self.player.cooldowns[ls_name] = self.sim.current_time + 15.0
        self.sim.triggers.dispatch(
            "on_damage_dealt",
            self.sim,
            {
                "is_crit": True,
                "tags": list(self.ls_abl.tags),
                "damage_type": 5,
                "weapon_mode": 1,
                "spell_type": 1,
                "ability_spec": self.ls_abl.fqn,
            },
        )

        # Cooldown reset again!
        self.assertNotIn(ls_name, self.player.cooldowns)
        buff = self._get_hungering_blade_buff()
        self.assertIsNotNone(buff)
        self.assertEqual(buff.stacks, 3)
        # Total crit bonus: 0.25 (passive) + 0.75 (3 stacks) = +100%
        self.assertAlmostEqual(self._calc_leeching_strike_crit_bonus(), 1.00, places=3)

        # 4th Crit: At 4 stacks, the buff should be removed
        self.player.cooldowns[ls_name] = self.sim.current_time + 15.0
        self.sim.triggers.dispatch(
            "on_damage_dealt",
            self.sim,
            {
                "is_crit": True,
                "tags": list(self.ls_abl.tags),
                "damage_type": 5,
                "weapon_mode": 1,
                "spell_type": 1,
                "ability_spec": self.ls_abl.fqn,
            },
        )

        # The buff should now be removed from player effects
        self.assertIsNone(self._get_hungering_blade_buff())

        # Crit bonus returns to baseline passive (+25%)
        self.assertAlmostEqual(self._calc_leeching_strike_crit_bonus(), 0.25, places=3)


if __name__ == "__main__":
    unittest.main()
