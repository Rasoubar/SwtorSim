"""A channel-time cap of 0 turns a channel into an instant (Force Grip on Force Choke, Stasis Mastery on Force Stasis).

The talents carry a channel-time entry of type modStatType_LimitMax with no value; the talent also turns off the
ability's "during channel" effect 1 and turns on effect 2, a 4 s DoT ticking every 2 s. Covers
extractor/talents.py :: _parse_stat_change, modifiers.py :: Modifier.from_stat_change, entities.py :: Player.stat_cap
and abilities.py :: Ability.cast.
"""

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from extractor.talents import _parse_stat_change  # noqa: E402
from src.swtorsim import abilities as A  # noqa: E402
from src.swtorsim.config_load import load_complete_loadout  # noqa: E402
from src.swtorsim.modifiers import LIMIT_MAX, Modifier  # noqa: E402
from src.swtorsim.setup import prepare_simulation  # noqa: E402

FORCE_CHOKE = "abl.sith_warrior.force_choke"
FORCE_GRIP = "tal.sith_warrior.skill.immortal.force_grip"
FORCE_STASIS = "abl.jedi_knight.force_stasis"
STASIS_MASTERY = "tal.jedi_knight.skill.defense.stasis_mastery"


def _field(name, value):
    return {"name": name, "value": value}


class ChannelTimeLimitDataTests(unittest.TestCase):
    def test_extractor_writes_no_value_when_the_game_stores_none(self):
        change = _parse_stat_change([
            _field("talStatInfoStat", "STAT_abl_time_channeling"),
            _field("talStatInfoStatEnumType", LIMIT_MAX),
            _field("talStatInfoStackable", True),
        ])
        self.assertIsNone(change["value"])
        self.assertEqual(change["enum_type"], LIMIT_MAX)

    def test_both_extracted_forms_give_a_cap_of_zero(self):
        for entry in ({"name": "STAT_abl_time_channeling", "value": None, "enum_type": LIMIT_MAX},  # new extractor
                      {"name": "STAT_abl_time_channeling", "value": LIMIT_MAX, "enum_type": LIMIT_MAX},  # current data
                      {"name": "STAT_abl_time_channeling", "value": LIMIT_MAX}):
            mod = Modifier.from_stat_change(entry)
            self.assertEqual(mod.mod_type, LIMIT_MAX, entry)
            self.assertEqual(mod.value, 0.0)
            self.assertFalse(mod.is_percent)

    def test_plain_entries_carry_no_mod_type(self):
        mod = Modifier.from_stat_change({"name": "STAT_abl_time_channeling", "value": -0.33,
                                         "enum_type": "modStatType_PercentOfBase"})
        self.assertIsNone(mod.mod_type)
        self.assertTrue(mod.is_percent)


class ChannelTimeLimitCastTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._previous_cwd = Path.cwd()
        os.chdir(ROOT)

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls._previous_cwd)

    def _cast(self, ability_fqn, class_name, talent=None):
        loadout = load_complete_loadout([ability_fqn] + ([talent] if talent else []))
        sim, player, target = prepare_simulation([], {"class_name": class_name, "level": 80, "stats": {}}, loadout,
                                                 10_000_000, {}, verbose=False, seed=1)
        hits, ended = [], []
        orig_damage, orig_dispatch = A.handle_damage_action, sim.triggers.dispatch

        def damage(sim_, caster, tgt, action, source_name, delay, ability=None, context=None):
            if getattr(ability, "fqn", None) == ability_fqn:
                hits.append(round(sim_.current_time, 4))
            return orig_damage(sim_, caster, tgt, action, source_name, delay, ability=ability, context=context)

        def dispatch(name, sim_, context, *a, **k):
            if name == "on_channeling_ended":
                ended.append(context.get("ability_spec"))
            return orig_dispatch(name, sim_, context, *a, **k)

        A.handle_damage_action, sim.triggers.dispatch = damage, dispatch
        try:
            ability = next(a for a in player.ability_db.values() if a.fqn == ability_fqn)
            self.assertTrue(ability.cast(player, target, sim))
            state = {"channel": player.active_channel, "cast_bar": player.active_cast,
                     "effects": sorted(k.split(":")[-1] for k in target.effects if k.startswith(ability_fqn + ":"))}
            sim.run_until(6.0, target)
        finally:
            A.handle_damage_action, sim.triggers.dispatch = orig_damage, orig_dispatch
        return state, hits, ended, player.resource.current

    def test_force_grip_makes_force_choke_an_instant(self):
        state, hits, ended, rage = self._cast(FORCE_CHOKE, "juggernaut", FORCE_GRIP)
        self.assertIsNone(state["channel"])
        self.assertIsNone(state["cast_bar"])
        self.assertEqual(state["effects"], ["2"], "only the Force Grip DoT, not the 'during channel' effect")
        self.assertEqual(hits, [0.0, 2.0, 4.0])
        self.assertEqual(rage, 3.0)
        self.assertEqual(ended, [], "no channel, so no channel-end event")

    def test_force_choke_without_force_grip_is_still_a_channel(self):
        state, hits, ended, rage = self._cast(FORCE_CHOKE, "juggernaut")
        self.assertIsNotNone(state["channel"])
        self.assertEqual(state["channel"].duration, 1.5)
        self.assertEqual(state["effects"], ["1", "4"])
        self.assertEqual(hits, [0.0, 2.0, 4.0])
        self.assertEqual(ended, [FORCE_CHOKE])

    def test_stasis_mastery_makes_force_stasis_an_instant(self):
        state, hits, ended, focus = self._cast(FORCE_STASIS, "guardian", STASIS_MASTERY)
        self.assertIsNone(state["channel"])
        self.assertEqual(state["effects"], ["2"])
        self.assertEqual(hits, [0.0, 2.0, 4.0])
        self.assertEqual(ended, [])


if __name__ == "__main__":
    unittest.main()
