"""Raid boss attacks and which defensive cooldowns work on them, for the node viewer.

Every rule reads names and numbers stored in the game files, except those marked [choice]:

* A fight is a folder of ability paths (`abl.<raid>.boss.<fight>.`, for the two oldest raids
  `abl.npc.ability.custom.flashpoint.<raid>.<fight>.`). An NPC's own ability packages and those of its class
  say which enemy has an ability, and an ability says which others its caster sets off. An attack nobody lists is still
  shown and marked: a script starts it, or nothing does.
* A hit stores how it is made (weapon slot or `cbtSpellTypeEnum`), its `cbtDamageType` and its tags.
* A protection stores the stat it changes, or the kinds of hit it absorbs / reflects, with the tags its trigger leaves out.

`works` answers None where the files do not say (a weapon hit takes its weapon's damage type,
and some hits store no kind). Every ability with a
protection is returned. [choice] `folded` says which ones the page hides at first.
"""

from __future__ import annotations

import html
import re
from collections import Counter
from typing import Any, Callable, Iterable

from extractor.viewer_effects import DAMAGE_TYPES, hits, on_enemy

MINOR = 0.10
MODES = ("8S", "8V", "8M", "16S", "16V", "16M")  # players, then story, veteran or master mode
_MODE_BITS = {"8S": 1, "8V": 2, "8M": 2, "16S": 4, "16V": 8, "16M": 8}
AOE_TAG = "tag.abl.utility.is_aoe"
DOT_TAG = "tag.abl.debuff.damage_over_time"
_ALL_TYPES = frozenset(DAMAGE_TYPES.values())
_ARMOR_TYPES = frozenset({"kinetic", "energy"})  # all that armor lowers (docs/combat_math.md); [log] a weapon deals one of them
_HIT_TYPES = {**DAMAGE_TYPES, 5: "none", 9: "god"}  # cbtDamageType
DIFFICULTY = re.compile(r"\.diffic\w*_(\d)(?=\.)")  # also spelled difficulity_1 and difficult_1
_FOLDERS = (
    re.compile(r"abl\.(?:operation|(?:qtr|exp)\.[\w.]+?\.raid)\.[\w.]*?\bboss\.(?!difficulty_)\w+(?=\.)"),
    re.compile(r"abl\.npc\.ability\.custom\.flashpoint\.(?:eternity_vault|hutt_palace)\.\w+(?=\.)"),
)
_NOT_FIGHTS = frozenset({"trash", "loot", "achievements", "shared"})
_STAT = re.compile(r"stat_cbt_(?:(melee|ranged|force|tech)_(defense|accuracy)|damage_(reduction)_(\w+)|(melee|ranged|force|tech)_glance_(chance|absorb)"
                   r"|(damage_received)_modifier_percentage|(health_max)"
                   r"|damage_(?:done|dealt_scale_channel_(?P<dealt>melee|ranged|force|tech))_modifier_percentage)$", re.I)
# What raid bosses are immune to (`abl.npc.ability.utility.boss_immunity`): an effect with one of these tags never lands on one.
_BOSS_IMMUNE = frozenset(f"tag.abl.debuff.{kind}" for kind in (
    "banish", "blind", "fear", "hindered", "knockdown", "lift", "physics", "root", "sleep", "snare", "stun"))
_AT_THE_END = frozenset({"on_pre_remove", "on_timer_expired"})  # follows too, once an effect ends or its time is up
_DIRECT = frozenset({"on_apply", "on_refresh", "on_tick", "on_travel_complete"})  # follows from using the ability
_ON_HIT = frozenset({"on_pre_damage_taken", "on_damage_taken"})
_WEAPON_MODES, _SPELL_TYPES = {2: "melee", 3: "ranged"}, {2: "tech", 3: "force"}
_CHANNELS = frozenset({"melee", "ranged", "force", "tech"})
_ON_A_BOSS = frozenset({"is_not_player", "is_hostile"})
_TAG_WORDS = {AOE_TAG: "area attacks", DOT_TAG: "damage over time", "tag.abl.utility.is_not_reflectable": "attacks marked not reflectable"}
# [choice] Names the user prefers over the ones the raid lists use ("The Infernal One", "The Dread Masters").
OUR_NAMES = {"abl.npc.ability.custom.flashpoint.eternity_vault.soa": "Soa", "abl.operation.oricon.palace.boss.dread_council": "Dread Council"}
# Triggers without another party: what they start goes to the one who has the effect.
_ON_ITS_OWNER = frozenset({"on_apply", "on_refresh", "on_tick", "on_timer_expired", "on_effect_received", "on_enter_combat",
                           "on_stack_charge_increased", "on_stack_charge_decreased"})
_LEFTOVER = re.compile(r"\.(?:test|debug|debugging)(?=[._]|$)|[._]dev(?=[._]|$)")
_HEALS = frozenset({"heal", "heal_fixed"})
_DCD_TAG = "tag.abl.utility.is_dcd"  # the game's own mark on its big defensive cooldowns
_RAID_BOSS_TAG = "tag.abl.npc.raid_boss"
_TAKEN_FROM_TAG = 46  # meta stat: damage taken from hits with a tag
STANDARD_HEALING = 140160  # of a level 85 player, table cbtStandardHealing: shields use this one, not the damage table [log]
# Armor of a full set at item rating 380 (table cbtArmorPerLevel, item level 178, artifact): 3 large and 4 small pieces.
ARMOR = {"light": 6742, "medium": 9548, "heavy": 12733}
_LASTING = {"STAT_cbt_damage_reduction_kinetic": "dr0", "STAT_cbt_damage_reduction_internal": "dr1", "STAT_rtg_armor": "more_armor",
            "STAT_cbt_melee_defense": "defense", "STAT_cbt_force_defense": "resist",
            "STAT_cbt_melee_glance_chance": "shield", "STAT_cbt_melee_glance_absorb": "absorb"}
_MOST_STACKS = 61  # meta stat: how many stacks something can have
_OTHER = "under a condition the game files do not explain"
_STATES = {"cover": "in cover", "hindered": "hindered"}  # [choice] words for what a tag says about you
_AFTER_HIT = "after you are hit"
_ON_YOURSELF = "if you cast it on yourself"


# ---------- fights ----------

def without_difficulty(fqn: str) -> str:
    return DIFFICULTY.sub("", fqn).replace(".enemy.", ".")


def fight_of(fqn: str, lairs: Iterable[str] = ()) -> str | None:
    """The fight an ability path belongs to, the same for every difficulty. `lairs` are ability folders of raid bosses that
    live outside the raid folders (`lair_folder`)."""
    path = without_difficulty(fqn)
    for pattern in _FOLDERS:
        found = pattern.match(path)
        if found:
            return None if found[0].rsplit(".", 1)[1] in _NOT_FIGHTS else found[0]
    return next((lair for lair in lairs if path.startswith(lair + ".")), None)


def lair_folder(npc: str) -> str | None:
    """Where the abilities of a raid's boss should be if no raid folder has it: the NPC's own folder. Event and daily area
    bosses such as Xenoanalyst II are stored that way (`npc.event.gree.lair_boss.difficulty_1.gree_lair_boss`)."""
    return None if fight_of("abl" + npc[3:] + ".x") else "abl" + without_difficulty(npc).rsplit(".", 1)[0][3:]


def is_leftover(fqn: str) -> bool:
    """A test or debug ability of the makers, by its path: a folder or name that starts with test or debug, or a dev tool.
    A name that only ends in `_test` can be the real one, like Kenox Oro's `freeze_tag_cast_test` [log]. Ask only about
    abilities no enemy uses."""
    return bool(_LEFTOVER.search(fqn))


def hidden_folder(abilities: Iterable[str]) -> str | None:
    """The trash folder most of an enemy's attacks are in. Bosses that no raid lists, such as the Hateful Entity, are stored
    with the trash (`abl.qtr.1x6.raid.darvannis.enemy.trash.secret.hate_pulse`)."""
    folders = Counter(path.rsplit(".", 1)[0] for path in map(without_difficulty, abilities) if ".trash." in path)
    return max(folders, key=lambda folder: (folders[folder], folder), default=None)


def fight_of_npc(fqn: str, abilities: Iterable[str], known: set[str], lairs: Iterable[str] = ()) -> str | None:
    """The fight an NPC belongs to: the one with the NPC's own path, else where most of its abilities are. Adds can borrow
    the attacks of another fight."""
    own = fight_of("abl" + fqn[3:] + ".x", lairs)
    if own in known:
        return own
    counts: dict[str, int] = {}
    for ability in abilities:
        fight = fight_of(ability, lairs)
        if fight in known:
            counts[fight] = counts.get(fight, 0) + 1
    return min(counts, key=lambda fight: (-counts[fight], fight), default=None)


def words(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\bboss(_\d+)?\b|\bboss(?=_)", "", text.replace(".", " ")).replace("_", " ")).strip().title()


def fight_title(fight: str) -> tuple[str, str]:
    """(raid, fight) in words, from the path."""
    raid, name = re.sub(r"\.boss(?=\.)", "", fight).rsplit(".", 1)
    raid = re.sub(r"\.trash\b.*", "", raid)
    raid = re.sub(r"^abl\.(npc\.ability\.custom\.flashpoint|operation|(qtr|exp)\.\w+(\.\w+)?\.raid)\.", "", raid)
    return words(raid), words(re.sub(r"^boss_\d+_", "boss_", name)) or words(name)


def operation_in(text: str) -> str | None:
    """The operation an achievement text speaks of: `Defeated X in the "The Dread Palace" operation on ...`."""
    found = re.search(r"""\b[Ii]n (?:the )?(?:"([^"]+)"|([A-Z][\w' ]+?)) [Oo]peration\b""", text)
    return (found[1] or found[2]) if found else None


def most(counts: Counter) -> Any:
    """What more than half of the counts say, else None."""
    first = counts.most_common(1)
    return first[0][0] if first and first[0][1] * 2 > sum(counts.values()) else None


def one_name(official: Iterable[str], npcs: Iterable[str]) -> str | None:
    """One name for a fight. A raid can list a fight twice (its boss and a chest, or two parts): what is also the name of
    one of its bosses wins, else all of them."""
    official, npcs = list(dict.fromkeys(official)), set(npcs)
    return " / ".join([name for name in official if name in npcs] or official) or None


# ---------- attacks ----------

def attack_hits(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """The different kinds of hit an ability makes: how, damage type and tags."""
    kinds: dict[tuple, dict[str, Any]] = {}
    for hit in hits(payload):
        if hit["heal"]:
            continue
        damage_type = "weapon" if hit["weapon"] else _HIT_TYPES.get(hit["damage_type"])
        key = (hit["channel"], damage_type, AOE_TAG in hit["tags"], DOT_TAG in hit["tags"])
        found = kinds.setdefault(key, {"channel": key[0], "type": key[1], "aoe": key[2], "dot": key[3], "tags": set()})
        found["tags"] |= hit["tags"]
    return list(kinds.values())


def attack_parts(payload: dict[str, Any]) -> list[tuple[str, list[dict[str, Any]]]]:
    """An ability's hits as the game names them: an effect can carry its own name, like the Shadow Mass inside Energized Shot,
    and combat logs list its damage under that. Parts with one name that hit in different ways are separate too: a cooldown
    can stop one and not the other. [choice] Labels of the makers ("[HIDDEN]...", "roar 4", "Leap_3") count as the ability's name."""
    own = payload.get("name") or ""
    named: dict[str, list[dict[str, Any]]] = {}
    for effect in payload.get("effects") or []:
        name = html.unescape(effect.get("name") or "").strip()
        label = not name or name[0].islower() or name.upper().startswith(("HIDDEN", "[HIDDEN")) or re.fullmatch(re.escape(own) + r"_\d+", name)
        named.setdefault(own if label else name, []).append(effect)
    return [(name, [hit]) for name, effects in named.items() for hit in attack_hits({**payload, "effects": effects})]


def reaches_others(payload: dict[str, Any]) -> dict[str, Any]:
    """A passive without the effects whose damage only lands on its owner, like the "god" damage the Stampeding Bull does to
    itself when Red's Acidic Jet hits it. An effect stays if it can reach someone else, or if the files leave that open."""
    effects = {effect["number"]: effect for effect in payload.get("effects") or []}
    if payload.get("type") != "passive":
        return payload

    def moved(overrides: list[dict[str, Any]] | None, own: bool) -> bool:
        return all(one["type"] == "caster" for one in overrides) if overrides else own

    lands: dict[int, set[bool]] = {}
    seen: set[tuple[int, bool]] = set()
    todo = [(number, True) for number, effect in effects.items() if effect.get("entry")]
    while todo:
        number, own = todo.pop()
        if (number, own) in seen or number not in effects:
            continue
        seen.add((number, own))
        effect = effects[number]
        own = moved(effect.get("target_overrides"), own)
        for branch in effect["branches"]:
            here = moved(branch.get("target_overrides"), own and {t["trigger"] for t in branch.get("triggers") or []} <= _ON_ITS_OWNER)
            for action in branch.get("actions") or []:
                if action["action_type"] == "damage":
                    lands.setdefault(number, set()).add(here)
                elif action["action_type"] == "call_effect":
                    todo.append((action["effect"], here or action.get("to_actor") == "caster"))
    return {**payload, "effects": [effect for number, effect in effects.items() if lands.get(number) != {True}]}


def fired_by(payload: dict[str, Any]) -> list[tuple[str, bool]]:
    """Abilities this one sets off, and whether the same enemy casts them. `from_actor` 2 is the caster, 3 its target. An
    area it puts down stays its own."""
    return [(action["ints"]["ability_spec"], action["action_type"] != "execute_ability" or action["ints"].get("from_actor") == 2)
            for effect in payload.get("effects") or [] for branch in effect["branches"] for action in branch.get("actions") or []
            if action["action_type"] in ("execute_ability", "create_area_effect", "expanding_area_of_effect")
            and str((action.get("ints") or {}).get("ability_spec")).startswith("abl.")]


def casters_of(listed: Iterable[str], fired: dict[str, list[tuple[str, bool]]]) -> dict[str, set[str]]:
    """For every ability no enemy lists: the listed ones that set it off, through any number of steps. None if someone else
    than their caster can cast it too."""
    listed = set(listed)
    by: dict[str, set[str]] = {}
    other = {ability for rows in fired.values() for ability, same in rows if not same}
    for start in listed:
        seen, todo = {start}, [start]
        while todo:
            for ability, _ in fired.get(todo.pop(), ()):
                if ability not in seen and ability not in listed and ability not in other:
                    seen.add(ability)
                    todo.append(ability)
                    by.setdefault(ability, set()).add(start)
    return by


def _folder_words(name: str) -> tuple[str, ...]:
    return tuple(word for word in name.split("_") if word not in ("add", "adds", "boss"))


def _is_add(name: str) -> bool:
    return not {"add", "adds"}.isdisjoint(name.split("_"))


def adds_of_folder(folders: list[str], npcs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The adds an ability belongs to by its folder: `adds.beam` is the NPC `add_beam`. Every add of the fight if the folder
    names none (`adds.shared`), nothing outside a folder of adds."""
    start = next((i for i, folder in enumerate(folders) if _is_add(folder)), None)
    if start is None:
        return []
    named = [(npc, npc["fqn"].rsplit(".", 1)[1]) for npc in npcs]
    for folder in reversed(folders[start:]):
        looking = _folder_words(folder)
        same = [(npc, name) for npc, name in named if looking and _folder_words(name)[:len(looking)] == looking]
        if same:
            return [npc for npc, name in same if _is_add(name)] or [npc for npc, _ in same]
    return [npc for npc, name in named if _is_add(name)]


def modes_of(flags: Any) -> set[str]:
    """The raid modes in `spnDifficultyLevelFlags`: 1 is 8-player story, 2 its veteran mode, 4 and 8 the same for 16 players.
    Master mode runs on the veteran enemies."""
    return {mode for mode, bit in _MODE_BITS.items() if int(flags or 0) & bit}


def npc_modes(npcs: list[dict[str, Any]]) -> None:
    """Sets `modes` on every enemy. One without flags is there in all modes that no other version of it has."""
    taken: dict[str, set[str]] = {}
    for npc in npcs:
        npc["modes"] = modes_of(npc["flags"])
        taken.setdefault(without_difficulty("." + npc["fqn"]), set()).update(npc["modes"])
    for npc in npcs:
        if not npc["modes"]:
            npc["modes"] = set(MODES) - taken[without_difficulty("." + npc["fqn"])] or set(MODES)


# ---------- protections ----------

def _opposite(need: str) -> str:
    """ "at 35% health or less" for "above 35% health" and the other way round, else the same text."""
    if " health or less" in need:
        return re.sub(r"at (\d+)% health or less", r"above \1% health", need)
    return re.sub(r"above (\d+)% health", r"at \1% health or less", need)


def _then(before: list[str], *later: list[str]) -> list[str]:
    """What is asked along the way. A later step that asks the opposite replaces the earlier one: Kolto Overload waits above
    35% health and heals once you drop to it."""
    result = list(before)
    for step in later:
        result = [need for need in result if _opposite(need) == need or _opposite(need) not in step]
        result += [need for need in step if need not in result]
    return result


def _shorter(text: str) -> str:
    """ "at 35% health or less (60% with Kolto Surge)": a talent that only moves the health limit."""
    limit = r"(above|at) (\d+)% health( or less)?"
    for without_first in (True, False):
        plain, talent = rf"{limit} and without (.+?)", rf"{limit} and with (.+?)"
        found = re.fullmatch(f"{plain} or {talent}" if without_first else f"{talent} or {plain}", text)
        if found:
            a, b = found.groups()[:4], found.groups()[4:]
            usual, moved = (a, b) if without_first else (b, a)
            if usual[0] == moved[0] and usual[2:] == moved[2:]:
                return f"{usual[0]} {usual[1]}% health{usual[2] or ''} ({moved[1]}% with {moved[3]})"
    return text


def tag_givers(payloads: Iterable[tuple[str, dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    """Which effects of player abilities and passives carry a tag: what a condition that only names a tag asks for."""
    result: dict[str, list[dict[str, Any]]] = {}
    for fqn, payload in payloads:
        for effect in payload.get("effects") or []:
            tags = effect.get("tags") or []
            for tag in tags:
                result.setdefault(tag, []).append({
                    "fqn": fqn, "passive": payload.get("type") != "active", "seconds": effect.get("duration") or 0,
                    "lasting": bool(effect.get("entry")) and not effect.get("duration"), "not_on_bosses": bool(_BOSS_IMMUNE.intersection(tags))})
    return result


def with_givers(payload: dict[str, Any], givers: dict[str, list[dict[str, Any]]], fqn: str) -> dict[str, Any]:
    """The payload with every condition that asks for a tag saying what gives that tag."""
    def told(owner: dict[str, Any]) -> dict[str, Any]:
        conditions = owner.get("conditions")
        if not conditions or not any(item.get("tags") for item in conditions.get("list") or []):
            return owner
        items = [{**item, "of": fqn, "given_by": [giver for tag in item["tags"] for giver in givers.get(tag, [])]} if item.get("tags") else item for item in conditions["list"]]
        return {**owner, "conditions": {**conditions, "list": items}}
    return {**payload, "effects": [{**told(effect), "branches": [told(branch) for branch in effect.get("branches") or []]} for effect in payload.get("effects") or []]}


def more_stacks(passives: Iterable[dict[str, Any]]) -> dict[str, int]:
    """{ability or tag: extra stacks} from passives and talents, like Thermal Screen's three more of Heat Screen."""
    extra: Counter = Counter()
    for passive in passives:
        for effect in passive.get("effects") or []:
            for branch in effect.get("branches") or []:
                if effect.get("conditions") or branch.get("conditions"):
                    continue
                for action in branch.get("actions") or []:
                    if action["action_type"] == "modify_meta_stat" and (action.get("ints") or {}).get("stat") == _MOST_STACKS:
                        for target in action.get("tags") or []:
                            extra[target] += int((action.get("floats") or {}).get("amount") or 0)
    return dict(extra)


def with_more_stacks(payload: dict[str, Any], extra: dict[str, int], fqn: str, talent: str | None = None) -> dict[str, Any]:
    """The payload with the stack limits such passives give it. With `talent`, the limit is only noted as what that talent makes it."""
    def raised(effect: dict[str, Any]) -> dict[str, Any]:
        charge, more = effect.get("stack_charge") or {}, sum(extra.get(name, 0) for name in {fqn, *(effect.get("tags") or [])})
        if more <= 0 or (charge.get("max") or 0) <= 1:
            return effect
        most = charge["max"] + more
        return {**effect, "stack_charge": {**charge, **({"with": f"{most} with {talent}"} if talent else {"max": most})}}
    return {**payload, "effects": [raised(effect) for effect in payload.get("effects") or []]} if extra else payload


def _tag_needs(item: dict[str, Any], enemy: bool, always: set[str], picks: dict[str, str]) -> list[str] | None:
    """A condition that asks for a tag, answered by what gives the tag."""
    givers, negated = item.get("given_by") or [], bool(item.get("negated"))
    if not givers:
        return [_OTHER]
    if enemy and item.get("actor") == "target":
        return [_OTHER] if not all(giver["not_on_bosses"] for giver in givers) else [] if negated else None
    if all(giver["passive"] for giver in givers):  # only you can have it, from your own passives, talents and gear
        mine = [giver for giver in givers if giver["fqn"] in always]
        if mine and any(giver["lasting"] for giver in mine):
            return None if negated else []
        chosen = list(dict.fromkeys(picks[giver["fqn"]] for giver in givers if giver["fqn"] in picks))
        if chosen and not mine:
            return [("without " if negated else "with ") + " or ".join(chosen)]
        return [_OTHER] if mine else [] if negated else None
    own = [giver["seconds"] for giver in givers if giver["fqn"] == item.get("of")]
    if negated and own and max(own):
        return [f"if the last one was over {max(own):g}s ago"]
    state = next((_STATES[tag.rsplit(".", 1)[1]] for tag in item["tags"] if tag.rsplit(".", 1)[1] in _STATES), None)
    return [f"while {'not ' if negated else ''}{state}"] if state else [_OTHER]


def _condition_needs(item: dict[str, Any], enemy: bool, discipline: str, always: set[str], picks: dict[str, str],
                     area: bool = False) -> list[str] | None:
    kind, negated, spec = item.get("type"), bool(item.get("negated")), item.get("ability_spec")
    on_you = item.get("actor") == "caster" or (item.get("actor") == "target" and not enemy)
    if kind in ("has_ability", "has_effect") and isinstance(spec, str) and on_you:
        if spec in always:
            return None if negated else []
        if spec in picks:
            return [("without " if negated else "with ") + picks[spec]]
        return [] if negated else None
    if kind == "is_discipline" and item.get("disciplines") and not (enemy and item.get("actor") == "target"):
        return [] if (discipline in item["disciplines"]) != negated else None
    if kind == "has_effect" and item.get("actor") == "target" and item.get("tags") == [_RAID_BOSS_TAG]:
        return None if negated else []  # Diversion and Advanced Terminator Droid leave raid bosses out this way
    if kind == "is_target_caster" and not enemy:
        return None if negated else []  # the one it lands on is you
    if kind == "is_not_in_cover" and not negated:
        return []  # asked when you press it: Take Cover puts you in cover
    if kind == "is_in_cover" and not negated and not enemy:
        return ["while in cover"]
    if kind == "if_spell_hit" and not negated:
        return []  # the ability landed
    if kind == "is_friend" and not negated:
        return None  # goes on an ally, not on you
    if kind == "is_enemy":
        return [] if area or enemy != negated else None  # an area finds whoever it asks for
    if enemy and kind in _ON_A_BOSS | {"is_player"}:
        return [] if (kind != "is_player") != negated else None
    if kind == "has_effect" and item.get("tags"):
        return _tag_needs(item, enemy, always, picks)
    floats = item.get("floats") or {}
    if kind == "in_range" and not negated and not floats.get("min"):
        return [f"within {floats.get('max', 0) * 10:g} m"] if enemy else []  # you are always near yourself
    if kind == "if_health" and floats.get("health_percent") and not negated:
        words = {"gt": "above {}% health", "gte": "at {}% health or more", "lt": "below {}% health", "lte": "at {}% health or less"}.get(item.get("comparison") or "")
        if on_you and item.get("comparison") == "lte" and floats["health_percent"] >= 99:
            return ["below full health"]
        if words and (on_you or enemy):
            return [("" if on_you else "while the boss is ") + words.format(f"{floats['health_percent']:g}")]
    if kind == "if_stack_charge":
        return ["depending on its stacks"]
    if kind == "is_dual_wielding" and not negated and on_you:
        return ["with two weapons"]
    return [_OTHER]


def needs(conditions: dict[str, Any] | None, enemy: bool, discipline: str, always: set[str], picks: dict[str, str],
          area: bool = False) -> list[str] | None:
    """What a condition asks for: [] nothing more, a list of picks, or None when this discipline can never meet it.
    `area`: the condition picks who in an area is hit."""
    if not conditions or not conditions.get("logic"):
        return []
    by_id = {item.get("id"): item for item in conditions.get("list") or []}

    def walk(logic: dict[str, Any]) -> list[str] | None:
        if "condition" in logic:
            return _condition_needs(by_id.get(logic["condition"]) or {}, enemy, discipline, always, picks, area)
        parts = [walk(part) for part in logic.get("operands") or []]
        if logic.get("op") == "and":
            return None if None in parts else list(dict.fromkeys(text for part in parts for text in part))
        if logic.get("op") == "or":
            parts = [part for part in parts if part is not None]
            parts = [part for part in parts if not any(set(other) < set(part) for other in parts)]  # the easier way is enough
            return None if not parts else [] if [] in parts else [_shorter(" or ".join(dict.fromkeys(" and ".join(p) for p in parts)))]
        return [_OTHER]

    return walk(conditions["logic"])


def _in_area(item: dict[str, Any]) -> bool:
    """Whether an effect or branch goes to everyone in an area, like Firestorm's cone."""
    return any(str(override.get("type")).startswith("aoe_") for override in item.get("target_overrides") or [])


def _filters(triggers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The hits that set a protection off, one entry per trigger; empty means it does not depend on the hit."""
    result = []
    for trigger in triggers:
        if trigger.get("trigger") not in _ON_HIT:
            continue
        ints = trigger.get("ints") or {}
        channel = _WEAPON_MODES.get(ints.get("weapon_mode")) or _SPELL_TYPES.get(ints.get("spell_type"))
        result.append({"channel": channel, "type": DAMAGE_TYPES.get(ints.get("damage_type")),
                       "tags": set(trigger.get("tags") or []), "without": set(trigger.get("excluded_tags") or [])})
    return result


def lasting(payloads: Iterable[dict[str, Any]]) -> dict[str, float]:
    """What these passives always add to a character's defenses, like on the character sheet: nothing that runs out, needs
    something first or is put on someone else."""
    total = dict.fromkeys(_LASTING.values(), 0.0)
    for payload in payloads:
        for effect in (payload.get("effects") or []) if payload.get("type") != "active" else []:
            if effect.get("duration") or effect.get("slot_type") == "conSlotEffectNegative":
                continue
            for branch in effect["branches"]:
                if branch.get("conditions") or any(t["trigger"] != "on_apply" for t in branch.get("triggers") or []):
                    continue
                for action in branch.get("actions") or []:
                    if action["action_type"] == "modify_stat" and action.get("stat") in _LASTING:
                        total[_LASTING[action["stat"]]] += action.get("amount_percent") or action.get("amount_max") or 0.0
    return {name: round(value, 4) for name, value in total.items()}


# Passives a rotation can always keep up: Retaliation / Riposte every 6s for 10s, and the hits of Ataru [choice]. Only which ones is
# chosen here; what they give is read from the files.
KEPT_UP = frozenset({
    "abl.sith_warrior.skill.immortal.blade_barricade", "abl.jedi_knight.skill.defense.blade_barricade",
    "abl.sith_warrior.skill.carnage.frenzied_sabers", "abl.jedi_knight.skill.combat.saber_screen",
})


def kept_up(payloads: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """[{name, defense, resist}] of `KEPT_UP` passives: what their buffs give with every stack. Not on the character sheet."""
    rows = []
    for payload in payloads:
        row = {"name": payload.get("name"), "defense": 0.0, "resist": 0.0}
        for effect in payload.get("effects") or []:
            if not effect.get("duration") or effect.get("slot_type") == "conSlotEffectNegative":
                continue
            charge = effect.get("stack_charge") or {}
            stacks = (charge.get("max") or 1) if charge.get("scales_with_stack_charge") else 1
            gives = _accuracies([action for branch in effect["branches"] for action in branch.get("actions") or []], "defense")
            row["defense"] += stacks * gives.get("melee", 0.0)
            row["resist"] += stacks * gives.get("force", 0.0)
        if row["defense"] or row["resist"]:
            rows.append({**row, "defense": round(row["defense"], 4), "resist": round(row["resist"], 4)})
    return rows


def _pool(floats: dict[str, Any]) -> list[float] | None:
    """[fixed amount, amount for each point of bonus healing] a bubble absorbs. None if the files store its size in another way."""
    health, power = floats.get("standard_health_percent_max") or 0.0, floats.get("healing_power_coefficient") or 0.0
    return [round(health * STANDARD_HEALING), round(power, 3)] if health else None


def _protection(action: dict[str, Any], enemy: bool) -> dict[str, Any] | None:
    floats, ints, kind = action.get("floats") or {}, action.get("ints") or {}, action["action_type"]
    if kind == "reflect_damage":
        bools = action.get("bools") or {}
        if enemy or not bools.get("absorb_damage"):
            return None  # sends damage back, but you still take the hit
        return {"kind": "reflect", "amount": 1.0, "channels": {c for c in _CHANNELS if bools.get(f"reflect_{c}")}, "types": None}
    if kind == "absorb_damage":
        pool = floats.get("standard_health_percent_max") or floats.get("standard_rating_percent_max") or floats.get("amount_max") \
            or floats.get("max_damage_absorbed")
        only = DAMAGE_TYPES.get(ints.get("damage_type"))
        return None if enemy else {"kind": "absorb_pool" if pool else "absorb", "amount": floats.get("amount_percent") or 0.0,
                                   "channels": None, "types": {only} if only else None,
                                   "pool": _pool(floats)}
    if kind == "heal":
        share = floats.get("amount_percent") or 0.0
        fixed = any(floats.get(f"{name}_max") for name in ("standard_health_percent", "standard_rating_percent", "amount"))
        return None if enemy or not (share or fixed) else {
            "kind": "heal" if share else "heal_fixed", "amount": share, "channels": None, "types": None}
    if kind == "modify_meta_stat" and ints.get("stat") == _TAKEN_FROM_TAG and AOE_TAG in (action.get("tags") or []):
        return None if enemy else {"kind": "area", "amount": -(floats.get("amount") or 0.0), "channels": None, "types": None}
    if kind == "modify_stat" and str(action.get("stat")).lower() == "stat_rtg_armor":
        return None if enemy else {"kind": "armor", "amount": action.get("amount_percent") or 0.0, "channels": None, "types": set(_ARMOR_TYPES)}
    found = _STAT.match(str(action.get("stat") or "")) if kind == "modify_stat" else None
    if not found:
        return None
    channel, what, reduction, damage_type, shielded, shield, received, health, dealt = found.groups()
    amount = action.get("amount_min") or action.get("amount_percent") or 0.0
    if what and (what.lower() == "accuracy") == enemy:
        return {"kind": what.lower(), "amount": -amount if enemy else amount, "channels": {channel.lower()}, "types": None}
    if enemy and not (what or reduction or shield or received or health):  # the enemy deals less damage
        return {"kind": "weaken", "amount": -amount, "channels": {dealt.lower()} if dealt else None, "types": None}
    if enemy:
        return None
    if reduction and damage_type.lower() in _ALL_TYPES:
        return {"kind": "reduction", "amount": amount, "channels": None, "types": {damage_type.lower()}}
    if shield:
        return {"kind": f"shield_{shield.lower()}", "amount": amount, "channels": {shielded.lower()}, "types": None}
    if received:
        return {"kind": "taken", "amount": -amount, "channels": None, "types": None}
    if health:
        return {"kind": "health", "amount": amount, "channels": None, "types": None}
    return None


def protections(payload: dict[str, Any], discipline: str, always: set[str], picks: dict[str, str]) -> list[dict[str, Any]]:
    """What using an ability protects from: effects it starts with, and the ones those call right away or when you are hit."""
    effects = {effect["number"]: effect for effect in payload.get("effects") or []}
    found: dict[tuple, dict[str, Any]] = {}

    on_ally = payload.get("target_rule") == "friendly"

    def yours(item: dict[str, Any], before: bool) -> bool:
        """Whether you get an effect: a stored target override says who does, else it goes where the last one went."""
        kinds = {override.get("type") for override in item.get("target_overrides") or []}
        if "trigger_target" in kinds and payload.get("used_on", "self") != "self":
            return False  # goes to whom you used the ability on, like Hotswap's damage reduction for your guarded ally
        return True if "caster" in kinds else not on_ally if "primary_target" in kinds else before

    def visit(number: int, so_far: list[str], seen: tuple[int, ...], seconds: float, mine: bool, late: bool = False) -> None:
        effect = effects.get(number)
        if effect is None or number in seen:
            return
        enemy, mine = on_enemy(effect, payload), yours(effect, mine)
        if enemy and _BOSS_IMMUNE & set(effect.get("tags") or []):
            return
        own = needs(effect.get("conditions"), enemy, discipline, always, picks, _in_area(effect))
        if own is None:
            return
        seconds = max(seconds, effect.get("duration") or 0.0)  # a short effect renewed by a longer one lasts as long as that
        for branch in effect["branches"]:
            asked = needs(branch.get("conditions"), enemy, discipline, always, picks, _in_area(branch))
            triggers = branch.get("triggers") or []
            names = {t.get("trigger") for t in triggers}
            at_end = not names & _DIRECT and bool(names & _AT_THE_END)
            direct = not triggers or at_end or bool(names & _DIRECT)
            wait = max((t.get("delay") or 0.0 for t in triggers), default=0.0) if "on_timer_expired" in names else effect.get("duration") or 99.0  # no duration: until you end it
            after_it = late or (at_end and wait >= 1)  # Discharge's 0.3 s is no wait
            filters = _filters(triggers)
            dealt = "on_damage_dealt" in names
            if asked is None or not (direct or filters or dealt):
                continue
            wanted, here = _then(so_far, own, asked), yours(branch, mine)
            for action in branch.get("actions") or []:
                if action["action_type"] == "call_effect":
                    if direct or filters:
                        after = [] if direct else [_AFTER_HIT]
                        visit(action["effect"], _then(wanted, after, _result_needs(action.get("results"))),
                              (*seen, number), 0.0 if at_end else seconds, here, after_it)
                    continue
                row = _protection(action, enemy)
                heal = row is not None and row["kind"].startswith("heal")
                # [choice] A shield for an ally counts too: players can cast those on themselves. The files do not say so.
                own_shield = row is not None and on_ally and not (here or enemy) and row["kind"].startswith("absorb")
                if row is None or not (here or enemy or own_shield) or (row["amount"] <= 0 and row["kind"] != "heal_fixed") or not (direct or filters or heal):
                    continue
                charge = effect.get("stack_charge") or {}
                row["stacks"] = int(charge.get("max") or 1) if charge.get("scales_with_stack_charge") else 1
                row["most"] = charge.get("with") if row["stacks"] > 1 else None
                row["when"] = "" if direct else "hit" if filters else "deal"
                row["tick"] = effect.get("tick_interval") if heal and "on_tick" in names else None
                row["late"] = after_it
                row["limit"] = max((float((t.get("intervals") or {}).get("interval_61") or 0) for t in triggers), default=0.0)
                asks = [*wanted, _ON_YOURSELF] if own_shield else wanted
                key = (row["kind"], round(row["amount"], 4), tuple(asks), number, row["when"], after_it, repr(filters))
                if key in found:  # one stat per channel / damage type: the same protection
                    for part in ("channels", "types"):
                        found[key][part] = found[key][part] and found[key][part] | (row[part] or set())
                else:
                    found[key] = {**row, "needs": asks, "seconds": seconds, "filters": filters, "tags": frozenset(effect.get("tags") or [])}

    for number, effect in effects.items():
        if effect.get("entry"):
            visit(number, [], (), 0.0, not on_ally)
    # What you get right away is not listed again as something that also follows from being hit.
    now = {(row["kind"], row["amount"], row["when"], tuple(row["needs"])) for row in found.values()}
    return [row for row in found.values() if _AFTER_HIT not in row["needs"]
            or (row["kind"], row["amount"], row["when"], tuple(n for n in row["needs"] if n != _AFTER_HIT)) not in now]


def set_off_part(passive: dict[str, Any], sets_off: Callable[[dict[str, Any]], bool], used_on: str = "self") -> dict[str, Any] | None:
    """The part of a passive or talent that runs when an ability is used, as if using it started that part.

    Some protection is stored there and not in the ability: Overcharge Saber's damage reduction is in Premonition.
    A trigger that names no ability and no tag answers to everything you press and says nothing about one ability.
    `used_on` is the target rule of the ability.
    """
    effects = []
    for effect in passive.get("effects") or []:
        branches = [
            {**branch, "triggers": [{"trigger": "on_apply"}]} for branch in (effect["branches"] if effect.get("entry") else [])
            if any(_names_something(t) and sets_off(t) for t in branch.get("triggers") or [])]
        effects.append({**effect, "entry": bool(branches), "branches": branches or ([] if effect.get("entry") else effect["branches"])})
    if not any(effect["entry"] for effect in effects):
        return None
    return {**passive, "type": "active", "target_rule": "self", "used_on": used_on, "effects": effects}


def _names_something(trigger: dict[str, Any]) -> bool:
    spec = (trigger.get("ints") or {}).get("ability_spec")
    return bool(trigger.get("tags")) or bool(spec and str(spec) != "0")


def _result_needs(results: list[str] | None) -> list[str]:
    """What an effect that follows from a hit asks of that hit: nothing when a normal hit is enough."""
    if not results or "effResultOk" in results:
        return []
    return ["if the hit is " + " or ".join(sorted(r.replace("effResult", "").lower() for r in results))]


def _accuracies(actions: Iterable[dict[str, Any]], what: str) -> dict[str, float]:
    """{channel: change} of accuracy or defense that these actions make."""
    found: dict[str, float] = {}
    for action in actions:
        stat = _STAT.match(str(action.get("stat") or "")) if action.get("action_type") == "modify_stat" else None
        if stat and (stat[2] or "").lower() == what:
            channel = stat[1].lower()
            found[channel] = round(found.get(channel, 0.0) + (action.get("amount_min") or action.get("amount_percent") or 0.0), 4)
    return found


def always_accurate(payload: dict[str, Any]) -> dict[str, float]:
    """{channel: accuracy} a passive always gives its owner, like the 110% for melee and ranged of Izax. Not what runs out, needs
    something or is set off later: only effects the passive starts with, and branches that run at once."""
    if payload.get("type") != "passive":
        return {}
    actions = [action for effect in payload.get("effects") or [] if effect.get("entry") and not effect.get("duration") and effect.get("slot_type") != "conSlotEffectNegative"
               and not effect.get("conditions")
               for branch in effect.get("branches") or [] if not branch.get("conditions") and all(t["trigger"] == "on_apply" for t in branch.get("triggers") or [])
               for action in branch.get("actions") or []]
    return {channel: amount for channel, amount in _accuracies(actions, "accuracy").items() if amount > 0}


def accuracy_of(fqn: str, boosts: dict[str, dict[str, float]], owners: dict[str, list[dict[str, Any]]]) -> dict[str, float]:
    """{channel: accuracy} the user of an ability always has. `boosts`: by passive, from `always_accurate`. The passive counts if an
    enemy lists both. If no enemy lists one of the two (newer bosses get them by script), it counts for its own folder [choice]."""
    def listed(ability: str) -> set[str]:
        return {npc["fqn"] for npc in owners.get(ability) or []}

    total: dict[str, float] = {}
    mine, home = listed(fqn), fqn.rsplit(".", 1)[0]
    for passive, gives in boosts.items():
        theirs = listed(passive)
        if mine & theirs if mine and theirs else passive.rsplit(".", 1)[0] == home:
            for channel, amount in gives.items():
                total[channel] = round(total.get(channel, 0.0) + amount, 4)
    return total


def in_all(found: list[dict[str, float]]) -> dict[str, float]:
    """The accuracy every one of these abilities has: a row can hold the same attack of several difficulties [choice]."""
    return {channel: min(one[channel] for one in found) for channel in sorted(set.intersection(*map(set, found)))} if found else {}


def for_a_while(payloads: dict[str, dict[str, Any]], always: Iterable[str]) -> list[dict[str, Any]]:
    """Effects of a fight with a name that change whether attacks hit, but not all the time: more accuracy for an enemy, or less
    defense for a player. Only told, never counted. The same effect of several difficulties is one row with its smallest and
    largest amount."""
    rows: dict[tuple, dict[str, Any]] = {}
    for fqn, payload in payloads.items():
        for effect in payload.get("effects") or []:
            actions = [action for branch in effect.get("branches") or [] for action in branch.get("actions") or []]
            # An effect without a name of its own has the ability's with a number, like "Melee Stance_1".
            name = re.sub(r"_\d+$", "", effect.get("name") or "") or payload.get("name")
            if not name or fqn in always:
                continue
            on_player = on_enemy(effect, payload)
            gives = {c: a for c, a in _accuracies(actions, "defense" if on_player else "accuracy").items() if (a < 0 if on_player else a > 0)}
            for amount in sorted(set(gives.values())):
                channels = sorted(c for c in gives if gives[c] == amount)
                row = rows.setdefault((name, on_player, tuple(channels)), {
                    "name": name, "what": "defense" if on_player else "accuracy", "channels": channels, "amounts": [amount, amount], "stacks": 1})
                row["amounts"] = [min(row["amounts"][0], amount), max(row["amounts"][1], amount)]
                charge = effect.get("stack_charge") or {}
                if charge.get("scales_with_stack_charge"):
                    row["stacks"] = max(row["stacks"], int(charge.get("max") or 1))
    return sorted(rows.values(), key=lambda row: (row["name"], row["what"], row["channels"]))


def is_dcd(payload: dict[str, Any]) -> bool:
    """Whether the game itself marks an ability as a defensive cooldown."""
    return any(_DCD_TAG in (effect.get("tags") or []) for effect in payload.get("effects") or [])


def folded(payload: dict[str, Any], rows: list[dict[str, Any]], tank: bool) -> bool:
    """[choice] Whether an ability only shows with "Show minor effects": it protects a little, is a plain heal, or is an
    attack of a discipline that is no tank, unless that avoids whole hits (Mad Dash). Never what the game marks as a defensive cooldown."""
    if is_dcd(payload):
        return False
    return all(map(is_minor, rows)) or all(row["kind"] == "heal_fixed" for row in rows) or (
        not tank and bool(attack_hits(payload)) and not any(map(strong, rows)))


def worth_listing(payload: dict[str, Any], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """[choice] The protections of an ability that belong on the page. None if you cannot use it in combat (Stealth), and not
    the small debuffs a tank's normal attacks keep on the boss (Wither, Discharge): told by the user."""
    if any(item["type"] == "is_not_in_combat" and item.get("actor") == "caster" and not item.get("negated")
           for item in (payload.get("conditions") or {}).get("list") or []):
        return []
    return [row for row in rows if not (row["kind"] in ("weaken", "accuracy") and is_minor(row))]


def is_minor(row: dict[str, Any]) -> bool:
    """[choice] Under MINOR even with every stack and tick. Never for what has no known size in total."""
    if row["kind"] in ("reflect", "absorb_pool", "heal_fixed") or (row["kind"] == "heal" and row["when"]):
        return False
    ticks = int(row["seconds"] / row["tick"] + 1e-6) if row["tick"] and row["seconds"] else 1
    return row["amount"] * row["stacks"] * ticks < MINOR - 1e-6


def works(protection: dict[str, Any], hit: dict[str, Any]) -> bool | None:
    """Whether a protection covers a hit; None where the game files do not say."""
    if protection["kind"] in _HEALS and not protection["filters"]:
        return True  # does not depend on the attack
    if hit["type"] == "god":
        return False  # [choice] nothing stops it: told by the user, not in the files
    if protection["kind"] == "area" and not hit["aoe"]:
        return False
    types = protection["types"]
    if protection["kind"].startswith("shield") and hit["type"] != "weapon":
        types = {"kinetic", "energy"}  # [choice] all a shield stops: told by the user, not in the files
    unknown = False

    def fits(channels: set[str] | None, types: set[str] | None) -> bool:
        nonlocal unknown
        if channels is not None:
            if hit["channel"] is None:
                unknown = True
            elif hit["channel"] not in channels:
                return False
        if types is not None:
            if hit["type"] in ("weapon", None):
                unknown = unknown or not types >= (_ARMOR_TYPES if hit["type"] == "weapon" else _ALL_TYPES)
            elif hit["type"] not in types:
                return False
        return True

    if not fits(protection["channels"], types):
        return False
    base, maybe = unknown, False
    for rule in protection["filters"]:
        unknown = base
        if rule["without"] & hit["tags"] or (rule["tags"] and not rule["tags"] & hit["tags"]):
            continue
        if fits({rule["channel"]} if rule["channel"] else None, {rule["type"]} if rule["type"] else None):
            if not unknown:
                return True
            maybe = True
    if protection["filters"]:
        return None if maybe else False
    return None if unknown else True


def protection_text(row: dict[str, Any]) -> str:
    amount = f"{round(row['amount'] * 100, 1):g}%"
    if row["kind"] == "defense" and row["amount"] >= 10:
        return "full defense"  # Force Barrier stores 20000%
    resist = row["channels"] and row["channels"] <= {"force", "tech"}
    return {"defense": f"+{amount} {'resist' if resist else 'defense'}", "accuracy": f"-{amount} boss accuracy", "weaken": f"boss deals {amount} less damage",
            "reduction": f"+{amount} damage reduction", "armor": f"+{amount} armor", "taken": f"-{amount} damage taken", "area": f"-{amount} area damage taken",
            "absorb": f"absorbs {amount}",
            "absorb_pool": "absorbs", "reflect": "reflects it", "health": f"+{amount} max health", "shield_chance": f"+{amount} shield chance",
            "shield_absorb": f"+{amount} shield absorption", "heal": f"heals {amount} health", "heal_fixed": "heals"}[row["kind"]]


def protection_detail(row: dict[str, Any]) -> str:
    """How a protection comes about, for the small print: stacks, ticks and what sets it off."""
    parts = ["fixed amount"] if row["kind"] in ("absorb_pool", "heal_fixed") else []
    if row["stacks"] > 1:
        parts.append(f"per stack, up to {row['stacks']}" + (f" ({row['most']})" if row.get("most") else ""))
    if row["tick"]:
        parts.append(f"every {row['tick']:g}s")
    if row.get("late"):
        parts.append("once it ends")
    if row["when"] == "deal" or (row["when"] == "hit" and row["kind"].startswith("heal")):
        parts.append("when you " + ("deal damage" if row["when"] == "deal" else "are hit"))
        if row["limit"]:
            parts.append(f"max every {row['limit']:g}s")
    return ", ".join(parts)


def rules(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What stands under a cooldown's name: each kind of protection, which attacks it works on, and how much it heals."""
    result = []
    for what, on in dict.fromkeys(map(rule_text, rows)):
        same = [row for row in rows if rule_text(row) == (what, on)]
        how = [", ".join(filter(None, (protection_text(row).removeprefix("heals").strip(), protection_detail(row), *row["needs"])))
               for row in same if row["kind"] in _HEALS]
        result.append({"what": what, "on": on, "how": list(dict.fromkeys(how)), "minor": all(map(is_minor, same))})
    return result


def _listed(names: Iterable[str], last: str = "and") -> str:
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" {last} " + names[-1]


def _attack_word(channel: str) -> str:
    return "Force" if channel == "force" else channel


def _asked_channels(row: dict[str, Any]) -> set[str]:
    """The ways of being hit a protection is limited to; empty when it covers all of them."""
    asked = set(row["channels"] or _CHANNELS)
    if row["filters"] and all(rule["channel"] for rule in row["filters"]):
        asked &= {rule["channel"] for rule in row["filters"]}
    return set() if asked == _CHANNELS else asked


def rule_text(row: dict[str, Any]) -> tuple[str, str]:
    """(what it is, which attacks it works on): the rule `works` follows, in words."""
    kind = row["kind"]
    label = {"defense": "Defense", "accuracy": "Boss accuracy", "weaken": "Boss damage", "reduction": "Damage reduction", "taken": "Damage taken",
             "reflect": "Reflect", "armor": "Armor", "health": "Max health", "area": "Area damage taken"}.get(kind) or {"a": "Absorb", "s": "Shield", "h": "Healing"}[kind[0]]
    asked = _asked_channels(row)
    if kind == "defense" and asked and asked <= {"force", "tech"}:
        label = "Resist"
    if kind in _HEALS and not row["filters"]:
        return label, "any attack"
    if kind.startswith("shield") or kind == "armor":
        return label, "kinetic, energy and weapon damage"
    if kind == "area":
        return label, "area attacks"
    left_out = [word for tag, word in _TAG_WORDS.items() if row["filters"] and all(tag in rule["without"] for rule in row["filters"])]
    base = _listed(_attack_word(c) for c in sorted(asked)) + " attacks" if asked else 'all but "god" damage'
    return label, base + (", not " + _listed(left_out, "or") if left_out else "")


def reason(row: dict[str, Any], hit: dict[str, Any]) -> str:
    """The property of a hit that decides whether a protection works on it. Empty when it works on nearly everything."""
    if row["kind"] in _HEALS and not row["filters"]:
        return ""
    if hit["type"] == "god":
        return '"god" damage'
    if row["kind"] == "area":
        return "area attack" if hit["aoe"] else "not an area attack"
    limited = row["types"] and hit["type"] not in (None, "weapon") and hit["type"] not in row["types"]
    if row["kind"].startswith("shield") or limited:
        return {None: "damage type not stored", "none": "no damage type"}.get(hit["type"]) or hit["type"] + " damage"
    asked = _asked_channels(row)
    if asked and hit["channel"] not in asked:
        return _attack_word(hit["channel"]) + " attack" if hit["channel"] else "how it hits is not stored"
    if works(row, hit) is False:
        words_ = [word for tag, word in _TAG_WORDS.items() if any(tag in rule["without"] & hit["tags"] for rule in row["filters"])]
        return _listed(words_) if words_ else "the attack has a tag this leaves out"
    return _attack_word(hit["channel"]) + " attack" if asked else ""


def strong(row: dict[str, Any]) -> bool:
    """Covers the whole hit: reflected, fully absorbed, or 100% or more defense."""
    return row["kind"] == "reflect" or (row["kind"] in ("absorb", "defense") and row["amount"] >= 1.0)


def answer(rows: list[dict[str, Any]], kinds: list[dict[str, Any]]) -> dict[str, Any]:
    """One table cell: what a cooldown does against an attack. `level` is full, part, health, unknown or no."""
    parts, order, against = [], ("full", "part", "health", "unknown", "no"), []
    for row in rows:
        found = [works(row, kind) for kind in kinds]
        if True not in found and None not in found:
            against += [reason(row, kind) for kind in kinds]
            continue
        sure = True in found
        part = {
            "level": "unknown" if not sure else "health" if row["kind"].startswith("heal") else "full" if strong(row) and all(found) else "part",
            "text": protection_text(row), "detail": protection_detail(row),
            "heal": row["kind"] in _HEALS, "why": list(dict.fromkeys(filter(None, (reason(row, k) for k, ok in zip(kinds, found) if ok is (True if sure else None))))),
            "needs": row["needs"], "minor": is_minor(row), "from": row.get("from"),
            "seconds": row["seconds"],
            "only": sorted({k["channel"] or "other" for k, ok in zip(kinds, found) if ok}) if sure and not all(found) else [],
        }
        pools = [row["pool"]] if row.get("pool") and sure else []
        same = next((p for p in parts if {**p, "pools": []} == {**part, "pools": []}), None)
        if same is None:
            parts.append({**part, "pools": pools})
        else:  # Force Barrier stores one shield for each stack
            same["pools"] += [pool for pool in pools if pool not in same["pools"]]
    firm = [part for part in parts if not part["needs"]] or parts
    return {"level": min((part["level"] for part in firm), key=order.index, default="no"),
            "sure": bool(firm) and not firm[0]["needs"], "parts": parts,
            "why_not": [] if any(part["level"] != "health" for part in parts) else list(dict.fromkeys(filter(None, against)))}
