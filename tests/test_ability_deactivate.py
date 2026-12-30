"""`ability_deactivate` ends an ability's own lasting effects: leaving Stealth ends Dark Embrace / Shadow's Respite."""

import contextlib
import io
import unittest
from pathlib import Path

import src.swtorsim.config_load as cl
import src.swtorsim.run_config as rc
import src.swtorsim.setup as su
from src.swtorsim.abilities import Ability, AbilityBlueprint, handle_ability_deactivate

ROOT = Path(__file__).resolve().parents[1]
ABL = ROOT / "data" / "extractor" / "live" / "parsed" / "abl"
CONFIG = ROOT / "data" / "run_config" / "Deception.json"
BASE_REGEN = 8.0
BOOSTED_REGEN = 10.0  # 8 x 1.25


@unittest.skipUnless(ABL.exists() and CONFIG.exists(), "live extracted data not present")
class LeaveStealthTests(unittest.TestCase):
    def _stealthed(self, class_dir, talent):
        """A player with ``talent`` who has just cast that class's Stealth."""
        with contextlib.redirect_stdout(io.StringIO()):
            cfg = rc.load_run_config(str(CONFIG), environment="live")
            _rot, stats, blueprints, debuffs = cl.load_from_run_config(cfg)
            sim, player, dummy = su.prepare_simulation([], stats, blueprints, 1000000, debuffs, seed=1)
            stealth = Ability(AbilityBlueprint.from_file(ABL / class_dir / "stealth.json"))
            player.ability_db[stealth.fqn] = stealth
            player.ability_db.setdefault(talent, stealth)  # only the key is read (has_ability)
            stealth.cast(player, dummy, sim)
        return sim, player, stealth

    def _regen(self, player):
        return player.calculate_resource_regen(BASE_REGEN, "Force")

    def _leave(self, sim, player):
        with contextlib.redirect_stdout(io.StringIO()):
            player.break_stealth(sim)

    def _check_exit(self, class_dir, talent):
        sim, player, stealth = self._stealthed(class_dir, talent)
        self.assertIn(f"{stealth.fqn}:3", player.effects)
        self.assertAlmostEqual(self._regen(player), BOOSTED_REGEN)
        self._leave(sim, player)
        self.assertNotIn(f"{stealth.fqn}:3", player.effects)
        timed = player.effects[f"{stealth.fqn}:4"]
        self.assertAlmostEqual(timed.expires_at - sim.current_time, 15.0, places=1)
        self.assertAlmostEqual(self._regen(player), BOOSTED_REGEN)  # one bonus, not two
        with contextlib.redirect_stdout(io.StringIO()):
            sim.run_until(sim.current_time + 16.0)
        self.assertNotIn(f"{stealth.fqn}:4", player.effects)
        self.assertAlmostEqual(self._regen(player), BASE_REGEN)

    def test_deception_dark_embrace_lasts_15_s_after_stealth(self):
        self._check_exit("sith_inquisitor", "tal.sith_inquisitor.skill.deception.dark_embrace")

    def test_infiltration_shadows_respite_lasts_15_s_after_stealth(self):
        self._check_exit("jedi_consular", "tal.jedi_consular.skill.infiltration.shadows_respite")

    def test_darkswell_replaces_the_timed_dark_embrace(self):
        sim, player, _stealth = self._stealthed(
            "sith_inquisitor", "tal.sith_inquisitor.skill.deception.dark_embrace"
        )
        self._leave(sim, player)
        darkswell = Ability(AbilityBlueprint.from_file(ABL / "sith_inquisitor/skill/deception/darkswell.json"))
        with contextlib.redirect_stdout(io.StringIO()):
            darkswell.effects[2].execute(sim, player, player, ability=darkswell)
        self.assertIn(f"{darkswell.fqn}:2", player.effects)
        self.assertAlmostEqual(self._regen(player), BOOSTED_REGEN)

    def test_another_abilitys_spec_removes_nothing(self):
        sim, player, stealth = self._stealthed(
            "sith_inquisitor", "tal.sith_inquisitor.skill.deception.dark_embrace"
        )
        before = set(player.effects)
        handle_ability_deactivate(sim, player, {"ints": {"ability_spec": "abl.other"}}, ability=stealth)
        self.assertEqual(set(player.effects), before)


if __name__ == "__main__":
    unittest.main()
