"""An off-GCD step is cast early even when an optional step in front of it can't be used (Rotation._evaluate_early)."""

import unittest
from types import SimpleNamespace

from src.swtorsim.rotation import Rotation

GCD_END = 10.0
EARLY = 9.9


class _Ability:
    """Instant ability with a cooldown. Records when it was cast."""

    def __init__(self, name, log, triggers_gcd=True):
        self.name, self.log, self.triggers_gcd = name, log, triggers_gcd
        self.ready_at = 0.0

    def can_cast(self, player, target, sim, allow_clip=False):
        if self.triggers_gcd and sim.current_time < player.next_gcd:
            return False
        return sim.current_time >= self.ready_at

    def cast(self, player, target, sim, allow_clip=False):
        if not self.can_cast(player, target, sim):
            return False
        self.log.append((self.name, sim.current_time))
        return True


def _optional(ability_id, **extra):
    return {"type": "optional", "ability_id": ability_id, "rules": {}, **extra}


def _fixed(ability_id):
    return {"type": "fixed", "ability_id": ability_id}


class EarlyPressLookaheadTests(unittest.TestCase):
    def setUp(self):
        self.log = []
        self.db = {
            "leap": _Ability("leap", self.log),
            "strike": _Ability("strike", self.log),
            "buff": _Ability("buff", self.log, triggers_gcd=False),
            "buff_2": _Ability("buff_2", self.log, triggers_gcd=False),
        }
        self.player = SimpleNamespace(
            next_gcd=GCD_END, active_channel=None, active_cast=None, ability_db=self.db, current_target=None
        )
        self.sim = SimpleNamespace(current_time=9.0, tracer=None)

    def _wake(self, rotation):
        return round(GCD_END - rotation.get_next_lead_time(self.player, 9.0, self.sim), 4)

    def _run(self, rotation, at):
        """Evaluates at one moment until nothing more happens."""
        self.sim.current_time = at
        for _ in range(10):
            if not rotation.evaluate(self.player, None, self.sim) or self.log and self.log[-1][0] == "strike":
                return

    def test_looks_past_an_optional_step_on_cooldown(self):
        self.db["leap"].ready_at = 15.0
        rotation = Rotation("r", [_optional("leap"), _optional("buff"), _fixed("strike")])
        self.assertEqual(self._wake(rotation), EARLY)
        self._run(rotation, EARLY)
        self._run(rotation, GCD_END)
        self.assertEqual(self.log, [("buff", EARLY), ("strike", GCD_END)])

    def test_looks_past_a_step_whose_rules_fail(self):
        rules = {"time_in_combat_gt": 1.0}
        from unittest import mock
        with mock.patch("src.swtorsim.rotation.validate_all", side_effect=lambda r, *a, **k: r != rules):
            rotation = Rotation("r", [_optional("leap") | {"rules": rules}, _optional("buff"), _fixed("strike")])
            self._run(rotation, EARLY)
            self._run(rotation, GCD_END)
        self.assertEqual(self.log, [("buff", EARLY), ("strike", GCD_END)])

    def test_a_step_that_can_be_cast_keeps_its_place(self):
        rotation = Rotation("r", [_optional("leap"), _optional("buff"), _fixed("strike")])
        self._run(rotation, EARLY)
        self.assertEqual(self.log, [])
        self._run(rotation, GCD_END)
        self.assertEqual([name for name, _ in self.log], ["leap", "buff", "strike"])

    def test_a_cooldown_that_ends_with_the_gcd_keeps_its_place(self):
        self.db["leap"].ready_at = GCD_END
        rotation = Rotation("r", [_optional("leap"), _optional("buff"), _fixed("strike")])
        self._run(rotation, EARLY)
        self.assertEqual(self.log, [])
        self.assertEqual(self.sim.current_time, EARLY)  # looking ahead must not move the clock

    def test_looks_past_several_steps_and_an_optional_block(self):
        self.db["leap"].ready_at = self.db["buff_2"].ready_at = 15.0
        block = {"type": "priority_block", "name": "b", "optional": True, "pool": [{"ability_id": "leap", "rules": {}}]}
        rotation = Rotation("r", [_optional("leap"), block, _optional("buff_2"), _optional("buff"), _fixed("strike")])
        self._run(rotation, EARLY)
        self.assertEqual(self.log, [("buff", EARLY)])

    def test_reaches_a_mandatory_off_gcd_step_but_nothing_behind_a_mandatory_step(self):
        self.db["leap"].ready_at = 15.0
        rotation = Rotation("r", [_optional("leap"), _fixed("buff"), _fixed("strike")])
        self._run(rotation, EARLY)
        self.assertEqual(self.log, [("buff", EARLY)])
        self.log.clear()
        rotation = Rotation("r", [_optional("leap"), _fixed("strike"), _optional("buff")])
        self.assertEqual(self._wake(rotation), GCD_END)
        self._run(rotation, EARLY)
        self.assertEqual(self.log, [])

    def test_looks_across_the_end_of_the_loop(self):
        self.db["leap"].ready_at = 15.0
        steps = [{"type": "loop_anchor"}, _optional("buff"), _fixed("strike"), _optional("leap")]
        rotation = Rotation("r", steps)
        rotation.current_step = 2
        self._run(rotation, EARLY)
        self.assertEqual(self.log, [("buff", EARLY)])
        self.assertEqual(rotation.current_step, 1)
        once = Rotation("r", steps, loop=False)
        once.current_step = 2
        self.assertEqual(self._wake(once), GCD_END)

    def test_each_step_keeps_its_own_lead_time(self):
        self.db["buff_2"].ready_at = 9.95
        rotation = Rotation("r", [_optional("buff_2"), _optional("buff", lead_time=0.5), _fixed("strike")])
        self.assertEqual(self._wake(rotation), 9.5)
        self._run(rotation, 9.5)
        self.assertEqual(self.log, [])  # buff_2 is ready when the GCD ends, so it goes first
        self.db["buff_2"].ready_at = 15.0
        self._run(rotation, 9.5)
        self.assertEqual(self.log, [("buff", 9.5)])

    def test_zero_lead_time_still_waits_for_the_gcd(self):
        self.db["leap"].ready_at = 15.0
        rotation = Rotation("r", [_optional("leap"), _optional("buff", lead_time=0.0), _fixed("strike")])
        self.assertEqual(self._wake(rotation), GCD_END)
        self._run(rotation, EARLY)
        self.assertEqual(self.log, [])

    def test_does_not_look_ahead_during_a_channel(self):
        self.player.active_channel = object()
        self.db["leap"].ready_at = 15.0
        rotation = Rotation("r", [_optional("leap"), _optional("buff"), _fixed("strike")])
        self._run(rotation, EARLY)
        self.assertEqual(self.log, [])


if __name__ == "__main__":
    unittest.main()
