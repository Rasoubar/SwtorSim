"""What an attack of a raid boss does from start to end, over every ability it sets off, in one mode.

A boss attack is often split over many abilities: the cast only picks two players, the marks, the puddles and their damage are
stored elsewhere. This follows every step and says it with fixed phrases. Nothing is written by hand for a boss.

What gets a box and what does not:
* An effect the game shows to players (it has a description and is not marked `effIsHidden`), or one with its own name whose
  results do not come at once.
* Every other effect is a step on the way: its checks and its delay move to what it leads to.
* What a player cannot see (timers, clean-up, cooldowns of other attacks, script events, checks on markers without a name) is
  listed under `behind`, never dropped silently. The same goes for a check there is no phrase for.
"""

from __future__ import annotations

import html
import re
from collections import deque
from typing import TYPE_CHECKING, Any

from extractor.viewer_bosses import attack_hits, without_difficulty, words
from extractor.viewer_effects import changes
from extractor.viewer_fights import AT_END, FLAG, SIZE, Files, truth

if TYPE_CHECKING:
    from extractor.viewer_data import ViewerData

MOST = 40  # boxes of one attack
POLLING = 0.5  # seconds: a faster tick is a check that runs all the time, not a rhythm to play by
CALLS = {"call_effect", "execute_ability", "create_area_effect", "expanding_area_of_effect"}
CHANNEL = {"melee": "Melee", "ranged": "Ranged", "force": "Force", "tech": "Tech"}
TYPES = {"weapon": "weapon", "none": "no damage type", "god": '"god" damage'}
# Results in words. A number is only named where the files keep it as a share.
DOES = {
    "stun": "stuns", "insta_kill": "kills at once", "ballistic_impulse": "knocks back", "ballistic_to_caster": "pulls to the caster",
    "ballistic_to_target": "throws the caster at the target", "teleport_to_target": "teleports", "teleport_to_caster": "teleports to the caster", "god_damage": "damage that nothing reduces",
    "absorb_damage": "absorbs damage", "heal": "heals", "reflect_damage": "reflects damage", "taunt": "taunts", "silence": "silences",
    "ability_interrupt": "interrupts casts", "become_stealthed": "goes into stealth", "set_untargetable": "cannot be targeted",
    "reset_threat": "resets threat", "summon_pet": "brings a new enemy", "spend_health": "takes away health",
    "grant_temporary_ability_package": "gives other abilities for a time", "ignore_caster": "cannot attack the caster",
}
SHARE = {"god_damage": "of maximum health", "absorb_damage": "", "heal": "of maximum health", "reflect_damage": ""}
IMMUNE = {"tag.abl.debuff.taunt": "taunts"}
QUIET = {"remove_effect", "invoke_projectile", "global_cooldown", "switch_loco_network", "switch_weapon_mode", "custom",
         "mark_as_neutralized", "take_portable_cover", "leave_cover", "set_character_min_health"}
COMPARE = {"gte": "at least", "lte": "at most", "gt": "more than", "lt": "less than", "eq": "exactly"}
OPPOSITE = {"gte": "lt", "lte": "gt", "gt": "lte", "lt": "gte"}
YES, NO = True, False


class Said(str):
    """A phrase that still knows what it is about: `kind`, the effects it `names`, whether it asks for them to be `gone`, and
    their `tags` if they are not of a boss."""
    kind, names, gone, tags = "if", (), False, ()

    def __new__(cls, text: str, kind: str = "if", names: Any = (), gone: bool = False, tags: Any = ()) -> "Said":
        said = super().__new__(cls, text)
        said.kind, said.names, said.gone, said.tags = kind, tuple(names), gone, tuple(tag for tag in tags or () if ".boss." not in tag)
        return said


def number(value: float) -> str:
    return f"{round(value, 2):g}"


def listed(parts: list[str], last: str) -> str:
    parts = list(dict.fromkeys(parts))
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} {last} {parts[-1]}" if parts else ""


def some(names: list[str]) -> str:
    """A long list of names cut short; the fine print has all of them."""
    return listed(names, "or") if len(names) <= 5 else f"{', '.join(names[:4])} or {len(names) - 4} more"


def hit_text(hit: dict[str, Any]) -> str:
    kind = TYPES.get(hit["type"], hit["type"])
    how = CHANNEL.get(hit["channel"] or "", "Damage of a kind that is not stored")
    return (f"{how} damage" if hit["channel"] else how) + (f" ({kind})" if kind else "") + (", area" if hit["aoe"] else "")


DEPENDS = Said("depending on more checks", "note")


class Story(Files):
    def __init__(self, data: "ViewerData", fqn: str, mode: str = "8V", cache: dict[Any, Any] | None = None):
        super().__init__(data, mode, cache)
        self.fqn = fqn
        self.boxes: dict[tuple, dict[str, Any]] = {}
        self.links: list[dict[str, Any]] = []
        self.behind: dict[str, None] = {}
        self.markers: dict[str, None] = {}
        self.steps: set[str] = set()  # names of every step it goes through
        self.noun = "target"

    # ---------- names ----------

    def _effects(self, fqn: str) -> dict[int, dict[str, Any]]:
        """Effect number -> its description, and whether the game shows it to players."""
        def read() -> dict[int, dict[str, Any]]:
            texts, found = {}, {}
            entry = self.data._entry("fqn", fqn)
            for item in self.data._record(entry).resolved_fields if entry else []:
                if item["name"] == "locTextRetrieverMap" and isinstance(item["value"], dict):
                    texts = item["value"].get("resolved_by_key") or {}
            for (row,) in self.data._db.execute("SELECT fqn FROM nodes WHERE fqn >= ? AND fqn < ?", (fqn + "/", fqn + "0")).fetchall():
                raw = self.fields(row)
                text = texts.get(str(raw.get("effDescriptionStringId")))
                found[int(raw.get("effNumber") or 0)] = {"text": re.sub(r"\s+", " ", html.unescape(text)).strip() if text else None,
                                                         "shown": bool(text) and not raw.get("effIsHidden")}
            return found
        return self._keep("effects", fqn, read)

    def title(self, fqn: str, effect: dict[str, Any]) -> str | None:
        """An effect's own name. "Leap_3", "[HIDDEN]..." and lower-case names are labels of the makers."""
        name, own = html.unescape(effect.get("name") or "").strip(), self.payload(fqn).get("name") or ""
        if not name or name == own or name[0].islower() or name.upper().startswith(("HIDDEN", "[HIDDEN")) or re.search(r"_\d+$", name):
            return None
        return name

    def _roles(self) -> dict[str, set[str]]:
        """Role -> its disciplines, as the game files give them."""
        def read() -> dict[str, set[str]]:
            found: dict[str, set[str]] = {}
            for player in self.data.players():
                found.setdefault({"Tank": "tank", "Healer": "healer"}.get(player["role"], "damage dealer"), set()).add(player["fqn"])
            return found
        return self._keep("roles", None, read)

    def _carriers(self) -> dict[str, list[tuple[str, int]]]:
        """Tag -> the effects of the fight that carry it."""
        folder = self.fqn.split(".boss.")[0] + ".boss." + self.fqn.split(".boss.")[1].split(".")[0] + "." if ".boss." in self.fqn else None
        def read() -> dict[str, list[tuple[str, int]]]:
            found: dict[str, list[tuple[str, int]]] = {}
            for fqn in [f for f in self.data._below(folder) if "/" not in f] if folder else [self.fqn]:
                for effect in self.payload(fqn).get("effects") or []:
                    for tag in effect.get("tags") or []:
                        found.setdefault(tag, []).append((fqn, effect["number"]))
            return found
        return self._keep("carriers", folder or self.fqn, read)

    def _known_by(self, tag: str) -> list[str] | None:
        """Names of the fight's effects with this tag that a player can know: shown as a buff, or dealing damage. None if no
        effect of the fight has it."""
        def read() -> list[str] | None:
            carriers = self._carriers().get(tag)
            if carriers is None:
                return None
            names = []
            for fqn, number_ in carriers:
                effect = self._effect((fqn, number_)) or {}
                hits = any(action["action_type"] == "damage" for branch in effect.get("branches") or [] for action in branch.get("actions") or [])
                name = self.title(fqn, effect) or self.payload(fqn).get("name")
                if name and (hits or self._effects(fqn).get(number_, {}).get("shown")):
                    names.append(name)
            return list(dict.fromkeys(names))
        return self._keep("known by", (self.fqn.split(".boss.")[-1].split(".")[0], tag), read)

    def named(self, tags: list[str]) -> tuple[list[str], list[str]]:
        """Names a player can know for some tags, and the tags that are only markers of the makers."""
        names, markers = [], []
        for tag in tags:
            own = self._known_by(tag)
            if own is not None or ".boss." in tag:
                names += own or []
                if not own:
                    markers.append(words(tag.rsplit(".", 1)[-1]).lower())
                continue
            if tag.isdigit():
                markers.append(f"node {tag}")
                continue
            row = self.data.summaries([tag.removeprefix("tag.")]).get(tag.removeprefix("tag.")) if tag.startswith(("tag.abl.", "abl.")) else None
            names.append((row or {}).get("name") or words(tag.rsplit(".", 1)[-1]))
        return list(dict.fromkeys(names)), markers

    def person(self, fqns: str) -> list[str]:
        """Names of the NPCs a check lists; its path if the game has none."""
        found = []
        for fqn in re.findall(r"npc\.[\w.]+", fqns or ""):
            def read(fqn: str = fqn) -> str:
                entry = self.data._entry("fqn", fqn)
                for item in self.data._record(entry).resolved_fields if entry else []:
                    if item["name"] == "locTextRetrieverMap" and isinstance(item["value"], dict) and item["value"].get("resolved_text"):
                        return item["value"]["resolved_text"]
                return words(without_difficulty(fqn).rsplit(".", 1)[1])
            found.append(self._keep("npc", fqn, read))
        return list(dict.fromkeys(found))

    # ---------- checks ----------

    def _note(self, text: str) -> None:
        self.behind.setdefault(text)

    def _mark(self, markers: list[str]) -> None:
        for marker in markers:
            self.markers.setdefault(marker)

    def check(self, one: dict[str, Any], flip: bool) -> bool | str:
        """One condition in words; YES or NO if nothing has to be said about it."""
        no, kind = bool(one.get("negated")) != flip, one["type"]
        who = {"caster": "it", "primary_target": "its main target"}.get(one.get("actor") or "target", f"the {self.noun}")
        floats, ints = one.get("floats") or {}, one.get("ints") or {}
        compare = one.get("comparison")
        said = lambda yes, other: other if no else yes
        if kind in ("is_player", "is_enemy", "is_not_player", "is_friend"):  # what an attack of a boss is for: players
            return said(YES, NO) if kind in ("is_player", "is_enemy") else said(NO, YES)
        if kind == "is_object":
            return f"{who} {said('is', 'is not')} {listed(self.person((one.get('strings') or {}).get('npc_plc_specs', '')), 'or') or 'a certain object'}"
        if kind in ("has_effect", "not_has_effect", "has_effect_at_stack_charge_count"):
            has = not (no != (kind == "not_has_effect"))
            names, markers = self.named([*(one.get("tags") or []), *([one["ability_spec"]] if str(one.get("ability_spec") or "0") != "0" else [])])
            self._mark(markers)
            if not names:
                return YES
            count = one.get("count") or 0
            if count > 1 or (kind == "has_effect_at_stack_charge_count" and count):
                return f"{who} has {COMPARE[compare if has else OPPOSITE.get(compare or '', compare)] if compare else 'at least' if has else 'fewer than'} {count} stack{'s' * (count != 1)} of {listed(names, 'or')}"
            return Said(f"{who} {'has' if has else 'does not have'} {some(names)}", "has", names, not has, one.get("tags"))
        if kind == "in_range":
            low, high = 10 * (floats.get("min") or 0), 10 * (floats.get("max") or 0)
            if low and not high:  # only a lower limit
                return f"{who} is {said('more', 'less')} than {number(low)}m away"
            if low:
                return f"{who} is {said('', 'not ')}between {number(low)}m and {number(high)}m away"
            return f"{who} is {said('within', 'more than')} {number(high)}m{said('', ' away')}"
        if kind == "random_chance":
            return f"{number(100 - floats['percent_chance'] if no else floats['percent_chance'])}% chance"
        if kind == "if_primary_target":
            return f"the {self.noun} is {said('', 'not ')}its main target"
        if kind == "is_target_caster":
            return said("it is on itself", YES)
        if kind == "is_discipline":
            asked = set(one.get("disciplines") or [])
            role = next((name for name, those in self._roles().items() if those == asked), None)
            return f"{who} is {said('', 'not ')}{'a ' + role if role else listed([words(d.rsplit('.', 1)[-1]) for d in sorted(asked)], 'or')}"
        if kind == "if_health" and floats.get("health_percent") and compare:
            return f"{who} is at {COMPARE[OPPOSITE[compare] if no else compare]} {number(floats['health_percent'])}% health"
        if kind == "if_stack_charge" and one.get("count"):
            return f"it has {said('', 'not ')}{COMPARE.get(compare or 'eq')} {one['count']} stack{'s' * (one['count'] != 1)}"
        state = {"is_in_cover": "in cover", "is_not_in_cover": "in cover", "is_stealthed": "in stealth", "is_not_stealthed": "in stealth", "is_companion": "a companion",
                 "is_dual_wielding": "using two weapons", "is_not_dual_wielding": "using two weapons"}.get(kind)
        if state:
            return f"{who} is {'not ' if no != ('_not_' in kind) else ''}{state}"
        if kind == "is_in_combat":
            return said(YES, f"{who} is not in combat")
        if kind == "if_attack_wave":
            return f"it is {said('', 'not ')}in phase {ints.get('attack_wave')}"
        self._note(f"A check without a plain wording: {kind.replace('_', ' ')}{' (not)' if no else ''}")
        return YES

    def say(self, logic: dict[str, Any] | None, by_id: dict[str, dict[str, Any]], settled: dict[str, bool], flip: bool = False) -> bool | list[str]:
        """A rule as a list of things that all have to be true; YES or NO if it is settled."""
        if not logic:
            return YES
        if "condition" in logic:
            key = str(logic["condition"])
            if key in settled:
                return settled[key] != flip
            text = self.check(by_id[key], flip) if key in by_id else YES
            return text if isinstance(text, bool) else [text]
        if logic.get("op") == "not":
            return self.say(logic["operands"][0], by_id, settled, not flip)
        parts, every = [self.say(part, by_id, settled, flip) for part in logic.get("operands") or []], (logic.get("op") == "or") == flip
        if (NO if every else YES) in parts:
            return NO if every else YES
        parts = [part for part in parts if isinstance(part, list)]
        if not parts:
            return YES if every else NO
        if every:
            return list(dict.fromkeys(text for part in parts for text in part))
        return [listed([" and ".join(part) for part in parts], "or")]

    def modes(self, fqn: str, rule: dict[str, Any] | None) -> set[str]:
        """The raid modes a rule leaves open."""
        found, mine = set(), (self.size, self.master)
        for mode, size in SIZE.items():
            self.size, self.master = size, mode.endswith("M")
            if self.allowed(fqn, rule)[0] is not False:
                found.add(mode)
        self.size, self.master = mine
        return found

    @staticmethod
    def _only(modes: set[str], here: str) -> str | None:
        """What to say about the modes, seen from one of them."""
        if len(modes) == len(SIZE):
            return None
        if all(mode.endswith("M") for mode in modes):
            return "only in master mode"
        if not modes & {"8S", "16S"}:
            return "not in story mode"
        if modes == {"8S", "16S"}:
            return "only in story mode"
        return "only with 8 players" if modes == {m for m in SIZE if m.startswith("8")} else "only with 16 players" if modes == {m for m in SIZE if m.startswith("16")} else None

    def rule(self, fqn: str, rule: dict[str, Any] | None) -> bool | list[str]:
        if not rule:
            return YES
        raw, settled = self._raw_conditions(fqn), {}
        for one in rule.get("list") or []:
            if one["type"] == "if_nightmare_mode":
                settled[str(one["id"])] = self.master != bool(one.get("negated"))
            elif one["type"] == "if_difficulty" and str(one["id"]) in raw:
                settled[str(one["id"])] = bool(raw[str(one["id"])].get(FLAG[self.size])) != bool(one.get("negated"))
        return self.say(rule.get("logic"), {str(one["id"]): one for one in rule.get("list") or []}, settled)

    # ---------- moments and targets ----------

    def moment(self, effect: dict[str, Any], trigger: dict[str, Any], seen: bool) -> str | None:
        """When a step runs; "" for at once, None for what only cleans up. `seen`: the effect has a box, so "it" is clear."""
        name, count = trigger["trigger"], trigger.get("count") or (trigger.get("ints") or {}).get("count")
        length, tick = effect.get("duration") or 0, effect.get("tick_interval") or 0
        names, markers = self.named([*(trigger.get("tags") or []), *([str((trigger.get("ints") or {}).get("ability_spec"))] if str((trigger.get("ints") or {}).get("ability_spec") or "0") != "0" else [])])
        if name in ("on_exit_combat", "on_death"):
            return None
        if name in ("on_apply", "on_refresh", "on_travel_complete", "on_enter_combat"):
            return ""
        if name == "on_tick":
            if trigger.get("tick_number"):
                wait = tick * int(trigger["tick_number"])
                return Said(f"after {number(wait)}s", "when" if wait >= 1 else "fine")
            if not tick or tick < POLLING:
                return Said("as long as it lasts", "fine")
            return f"after {number(tick)}s" if length and tick * 2 > length + 0.05 else f"every {number(tick)}s"
        if name in AT_END:
            return "when it ends" if seen else Said(f"after {number(length)}s", "when" if length >= 1 else "fine") if length >= 0.05 else ""
        if name == "on_channeling_ended":
            return "when the channel ends"
        if name == "on_stack_charge_increased":
            return f"at {count} stacks" if count and count > 1 else "with each stack"
        if name == "on_stack_charge_decreased":
            return "when it loses a stack"
        if name in ("on_effect_received", "on_effect_applied", "on_ability_post_activate", "on_ability_activate", "on_effect_dispelled"):
            self._mark(markers)
            if name == "on_effect_received" and names:
                return Said(f"when the {self.noun} gets {some(names)}", "gets", names, False, trigger.get("tags"))
            verb = {"on_effect_received": "when the {0} gets", "on_effect_applied": "when it applies", "on_effect_dispelled": "when the {0} loses"}.get(name, "after the {0} uses")
            return f"{verb.format(self.noun)} {listed(names, 'or')}" if names else "after a hidden step"
        if name in ("on_damage_taken", "on_pre_damage_taken"):
            return f"when the {self.noun} takes damage" + (f" from {listed(names, 'or')}" if names else "")
        said = {"on_pre_death": f"just before the {self.noun} dies", "on_kill": "when it kills someone", "on_healing_taken": f"when the {self.noun} is healed",
                "on_damage_dealt": "when it deals damage", "on_pre_damage_dealt": "just before it deals damage", "on_move": f"when the {self.noun} moves",
                "on_move_stop": f"when the {self.noun} stops moving", "on_minimum_health_reached": "at a health limit"}.get(name)
        if said is None:
            self._note(f"A moment without a plain wording: {name.replace('_', ' ')}")
        return said if said is not None else "after a hidden step"

    @staticmethod
    def _together(triggers: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """"Gets Evasion", "gets Dodge"... as one trigger with all their tags."""
        found: list[dict[str, Any]] = []
        for one in triggers:
            spec = (one.get("ints") or {}).get("ability_spec")
            same = one["trigger"] == "on_effect_received" and next((o for o in found if o["trigger"] == one["trigger"]), None)
            tags = [*(one.get("tags") or []), *([str(spec)] if str(spec or "0") != "0" else [])] if one["trigger"] == "on_effect_received" else one.get("tags")
            if same:
                same["tags"] = [*same["tags"], *tags]
            else:
                found.append({**one, "tags": tags, "ints": {k: v for k, v in (one.get("ints") or {}).items() if k != "ability_spec" or one["trigger"] != "on_effect_received"}})
        return found

    def aim(self, overrides: list[dict[str, Any]] | None) -> str:
        """Who a step is for, if it is not the one the effect is on."""
        said = []
        for one in overrides or []:
            kind, most, meters = one["type"], one.get("max_targets") or 0, lambda key: number(10 * (one.get(key) or 0)) + "m"
            many = f"up to {most} {self.noun}s" if 1 < most < 8 else f"every {self.noun}"
            if kind == "aoe_sphere" and (one.get("radius") or 0) >= 50 and most != 1:
                said.append(f"every {self.noun}")
            elif kind == "aoe_sphere":
                said.append(f"the closest {self.noun} within {meters('radius')}" if most == 1 and one.get("sort_type") == "closest" else f"a {self.noun} within {meters('radius')}" if most == 1 else f"{many} within {meters('radius')}")
            elif kind == "aoe_cone":
                said.append(f"{many} in a cone {meters('distance')} long and {number(one.get('angle') or 0)} degrees wide")
            elif kind == "aoe_cylinder":
                said.append(f"{many} in a line {meters('distance')} long and {number(20 * (one.get('radius') or 0))}m wide")
            elif kind == "random_enemy":
                said.append(f"a random {self.noun}" + (", not the current target" if one.get("ignore_current") else ""))
            elif kind != "trigger_target":
                said.append({"caster": "itself", "primary_target": "its main target", "trigger_caster": "whoever set it off", "enemies_list": "everyone it fights",
                             "raid_members": "the whole raid"}.get(kind) or kind.replace("_", " "))
        return listed(said, "and")

    # ---------- results ----------

    def results(self, fqn: str, effect: dict[str, Any], branch: dict[str, Any]) -> list[str]:
        """What the actions of a branch do, without those that lead on to another step."""
        found, stats = [], {}
        for action in branch.get("actions") or []:
            kind, floats, ints = action["action_type"], action.get("floats") or {}, action.get("ints") or {}
            if kind in CALLS:
                continue
            if kind == "damage":
                found += [hit_text(hit) for hit in attack_hits({**self.payload(fqn), "effects": [{**effect, "branches": [{"actions": [action]}]}]})]
            elif kind in DOES:
                share = floats.get("amount_percent") or floats.get("amount_percent_of_max") or 0
                text = DOES[kind] + (f": {number(100 * share)}% {SHARE.get(kind, 'of maximum health')}".rstrip() if share else "")
                people = self.person(str(action)) if kind == "summon_pet" else []
                found.append(f"brings {listed(people, 'and')}" if people else text)
            elif kind == "grant_immunity":
                found.append(f"immune to {listed([IMMUNE.get(tag) or words(tag.rsplit('.', 1)[-1]).lower() for tag in action.get('tags') or []], 'and') or 'everything'}")
            elif kind in ("modify_stat", "modify_meta_stat", "set_stat"):
                alone = {**effect, "branches": [{**branch, "actions": [action]}]}
                for row in changes({**self.payload(fqn), "effects": [alone]}, self.data._stats):
                    names, markers = self.named(row["named"])
                    if row["named"] and not names:
                        self._mark(markers)
                        continue
                    text = f"{row['amount']} {row['label']}".strip() + (f" for {listed(names, 'and')}" if names else "")
                    found.append(re.sub(r"\bforce\b", "Force", re.sub(r"\bai(walk|run|runback)speed\b", "movement speed", text)))
            elif kind in ("dispel", "modify_stack_charge", "modify_active_duration"):
                names, markers = self.named(action.get("tags") or [])
                amount = floats.get("amount_max") or 0
                if names:
                    found.append(Said(f"removes {listed(names, 'and')}", "removes", names) if kind == "dispel" else f"changes how long {listed(names, 'and')} lasts" if kind == "modify_active_duration"
                                 else f"{'adds' if amount > 0 else 'removes'} {number(abs(amount))} stack{'s' * (abs(amount) != 1)} of {listed(names, 'and')}" if amount else f"changes the stacks of {listed(names, 'and')}")
                self._mark(markers)
            elif kind in ("cooldown", "modify_cooldown", "ability_deactivate"):
                other = str(ints.get("timer_spec") or ints.get("ability_spec") or "")
                seconds = action.get("duration")
                name = (self.payload(other).get("name") if other.startswith("abl.") else None) or words(other.rsplit(".", 1)[-1])
                self._note(f"Puts {name} on cooldown{f' for {number(seconds)}s' if seconds else ''}" if kind == "cooldown" else f"Changes the cooldown of {name}" if kind == "modify_cooldown" else f"Ends {name}")
            elif kind == "execute_hydra_hook":
                self._note(f"Tells the script of the fight: {str((action.get('strings') or {}).get('event_name')).replace('_', ' ')}")
            elif kind == "set_attack_wave":
                found.append(f"starts phase {ints.get('attack_wave')}")
            elif kind == "broadcast_message":
                self._note("Shows a message on the screen")
            elif kind not in QUIET:
                self._note(f"A result without a plain wording: {kind.replace('_', ' ')}")
        return list(dict.fromkeys(found))

    # ---------- following ----------

    def _calls(self, fqn: str, action: dict[str, Any]) -> list[tuple[tuple[str, int], str]]:
        """The effects an action leads to, and how it gets there if that has to be said."""
        kind, ints = action["action_type"], action.get("ints") or {}
        if kind == "call_effect":
            return [((fqn, action["effect"]), "")]
        other = str(ints.get("ability_spec") or action.get("ability") or "")
        if not other.startswith("abl."):
            return []
        how = ""
        if kind != "execute_ability":
            floats, tick = action.get("floats") or {}, (action.get("floats") or {}).get("tick_rate") or 0
            length, ticks = floats.get("max_lifespan") or 0, ints.get("max_tick_count") or 0
            once = ticks == 1 or (length and tick * 2 > length + 0.05)
            how = "area on the ground" + (f" for {number(length)}s" if 1.5 < length < 600 else "") + (f", hits every {number(tick)}s" if tick >= POLLING and not once else "")
        return [((other, effect["number"]), how) for effect in self.payload(other).get("effects") or [] if effect.get("entry")]

    def _effect(self, key: tuple[str, int]) -> dict[str, Any] | None:
        return next((effect for effect in self.payload(key[0]).get("effects") or [] if effect["number"] == key[1]), None)

    def _worth(self, key: tuple[str, int], path: frozenset = frozenset()) -> bool:
        """Whether an effect, or anything it leads to, does something a player can see."""
        def look() -> bool:
            effect = self._effect(key)
            if effect is None:
                return False
            if self._effects(key[0]).get(key[1], {}).get("shown"):
                return True
            for branch in effect.get("branches") or []:
                if self.allowed(key[0], branch.get("conditions"))[0] is False:
                    continue
                for action in branch.get("actions") or []:
                    if action["action_type"] not in CALLS:
                        if self.results(key[0], effect, {**branch, "actions": [action]}):
                            return True
                    elif any(self._worth(other, path | {key}) for other, _ in self._calls(key[0], action)):
                        return True
            return False
        if key in path:
            return False
        if path:
            return look()
        behind, markers, noun = dict(self.behind), dict(self.markers), self.noun
        found = self._keep("worth", (self.mode, *key), look)
        self.behind, self.markers, self.noun = behind, markers, noun
        return found

    def _is_box(self, key: tuple[str, int], effect: dict[str, Any]) -> bool:
        if self._effects(key[0]).get(key[1], {}).get("shown"):
            return True
        later = {t["trigger"] for b in effect.get("branches") or [] for t in b.get("triggers") or []} & {"on_tick", *AT_END, "on_stack_charge_increased"}
        return bool(self.title(*key[:1], effect) and later and (effect.get("tick_interval") or 0) >= POLLING and (effect.get("duration") or 0) > (effect.get("tick_interval") or 0)
                    and any(self.results(key[0], effect, b) for b in effect.get("branches") or []))

    def _box(self, key: tuple[str, int], effect: dict[str, Any]) -> dict[str, Any]:
        facts, length, tick = [], effect.get("duration") or 0, effect.get("tick_interval") or 0
        if length:
            facts.append(f"lasts {number(length)}s")
        stacks = effect.get("stack_charge") or {}
        if (stacks.get("max") or 0) > 1:
            facts.append(f"up to {stacks['max']} stacks")
        return {"id": len(self.boxes), "title": self.title(key[0], effect) or self.payload(key[0]).get("name") or words(key[0].rsplit(".", 1)[-1]),
                "fqn": key[0], "effect": key[1], "icon": effect.get("icon"), "text": self._effects(key[0]).get(key[1], {}).get("text"), "facts": facts, "lines": []}

    def _steps(self, key: tuple[str, int], effect: dict[str, Any], seen: bool, held: bool) -> list[dict[str, Any]]:
        """The branches of an effect with their moment, checks and aim in words. A list of fallbacks that all do the same is one
        step with a preference. `held`: the effect is still on whoever has the box, so the text can say "the holder"."""
        rows: dict[int, dict[str, Any]] = {}
        plain_size = lambda spec: re.sub(r"_?(\d+(man|m|s)?|sm|hm|nim|nm|story|hard|veteran|master|nightmare|small|large)(?=_|$)", "", str(spec))
        same = lambda branch, loose=False: repr([(a["action_type"], a["action_type"] == "call_effect" and a.get("effect"), plain_size((a.get("ints") or {}).get("ability_spec"))) if loose else a for a in branch.get("actions") or []] + ([] if loose else [branch.get("triggers")]))
        branches = effect.get("branches") or []
        for place, branch in enumerate(branches):
            index = branch.get("index", place)
            kinds = {one["type"]: bool(one.get("negated")) for one in (branch.get("conditions") or {}).get("list") or []}
            players, elsewhere = kinds.get("is_player") is False or kinds.get("is_enemy") is False, bool(branch.get("target_overrides"))
            self.noun = "holder" if held and not elsewhere else "player" if players else "target"
            left = self.rule(key[0], branch.get("conditions"))
            if left is NO:
                continue
            self.noun = "holder" if held else "player" if players else "target"
            whens = [self.moment(effect, trigger, seen) for trigger in self._together(branch.get("triggers") or [{"trigger": "on_apply"}])]
            whens = list(dict.fromkeys(when for when in whens if when is not None))
            if not whens:
                continue
            self.noun = "player" if players else "target"
            rhythm = [w for w in whens if w and getattr(w, "kind", "") != "fine"]
            when = Said(("at once, and " if "" in whens and rhythm else "") + listed(rhythm, "or"), "gets" if len(rhythm) == 1 and getattr(rhythm[0], "kind", "") == "gets" else "when",
                        getattr(rhythm[0], "names", ()) if len(rhythm) == 1 else (), False, getattr(rhythm[0], "tags", ()) if len(rhythm) == 1 else ()) if rhythm else next((w for w in whens if w), "")
            row = {"branch": branch, "same": same(branch), "if": [] if left is YES else left, "when": when, "aim": self.aim(branch.get("target_overrides")),
                   "noun": self.noun, "after": [i for i in branch.get("run_if_none_ran") or [] if i in rows], "prefers": [], "else": None, "only": None,
                   "chance": any("% chance" in text for text in ([] if isinstance(left, bool) else left))}
            open_in = self.modes(key[0], branch.get("conditions"))
            for other in branches:
                if other is not branch and same(other, True) == same(branch, True):
                    open_in |= self.modes(key[0], other.get("conditions"))
            row["only"] = self._only(open_in, self.mode)
            before = [rows[i] for i in row["after"]]
            if before and all(one["same"] == row["same"] for one in before):
                first = before[0]["first"] if "first" in before[0] else before[0]
                row["first"] = first
                row["prefers"] = [text for text in first["if"] if text not in row["if"]]
                for i in [i for i, one in rows.items() if one is first or one.get("first") is first]:
                    rows[i]["gone"] = True
            elif before:
                texts = [one["if"][0] if len(one["if"]) == 1 and not one["chance"] and not one["when"] else None for one in before]
                row["else"] = f"unless {listed([t for t in texts if t], 'or')}" if all(texts) else "otherwise"
            rows[index] = row
        return [row for row in rows.values() if not row.get("gone")]

    @staticmethod
    def _phrase(row: dict[str, Any]) -> list[Said]:
        """The words before a result, in a fixed order: when, who, what has to be true, in which modes."""
        me = re.compile(r"^the (player|target|holder) (is )?")
        found = [row["when"] if isinstance(row["when"], Said) else Said(row["when"], "when"), Said(row["aim"], "aim"), Said(row["else"] or "", "else")]
        for text in row["prefers"]:  # who it takes if it can: only "not its main target" is worth a place, the rest is fine print
            short = me.sub("", text)
            found.append(Said(f"{short} if possible", "prefer" if "main target" in short else "fine"))
        found += [Said(text, "chance") if "% chance" in text else Said(f"if {text}", getattr(text, "kind", "if"), getattr(text, "names", ()), getattr(text, "gone", False), getattr(text, "tags", ())) for text in row["if"]]
        return [text for text in [*found, Said(row["only"] or "", "fine" if "players" in (row["only"] or "") else "mode")] if text]

    def follow(self, key: tuple[str, int], box: dict[str, Any], words_before: list[Said], path: tuple, todo: deque) -> None:
        effect = self._effect(key)
        if effect is not None and key == (box["fqn"], box["effect"]) and any(text.kind == "aim" and text != "itself" for text in words_before):
            link = {"from": box["id"], "to": box["id"], "when": words_before}  # an effect that gives itself to someone else
            if link not in self.links:
                self.links.append(link)
            return
        if effect is None or key in path or len(path) > 14:
            return
        self.steps.add(self.title(key[0], effect) or self.payload(key[0]).get("name") or "")
        if not self._worth(key):
            name = self.title(key[0], effect)
            if name:
                self._note(f"A step without a visible result: {name}")
            self._quiet(key, set())
            return
        if self._is_box(key, effect):
            known = self.boxes.get(key)
            if known is None and len(self.boxes) < MOST:
                known = self.boxes[key] = self._box(key, effect)
                todo.append(key)
            if known is not None and known is not box:
                link = {"from": box["id"], "to": known["id"], "when": words_before}
                if link not in self.links:
                    self.links.append(link)
            return
        self._run(key, effect, box, words_before, path + (key,), todo, False)

    def _quiet(self, key: tuple[str, int], seen: set) -> None:
        """What steps without a visible result do for the makers goes to `behind`."""
        effect = self._effect(key)
        if effect is None or key in seen:
            return
        seen.add(key)
        for branch in effect.get("branches") or []:
            if self.allowed(key[0], branch.get("conditions"))[0] is not False:
                self.results(key[0], effect, branch)
                for action in branch.get("actions") or []:
                    if action["action_type"] in CALLS:
                        for other, _ in self._calls(key[0], action):
                            self._quiet(other, seen)

    def _run(self, key: tuple[str, int], effect: dict[str, Any], box: dict[str, Any], words_before: list[Said], path: tuple, todo: deque, seen: bool) -> None:
        held = seen or (box["id"] > 0 and not any(text.kind == "aim" for text in words_before))
        for row in self._steps(key, effect, seen, held):
            self.noun = row["noun"]
            when = [*words_before, *(text for text in self._phrase(row) if text not in words_before)]
            name = None if seen else self.title(key[0], effect)
            for text in self.results(key[0], effect, row["branch"]):
                line = {"name": name, "when": when, "does": text}
                if line not in box["lines"]:
                    box["lines"].append(line)
            for action in row["branch"].get("actions") or []:
                if action["action_type"] in CALLS:
                    for other, how in self._calls(key[0], action):
                        self.follow(other, box, [*when, Said(how, "area")] if how else when, path, todo)

    def _short(self, name: str | None) -> str | None:
        """"Venn Diagram (Overlap)" is "Overlap" on the page of Venn Diagram."""
        own = re.escape(self.payload(self.fqn).get("name") or "")
        return re.sub(rf"{own} \(([^()]+)\)", r"\1", name) if name and own else name

    def _clear(self, phrases: list[Said], here: str, there: str | None) -> tuple[list[Said], list[Said]]:
        """What has to be said, and the fine print: who has the effect a box is about is clear, a step to an effect the target
        already has is no news, and which of the attack's own effects somebody must not have is for the makers."""
        main, fine, own = [], [], self.steps
        aims = [text for text in phrases if text.kind == "aim"]
        for text in phrases:
            held = text.kind == "has" and not text.gone and here in text.names
            guard = text.kind == "has" and text.gone and (there in text.names or (there is not None and set(text.names) <= own) or len(text.names) > 3)
            if held or guard or text.kind == "fine" or (text == "itself" and len(aims) > 1):
                fine.append(text)
            elif text not in main:
                main.append(text)
        return main, fine

    @staticmethod
    def _merge(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Rows with one result. One that only asks for more than another adds nothing, one that adds a rhythm to it is "at once,
        and every 4s", and "gets it" and "has it" are one moment."""
        rows, change = list(rows), True
        while change:
            change = False
            for one in rows:
                for other in rows:
                    if one is other:
                        continue
                    a, b = set(one["main"]), set(other["main"])
                    extra, missing = [t for t in other["main"] if t not in a], [t for t in one["main"] if t not in b]
                    if not missing and len(extra) == 1 and extra[0].kind == "when" and extra[0].startswith("every "):
                        other["main"][other["main"].index(extra[0])] = Said("at once, and " + extra[0], "when")
                    elif not missing or (missing[0].kind == "gets" and len(missing) == 1 and any(t.kind == "has" and not t.gone and t.names == missing[0].names for t in extra)
                                         and all(t.kind == "when" or t.names == missing[0].names for t in extra)):
                        one["fine"] = list(dict.fromkeys([*one["fine"], *extra, *other["fine"]]))
                        one, other = other, one
                    elif all(t.kind in ("else", "has", "if") for t in extra + missing) and (any(t.kind == "else" for t in extra + missing)
                                                                                         or len(extra) == len(missing) == 1 and extra[0].names == missing[0].names != () and extra[0].gone != missing[0].gone):
                        open_ends = [t for t in extra + missing if t.kind != "else"]  # "if A" and "unless A" with one result need no A
                        both = len(open_ends) <= 1 or not any(t.kind == "else" for t in extra + missing)
                        other["main"] = [t for t in other["main"] if t in a] + ([] if both or DEPENDS in a & b else [DEPENDS])
                        other["fine"] = list(dict.fromkeys([*other["fine"], *extra, *missing, *one["fine"]]))
                    else:
                        continue
                    if one.get("name") != other.get("name"):
                        other["name"] = None
                    rows.remove(one)
                    change = True
                    break
                if change:
                    break
        return rows

    def _finish(self) -> None:
        """Short names, no clean-up of its own effects, twins and repeats together."""
        own, titles = self.steps, {box["id"]: box["title"] for box in self.boxes.values()}
        self.aims = {self._short(text) for link in self.links for text in link["when"] if text.kind == "aim"}
        self.whom = self.aims | {self._short(text) for box in self.boxes.values() for line in box["lines"] for text in line["when"] if text.kind == "aim"}
        for box in self.boxes.values():
            groups: dict[str, list[dict[str, Any]]] = {}
            for line in box["lines"]:
                if getattr(line["does"], "kind", "") == "removes" and set(line["does"].names) <= own:
                    self._note(f"Removes its own effects: {self._short(listed(list(line['does'].names), 'and'))}")
                    continue
                main, fine = self._clear(line["when"], box["title"], None)
                if str(line["does"]).endswith("per stack") or " per stack for " in line["does"]:
                    main, fine = [t for t in main if t != "with each stack"], fine
                groups.setdefault(str(line["does"]), []).append({"name": line["name"], "does": str(line["does"]), "main": main, "fine": fine})
            lines = []
            for rows in groups.values():
                for row in rows:  # "Saber Throw (Light)" and "(Dark)" that do the same are one, and what tells them apart goes
                    row["base"] = re.sub(r"\s*\([^()]*\)$", "", row["name"] or "")
                for i, row in enumerate(rows):
                    for twin in rows[:i]:
                        if row["base"] and twin["base"] == row["base"] and twin["name"] != row["name"]:
                            row["name"] = twin["name"] = row["base"]
                            shared = [t for t in twin["main"] if t in row["main"]]
                            row["main"], twin["main"] = list(shared), list(shared)
                lines += self._merge(rows)
            box["lines"] = [{"name": None if row["name"] in (None, self.payload(self.fqn).get("name"), box["title"]) else self._short(row["name"]), "does": self._short(row["does"]),
                             "when": [self._short(t) for t in row["main"]], "fine": [self._short(t) for t in row["fine"]]} for row in lines]
        links = []
        for pair in dict.fromkeys((link["from"], link["to"]) for link in self.links):
            rows = []
            for link in self.links:
                if (link["from"], link["to"]) == pair:
                    main, fine = self._clear(link["when"], titles[pair[0]], titles[pair[1]])
                    rows.append({"main": main, "fine": fine})
            links += [{"from": pair[0], "to": pair[1], "when": [self._short(t) for t in row["main"]], "fine": [self._short(t) for t in row["fine"]]} for row in self._merge(rows)]
        self.links = links
        for link in links:  # who gets it, apart from when: a step back to an earlier box is told in the box it starts from
            aims = [i for i, text in enumerate(link["when"]) if text in self.aims]
            link["who"] = link["when"][aims[0]:] if aims else []
        for box in self.boxes.values():
            box["title"] = self._short(box["title"])
        if self.markers:
            self._note(f"Checks or changes markers players cannot see: {', '.join(self.markers)}")

    def tell(self) -> dict[str, Any] | None:
        payload = self.payload(self.fqn)
        if not payload:
            return None
        start = {"id": 0, "title": payload.get("name") or words(self.fqn.rsplit(".", 1)[-1]), "fqn": self.fqn, "effect": None, "icon": payload.get("icon"),
                 "text": None, "facts": [], "lines": []}
        self.boxes[(self.fqn, -1)] = start
        todo: deque = deque()
        for effect in payload.get("effects") or []:
            if effect.get("entry"):
                self.follow((self.fqn, effect["number"]), start, [Said(aim, "aim")] if (aim := self.aim(effect.get("target_overrides"))) else [], (), todo)
        while todo:
            key = todo.popleft()
            self._run(key, self._effect(key), self.boxes[key], [], (key,), todo, True)
        boxes = list(self.boxes.values())
        self.raw = list(self.links), {box["id"]: box["title"] for box in boxes}
        self._finish()
        columns, queue = {0: 0}, deque([0])
        while queue:
            here = queue.popleft()
            for link in self.links:
                if link["from"] == here and link["to"] not in columns:
                    columns[link["to"]] = columns[here] + 1
                    queue.append(link["to"])
        for box in boxes:
            box["column"] = columns.get(box["id"], 1)
        use = payload.get("activation") or {}
        return {"fqn": self.fqn, "mode": self.mode, "boxes": boxes, "links": self.links, "behind": list(self.behind), "cut": len(boxes) >= MOST,
                "time": {"type": use.get("type"), "duration": use.get("duration") or 0}, "cooldown": payload.get("cooldown") or 0}


IMMUNITY = "immune to "
# Results that alone do not make a move worth a line: who the boss looks at, clean-up, and phases, which the plan tells anyway.
STEALTH = re.compile(r"stealth level|cbtstealthdetect")  # how well it is hidden or sees others, next to "goes into stealth"
SMALL = ("taunts", "removes ", "starts phase ", "changes how long ")


def visible(effect: dict[str, Any] | None) -> bool:
    """Whether players see an effect as a buff or debuff: it has its own icon and is not marked as hidden."""
    return bool(effect and effect.get("icon") and not effect.get("is_hidden"))


def _brief(result: str) -> str:
    """A result for one line: no long list of the attacks it is about, and plain names for a few stats."""
    if (full := re.fullmatch(r"heals: ([\d.]+)% of maximum health", result)) and float(full[1]) >= 100:
        return "heals to full"
    result = result.replace("health max", "maximum health").replace("effect action ballistic impulse momentum", "knockback strength")
    what, about, names = result.partition(" for ")
    if not about or len(re.split(r", | and ", names)) <= 3:
        return result
    return f"{what} {'from' if 'received' in what else 'with'} several attacks"


def gives(data: "ViewerData", fqn: str, mode: str, cache: dict[Any, Any]) -> dict[str, Any]:
    """What a move of a boss without damage gives and does, all from the files: first the visible buffs and debuffs, on whom, for
    how long and what they do (without a stored result it is the game's own text), then the other results without a `name`, by
    who gets them. Results of the kinds in `SMALL` are left out there, and immunities stand in `immune`."""
    told = Story(data, fqn, mode, cache)
    page = told.tell()
    found: list[dict[str, Any]] = []
    rest: dict[str, list[str]] = {}
    immune: list[str] = []
    for box in page["boxes"] if page else []:
        on = [link["who"][0] for link in page["links"] if link["to"] == box["id"] and link["who"]]
        if box["effect"] is None or not visible(told._effect((box["fqn"], box["effect"]))):
            for line in box["lines"]:
                if line["does"].startswith(IMMUNITY) and line["does"] != IMMUNITY + "everything":
                    immune += re.split(r", | and ", line["does"].removeprefix(IMMUNITY))
                elif not line["does"].startswith(SMALL) and not STEALTH.search(line["does"]):
                    whom = [text for text in line["when"] if text in told.whom] or on
                    rest.setdefault(listed(whom, "or"), []).append(_brief(line["does"]))
            continue
        row = {"name": box["title"], "icon": box["icon"], "on": listed(on, "or"), "facts": box["facts"],
               "does": list(dict.fromkeys(_brief(line["does"]) for line in box["lines"])), "text": box["text"]}
        if row not in found:
            found.append(row)
    said = {result for row in found for result in row["does"]}
    for whom, results in rest.items():
        if results := [result for result in dict.fromkeys(results) if result not in said]:
            found.append({"name": None, "icon": None, "on": whom, "facts": [], "does": results, "text": None})
    return {"gives": found, "immune": list(dict.fromkeys(immune))}


def handed_on(data: "ViewerData", fqn: str, modes: list[str], cache: dict[Any, Any]) -> list[dict[str, Any]]:
    """Effects of an attack that go to someone else when their holder gets, or has, a certain effect of a player: the step gives
    the effect itself, or the one it came from, to another target. `effect` is the stored name of the effect that is passed on,
    `tags` what sets it off, `if` what else its holder must have, `modes` where."""
    told = Story(data, fqn, modes[0], cache)
    asked = [one for effect in told.payload(fqn).get("effects") or [] for branch in effect.get("branches") or []
             for one in [*(t for t in branch.get("triggers") or [] if t["trigger"] == "on_effect_received"),
                         *(c for c in (branch.get("conditions") or {}).get("list") or [] if c["type"] == "has_effect" and not c.get("negated"))]]
    if not any(tag.startswith("tag.abl.") and ".boss." not in tag for one in asked for tag in one.get("tags") or []):
        return []
    found: dict[tuple, dict[str, Any]] = {}
    for mode in modes:
        told = Story(data, fqn, mode, cache)
        if not told.tell():
            continue
        links, titles = told.raw
        after: dict[int, set[int]] = {}
        for link in links:
            after.setdefault(link["from"], set()).add(link["to"])

        def leads(start: int, end: int) -> bool:
            seen, todo = set(), [start]
            while todo:
                here = todo.pop()
                if here == end:
                    return True
                if here not in seen:
                    seen.add(here)
                    todo += after.get(here, ())
            return False

        for link in links:
            first = next((i for i, text in enumerate(link["when"]) if text.kind == "aim" and text != "itself"), None)
            if first is None or not link["from"] or not leads(link["to"], link["from"]):
                continue
            tags = {tag for text in link["when"][:first] if text.kind in ("gets", "has") and not text.gone for tag in text.tags}
            if tags:
                who = [told._short(text) for text in told._clear(link["when"][first:], titles[link["from"]], titles[link["to"]])[0] if text.kind != "mode"]
                holds = [str(text) for text in link["when"][:first] if text.kind == "has" and not text.gone and not text.tags and titles[link["from"]] not in text.names]
                row = found.setdefault((titles[link["from"]], titles[link["to"]], tuple(who), tuple(holds)), {
                    "effect": titles[link["from"]], "gives": told._short(titles[link["to"]]), "who": who, "if": holds, "tags": set(), "modes": []})
                row["tags"] |= tags
                row["modes"] += [mode] if mode not in row["modes"] else []
    return list(found.values())


def story(data: "ViewerData", fqn: str, mode: str, cache: dict[Any, Any]) -> dict[str, Any] | None:
    return Story(data, fqn, mode if mode in SIZE else "8V", cache).tell()
