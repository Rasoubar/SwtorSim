"""Game node viewer: what a discipline loads, what changes an ability, and the local-only server."""

import json
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from collections import Counter
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

SWTORSIM_ROOT = Path(__file__).resolve().parents[1]
if str(SWTORSIM_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(SWTORSIM_ROOT / "src"))

from extractor.graph import NodeIndexEntry, NodeRecord
from extractor.viewer_attacks import build_list, list_path, read_list, stamp, start_building
import extractor.viewer_bosses as viewer_bosses_module
from extractor.viewer_bosses import MODES, hidden_folder, lair_folder, modes_of, npc_modes, adds_of_folder, answer, attack_hits, attack_parts, casters_of, fight_of, fight_of_npc, fight_title, fired_by, folded, is_leftover, is_minor, more_stacks, most, needs, one_name, operation_in, protection_detail, protections, reaches_others, reason, rule_text, rules, set_off_part, tag_givers, with_givers, with_more_stacks, works, worth_listing
from extractor.viewer_data import Loaded, ability_casters, class_links, discipline_view, effect_callers, gear_scope, node_links, sets_off, touches
from extractor import viewer_data, viewer_effects, viewer_tags  # noqa: E402
from extractor.viewer_effects import Scope, Stat, amount_text, for_discipline, read_stat_table, requirements, results, hits, stat_label, stat_scope, tag_names, variants, Known, cooldowns
from extractor.viewer_server import make_handler


def _record(fqn, base_class="x", **fields):
    entry = NodeIndexEntry(fqn, fqn, "0", base_class, "", 1, 0, 0)
    return NodeRecord(entry=entry, parsed=None, resolved_fields=[{"name": k, "value": v} for k, v in fields.items()])


def _apc(fqn, abilities, talents=()):
    return _record(fqn, ablPackageAbilitiesList=[{"key": a} for a in abilities],
                   ablPackageTalentsList=[{"key": t} for t in talents])


class DisciplineViewTests(unittest.TestCase):
    def setUp(self):
        dis = _record(
            "dis.assassin.hatred",
            disDisciplineTabName="Assassin", disDisciplinePackageName="Hatred",
            disDisciplinePackageIds={"list": ["apc.sith_inquisitor.assassin.hatred"]},
            disDisciplineUtilityPackageId="apc.sith_inquisitor.assassin.hatred_mods",
            disDisciplineUtilityBitToUnlockedAsset=[{"key": "1", "value": "abl.pick"}, {"key": "2", "value": "abl.swap"}],
            disDisciplineUnlockLevelToListOfUtilityChoices=[{"key": "23", "value": {"list": ["1", "2"]}}],
        )
        packages = [
            _apc("apc.sith_inquisitor.base", ["abl.gone", "abl.player.proficiency.saber"], ["tal.base"]),
            _apc("apc.sith_inquisitor.assassin.base", ["abl.old", "abl.kept", "abl.swapped"]),
            _apc("apc.sith_inquisitor.assassin.hatred", ["abl.new", "abl.pick"], ["tal.hatred"]),
        ]
        swaps = _record("replace", "ablAbilityReplacementInfo", ablAbilityReplacementMap=[
            {"key": "apc.sith_inquisitor.assassin.hatred", "value": [{"key": "abl.new", "value": "abl.old"}]},
            {"key": "apc.sith_inquisitor.assassin.hatred_mods", "value": [{"key": "abl.swap", "value": "abl.swapped"}]},
        ])
        gear = {
            "Ours": "abl.itm.tactical.sow.inq_con.sin_shad.hat_sen.dps_01",
            "Sorc": "abl.itm.tactical.sow.inq_con.sorc_sage.mad_bal.dmg_01",
            "Anyone": "abl.itm.legendary.generic.dps.berserkers",
        }
        self.view = discipline_view(dis, {p.entry.fqn: p for p in packages}, swaps, gear)
        self.rows = {r["fqn"]: r for g in self.view["groups"][:1] + self.view["groups"][2:] for r in g["entries"]}

    def test_statuses(self):
        expected = {
            "abl.new": "loaded", "abl.kept": "loaded", "tal.base": "loaded", "tal.hatred": "loaded",
            "abl.old": "replaced", "abl.swapped": "choice_replaced", "abl.pick": "tree",
            "abl.gone": "class_only", "abl.player.proficiency.saber": "hidden",
        }
        self.assertEqual({fqn: self.rows[fqn]["status"] for fqn in expected}, expected)
        self.assertEqual(self.rows["abl.old"]["by"], ["abl.new"])
        self.assertEqual((self.rows["abl.swapped"]["by"], self.rows["abl.swapped"]["level"]), (["abl.swap"], "23"))

    def test_tree_and_gear_groups(self):
        groups = {g["title"]: [r.get("item") or r["fqn"] for r in g["entries"]] for g in self.view["groups"]}
        self.assertEqual(groups["Skill tree"], ["abl.pick", "abl.swap"])
        self.assertEqual(groups["Implants and tacticals: Assassin"], ["Ours"])
        self.assertEqual(groups["Implants and tacticals: any class"], ["Anyone"])


class GearScopeTests(unittest.TestCase):
    def test_labels(self):
        for fqn, origin, style, want in (
            ("abl.itm.legendary.inq_con.dynamic_force", "jedi_consular", "sage", "class"),
            ("abl.itm.tactical.sow.war_kni.jug_guar.x", "sith_warrior", "juggernaut", "class"),
            ("abl.itm.legendary.bh_tr.powertech.combat_tech", "trooper", "specialist", "class"),
            ("abl.itm.legendary.bh_tr.powertech.combat_tech", "trooper", "commando", None),
            ("abl.itm.legendary.age_smu.mini_shield", "trooper", "commando", None),
            ("abl.itm.tactical.sow.generic.utility", "agent", "sniper", "any"),
        ):
            self.assertEqual(gear_scope(fqn, origin, style), want, fqn)


class TouchesTests(unittest.TestCase):
    TARGET = {"fqn": "abl.a", "tags": ["tag.force"], "effects": [{"tags": ["tag.dot"]}]}

    def test_exact_matches_only(self):
        source = {
            "stat_changes": [{"name": "STAT_x", "value": 0.1, "impact": {"fqn": "abl.a"}},
                             {"name": "STAT_y", "value": 0.2, "impact": {"fqn": "abl.a_plus"}}],
            "effects": [{"branches": [{
                "triggers": [{"trigger": "on_damage_dealt", "tags": ["tag.dot"]}],
                "conditions": {"list": [{"type": "has_effect", "actor": "target", "tags": ["tag.other"]}]},
                "actions": [{"action_type": "modify_cooldown", "ints": {"ability_spec": "abl.a"}},
                            {"action_type": "modify_cooldown", "ints": {"ability_spec": 0}}],
            }]}],
        }
        got = {(r["how"], r["what"], r["via"]) for r in touches(source, self.TARGET)}
        self.assertEqual(got, {("changes", "STAT_x 0.1", "abl.a"), ("reacts to", "on_damage_dealt", "tag.dot"),
                               ("changes", "modify_cooldown", "abl.a")})


class AppliedByTests(unittest.TestCase):
    def test_callers_and_casters(self):
        call = {"action_type": "call_effect", "effect": 2}
        payload = {"effects": [
            {"number": 1, "name": "Buff", "branches": [
                {"actions": [{"action_type": "damage"}]},
                {"actions": [call, call, {**call, "effect": 3, "results": ["effResultCrit"]}]},
            ]},
            {"number": 2, "branches": [{"actions": [{"action_type": "execute_ability", "ints": {"ability_spec": "abl.b"}}]}]},
        ]}
        self.assertEqual(effect_callers(payload), {
            2: [{"effect": 1, "branch": 1}], 3: [{"effect": 1, "branch": 1, "results": ["effResultCrit"]}]})
        self.assertEqual([row["effect"] for row in ability_casters(payload, "abl.b")], [2])
        self.assertEqual(ability_casters(payload, "abl.c"), [])
        self.assertEqual(effect_callers({"fqn": "tal.x"}), {})


class SetsOffTests(unittest.TestCase):
    MELEE = {"trigger": "on_damage_dealt", "ints": {"weapon_mode": 2, "spell_type": 1, "damage_type": 5}}

    @staticmethod
    def attack(fqn="abl.sith_warrior.x", tags=(), effect_tags=(), **action):
        return {"fqn": fqn, "type": "active", "tags": list(tags), "effects": [
            {"number": 1, "tags": list(effect_tags), "branches": [{"actions": [{"action_type": "damage", **action}]}]}]}

    def test_kind_of_hit(self):
        weapon = {"hand": "main", "attack_type": 1, "spell_type": 1, "slots": ["5"]}
        self.assertTrue(sets_off(self.attack(**weapon), self.MELEE))
        self.assertFalse(sets_off(self.attack(attack_type=3, spell_type=3, damage_type=1), self.MELEE), "Force attack")
        self.assertFalse(sets_off(self.attack(**{**weapon, "slots": ["2"]}), self.MELEE), "ranged slot")
        self.assertFalse(sets_off(self.attack(hand="main"), self.MELEE), "no slot stored: not guessed")
        self.assertFalse(sets_off({"fqn": "abl.buff", "type": "active", "effects": []}, self.MELEE), "no damage")

    def test_tags_ability_and_use(self):
        used = {"trigger": "on_ability_post_activate", "tags": ["tag.spender"], "excluded_tags": ["tag.not"]}
        self.assertTrue(sets_off(self.attack(tags=["tag.spender"]), used))
        self.assertFalse(sets_off(self.attack(tags=["tag.spender", "tag.not"]), used))
        self.assertFalse(sets_off({**self.attack(tags=["tag.spender"]), "type": "passive"}, used))
        named = {"trigger": "on_ability_activate", "ints": {"ability_spec": "abl.other"}}
        self.assertFalse(sets_off(self.attack(), named))
        self.assertFalse(sets_off(self.attack(), {"trigger": "on_damage_taken"}), "enemy damage")
        self.assertFalse(sets_off(self.attack(), {"trigger": "on_tick"}))


    def test_links_between_everything_loaded(self):
        weapon = self.attack(fqn="abl.sith_warrior.slash", hand="main", attack_type=1, slots=["5"])
        force = self.attack(fqn="abl.sith_warrior.scream", attack_type=3, spell_type=3, damage_type=1)
        buff = {"fqn": "abl.buff", "type": "active", "effects": [
            {"number": 1, "branches": [{"triggers": [self.MELEE], "actions": [{"action_type": "call_effect", "effect": 2}]}]},
            {"number": 2, "name": "Bleed", "branches": []}]}
        talent = {"fqn": "tal.a", "stat_changes": [{"name": "STAT_x", "value": 0.1, "impact": {"fqn": force["fqn"]}}]}
        everything = [Loaded(payload, {}) for payload in (weapon, force, buff, talent)]
        self.assertEqual(class_links(everything), [
            {"from": "abl.buff", "to": weapon["fqn"], "how": ["reacts to"]},
            {"from": "tal.a", "to": force["fqn"], "how": ["changes"]},
        ])
        pairs = [(a.fqn, b.fqn) for a in everything for b in everything if a is not b and node_links(a, b)]
        self.assertEqual(pairs, [(r["from"], r["to"]) for r in class_links(everything)], "map and node page agree")
        self.assertEqual(node_links(everything[2], everything[0]), [
            {"how": "reacts to", "what": "on_damage_dealt", "via": "melee hits", "kind": "melee hits",
             "place": "1.0", "then": ["Bleed"]}])


class ResultsTests(unittest.TestCase):
    """What a change reaches, from the stat path and the hits as stored in the game files."""

    STATS = {name: Stat(path, percent) for name, path, percent in (
        ("STAT_melee", "stat.cbt.melee.damage_bonus", False), ("STAT_crit", "stat.cbt.force.critical_chance", True),
        ("STAT_taken", "stat.cbt.damage_taken.scale_type_internal.modifier_percentage", True),
        ("STAT_armor", "stat.cbt.armor_penetration", True))}

    @staticmethod
    def payload(fqn, *effects, **more):
        return {"fqn": fqn, "type": "active", "target_rule": "self", "effects": [
            {"number": i, "entry": True, "name": name, "tags": tags, "slot_type": slot, "branches": [{"actions": actions}]}
            for i, (name, tags, slot, actions) in enumerate(effects, 1)], **more}

    def setUp(self):
        blow = {"action_type": "damage", "hand": "main", "slots": ["5"]}
        burn = {"action_type": "damage", "spell_type": 3, "damage_type": 4}
        self.slash = self.payload("abl.slash", ("Slash", [], "", [blow]), ("Bleeding", ["tag.dot"], "", [burn]))
        self.burn = self.payload("abl.burn", ("Burn", [], "", [burn]), tags=["tag.direct"])
        self.jab = self.payload("abl.jab", ("Jab", [], "", [blow]), tags=["tag.direct"])

    def reached(self, stat, slot="conSlotEffectPositive", **action):
        source = self.payload("abl.buff", ("Buff", [], slot, [{"action_type": "modify_stat", "stat": stat, **action}]))
        others = [(payload, hits(payload)) for payload in (self.slash, self.burn, self.jab)]
        row = results(source, others, self.STATS)["1.0.0"]
        return row["text"], row["scope"], {t["fqn"]: t["part"] for t in row["targets"]}

    def test_numbers_of_a_description(self):
        """Discharge: <<1>> is the damage of the second effect, seven ticks, <<2>> how long the third lasts."""
        token = lambda kind, effect, times=1.0, branch="18446744073709551615": {
            "ablDescriptionTokenType": f"ablDescriptionTokenType{kind}", "ablDescriptionTokenEffect": effect, "ablDescriptionTokenMultiplier": times, "ablDescriptionTokenSubEffect": branch}
        hit = lambda coeff: [{"action_type": "damage", "coeff": coeff, "shp_min": coeff / 10}]
        payload = {"effects": [{"number": 2, "branches": [{"index": 1, "actions": hit(1.0)}, {"index": 2, "actions": hit(0.5)}]}, {"number": 3, "duration": 18.0, "branches": []}]}
        found = viewer_effects.description_numbers([token("Damage", "2", 7.0, "2"), token("Duration", "3"), token("Duration", "2")], payload)
        self.assertEqual(found, [{"kind": "damage", "note": "coefficient 0.5, standard health 0.05, counted 7 times"}, {"kind": "duration", "seconds": 18.0}, {"kind": "duration"}])

    def test_condition_of_a_description(self):
        classes = [{"fqn": f"dis.{style.lower()}.{name.lower()}", "style": style, "name": name, "origin": origin}
                   for style, name, origin in (("Sniper", "Engineering", "agent"), ("Sniper", "Virulence", "agent"), ("Sage", "Seer", "jedi_consular"))]
        one = lambda kind, **more: {"cndConditionType": f"cndConditionType_{kind}", **more}
        dis = lambda *names: [one("IsDiscipline", cndDisciplineId=f"dis.{name}") for name in names]
        rows = {"tal.a": {"status": "choice", "level": 27}, "abl.b": {"status": "loaded"}}
        ask = lambda node, discipline="dis.sniper.engineering": viewer_effects.text_condition(node, classes, discipline, rows, {}.get, str.upper)
        self.assertEqual(ask({"cndConditions": dis("sniper.engineering")}), (True, "Engineering"))
        self.assertEqual(ask({"cndConditions": dis("sniper.engineering"), "x": 0}, "dis.sage.seer"), (False, "Engineering"))
        self.assertEqual(ask({"cndConditions": dis("sniper.engineering", "sniper.virulence"), "cndLogic": "cndLogicEnum_Or"}), (True, "Sniper"))
        self.assertEqual(ask({"cndConditions": [one("HasTalent", cndTalentId="tal.a")]}), (None, "if you picked TAL.A (level 27)"))
        self.assertEqual(ask({"cndConditions": [one("HasAbility", cndAbilityId="abl.b")]}), (True, "if you have ABL.B"))
        self.assertEqual(ask({"cndConditions": [one("HasAbility", cndAbilityId="abl.other")]})[0], False)
        self.assertEqual(ask({"cndConditions": [one("OfClass", cndOfClassClasses=[{"key": "class.pc.spy", "value": True}])]}), (True, "Sniper"))
        self.assertIsNone(ask({"cndConditions": [one("GlobalVariable")]})[0], "not explained by the files")
        self.assertIsNone(ask({"cndConditions": dis("sniper.engineering")}, "")[0], "no class picked")

    def test_stats_read_like_the_game_says_them(self):
        label, kind = viewer_effects.stat_label, viewer_effects.one_kind
        self.assertEqual(label("stat.cbt.damage_reduction.elemental"), "elemental damage reduction")
        self.assertEqual(label("stat.cbt.melee.glance_chance"), "melee shield chance")
        self.assertEqual(label("stat.abl.range.max"), "maximum range")
        self.assertEqual(kind("stat.cbt.damage_reduction.elemental"), ("stat.cbt.damage_reduction.@", "elemental"))
        self.assertEqual(kind("stat.cbt.damage_dealt.scale_channel_force.modifier_percentage"), ("stat.cbt.damage_dealt.scale_channel_@.modifier_percentage", "force"))
        self.assertIsNone(kind("stat.abl.cost.force"), "a resource, not a kind of attack")

    def test_a_whole_damage_type(self):
        self.assertEqual(self.reached("STAT_melee", amount_percent=0.03),
                         ("+3% melee damage bonus", "", {"abl.slash": "melee hits only", "abl.jab": ""}))
        self.assertEqual(self.reached("STAT_armor", amount_min=0.1, amount_max=0.1), ("+10% armor penetration", "you", {}))

    def test_named_abilities(self):
        text, scope, reached = self.reached("STAT_crit", tags=["tag.direct"], floats={"amount": 0.6})
        self.assertEqual((text, scope, reached), ("+60% force critical chance", "", {"abl.burn": ""}), "Jab has no Force hit")
        self.assertEqual(self.reached("STAT_crit", tags=["tag.dot"], floats={"amount": 0.6})[2], {"abl.slash": "Bleeding"})

    def test_debuffs_reach_your_hits_and_buffs_on_you_do_not(self):
        amount = {"amount_min": 0.07, "amount_max": 0.07}
        self.assertEqual(self.reached("STAT_taken", "conSlotEffectNegative", **amount),
                         ("+7% internal damage taken", "the enemy",
                          {"abl.slash": "internal hits only", "abl.burn": ""}))
        self.assertEqual(self.reached("STAT_taken", **amount)[1:], ("you", {}))
        self.assertEqual(self.reached("STAT_melee", "conSlotEffectNegative", amount_percent=-0.05)[1:], ("the enemy", {}))

    def test_a_tagged_trigger_still_needs_its_kind_of_hit(self):
        trigger = {"trigger": "on_damage_dealt", "tags": ["tag.direct"], "ints": {"weapon_mode": 2}}
        source = Loaded({"fqn": "abl.buff", "effects": [{"number": 1, "branches": [{"triggers": [trigger]}]}]}, {})
        burn, jab = Loaded(self.burn, {}), Loaded(self.jab, {})
        self.assertEqual(node_links(source, burn), [], "tag matches, but it is a Force hit")
        self.assertEqual([(r["how"], r["via"], r["kind"]) for r in node_links(source, jab)], [("reacts to", "tag.direct", "melee hits")])

    def test_what_never_runs_for_a_discipline(self):
        def only_if(op, *items):
            rows = [{"id": str(i), "actor": "caster", "negated": False, **item} for i, item in enumerate(items)]
            return {"list": rows, "logic": {"op": op, "operands": [{"condition": row["id"]} for row in rows]}}

        foreign = {"type": "has_ability", "comparison": "gte", "ability_spec": "abl.foreign"}
        unknown = {"type": "has_ability", "comparison": "gte", "ability_spec": "abl.set_bonus"}
        mine = {"type": "is_discipline", "disciplines": ["dis.mine"]}
        burn = {"action_type": "damage", "spell_type": 3}
        payload = {"fqn": "abl.x", "effects": [
            {"number": 1, "entry": True, "branches": [
                {"conditions": only_if("and", foreign, unknown), "actions": [{"action_type": "call_effect", "effect": 2}]},
                {"conditions": only_if("or", foreign, unknown), "actions": [burn]},
                {"conditions": only_if("and", {**foreign, "negated": True}, mine), "actions": [burn]},
                {"conditions": only_if("and", {**mine, "disciplines": ["dis.other"]}), "actions": [burn]}]},
            {"number": 2, "branches": [{"actions": [burn]}]}]}
        known = Known("dis.mine", frozenset({"abl.mine"}), frozenset({"abl.x", "abl.mine"}), frozenset({"abl.x", "abl.mine", "abl.foreign"}))
        kept, dead, when = for_discipline(payload, known)
        self.assertEqual(dead, ["1.0", "1.3", "2"], "2 is only reached from 1.0")
        self.assertEqual([hit["effect"] for hit in hits(kept)], [1, 1])
        self.assertEqual({place: value["condition"]["ability_spec"] for place, value in when.items()}, {"1.1": "abl.set_bonus"})

        always = {**foreign, "ability_spec": "abl.mine"}
        payload["effects"][0]["branches"] = [
            {"index": 2, "conditions": only_if("and", always, unknown), "actions": [burn]},
            {"index": 3, "run_if_none_ran": [2], "actions": [burn]},
            {"index": 4, "conditions": only_if("and", always), "actions": [burn]},
            {"index": 5, "run_if_none_ran": [4], "actions": [burn]}]
        kept, dead, when = for_discipline(payload, known)
        self.assertEqual(dead, ["1.3"], "1.2 always runs, so its otherwise never does")
        self.assertEqual(when["1.1"], {"otherwise": ["1.0"]})
        self.assertNotIn("1.2", when)

    def test_otherwise_follows_the_stored_chain(self):
        def unknown(name):
            row = {"id": "a", "actor": "caster", "negated": False, "type": "has_ability", "comparison": "gte", "ability_spec": name}
            return {"list": [row], "logic": {"condition": "a"}}

        def chain(*branches):
            payload = {"fqn": "abl.x", "effects": [{"number": 1, "entry": True, "branches": [
                {"index": i + 2, "actions": [], **branch} for i, branch in enumerate(branches)]}]}
            _, dead, when = for_discipline(payload, Known("dis.mine", frozenset({"abl.mine"}), frozenset(), frozenset({"abl.foreign"})))
            return dead, when

        # Obliterate: if / else if / else. The dead "else if" drops out, the first branch stays in the gate.
        dead, when = chain({"conditions": unknown("abl.a")}, {"run_if_none_ran": [2], "conditions": unknown("abl.foreign")}, {"run_if_none_ran": [2, 3]})
        self.assertEqual((dead, when["1.2"]), (["1.1"], {"otherwise": ["1.0"]}))
        dead, _ = chain({"conditions": unknown("abl.a")}, {"run_if_none_ran": [2]}, {"run_if_none_ran": [2, 3]})
        self.assertEqual(dead, ["1.2"], "the unconditional else ends the chain")
        # Creeping Terror: block, block, else. The else only checks the second block member.
        _, when = chain({"conditions": unknown("abl.a")}, {"run_if_none_ran": [2], "conditions": unknown("abl.b")}, {"run_if_none_ran": [3]})
        self.assertEqual(when["1.2"], {"otherwise": ["1.1"]})

        dead, _ = chain({"conditions": unknown("abl.a")}, {"run_if_none_ran": [2], "conditions": unknown("abl.a")})
        self.assertEqual(dead, ["1.1"], "it needs the very check that rules it out")

        hit = {"trigger": "on_damage_dealt", "ints": {"weapon_mode": 3}}
        for first, expected in [({**hit}, ["1.1"]), ({**hit, "floats": {"proc_chance_percent": 25.0}}, []),
                                ({**hit, "intervals": {"interval_61": 1.0}}, []), ({**hit, "tags": ["tag.a"]}, [])]:
            dead, _ = chain({"triggers": [first]}, {"run_if_none_ran": [2], "triggers": [hit]})
            self.assertEqual(dead, expected, first)
        use = [{"trigger": "on_ability_post_activate", "ints": {"ability_spec": name}} for name in ("abl.a", "abl.b")]
        self.assertEqual(chain({"triggers": [use[0]]}, {"run_if_none_ran": [2], "triggers": [use[1]]}), ([], {}), "never the same event")
        tick, start = [{"trigger": "on_tick", "tick_number": 0}], [{"trigger": "on_apply"}]
        _, when = chain({"triggers": tick, "conditions": unknown("abl.a")}, {"run_if_none_ran": [2], "triggers": start})
        self.assertEqual(when["1.1"], {"otherwise": ["1.0"]}, "another kind of trigger still counts through its conditions")

    def test_what_an_effect_needs(self):
        def check(kind, spec, **more):
            return {"condition": {"type": kind, "ability_spec": spec, "negated": False, **more}}

        def call(number):
            return {"actions": [{"action_type": "call_effect", "effect": number}]}

        gear = check("has_effect", "abl.itm.setbonus.x")
        talent = check("has_ability", "tal.x", comparison="gte")
        payload = {"effects": [{"number": 1, "entry": True, "branches": [call(2), call(3), call(3), {}]},
                               {"number": 2, "branches": [call(4), call(2)]}, {"number": 3, "branches": [{}]}, {"number": 4, "branches": [{}]}]}
        when = {"1.0": {"op": "and", "parts": [{"otherwise": ["1.1"]}, gear]}, "1.1": gear, "1.3": check("has_effect", "abl.burn"), "2.0": talent}
        both = [(True, ("abl.itm.setbonus.x",)), (True, ("tal.x",))]
        self.assertEqual(requirements(payload, when), {"1.0": both[:1], "1.1": both[:1], "2": both[:1], "2.0": both, "2.1": both[:1], "4": both, "4.0": both},
                         "3 can also start without the gear; a burn on the target is not gear")

    def test_hidden_cooldowns(self):
        lock = {"condition": {"type": "has_effect", "negated": True, "count": 1, "actor": "caster", "tags": ["tag.lock"]}}
        talent = {"condition": {"type": "has_ability", "ability_spec": "tal.x", "negated": False}}
        hit = [{"trigger": "on_damage_dealt"}]

        def call(*numbers, triggers=()):
            return {"triggers": list(triggers), "actions": [{"action_type": "call_effect", "effect": n} for n in numbers]}

        def marker(number, **more):
            return {"number": number, "is_hidden": True, "duration": 15.0, "effIgnoreAlacrity": False, "tags": ["tag.lock"], "branches": [], **more}

        def run(effects, when, acts=()):
            return cooldowns({"effects": effects}, when, set(acts))

        buff = {"number": 2, "duration": 15.0, "branches": []}
        direct = [{"number": 1, "entry": True, "branches": [call(2, 3, triggers=hit)]}, buff, marker(3)]
        found, limits, left = run(direct, {"1.0": lock})
        self.assertEqual((list(found), found[3]["seconds"], found[3]["alacrity"], list(limits), left), ([3], 15.0, True, ["1.0"], {}))
        self.assertEqual(run(direct, {"1.0": lock}, acts=[3])[0], {}, "its raw node does something, such as a slow")
        self.assertEqual(run([*direct[:2], marker(3, branches=[{"actions": [{"action_type": "damage"}]}])], {"1.0": lock})[0], {}, "a real effect")
        self.assertEqual(run(direct, {})[0], {}, "nothing checks for it")
        both = {"op": "and", "parts": [{"otherwise": ["1.1"]}, talent, lock]}
        self.assertEqual(run(direct, {"1.0": both})[2], {"1.0": {"op": "and", "parts": [{"otherwise": ["1.1"]}, talent]}})

        chain = [{"number": 1, "entry": True, "branches": [call(2, triggers=hit)]}, {"number": 2, "branches": [call(3)]}, marker(3)]
        self.assertEqual(list(run(chain, {"1.0": lock})[1]), ["1.0"], "started by the effect it applies")
        self.assertEqual(list(run(chain, {"1.0": lock, "2.0": talent})[1]), [], "only started with the talent")
        self.assertEqual(run(chain, {"1.0": lock, "2.0": talent})[2]["1.0"]["cooldown"]["effect"], 3)

        def siblings(chance):
            rolled = [{"trigger": "on_tick", "floats": {"proc_chance_percent": chance}}]
            return [{"number": 1, "entry": True, "branches": [call(2, triggers=rolled), call(3, triggers=rolled)]}, buff, marker(3)]
        same = run(siblings(100), {"1.0": lock, "1.1": lock})[1]
        self.assertEqual({place: rows[0]["common"] for place, rows in same.items()}, {"1.0": False, "1.1": False}, "another branch on the same event starts it")
        used = [{"trigger": "on_ability_post_activate"}]
        two = [{"number": 1, "entry": True, "branches": [call(2, 3, triggers=hit), call(2, 3, triggers=used)]}, buff, marker(3)]
        self.assertEqual({place: rows[0]["common"] for place, rows in run(two, {"1.0": lock, "1.1": lock})[1].items()}, {"1.0": True, "1.1": True}, "two triggers, one cooldown")
        self.assertEqual(list(run(siblings(50), {"1.0": lock, "1.1": lock})[1]), ["1.1"], "each branch rolls its own chance")

    def test_versions_and_names(self):
        def burn(coeff, health):
            return {"action_type": "damage", "spell_type": 3, "coeff": coeff, "shp_min": health, "shp_max": health}

        payload = {"fqn": "abl.x", "tags": ["tag.x"], "effects": [
            {"number": 2, "name": "Burn_2", "tags": ["tag.x", "tag.burn"], "branches": [
                {"triggers": [{"trigger": "on_apply"}], "actions": [burn(0.4485, 0.04485)]},
                {"triggers": [{"trigger": "on_apply"}], "actions": [burn(0.39, 0.039)]},
                {"triggers": [{"trigger": "on_tick"}], "actions": [burn(0.8, 0.08)]}]}]}
        self.assertEqual(variants(payload), {"2.0.0": {
            "text": "15% stronger", "note": "coefficient 0.4485 instead of 0.39; standard health 0.04485 instead of 0.039"}})

        def blow(coeff, health, amp):
            return {**burn(coeff, health), "spell_type": 1, "hand": "main", "slots": ["5"], "amp": amp}

        def second(*blows):
            return variants({"fqn": "abl.y", "effects": [{"number": 1, "branches": [{"actions": list(blows)}]}]})["1.0.1"]

        uneven = second(blow(1.86, 0.186, 0.24), blow(2.139, 0.2139, 0.276))
        self.assertEqual(uneven["text"], "stronger version", "Leeching Strike: the weapon part grows by 2.9%, not 15%")
        self.assertIn("weapon damage 127.6% instead of 124%", uneven["note"])
        self.assertEqual(second(blow(1.0, 0.1, 0.27), blow(1.22, 0.122, 0.5494))["text"], "22% stronger")
        self.assertEqual(second(blow(1.0, 0.1, -0.66), blow(3.0, 0.3, -1.0))["text"], "different version")
        names = tag_names([("X", payload), ("Y", {"fqn": "abl.y", "tags": ["tag.x"]})])
        self.assertEqual(names["tag.burn"], {"Burn": "abl.x"})
        self.assertEqual(names["tag.x"], {"X": "abl.x", "Y": "abl.y"}, "two abilities carry it")

    def test_stat_paths_and_amounts(self):
        self.assertEqual(stat_scope("stat.cbt.damage_done.modifier_percentage"), Scope("dealt", None))
        self.assertIsNone(stat_scope("stat.cbt.force.force_regen_rate"))
        self.assertIsNone(stat_scope("stat.abl.time.cooldown"))
        self.assertEqual(stat_label("stat.abl.cost.force"), "force cost")
        self.assertEqual(amount_text(-15, False, "stat.abl.time.cooldown"), "-15s")
        table = [{"name": "modStatDescriptions", "value": [{"key": "STAT_x", "value": [
            {"name": "modStatFqn", "value": "stat.x"},
            {"name": "modStatDisplayNumberFormat", "value": "guiTooltipNumberFormat_Percent"}]}]}]
        self.assertEqual(read_stat_table(table), {"STAT_x": Stat("stat.x", True)})


class FightTests(unittest.TestCase):
    BESTIA = "abl.operation.oricon.palace.boss.bestia"

    def test_every_difficulty_is_the_same_fight(self):
        for path, fight in (
            (f"{self.BESTIA}.larva.swat", self.BESTIA),
            ("abl.operation.yavin_4.enemy.difficulty_1.boss.rock_force_beast.leap", "abl.operation.yavin_4.boss.rock_force_beast"),
            ("abl.qtr.1x1.raid.karaggas_palace.enemy.boss.boss_3_kintan.boss.difficulty_2.cleave",
             "abl.qtr.1x1.raid.karaggas_palace.boss.boss_3_kintan"),
            ("abl.npc.ability.custom.flashpoint.eternity_vault.gharj.difficulty_4.stomp",
             "abl.npc.ability.custom.flashpoint.eternity_vault.gharj"),
            ("abl.operation.ossus_lair.boss.trash.shot", None), ("abl.operation.dxun.boss.achievement_rewards", None),
            ("abl.operation.iokath.trash.fire_droid.burst", None), ("abl.sith_warrior.saber_ward", None),
        ):
            self.assertEqual(fight_of(path), fight, path)
        self.assertEqual(fight_title(self.BESTIA), ("Oricon Palace", "Bestia"))

    def test_npc_goes_where_its_abilities_are_else_by_its_own_path(self):
        station = "abl.operation.deepstation.boss.ip_cpt"
        known = {self.BESTIA, station}
        npc = "npc.operation.oricon.palace.enemy.difficulty_1.boss.dread_master_bestia.dread_master_bestia"
        self.assertEqual(fight_of_npc(npc, ["abl.npc.x", f"{self.BESTIA}.bestia.a"], known), self.BESTIA)
        self.assertIsNone(fight_of_npc(npc, ["abl.npc.x"], known))
        self.assertEqual(fight_of_npc("npc.operation.deepstation.difficulty_1.boss.ip_cpt.ip_cpt", ["abl.npc.x"], known), station)
        self.assertEqual(fight_of_npc("npc.operation.deepstation.difficulty_1.boss.ip_cpt.reaper", [f"{self.BESTIA}.larva.a"], known), station,
                         "an add that borrows another fight's attacks stays in its own")

    def test_bosses_outside_the_raid_folders(self):
        for npc, folder in (("npc.event.gree.lair_boss.difficulty_1.gree_lair_boss", "abl.event.gree.lair_boss"),
                            ("npc.event.rakghoul.lair.boss_raid_01", "abl.event.rakghoul.lair"),
                            ("npc.daily_area.ziost.lair_boss.difficult_1.boss_monolith", "abl.daily_area.ziost.lair_boss")):
            self.assertEqual(lair_folder(npc), folder)
            self.assertEqual(fight_of(folder + ".smash", [folder]), folder)
            self.assertEqual(fight_of_npc(npc, [], {folder}, [folder]), folder)
        self.assertIsNone(lair_folder("npc.operation.deepstation.difficulty_1.boss.ip_cpt.ip_cpt"), "it has a raid folder")
        self.assertIsNone(fight_of("abl.event.gree.lair_boss_2.smash", ["abl.event.gree.lair_boss"]))

    def test_a_boss_stored_with_the_trash(self):
        raid = "abl.qtr.1x6.raid.darvannis."
        folder = hidden_folder(["abl.npc.ability.utility.no_xp", raid + "enemy.trash.shared.flurry", raid + "enemy.trash.secret.hate_pulse", raid + "enemy.trash.secret.death_mark"])
        self.assertEqual(folder, raid + "trash.secret")
        self.assertIsNone(hidden_folder(["abl.npc.ability.utility.no_xp"]))
        self.assertEqual(fight_of(raid + "enemy.trash.secret.hate_pulse", [folder]), folder)
        self.assertEqual([fight_title(raid + path)[0] for path in ("trash.secret", "trash.cave.secret", "boss.wraid")], ["Darvannis"] * 3, "the operation goes by this")

    @staticmethod
    def effect(number, name, *actions, **more):
        return {"number": number, "name": name, "branches": [{"actions": list(actions)}], **more}

    def test_a_part_with_its_own_name_or_kind_is_its_own_row(self):
        shot = {"action_type": "damage", "hand": "main", "slots": ["5"], "shp_max": 0.08}
        blast = {"action_type": "damage", "spell_type": 3, "damage_type": 4, "shp_max": 0.2}
        payload = {"name": "Energized Shot", "effects": [
            self.effect(2, "Energized Shot", shot), self.effect(4, "Shadow Mass", blast),
            self.effect(5, "Energized Shot", {**blast, "shp_max": 0.3}), self.effect(6, "Energized Shot_6", shot),
            self.effect(7, "[HIDDEN]Target", shot), self.effect(8, "roar 4", shot), self.effect(9, "Ayhis &amp; Eru", shot), self.effect(10, "Empty")]}
        self.assertEqual([(name, hits[0]["type"]) for name, hits in attack_parts(payload)],
                         [("Energized Shot", "weapon"), ("Energized Shot", "internal"), ("Shadow Mass", "internal"),
                          ("Ayhis & Eru", "weapon")])

    def test_leftovers_of_the_makers(self):
        fight = "abl.operation.enigma.boss.last_daughter."
        for path, leftover in (
            ("phase1.acolytes.test_25_health", True), ("test.thats_it_for_us", True), ("debugging.activate_only_overcharge", True),
            ("scyva.utility_dev_nuke", True),
            ("freeze_tag.freeze_tag_cast_test", False), ("huntmaster.flying_fortress_wip", False),
            ("pillars.device_blast", False), ("pillars.greatest_blow", False), ("pillars.testament", False),
        ):
            self.assertEqual(is_leftover(fight + path), leftover, path)

    def test_damage_a_passive_does_to_its_owner_is_no_attack(self):
        god, call = {"action_type": "damage", "spell_type": 2, "damage_type": 9}, {"action_type": "call_effect", "effect": 2, "to_actor": "target"}

        def left(kind, *branches, second=()):
            effects = [{"number": 1, "entry": True, "branches": list(branches)}, {"number": 2, "entry": False, "branches": list(second)}]
            return [name for name, _ in attack_parts(reaches_others({"name": "X", "type": kind, "effects": effects}))]
        jet, around = [{"trigger": "on_effect_received"}], [{"type": "aoe_sphere"}]
        self.assertEqual(left("passive", {"triggers": jet, "actions": [god]}), [], "the bull hit by Acidic Jet")
        self.assertEqual(left("passive", {"triggers": jet, "actions": [call]}, second=[{"actions": [god]}]), [])
        self.assertEqual(left("passive", {"triggers": jet, "target_overrides": around, "actions": [call]}, second=[{"actions": [god]}]), ["X"])
        self.assertEqual(left("passive", {"triggers": [{"trigger": "on_damage_dealt"}], "actions": [god]}), ["X"], "someone else is part of it")
        self.assertEqual(left("active", {"triggers": jet, "actions": [god]}), ["X"])

    def test_who_casts_an_attack_that_another_one_sets_off(self):
        def fire(ability, actor=2, kind="execute_ability"):
            return {"action_type": kind, "ints": {"ability_spec": ability, "from_actor": actor}}
        fired = {name: fired_by({"effects": [self.effect(1, "", *actions)]}) for name, actions in {
            "abl.listed": [fire("abl.link"), fire("abl.on_target", 3), fire("abl.pool", None, "create_area_effect"), fire("abl.other", 2, "dispel")],
            "abl.link": [fire("abl.damage"), fire("abl.listed"), fire("abl.both")],
            "abl.stray": [fire("abl.both", 3), fire("abl.alone")]}.items()}
        self.assertEqual(casters_of(["abl.listed"], fired), {name: {"abl.listed"} for name in ("abl.link", "abl.pool", "abl.damage")})

    def test_operation_name_in_achievement_texts(self):
        for text, name in (
            ('Defeated Dread Master Bestia in the "The Dread Palace" operation on 16-person veteran mode.', "The Dread Palace"),
            ('Defeated Gharj in "The Eternity Vault" operation on 8-person veteran mode.', "The Eternity Vault"),
            ('Defeated IP-CPT in the "R4 Anomaly" Operation on Story Mode.', "R4 Anomaly"),
            ("Defeat Kenox Oro in the Children of Nul Operation on Story Mode.", "Children of Nul"),
            ("In The Nature of Progress operation, on Veteran or higher difficulty, defeat Red.", "The Nature of Progress"),
            ("Defeated Colossal Monolith on 8-person story mode.", None),
        ):
            self.assertEqual(operation_in(text), name, text)

    def test_folder_names_the_add(self):
        npcs = [{"fqn": f"npc.x.{name}", } for name in ("tyth", "add_beam", "add_lava", "boss_mando", "mando_add", "railgun_blue")]
        found = lambda *folders: [npc["fqn"][6:] for npc in adds_of_folder(list(folders), npcs)]
        self.assertEqual(found("adds", "beam"), ["add_beam"])
        self.assertEqual(found("adds", "mando"), ["mando_add"], "not the boss of that name")
        self.assertEqual(found("adds", "railgun"), ["railgun_blue"])
        self.assertEqual(found("adds", "shared"), ["add_beam", "add_lava", "mando_add"])
        self.assertEqual(found("tyth", "beam"), [], "only inside a folder of adds")

    def test_raid_modes_of_an_enemy(self):
        self.assertEqual([sorted(modes_of(flags)) for flags in ("1", "10", "12", None)], [["8S"], ["16M", "16V", "8M", "8V"], ["16M", "16S", "16V"], []])
        npcs = [{"fqn": "npc.operation.x.difficulty_1.boss.a.a", "flags": None}, {"fqn": "npc.operation.x.difficulty_2.boss.a.a", "flags": "2"},
                {"fqn": "npc.operation.x.difficulty_1.boss.a.b", "flags": None}]
        npc_modes(npcs)
        self.assertEqual([len(npc["modes"]) for npc in npcs], [4, 2, 6], "an enemy without flags is not in a mode another version has")

    def test_one_name_for_a_fight(self):
        self.assertEqual(one_name(["Engine Antechamber", "Vunsilla Akossa"], ["Vunsilla Akossa"]), "Vunsilla Akossa")
        self.assertEqual(one_name(["Lights Out", "According to Plan", "Lights Out"], []), "Lights Out / According to Plan")
        self.assertIsNone(one_name([], ["Gharj"]))
        self.assertEqual(most(Counter(a=3, b=2)), "a")
        self.assertIsNone(most(Counter(a=1, b=1)), "an NPC folder shared by several fights names none of them")
        self.assertIsNone(most(Counter()))


class BossAccuracyTests(unittest.TestCase):
    """Bosses that always have more accuracy, like Izax: +110% melee and ranged from a passive without a name."""

    @staticmethod
    def passive(*branches, kind="passive", **effect):
        return {"type": kind, "name": "Test", "effects": [{"number": 1, "entry": True, "slot_type": "conSlotEffectPositive", "branches": list(branches), **effect}]}

    @staticmethod
    def stats(what="accuracy", amount=1.1, channels=("melee", "ranged"), **branch):
        return {"triggers": [{"trigger": "on_apply"}], **branch,
                "actions": [{"action_type": "modify_stat", "stat": f"STAT_cbt_{c}_{what}", "amount_percent": 0.0, "amount_min": amount} for c in channels]}

    def test_only_what_a_passive_always_gives(self):
        always = viewer_bosses_module.always_accurate
        health = {"conditions": {"logic": {}}, "triggers": [{"trigger": "on_apply"}], "actions": [{"action_type": "modify_stat", "stat": "STAT_health_max", "amount_percent": 6.9}]}
        self.assertEqual(always(self.passive(health, self.stats(amount=1.100000023841858))), {"melee": 1.1, "ranged": 1.1})
        for name, payload in {
            "an ability it uses": self.passive(self.stats(), kind="active"),
            "runs out": self.passive(self.stats(), duration=10.0),
            "set off later": self.passive(self.stats(), entry=False),
            "needs something": self.passive(self.stats(conditions={"logic": {}})),
            "when hit": self.passive(self.stats(triggers=[{"trigger": "on_damage_taken"}])),
            "less accuracy": self.passive(self.stats(amount=-0.15)),
            "defense": self.passive(self.stats("defense")),
        }.items():
            self.assertEqual(always(payload), {}, name)

    def test_the_boost_goes_to_the_one_who_has_it(self):
        of = viewer_bosses_module.accuracy_of
        boss, add = {"fqn": "npc.boss"}, {"fqn": "npc.add"}
        boosts = {"abl.x.boss.passive": {"melee": 1.1}}
        owners = {"abl.x.boss.passive": [boss], "abl.x.boss.cannon": [boss, {"fqn": "npc.cine_boss"}], "abl.x.boss.lent": [add], "abl.x.adds.bite": [add]}
        self.assertEqual(of("abl.x.boss.cannon", boosts, owners), ({"melee": 1.1}, False))
        self.assertEqual(of("abl.x.boss.lent", boosts, owners), ({}, False), "in the boss's folder, but an add uses it")
        self.assertEqual(of("abl.x.adds.bite", boosts, owners), ({}, False))
        self.assertEqual(of("abl.x.boss.scripted", boosts, owners), ({"melee": 1.1}, True), "no enemy lists it: its folder decides, and that is assumed")
        self.assertEqual(of("abl.x.adds.scripted", boosts, owners), ({}, False))
        self.assertEqual(of("abl.x.boss.cannon", {}, owners), ({}, False), "a normal boss")

    def test_a_row_of_several_difficulties_has_what_all_of_them_have(self):
        in_all = viewer_bosses_module.in_all
        self.assertEqual(in_all([{"melee": 1.1, "ranged": 1.1}, {"melee": 0.5}]), {"melee": 0.5})
        self.assertEqual((in_all([{"melee": 1.1}, {}]), in_all([])), ({}, {}))

    def test_what_changes_hits_for_a_while(self):
        weak = lambda amount, most: self.passive(self.stats("defense", amount), kind="active", name="Melee Vulnerability", entry=False, duration=6.0,
                                                 slot_type="conSlotEffectNegative", stack_charge={"scales_with_stack_charge": True, "max": most})
        found = viewer_bosses_module.for_a_while({
            "abl.x.swipe_1": weak(-0.15, 5), "abl.x.swipe_2": weak(-1.0, 10), "abl.x.always": self.passive(self.stats()),
            "abl.x.hunter": self.passive(self.stats(amount=3.0), kind="active", name="The Ultimate Hunter"),
            "abl.x.blind": self.passive(self.stats(amount=-0.3), name="Blinded", slot_type="conSlotEffectNegative")}, ["abl.x.always"])
        self.assertEqual([(row["name"], row["what"], row["amounts"], row["stacks"]) for row in found],
                         [("Melee Vulnerability", "defense", [-1.0, -0.15], 10), ("The Ultimate Hunter", "accuracy", [3.0, 3.0], 1)])

    def test_from_the_files_to_the_page(self):
        """A small fight through `boss`: the cannon gets the boost of its boss, the drone's shot does not."""
        from collections import OrderedDict
        from threading import RLock
        from extractor.viewer_data import ViewerData
        from types import SimpleNamespace
        home = "abl.operation.x.boss.izax"
        hit = {"branches": [{"triggers": [{"trigger": "on_apply"}], "actions": [{"action_type": "damage", "hand": "main", "slots": ["5"], "spell_type": 1}]}],
               "number": 1, "entry": True, "tags": [], "slot_type": "conSlotEffectNegative"}
        payloads = {f"{home}.izax.passive_health": self.passive(self.stats()), f"{home}.izax.cannon": {"type": "active", "name": "Cannon", "effects": [hit]},
                    f"{home}.drone.shot": {"type": "active", "name": "Shot", "effects": [hit]}}
        npc = lambda name, *own: {"fqn": f"npc.operation.x.boss.izax.{name}", "name": name, "abilities": [f"{home}.{a}" for a in own], "modes": {"8S"}, "rank": 2, "flags": None}
        data = object.__new__(ViewerData)
        data._lock, data._attacks, data._awhile, data._lairs = RLock(), OrderedDict(), {}, ()
        data._raid_fights = lambda: {home: {"abilities": list(payloads), "npcs": [npc("izax", "izax.passive_health", "izax.cannon"), npc("drone", "drone.shot")]}}
        data._fight_names = lambda: {home: {"modes": {"8S"}, "operation": "X", "name": "Izax", "place": None}}
        data._entry = lambda kind, fqn: SimpleNamespace(fqn=fqn, bucket_path="")
        data._record, data._payload = lambda entry: entry, lambda record: payloads[record.fqn]
        data._cooldowns, data._passed_on = lambda *args: [], lambda key: {}
        for _ in range(2):  # the second time from what it kept
            boss = data.boss(home, "dis.a")
            self.assertEqual({a["name"]: a["accuracy"] for a in boss["attacks"]}, {"Cannon": {"melee": 1.1, "ranged": 1.1}, "Shot": {}})
            self.assertEqual(boss["awhile"], [])
            json.dumps(boss)  # sent and exported as JSON

    def test_sizes_are_sent_as_numbers(self):
        """The page works with these; it must never read them out of the text."""
        row = lambda kind, amount, channels=None, **more: {"kind": kind, "amount": amount, "channels": channels, "stacks": 1, "most": None, "late": False, "types": None, **more}
        size = lambda *args, **more: tuple(viewer_bosses_module.protection_size(row(*args, **more)).values())
        self.assertEqual(size("defense", 0.35, {"melee", "ranged"}), ("defense", 35.0, 1, None, False))
        self.assertEqual(size("defense", 2.0, {"force", "tech"}), ("resist", 200.0, 1, None, False))
        self.assertEqual(size("defense", 200.0, {"melee"}), ("defense", None, 1, None, False), "full defense")
        self.assertEqual(size("armor", 0.4, stacks=5, most=[8, "Talent"], late=True), ("armor", 40.0, 5, [8, "Talent"], True))
        self.assertEqual([size(kind, 1.0)[1] for kind in ("reflect", "absorb_pool", "heal_fixed")], [0, 0, 0], "no percentage")
        self.assertEqual(viewer_bosses_module.protection_detail(row("armor", 0.4, stacks=5, most=[8, "Talent"], tick=None, when="", needs=[])), "per stack, up to 5 (8 with Talent)")

    def test_the_page_reads_no_numbers_from_text(self):
        page = (Path(__file__).resolve().parents[1] / "tools" / "node_viewer_ui.html").read_text(encoding="utf-8")
        found = re.search(r"\b[po]\.(text|detail)\.match|\.test\([po]\.(text|detail)\)", page)
        self.assertIsNone(found and found[0])


class CooldownTests(unittest.TestCase):
    """Cooldowns with the fields of the real ones, against the kinds of hit raid bosses make."""

    @staticmethod
    def attack(tags=(), slot=None, **action):
        action = {"action_type": "damage", **({"hand": "main", "slots": [slot], "spell_type": 1} if slot else {}), **action}
        return attack_hits({"effects": [{"number": 1, "tags": list(tags), "branches": [{"actions": [action]}]}]})

    @staticmethod
    def use(*actions, trigger=None, conditions=None, slot="conSlotEffectPositive"):
        payload = {"type": "active", "target_rule": "self", "effects": [{
            "number": 1, "entry": True, "slot_type": slot, "duration": 5.0, "conditions": conditions,
            "branches": [{"triggers": trigger or [{"trigger": "on_apply"}], "actions": list(actions)}]}]}
        return protections(payload, "dis.a", {"tal.has"}, {"tal.pick": "Pick"})

    @staticmethod
    def stat(name, amount):
        return {"action_type": "modify_stat", "stat": name, "amount_min": amount, "amount_percent": 0.0}

    def setUp(self):
        self.melee = self.attack(slot="5")
        self.force = self.attack(spell_type=3, damage_type=4, shp_max=0.3)
        self.area = self.attack(["tag.abl.utility.is_aoe"], spell_type=3, damage_type=4)
        self.god = self.attack(spell_type=2, damage_type=9)

    def level(self, rows, hits):
        return answer(rows, hits)["level"]

    def test_hits(self):
        self.assertEqual([(h["channel"], h["type"], h["aoe"]) for h in self.melee + self.force + self.area + self.god],
                         [("melee", "weapon", False), ("force", "internal", False), ("force", "internal", True), ("tech", "god", False)])

    def test_force_shroud(self):
        rows = self.use(self.stat("STAT_cbt_force_defense", 2.0), self.stat("STAT_cbt_tech_defense", 2.0))
        self.assertEqual([(r["kind"], r["channels"]) for r in rows], [("defense", {"force", "tech"})], "one protection, not two")
        self.assertEqual([self.level(rows, h) for h in (self.melee, self.force, self.area, self.god)], ["no", "full", "full", "no"])
        self.assertEqual(answer(rows, self.force)["parts"][0]["text"], "+200% resist")

    def test_saber_reflect_leaves_out_melee_and_area_attacks(self):
        rows = self.use(
            {"action_type": "reflect_damage", "floats": {"amount_percent": 1.0},
             "bools": {"absorb_damage": True, "reflect_melee": False, "reflect_ranged": True, "reflect_force": True, "reflect_tech": True}},
            trigger=[{"trigger": "on_pre_damage_taken", "excluded_tags": ["tag.abl.utility.is_aoe"],
                      "ints": {"damage_type": 5, "weapon_mode": 1, "spell_type": 1}}])
        self.assertEqual([self.level(rows, h) for h in (self.melee, self.force, self.area)], ["no", "full", "no"])

    def test_saber_ward_absorbs_force_and_tech_only(self):
        rows = self.use(
            {"action_type": "absorb_damage", "floats": {"amount_percent": 0.25}, "ints": {"damage_type": 5, "spell_type": 1}},
            trigger=[{"trigger": "on_pre_damage_taken", "ints": {"damage_type": 5, "weapon_mode": 1, "spell_type": kind}} for kind in (2, 3)])
        self.assertEqual([self.level(rows, h) for h in (self.melee, self.force)], ["no", "part"])

    def test_a_boss_that_deals_less_damage(self):
        """Mounting Darkness weakens Force and tech, Wither melee and ranged; Dark Charge lowers your own damage and protects from nothing."""
        dealt = "stat_cbt_damage_dealt_scale_channel_{}_modifier_percentage"
        rows = self.use(self.stat(dealt.format("force"), -0.15), self.stat(dealt.format("tech"), -0.15), slot="conSlotEffectNegative")
        self.assertEqual([(r["kind"], r["channels"], r["amount"]) for r in rows], [("weaken", {"force", "tech"}, 0.15)])
        self.assertEqual([self.level(rows, h) for h in (self.melee, self.force, self.god)], ["no", "part", "no"])
        self.assertEqual(answer(rows, self.force)["parts"][0]["text"], "boss deals 15% less damage")
        every = self.use(self.stat("STAT_cbt_damage_done_modifier_percentage", -0.1), slot="conSlotEffectNegative")
        self.assertEqual([self.level(every, h) for h in (self.melee, self.force)], ["part", "part"])
        self.assertEqual(self.use(self.stat("STAT_cbt_damage_done_modifier_percentage", -0.1)), [])

    def test_damage_reduction_and_the_type_of_a_weapon(self):
        every = self.use(*(self.stat(f"STAT_cbt_damage_reduction_{t}", 0.25) for t in ("energy", "kinetic", "internal", "elemental")))
        self.assertEqual([self.level(every, h) for h in (self.melee, self.force, self.god)], ["part", "part", "no"])
        two = self.use(*(self.stat(f"STAT_cbt_damage_reduction_{t}", 0.25) for t in ("energy", "kinetic")))
        self.assertEqual([self.level(two, h) for h in (self.melee, self.force)], ["part", "no"], "a weapon deals one of these two")
        one = self.use(self.stat("STAT_cbt_damage_reduction_energy", 0.25))
        self.assertEqual(self.level(one, self.melee), "unknown")

    def test_signs_and_small_amounts(self):
        taken = "STAT_cbt_damage_received_modifier_percentage"
        self.assertEqual(self.level(self.use(self.stat(taken, -0.4)), self.melee), "part")
        self.assertEqual(self.use(self.stat(taken, 0.4)), [], "makes you take more")
        self.assertEqual([is_minor(r) for r in self.use(self.stat(taken, -0.05))], [True], "listed, but minor")
        self.assertFalse(is_minor(self.use(self.stat(taken, -0.4))[0]))
        weaker = self.use(self.stat("STAT_cbt_melee_accuracy", -0.15), slot="conSlotEffectNegative")
        self.assertEqual([self.level(weaker, h) for h in (self.melee, self.force)], ["part", "no"])

    def test_bubbles_say_how_much_they_absorb(self):
        from swtorsim.combat_curves import _curves
        self.assertEqual(_curves("live")["cbtStandardHealing"]["player"]["85"], viewer_bosses_module.STANDARD_HEALING)

        def bubble(share, **more):
            return {"action_type": "absorb_damage", "floats": {"amount_percent": 1.0, "standard_health_percent_max": share, **more}}

        part, = answer(self.use(bubble(0.134, healing_power_coefficient=2.68)), self.force)["parts"]
        self.assertEqual([[18781, 2.68]], part["pools"])
        part, = answer([*self.use(bubble(0.1)), *self.use(bubble(0.2)), *self.use(bubble(0.2))], self.force)["parts"]
        self.assertEqual([[14016, 0.0], [28032, 0.0]], part["pools"], "one part with each size once")
        self.assertEqual([], answer(self.use({"action_type": "absorb_damage", "floats": {"amount_percent": 0.25}}), self.force)["parts"][0]["pools"])

    def test_what_passives_always_add(self):
        def passive(stat, amount, **more):
            branch = {"actions": [{"action_type": "modify_stat", "stat": stat, "amount_percent": 0.0, "amount_max": amount}], "triggers": [], **more.pop("branch", {})}
            return {"type": "passive", "effects": [{"branches": [branch], **more}]}

        shield, defense = "STAT_cbt_melee_glance_chance", "STAT_cbt_melee_defense"
        found = viewer_bosses_module.lasting([
            passive(shield, 0.15), passive(shield, 0.02), passive(defense, 0.04),
            passive(defense, 0.5, duration=12.0), passive(defense, 0.5, branch={"conditions": {"logic": {}}}),
            passive(defense, -0.05, slot_type="conSlotEffectNegative"), passive(defense, 0.5, branch={"triggers": [{"trigger": "on_damage_taken"}]}),
            {**passive(defense, 200.0), "type": "active"}])
        self.assertEqual((found["shield"], found["defense"], found["dr0"]), (0.17, 0.04, 0.0))

    def test_the_page_uses_the_games_curves_for_level_85(self):
        from swtorsim.combat_curves import _curves
        page = (Path(__file__).resolve().parents[1] / "tools" / "node_viewer_ui.html").read_text(encoding="utf-8")
        curves = _curves("live")
        for name, stat in (("defense", "STAT_rtg_defense"), ("shield", "STAT_rtg_glance_chance"), ("absorb", "STAT_rtg_glance_absorb")):
            row = curves["modDerivedStatModifiers"][stat][0]["levels"]["85"]
            self.assertIn(f"{name}: [{row['cap'] * 100:g}, {row['divisor']:.4g}]", page)
        level = curves["dcvCombatSystemsPerLevel"]["85"]
        self.assertIn(f"ARMOR_HALF = {round(level['dcvArmorDamageReductionLevelMultiplier'] * 85 + level['dcvArmorDamageReductionAdditive'])}", page)

    def test_passives_and_talents_raise_the_stack_limit(self):
        def passive(**more):
            return {"type": "passive", "effects": [{"branches": [{**more, "actions": [
                {"action_type": "modify_meta_stat", "ints": {"stat": 61}, "floats": {"amount": 1.0}, "tags": ["abl.yield"]}]}]}]}

        armor = {"action_type": "modify_stat", "stat": "STAT_rtg_armor", "amount_percent": 0.4}
        ability = {"type": "active", "effects": [{"number": 1, "entry": True, "slot_type": "conSlotEffectPositive", "duration": 8.0,
                                                  "stack_charge": {"max": 5, "scales_with_stack_charge": True},
                                                  "branches": [{"triggers": [{"trigger": "on_apply"}], "actions": [armor]}]}]}
        extra = more_stacks([passive()])
        self.assertEqual({"abl.yield": 1}, extra)
        self.assertEqual({}, more_stacks([passive(conditions={"list": []}), passive(conditions={"list": [{"type": "x"}]})][1:]))
        for fqn, talent, expected in (("abl.yield", None, "per stack, up to 6"), ("abl.yield", "Boiling Point", "per stack, up to 5 (6 with Boiling Point)"),
                                      ("abl.other", None, "per stack, up to 5")):
            row, = protections(with_more_stacks(ability, extra, fqn, talent), "dis.a", set(), {})
            self.assertEqual(expected, protection_detail(row))

    def test_armor_lowers_only_kinetic_energy_and_weapon_damage(self):
        armor = {"action_type": "modify_stat", "stat": "STAT_rtg_armor", "amount_percent": 0.4}
        self.assertEqual([], self.use(armor, slot="conSlotEffectNegative"), "armor of the boss")
        self.assertEqual([], self.use({**armor, "stat": "STAT_cbt_armor_penetration"}))
        row, = self.use(armor)
        self.assertEqual(("Armor", "kinetic, energy and weapon damage"), rule_text(row))
        for kind, expected in (("kinetic", True), ("energy", True), ("weapon", True), ("internal", False), ("elemental", False), ("god", False), (None, None)):
            hit = {"channel": "force", "type": kind, "aoe": False, "tags": set()}
            self.assertIs(expected, works(row, hit), kind)

    def test_shield_stops_only_kinetic_energy_and_weapon_damage(self):
        rows = self.use(*(self.stat(f"stat_cbt_{c}_glance_chance", 0.15) for c in ("melee", "ranged", "force", "tech")))
        kinetic = self.attack(spell_type=3, damage_type=1)
        self.assertEqual([self.level(rows, h) for h in (self.melee, kinetic, self.force, self.god)], ["part", "part", "no", "no"])
        self.assertEqual([self.level(rows, self.attack(spell_type=3, damage_type=t)) for t in (2, 3)], ["part", "no"])
        self.assertEqual(answer(rows, kinetic)["parts"][0]["text"], "+15% shield chance")

    def test_healing(self):
        def heal(**floats):
            return {"action_type": "heal", "floats": floats}

        def text(rows, hits):
            return [(p["text"], p["level"], p["minor"]) for p in answer(rows, hits)["parts"]]

        self.assertEqual(text(self.use(heal(amount_percent=0.05)), self.god), [("heals 5% health", "health", True)])
        hit = [{"trigger": "on_damage_taken", "ints": {"damage_type": 5, "weapon_mode": 1, "spell_type": 1}, "intervals": {"interval_61": 1.0}}]
        self.assertEqual(text(self.use(heal(standard_health_percent_max=0.1), trigger=hit), self.melee),
                         [("heals", "health", False)])
        self.assertEqual(protection_detail(self.use(heal(standard_health_percent_max=0.1), trigger=hit)[0]), "fixed amount, when you are hit, max every 1s")
        self.assertEqual(self.use(heal(amount_percent=0.3), slot="conSlotEffectNegative"), [], "heals the enemy")
        self.assertEqual(rules(self.use(heal(amount_percent=0.15), self.stat("STAT_cbt_damage_received_modifier_percentage", -0.4))), [
            {"what": "Healing", "on": "any attack", "how": ["15% health"], "minor": False},
            {"what": "Damage taken", "on": 'all but "god" damage', "how": [], "minor": False}])

    def test_stacks_and_ticks_count_for_minor(self):
        def payload(action, trigger, **more):
            return {"type": "active", "effects": [{"number": 1, "entry": True, "slot_type": "conSlotEffectPositive", "duration": 8.0,
                                                   "branches": [{"triggers": [{"trigger": trigger}], "actions": [action]}], **more}]}

        reduction = self.stat("STAT_cbt_damage_reduction_energy", 0.03)
        for most, minor in ((3, True), (8, False)):
            row, = protections(payload(reduction, "on_apply", stack_charge={"max": most, "scales_with_stack_charge": True}), "dis.a", set(), {})
            self.assertEqual((row["stacks"], is_minor(row)), (most, minor))
        row, = protections(payload({"action_type": "heal", "floats": {"amount_percent": 0.015}}, "on_tick", tick_interval=0.2), "dis.a", set(), {})
        self.assertFalse(is_minor(row), "1.5% forty times")

    def test_every_answer_says_why(self):
        melee = self.use(self.stat("STAT_cbt_melee_defense", 0.5), self.stat("STAT_cbt_ranged_defense", 0.5))
        shield = self.use(*(self.stat(f"stat_cbt_{c}_glance_chance", 0.15) for c in ("melee", "ranged", "force", "tech")))
        every = self.use(*(self.stat(f"STAT_cbt_damage_reduction_{t}", 0.25) for t in ("energy", "kinetic", "internal", "elemental")))
        self.assertEqual([rule_text(rows[0]) for rows in (melee, shield, every)], [
            ("Defense", "melee and ranged attacks"), ("Shield", "kinetic, energy and weapon damage"), ("Damage reduction", 'all but "god" damage')])
        self.assertEqual([answer(rows, self.force)["why_not"] for rows in (melee, shield, every)], [["Force attack"], ["internal damage"], []])
        self.assertEqual([answer(rows, self.melee)["parts"][0]["why"] for rows in (melee, shield, every)], [["melee attack"], ["weapon damage"], []])
        self.assertEqual(answer(every, self.god)["why_not"], ['"god" damage'])
        self.assertEqual(reason(every[0], self.force[0]), "", "works on nearly everything")
        self.assertEqual(reason(every[0], {"channel": None, "type": None, "tags": set()}), "")
        health = self.use(self.stat("STAT_cbt_health_max", 0.3))
        self.assertEqual([self.level(health, h) for h in (self.melee, self.god)], ["health", "no"])

    def test_an_attack_with_two_kinds_of_hit(self):
        rows = self.use(self.stat("STAT_cbt_melee_defense", 1.0))
        cell = answer(rows, self.melee + self.force)
        self.assertEqual((cell["level"], cell["parts"][0]["only"]), ("part", ["melee"]))

    def test_conditions(self):
        def one(**item):
            return {"list": [{"id": "1", "actor": "caster", **item}], "logic": {"condition": "1"}}

        def ask(conditions, enemy=False):
            return needs(conditions, enemy, "dis.a", {"tal.has"}, {"tal.pick": "Pick"})

        self.assertEqual(ask(one(type="has_ability", ability_spec="tal.has")), [])
        self.assertEqual(ask(one(type="has_ability", ability_spec="tal.pick")), ["with Pick"])
        self.assertIsNone(ask(one(type="has_ability", ability_spec="tal.of_another_class")))
        self.assertIsNone(ask(one(type="is_discipline", disciplines=["dis.b"])))
        self.assertIsNone(ask(one(type="is_friend")), "goes on an ally")
        self.assertIsNone(ask(one(type="is_player"), enemy=True), "a boss is no player")
        self.assertEqual(len(ask(one(type="has_effect", tags=["tag.x"]))), 1, "undecided is said, not guessed")
        rows = self.use(self.stat("STAT_cbt_force_defense", 2.0), conditions=one(type="has_ability", ability_spec="tal.pick"))
        cell = answer(rows, self.force)
        self.assertEqual((cell["sure"], cell["parts"][0]["needs"]), (False, ["with Pick"]))

    def test_only_what_using_it_starts(self):
        def effect(number, trigger, *actions, entry=False, seconds=1.0):
            return {"number": number, "entry": entry, "slot_type": "conSlotEffectPositive", "duration": seconds,
                    "branches": [{"triggers": [{"trigger": trigger}], "actions": list(actions)}]}

        guard = self.stat("STAT_cbt_melee_defense", 0.5)
        for trigger, seconds in (("on_tick", [10.0]), ("on_pre_remove", [1.0]), ("on_damage_taken", [10.0])):
            payload = {"type": "active", "effects": [
                effect(1, trigger, {"action_type": "call_effect", "effect": 2}, entry=True, seconds=10.0), effect(2, "on_apply", guard)]}
            if trigger == "on_damage_taken":
                self.assertEqual(protections(payload, "dis.a", set(), {})[0]["needs"], ["after you are hit"])
            self.assertEqual([r["seconds"] for r in protections(payload, "dis.a", set(), {})], seconds, trigger)
            self.assertEqual([protection_detail(r) for r in protections(payload, "dis.a", set(), {})], ["once it ends" if trigger == "on_pre_remove" else ""])

    def test_what_gear_gives_to_the_target_of_an_ability_is_not_yours(self):
        """Hotswap: Translocate gives the ally you guard 50% damage reduction."""
        swap = {"effects": [
            {"number": 1, "entry": True, "slot_type": "conSlotEffectOther", "branches": [{
                "triggers": [{"trigger": "on_ability_post_activate", "ints": {"ability_spec": "abl.translocate"}}], "target_overrides": [{"type": "trigger_target"}],
                "actions": [{"action_type": "call_effect", "effect": 2}]}]},
            {"number": 2, "slot_type": "conSlotEffectPositive", "duration": 6.0, "branches": [{
                "triggers": [{"trigger": "on_apply"}], "actions": [self.stat("STAT_cbt_damage_reduction_kinetic", 0.5)]}]}]}
        found = [len(protections(set_off_part(swap, lambda t: True, used_on), "dis.a", set(), {})) for used_on in ("friendly", "self")]
        self.assertEqual(found, [0, 1])

    def test_a_condition_on_a_tag_is_answered_by_what_gives_the_tag(self):
        """Explosive Fuel's 10% asks that you lack Ion Gas Cylinder: a passive only Shield Tech has."""
        def asked(negated, always=(), picks=None, tag="tag.abl.ion", actor="caster", enemy=False):
            conditions = {"list": [{"id": "1", "type": "has_effect", "negated": negated, "actor": actor, "tags": [tag]}], "logic": {"condition": "1"}}
            payload = with_givers({"effects": [{"conditions": conditions, "branches": []}]}, givers, "abl.fuel")
            return needs(payload["effects"][0]["conditions"], enemy, "dis.a", set(always), picks or {})
        givers = tag_givers([
            ("tal.ion", {"type": "passive", "effects": [{"entry": True, "tags": ["tag.abl.ion"]}]}),
            ("abl.awe", {"type": "active", "effects": [{"duration": 6.0, "tags": ["tag.abl.awe_sleep", "tag.abl.debuff.sleep"]}]}),
            ("abl.fuel", {"type": "active", "effects": [{"duration": 300.0, "tags": ["tag.abl.lockout"]}]}),
            ("abl.gore", {"type": "active", "effects": [{"duration": 1.5, "tags": ["tag.abl.debuff.hindered"]}]})])
        self.assertEqual([asked(True), asked(False), asked(True, ["tal.ion"]), asked(False, ["tal.ion"]), asked(True, picks={"tal.ion": "Ion"})], [[], None, None, [], ["without Ion"]])
        self.assertEqual(asked(True, tag="tag.abl.awe_sleep", actor="target", enemy=True), [])  # a raid boss cannot be put to sleep
        self.assertEqual(asked(True, tag="tag.abl.lockout"), ["if the last one was over 300s ago"])
        self.assertEqual(asked(True, tag="tag.abl.debuff.hindered"), ["while not hindered"])
        self.assertEqual(asked(True, tag="tag.abl.nobody"), ["under a condition the game files do not explain"])

    def test_health_conditions(self):
        """Kolto Overload waits above 35% health and heals once you drop to it."""
        def health(comparison, percent=35.0):
            return {"id": "1", "type": "if_health", "negated": False, "actor": "caster", "comparison": comparison, "floats": {"health_percent": percent}}
        def only(item):
            return {"list": [item], "logic": {"condition": "1"}}
        heal = {"action_type": "modify_stat", "stat": "STAT_cbt_damage_reduction_kinetic", "amount_min": 0.3}
        payload = {"type": "active", "target_rule": "self", "effects": [
            {"number": 1, "entry": True, "slot_type": "conSlotEffectPositive", "duration": 60.0, "conditions": only(health("gt")),
             "branches": [{"triggers": [{"trigger": "on_apply"}], "conditions": None, "actions": [{"action_type": "call_effect", "effect": 2}]}]},
            {"number": 2, "slot_type": "conSlotEffectPositive", "duration": 8.0, "conditions": only(health("lte")),
             "branches": [{"triggers": [{"trigger": "on_apply"}], "actions": [heal]}]}]}
        self.assertEqual([row["needs"] for row in protections(payload, "dis.a", set(), {})], [["at 35% health or less"]])
        has = {"id": "2", "type": "has_ability", "negated": False, "actor": "caster", "ability_spec": "tal.surge"}
        conditions = {"list": [health("lte"), {**health("lte", 60.0), "id": "3"}, has, {**has, "id": "4", "negated": True}], "logic": {"op": "or", "operands": [
            {"op": "and", "operands": [{"condition": "1"}, {"condition": "4"}]}, {"op": "and", "operands": [{"condition": "3"}, {"condition": "2"}]}]}}
        self.assertEqual(needs(conditions, False, "dis.a", set(), {"tal.surge": "Surge"}), ["at 35% health or less (60% with Surge)"])
        self.assertEqual(needs(only(health("lte", 99.0)), False, "dis.a", set(), {}), ["below full health"])

    def test_a_very_big_shield_has_a_size_too(self):
        """Supercommando stores 21 times the standard healing, Shield Probe 0.16 and healing power."""
        def shield(share):
            return self.use({"action_type": "absorb_damage", "floats": {"amount_percent": 1.0, "standard_health_percent_max": share}, "ints": {"damage_type": 5, "spell_type": 1}},
                            trigger=[{"trigger": "on_pre_damage_taken", "ints": {"damage_type": 5, "weapon_mode": 1, "spell_type": 1}}])
        self.assertEqual([answer(shield(share), self.force)["parts"][0]["text"] for share in (21.03, 0.164)], ["absorbs", "absorbs"])
        self.assertEqual([len(answer(shield(share), self.force)["parts"][0]["pools"]) for share in (21.03, 0.164)], [1, 1])

    def test_small_debuffs_and_abilities_for_out_of_combat_are_left_out(self):
        weak, strong, own = ({"kind": kind, "amount": amount, "stacks": 1, "tick": None, "seconds": 10.0, "when": ""}
                             for kind, amount in (("weaken", 0.05), ("accuracy", 0.2), ("reduction", 0.03)))
        self.assertEqual(worth_listing({}, [weak, strong, own]), [strong, own])
        stealth = {"conditions": {"list": [{"type": "is_not_in_combat", "actor": "caster", "negated": False}]}}
        self.assertEqual(worth_listing(stealth, [strong, own]), [])

    def test_what_starts_when_an_effect_on_the_boss_ends(self):
        """Discharge's accuracy debuff follows a 0.3 s effect; Flash Bang's follows a stun, which a raid boss never gets."""
        def ends(*tags):
            return protections({"type": "active", "target_rule": "attackable", "effects": [
                {"number": 1, "entry": True, "slot_type": "conSlotEffectNegative", "duration": 0.3, "tags": list(tags),
                 "branches": [{"triggers": [{"trigger": "on_pre_remove"}], "actions": [{"action_type": "call_effect", "effect": 2}]}]},
                {"number": 2, "slot_type": "conSlotEffectNegative", "duration": 45.0,
                 "branches": [{"triggers": [{"trigger": "on_apply"}], "actions": [self.stat("STAT_cbt_melee_accuracy", -0.05)]}]}]}, "dis.a", set(), {})
        self.assertEqual([(r["kind"], r["amount"], r["seconds"], protection_detail(r)) for r in ends("tag.abl.debuff.accuracy_reduced")], [("accuracy", 0.05, 45.0, "")])
        self.assertEqual(ends("tag.abl.debuff.stun"), [])

    def test_protection_for_an_ally_is_not_yours(self):
        taken = self.stat("STAT_cbt_damage_received_modifier_percentage", -0.3)
        effect = {"number": 1, "entry": True, "slot_type": "conSlotEffectPositive", "branches": [{"actions": [taken]}]}
        for rule, override, count in (("friendly", None, 0), ("friendly", "caster", 1), ("self", None, 1), ("self", "primary_target", 1)):
            payload = {"type": "active", "target_rule": rule,
                       "effects": [{**effect, "target_overrides": [{"type": override}] if override else None}]}
            self.assertEqual(len(protections(payload, "dis.a", set(), {})), count, (rule, override))

    def test_a_passive_that_answers_to_using_the_ability(self):
        """Overcharge Saber: Premonition holds its 25% damage reduction."""
        def passive(**trigger):
            return {"type": "passive", "effects": [
                {"number": 1, "entry": True, "slot_type": "conSlotEffectOther", "branches": [
                    {"triggers": [{"trigger": "on_apply"}], "actions": [self.stat("STAT_cbt_melee_defense", 0.2)]},
                    {"triggers": [{"trigger": "on_ability_post_activate", **trigger}], "actions": [{"action_type": "call_effect", "effect": 2}]}]},
                {"number": 2, "slot_type": "conSlotEffectPositive", "duration": 15.0, "branches": [
                    {"triggers": [{"trigger": "on_apply"}], "actions": [self.stat("STAT_cbt_damage_reduction_energy", 0.25)]}]}]}

        used = {"fqn": "abl.overcharge", "type": "active", "tags": []}

        def rows(**trigger):
            part = set_off_part(passive(**trigger), lambda t: t["trigger"] == "on_ability_post_activate" and sets_off(used, t))
            return [(r["kind"], r["amount"], r["seconds"]) for r in protections(part, "dis.a", set(), {})] if part else []

        self.assertEqual(rows(ints={"ability_spec": "abl.overcharge"}), [("reduction", 0.25, 15.0)], "not what the passive always gives")
        self.assertEqual(rows(ints={"ability_spec": "abl.other"}), [])
        self.assertEqual(rows(), [], "answers to every ability")

    def test_less_damage_from_area_attacks_only(self):
        """Entrench: 60% less from hits tagged as area attacks."""
        def rows(amount, tag="tag.abl.utility.is_aoe", **more):
            return self.use({"action_type": "modify_meta_stat", "tags": [tag], "floats": {"amount": amount}, "ints": {"stat": 46}}, **more)

        row, = rows(-0.6)
        self.assertEqual(rule_text(row), ("Area damage taken", "area attacks"))
        self.assertEqual([self.level([row], h) for h in (self.area, self.force, self.melee, self.god)], ["part", "no", "no", "no"])
        self.assertEqual(answer([row], self.force)["why_not"], ["not an area attack"])
        self.assertEqual((rows(0.1), rows(-0.6, tag="tag.abl.itm.is_relic")), ([], []), "taking more is no protection")
        in_cover = {"list": [{"id": "1", "type": "is_in_cover", "actor": "target"}], "logic": {"condition": "1"}}
        self.assertEqual(rows(-0.6, conditions=in_cover)[0]["needs"], ["while in cover"])

    def test_what_leaves_raid_bosses_out(self):
        """Diversion lowers accuracy, but not that of a raid boss."""
        only = {"list": [{"id": "1", "type": "has_effect", "negated": True, "actor": "target", "tags": ["tag.abl.npc.raid_boss"]}],
                "logic": {"condition": "1"}}
        for enemy in (True, False):
            self.assertIsNone(needs(only, enemy, "dis.a", set(), {}))

    def test_an_enemy_condition(self):
        """Firestorm is cast on yourself, but its cone asks for enemies: the protection it starts still counts."""
        only = {"list": [{"id": "1", "type": "is_enemy", "negated": False}], "logic": {"condition": "1"}}
        self.assertEqual(needs(only, True, "dis.a", set(), {}), [])
        self.assertIsNone(needs(only, False, "dis.a", set(), {}))

        def rows(where):
            return protections({"type": "active", "target_rule": "self", "effects": [
                {"number": 1, "entry": True, "slot_type": "conSlotEffectPositive", "branches": [
                    {"conditions": only, "target_overrides": where, "actions": [{"action_type": "call_effect", "effect": 2}]}]},
                {"number": 2, "slot_type": "conSlotEffectPositive", "target_overrides": [{"type": "caster"}], "branches": [
                    {"actions": [{"action_type": "absorb_damage", "floats": {"amount_percent": 1.0, "standard_health_percent_max": 0.1}, "ints": {}}]}]},
            ]}, "dis.a", set(), {})

        self.assertEqual([row["needs"] for row in rows([{"type": "aoe_cone"}])], [[]])
        self.assertEqual(rows([]), [])

    def test_a_shield_for_an_ally_can_go_on_yourself(self):
        absorb = {"action_type": "absorb_damage", "floats": {"amount_percent": 1.0, "standard_health_percent_max": 0.1}, "ints": {}}
        hit = [{"trigger": "on_pre_damage_taken", "ints": {"damage_type": 5, "weapon_mode": 1, "spell_type": 1}}]
        payload = {"type": "active", "target_rule": "friendly", "effects": [
            {"number": 1, "entry": True, "slot_type": "conSlotEffectPositive", "branches": [{"triggers": hit, "actions": [absorb]}]}]}
        self.assertEqual([r["needs"] for r in protections(payload, "dis.a", set(), {})], [["if you cast it on yourself"]])

    def test_what_is_folded_away(self):
        def ability(*actions, tags=()):
            return {"effects": [{"number": 1, "tags": list(tags), "branches": [{"actions": list(actions)}]}]}

        blow = {"action_type": "damage", "spell_type": 3, "damage_type": 4}
        some, whole = (self.use(self.stat("STAT_cbt_melee_defense", amount)) for amount in (0.2, 1.0))
        heal = self.use({"action_type": "heal", "floats": {"standard_health_percent_max": 0.1}})
        self.assertEqual([folded(ability(blow), some, tank) for tank in (True, False)], [False, True], "an attack only counts for a tank")
        self.assertFalse(folded(ability(blow), whole, False), "Mad Dash avoids whole hits")
        self.assertEqual([folded(ability(), rows, False) for rows in (some, heal)], [False, True], "a plain heal")
        self.assertFalse(folded(ability(tags=["tag.abl.utility.is_dcd"]), heal, False), "the game calls it a defensive cooldown")

    def test_unknown_kind_of_hit(self):
        rows = self.use(self.stat("STAT_cbt_melee_defense", 0.5))
        self.assertIsNone(works(rows[0], {"channel": None, "type": None, "tags": set()}))


class AttackListTests(unittest.TestCase):
    """The saved names behind the "What hit me?" search."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = list_path(Path(folder.name) / "live.db")
        self.read = []
        row = lambda name, part=None, named=True: {"name": name, "part_of": part, "named": named}
        fights = {"abl.a": [row("Smash"), row("Smash"), row("Shadow Mass", "Energized Shot")], "abl.b": [row("Passive", named=False)]}
        self.data = SimpleNamespace(meta={"built": "today"}, bosses=lambda: [{"fights": [{"key": key} for key in fights]}],
                                    attacks=lambda key: self.read.append(key) or fights[key])

    def test_list_is_saved_and_reused(self):
        build_list(self.data, self.path)
        found = read_list(self.path, stamp("today"))
        self.assertEqual(found, {"fights": {"abl.a": [["Shadow Mass", "Energized Shot"], ["Smash", ""]], "abl.b": []}, "of": 2})
        build_list(self.data, self.path)
        self.assertEqual(self.read, ["abl.a", "abl.b"], "nothing is read twice")
        self.assertIsNone(start_building(["never"], self.path, stamp("today")), "complete")
        self.assertEqual(read_list(self.path, stamp("tomorrow")), {"fights": {}, "of": 0}, "a new database starts over")

    def test_an_interrupted_list_goes_on(self):
        self.path.write_text(json.dumps({"stamp": stamp("today"), "of": 2, "fights": {"abl.a": [["Smash", ""]]}}), encoding="utf-8")
        self.assertIsNone(start_building(["never"], self.path, stamp("today")), "someone wrote to it a moment ago")
        build_list(self.data, self.path)
        self.assertEqual(self.read, ["abl.b"])

    def test_a_broken_list_is_no_list(self):
        self.path.write_text("{", encoding="utf-8")
        self.assertEqual(read_list(self.path, stamp("today")), {"fights": {}, "of": 0})


class TagTests(unittest.TestCase):
    """The tag pages: who has a tag and who uses it, only from the stored fields."""

    PAYLOAD = {
        "fqn": "abl.a", "name": "Hit", "tags": ["tag.own", "123"], "conditions": {"list": [{"type": "has_effect", "tags": ["tag.before"]}]},
        "stat_changes": [{"name": "STAT_x", "value": 1, "impact": {"fqn": "tag.stat"}, "requires_tag": "tag.need"}],
        "effects": [{"number": 1, "name": "Hit", "tags": ["tag.own"], "branches": []},
                    {"number": 2, "name": "Burn_2", "tags": ["tag.dot"], "stack_charge": {"relevant_tags": "tag.limit"}, "branches": [{
                        "conditions": {"list": [{"type": "has_effect", "actor": "target", "tags": ["tag.check"]}]},
                        "triggers": [{"trigger": "on_damage_dealt", "tags": ["tag.react"], "excluded_tags": ["tag.not"]}],
                        "actions": [{"action_type": "dispel", "tags": ["tag.gone"], "ints": {"conditional_tag": "tag.need"}}]}]}],
    }

    def index(self):
        return viewer_tags.tag_index([(self.PAYLOAD, viewer_data.mentions(self.PAYLOAD))], {})

    def test_who_has_it(self):
        has = {tag: row["has"]["abl.a"] for tag, row in self.index().items() if row["has"]}
        self.assertEqual(has, {"tag.own": {"self": True, "effects": ["Hit"]}, "tag.dot": {"self": False, "effects": ["Burn"]}})

    def test_every_way_to_use_one(self):
        uses = {tag: [(row["how"], row["in"]) for row in found["uses"]["abl.a"]] for tag, found in self.index().items() if found["uses"]}
        self.assertEqual(uses, {
            "tag.stat": [("changes", None)], "tag.gone": [("removes", "Burn")], "tag.check": [("checks for", "Burn")], "tag.react": [("reacts to", "Burn")],
            "tag.not": [("leaves out", "Burn")], "tag.before": [("checks for", None)], "tag.limit": [("checks for", "Burn")],
            "tag.need": [("checks for", None), ("checks for", "Burn")]})

    def test_most_used_first_and_what_nobody_has_last(self):
        index = {"tag.a": {"has": {1: 0}, "uses": {}}, "tag.b": {"has": {}, "uses": {1: 0, 2: 0}}, "tag.c": {"has": {1: 0}, "uses": {1: 0}}}
        self.assertEqual([row[0] for row in viewer_tags.counted(index)], ["tag.c", "tag.a", "tag.b"])


VIEWER_DB = Path(__file__).resolve().parents[1] / "data" / "extractor" / "viewer" / "live.db"


@unittest.skipUnless(VIEWER_DB.is_file(), "no node viewer database on this computer")
class RealTagTests(unittest.TestCase):
    def test_no_stored_tag_is_missed(self):
        data = viewer_data.ViewerData(VIEWER_DB)
        self.addCleanup(data.close)
        index = data._tags_of("")
        for fqn, text in data._db.execute("SELECT fqn, json FROM payloads").fetchall():
            for tag in set(re.findall(r'"(tag\.[^"]+)"', text)):
                self.assertTrue(fqn in index[tag]["has"] or fqn in index[tag]["uses"], f"{fqn} {tag}")
        page = data.tag("tag.abl.sith_inquisitor.sinister_succor_dot", "dis.assassin.hatred")
        self.assertEqual([row["name"] for row in page["uses"]], ["Leeching Strike"])
        self.assertIn("tag.abl.sith_inquisitor.sinister_succor_dot", [row["fqn"] for row in data.search("sinister succor dot")])


class ServerTests(unittest.TestCase):
    def setUp(self):
        data = SimpleNamespace(
            meta={"built": "now", "nodes": 1, "pts": False}, game_changed=lambda: False, disciplines=lambda: [],
            node=lambda key, dis: {"key": key} if key == "abl.a" else None, search=lambda q: [],
            tags=lambda dis: [["tag.a", 1, 2]], tag=lambda key, dis: {"tag": key} if key == "tag.a" else None,
            bosses=lambda: [], players=lambda: [], boss=lambda key, dis, gear: {"key": key, "gear": gear} if key == "abl.f" else None,
            discipline=lambda fqn: None, class_map=lambda fqn: {"links": []} if fqn == "dis.a" else None,
        )
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(data, [], lambda: {"fights": {}, "of": 0}))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def get(self, path, host=None):
        request = urllib.request.Request(f"http://127.0.0.1:{self.server.server_address[1]}{path}")
        if host:
            request.add_header("Host", host)
        try:
            with urllib.request.urlopen(request, timeout=10) as reply:
                return reply.status, reply.read()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.read()

    def test_routes(self):
        self.assertEqual(self.get("/")[0], 200)
        status, body = self.get("/api/node?key=abl.a")
        self.assertEqual((status, json.loads(body)), (200, {"key": "abl.a"}))
        self.assertEqual(json.loads(self.get("/api/search?q=zzz")[1]), [])
        self.assertEqual(json.loads(self.get("/api/map?fqn=dis.a")[1]), {"links": []})
        self.assertEqual(json.loads(self.get("/api/tags")[1]), [["tag.a", 1, 2]])
        self.assertEqual(json.loads(self.get("/api/tag?key=tag.a&dis=dis.a")[1]), {"tag": "tag.a"})
        self.assertEqual(self.get("/api/tag?key=nope")[0], 404)
        self.assertEqual(json.loads(self.get("/api/bosses")[1]), {"raids": [], "players": []})
        self.assertEqual(json.loads(self.get("/api/attacks")[1]), {"fights": {}, "of": 0})
        self.assertEqual(json.loads(self.get("/api/boss?key=abl.f&dis=dis.a")[1]), {"key": "abl.f", "gear": True})
        self.assertFalse(json.loads(self.get("/api/boss?key=abl.f&dis=dis.a&gear=0")[1])["gear"])
        for path in ("/api/node?key=nope", "/api/boss?key=nope", "/api/map?fqn=nope", "/api/other", "/icons/..%2F..%2Fsecret.png", "/node_viewer.py"):
            self.assertEqual(self.get(path)[0], 404, path)

    def test_other_host_names_are_refused(self):
        self.assertEqual(self.get("/api/home", host="evil.example")[0], 403)


if __name__ == "__main__":
    unittest.main()
