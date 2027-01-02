"""What an ability / talent changes and which abilities get it, for the node viewer.

Every rule here reads names and numbers stored in the game files, nothing else:

* `modStatData` gives each stat a path (`stat.cbt.melee.damage_bonus`) and a number format (percent or not). The path
  says which hits a stat is about.
* A weapon hit stores its weapon slots (`cbtSlotEnum`), any other hit its `cbtSpellTypeEnum` and `cbtDamageType`.
* An effect stores whether it is a positive or a negative one (`conSlotEffectPositive` / `conSlotEffectNegative`).

Stored enum numbers are the position in the game's list plus one. Where the files do not say which abilities a stat
is about, nothing is listed.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, NamedTuple

from extractor.mod_stats import decode_stat_name

# cbtSlotEnum: 2 PrimaryRanged, 3 SecondaryMelee, 4 SecondaryRanged, 5 PrimaryMelee, 6 BothMelee, 7 BothRanged
_SLOT_CHANNEL = {"2": "ranged", "3": "melee", "4": "ranged", "5": "melee", "6": "melee", "7": "ranged"}
_SPELL_CHANNEL = {2: "tech", 3: "force"}  # cbtSpellTypeEnum
DAMAGE_TYPES = {1: "kinetic", 2: "energy", 3: "elemental", 4: "internal"}  # cbtDamageType
_CHANNELS = ("melee", "ranged", "force", "tech")
_CHANNEL_STATS = frozenset({"damage_bonus", "critical_chance", "critical_damage", "accuracy", "damage_dealt_modifier"})
_PERCENT_TYPES = frozenset({2, 6, "modStatType_PercentOfBase", "modStatType_PercentOfCurrent"})  # modStatTypeEnum


class Stat(NamedTuple):
    path: str
    percent: bool


class Scope(NamedTuple):
    """The hits a stat is about: `side` is dealt, taken or healing; `kind` a channel, a damage type or None for all."""

    side: str
    kind: str | None


def read_stat_table(fields: list[dict[str, Any]]) -> dict[str, Stat]:
    """Stat name -> path and format, from the resolved fields of the `modStatData` node."""
    table = next((field["value"] for field in fields if field["name"] == "modStatDescriptions"), [])
    result = {}
    for row in table:
        info = {item["name"]: item["value"] for item in row["value"]}
        result[row["key"]] = Stat(info.get("modStatFqn") or row["key"],
                                  info.get("modStatDisplayNumberFormat") == "guiTooltipNumberFormat_Percent")
    return result


def stat_scope(path: str) -> Scope | None:
    """The hits a stat path names, or None when it names none (your own health, armor penetration, cooldowns...)."""
    parts = path.split(".")
    if parts[:2] != ["stat", "cbt"] or len(parts) < 3:
        return None
    if parts[2] in _CHANNELS:
        return Scope("dealt", parts[2]) if parts[3:4] and parts[3] in _CHANNEL_STATS else None
    side = {"damage_done": "dealt", "damage_dealt": "dealt", "damage_received": "taken", "damage_taken": "taken",
            "healing_done": "healing"}.get(parts[2])
    if side is None:
        return None
    scale = re.match(r"scale_(?:channel|type)_(\w+)$", parts[3]) if len(parts) > 3 else None
    return Scope(side, scale[1] if scale else None)


_KINDS = "elemental|internal|energy|kinetic|melee|ranged|force|tech"
# Stat names of the files as players read them. What is not here keeps its name in the files.
_READS = {
    "range max": "maximum range", "charges max": "maximum charges", "effect charges max": "maximum effect charges",
    "effect charges initial": "effect charges at the start", "casting": "cast time", "channeling": "channel time", "charges recharge": "recharge time",
    "effect tick": "time between ticks", "effect trigger proc chance percent": "proc chance", "spell haste rating": "alacrity rating",
    "attack power rating": "power rating", "critical chance rating": "critical rating", "glance chance rating": "shield rating",
    "glance absorb rating": "absorption rating", "cbtstealtheffectivelevel": "stealth level", "force regen rate": "force regeneration",
    "force force regen rate": "force regeneration", "bonus general": "experience bonus",
}


def readable(label: str) -> str:
    """`damage reduction elemental` -> `elemental damage reduction`; the game calls a glance a shield."""
    label = re.sub(rf"^(damage reduction|healing power) ({_KINDS})$", r"\2 \1", _READS.get(label, label))
    return label.replace("glance chance", "shield chance").replace("glance absorb", "shield absorption")


def one_kind(path: str) -> tuple[str, str] | None:
    """(the stat for any kind, this kind) of a stat the files keep once for each damage type or kind of attack."""
    found = re.search(rf"(?<=[._])({_KINDS})(?=\.|$)", path)
    if not found or path.startswith(("stat.abl.cost", "stat.att")) or "regen" in path:
        return None
    return path[:found.start()] + "@" + path[found.end():], found[1]


def stat_label(path: str) -> str:
    """`stat.cbt.damage_dealt.scale_channel_force.modifier_percentage` -> `force damage dealt`."""
    parts = path.split(".")[1:]
    group = parts.pop(0) if len(parts) > 1 else ""
    parts = [p for p in parts if p not in ("modifier_percentage", "modifier_fixed", "time")]
    front = [re.sub(r"^scale_(channel|type)_", "", p) for p in parts if p.startswith("scale_")]
    parts = front + [p for p in parts if not p.startswith("scale_")]
    if parts and parts[0] == "cost":
        parts = parts[1:] + ["cost"]
    if parts[:2] in (["force", "force_max"], ["force", "force_regen_rate"]):
        parts = parts[1:]
    text = re.sub(r"_(modifier_)?percentage\b", "", " ".join(parts)).replace("_", " ")
    return readable({"rtg": f"{text} rating", "eff": f"effect {text}"}.get(group, text))


def amount_text(value: float, percent: bool, path: str = "") -> str:
    if percent:
        return f"{round(value * 100, 3):+g}%"
    return f"{round(value, 3):+g}" + ("s" if re.search(r"\.time(\.|$)", path) else "")


def hits(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Every damage and heal action: the effect it is in, what kind of hit it is, and all tags on it."""
    result = []
    for effect in payload.get("effects") or []:
        for branch in effect["branches"]:
            for action in branch.get("actions") or []:
                if action["action_type"] not in ("damage", "heal"):
                    continue
                heal, weapon = action["action_type"] == "heal", "hand" in action
                channels = {_SLOT_CHANNEL.get(str(slot)) for slot in action.get("slots") or ()} - {None}
                result.append({
                    "effect": effect["number"],
                    "name": effect.get("name") or "",
                    "heal": heal,
                    "weapon": weapon,
                    "channel": None if heal else (channels.pop() if len(channels) == 1 else None) if weapon
                    else _SPELL_CHANNEL.get(action.get("spell_type")),
                    "damage_type": action.get("damage_type"),
                    "type": DAMAGE_TYPES.get(action.get("damage_type")),  # a weapon hit takes its weapon's type
                    "tags": {*(payload.get("tags") or []), *(effect.get("tags") or []), *(action.get("tags") or [])},
                })
    return result


def description_numbers(tokens: Any, payload: dict[str, Any]) -> list[dict[str, Any]]:
    """What stands behind <<1>>, <<2>>... in an ability's description, from its `ablDescriptionTokens`: each names an effect and
    whether its duration, damage, healing or shield is meant. Only a duration is one number for everybody; for the rest `note`
    has the stored parts, because the result depends on the player's stats."""
    effects = {str(effect["number"]): effect for effect in payload.get("effects") or []}
    kinds = {"Damage": "damage", "Healing": "heal", "Absorption": "absorb_damage"}
    found = []
    for token in tokens if isinstance(tokens, list) else []:
        kind, effect = str(token.get("ablDescriptionTokenType")).removeprefix("ablDescriptionTokenType"), effects.get(str(token.get("ablDescriptionTokenEffect")))
        times = token.get("ablDescriptionTokenMultiplier") or 1.0
        row: dict[str, Any] = {"kind": kind.lower()}
        if kind == "Duration" and effect and effect.get("duration"):
            row["seconds"] = round(effect["duration"] * times, 3)
        elif kind in kinds:
            branches = (effect or {}).get("branches") or []
            meant = [b for b in branches if str(b.get("index")) == str(token.get("ablDescriptionTokenSubEffect"))] or branches
            action = next((a for b in meant for a in b.get("actions") or [] if a["action_type"] == kinds[kind]), None)
            values = {**(action or {}), **((action or {}).get("floats") or {})}
            parts = [f"{words} {values[key]:.4g}" for key, words in (("coeff", "coefficient"), ("healing_power_coefficient", "coefficient"), ("shp_min", "standard health"),
                     ("standard_health_percent_min", "standard health")) if isinstance(values.get(key), (int, float)) and values[key]]
            if "hand" in values:
                parts.append(f"{100 * (1 + (values.get('amp') or 0)):.4g}% weapon damage")
            row["note"] = (", ".join(parts) or "no numbers stored in that effect") + (f", counted {times:g} times" if times != 1 else "")
        found.append(row)
    return found


# Base classes as the conditions name them -> as the disciplines do.
_ORIGINS = {"spy": "agent", "jedi_wizard": "jedi_consular", "sith_sorcerer": "sith_inquisitor"}
_FACTIONS = {"1086966210362573345": "in the Republic"}  # the faction `cnd.global.is_rep` asks for
_PHASES = {"phsTypeFlashpoint": "flashpoints", "phsTypeRaid": "operations"}


def _any_of(names: list[str]) -> str:
    names = list(dict.fromkeys(names))
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}" if names else ""


def text_condition(node: dict[str, Any], classes: list[dict[str, Any]], discipline: str, rows: dict[str, dict[str, Any]],
                   read: Callable[[str], dict[str, Any]], name: Callable[[str], str], deep: int = 0) -> tuple[bool | None, str]:
    """(whether a `cnd.*` node holds for a discipline, what it asks for). None: it depends on a choice, the fight, or something the
    files do not explain. Without a discipline every answer is None. `rows` is what the discipline loads."""
    mine = next((row for row in classes if row["fqn"] == discipline), None)
    answers: list[bool | None] = []
    said: list[str] = []
    asked = {str(one.get("cndDisciplineId")) for one in node.get("cndConditions") or [] if str(one.get("cndConditionType")).endswith("_IsDiscipline")}
    if asked:  # every discipline of a class is the class
        styles = {style: {row["fqn"] for row in classes if row["style"] == style} for style in dict.fromkeys(row["style"] for row in classes)}
        whole = [style for style, those in styles.items() if len(those) > 1 and those <= asked]
        said.append(_any_of([*whole, *(row["name"] for row in classes if row["fqn"] in asked and row["style"] not in whole)]) or "a discipline that no longer exists")
    for one in node.get("cndConditions") or []:
        kind, holds = str(one.get("cndConditionType")).removeprefix("cndConditionType_"), None
        keys = lambda field: {str(row["key"]).rsplit(".", 1)[-1] for row in one.get(field) or [] if row.get("value")}
        if kind == "IsDiscipline":
            holds = one.get("cndDisciplineId") == discipline if mine else None
        elif kind in ("HasTalent", "HasAbility"):
            fqn = str(one.get("cndTalentId") or one.get("cndAbilityId"))
            row = rows.get(fqn)
            if row and row.get("status") == "choice":
                said.append(f"if you picked {name(fqn)} (level {row['level']})")
            elif row and row.get("status") == "gear":
                said.append(f"with {row.get('item') or name(fqn)}")
            else:
                holds = bool(row) if mine else None
                said.append(f"if you have {name(fqn)}")
        elif kind == "OfClass":
            styles, origins = keys("cndOfClassAdvClasses"), {_ORIGINS.get(key, key) for key in keys("cndOfClassClasses") | keys("cndOfClassCombatClasses")}
            meant = [row for row in classes if row["fqn"].split(".")[1] in styles or row["origin"] in origins]
            holds = (mine in meant) if mine and meant else None
            said.append(_any_of([row["style"] for row in meant]) or f"a class the page does not know ({_any_of(sorted(styles | origins))})")
        elif kind == "WithEffect":
            said.append("while you have " + _any_of([name(str(row["key"])) for row in one.get("cndWithEffectEffects") or []]))
        elif kind == "IsPhaseType":
            said.append(f"in {_PHASES.get(str(one.get('cndPhaseType')), str(one.get('cndPhaseType')))}")
        elif kind == "NestedConditional" and deep < 5:
            holds, inner = text_condition(read(str(one.get("cndNestedConditionalId"))), classes, discipline, rows, read, name, deep + 1)
            said.append(inner)
        elif kind == "OfFaction":
            said.append(_FACTIONS.get(str(one.get("cndOfFactionFaction")), "in a certain faction"))
        # What is left, like the value of a game variable, stays unknown and unnamed.
        answers.append(holds if holds is None or not one.get("cndNegate") else not holds)
    stop = str(node.get("cndLogic")).endswith("_Or")
    said = list(dict.fromkeys(said))
    if stop and len(said) > 1 and all(text.startswith("in ") for text in said):
        said = ["in " + _any_of([text[3:] for text in said])]
    answer = stop if stop in answers else None if None in answers or not answers else not stop
    return answer, (" or " if stop else " and ").join(said)


def on_enemy(effect: dict[str, Any], payload: dict[str, Any]) -> bool:
    """Whether the effect sits on an enemy: a negative one, or a neutral one of an ability aimed at an enemy."""
    slot = effect.get("slot_type")
    return slot == "conSlotEffectNegative" or (
        slot == "conSlotEffectOther" and payload.get("type") == "active" and payload.get("target_rule") == "attackable")


def _named(action: dict[str, Any]) -> list[str]:
    spec = (action.get("ints") or {}).get("ability_spec")
    return [str(n) for n in (*(action.get("tags") or []), spec) if n and str(n) != "0"]


def _amount(action: dict[str, Any], percent: bool, path: str = "") -> str:
    """The first amount an action stores, percent of something before a flat one; a range shows both ends."""
    values = {**action, **(action.get("floats") or {})}
    if values.get("amount_percent"):
        return amount_text(values["amount_percent"], True)
    low, high = values.get("amount_min") or 0, values.get("amount_max") or 0
    if low and high and low != high:
        return f"{amount_text(low, percent, path)} to {amount_text(high, percent, path)}"
    value = values.get("amount") or low or high or values.get("min")
    return amount_text(value, percent, path) if value else ""


_SIMPLE = {
    "remove_effect": "ends this effect", "stun": "stuns", "invoke_projectile": "fires a projectile",
    "custom": "runs a game script the data does not describe", "mark_as_neutralized": "marks as neutralized",
    "ballistic_impulse": "pushes", "ballistic_to_caster": "pulls to the caster", "execute_ability": "uses",
    "ability_cancel": "cancels the cast", "absorb_damage": "absorbs damage", "reset_timer": "restarts the timer",
    "teleport_to_target": "jumps to the target", "become_stealthed": "enters stealth", "dispel": "removes",
    "grant_immunity": "makes immune to", "reflect_damage": "reflects damage", "redirect_damage": "redirects damage",
    "revive": "revives", "heal": "heals", "call_effect": "applies", "dive_to_point": "leaps",
    "swap_caster_position_with_target": "swaps places with the target", "ability_deactivate": "switches off",
}


def _phrase(action: dict[str, Any], hit: dict[str, Any] | None) -> tuple[str, str]:
    """(amount, words) for an action that is not a stat change."""
    kind, values = action["action_type"], {**action, **(action.get("floats") or {})}
    if hit and not hit["heal"]:
        words = [hit["channel"], "weapon damage" if hit["weapon"] else "damage"]
        note = hit["type"] or (action.get("hand") == "off" and "off hand")
        return "", " ".join(w for w in ["deals", *words] if w) + (f" ({note})" if note else "")
    if kind == "heal" and values.get("amount_percent"):
        share = f"{values['amount_percent'] * 100:.3g}% of maximum health"
        return "", f"heals, and {share} more" if values.get("healing_power_coefficient") or values.get("standard_health_percent_max") else f"heals for {share}"
    if kind in _SIMPLE:
        return "", _SIMPLE[kind]
    if kind in ("modify_stack_charge", "modify_ability_stack_charge"):
        low, share = values.get("amount_min") or 0, values.get("amount_percent") or 0
        count = f"{abs(share):.4g} x 100%" if share and abs(share) != 1 else "all" if share else f"{abs(low):g}"
        words = f"{count} charge{'' if abs(low) == 1 and not share else 's'}"
        own = kind == "modify_stack_charge"
        return "", ("uses " if own else "takes ") + words if (share or low) < 0 else ("adds " if own else "gives ") + words
    percent = bool((action.get("bools") or {}).get("is_percentage"))
    if kind in ("modify_cooldown", "modify_recharge_time"):
        what = "cooldown" if kind == "modify_cooldown" else "recharge time"
        if percent and values.get("amount") == -1:
            return "", f"resets the {what} of"
        return _amount(action, percent, "x.time"), what
    if kind in ("energy_recovery", "restore_action_points", "spend_energy", "spend_force", "regen_health", "regen_force",
                "regen_energy", "spend_health"):
        share = values.get("percent") or values.get("amount_percent") or values.get("amount_percent_of_max")
        current = values.get("amount_percent_of_current")
        flat = values.get("amount") or values.get("amount_min") or values.get("min") or 0
        what = {"restore_action_points": "action point" + ("" if abs(flat) == 1 else "s"), "energy_recovery": "energy"}.get(kind, kind.split("_")[1])
        much = f"{share * 100:g}% of maximum" if share else f"{current * 100:.4g}% of current" if current else f"{abs(flat):g}"
        return "", f"{'costs' if kind.startswith('spend') or flat < 0 else 'restores'} {much} {what}"
    seconds = action.get("duration")
    if kind in ("taunt", "ability_interrupt", "global_cooldown", "cooldown"):
        words = {"taunt": "taunts", "ability_interrupt": "interrupts", "global_cooldown": "global cooldown",
                 "cooldown": "goes on cooldown"}[kind]
        return "", words + (f" for {seconds:g}s" if seconds else "")
    if kind == "modify_active_duration":
        return "", f"{seconds or 0:+g}s remaining time"
    return _amount(action, percent), kind.replace("_", " ")


def changes(payload: dict[str, Any], stats: dict[str, Stat]) -> list[dict[str, Any]]:
    """Everything an ability / talent does, one row per action (`place` = effect.branch.action) or talent stat."""
    rows = []

    def stat_row(place: str, name: str, amount, named: list[str], enemy: bool, per_stack: bool = False) -> None:
        stat = stats.get(name) or Stat(name, False)
        rows.append({"place": place, "kind": "stat", "stat": stat.path, "label": stat_label(stat.path) if stat.path != name else name,
                     "amount": amount(stat), "named": named, "enemy": enemy, "scope": stat_scope(stat.path)})
        if per_stack:
            rows[-1]["label"] += " per stack"

    for i, change in enumerate(payload.get("stat_changes") or []):
        value, via = change.get("value"), (change.get("impact") or {}).get("fqn")
        percent = change.get("enum_type") in _PERCENT_TYPES
        stat_row(f"stat.{i}", change.get("name") or "",
                 lambda stat: "" if value is None else amount_text(value, percent or stat.percent, stat.path),
                 [via] if via else [], False)
    for effect in payload.get("effects") or []:
        enemy, stacks = on_enemy(effect, payload), effect.get("stack_charge") or {}
        per_stack = bool(stacks.get("scales_with_stack_charge")) and (stacks.get("max") or 0) > 1
        for b, branch in enumerate(effect["branches"]):
            for a, action in enumerate(branch.get("actions") or []):
                place, kind, ints = f"{effect['number']}.{b}.{a}", action["action_type"], action.get("ints") or {}
                raw = action.get("stat", ints.get("stat"))
                if raw is not None:
                    percent = ints.get("stat_mod_type") in _PERCENT_TYPES
                    stat_row(place, decode_stat_name(raw),
                             lambda stat: _amount(action, percent or stat.percent, stat.path), _named(action), enemy, per_stack)
                    continue
                hit = kind in ("damage", "heal") and hits({"effects": [{**effect, "branches": [{"actions": [action]}]}]})[0]
                amount, label = _phrase(action, hit or None)
                rows.append({"place": place, "kind": kind, "stat": None, "label": label, "amount": amount,
                             "named": _named(action), "enemy": enemy, "scope": None})
    return rows


def reach(row: dict[str, Any], target: dict[str, Any], target_hits: list[dict[str, Any]]) -> str | None:
    """Whether a change reaches an ability: None when not, "" for all of it, otherwise the part it reaches.

    A change that names abilities or tags reaches those. One that names nothing reaches the hits its stat is about:
    your own for "dealt" stats on you, and yours again for "taken" stats on an enemy.
    """
    scope, named = row["scope"], set(row["named"])
    if named:
        whole = target["fqn"] in named or bool(named & set(target.get("tags") or []))
        tagged = [e for e in target.get("effects") or [] if named & set(e.get("tags") or [])]
        if not whole and not tagged:
            return None
        pool = target_hits if whole else [h for h in target_hits if h["tags"] & named]
    elif scope is None or (scope.side == "taken") != row["enemy"]:
        return None
    else:
        whole, tagged, pool = True, [], target_hits
    if scope is None:
        chosen = []
    else:
        chosen = [h for h in pool if h["heal"] == (scope.side == "healing")
                  and (scope.kind is None or scope.kind in (h["channel"], h["type"]))]
    if not chosen:
        if not named or (scope and scope.side != "healing" and scope.kind and pool and not any(h["heal"] for h in pool)):
            return None  # nothing it is about: a Force critical chance on a melee attack
        return "" if whole else ", ".join(sorted({_effect_name(e.get("name"), e["number"]) for e in tagged}))
    same = [h for h in target_hits if h["heal"] == chosen[0]["heal"]]
    if len(chosen) == len(same):
        return ""
    if len(chosen) < len(pool) and scope.kind:
        return f"{scope.kind} hits only"
    return ", ".join(sorted({_effect_name(h["name"], h["effect"]) for h in chosen}))


def _effect_name(name: str | None, number: int) -> str:
    return re.sub(r"_\d+$", "", name) if name else f"effect {number}"


def scope_text(row: dict[str, Any]) -> str:
    """What a change that names no ability is about, in words."""
    scope = row["scope"]
    if row["named"] or row["stat"] is None:
        return ""
    if scope is None or (scope.side == "taken") != row["enemy"]:
        return "the enemy" if row["enemy"] else "you"
    if scope.side == "healing":
        return "every heal"
    return f"every {scope.kind + ' ' if scope.kind else ''}attack" + (" against that enemy" if row["enemy"] else "")


class Known(NamedTuple):
    """What is fixed for a discipline: `always` it has, `own` it lists (some only as a choice), `elsewhere` any lists or none can have.
    `foreign`: tags that only effects of other disciplines carry."""

    discipline: str = ""
    always: frozenset[str] = frozenset()
    own: frozenset[str] = frozenset()
    elsewhere: frozenset[str] = frozenset()
    foreign: frozenset[str] = frozenset()


def settle(logic: Any, conditions: dict[str, dict[str, Any]], known: Known) -> Any:
    """A condition with everything the discipline decides taken out: True, False, or what is left to check.

    Only three kinds are decided: which discipline the caster is, whether they have an ability it always has or only
    other disciplines load, and whether someone has an effect from the caster that only other disciplines apply. What is left is `{"condition": item}` or `{"op": "and" / "or", "parts": [...]}`.
    """
    if not isinstance(logic, dict):
        return True
    if "condition" in logic:
        item = conditions.get(logic["condition"]) or {}
        negated, found = bool(item.get("negated")), None
        if item.get("type") == "has_effect":
            tags = item.get("tags") or []
            if item.get("from_actor") == "caster" and tags and known.foreign.issuperset(tags) and not item.get("ability_spec") and (item.get("count") or 0) > 0:
                found = False
        elif item.get("actor") == "caster":
            if known.discipline and item.get("type") == "is_discipline" and item.get("disciplines"):
                found = known.discipline in item["disciplines"]
            elif item.get("type") == "has_ability" and item.get("comparison") in ("gte", "gt", "eq"):
                spec, rank = item.get("ability_spec"), (item.get("ints") or {}).get("rank") or 0
                if spec in known.always and rank <= (0 if item["comparison"] == "gt" else 1):
                    found = True
                elif spec in known.elsewhere and spec not in known.own:
                    found = False
        return {"condition": item} if found is None else found != negated
    op = logic.get("op")
    parts = [settle(part, conditions, known) for part in logic.get("operands") or []]
    if op not in ("and", "or") or not parts:
        return {"op": op, "parts": [part for part in parts if not isinstance(part, bool)]}
    end = op == "or"  # the value that settles the whole
    if any(part is end for part in parts):
        return end
    left = [part for part in parts if not isinstance(part, bool)]
    return left[0] if len(left) == 1 else {"op": op, "parts": left} if left else not end


def asks_whether_you_have(value: Any, fqn: str) -> bool:
    """Whether a condition in here asks if the caster has this ability or talent."""
    if isinstance(value, dict):
        return (value.get("type") == "has_ability" and value.get("actor") == "caster" and value.get("ability_spec") == fqn
                or any(asks_whether_you_have(item, fqn) for item in value.values()))
    return isinstance(value, list) and any(asks_whether_you_have(item, fqn) for item in value)


def asked_abilities(value: Any) -> set[str]:
    """Every ability, talent or passive that a condition in here asks for, or for its effect."""
    if isinstance(value, dict):
        own = {value["ability_spec"]} if value.get("type") in ("has_ability", "has_effect") and isinstance(value.get("ability_spec"), str) else set()
        return own.union(*(asked_abilities(item) for item in value.values()))
    return set().union(*(asked_abilities(item) for item in value)) if isinstance(value, list) else set()


def always_on(payload: dict[str, Any]) -> bool:
    """A passive whose effects have no length and don't stack: having it and having its effect is the same."""
    effects = payload.get("effects") or []
    return payload.get("type") == "passive" and bool(effects) and not any(
        e.get("duration") or ((e.get("stack_charge") or {}).get("max") or 1) > 1 for e in effects)


_AIMED_AT = {"self": "you", "attackable": "enemy", "friendly": "target", "friendly_dead": "target", "any": "target"}
_YOU_HIT = frozenset({"on_damage_dealt", "on_pre_damage_dealt"})


def _moved(branch: dict[str, Any], holder: str) -> str:
    """Whom "target" means in a branch of an effect that `holder` has: as in `effect_holders`, or "other" when not told."""
    kinds = {one.get("type") for one in branch.get("target_overrides") or []}
    if not kinds:
        return holder
    if kinds == {"caster"}:
        return "you"
    if kinds == {"trigger_target"}:
        triggers = {trigger["trigger"] for trigger in branch.get("triggers") or []}
        return "enemy" if triggers and triggers <= _YOU_HIT else "target" if triggers == {"on_healing_dealt"} else "other"
    return "any"


def effect_holders(payload: dict[str, Any]) -> dict[int, str]:
    """Who has each effect, followed from where it starts:

    "you", "enemy", "target" (a friend, or whoever the ability is used on), "any" (an area, a group, several ways), or
    "unsure": a buff started at the enemy you hit. Most of those are yours (Power Burst), but some wait on the enemy for its
    death (Winnow), and the files don't tell them apart. A debuff is on the enemy, except when it is the passive's own.
    """
    effects = {effect["number"]: effect for effect in payload.get("effects") or []}
    active = payload.get("type") == "active"
    found: dict[int, set[str]] = {number: set() for number in effects}
    seen: set[tuple[int, str]] = set()
    todo = [(number, _AIMED_AT.get(payload.get("target_rule"), "other") if active else "you", active) for number, effect in effects.items() if effect.get("entry")]
    while todo:
        number, holder, by_label = todo.pop()
        if number not in effects:
            continue
        slot = effects[number].get("slot_type")
        if by_label and slot == "conSlotEffectNegative":
            holder = "enemy"
        if (number, holder) in seen:
            continue
        seen.add((number, holder))
        found[number].add("unsure" if slot == "conSlotEffectPositive" and holder in ("enemy", "other") else "any" if holder == "other" else holder)
        for branch in effects[number]["branches"]:
            here = _moved(branch, holder)
            todo += [(action["effect"], "you" if action.get("to_actor") == "caster" else here, True)
                     for action in branch.get("actions") or [] if action["action_type"] == "call_effect"]
    return {number: next(iter(ways)) if len(ways) == 1 else "unsure" if ways == {"you", "unsure"} else "any" for number, ways in found.items()}


def buff_as_ability(payload: dict[str, Any], fqn: str) -> dict[str, Any]:
    """For a passive that is always on: asking for its effect becomes asking whether the caster has it."""
    holders = effect_holders(payload)
    effects = [{**_buff_as_ability(effect, fqn, holders[effect["number"]] == "you"),
                "branches": [_buff_as_ability(branch, fqn, _moved(branch, holders[effect["number"]]) == "you") for branch in effect["branches"]]}
               for effect in payload.get("effects") or []]
    return {**_buff_as_ability(payload, fqn, False), **({"effects": effects} if effects else {})}


def _buff_as_ability(value: Any, fqn: str, yourself: bool) -> Any:
    if isinstance(value, dict):
        if (value.get("type") == "has_effect" and value.get("actor") in (("caster", "target") if yourself else ("caster",))
                and value.get("ability_spec") == fqn and (value.get("count") or 1) <= 1):
            return {"id": value.get("id"), "type": "has_ability", "negated": value.get("negated"), "actor": "caster",
                    "comparison": "gte", "ability_spec": fqn, "ints": {"rank": 1}}
        return {key: _buff_as_ability(item, fqn, yourself) for key, item in value.items()}
    return [_buff_as_ability(item, fqn, yourself) for item in value] if isinstance(value, list) else value


def with_and_without(known: Known, fqn: str) -> tuple[Known, Known]:
    """What is fixed once you certainly have an ability or talent, and once you certainly don't."""
    return (known._replace(always=known.always | {fqn}, own=known.own | {fqn}),
            known._replace(always=known.always - {fqn}, own=known.own - {fqn}, elsewhere=known.elsewhere | {fqn}))


def switched_places(payload: dict[str, Any], known: Known, fqn: str) -> dict[str, list[str]] | None:
    """What `fqn` changes in another ability: places that only run with it (`gained`), only without it (`lost`), and
    effects and branches that run either way but under other conditions (`changed`). None when nothing differs."""
    having, lacking = with_and_without(known, fqn)
    (_, never, when), (_, never_without, when_without) = for_discipline(payload, having, False), for_discipline(payload, lacking, False)

    def runs(places: list[str], other: list[str]) -> list[str]:  # in an effect that can happen at all
        return sorted(place for place in set(places) - set(other) if place.split(".")[0] not in other)

    gained, lost = runs(never_without, never), runs(never, never_without)
    changed = sorted(place for place in when.keys() | when_without.keys()
                     if place not in never and place not in never_without and place.split(".")[0] not in (*never, *never_without)
                     and when.get(place) != when_without.get(place))
    return {"gained": gained, "lost": lost, "changed": changed} if gained or lost or changed else None


def missing_targets(payload: dict[str, Any], never: list[str], found: dict[str, Any]) -> dict[str, list[str]]:
    """Effects whose every action names abilities or tags and reaches none of the class: by number, those names."""
    result = {}
    for effect in payload.get("effects") or []:
        number = str(effect["number"])
        rows = [found.get(f"{number}.{b}.{a}") for b, branch in enumerate(effect["branches"]) if f"{number}.{b}" not in never
                for a, _ in enumerate(branch.get("actions") or [])]
        if number not in never and rows and all(row and row["named"] and not row["targets"] for row in rows):
            result[number] = list(dict.fromkeys(name for row in rows for name in row["named"]))
    return result


def checks_effect(value: Any, fqn: str, tags: set[str]) -> bool:
    """Whether something in here checks for, or reacts to, an effect with one of these tags or any effect of this ability."""
    if isinstance(value, dict):
        if value.get("type") == "has_effect" or str(value.get("trigger", "")).startswith("on_effect"):
            if tags & set(value.get("tags") or []) or fqn in (value.get("ability_spec"), (value.get("ints") or {}).get("ability_spec")):
                return True
        return any(checks_effect(item, fqn, tags) for item in value.values())
    return isinstance(value, list) and any(checks_effect(item, fqn, tags) for item in value)


def settled(item: dict[str, Any], known: Known) -> Any:
    found = item.get("conditions") or {}
    return settle(found.get("logic"), {c.get("id"): c for c in found.get("list") or []}, known) if found else True


def _same_event(one: dict[str, Any], other: dict[str, Any]) -> bool:
    """Whether one event can set off both triggers: not two different abilities, nor two different ticks."""
    if one["trigger"] != other["trigger"]:
        return False
    specs = [(t.get("ints") or {}).get("ability_spec") or "0" for t in (one, other)]
    ticks = [t.get("tick_number") or 0 for t in (one, other)]
    return all("0" in map(str, pair) or pair[0] == pair[1] for pair in (specs, ticks))


def _always_with(one: dict[str, Any], other: dict[str, Any]) -> bool:
    """Whether trigger `one` goes off every time `other` does: no chance, no limit, no filter `other` lacks."""
    chance = (one.get("floats") or {}).get("proc_chance_percent")
    if one["trigger"] != other["trigger"] or one.get("intervals") or (chance is not None and chance < 100):
        return False
    return all(key in ("trigger", "delay", "floats") or not value or value == other.get(key) for key, value in one.items())


def _all_of(left: Any) -> list[dict[str, Any]]:
    """What is left to check, as a flat list that all has to hold (without "otherwise")."""
    if not isinstance(left, dict) or "otherwise" in left:
        return []
    return [one for part in left["parts"] for one in _all_of(part)] if left.get("op") == "and" else [left]


def _same_checks(parts: list[dict[str, Any]]) -> set[str]:
    def bare(item: Any) -> Any:
        if isinstance(item, dict):
            return {key: bare(value) for key, value in item.items() if key != "id"}
        return [bare(value) for value in item] if isinstance(item, list) else item

    return {json.dumps(bare(part), sort_keys=True) for part in parts}


def _gates(left: Any) -> list[str]:
    """The branches an "otherwise" names, or none."""
    if not isinstance(left, dict):
        return []
    return left.get("otherwise") or next((part["otherwise"] for part in left.get("parts") or [] if "otherwise" in part), [])


def for_discipline(payload: dict[str, Any], known: Known, dead_ends: bool = True) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
    """The payload without what never runs for a discipline, the places left out ("effect" or "effect.branch"), and
    what is left to check at the others. Numbering is kept. `dead_ends`: also leave out what only leads to such places."""
    effects = payload.get("effects") or []
    when: dict[str, Any] = {}
    for effect in effects:
        when[str(effect["number"])] = settled(effect, known)
        place = {branch.get("index"): f"{effect['number']}.{b}" for b, branch in enumerate(effect["branches"])}
        triggers = {place[branch.get("index")]: branch.get("triggers") or [] for branch in effect["branches"]}
        for b, branch in enumerate(effect["branches"]):
            here = f"{effect['number']}.{b}"
            when[here] = settled(branch, known)
            # "Otherwise": only if none of the named branches ran on the same event. The extractor names the whole
            # if / else if / else chain (Obliterate), but only the last block member before an else (Creeping Terror).
            # A named branch with another kind of trigger counts as run when its conditions hold, as in the simulator.
            before, sure = [], False
            for other in (place.get(i) for i in branch.get("run_if_none_ran") or []):
                if when.get(other, False) is False:
                    continue
                shared = {t["trigger"] for t in triggers[here]} & {t["trigger"] for t in triggers[other]}
                if shared and not any(_same_event(a, b) for a in triggers[other] for b in triggers[here]):
                    continue
                before.append(other)
                # Checks nothing this branch does not check too: whenever this one could run, `other` or one before it did.
                implied = _same_checks(_all_of(when[other])) <= _same_checks(_all_of(when[here]))
                sure |= implied and (not shared or set(_gates(when[other])) <= set(before) and all(any(_always_with(a, b) for a in triggers[other]) for b in triggers[here]))
            if sure:
                when[here] = False
            elif before and when[here] is not False:
                rest = _all_of(when[here])
                when[here] = {"op": "and", "parts": [{"otherwise": before}, *rest]} if rest else {"otherwise": before}
    dead = {place for place, value in when.items() if value is False}
    callers: dict[int, set[tuple[str, str]]] = {}
    for effect in effects:
        for b, branch in enumerate(effect["branches"]):
            for action in branch.get("actions") or []:
                if action["action_type"] == "call_effect" and action["effect"] != effect["number"]:
                    callers.setdefault(action["effect"], set()).add((str(effect["number"]), f"{effect['number']}.{b}"))
    asked = {place for value in when.values() for place in _gates(value)}
    # Effects that are over at once: without a branch that runs, they do nothing.
    instant = [e for e in effects if not e.get("entry") and e["branches"] and not e.get("duration") and not e.get("tick_interval")
               and not any(i.get("initializer_type") == "eff_initializer__set_passive" for i in e.get("initializers") or [])]
    while True:
        # An effect only reached from places that never run does not run either.
        more = {str(e["number"]) for e in effects if not e.get("entry") and callers.get(e["number"])
                and all(number in dead or place in dead for number, place in callers[e["number"]])} - dead
        if dead_ends:
            more |= {str(e["number"]) for e in instant if all(f"{e['number']}.{b}" in dead for b in range(len(e["branches"])))} - dead
            # Nor does a branch do anything if all it does is apply such effects. Kept when an "otherwise" depends on it.
            more |= {here for e in effects for b, branch in enumerate(e["branches"]) if (here := f"{e['number']}.{b}") not in asked | dead
                     and branch.get("actions") and all(a["action_type"] == "call_effect" and str(a["effect"]) in dead for a in branch["actions"])}
        if not more:
            break
        dead |= more
    when = {place: value for place, value in when.items() if not isinstance(value, bool) and place not in dead}
    if not dead:
        return payload, [], when
    kept = []
    for effect in effects:
        gone = str(effect["number"]) in dead
        kept.append({**effect, "tags": [] if gone else effect.get("tags"), "conditions": None if gone else effect.get("conditions"),
                     "branches": [{"actions": []} if gone or f"{effect['number']}.{b}" in dead else branch
                                  for b, branch in enumerate(effect["branches"])]})
    return {**payload, "effects": kept}, sorted(dead), when


def _loadout(part: dict[str, Any]) -> tuple[bool, tuple[str, ...]] | None:
    """A check for something a character has or not (talent, ability, gear bonus): (has it, any of these), else None."""
    if part.get("op") == "or":
        found = [_loadout(one) for one in part["parts"]]
        if found and all(one and one[0] for one in found):
            return True, tuple(dict.fromkeys(fqn for one in found for fqn in one[1]))
        return None
    item = part.get("condition") or {}
    spec = str(item.get("ability_spec") or "")
    has = item.get("type") == "has_ability" and item.get("comparison") in ("gte", "gt", "eq")
    if spec.startswith(("abl.", "tal.")) and (has or (item.get("type") == "has_effect" and spec.startswith("abl.itm."))):
        return not item.get("negated"), (spec,)
    return None


def requirements(payload: dict[str, Any], when: dict[str, Any]) -> dict[str, list[tuple[bool, tuple[str, ...]]]]:
    """Place ("effect" or "effect.branch") -> the talents, abilities and gear every way of reaching it needs."""
    effects = {effect["number"]: effect for effect in payload.get("effects") or []}
    callers: dict[int, set[tuple[int, str]]] = {}
    for number, effect in effects.items():
        for b, branch in enumerate(effect["branches"]):
            for action in branch.get("actions") or []:
                if action["action_type"] == "call_effect" and action["effect"] != number:
                    callers.setdefault(action["effect"], set()).add((number, f"{number}.{b}"))

    def own(place: str) -> set[tuple[bool, tuple[str, ...]]]:
        return {found for part in _all_of(when.get(place)) if (found := _loadout(part))}

    needs: dict[int, set[tuple[bool, tuple[str, ...]]] | None] = {n: own(str(n)) if e.get("entry") else None for n, e in effects.items()}
    changed = True
    while changed:  # an effect needs what all its callers need; None = not reached yet
        changed = False
        for number, effect in effects.items():
            ways = [needs[n] | own(place) for n, place in callers.get(number, ()) if needs[n] is not None]
            if effect.get("entry") or not ways:
                continue
            new = set.intersection(*ways) | own(str(number))
            if new != needs[number]:
                needs[number], changed = new, True
    return {place: sorted(found) for number, effect in effects.items() for place, found in (
        (str(number), needs[number] or set()),
        *((f"{number}.{b}", (needs[number] or set()) | own(f"{number}.{b}")) for b in range(len(effect["branches"])))) if found}


_AT_ONCE = {"on_apply", "on_refresh"}


def _blocks(check: dict[str, Any], effect: dict[str, Any]) -> list[str]:
    """The tags by which a "does not have this effect" check means `effect`."""
    item = check.get("condition") or {}
    if item.get("type") != "has_effect" or not item.get("negated") or (item.get("count") or 0) > 1:
        return []
    return sorted(set(item.get("tags") or []) & set(effect.get("tags") or []))


def cooldowns(payload: dict[str, Any], when: dict[str, Any], acts: set[int]) -> tuple[dict[int, dict[str, Any]], dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """Cooldowns the game stores as an effect: it has a duration, does nothing, and its own ability checks that it is gone.

    `payload` is the whole node, `when` what is left to check for the discipline, `acts` the effects whose raw node has
    an action (the readable decode leaves some out, such as slows). Returns the cooldown effects by number, the places
    they limit ("at most once every X"), and `when` without those checks. A place is limited when the cooldown starts at
    the same moment under no further checks; elsewhere the check stays, as `{"cooldown": ...}`.
    """
    effects = {effect["number"]: effect for effect in payload.get("effects") or []}
    parts = {place: _all_of(left) for place, left in when.items() if place != "use"}
    found: dict[int, dict[str, Any]] = {}
    for number, effect in effects.items():
        if not (effect.get("duration") or 0) > 0 or number in acts or any(b.get("actions") for b in effect["branches"]):
            continue
        tags = sorted({tag for checks in parts.values() for part in checks for tag in _blocks(part, effect)})
        if tags:
            found[number] = {"effect": number, "name": effect.get("name"), "seconds": effect["duration"], "tags": tags,
                             "hidden": bool(effect.get("is_hidden")), "alacrity": effect.get("effIgnoreAlacrity") is False}
    if not found:
        return {}, {}, when

    def checks_at(place: str) -> frozenset[str]:
        left = when.get(place)
        gates = _gates(left)
        return frozenset(_same_checks(parts.get(place, []))) | ({"otherwise " + ",".join(gates)} if gates else frozenset())

    def moment(number: int, held: frozenset[str], path: tuple[int, ...]):
        """Everything reached at once from starting an effect: (place, all checks on the way)."""
        if number not in effects or number in path:
            return
        held = held | checks_at(str(number))
        yield str(number), held
        for b, branch in enumerate(effects[number]["branches"]):
            if {t["trigger"] for t in branch.get("triggers") or []} <= _AT_ONCE:
                yield from inside(number, b, held, path)

    def inside(number: int, b: int, held: frozenset[str], path: tuple[int, ...]):
        held = held | checks_at(f"{number}.{b}")
        yield f"{number}.{b}", held
        for action in effects[number]["branches"][b].get("actions") or []:
            if action["action_type"] == "call_effect":
                yield from moment(action["effect"], held, (*path, number))

    moments = [list(moment(number, frozenset(), ())) for number, effect in effects.items() if effect.get("entry")]
    for number, effect in effects.items():
        together: dict[str, list[tuple[str, frozenset[str]]]] = {}
        for b, branch in enumerate(effect["branches"]):
            triggers = branch.get("triggers") or []
            if {t["trigger"] for t in triggers} <= _AT_ONCE:
                continue
            rolls = any(((t.get("floats") or {}).get("proc_chance_percent") or 100) < 100 for t in triggers)
            key = json.dumps([triggers, b if rolls else None], sort_keys=True)  # each branch rolls its own chance
            together.setdefault(key, []).extend(inside(number, b, frozenset(), ()))
        moments.extend(together.values())

    limits: dict[str, list[dict[str, Any]]] = {}
    at_moments: dict[str, set[int]] = {}
    left_when = dict(when)
    for place, checks in parts.items():
        kept, changed = [], False
        for part in checks:
            blocking = [number for number, effect in effects.items() if number in found and _blocks(part, effect)]
            if not blocking:
                kept.append(part)
                continue
            changed = True
            number = blocking[0]
            row = {**found[number], "actor": part["condition"].get("actor")}
            seen = [(reached, held) for reached in moments for at, held in reached if at == place]
            at_moments[place] = {m for m, reached in enumerate(moments) if any(at == place for at, _ in reached)}
            if seen and all(any(at == str(number) and also <= held for at, also in reached) for reached, held in seen):
                limits.setdefault(place, []).append(row)
            else:
                kept.append({"cooldown": row})
        if changed:
            gates = _gates(when[place])
            rest = [{"otherwise": gates}, *kept] if gates else kept
            if rest:
                left_when[place] = rest[0] if len(rest) == 1 else {"op": "and", "parts": rest}
            else:
                del left_when[place]
    # One cooldown behind triggers that go off at different times (Raze): each of them also blocks the others.
    for place, rows in limits.items():
        for row in rows:
            row["common"] = any(at_moments[place].isdisjoint(at_moments[other]) for other, more in limits.items()
                                if any(one["effect"] == row["effect"] for one in more))
    return found, limits, left_when


def _damage_parts(action: dict[str, Any]) -> dict[str, float]:
    """The stored parts a hit's damage is added up from; a weapon hit also takes a share of the weapon's damage."""
    parts = {"coefficient": action.get("coeff") or 0, "standard health": action.get("shp_min") or 0}
    if action.get("shp_max") != action.get("shp_min"):
        parts["standard health (highest)"] = action.get("shp_max") or 0
    if "hand" in action:
        parts["weapon damage"] = 1 + (action.get("amp") or 0)
    return parts


def variants(payload: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Damage that comes in weaker and stronger versions: place -> `text` ("15% stronger") and `note` (the numbers).

    Versions are hits of the same kind in effects of the same name that run at the same moment, against the one with
    the lowest coefficient. The percentage is only given when every stored part grows by the same share.
    """
    groups: dict[tuple, list[tuple[str, dict[str, Any]]]] = {}
    for effect in payload.get("effects") or []:
        for b, branch in enumerate(effect["branches"]):
            triggers = {t["trigger"] for t in branch.get("triggers") or []}
            moment = "at once" if triggers <= {"on_apply", "on_refresh"} else (effect["number"], *sorted(triggers))
            for a, action in enumerate(branch.get("actions") or []):
                if action["action_type"] == "damage" and action.get("coeff"):
                    key = (_effect_name(effect.get("name"), 0), moment, action.get("hand"), str(action.get("slots")),
                           action.get("spell_type"), action.get("damage_type"))
                    groups.setdefault(key, []).append((f"{effect['number']}.{b}.{a}", action))
    result = {}
    for rows in groups.values():
        base = min((action for _place, action in rows), key=lambda action: action["coeff"])
        for place, action in rows:
            low, high = _damage_parts(base), _damage_parts(action)
            pairs = [(low.get(name, 0), high.get(name, 0)) for name in {**low, **high}]
            if all(abs(a - b) < 1e-6 for a, b in pairs):
                continue
            shares = [b / a if a else 0 for a, b in pairs if abs(a) > 1e-6 or abs(b) > 1e-6]
            if max(shares) - min(shares) < 0.005:
                text = f"{round((shares[0] - 1) * 100, 1):g}% stronger"
            else:
                text = "stronger version" if all(b > a - 1e-6 for a, b in pairs) else "different version"

            def shown(name: str, value: float) -> str:
                return f"{value * 100:.4g}%" if name == "weapon damage" else f"{value:.4g}"

            result[place] = {"text": text, "note": "; ".join(
                f"{name} {shown(name, high.get(name, 0))} instead of {shown(name, low.get(name, 0))}" for name in {**low, **high}
                if low.get(name) or high.get(name))}
    return result


def tag_names(payloads: list[tuple[str, dict[str, Any]]]) -> dict[str, dict[str, str]]:
    """Tag -> what carries it, as display name -> ability FQN: the one effect of one ability, or the abilities."""
    effects: dict[str, dict[str, str]] = {}
    abilities: dict[str, dict[str, str]] = {}
    for name, payload in payloads:
        for tag in payload.get("tags") or []:
            abilities.setdefault(tag, {}).setdefault(name, payload["fqn"])
        for effect in payload.get("effects") or []:
            shown = _effect_name(effect.get("name"), 0) if effect.get("name") else name
            for tag in effect.get("tags") or []:
                abilities.setdefault(tag, {}).setdefault(name, payload["fqn"])
                effects.setdefault(tag, {}).setdefault(shown, payload["fqn"])
    return {tag: dict(sorted((effects[tag] if len(names) == 1 and len(effects.get(tag, ())) == 1 else names).items()))
            for tag, names in abilities.items()}


def results(payload: dict[str, Any], others: list[tuple[dict[str, Any], list[dict[str, Any]]]],
            stats: dict[str, Stat]) -> dict[str, dict[str, Any]]:
    """Place -> what happens there and which of the class's abilities get it. `others` are (payload, its hits)."""
    result, stronger, holders = {}, variants(payload), effect_holders(payload)
    for row in changes(payload, stats):
        targets = []
        if row["named"] or row["scope"]:
            for other, other_hits in others:
                part = reach(row, other, other_hits)
                if part is not None:
                    targets.append({"fqn": other["fqn"], "part": part})
        scope, holder = scope_text(row), holders.get(int(row["place"].split(".")[0]) if row["place"][0].isdigit() else None, "you")
        if scope == "you" and holder not in ("you", "unsure"):
            scope = "everyone who gets this buff" if holder == "any" else "the target"
        kind = one_kind(row["stat"]) if row["stat"] else None
        if kind and scope and scope.startswith(f"every {kind[1]} attack"):  # the name of the stat says it
            scope = "the enemy" if scope.endswith("that enemy") else ""
        result[row["place"]] = {"text": f"{row['amount']} {row['label']}".strip(), "stat": row["stat"],
                                "scope": scope, "kind": row["kind"], "named": row["named"], "targets": targets,
                                "version": stronger.get(row["place"])}
        if kind:
            result[row["place"]]["kinds"] = {"stat": kind[0], "one": kind[1]}
        if row["scope"] and row["scope"].kind in DAMAGE_TYPES.values() and not row["named"]:
            result[row["place"]]["weapon_note"] = True  # weapon hits store no damage type, so they are not listed
    return result
