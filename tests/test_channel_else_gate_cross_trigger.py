"""Else gates across triggers: Suppressive Fire's ``on_apply`` cancel (gate [5]) must not fire when its ``on_tick``
spend branch 5 could run. Live data shape: branches 2 / 5 listen to ``on_tick``, branch 6 (gate [5]) to ``on_apply``.
"""

import contextlib
import io
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIVE_PARSED = ROOT / "data" / "extractor" / "live" / "parsed"
SF = "abl.agent.suppressive_fire"
SF_PATH = LIVE_PARSED / "abl" / "agent" / "suppressive_fire.json"


@unittest.skipUnless(SF_PATH.exists(), "live data missing")
class ChannelElseGateCrossTriggerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._previous_cwd = Path.cwd()
        os.chdir(ROOT)

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls._previous_cwd)

    def _make(self):
        from src.swtorsim.config_load import load_complete_loadout
        from src.swtorsim.setup import prepare_simulation

        with contextlib.redirect_stdout(io.StringIO()):
            loadout = load_complete_loadout([SF], parsed_dir=LIVE_PARSED)
            stats_config = {"class_name": "sniper", "level": 80, "stats": {}}
            sim, player, target = prepare_simulation([], stats_config, loadout, 10_000_000, {}, verbose=False)
        ability = player.ability_db[SF]
        return sim, player, target, ability

    def _start_channel(self, sim, player, target, ability):
        effect = ability.effects[1]
        with contextlib.redirect_stdout(io.StringIO()):
            effect.execute(sim, player, target, ability=ability)
        return effect

    def test_on_apply_cancel_skipped_when_spend_branch_can_run(self):
        sim, player, target, ability = self._make()
        calls = []
        import src.swtorsim.abilities as abilities

        original = abilities.Branch.execute

        def spy(branch, *args, **kwargs):
            result = original(branch, *args, **kwargs)
            calls.append((branch.index, result[0]))
            return result

        abilities.Branch.execute = spy
        try:
            self._start_channel(sim, player, target, ability)
        finally:
            abilities.Branch.execute = original
        self.assertNotIn((6, True), calls)

    def test_gate_follows_the_gated_branch_conditions_across_triggers(self):
        from unittest import mock

        sim, player, target, ability = self._make()
        effect = ability.effects[1]
        ran = effect._gate_branch_ran
        with mock.patch("src.swtorsim.abilities.validate_all", return_value=False):
            self.assertFalse(ran(5, "on_apply", set(), player, target, sim, {}))  # cannot run: else branch fires
        with mock.patch("src.swtorsim.abilities.validate_all", return_value=True):
            self.assertTrue(ran(5, "on_apply", set(), player, target, sim, {}))  # could run: else branch skipped
        # Same trigger: only an actual run counts, conditions are not consulted.
        self.assertFalse(ran(5, "on_tick", set(), player, target, sim, {}))
        self.assertTrue(ran(5, "on_tick", {5}, player, target, sim, {}))


if __name__ == "__main__":
    unittest.main()
