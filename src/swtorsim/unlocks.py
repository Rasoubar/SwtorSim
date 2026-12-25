"""Unlock delay: an ability something has just unlocked can often be cast only about 0.2 s later [log].

The client has to hear of the unlock before it sends the press (docs/engine_mechanics.md 6.7). Two kinds:

- **Buff:** while the buff an ability needs is missing, the game does not take a press for it. Gaining the buff therefore
  always costs the delay, also during the GCD or as a cast bar ends.
- **Cooldown:** a press for an ability on cooldown is held until the GCD and any cast bar end. A reset by then costs
  nothing; a later one costs the delay. A running channel holds no press, so a reset on its last tick is late.

A cooldown that simply runs out has no delay: the client sees it coming.
"""

from src.swtorsim.requirements import validate_all
from src.swtorsim.settings import get_unlock_delay

TIME_MARGIN = 1e-4


def held_press_time(player) -> float:
    """When a press held in the ability queue goes off: the end of the GCD, or of the last cast bar if later.

    ``gcd_ends_at``, not ``next_gcd``: an off-GCD press moves ``next_gcd`` up to its own time, but starts no GCD.
    """
    return max(getattr(player, "gcd_ends_at", 0.0) or 0.0, getattr(player, "cast_finished_at", 0.0) or 0.0)


def is_late(player, sim) -> bool:
    """True when a cooldown reset now comes after a held press would already have gone off."""
    if sim is None or getattr(sim, "loading", False) or getattr(player, "active_cast", None) is not None:
        return False
    return sim.current_time > held_press_time(player) + TIME_MARGIN


def _wait_until(player, ability, until: float) -> None:
    """Keeps the later of ``until`` and a wait already running for ``ability``."""
    waits = getattr(player, "unlock_waits", None)
    if waits is not None:
        waits[ability.name] = max(waits.get(ability.name, 0.0), round(until, 4))


def note_cooldown_reset(player, sim, ability, ready_anyway_at: float) -> None:
    """After a reset (or a cut to zero) of ``ability``'s cooldown: starts the unlock delay if the reset came late.

    ``ready_anyway_at``: when the cooldown would have run out by itself; this wait never goes past it.
    """
    delay = get_unlock_delay()
    if delay > 0.0 and getattr(ability, "triggers_gcd", True) and is_late(player, sim):
        _wait_until(player, ability, min(sim.current_time + delay, ready_anyway_at))


def unlock_wait(player, ability, now: float) -> float:
    """Seconds until ``ability``'s unlock lets it be cast; 0.0 when nothing is pending."""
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
    """``(ability, tags, specs)`` for each GCD ability whose cast needs an effect on the caster. Cached on the player."""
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
    target = getattr(player, "current_target", None) if getattr(ability, "targets_enemy", True) else player
    return target is None or validate_all(_conditions(ability), player, target, sim=sim)


def blocked_by_missing_buff(player, sim, effect_tags, effect_fqn) -> list:
    """Abilities an effect about to be gained could unlock and that its absence blocks now (see note_buff_unlocks)."""
    if get_unlock_delay() <= 0.0 or not getattr(player, "ability_db", None) or sim is None or getattr(sim, "loading", False):
        return []
    tags = set(effect_tags or ())
    return [
        ability for ability, need_tags, need_specs in _gated_abilities(player)
        if (need_tags & tags or effect_fqn in need_specs) and not _allowed(player, ability, sim)
    ]


def note_buff_unlocks(player, sim, blocked: list) -> None:
    """After the effect is on: starts the unlock delay of the abilities it unlocked."""
    for ability in blocked:
        if _allowed(player, ability, sim):
            _wait_until(player, ability, sim.current_time + get_unlock_delay())
