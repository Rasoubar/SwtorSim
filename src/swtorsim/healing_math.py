"""Healing math: bonus healing, heal size and absorb size. How each rule is known: docs/combat_math.md, section 9.

Called by events.py :: HealHit and effects.py :: ActiveEffect. It reads the player's stats and effects and changes
neither; the damage formulas are not involved.
"""

import random
from typing import Any, NamedTuple, Optional

from src.swtorsim.combat_curves import _curves, _level_row
from src.swtorsim.combat_math import _CRIT_CHANCE_DISPATCH, _CRIT_DAMAGE_DISPATCH
from src.swtorsim.modifiers import LIMIT_MAX

SPELL_TECH = 2
SPELL_FORCE = 3

MASTERY_TO_HEALING = 0.14
POWER_TO_HEALING = 0.17

# Every player receives 1% more healing, a companion does not. It adds to other bonuses (with Invigorated's 3%: 1.04) but
# not to reductions (with -20%: 0.808, not 0.81). [log]
PLAYER_HEALING_RECEIVED = 0.01

_HEALING_POWER_STATS = {
    SPELL_TECH: frozenset({"218", "stat_cbt_healing_power_tech"}),
    SPELL_FORCE: frozenset({"219", "stat_cbt_healing_power_force"}),
}
_HEALING_DONE_STATS = frozenset({"83", "STAT_cbt_healing_done_modifier_percentage"})
_HEALING_RECEIVED_STATS = frozenset({"44", "STAT_cbt_healing_received_modifier_percentage"})
_LEECH_FIXED_STATS = frozenset({"391", "STAT_abl_lifesteal_modifier_fixed"})
_LEECH_PERCENT_STATS = frozenset({"392", "STAT_abl_lifesteal_modifier_percentage"})
_LEECH_STATS = _LEECH_FIXED_STATS | _LEECH_PERCENT_STATS


class HealResult(NamedTuple):
    amount: int
    is_crit: bool


def standard_healing(level: int, env: Optional[str] = None) -> int:
    """The game's standard healing for a player of this level. Heals and absorbs use this table, not the damage one."""
    return int(_level_row(_curves(env)["cbtStandardHealing"]["player"], level, "player standard healing"))


def heal_kind(action: dict[str, Any]) -> str:
    """"heal" (sized by bonus healing) or "max_health" (a share of max health). A leech heal has no heal action."""
    return "heal" if (action.get("floats") or {}).get("standard_health_percent_max") else "max_health"


def spell_type_of(action: dict[str, Any]) -> int:
    """2 = Tech, 3 = Force; Force when the action does not say, as for damage."""
    return SPELL_TECH if (action.get("ints") or {}).get("spell_type") == SPELL_TECH else SPELL_FORCE


def _has_tag(entity, tag: str, applied_by=None) -> bool:
    for effect in getattr(entity, "effects", {}).values():
        if getattr(effect, "is_expired", False) or tag not in (getattr(effect, "tags", None) or ()):
            continue
        applier = getattr(effect, "caster_ref", None)
        if applied_by is None or applier is None or applier is applied_by:
            return True
    return False


def _condition_met(modifier, caster, target) -> bool:
    """The tag a conditional modifier asks for: actor 1 = caster, 3 = target, else either (as for damage)."""
    tag = modifier.conditional_tag
    if not tag:
        return True
    applied_by = caster if modifier.require_owner else None
    actors = {1: (caster,), 3: (target,)}.get(modifier.actor, (target, caster))
    return any(_has_tag(actor, tag, applied_by) for actor in actors)


def _active_modifiers(owner, caster, target, ability_fqn, tags, stats=None):
    """Modifiers of the owner's effects that apply to this heal, scaled by stacks. ``stats``: skips the effects that
    carry none of these stats, which is most of them (every hit asks for leech)."""
    for effect in getattr(owner, "effects", {}).values():
        get_modifiers = getattr(effect, "get_effective_modifiers", None)
        if get_modifiers is None or getattr(effect, "is_expired", False):
            continue
        carried = getattr(effect, "modifier_stats", None) if stats else None
        if carried is not None and stats.isdisjoint(carried()):
            continue
        for modifier in get_modifiers():
            if modifier.mod_type == LIMIT_MAX:
                continue
            if modifier.applies_to(ability_fqn=ability_fqn, ability_tags=tags) and _condition_met(modifier, caster, target):
                yield modifier


def bonus_healing(caster, spell_type: int, target=None, ability_fqn: Optional[str] = None,
                  tags: frozenset = frozenset()) -> float:
    """Bonus healing as the character sheet shows it. ``caster.stats["Mastery"]`` already includes its 5% class buff."""
    stats = caster.stats
    own, other = ("Tech Power", "Force Power") if spell_type == SPELL_TECH else ("Force Power", "Tech Power")
    class_power = stats.get(own, 0.0) or stats.get(other, 0.0)
    flat, percent = 0.0, 0.0
    for modifier in _active_modifiers(caster, caster, target, ability_fqn, tags):
        if str(modifier.stat) in _HEALING_POWER_STATS[spell_type]:
            if modifier.is_percent:
                percent += float(modifier.value)
            else:
                flat += float(modifier.value)
    base = MASTERY_TO_HEALING * stats.get("Mastery", 0.0) + POWER_TO_HEALING * (stats.get("Power", 0.0) + class_power)
    return (base + flat) * (1.0 + percent)


def healing_multiplier(caster, target, ability_fqn: Optional[str] = None, tags: frozenset = frozenset()) -> float:
    """Healing done times healing received. Bonuses of the same stat add up [log]. Reductions of healing received are a
    factor of their own (see PLAYER_HEALING_RECEIVED); several reductions add up [choice]."""
    done = sum(float(m.value) for m in _active_modifiers(caster, caster, target, ability_fqn, tags)
               if str(m.stat) in _HEALING_DONE_STATS)
    received = [float(m.value) for m in _active_modifiers(target, caster, target, ability_fqn, tags)
                if str(m.stat) in _HEALING_RECEIVED_STATS]
    if getattr(target, "is_player", False) or getattr(target, "is_ally", False):
        received.append(PLAYER_HEALING_RECEIVED)
    more = sum(value for value in received if value > 0.0)
    less = sum(value for value in received if value < 0.0)
    return max(0.0, 1.0 + done) * (1.0 + more) * max(0.0, 1.0 + less)


def _crit_bonuses(caster, target, spell_type, ability_fqn, tags) -> tuple[float, float]:
    """(extra crit chance, extra crit multiplier) from the Force / Tech crit modifiers that apply to this heal."""
    channel = (False, False, spell_type == SPELL_FORCE, spell_type == SPELL_TECH)  # melee, ranged, force, tech
    chance = multiplier = 0.0
    for modifier in _active_modifiers(caster, caster, target, ability_fqn, tags):
        stat = str(modifier.stat)
        if stat in _CRIT_CHANCE_DISPATCH and _CRIT_CHANCE_DISPATCH[stat](*channel):
            chance += float(modifier.value)
        elif stat in _CRIT_DAMAGE_DISPATCH and _CRIT_DAMAGE_DISPATCH[stat](*channel):
            multiplier += float(modifier.value)
    return chance, multiplier


def calculate_heal(caster, target, action: dict[str, Any], ability_fqn: Optional[str] = None,
                   tags: frozenset = frozenset(), stack_multiplier: float = 1.0) -> HealResult:
    """Size of one heal and whether it crit.

    A heal stored as a share of max health does not crit and ignores its coefficient (0.0 or 1.0 in the data) [log].
    A heal stored in neither form (one item uses a rating share) gives 0."""
    floats = action.get("floats") or {}
    multiplier = healing_multiplier(caster, target, ability_fqn, tags) * stack_multiplier
    low = floats.get("standard_health_percent_min") or 0.0
    high = floats.get("standard_health_percent_max") or 0.0
    if not high:
        return HealResult(int((floats.get("amount_percent") or 0.0) * getattr(target, "max_hp", 0) * multiplier), False)

    spell_type = spell_type_of(action)
    share = random.uniform(low, high) if low != high else high
    amount = share * standard_healing(caster.level)
    amount += (floats.get("healing_power_coefficient") or 0.0) * bonus_healing(caster, spell_type, target, ability_fqn, tags)
    amount *= multiplier

    # Same rule as combat_math.calculate_crit, including crit chance above 100% [choice: not compared with a sheet].
    extra_chance, extra_multiplier = _crit_bonuses(caster, target, spell_type, ability_fqn, tags)
    chance = caster.stats.get("Critical Chance", 0.05) + extra_chance
    is_crit = random.random() < chance
    if is_crit:
        amount *= 1.0 + (caster.stats.get("Critical Modifier", 0.5) + extra_multiplier) * max(1.0, chance)
    return HealResult(int(amount), is_crit)


def calculate_leech(caster, target, damage: float, action: dict[str, Any], ability_fqn: Optional[str] = None,
                    tags: frozenset = frozenset()) -> int:
    """How much a hit for ``damage`` on ``target`` heals the caster; 0 when the hit does not leech.

    The share is the hit's own plus fixed bonuses, times percent bonuses [log]. It follows the damage dealt, so it has
    no crit roll. Healing received does not change it [log], healing done is left out too [choice]."""
    fixed = float(action.get("health_steal_percent") or 0.0)
    percent = 0.0
    for modifier in _active_modifiers(caster, caster, target, ability_fqn, tags, _LEECH_STATS):
        stat = str(modifier.stat)
        if stat in _LEECH_FIXED_STATS:
            fixed += float(modifier.value)
        elif stat in _LEECH_PERCENT_STATS:
            percent += float(modifier.value)
    if fixed <= 0.0 or damage <= 0:
        return 0
    return int(damage * fixed * (1.0 + percent))


def calculate_absorb(caster, action: dict[str, Any], target=None, ability_fqn: Optional[str] = None,
                     tags: frozenset = frozenset()) -> int:
    """How much a bubble absorbs; 0 for an absorb without a pool (Saber Ward takes a share of each hit instead).

    Healing done and received bonuses are not applied [choice: not checked]."""
    floats = action.get("floats") or {}
    share = floats.get("standard_health_percent_max") or 0.0
    if not share:
        return 0
    power = bonus_healing(caster, spell_type_of(action), target, ability_fqn, tags)
    return round(share * standard_healing(caster.level) + (floats.get("healing_power_coefficient") or 0.0) * power)
