"""
tests/test_reset_timer.py

Unit tests for the reset_timer action type across real parsed blueprints:
- Corrosive Dart (Agent DoT refresh on Followthrough/Penetrating Blasts via Corrosive Followthrough talent)
- Cloak of Pain (Sith Warrior defensive buff refresh on taking damage)
- Shatter (Vengeance Juggernaut bleed refresh on Ravage via Hemophilic Slash tactical)
- Robustness edge cases (expired effects, missing contexts)
"""
import heapq
import unittest
from pathlib import Path

from src.swtorsim.abilities import Ability, AbilityBlueprint, handle_reset_timer
from src.swtorsim.effects import ActiveEffect
from src.swtorsim.engine import Simulation
from src.swtorsim.entities import Dummy, Player
from src.swtorsim.settings import is_projectile_flight_time_enabled, set_projectile_flight_time
from src.swtorsim.triggers import TriggerManager


class ResetTimerActionTests(unittest.TestCase):
    """Test suite for reset_timer action semantics on active DoTs and buffs."""

    def setUp(self):
        self.base_parsed_dir = Path(__file__).resolve().parent.parent / "data" / "extractor" / "live" / "parsed"
        self.player = Player(name="TestHero", abilities={}, passives={})
        self.player.base_stats.update({
            "Tech Power": 3000.0,
            "T_Bonus_Damage": 1500.0,
            "Force Power": 3000.0,
            "F_Bonus_Damage": 1500.0,
            "Accuracy": 1.10,
        })
        self.player.stats = self.player.base_stats.copy()
        # Every attack lands: these tests are about what happens on a hit, not about accuracy.
        for key in ("Main Accuracy", "Tech Accuracy", "Force Accuracy", "Melee Accuracy", "Ranged Accuracy"):
            self.player.stats[key] = 2.0

        self.dummy = Dummy(name="TestDummy", hp=1_000_000)
        self.dummy.combat_distance = 4.0  # in melee range (Shatter)
        # Projectiles land at once, so the exact times below start at the cast.
        self.addCleanup(set_projectile_flight_time, is_projectile_flight_time_enabled())
        set_projectile_flight_time(False)
        self.sim = Simulation()
        self.sim.triggers = TriggerManager()
        self.player._sim_ref = self.sim
        self.dummy._sim_ref = self.sim
        self.player.current_target = self.dummy

    def test_reset_timer_corrosive_dart_dot_refresh(self):
        """Corrosive Dart DoT (18s, 6 ticks): Followthrough refreshes ticks & duration when Corrosive Followthrough is known."""
        cd_path = self.base_parsed_dir / "abl" / "agent" / "corrosive_dart.json"
        bp = AbilityBlueprint.from_file(cd_path)
        abl = Ability(bp)

        # Grant player the Marksman passive required by Corrosive Dart Branch 7 condition 3465720780292504
        cf_fqn = "abl.agent.skill.marksmanship.corrosive_followthrough"
        self.player.effects[cf_fqn] = ActiveEffect(
            fqn=cf_fqn,
            name="Corrosive Followthrough",
            is_passive=True,
        )

        # Cast Corrosive Dart on dummy
        abl.cast(self.player, self.dummy, self.sim)

        dot = self.dummy.effects.get("Corrosive Dart")
        self.assertIsNotNone(dot)
        self.assertEqual(dot.total_ticks, 6)
        self.assertEqual(dot.ticks_remaining, 6)
        self.assertAlmostEqual(dot.expires_at, 18.0, places=2)

        # Advance sim through 3 ticks (up to t = 9.0s)
        while self.sim.queue and self.sim.queue[0][0] <= 9.0:
            t, seq, event = heapq.heappop(self.sim.queue)
            self.sim.current_time = t
            event.resolve(self.sim)

        self.assertAlmostEqual(self.sim.current_time, 9.0, places=2)
        # 3 ticks resolved, 3 ticks remaining
        self.assertEqual(dot.ticks_remaining, 3)

        # Now player lands Followthrough on dummy, triggering on_damage_taken with Followthrough tag
        self.sim.triggers.dispatch(
            "on_damage_taken",
            self.sim,
            {
                "caster": self.player,
                "target": self.dummy,
                "tags": frozenset(["tag.abl.agent.followthrough_dmg"]),
                "spell_type": 1,
                "weapon_mode": 1,
                "damage_type": 5,
            },
        )

        # Branch 7 of Corrosive Dart executed reset_timer:
        # ticks_remaining is replenished to total_ticks (6), and expires_at is reset to 9.0 + 18.0 = 27.0s
        self.assertEqual(dot.ticks_remaining, 6)
        self.assertAlmostEqual(dot.expires_at, 27.0, places=2)

    def test_reset_timer_cloak_of_pain_defensive_refresh(self):
        """Cloak of Pain buff (6s): taking damage on the player refreshes the buff expiration."""
        cop_path = self.base_parsed_dir / "abl" / "sith_warrior" / "cloak_of_pain.json"
        bp = AbilityBlueprint.from_file(cop_path)
        abl = Ability(bp)

        # Cast Cloak of Pain on self
        abl.cast(self.player, self.player, self.sim)

        buff = self.player.effects.get("Cloak of Pain")
        self.assertIsNotNone(buff)
        self.assertAlmostEqual(buff.expires_at, 6.0, places=2)

        # Advance sim time to t = 4.0s (buff has 2.0s remaining)
        self.sim.current_time = 4.0

        # Player takes an incoming attack with critical hit result (effResultCrit)
        self.sim.triggers.dispatch(
            "on_damage_taken",
            self.sim,
            {
                "caster": self.dummy,
                "target": self.player,
                "tags": frozenset(["tag.abl.attack"]),
                "is_crit": True,
                "spell_type": 1,
                "weapon_mode": 1,
                "damage_type": 5,
            },
        )

        # Branch 5 executed reset_timer: expires_at is reset to current_time (4.0s) + duration (6.0s) = 10.0s
        self.assertAlmostEqual(buff.expires_at, 10.0, places=2)
        self.assertTrue(self.player.has_effect("Cloak of Pain"))

    def test_reset_timer_shatter_bleed_refresh(self):
        """Shatter Bleed (12s, 4 ticks): Ravage damage refreshes ticks to 4 when Hemophilic Slash is equipped."""
        shatter_path = self.base_parsed_dir / "abl" / "sith_warrior" / "skill" / "vengeance" / "shatter.json"
        bp = AbilityBlueprint.from_file(shatter_path)
        abl = Ability(bp)

        # Equip Hemophilic Slash tactical effect required by Shatter Branch 6 condition 1169953386398014
        tactical_fqn = "abl.itm.tactical.sow.war_kni.jug_guar.ven_vig.dmg_sust_01"
        self.player.effects[tactical_fqn] = ActiveEffect(
            fqn=tactical_fqn,
            name="Hemophilic Slash",
            is_passive=True,
        )

        abl.cast(self.player, self.dummy, self.sim)

        bleed = self.dummy.effects.get("Bleeding (Shatter)")
        self.assertIsNotNone(bleed)
        self.assertEqual(bleed.total_ticks, 4)
        self.assertAlmostEqual(bleed.expires_at, 12.0, places=2)

        # Advance sim through 2 ticks (t = 6.0s)
        while self.sim.queue and self.sim.queue[0][0] <= 6.0:
            t, seq, event = heapq.heappop(self.sim.queue)
            self.sim.current_time = t
            event.resolve(self.sim)

        self.assertAlmostEqual(self.sim.current_time, 6.0, places=2)
        self.assertEqual(bleed.ticks_remaining, 2)

        # Dispatch Ravage hit on dummy
        self.sim.triggers.dispatch(
            "on_damage_taken",
            self.sim,
            {
                "caster": self.player,
                "target": self.dummy,
                "tags": frozenset(["tag.abl.sith_warrior.ravage"]),
                "spell_type": 1,
                "weapon_mode": 1,
                "damage_type": 5,
            },
        )

        # Branch 6 of Shatter executed reset_timer: ticks restored to 4, expires_at extended to 6.0 + 12.0 = 18.0s
        self.assertEqual(bleed.ticks_remaining, 4)
        self.assertAlmostEqual(bleed.expires_at, 18.0, places=2)

    def test_reset_timer_safety_edge_cases(self):
        """Validates that malformed or missing context safely returns with zero exceptions."""
        # Non-dict context
        handle_reset_timer(self.sim, self.player, self.dummy, {"action_type": "reset_timer"}, context=None)
        # Empty context
        handle_reset_timer(self.sim, self.player, self.dummy, {"action_type": "reset_timer"}, context={})
        # Missing effect key
        handle_reset_timer(
            self.sim, self.player, self.dummy, {"action_type": "reset_timer"},
            context={"owner_entity": self.dummy, "owner_effect_key": "NonExistent"}
        )


if __name__ == "__main__":
    unittest.main()
