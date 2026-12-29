"""
tests/test_invoke_projectile.py

Unit tests for invoke_projectile, combat distance calculation, and ProjectileImpactEvent.
Formula: time_to_hit = distance in meters / (travel_speed * 10)
"""
import heapq
import unittest
from pathlib import Path

from src.swtorsim.abilities import Ability, AbilityBlueprint
from src.swtorsim.engine import Simulation
from src.swtorsim.entities import Dummy, Player
from src.swtorsim.events import ProjectileImpactEvent
from src.swtorsim.settings import (
    is_projectile_flight_time_enabled,
    set_projectile_flight_time,
    set_default_combat_distance,
)


class InvokeProjectileTests(unittest.TestCase):
    """Test suite for projectile mechanics and flight time calculations."""

    def setUp(self):
        self.base_parsed_dir = Path(__file__).resolve().parent.parent / "data" / "extractor" / "live" / "parsed"
        self.player = Player(name="TestAgent", abilities={}, passives={})
        self.player.base_stats.update({
            "Tech Power": 3000.0,
            "T_Bonus_Damage": 1500.0,
            "Accuracy": 1.10,
        })
        self.player.stats = self.player.base_stats.copy()
        # Every attack lands: these tests are about what happens on a hit, not about accuracy.
        for key in ("Main Accuracy", "Tech Accuracy", "Force Accuracy", "Melee Accuracy", "Ranged Accuracy"):
            self.player.stats[key] = 2.0

        self.dummy = Dummy(name="TestDummy", hp=1_000_000)
        self.sim = Simulation()
        self.player._sim_ref = self.sim
        self.player.current_target = self.dummy

        # Ensure flight time setting is reset to default False before each test
        set_projectile_flight_time(False)
        set_default_combat_distance(30.0)

    def tearDown(self):
        set_projectile_flight_time(False)
        set_default_combat_distance(30.0)

    def test_invoke_projectile_instant_when_disabled(self):
        """When flight time is disabled (default), projectile impacts immediately on the same tick."""
        self.assertFalse(is_projectile_flight_time_enabled())

        cd_path = self.base_parsed_dir / "abl" / "agent" / "corrosive_dart.json"
        bp = AbilityBlueprint.from_file(cd_path)
        abl = Ability(bp)

        initial_hp = self.dummy.hp
        abl.cast(self.player, self.dummy, self.sim)

        # Immediate impact: target takes direct damage and receives DoT effect
        self.assertLess(self.dummy.hp, initial_hp)
        self.assertTrue(self.dummy.has_effect("Corrosive Dart"))

    def test_invoke_projectile_flight_time_scheduled_30m(self):
        """When flight time is enabled at 30m with travel_speed 4.0, impact is scheduled at 0.75s."""
        set_projectile_flight_time(True)
        self.dummy.combat_distance = 30.0

        cd_path = self.base_parsed_dir / "abl" / "agent" / "corrosive_dart.json"
        bp = AbilityBlueprint.from_file(cd_path)
        abl = Ability(bp)

        initial_hp = self.dummy.hp
        abl.cast(self.player, self.dummy, self.sim)

        # Damage has NOT landed yet at t = 0.0s
        self.assertEqual(self.dummy.hp, initial_hp)
        self.assertFalse(self.dummy.has_effect("Corrosive Dart"))

        # Verify ProjectileImpactEvent is queued in sim at t = 0.75s (30m / (4.0 * 10))
        impact_events = [
            (ts, evt) for ts, _, evt in self.sim.queue
            if isinstance(evt, ProjectileImpactEvent)
        ]
        self.assertEqual(len(impact_events), 1)
        ts, evt = impact_events[0]
        self.assertAlmostEqual(ts, 0.75, places=4)

        # Run sim event loop up to and including 0.75s
        while self.sim.queue:
            if self.sim.queue[0][0] > 0.75:
                break
            t, seq, event = heapq.heappop(self.sim.queue)
            self.sim.current_time = t
            event.resolve(self.sim)

        # Now at t = 0.75s, projectile has landed
        self.assertLess(self.dummy.hp, initial_hp)
        self.assertTrue(self.dummy.has_effect("Corrosive Dart"))

    def test_invoke_projectile_custom_distance_10m(self):
        """Validates custom distance 10m with travel_speed 4.0: time_to_hit = 10 / (4.0 * 10) = 0.25s."""
        set_projectile_flight_time(True)
        self.dummy.combat_distance = 10.0

        cd_path = self.base_parsed_dir / "abl" / "agent" / "corrosive_dart.json"
        bp = AbilityBlueprint.from_file(cd_path)
        abl = Ability(bp)

        abl.cast(self.player, self.dummy, self.sim)

        # Corrosive dart has travel_speed 4.0: delay = 10 / 40 = 0.25s
        impact_events = [
            (ts, evt) for ts, _, evt in self.sim.queue
            if isinstance(evt, ProjectileImpactEvent)
        ]
        self.assertEqual(len(impact_events), 1)
        ts, evt = impact_events[0]
        self.assertAlmostEqual(ts, 0.25, places=4)

    def test_invoke_projectile_zero_distance_immediate_landing(self):
        """Even with flight time enabled, if distance is 0m (point-blank), it lands immediately."""
        set_projectile_flight_time(True)
        self.dummy.combat_distance = 0.0

        cd_path = self.base_parsed_dir / "abl" / "agent" / "corrosive_dart.json"
        bp = AbilityBlueprint.from_file(cd_path)
        abl = Ability(bp)

        initial_hp = self.dummy.hp
        abl.cast(self.player, self.dummy, self.sim)

        # Immediate impact at 0m
        self.assertLess(self.dummy.hp, initial_hp)
        self.assertTrue(self.dummy.has_effect("Corrosive Dart"))
        # No projectile impact event queued
        impact_events = [
            evt for _, _, evt in self.sim.queue
            if isinstance(evt, ProjectileImpactEvent)
        ]
        self.assertEqual(len(impact_events), 0)

    def _timed_projectile_setup(self):
        """Builds a stub parent effect plus the Dual Saber Throw projectile action from its blueprint."""
        import json

        class _StubEffect:
            def __init__(self):
                self.fired = []

            def execute_triggered_branches(self, trigger, *args, **kwargs):
                self.fired.append(trigger)

        bp_path = self.base_parsed_dir / "abl" / "sith_warrior" / "dual_saber_throw.json"
        data = json.loads(bp_path.read_text(encoding="utf-8"))
        action = next(
            act
            for eff in data["effects"]
            for br in eff.get("branches", [])
            for act in br.get("actions", [])
            if act["action_type"] == "invoke_projectile"
        )
        self.assertTrue(action["bools"]["timed_projectile"])
        self.assertEqual(action["floats"]["travel_speed"], 0.0)
        return _StubEffect(), action

    def test_timed_projectile_fixed_flight_time_ignores_distance(self):
        """Timed projectiles (Dual Saber Throw) land after the fixed 0.5s interval at any distance, toggle on or off."""
        from src.swtorsim.abilities import handle_invoke_projectile

        for enabled in (True, False):
            for distance in (0.0, 4.0, 30.0, 60.0):
                with self.subTest(flight_time_enabled=enabled, distance=distance):
                    set_projectile_flight_time(enabled)
                    sim = Simulation()
                    self.dummy.combat_distance = distance
                    effect, action = self._timed_projectile_setup()
                    handle_invoke_projectile(
                        sim, self.player, self.dummy, action, context={"effect": effect}
                    )
                    self.assertEqual(effect.fired, [])
                    impact_events = [
                        ts for ts, _, evt in sim.queue if isinstance(evt, ProjectileImpactEvent)
                    ]
                    self.assertEqual(len(impact_events), 1)
                    self.assertAlmostEqual(impact_events[0], 0.5, places=4)


if __name__ == "__main__":
    unittest.main()
