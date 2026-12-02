"""Trigger result filters (effParam_Results): the extractor keeps the whole list and TriggerManager.dispatch only
fires a listener when the event's combat result is in it.

Shape taken from PTS abl.sith_warrior.riposte_passive/13/1 (Retaliation's enabler): its ``on_damage_dealt`` trigger
lists Parry / Dodge / Miss, so a landed hit (Ok or Crit) must not enable Retaliation.
"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

SWTORSIM_ROOT = Path(__file__).resolve().parents[1]
if str(SWTORSIM_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(SWTORSIM_ROOT / "src"))

from extractor.abilities import _decode_eff_results
from src.swtorsim.abilities import Branch
from src.swtorsim.triggers import TriggerManager, event_result

RIPOSTE_DEALT_RESULTS = ["effResultParry", "effResultDodge", "effResultMiss"]


def _int_list(*tokens):
    return {"effParam_Results": {"element_type": 2, "element_type_name": "Integer", "list": list(tokens)}}


class DecodeEffResultsTests(unittest.TestCase):
    def test_avoidance_list_is_kept(self):
        self.assertEqual(_decode_eff_results(_int_list(*RIPOSTE_DEALT_RESULTS)), RIPOSTE_DEALT_RESULTS)

    def test_crit_only_list_is_unchanged(self):
        self.assertEqual(_decode_eff_results(_int_list("effResultCrit")), ["effResultCrit"])

    def test_numeric_crit_and_ok_tokens_are_named(self):
        self.assertEqual(_decode_eff_results(_int_list("32", "1")), ["effResultCrit", "effResultOk"])

    def test_hit_list_keeps_every_result(self):
        tokens = ["effResultGlance", "effResultCrit", "effResultOk"]
        self.assertEqual(_decode_eff_results(_int_list(*tokens)), tokens)

    def test_missing_or_empty_list_is_no_filter(self):
        self.assertEqual(_decode_eff_results({}), [])
        self.assertEqual(_decode_eff_results(_int_list()), [])


class EventResultTests(unittest.TestCase):
    def test_landed_hits(self):
        self.assertEqual(event_result({"is_crit": False}), "effResultOk")
        self.assertEqual(event_result({"is_crit": True}), "effResultCrit")
        self.assertEqual(event_result({}), "effResultOk")

    def test_explicit_result_wins(self):
        self.assertEqual(event_result({"result": "effResultParry", "is_crit": False}), "effResultParry")


class _Ability:
    def __init__(self):
        self.fqn = "abl.test.trigger_results"
        self.name = self.fqn
        self.ran = 0

    def execute_branch(self, sim, branch, caster, target, context=None):
        self.ran += 1
        return True


class DispatchResultFilterTests(unittest.TestCase):
    def setUp(self):
        self.caster = SimpleNamespace(effects={})
        self.target = SimpleNamespace(effects={})
        self.triggers = TriggerManager()
        self.ability = _Ability()

    def _listen(self, results):
        trigger = {"trigger": "on_damage_dealt"}
        if results is not None:
            trigger["effResults"] = results
        branch = Branch(index=2, triggers=[trigger])
        self.triggers.subscribe("owner", self.ability, branch, self.caster, self.target)

    def _hit(self, **extra):
        sim = SimpleNamespace(current_time=0.0, tracer=None)
        ctx = {"caster": self.caster, "target": self.target, "tags": [], "is_crit": False}
        ctx.update(extra)
        self.triggers.dispatch("on_damage_dealt", sim, ctx)

    def test_avoidance_filter_ignores_landed_hits(self):
        self._listen(RIPOSTE_DEALT_RESULTS)
        self._hit()
        self._hit(is_crit=True)
        self.assertEqual(self.ability.ran, 0)

    def test_avoidance_filter_fires_on_listed_result(self):
        self._listen(RIPOSTE_DEALT_RESULTS)
        self._hit(result="effResultParry")
        self._hit(result="effResultDeflect")  # not in the dealt list
        self.assertEqual(self.ability.ran, 1)

    def test_crit_only_filter(self):
        self._listen(["effResultCrit"])
        self._hit()
        self._hit(is_crit=True)
        self.assertEqual(self.ability.ran, 1)

    def test_ok_only_filter_skips_crits(self):
        self._listen(["effResultOk"])
        self._hit(is_crit=True)
        self._hit()
        self.assertEqual(self.ability.ran, 1)

    def test_hit_list_fires_on_any_hit(self):
        self._listen(["effResultGlance", "effResultCrit", "effResultOk"])
        self._hit()
        self._hit(is_crit=True)
        self.assertEqual(self.ability.ran, 2)

    def test_no_filter_fires_on_everything(self):
        self._listen(None)
        self._hit()
        self._hit(result="effResultMiss")
        self.assertEqual(self.ability.ran, 2)


if __name__ == "__main__":
    unittest.main()
