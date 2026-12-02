"""Stat changes that depend on the effect's stack count hold only at the stack levels the data gives them.

Two data forms (live and PTS): a branch triggered only by on_stack_charge_increased with count N holds from N stacks
(Tactical Probe: -0.25 s on apply, -0.5 s at 2 stacks, -100% at 3 on Kolto Injection), and a branch whose condition
is if_stack_charge N holds at exactly N stacks (Energy Lode: Energy Burst +105% / +210% / +315% at 2 / 3 / 4).
Covers effects.py :: _resolve_branch_modifiers / ActiveEffect.get_effective_modifiers and the stat recalculation on
stack changes in abilities.py :: handle_modify_stack_charge / handle_set_effect_stack_charge.
"""

import contextlib
import io
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.swtorsim import abilities as A  # noqa: E402
from src.swtorsim.config_load import load_complete_loadout  # noqa: E402
from src.swtorsim.effects import ActiveEffect  # noqa: E402
from src.swtorsim.modifiers import Modifier  # noqa: E402
from src.swtorsim.setup import prepare_simulation  # noqa: E402

TACTICAL_PROBE = "abl.itm.tactical.sow.age_smu.op_sco.med_saw.heal_sust_01"
KOLTO_INJECTION = "abl.agent.skill.medic.kolto_injection"
ENERGY_LODE = "abl.bounty_hunter.skill.advanced_prototype.high_energy_gas_cylinder"
BREACHING_SHADOWS = "abl.jedi_consular.skill.infiltration.shadow_technique"
STATIC_CHARGE = "abl.sith_inquisitor.skill.deception.surging_charge"


def _setup(fqns, class_name):
    with contextlib.redirect_stdout(io.StringIO()):
        loadout = load_complete_loadout(fqns)
        sim, player, target = prepare_simulation([], {"class_name": class_name, "level": 80, "stats": {}}, loadout,
                                                 10_000_000, {}, verbose=False, seed=1)
    return loadout, sim, player


def _values_by_stack(source, effect_no, class_name):
    """Applies the effect once per stack (as each reapplication adds one) and returns the held values per stack."""
    loadout, sim, player = _setup([source], class_name)
    bp = loadout[source]
    eff = bp.effects[effect_no]
    out = {}
    for _ in range(int(eff.stack_charge["max"])):
        _key, inst, _dur = player.apply_effect(sim, bp, eff, player)
        out[inst.stacks] = sorted(round(m.value, 2) for m in inst.get_effective_modifiers())
    return out, inst


class StackGatedModifierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._previous_cwd = Path.cwd()
        os.chdir(ROOT)

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls._previous_cwd)

    def test_tactical_probe_counts_from_the_trigger_count(self):
        values, _ = _values_by_stack(TACTICAL_PROBE, 2, "operative")
        # The flat change is set, not added: -0.5 replaces -0.25 at 2 stacks; the -100% is a percent slot of its own.
        self.assertEqual(values, {1: [-0.25], 2: [-0.5], 3: [-1.0, -0.5]})

    def test_kolto_injection_is_instant_only_at_three_stacks(self):
        loadout, sim, player = _setup([TACTICAL_PROBE, KOLTO_INJECTION], "operative")
        ability = next(a for a in player.ability_db.values() if a.fqn == KOLTO_INJECTION)
        bp = loadout[TACTICAL_PROBE]
        base = player.calculate_cast_time(2.0, ability)
        times = []
        for _ in range(3):
            player.apply_effect(sim, bp, bp.effects[2], player)
            times.append(player.calculate_cast_time(2.0, ability))
        self.assertGreater(base, times[0])
        self.assertGreater(times[0], times[1])
        self.assertGreater(times[1], 0.0, "not instant at 2 stacks")
        self.assertEqual(times[2], 0.0, "instant at 3 stacks")

    def test_energy_lode_holds_exactly_at_its_stack_count(self):
        values, inst = _values_by_stack(ENERGY_LODE, 4, "powertech")
        self.assertEqual(values, {1: [], 2: [1.05], 3: [2.1], 4: [3.15]})
        inst.set_stacks(2)
        self.assertEqual([round(m.value, 2) for m in inst.get_effective_modifiers()], [1.05], "a drop in stacks")

    def test_breaching_shadows_and_static_charge(self):
        for source, effect_no, class_name in ((BREACHING_SHADOWS, 3, "shadow"), (STATIC_CHARGE, 4, "assassin")):
            values, _ = _values_by_stack(source, effect_no, class_name)
            self.assertEqual(values[1], [], source)
            self.assertEqual(values[2], [1.0], source)
            self.assertEqual(values[3], [2.0], source)

    def test_a_later_change_on_the_same_slot_sets_it(self):
        def branch(index, *actions, conditions=None):
            return {"index": index, "triggers": [{"trigger": "on_apply"}], "conditions": conditions,
                    "actions": list(actions)}

        def flat(stat, amount):
            return {"action_type": "modify_stat", "stat": stat, "amount_min": amount, "amount_max": amount,
                    "amount_percent": 0.0}

        def meta(amount, mod_type=1, tags=("abl.x",)):
            return {"action_type": "modify_meta_stat", "tags": list(tags), "floats": {"amount": amount},
                    "ints": {"stat": 62, "stat_mod_type": mod_type}}

        node = {"number": 1, "name": "x", "stack_charge": {"initial": 1, "max": 5, "scales_with_stack_charge": True},
                "branches": [
                    # Thermal Yield's layout: the same +2% again in a second branch (Combustion Chamber).
                    branch(2, flat("STAT_cbt_damage_done_modifier_percentage", 0.02), meta(-0.25),
                           meta(-0.1, tags=("abl.y",))),
                    branch(3, flat("STAT_cbt_damage_done_modifier_percentage", 0.02), meta(-0.5), meta(-0.3, 2)),
                ]}
        eff = ActiveEffect.from_effect_node("x", "x", node)
        self.assertEqual(sorted((str(m.stat), sorted(m.targets), m.is_percent, round(m.value, 3))
                                for m in eff.get_effective_modifiers()),
                         [("STAT_abl_time_casting", ["abl.x"], False, -0.5),  # set by the later branch
                          ("STAT_abl_time_casting", ["abl.x"], True, -0.3),  # percent: its own slot
                          ("STAT_abl_time_casting", ["abl.y"], False, -0.1),  # other targets: its own slot
                          ("STAT_cbt_damage_done_modifier_percentage", [], False, 0.02)])
        eff.stacks = 5
        dmg = [m.value for m in eff.get_effective_modifiers() if str(m.stat).startswith("STAT_cbt_damage")]
        self.assertEqual([round(v, 3) for v in dmg], [0.1], "one 2% scaled by 5 stacks, not 2 x 2%")

    def test_effects_without_stack_gates_are_unchanged(self):
        eff = ActiveEffect(fqn="x", name="x", stacks=3, max_stacks=5, scales_with_stacks=True,
                           modifiers=[Modifier(stat="STAT_att_mastery", value=10.0, is_percent=False)])
        self.assertIsNone(eff.modifier_gates)
        self.assertEqual([m.value for m in eff.get_effective_modifiers()], [30.0])

    def test_stack_changes_recalculate_stats(self):
        _loadout, sim, player = _setup([], "operative")
        calls = []
        player.recalculate_stats = lambda: calls.append(1)
        for scales, gates, expected in ((True, None, 1), (False, [(False, True, True)], 1), (False, None, 0)):
            calls.clear()
            player.effects["k"] = ActiveEffect(
                fqn="x", name="x", stacks=1, max_stacks=3, scales_with_stacks=scales, modifier_gates=gates,
                modifiers=[Modifier(stat="STAT_att_mastery", value=10.0, is_percent=False)])
            A.handle_modify_stack_charge(sim, player, player, {"floats": {"amount_min": 1}},
                                         context={"owner_entity": player, "owner_effect_key": "k"})
            self.assertEqual(player.effects["k"].stacks, 2)
            self.assertEqual(len(calls), expected, (scales, gates))


if __name__ == "__main__":
    unittest.main()
