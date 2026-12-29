"""
tests/test_modify_active_duration.py

Unit tests for modify_active_duration action type:
- Systems Upgrade (Engineering Sniper / Saboteur Gunslinger +10.0s on Adrenaline Probe)
- Indomitable Tactical (Immortal Juggernaut +5.0s on Invincible)
- Projected Shroud Set Bonus (Darkness Assassin +2.0s on Force Shroud)
- Target-based duration modification & safety edge cases
"""
import unittest
from pathlib import Path

from src.swtorsim.abilities import Ability, AbilityBlueprint, handle_modify_active_duration
from src.swtorsim.effects import ActiveEffect
from src.swtorsim.engine import Simulation
from src.swtorsim.entities import Dummy, Player
from src.swtorsim.triggers import TriggerManager


class ModifyActiveDurationTests(unittest.TestCase):
    """Test suite for modify_active_duration action semantics across SWTOR blueprints."""

    def setUp(self):
        self.base_parsed_dir = Path(__file__).resolve().parent.parent / "data" / "extractor" / "parsed"
        self.player = Player(name="TestSniper", abilities={}, passives={})
        self.dummy = Dummy(name="TestDummy", hp=1_000_000)
        self.sim = Simulation()
        self.sim.triggers = TriggerManager()
        self.player._sim_ref = self.sim
        self.dummy._sim_ref = self.sim
        self.player.current_target = self.dummy

    def test_systems_upgrade_duration_extension(self):
        """Activating Adrenaline Probe extends Systems Upgrade active duration by +10.0s."""
        su_path = self.base_parsed_dir / "abl" / "agent" / "skill" / "engineering" / "systems_upgrade.json"
        bp = AbilityBlueprint.from_file(su_path)
        abl = Ability(bp)

        # Apply passive Effect 1 to player
        abl.cast(self.player, self.player, self.sim)

        # Activate Laze Target to trigger branch 3 -> applies Effect 2 (Systems Upgrade buff, 20.0s)
        self.sim.triggers.dispatch(
            "on_ability_post_activate",
            self.sim,
            {
                "caster": self.player,
                "target": self.player,
                "ability_spec": "abl.agent.laze_target",
            },
        )

        su_eff = self.player.effects.get("Systems Upgrade")
        self.assertIsNotNone(su_eff)
        self.assertAlmostEqual(su_eff.expires_at, 20.0, places=2)

        # Advance sim to t = 5.0s
        self.sim.current_time = 5.0

        # Player activates Adrenaline Probe, firing on_ability_post_activate
        self.sim.triggers.dispatch(
            "on_ability_post_activate",
            self.sim,
            {
                "caster": self.player,
                "target": self.player,
                "ability_spec": "abl.agent.adrenaline_probe",
            },
        )

        # Branch 4 executed modify_active_duration: +10.0s duration added -> expires_at = 30.0s
        self.assertAlmostEqual(su_eff.expires_at, 30.0, places=2)

    def test_indomitable_tactical_invincible_extension(self):
        """Indomitable tactical branch extends Invincible duration by +5.0s."""
        # Active Invincible buff on player
        invincible_eff = ActiveEffect(
            fqn="abl.sith_warrior.invincible",
            name="Invincible",
            tags=frozenset(["tag.abl.sith_warrior.invincible"]),
            expires_at=10.0,
            duration=10.0,
        )
        self.player.effects["Invincible"] = invincible_eff

        # Execute modify_active_duration action directly as defined in def_burst_01
        action = {
            "action_type": "modify_active_duration",
            "tags": ["tag.abl.sith_warrior.invincible"],
            "duration": 5.0,
            "ints": {"actor": 1},
        }

        handle_modify_active_duration(self.sim, self.player, self.dummy, action)

        self.assertAlmostEqual(invincible_eff.expires_at, 15.0, places=2)

    def test_projected_shroud_set_bonus_extension(self):
        """Projected Shroud set bonus extends Force Shroud duration by +2.0s."""
        shroud_eff = ActiveEffect(
            fqn="abl.sith_inquisitor.force_shroud",
            name="Force Shroud",
            tags=frozenset(["tag.abl.sith_inquisitor.force_shroud"]),
            expires_at=5.0,
            duration=5.0,
        )
        self.player.effects["Force Shroud"] = shroud_eff

        action = {
            "action_type": "modify_active_duration",
            "tags": ["tag.abl.sith_inquisitor.force_shroud"],
            "duration": 2.0,
            "ints": {"actor": 1},
        }

        handle_modify_active_duration(self.sim, self.player, self.dummy, action)

        self.assertAlmostEqual(shroud_eff.expires_at, 7.0, places=2)

    def test_target_actor_duration_modification(self):
        """Validates actor: 2 (target) modifies duration on target entity rather than caster."""
        taunt_debuff = ActiveEffect(
            fqn="abl.debuff.taunt",
            name="Taunt",
            tags=frozenset(["tag.abl.debuff.taunt"]),
            expires_at=6.0,
            duration=6.0,
        )
        self.dummy.effects["Taunt"] = taunt_debuff

        # Energized Shock extends Taunt debuff on target (actor: 2) by +3.0s
        action = {
            "action_type": "modify_active_duration",
            "tags": ["tag.abl.debuff.taunt"],
            "duration": 3.0,
            "ints": {"actor": 2},
        }

        handle_modify_active_duration(self.sim, self.player, self.dummy, action)

        self.assertAlmostEqual(taunt_debuff.expires_at, 9.0, places=2)

    def test_modify_active_duration_edge_cases(self):
        """Safely handles missing tags, expired effects, and non-existent targets."""
        # Zero duration delta
        handle_modify_active_duration(
            self.sim, self.player, self.dummy,
            {"action_type": "modify_active_duration", "duration": 0.0}
        )

        # Unmatched tag
        action = {
            "action_type": "modify_active_duration",
            "tags": ["tag.non_existent"],
            "duration": 5.0,
            "ints": {"actor": 1},
        }
        handle_modify_active_duration(self.sim, self.player, self.dummy, action)

        # Expired effect is not modified
        expired_eff = ActiveEffect(
            fqn="abl.test.expired",
            name="Expired Effect",
            tags=frozenset(["tag.test"]),
            expires_at=1.0,
            is_expired=True,
        )
        self.player.effects["Expired"] = expired_eff
        action = {
            "action_type": "modify_active_duration",
            "tags": ["tag.test"],
            "duration": 5.0,
            "ints": {"actor": 1},
        }
        handle_modify_active_duration(self.sim, self.player, self.dummy, action)
        self.assertEqual(expired_eff.expires_at, 1.0)


if __name__ == "__main__":
    unittest.main()
