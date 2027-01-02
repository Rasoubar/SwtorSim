"""The unlock delay: an ability that something has just unlocked can often be cast only 0.2 s later.

There are two cases:

- **The ability needed a buff and the player just got it.** While the buff is missing, the game throws the key press away.
  The player can only press again once the buff is there, so this always costs the delay. It makes no difference whether
  the GCD or a cast bar was still running. (UNLOCK-1 in docs/findings.md)
- **The ability's cooldown was just reset.** During the GCD or a cast bar the game holds the press and uses it the moment
  that ends. A reset before then costs nothing; a later one costs the delay. A channel doesn't hold a press, so a reset on
  its last tick is always late. (UNLOCK-2 in docs/findings.md)

A cooldown that simply runs out has no delay. The rule names no abilities on purpose: the same two cases explain every
ability we tested. The full story is in docs/unlock_delay_case.md.
"""

from src.swtorsim.requirements import validate_all
from src.swtorsim.settings import get_unlock_delay

TIME_MARGIN = 1e-4


def held_press_time(player) -> float:
    """When the game uses a press it is holding: at the end of the GCD, or of the last cast bar if that is later.

    This reads ``gcd_ends_at`` and not ``next_gcd``, because an off-GCD press changes ``next_gcd`` without starting a GCD.
    """
    return max(getattr(player, "gcd_ends_at", 0.0) or 0.0, getattr(player, "cast_finished_at", 0.0) or 0.0)


def is_late(player, sim) -> bool:
    """True if a cooldown reset happening now is too late for a held press."""
    if sim is None or getattr(sim, "loading", False) or getattr(player, "active_cast", None) is not None:
        return False
    return sim.current_time > held_press_time(player) + TIME_MARGIN


def _wait_until(player, ability, until: float) -> None:
    """Makes ``ability`` wait until ``until``, unless it already has to wait longer."""
    waits = getattr(player, "unlock_waits", None)
    if waits is not None:
        waits[ability.name] = max(waits.get(ability.name, 0.0), round(until, 4))


def note_cooldown_reset(player, sim, ability, ready_anyway_at: float) -> None:
    """Call after ``ability``'s cooldown was reset or cut to zero. Starts the unlock delay if that came too late.

    ``ready_anyway_at`` is when the cooldown would have run out by itself. The wait never goes past that.
    """
    delay = get_unlock_delay()
    if delay > 0.0 and getattr(ability, "triggers_gcd", True) and is_late(player, sim):
        _wait_until(player, ability, min(sim.current_time + delay, ready_anyway_at))


def unlock_wait(player, ability, now: float) -> float:
    """Seconds until a just-unlocked ``ability`` can be cast. 0.0 if it doesn't have to wait."""
    waits = getattr(player, "unlock_waits", None)
    if not waits:
        return 0.0
    until = waits.get(ability.name)
    if until is None:
        return 0.0
    if until <= now + TIME_MARGIN:
        del waits[ability.name]
        return 0.0
    return until - now


def _conditions(ability):
    return getattr(ability, "conditions", None) or getattr(getattr(ability, "blueprint", None), "conditions", None) or {}


def _gated_abilities(player) -> list:
    """The on-GCD abilities that need a buff on the caster, as ``(ability, buff tags, abilities that give the buff)``.

    Remembered on the player, because this is asked every time a buff is gained.
    """
    cached = getattr(player, "_buff_gated_abilities", None)
    if cached is not None and cached[0] == len(player.ability_db):
        return cached[1]
    gated, seen = [], set()
    for ability in player.ability_db.values():
        if id(ability) in seen or not getattr(ability, "triggers_gcd", True):
            continue
        seen.add(id(ability))
        conditions = _conditions(ability)
        needed = [
            c for c in (conditions.get("list") or [] if isinstance(conditions, dict) else [])
            if c.get("type") == "has_effect" and c.get("actor") == "caster" and not c.get("negated")
        ]
        tags = {t for c in needed for t in (c.get("tags") or ())}
        specs = {c["ability_spec"] for c in needed if c.get("ability_spec")}
        if tags or specs:
            gated.append((ability, tags, specs))
    player._buff_gated_abilities = (len(player.ability_db), gated)
    return gated


def _allowed(player, ability, sim) -> bool:
    target = getattr(player, "current_target", None)
    target = ability.cast_target(player, target) if hasattr(ability, "cast_target") else target
    return target is None or validate_all(_conditions(ability), player, target, sim=sim)


def blocked_by_missing_buff(player, sim, effect_tags, effect_fqn) -> list:
    """The abilities that can't be cast now and that the buff about to be gained might unlock.

    Call this before the buff is on, and note_buff_unlocks afterwards.
    """
    if get_unlock_delay() <= 0.0 or not getattr(player, "ability_db", None) or sim is None or getattr(sim, "loading", False):
        return []
    tags = set(effect_tags or ())
    return [
        ability for ability, need_tags, need_specs in _gated_abilities(player)
        if (need_tags & tags or effect_fqn in need_specs) and not _allowed(player, ability, sim)
    ]


def note_buff_unlocks(player, sim, blocked: list) -> None:
    """Call once the buff is on: starts the unlock delay for each of these abilities that it really unlocked."""
    for ability in blocked:
        if _allowed(player, ability, sim):
            _wait_until(player, ability, sim.current_time + get_unlock_delay())
