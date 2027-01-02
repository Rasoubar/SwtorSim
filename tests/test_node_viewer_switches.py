"""The node viewer: what a talent switches on in other abilities, effects that reach nothing, talents nobody can have any more."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "src"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from extractor.viewer_effects import (  # noqa: E402
    Known,
    always_on,
    buff_as_ability,
    checks_effect,
    effect_holders,
    for_discipline,
    missing_targets,
    settle,
    switched_places,
)

TALENT = "tal.x.skill.y.hunger"
DB = ROOT / "data" / "extractor" / "viewer" / "live.db"


def asks(fqn=TALENT, negated=False, kind="has_ability", **more):
    item = {"id": "1", "type": kind, "negated": negated, "actor": "caster", "comparison": "gte", "ability_spec": fqn, "ints": {"rank": 1}, **more}
    return {"list": [item], "logic": {"condition": "1"}}


def branch(index, conditions=None, **more):
    return {"index": index, "triggers": [{"trigger": "on_apply"}], "actions": [{"action_type": "damage"}], "conditions": conditions, **more}


def ability(*branches):
    return {"fqn": "abl.x.strike", "type": "active", "target_rule": "attackable", "effects": [{"number": 1, "entry": True, "branches": list(branches)}]}


class SwitchedPlacesTests(unittest.TestCase):
    def test_what_runs_only_with_or_only_without_the_talent(self):
        payload = ability(branch(1), branch(2, asks()), branch(3, asks(negated=True)))
        for known in (Known("dis.x.y", always=frozenset({TALENT}), own=frozenset({TALENT})), Known("dis.x.y"), Known()):
            self.assertEqual(switched_places(payload, known, TALENT), {"gained": ["1.1"], "lost": ["1.2"], "changed": []}, known)

    def test_an_ability_that_does_not_ask_is_left_out(self):
        self.assertIsNone(switched_places(ability(branch(1), branch(2, asks("tal.other"))), Known("dis.x.y"), TALENT))


    def test_the_trigger_that_starts_the_new_part_is_not_part_of_it(self):
        starts = branch(1, actions=[{"action_type": "call_effect", "effect": 2}])
        payload = ability(starts)
        payload["effects"].append({"number": 2, "branches": [branch(1)], "conditions": asks()})
        self.assertEqual(switched_places(payload, Known("dis.x.y"), TALENT), {"gained": ["2"], "lost": [], "changed": []})

    def test_a_part_of_an_effect_that_never_happens_is_no_difference(self):
        payload = ability(branch(1))
        payload["effects"].append({"number": 2, "branches": [branch(1), branch(2, asks())], "conditions": asks("tal.gone")})
        self.assertIsNone(switched_places(payload, Known("dis.x.y", elsewhere=frozenset({"tal.gone"})), TALENT))


    def test_one_of_two_ways_to_get_an_effect(self):
        either = asks()
        either["list"].append({**asks("abl.old.set")["list"][0], "id": "2"})
        either["logic"] = {"op": "or", "operands": [{"condition": "1"}, {"condition": "2"}]}
        payload = {"fqn": "abl.x", "effects": [{"number": 1, "entry": True, "branches": [branch(1)], "conditions": either}]}
        self.assertEqual(switched_places(payload, Known(), TALENT), {"gained": [], "lost": [], "changed": ["1"]})


class AlwaysOnTests(unittest.TestCase):
    def test_only_passives_without_a_length(self):
        effect = {"number": 1, "branches": []}
        self.assertTrue(always_on({"type": "passive", "effects": [effect]}))
        self.assertFalse(always_on({"type": "passive", "effects": [{**effect, "duration": 6.0}]}))
        self.assertFalse(always_on({"type": "active", "effects": [effect]}))
        self.assertFalse(always_on({"type": "passive", "effects": []}))
        self.assertTrue(always_on({"type": "passive", "effects": [{**effect, "stack_charge": {"nr_occurances": 1, "is_per_caster": True}}]}))
        self.assertFalse(always_on({"type": "passive", "effects": [{**effect, "stack_charge": {"max": 3}}]}))

    def test_the_target_is_you_only_on_yourself(self):
        one = branch(1, asks(kind="has_effect", count=1))
        one["conditions"]["list"][0]["actor"] = "target"
        places = lambda payload: switched_places(buff_as_ability(payload, TALENT), Known(), TALENT)
        self.assertEqual(places({**ability(one), "target_rule": "self"})["gained"], ["1.0"])
        self.assertIsNone(places({**ability(one), "target_rule": "friendly"}))
        self.assertIsNone(places({**ability({**one, "target_overrides": [{"type": "aoe_sphere"}]}), "target_rule": "self"}))
        # The same in a buff that this one starts.
        starts = {**branch(1), "actions": [{"action_type": "call_effect", "effect": 2}]}
        buff = lambda first: {"fqn": "abl.x", "type": "active", "target_rule": "self", "effects": [{"number": 1, "entry": True, "branches": [first]}, {"number": 2, "branches": [one]}]}
        self.assertEqual(places(buff(starts))["gained"], ["2.0"])
        self.assertIsNone(places(buff({**starts, "target_overrides": [{"type": "trigger_target"}]})))

    def test_asking_for_its_buff_is_asking_for_the_passive(self):
        payload = ability(branch(1, asks(kind="has_effect", count=1)))
        self.assertIsNone(switched_places(payload, Known(), TALENT))
        self.assertEqual(switched_places(buff_as_ability(payload, TALENT), Known(), TALENT)["gained"], ["1.0"])
        stacks = ability(branch(1, asks(kind="has_effect", count=3)))
        self.assertEqual(buff_as_ability(stacks, TALENT), stacks)


class SettleTests(unittest.TestCase):
    def test_without_a_discipline_nothing_is_decided(self):
        for item in ({"type": "is_discipline", "actor": "caster", "disciplines": ["dis.x.y"]}, asks()["list"][0]):
            self.assertEqual(settle({"condition": "1"}, {"1": item}, Known()), {"condition": item})


class ForeignEffectTests(unittest.TestCase):
    KNOWN = Known("dis.x.y", foreign=frozenset({"tag.theirs", "tag.theirs_too"}))

    def left(self, known=KNOWN, **more):
        item = {"id": "1", "type": "has_effect", "negated": False, "actor": "target", "from_actor": "caster", "count": 1, "tags": ["tag.theirs"], **more}
        return settle({"condition": "1"}, {"1": item}, known)

    def test_an_effect_only_other_disciplines_apply_is_never_yours(self):
        self.assertIs(self.left(), False)
        self.assertIs(self.left(negated=True), True)
        self.assertIs(self.left(tags=["tag.theirs", "tag.theirs_too"]), False)

    def test_left_open_when_it_could_be_there(self):
        for more in ({"from_actor": "actor_1"}, {"tags": ["tag.theirs", "tag.mine"]}, {"tags": []}, {"count": 0}, {"ability_spec": "abl.x"}, {"known": Known()}):
            self.assertIn("condition", self.left(**more), more)


class DeadEndTests(unittest.TestCase):
    """A trigger that only applies effects which do nothing for this discipline."""

    def never(self, *branches, **more):
        calls = [branch(1), branch(2, actions=[{"action_type": "call_effect", "effect": 2}])]
        payload = {"effects": [{"number": 1, "entry": True, "branches": calls}, {"number": 2, "branches": list(branches), **more}]}
        return for_discipline(payload, Known("dis.x.y", elsewhere=frozenset({"tal.gone"})))[1]

    def test_left_out_with_its_trigger(self):
        self.assertEqual(self.never(branch(1, asks("tal.gone"))), ["1.1", "2", "2.0"])
        self.assertEqual(self.never(branch(1), conditions=asks("tal.gone")), ["1.1", "2"])

    def test_kept_when_a_part_runs_or_it_lasts(self):
        self.assertEqual(self.never(branch(1, asks("tal.gone")), branch(2)), ["2.0"])
        self.assertEqual(self.never(branch(1, asks("tal.gone")), duration=6.0), ["2.0"])  # still there to be checked for


class HolderTests(unittest.TestCase):
    """Who has an effect, followed from where it starts."""

    @staticmethod
    def starts(trigger="on_apply", to="target", override=None):
        return {"triggers": [{"trigger": trigger}], "actions": [{"action_type": "call_effect", "effect": 2, "to_actor": to}],
                "target_overrides": [{"type": override}] if override else None}

    def second(self, first, slot="Other", kind="passive", rule=None):
        effects = [{"number": 1, "entry": True, "slot_type": "conSlotEffectOther", "branches": [first]}, {"number": 2, "slot_type": "conSlotEffect" + slot, "branches": []}]
        return effect_holders({"type": kind, "target_rule": rule, "effects": effects})[2]

    def test_from_a_passive(self):
        self.assertEqual(self.second(self.starts()), "you")
        self.assertEqual(self.second(self.starts("on_damage_dealt", override="trigger_target")), "enemy")
        self.assertEqual(self.second(self.starts("on_healing_dealt", override="trigger_target")), "target")
        self.assertEqual(self.second(self.starts(override="raid_members")), "any")
        self.assertEqual(self.second(self.starts("on_damage_dealt", override="trigger_target"), "Positive"), "unsure")

    def test_from_an_ability(self):
        for rule, who in (("self", "you"), ("attackable", "enemy"), ("friendly", "target"), ("ground", "any")):
            self.assertEqual(self.second(self.starts(), kind="active", rule=rule), who)
            self.assertEqual(self.second(self.starts(to="caster"), kind="active", rule=rule), "you")
        self.assertEqual(self.second(self.starts(), "Negative", "active", "self"), "enemy")
        self.assertEqual(self.second(self.starts(), "Positive", "active", "attackable"), "unsure")


class ReachesNothingTests(unittest.TestCase):
    PAYLOAD = {"effects": [{"number": n, "branches": [{"actions": [{}, {}]}]} for n in (1, 2, 3, 4)]}

    def test_every_action_has_to_miss(self):
        miss, hit, other = {"named": ["abl.gone"], "targets": []}, {"named": ["abl.here"], "targets": [{}]}, {"named": [], "targets": []}
        rows = {"1.0.0": miss, "1.0.1": miss, "2.0.0": miss, "2.0.1": hit, "3.0.0": miss, "3.0.1": other, "4.0.0": miss, "4.0.1": miss}
        self.assertEqual(missing_targets(self.PAYLOAD, ["4"], rows), {"1": ["abl.gone"]})

    def test_who_checks_for_the_effect(self):
        self.assertTrue(checks_effect({"a": [{"type": "has_effect", "tags": ["tag.a"]}]}, "abl.x", {"tag.a"}))
        self.assertTrue(checks_effect({"trigger": "on_effect_received", "ints": {"ability_spec": "abl.x"}}, "abl.x", set()))
        self.assertFalse(checks_effect({"tags": ["tag.a"], "type": "active"}, "abl.x", {"tag.a"}))


@unittest.skipUnless(DB.is_file(), "no node viewer database on this computer")
class RealDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from extractor.viewer_data import ViewerData
        cls.data = ViewerData(DB)

    @classmethod
    def tearDownClass(cls):
        cls.data.close()

    def test_leeching_hunger_shows_what_it_does_in_leeching_strike(self):
        node = self.data.node("tal.sith_inquisitor.skill.hatred.leeching_hunger", "dis.assassin.hatred")
        (row,) = node["switches"]
        self.assertEqual((row["name"], row["lost"]), ("Leeching Strike", []))
        self.assertIn("2", row["gained"])
        self.assertIsNotNone(row["without"])
        self.assertEqual([found["name"] for found in node["affects"]], ["Leeching Strike"])

    def test_a_set_bonus_and_the_ability_it_changes_name_each_other(self):
        node = self.data.node("abl.itm.setbonus.sow.inq_con.sin_shad.dps_burst_01", "dis.assassin.hatred")
        self.assertEqual([row["name"] for row in node["switches"]], ["Recklessness"])
        self.assertEqual([row["name"] for row in node["affects"]], ["Recklessness"])
        self.assertEqual([row["fqn"] for row in self.data.node(node["fqn"])["switches"]], ["abl.jedi_consular.force_potency", "abl.sith_inquisitor.recklessness"])

    def test_the_changed_ability_lists_the_talent_too(self):
        strike, hunger = "abl.sith_inquisitor.skill.hatred.leeching_strike", "tal.sith_inquisitor.skill.hatred.leeching_hunger"
        (row,) = [row for row in self.data.node(strike, "dis.assassin.hatred")["changed_by"] if row["fqn"] == hunger]
        self.assertEqual([link["what"] for link in row["links"]], ["switches on part of it"])
        self.assertIn({"from": hunger, "to": strike, "how": ["changes"]}, self.data.class_map("dis.assassin.hatred")["links"])

    def test_a_link_points_at_a_real_part_or_at_the_switched_ability(self):
        """The page for two abilities opens the part of the first that a link names. "Switches on part of it" names none."""
        page = (Path(__file__).resolve().parents[1] / "tools" / "node_viewer_ui.html").read_text(encoding="utf-8")
        self.assertIn('const SWITCHES = "switches on part of it";', page)
        for fqn, dis in (("tal.sith_inquisitor.skill.darkness.electrify", "dis.assassin.darkness"), ("tal.sith_inquisitor.skill.hatred.leeching_hunger", "dis.assassin.hatred")):
            node = self.data.node(fqn, dis)
            parts, switched = {str(effect["number"]) for effect in node["payload"].get("effects") or []}, {row["fqn"] for row in node["switches"]}
            self.assertTrue(switched)
            for row in node["affects"]:
                for link in row["links"]:
                    if link["what"] == "switches on part of it":
                        self.assertIn(row["fqn"], switched)
                    elif not link["place"].startswith("stat."):
                        self.assertIn(link["place"].split(".")[0], parts)

    def test_talents_to_pick_for_a_diagram(self):
        fqn, dis = "abl.sith_inquisitor.skill.madness.creeping_terror", "dis.sorcerer.madness"
        node = self.data.node(fqn, dis)
        talents = {row["name"]: row["fqn"] for row in node["choices"]}
        self.assertEqual([(row["name"], row["level"]) for row in node["choices"]], [("Plague Master", "27"), ("Downfall", "39"), ("Eternal Torment", "39")])
        self.assertEqual(self.data.node(fqn, "dis.assassin.hatred")["choices"], [])
        self.assertNotIn("choices", self.data.node(fqn))
        without, plague = self.data.picked(fqn, dis, []), self.data.picked(fqn, dis, [talents["Plague Master"]])
        self.assertGreater(len(without["never"]), len(plague["never"]))
        for answer in (without, plague):  # nothing is left open about these talents
            for fqn_ in talents.values():
                self.assertNotIn(fqn_, str(answer["when"]))
        self.assertEqual(self.data.picked(fqn, dis, ["tal.not.one.of.them"]), without)
        self.assertEqual(self.data.node(fqn, dis), node)  # asking changes nothing in the usual answer

    def test_a_talent_no_class_lists_never_applies(self):
        fqn = "abl.sith_inquisitor.skill.hatred.leeching_strike"
        self.assertEqual(self.data.node(fqn, "dis.assassin.hatred")["never"], ["3", "4"])  # both need Hand of Darkness
        self.assertEqual(self.data.node(fqn)["never"], [])

    def test_only_the_own_half_of_a_shared_passive(self):
        fqn = "abl.sith_inquisitor.skill.hatred.thrashing_terror"
        self.assertEqual(self.data.node(fqn, "dis.assassin.hatred")["never"], ["3", "3.0", "3.1"])  # Force Suppression and Sever Force
        self.assertEqual(self.data.node(fqn)["never"], [])

    def test_reaching_nothing_is_only_said_without_a_class_and_only_if_true_for_all(self):
        brand, dissipation = "abl.sith_inquisitor.skill.madness.mods.tier1.death_brand", "abl.itm.tactical.sow.bou_tro.pow_vang.pyro_plas.dmg_sust_01"
        self.assertNotIn("none", self.data.node(brand, "dis.sorcerer.madness"))
        (row,) = self.data.node(brand)["none"]["6"]["rows"]
        self.assertEqual((row["asks"]["name"], [(has["name"], has["same"]) for has in row["has"]]), ("Force Lightning", [("Maddening Torrent", False)]))
        node = self.data.node(dissipation)
        self.assertEqual(node["none"], {})  # one half works for Powertechs, the other for Vanguards
        self.assertEqual({tag.split(".")[-1]: [found["style"] for found in rows] for tag, rows in node["tagged"].items()},
                         {"flamethrower_ability": ["Powertech"], "energy_cell_ability": ["Vanguard"]})


if __name__ == "__main__":
    unittest.main()
