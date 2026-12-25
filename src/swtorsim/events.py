"""Discrete simulation event classes resolved by the priority queue."""

import math
import random
from contextlib import contextmanager
from typing import TYPE_CHECKING #yellow warnings annoy me

from src.swtorsim.combat_math import calculate_hit
from src.swtorsim.effects import damage_stack_multiplier
from src.swtorsim.engine import sim_log


if TYPE_CHECKING:
    from src.swtorsim.entities import Player, Dummy, Entity
    from src.swtorsim.effects import ActiveDot, ActiveEffect


class Event:
    """Purpose is mostly for tiebreaking in case of similar occurrence time."""
    # Frame timing (engine.py :: Simulation._queue_order): when the event is exactly due, before rounding up to its
    # frame (None = on the frame itself), and its place among events due at that same moment.
    exact_due = None
    same_due_rank = 1

    def __init__(self, name="EventName"):
        self.name = name


    def __lt__(self,other):
        """Tiebreaker for 2 events at the same time"""
        return False

class AbilityCast(Event):
    """Represents a queued ability cast event resolved on the simulation timeline."""
    def __init__(self,source,target,ability):
        super().__init__(f"Ability Cast {ability.name}")
        self.source = source
        self.target = target
        self.ability = ability

    def resolve(self, sim):
        from src.swtorsim.abilities import Ability
        Ability.cast(self.ability, self.source, self.target,sim)

def start_combat(sim, source, target, can_reenter: bool = True) -> None:
    """The one place a fight starts: called when damage lands and when the player puts a lasting debuff-slot effect
    on the enemy (abilities.py :: Effect.execute), whichever comes first [log].

    The first call sets T0 on the simulation and its metrics and arms the incoming attacks. The player enters combat
    at the same moment (``on_enter_combat``). After an ``exit_combat`` a later call puts the player back in combat;
    ``can_reenter=False`` (periodic damage) does not."""
    if sim is None:
        return
    first = getattr(sim, "combat_start_time", None) is None
    if first:
        sim.combat_start_time = sim.current_time
        tracker = getattr(sim, "tracker", None)
        if tracker is not None and getattr(tracker, "combat_start_time", None) is None:
            tracker.combat_start_time = sim.current_time
        interval = float(getattr(sim, "incoming_attack_interval", 0.0) or 0.0)
        attacker = getattr(sim, "incoming_attack_attacker", None)
        victim = getattr(sim, "incoming_attack_victim", None)
        if interval > 0.0 and attacker is not None and victim is not None:
            sim.schedule_relative(interval, IncomingAttack(attacker, victim, interval))
    if (first or can_reenter) and getattr(source, "is_player", False) and not getattr(source, "in_combat", False):
        source.in_combat = True
        if hasattr(sim, "triggers"):
            sim.triggers.dispatch("on_enter_combat", sim, {"caster": source, "target": target, "actor": source})


class ApplyDamageLand(Event):
    """Applies pre-calculated damage to the target. Needed because of impact_delay, when damage is calculated earlier
    than it is applied."""
    def __init__(self, source, target, final_damage, is_crit, ability_name, attack_type=None, damage_type=None, math_audit=None, is_periodic=False):
        super().__init__()
        self.source = source
        self.target = target
        self.final_damage = final_damage
        self.is_crit = is_crit
        self.ability_name = ability_name
        self.attack_type = attack_type
        self.damage_type = damage_type
        self.math_audit = math_audit
        self.is_periodic = is_periodic

    def resolve(self, sim):
        """Applies pre-calculated damage to the target, logs it into metrics."""
        crit_string = " (CRITICAL!)" if self.is_crit else ""
        start_combat(sim, self.source, self.target, can_reenter=not self.is_periodic)
        sim.tracker.log_damage(
            self.ability_name,
            self.final_damage,
            self.is_crit,
            self.target,
            sim.current_time,
            attack_type=self.attack_type,
            damage_type=self.damage_type,
        )
        self.target.hp -= self.final_damage
        if self.target.hp <= 0 and not getattr(self.target, "is_dead", False):
            self.target.is_dead = True
            if sim is not None and hasattr(sim, "triggers"):
                death_ctx = {
                    "caster": self.source,
                    "target": self.target,
                    "enemy_target": self.target,
                    "tags": getattr(self, "tags", ()),
                }
                sim.triggers.dispatch("on_pre_death", sim, death_ctx)
                sim.triggers.dispatch("on_death", sim, death_ctx)
                sim.triggers.dispatch("on_kill", sim, death_ctx)
        if getattr(sim, "verbose", True):
            sim_log(sim, f"{self.ability_name} deals {self.final_damage}{crit_string} damage to {self.target.name} (HP: {self.target.hp})")
        if getattr(sim, "tracer", None) is not None:
            from src.swtorsim.metrics import ATTACK_TYPE_NAMES, DAMAGE_TYPE_NAMES
            at_name = ATTACK_TYPE_NAMES.get(self.attack_type, str(self.attack_type)) if self.attack_type else ""
            dt_name = DAMAGE_TYPE_NAMES.get(self.damage_type, str(self.damage_type)) if self.damage_type else ""
            sim.tracer.record_damage_hit(
                timestamp=sim.current_time,
                ability_name=self.ability_name,
                damage=self.final_damage,
                is_crit=self.is_crit,
                target_name=self.target.name,
                target_hp_after=self.target.hp,
                attack_type=at_name,
                damage_type=dt_name,
                math_audit=getattr(self, "math_audit", None),
            )

INCOMING_RESULT_LABELS = {"effResultParry": " (parried)", "effResultGlance": " (shielded)"}


def incoming_attack_result(sim):
    """TEMPORARY stand-in for a real defense / shield roll (user decision 2026-11-28, see TODO.md): the run
    config's ``incoming_avoid_chance`` % of incoming attacks are avoided (effResultParry), then
    ``incoming_shield_chance`` % of the landed ones are shielded (effResultGlance). None = a plain landed hit.
    Each roll draws a random number only when its chance is above 0, so configs without them are unchanged."""
    avoid = float(getattr(sim, "incoming_avoid_chance", 0.0) or 0.0)
    shield = float(getattr(sim, "incoming_shield_chance", 0.0) or 0.0)
    if avoid > 0.0 and random.random() * 100.0 < avoid:
        return "effResultParry"
    if shield > 0.0 and random.random() * 100.0 < shield:
        return "effResultGlance"
    return None


class IncomingAttack(Event):
    """A landed area melee swing on the player. Fires damage-taken triggers and deals no health damage."""

    def __init__(self, attacker, victim, interval: float):
        super().__init__("Incoming Attack")
        self.attacker = attacker
        self.victim = victim
        self.interval = float(interval)

    def resolve(self, sim):
        """Dispatches the taken triggers, then queues the next swing one interval later."""
        ctx = {
            "caster": self.attacker,
            "target": self.victim,
            "enemy_target": self.attacker,
            "tags": frozenset({"tag.abl.utility.is_aoe"}),
            "is_crit": False,
            "damage_type": 1,
            "attack_type": 1,
            "spell_type": 1,
            "is_weapon_attack": True,
            "is_periodic": False,
            "weapon_mode": 2,
            "final_damage": 0.0,
        }
        outcome = incoming_attack_result(sim)
        if outcome:
            ctx["result"] = outcome
        if sim is not None and hasattr(sim, "triggers"):
            sim.triggers.dispatch("on_pre_damage_taken", sim, ctx)
            sim.triggers.dispatch("on_damage_taken", sim, ctx)
        if getattr(sim, "verbose", True):
            label = INCOMING_RESULT_LABELS.get(outcome, "")
            sim_log(sim, f"Incoming attack on {getattr(self.victim, 'name', 'player')}{label}")
        if sim is not None and self.interval > 0.0:
            sim.schedule_relative(
                self.interval, IncomingAttack(self.attacker, self.victim, self.interval)
            )

class HitGroup:
    """Hits resolved by one branch (main + off-hand, or a hit followed by call_effect etc.) share a snapshot: their
    post-hit triggers are parked until the branch has run and every hit has landed, so a buff the first hit consumes is
    still active for the rest of the branch."""
    __slots__ = ("parked", "pending", "sealed", "flushed")

    def __init__(self):
        self.parked = []
        self.pending = 0  # delayed hits scheduled but not yet resolved
        self.sealed = False  # the branch has finished issuing its damage actions
        self.flushed = False

    def park(self, ctx):
        self.parked.append(ctx)

    def hit_scheduled(self):
        self.pending += 1

    def hit_resolved(self, sim):
        self.pending -= 1
        self.release(sim)

    def seal(self, sim):
        self.sealed = True
        self.release(sim)

    def release(self, sim):
        """Fires the parked dispatches, in hit order, once the branch is sealed and no delayed hit is outstanding."""
        if not self.sealed or self.pending > 0 or self.flushed:
            return
        self.flushed = True
        parked, self.parked = self.parked, []
        for ctx in parked:
            sim.triggers.dispatch("on_damage_taken", sim, ctx)
            sim.triggers.dispatch("on_damage_dealt", sim, ctx)

class DamageHit(Event):
    """ Represents a hit execution. Holds the data needed to calculate damage, and trigger procs."""
    def __init__(self, source: "Player", target: "Dummy", action_data: dict, ability_name: str, tags=None, from_proc: bool = False, ability_fqn: str = None, group: "HitGroup" = None):
        super().__init__(f"{ability_name} Hit")
        self.group = group
        self.counted = False  # True when scheduled as a delayed hit the group is waiting on
        self.source = source
        self.target = target
        self.action_data = action_data
        self.ability_name = ability_name
        self.tags = frozenset(tags if tags is not None else action_data.get("tags", []))
        self.from_proc = from_proc
        self.ability_fqn = ability_fqn
        self.is_crit = False
        # A hit on its own source never lands, at any time (e.g. the DoT of a damaging pre-combat step aimed at
        # the player, ticking after the pull): it would start the fight clock and count as damage dealt.
        self.self_hit_dropped = source is target

    def resolve(self, sim):
        """Calls damage calculation, determines when to apply damage, calls for damage to land,
        calls for proc evaluation."""
        if self.self_hit_dropped:
            if self.group is not None and self.counted:
                self.group.hit_resolved(sim)
            return
        action_with_ctx = dict(self.action_data)
        action_with_ctx["tags"] = self.tags
        action_with_ctx["ability_fqn"] = self.ability_fqn
        action_with_ctx["ability_name"] = self.ability_name
        if getattr(sim, "tracer", None) is not None:
            action_with_ctx["record_audit"] = True

        final_damage, is_crit = calculate_hit(self.source, self.target, action_with_ctx)
        self.is_crit = is_crit
        resolved_at = action_with_ctx.get("resolved_attack_type", self.action_data.get("attack_type", 1))
        resolved_dt = action_with_ctx.get("resolved_damage_type", self.action_data.get("damage_type", 1))

        attack_type = self.action_data.get("attack_type", 1)
        spell_type = self.action_data.get("spell_type")
        if spell_type is None:
            if attack_type == 4:
                spell_type = 2  # Tech
            elif attack_type == 3:
                spell_type = 3  # Force
            else:
                spell_type = 1  # Weapon (Melee/Ranged)
        tags_set = set(self.tags or [])
        is_periodic = bool(
            self.action_data.get("is_periodic")
            or any(
                t.endswith(".periodic_damage") or t == "tag.abl.debuff.damage_over_time"
                for t in tags_set
            )
        )
        is_weapon_attack = attack_type in (1, 2) and not is_periodic
        if is_weapon_attack:
            weapon_mode = 3 if attack_type == 2 else 2  # 3 = Ranged, 2 = Melee
        else:
            weapon_mode = 0  # Non-weapon / periodic DoT
        ctx = {
            "caster": self.source,
            "target": self.target,
            "enemy_target": self.target,
            "tags": self.tags,
            "is_crit": is_crit,
            # Resolved type: weapon attacks carry no raw damage_type and resolve to the weapon's.
            "damage_type": resolved_dt,
            "attack_type": attack_type,
            "spell_type": spell_type,
            "is_weapon_attack": is_weapon_attack,
            "is_periodic": is_periodic,
            "weapon_mode": weapon_mode,
            "final_damage": final_damage,
        }

        if sim is not None and hasattr(sim, "triggers"):
            sim.triggers.dispatch("on_pre_damage_dealt", sim, ctx)
            sim.triggers.dispatch("on_pre_damage_taken", sim, ctx)

        instant_land = ApplyDamageLand(
            self.source,
            self.target,
            final_damage,
            is_crit,
            self.ability_name,
            attack_type=resolved_at,
            damage_type=resolved_dt,
            math_audit=action_with_ctx.get("_audit"),
            is_periodic=is_periodic,
        )
        instant_land.resolve(sim)

        if not is_periodic and hasattr(self.source, "break_stealth"):
            self.source.break_stealth(sim)

        if sim is not None and hasattr(sim, "triggers"):
            if self.group is not None:
                self.group.park(ctx)
            else:
                sim.triggers.dispatch("on_damage_taken", sim, ctx)
                sim.triggers.dispatch("on_damage_dealt", sim, ctx)
        if self.group is not None and self.counted:
            self.group.hit_resolved(sim)

MAX_PRE_COMBAT_SECONDS: float = 300.0
DEFAULT_PRE_COMBAT_MAX_WAIT: float = 60.0
CONDITION_POLL_INTERVAL: float = 0.1
_WAITABLE_REASON_PREFIXES = ("On GCD", "On cooldown", "No charges", "Insufficient resource")


class PullConditionsNotMetError(RuntimeError):
    """Raised when the fight-start (pull) conditions are still false after ``pull_max_wait`` seconds."""


def _is_busy(player) -> bool:
    """True while the player has a cast bar or channel in flight."""
    return (
        getattr(player, "active_channel", None) is not None
        or getattr(player, "active_cast", None) is not None
    )


def is_pre_combat_active(player) -> bool:
    """True while the player's pre-combat sequence still owns decision making, or while a delayed branch or projectile
    impact scheduled by a pre-combat cast resolves (see ``_pre_combat_origin``)."""
    runner = getattr(player, "pre_combat", None)
    if runner is not None and runner.active:
        return True
    return getattr(player, "_pre_combat_origin_depth", 0) > 0


@contextmanager
def _pre_combat_origin(player, active: bool):
    """While ``active``, the player counts as in pre-combat: an event scheduled by a pre-combat cast that resolves after
    the pull (e.g. Lacerate's 0.25 s timer branch) finds no target for its sphere / cone AoEs, like the cast itself."""
    if not active or player is None:
        yield
        return
    player._pre_combat_origin_depth = getattr(player, "_pre_combat_origin_depth", 0) + 1
    try:
        yield
    finally:
        player._pre_combat_origin_depth -= 1


def run_timer_expired_branches(sim, entity, instance) -> None:
    """Runs the ``on_timer_expired`` branches of a lasting effect whose own timer ran out (its final ``DotTick`` or
    ``EffectExpire``), once, with the caster, ability and context of the application that made this instance
    (abilities.py :: Effect.schedule_timer_branches). A refreshed or removed instance never gets here. Skipped if the
    caster or the owner is dead; a pre-combat application stays pre-combat (``_pre_combat_origin``)."""
    armed = getattr(instance, "timer_expired", None)
    blueprint = getattr(instance, "effect_blueprint", None)
    if not armed or blueprint is None or not hasattr(blueprint, "execute_triggered_branches"):
        return
    instance.timer_expired = None  # once per instance
    caster = armed.get("caster") or entity
    if getattr(entity, "is_dead", False) or getattr(caster, "is_dead", False):
        return
    with _pre_combat_origin(caster, bool(armed.get("pre_combat"))):
        blueprint.execute_triggered_branches(
            "on_timer_expired",
            sim,
            caster,
            entity,
            context=armed.get("context"),
            ability=armed.get("ability"),
            include_untriggered=False,
        )


def _decision_generation(player) -> int:
    """Generation of the player's live ``PlayerReady`` chain (0 until the first hand-off)."""
    gen = getattr(player, "_decision_gen", 0)
    return gen if isinstance(gen, int) else 0


def schedule_next_decision(player, target, sim) -> None:
    """Single hand-off point after a cast/channel/decision completes.

    While a pre-combat sequence is running it resumes that sequence; otherwise it schedules
    ``PlayerReady`` at the player's next action time (unchanged rotation behavior).

    Each hand-off starts a new decision generation, so any ``PlayerReady`` still queued from
    an earlier hand-off resolves as a no-op: one live decision chain per player.
    """
    runner = getattr(player, "pre_combat", None)
    if runner is not None and runner.active:
        runner.request(sim, sim.current_time)
        return
    target_time = (
        player.get_next_action_time(sim.current_time, sim)
        if hasattr(player, "get_next_action_time")
        else max(sim.current_time, getattr(player, "next_gcd", sim.current_time))
    )
    rotation = getattr(player, "rotation", None)
    if _is_busy(player) and hasattr(rotation, "next_clip_wake"):
        # A clippable step wakes the moment its clip window opens, even before the GCD hand-off time.
        wake = rotation.next_clip_wake(player, sim)
        if wake is not None and sim.current_time <= wake < target_time:
            target_time = wake
    generation = _decision_generation(player) + 1
    player._decision_gen = generation
    sim.schedule_absolute(target_time, PlayerReady(player, target, generation))


class PreCombatRunner:
    """Owns the pre-combat (pre-pull) step sequence, run on the simulation clock.

    Steps run strictly in order and are resumed by completion events (cast finish, channel end)
    through ``schedule_next_decision``, so channels always run to their final tick and the
    rotation never starts before the sequence is done. Supported steps:
    ``{"ability": id}``, ``{"swap_tactical": fqn}``, ``{"wait": seconds}``,
    ``{"wait_until": rules, "max_wait": s}`` (rotation-style rules; skipped with [WARN] on timeout).

    ``pull_conditions`` (rotation-style rules) gate the fight start: after the last step the runner
    holds until they are true, and raises ``PullConditionsNotMetError`` after ``pull_max_wait``.
    """

    def __init__(
        self,
        player: "Player",
        target: "Dummy",
        steps: list[dict],
        pull_conditions: dict | None = None,
        pull_max_wait: float = DEFAULT_PRE_COMBAT_MAX_WAIT,
    ):
        self.player = player
        self.target = target
        self.steps = list(steps or [])
        self.pull_conditions = dict(pull_conditions or {})
        self.pull_max_wait = float(pull_max_wait)
        self.index = 0
        self.active = bool(self.steps or self.pull_conditions)
        self.pending = False
        self.start_time: float | None = None
        self.end_time: float | None = None
        self.pull_gate_start: float | None = None
        self.pull_time: float | None = None
        self._wait_started: float | None = None
        self.swaps: list[dict] = []
        self.skipped: list[dict] = []

    def request(self, sim, at_time: float) -> None:
        """Schedules the next runner evaluation unless one is already queued."""
        if not self.active or self.pending:
            return
        self.pending = True
        run_at = max(sim.current_time, round(at_time, 4))
        if run_at < at_time:
            run_at = at_time  # never wake before the requested moment (rounding down would re-queue at the same time)
        sim.schedule_absolute(run_at, PreCombatEvent(self.player, self.target))

    def _skip(self, sim, label: str, reason: str) -> None:
        if getattr(sim, "verbose", True):
            print(f"[WARN] Pre-combat step {self.index + 1} '{label}' skipped: {reason}")
        self.skipped.append({"t": round(sim.current_time, 4), "step": self.index + 1, "label": label, "reason": reason})
        self.index += 1
        self._wait_started = None

    def _resolve_ability(self, abl_key: str):
        db = getattr(self.player, "ability_db", {}) or {}
        return db.get(abl_key) or db.get(abl_key.lower().replace(" ", "_"))

    def _retry_time(self, abl, reason: str, now: float) -> float:
        if reason.startswith("On cooldown"):
            return max(now + 0.01, float(self.player.cooldowns.get(abl.name, now)))
        if reason.startswith("On GCD"):
            return max(now + 0.01, float(getattr(self.player, "next_gcd", now)))
        if reason.startswith("No charges"):
            recharge = getattr(abl, "recharge_target_time", None)
            if recharge is not None and recharge > now:
                return float(recharge)
        return now + 0.1

    def finish(self, sim) -> None:
        """Ends the pre-combat phase and hands control to the rotation."""
        if not self.active:
            return
        self.active = False
        self.pending = False
        self.end_time = round(sim.current_time, 4)
        sim.pre_combat_end_time = self.end_time
        if getattr(sim, "verbose", True):
            sim_log(sim, f"Pre-combat sequence complete; rotation takes over.")
        schedule_next_decision(self.player, self.target, sim)

    def run(self, sim) -> None:
        """Executes steps until one blocks (GCD, cast, channel, wait) or the sequence ends."""
        player = self.player
        now = sim.current_time
        if self.start_time is None:
            self.start_time = now
        if _is_busy(player):
            return  # cast/channel completion resumes the runner
        if now - self.start_time > MAX_PRE_COMBAT_SECONDS:
            if getattr(sim, "verbose", True):
                print(f"[WARN] Pre-combat exceeded {MAX_PRE_COMBAT_SECONDS:.0f}s; remaining steps dropped.")
            self.index = len(self.steps)

        while self.index < len(self.steps):
            step = self.steps[self.index]

            if step.get("swap_tactical"):
                new_fqn = step["swap_tactical"]
                if getattr(player, "in_combat", False) or getattr(sim, "combat_start_time", None) is not None:
                    self._skip(sim, f"swap_tactical {new_fqn}", "tacticals cannot be swapped in combat")
                    continue
                from src.swtorsim.setup import swap_tactical
                old_fqn = getattr(player, "tactical_fqn", "")
                if swap_tactical(player, new_fqn, sim):
                    self.swaps.append({"t": round(now, 4), "from": old_fqn, "to": new_fqn})
                self.index += 1
                continue

            if "wait" in step:
                self.index += 1
                self.request(sim, now + max(0.0, float(step.get("wait") or 0.0)))
                return

            if "wait_until" in step:
                from src.swtorsim.requirements import validate_all
                if validate_all(step.get("wait_until") or {}, player, self.target, sim=sim):
                    self._wait_started = None
                    self.index += 1
                    continue
                if self._wait_started is None:
                    self._wait_started = now
                max_wait = float(step.get("max_wait", DEFAULT_PRE_COMBAT_MAX_WAIT))
                if now - self._wait_started < max_wait - 1e-9:
                    self.request(sim, now + CONDITION_POLL_INTERVAL)
                    return
                self._skip(sim, "wait_until", f"conditions not met after {max_wait:.1f}s")
                continue

            abl_key = str(step.get("ability") or "")
            abl = self._resolve_ability(abl_key) if abl_key else None
            if abl is None:
                self._skip(sim, abl_key or "<empty>", "ability not found in player abilities")
                continue

            if getattr(abl, "triggers_gcd", True) and now < getattr(player, "next_gcd", 0.0):
                self.request(sim, player.next_gcd)
                return

            tgt_pref = step.get("target")
            # Default: the dummy, like a rotation cast (Ability.can_cast / cast pick the caster themselves for an
            # ability that does not target enemies). "self" passes the caster instead.
            tgt = player if tgt_pref == "self" else self.target

            ok, reason = abl.check_cast_eligibility(player, tgt, sim)
            if not ok:
                if step.get("wait_for_cooldown") and reason.startswith(_WAITABLE_REASON_PREFIXES):
                    if self._wait_started is None:
                        self._wait_started = now
                    max_wait = float(step.get("max_wait", DEFAULT_PRE_COMBAT_MAX_WAIT))
                    if now - self._wait_started < max_wait:
                        self.request(sim, self._retry_time(abl, reason, now))
                        return
                    reason = f"{reason} (waited {max_wait:.1f}s)"
                self._skip(sim, abl_key, reason)
                continue

            self._wait_started = None
            self.index += 1
            if not abl.cast(player, tgt, sim):
                self.index -= 1
                self._skip(sim, abl_key, "cast rejected")
                continue
            if self.pending or _is_busy(player):
                return

        if self.pull_conditions and not self._pull_gate_open(sim, now):
            return
        self.finish(sim)

    def _pull_gate_open(self, sim, now: float) -> bool:
        """True once the pull conditions hold; polls while waiting, raises after ``pull_max_wait``."""
        if getattr(sim, "combat_start_time", None) is not None:
            if getattr(sim, "verbose", True):
                print("[WARN] Pull conditions ignored: combat already started during pre-combat.")
            return True
        from src.swtorsim.requirements import validate_all
        if self.pull_gate_start is None:
            self.pull_gate_start = now
        if validate_all(self.pull_conditions, self.player, self.target, sim=sim):
            self.pull_time = round(now, 4)
            return True
        if now - self.pull_gate_start >= self.pull_max_wait - 1e-9:
            raise PullConditionsNotMetError(
                f"Pull conditions {self.pull_conditions} not met after {self.pull_max_wait:.1f}s "
                f"(pre-combat steps ended at {self.pull_gate_start:.2f}s)."
            )
        self.request(sim, now + CONDITION_POLL_INTERVAL)
        return False


class PreCombatEvent(Event):
    """Resumes the player's ``PreCombatRunner`` at a scheduled time."""

    def __init__(self, player: "Player", target: "Dummy"):
        super().__init__("Pre-Combat Step")
        self.player = player
        self.target = target

    def resolve(self, sim):
        """Clears the pending flag and lets the runner execute its next steps."""
        runner = getattr(self.player, "pre_combat", None)
        if runner is None or not runner.active:
            return
        runner.pending = False
        runner.run(sim)


class PlayerReady(Event):
    """Represents a player's actions/decisions to act"""
    def __init__(self, player: "Player", target: "Dummy", generation: int | None = None):
        super().__init__("Player Ready")
        self.player = player
        self.target = target
        # Chain this event belongs to; defaults to the player's live chain.
        self.generation = _decision_generation(player) if generation is None else generation

    def _get_step_diagnostic(self) -> str:
        """Extracts human-readable identifier of the rotation step currently being evaluated."""
        rot = getattr(self.player, "rotation", None)
        if rot is None:
            return "No rotation"
        seq = getattr(rot, "sequence", [])
        curr = getattr(rot, "current_step", 0)
        if curr >= len(seq):
            return f"End of sequence ({curr}/{len(seq)})"
        if getattr(rot, "idle_pass", False):
            return "Every loop step was skipped"
        step = seq[curr]
        step_cls = step.__class__.__name__
        if hasattr(step, "ability_id"):
            abl = getattr(self.player, "ability_db", {}).get(step.ability_id)
            abl_name = getattr(abl, "name", step.ability_id)
            return f"{step_cls}:{abl_name}"
        if hasattr(step, "name"):
            return f"{step_cls}:{step.name}"
        return f"{step_cls}"

    def resolve(self, sim):
        """Evaluates the rotation. If successful, evaluate again on next possible gcd (can be same one). If not,
         tries again 0.1seconds later."""
        if getattr(self.player, "rotation", None) is None:
            return
        if is_pre_combat_active(self.player):
            return  # pre-combat owns decisions; PreCombatRunner.finish schedules the first PlayerReady
        if self.generation != _decision_generation(self.player):
            return  # superseded by a later schedule_next_decision hand-off
        acted = self.player.rotation.evaluate(self.player, self.target, sim)
        if acted:
            # A skipped step is not an action: the stall lasts until something casts.
            if getattr(self.player, "_is_stalled", False) and not getattr(
                self.player.rotation, "last_step_skipped", False
            ):
                if hasattr(sim, "tracker"):
                    sim.tracker.log_rotation_stall_end(sim.current_time)
                self.player._is_stalled = False

            schedule_next_decision(self.player, self.target, sim)
        else:
            if sim.current_time < self.player.next_gcd:
                target_time = max(sim.current_time, self.player.next_gcd)
                rotation = self.player.rotation
                if hasattr(rotation, "next_early_wake"):
                    early_wake = rotation.next_early_wake(self.player, sim)
                    if early_wake is not None and sim.current_time < early_wake < target_time:
                        target_time = early_wake
                if _is_busy(self.player) and hasattr(rotation, "next_clip_wake"):
                    wake = rotation.next_clip_wake(self.player, sim)
                    if wake is not None and sim.current_time < wake < target_time:
                        target_time = wake
                sim.schedule_absolute(target_time, PlayerReady(self.player, self.target, self.generation))
            else:
                is_busy_action = (
                    getattr(self.player, "active_channel", None) is not None
                    or getattr(self.player, "active_cast", None) is not None
                )
                if not is_busy_action and not getattr(self.player, "_is_stalled", False):
                    self.player._is_stalled = True
                    if hasattr(sim, "tracker"):
                        resource_val = getattr(getattr(self.player, "resource", None), "current", None)
                        sim.tracker.log_rotation_stall_start(
                            timestamp=sim.current_time,
                            seed=getattr(sim, "seed", None),
                            step_index=getattr(self.player.rotation, "current_step", 0),
                            step_info=self._get_step_diagnostic(),
                            resource_current=resource_val,
                        )
                resume_at = sim.current_time + 0.1
                rotation = self.player.rotation
                if is_busy_action and hasattr(rotation, "next_clip_wake"):
                    # A clippable step wakes exactly when its clip window opens, not up to 0.1s later.
                    wake = rotation.next_clip_wake(self.player, sim)
                    if wake is not None:
                        resume_at = max(sim.current_time, min(resume_at, wake))
                sim.schedule_absolute(resume_at, PlayerReady(self.player, self.target, self.generation))

class EffectExpire(Event):
    """Handles the expiration of player buffs."""
    # Frame timing: things due at the very moment the effect ends still count [log] (engine.py :: _queue_order).
    same_due_rank = 2

    def __init__(self, entity: "Entity", effect_name: str, instance_ref: "ActiveEffect"):
        super().__init__(f"{effect_name} Expired")
        self.entity = entity
        self.effect_name = effect_name
        self.instance_ref = instance_ref
        self.exact_due = getattr(instance_ref, "due_at", None)

    def resolve(self, sim):
        """Removes the buff if it's instance is the one for the scheduled event (wasn't refreshed/removed already)."""
        active_buff = self.entity.effects.get(self.effect_name)

        if active_buff is not self.instance_ref:
            return

        if getattr(self.instance_ref, "expires_at", None) is not None:
            if sim.current_time < self.instance_ref.expires_at - 1e-6:
                return

        # The timer ran out: on_timer_expired first, then on_pre_remove as the effect leaves [choice: the data
        # gives no order; only Double Strike_1 / Thrash_1 have both].
        run_timer_expired_branches(sim, self.entity, self.instance_ref)

        blueprint = getattr(self.instance_ref, "effect_blueprint", None)
        ability = getattr(self.instance_ref, "ability_ref", None)
        caster = getattr(self.instance_ref, "caster_ref", self.entity)
        if (
            blueprint
            and hasattr(blueprint, "execute_triggered_branches")
            and not getattr(self.instance_ref, "pre_remove_fired", False)
        ):
            self.instance_ref.pre_remove_fired = True  # once per instance (see remove_effect_firing_pre_remove)
            expire_ctx = {
                "stack_multiplier": damage_stack_multiplier(self.instance_ref),
                "current_stacks": getattr(self.instance_ref, "stacks", 1),
                "active_effect": self.instance_ref,
                "owner_entity": self.entity,
                "owner_effect_key": self.effect_name,  # a remove_effect here removes this effect only
                "effect": blueprint,
            }
            blueprint.execute_triggered_branches(
                "on_pre_remove",
                sim,
                caster,
                self.entity,
                context=expire_ctx,
                ability=ability,
            )

        self.entity.cleanup_expired_effects([self.effect_name])

        if getattr(sim, "verbose", True):
            sim_log(sim, f"Buff expired and cleared: {self.effect_name}")

class DotTick(Event):
    """Represents a Dot Tick. Handles action execution, tick's value decrease and following tick scheduling."""
    # Frame timing: a tick due at the same moment as a press runs first [log] (engine.py :: _queue_order).
    same_due_rank = 0

    def __init__(
        self, source: "Player", target: "Dummy", instance_ref, effect_key: str = None, frame_anchor: float = None
    ):
        super().__init__(f"DoT Tick: {instance_ref.name}")
        self.frame_anchor = frame_anchor  # frame timing: ticks count from here; None = exact times
        self.ticks_done = 0  # since frame_anchor
        self.source = source
        self.target = target
        self.instance_ref = instance_ref
        self.effect_key = effect_key or instance_ref.name
        self.tick_generation = getattr(instance_ref, "tick_generation", 0)

    def next_tick_time(self, now: float) -> float:
        """Time of the next tick: one interval after ``now``, or with frame timing the frame of the next exact due
        time, counted from the application so the rounding never adds up."""
        interval = self.instance_ref.tick_interval
        if self.frame_anchor is None:
            return now + interval
        offset = (self.ticks_done + 1) * interval
        self.exact_due = self.frame_anchor + offset
        return frame_time(self.frame_anchor, offset)

    def resolve(self, sim):
        """If it's instance's DoT has not been overlapped:
        Executes the tick according to DoT data, decreases ticks remaining and schedules next one if still ticks
        remaining. If not, deletes dot from target. """

        dot_name = self.effect_key
        effect_blueprint = getattr(self.instance_ref, "effect_blueprint", None)

        if effect_blueprint is not None:
            if self.target.effects.get(dot_name) is not self.instance_ref:
                return
            if getattr(self.instance_ref, "is_expired", False):
                return
            if self.tick_generation != getattr(self.instance_ref, "tick_generation", 0):
                return  # superseded by a reset_timer that restarted the tick phase

            total_ticks = getattr(self.instance_ref, "total_ticks", 0)
            current_tick = (total_ticks - self.instance_ref.ticks_remaining + 1) if total_ticks > 0 else 1
            eff_tags = set(getattr(self.instance_ref, "tags", frozenset()))
            context = {
                "is_periodic": True,
                "effect_tags": frozenset(eff_tags),
                "stack_multiplier": damage_stack_multiplier(self.instance_ref),
                "owner_effect_key": dot_name,
                "owner_entity": self.target,
            }
            effect_blueprint.execute_triggered_branches(
                "on_tick",
                sim,
                self.source,
                self.target,
                ability=getattr(self.instance_ref, "ability_ref", None),
                include_untriggered=False,
                tick_number=current_tick,
                context=context,
            )
            self.ticks_done += 1
            if getattr(self.instance_ref, "passive_tick_base", None) is not None:
                # Passive ticking effect: no duration, never expires; the tick length was fixed when it was applied.
                sim.schedule_absolute(self.next_tick_time(sim.current_time), self)
                return

            # This tick's time and the effect's end; the exact ones with frame timing, so rounding to frames cannot
            # change how many ticks fit.
            now = sim.current_time
            ends_at = getattr(self.instance_ref, "expires_at", None)
            if self.frame_anchor is not None:
                now = self.frame_anchor + self.ticks_done * (self.instance_ref.tick_interval or 0.0)
                if ends_at is not None and getattr(self.instance_ref, "due_at", None) is not None:
                    ends_at = self.instance_ref.due_at

            self.instance_ref.ticks_remaining -= 1
            if self.instance_ref.ticks_remaining > 0 and self.instance_ref.tick_interval:
                sim.schedule_absolute(self.next_tick_time(sim.current_time), self)
            elif (
                getattr(self.instance_ref, "ends_on_timer", False)
                and ends_at is not None
                and now < ends_at - 1e-6
            ):
                # Unscaled ticks inside a scaled duration (entities.py :: apply_effect): only whole ticks that fit
                # before the end run; then the effect ends on its timer with no extra tick [log] (Supercharged Burn).
                rem_time = ends_at - now
                more = int(math.floor(rem_time / self.instance_ref.tick_interval + 1e-6))
                if more >= 1:
                    self.instance_ref.ticks_remaining = more
                    sim.schedule_absolute(self.next_tick_time(sim.current_time), self)
                else:
                    sim.schedule_absolute(
                        self.instance_ref.expires_at,
                        EffectExpire(self.target, dot_name, self.instance_ref),
                    )
            elif (
                ends_at is not None
                and now < ends_at - 1e-6
                and self.instance_ref.tick_interval
                and self.instance_ref.tick_interval > 0
            ):
                rem_time = ends_at - now
                self.instance_ref.ticks_remaining = max(1, int(round(rem_time / self.instance_ref.tick_interval)))
                sim.schedule_absolute(self.next_tick_time(sim.current_time), self)
            else:
                run_timer_expired_branches(sim, self.target, self.instance_ref)  # same order as EffectExpire
                if (
                    effect_blueprint
                    and hasattr(effect_blueprint, "execute_triggered_branches")
                    and not getattr(self.instance_ref, "pre_remove_fired", False)
                ):
                    self.instance_ref.pre_remove_fired = True  # once per instance
                    expire_ctx = {
                        "stack_multiplier": damage_stack_multiplier(self.instance_ref),
                        "current_stacks": getattr(self.instance_ref, "stacks", 1),
                        "active_effect": self.instance_ref,
                        "owner_entity": self.target,
                        "owner_effect_key": dot_name,  # a remove_effect here removes this effect only
                        "effect": effect_blueprint,
                    }
                    effect_blueprint.execute_triggered_branches(
                        "on_pre_remove",
                        sim,
                        self.source,
                        self.target,
                        context=expire_ctx,
                        ability=getattr(self.instance_ref, "ability_ref", None),
                    )
                self.target.cleanup_expired_effects([dot_name])
                is_dot = (
                    "tag.abl.debuff.damage_over_time" in getattr(self.instance_ref, "tags", ())
                    or any(
                        t.get("trigger") == "on_tick"
                        for b in getattr(effect_blueprint, "branches", ())
                        for t in getattr(b, "triggers", ())
                    )
                )
                label = "DoT" if is_dot else "Buff"
                if getattr(sim, "verbose", True):
                    sim_log(sim, f"{label} expired and cleared: {dot_name}")
            return

        # Legacy fallback without blueprint
        if getattr(self.target, "effects", {}).get(dot_name) is not self.instance_ref:
            return

        actions = self.instance_ref.action_data.get('actions') or []
        from src.swtorsim.abilities import execute_single_action
        for action in actions:
            execute_single_action(sim, self.source, self.target, action, dot_name)
        self.instance_ref.ticks_remaining -= 1
        if self.instance_ref.ticks_remaining > 0:
            next_tick_time = sim.current_time + getattr(self.instance_ref, "interval", 1.0)
            sim.schedule_absolute(next_tick_time, self)
        else:
            self.target.cleanup_expired_effects([dot_name])
            if getattr(sim, "verbose", True):
                sim_log(sim, f"DoT expired and cleared: {dot_name}")

# The channel's length is rounded to 4 decimals (calculate_channel_duration) and its effect's tick is not, so the
# tick that lands on the channel's end can come out up to 0.00005 s after it. A tick within this margin of the end
# still counts. The first tick that must NOT count lands at least ~0.3 s after the end (every channel in the data).
CHANNEL_END_MARGIN = 1e-4

# Frame timing (run config enable_frame_timing): the game's server works in 0.1 s frames. A channel's tick k lands on
# the first frame at or after its exact time, counted from the channel's start [log] (combat logs: Blazing Bolts at a
# 0.93 s tick logs gaps of 1.0 / 0.9 / 0.9 s), and so does the channel's end [log]: in channels that run out on their
# own the last tick lands on its frame, after the exact end where the two can be told apart (Marksmanship: 28 of 42),
# and no press ever comes before it (docs/frame_timing_evidence.md 4.5). The start itself is not moved: the server's
# frame phase is unknown, so frames are counted from each channel's own start. Only placement changes; the duration,
# tick interval and tick count come from the same formulas.
SERVER_FRAME = 0.1


def frame_ceil(seconds: float) -> float:
    """``seconds`` rounded up to a whole number of server frames (a time within 1e-6 frame of a frame stays on it)."""
    return math.ceil(seconds / SERVER_FRAME - 1e-6) * SERVER_FRAME


def frame_time(anchor: float, offset: float) -> float:
    """Frame on which something due ``offset`` seconds after ``anchor`` lands, frames counted from ``anchor``.

    Rounded to 9 decimals only to clean float noise, so the same frame reached another way compares equal.
    """
    return round(anchor + frame_ceil(offset), 9)


def frame_effect_end(instance, anchor: float, exact_end: float | None) -> float | None:
    """Puts an effect's end on its frame: keeps the exact end in ``due_at``, sets and returns ``expires_at``."""
    instance.frame_anchor = anchor
    instance.due_at = exact_end
    instance.expires_at = None if exact_end is None else frame_time(anchor, exact_end - anchor)
    return instance.expires_at


def channel_frame_time(channel, offset: float) -> float:
    """Sim time of the frame on which something due ``offset`` seconds after the channel's start lands.

    Rounded to 9 decimals only to clean float noise (35.400000000000006 -> 35.4), so a frame time compares equal to
    the same frame reached another way.
    """
    return round(channel.started_at + frame_ceil(offset), 9)


def cast_finish_time(started_at: float, cast_time: float, on_frames: bool) -> float:
    """Sim time a cast bar started at ``started_at`` finishes.

    With frame timing the bar ends on the first frame at or after its exact cast time, counted from its start [log]:
    queued cast bars run step + exact cast time rounded up to the step (Lethal Shot 1.3886 s -> 1.4 s in 20 of 21,
    Tracer Missile 1.1574 s -> 1.2 s in 5 of 5; docs/frame_timing_evidence.md 8.3). Only the finish moves; the cast
    time comes from the same formula (entities.py :: Player.calculate_cast_time). Without frame timing: start + cast time.
    """
    if on_frames:
        return round(started_at + frame_ceil(cast_time), 9)
    return started_at + cast_time


# Early end of a channel (frame timing) [log]: a press this many frames before a channel's last tick ends the channel
# and fires that tick at once, so nothing is lost but the wait for the end. In the logs the pulled last tick lands one
# frame before its frame in 151 of 185 casts (two frames in 7, lost in 3; docs/frame_timing_evidence.md 4.7), and the
# user's in-game test pulled Depredating Volts one frame early (8.1). An earlier press cuts the channel and loses it.
# The GCD of an instant the press starts counts from the later of the press and the last tick's exact due time, and ends
# on the first frame after it; cast bars, cooldowns and recharge count from the channel's normal end
# (abilities.py :: Ability.apply_cooldown_locks) [log] (8.3).
EARLY_END_FRAMES = 1


def channel_normal_end(channel) -> float | None:
    """Frame on which ``channel`` ends if left to run out (frame timing only), or ``None``.

    That is the frame of its last counted tick, or its end if that comes first. ``None`` without frame timing or
    before the channel's ticks are known.
    """
    if not getattr(channel, "on_frames", False) or getattr(channel, "started_at", None) is None:
        return None
    total = int(getattr(channel, "total_ticks", 0) or 0)
    interval = float(getattr(channel, "tick_interval", 0.0) or 0.0)
    if total <= 0 or interval <= 0.0:
        return None
    last = channel_frame_time(channel, total * interval)
    ends_at = getattr(channel, "ends_at", None)
    if ends_at is not None:
        last = min(last, ends_at)
    return last


def channel_exact_end(channel) -> float | None:
    """Exact time ``channel``'s last counted tick is due (frame timing only), before rounding to a frame, or ``None``.

    The start plus total ticks x tick interval. The GCD of an instant that ends the channel early counts from the later
    of the press and this time [log] (abilities.py :: Ability.apply_cooldown_locks).
    """
    if not getattr(channel, "on_frames", False) or getattr(channel, "started_at", None) is None:
        return None
    total = int(getattr(channel, "total_ticks", 0) or 0)
    interval = float(getattr(channel, "tick_interval", 0.0) or 0.0)
    if total <= 0 or interval <= 0.0:
        return None
    return round(channel.started_at + total * interval, 9)


def channel_pull_time(channel) -> float | None:
    """Earliest time a press ends ``channel`` and still fires its last tick (frame timing only), or ``None``.

    That is EARLY_END_FRAMES frames before ``channel_normal_end``. ``None`` without frame timing, before the
    channel's ticks are known, or when that moment would not come after the channel's start.
    """
    last = channel_normal_end(channel)
    if last is None:
        return None
    pull = round(last - EARLY_END_FRAMES * SERVER_FRAME, 9)
    return pull if pull > channel.started_at + CHANNEL_END_MARGIN else None


class ChannelEffectTick(Event):
    """One tick of a channel's own effect: the passive ("during channel") effect with a tick interval.

    The effect ticks itself on the channel's clock (abilities.py :: channel_tick_interval) while it is on its holder
    and the channel is active. It never removes itself: the channel's end does (finish_channel). Its branches hit the
    channel's target, so ground / self channels whose effect sits on the caster still hit the enemy.
    """
    same_due_rank = 0  # as DotTick

    def __init__(self, channel, holder, effect_key, instance, interval: float, counts_for_channel: bool = True):
        super().__init__(f"Channel Tick: {getattr(channel, 'name', 'Channel')}")
        self.channel = channel
        self.source = getattr(channel, "caster", None)
        self.holder = holder
        self.effect_key = effect_key
        self.instance = instance
        self.interval = interval
        self.counts_for_channel = counts_for_channel
        self.ticks_done = 0
        self.due_at = None  # time of the pending tick, None when none is pending

    def schedule(self, sim, at: float) -> None:
        self.due_at = at
        if getattr(self.channel, "on_frames", False):
            self.exact_due = self.channel.started_at + (self.ticks_done + 1) * self.interval
        sim.schedule_absolute(at, self)

    def is_live(self) -> bool:
        """The channel is still running and its effect is still on its holder."""
        return (
            not getattr(self.channel, "is_finished", False)
            and getattr(self.source, "active_channel", None) is self.channel
            and getattr(self.holder, "effects", {}).get(self.effect_key) is self.instance
        )

    def run_early(self, sim) -> None:
        """Runs the pending tick now: ChannelEndEvent does this for a tick due within CHANNEL_END_MARGIN after the
        end. The queued copy of that tick then finds nothing pending and does nothing."""
        self._early = True
        try:
            self.resolve(sim)
        finally:
            self._early = False

    def resolve(self, sim):
        """Runs the effect's on_tick branches, then schedules the next tick if it lands before the channel ends."""
        early = getattr(self, "_early", False)
        if self.due_at is None or (not early and sim.current_time < self.due_at - 1e-12):
            return  # already run early, or a stale queue entry
        self.due_at = None
        if not self.is_live():
            return

        self.ticks_done += 1
        if self.counts_for_channel:
            self.channel.current_tick = getattr(self.channel, "current_tick", 0) + 1
            self.channel.remaining_ticks = max(0, getattr(self.channel, "remaining_ticks", 0) - 1)

        blueprint = getattr(self.instance, "effect_blueprint", None)
        if blueprint is not None and hasattr(blueprint, "execute_triggered_branches"):
            context = {
                "stack_multiplier": damage_stack_multiplier(self.instance),
                "owner_effect_key": self.effect_key,
                "owner_entity": self.holder,
            }
            blueprint.execute_triggered_branches(
                "on_tick",
                sim,
                self.source,
                getattr(self.channel, "target", None),
                context=context,
                ability=getattr(self.channel, "ability", None),
                tick_number=self.ticks_done,
            )

        # ability_cancel during the tick (e.g. a failed resource check) ended the channel; it already removed the
        # channel's effects. Resume the rotation on the caster's enemy target, as after any channel.
        if getattr(self.channel, "is_finished", False) or getattr(self.source, "active_channel", None) is not self.channel:
            self.channel.is_finished = True
            from src.swtorsim.abilities import cleanup_channel_effects
            cleanup_channel_effects(self.channel, sim)
            schedule_next_decision(self.source, getattr(self.source, "current_target", self.channel.target), sim)
            return

        ends_at = getattr(self.channel, "ends_at", None)
        if getattr(self.channel, "on_frames", False):
            # Tick k is due k intervals after the start (exact), and lands on its frame; it counts when its exact
            # time is within the channel's exact length, as without frames. The end is on a frame too, so a counted
            # tick never lands after it; a tick on the end's frame runs before the channel ends (ChannelEndEvent).
            offset = (self.ticks_done + 1) * self.interval
            if offset <= self.channel.duration + CHANNEL_END_MARGIN:
                self.schedule(sim, min(channel_frame_time(self.channel, offset), ends_at))
            return
        next_at = sim.current_time + self.interval
        if ends_at is not None and next_at <= ends_at + CHANNEL_END_MARGIN:
            self.schedule(sim, next_at)


class ChannelEndEvent(Event):
    """The channel's time is up: runs a tick of its effect that is due now, then ends the channel (successful)."""

    def __init__(self, channel):
        super().__init__(f"Channel End: {getattr(channel, 'name', 'Channel')}")
        self.channel = channel

    def resolve(self, sim):
        channel = self.channel
        caster = getattr(channel, "caster", None)
        if getattr(channel, "is_finished", False) or getattr(caster, "active_channel", None) is not channel:
            return  # clipped, cancelled or interrupted earlier
        for tick_event in list(getattr(channel, "tick_events", ())):
            if tick_event.due_at is not None and tick_event.due_at <= sim.current_time + CHANNEL_END_MARGIN:
                tick_event.run_early(sim)
                if getattr(channel, "is_finished", False):
                    return  # cancelled during that tick; the tick resumed the rotation
        if getattr(sim, "verbose", True):
            sim_log(sim, f"{channel.name} channel over.")
        from src.swtorsim.abilities import finish_channel
        finish_channel(channel, sim, successful=True, schedule_next=True)

class ChannelStopEvent(Event):
    """A channel step's ``stop`` policy ends its own channel (rotation.py :: parse_stop_policy, arm_channel_stop).

    Exact and free [choice: the user's call; stopping a channel in game is a key press with no cost]: at the stop time
    a tick due now lands first (as at a normal end), then the channel ends unsuccessfully through ``finish_channel``
    and the next decision runs. With ``rules`` the stop waits until they pass, checked every 0.1 s until the channel's
    own end. A channel already ended (clipped, cancelled, interrupted) makes this a no-op.
    """

    def __init__(self, channel, rules=None):
        super().__init__(f"Channel Stop: {getattr(channel, 'name', 'Channel')}")
        self.channel = channel
        self.rules = dict(rules or {})

    def resolve(self, sim):
        channel = self.channel
        caster = getattr(channel, "caster", None)
        if getattr(channel, "is_finished", False) or getattr(caster, "active_channel", None) is not channel:
            return
        if self.rules:
            from src.swtorsim.requirements import validate_all
            target = getattr(caster, "current_target", None) or getattr(channel, "target", None)
            if not validate_all(self.rules, caster, target, sim):
                next_at = sim.current_time + SERVER_FRAME
                ends_at = getattr(channel, "ends_at", None)
                if ends_at is None or next_at < ends_at - 1e-6:
                    sim.schedule_absolute(next_at, self)
                return
        for tick_event in list(getattr(channel, "tick_events", ())):
            if tick_event.due_at is not None and tick_event.due_at <= sim.current_time + CHANNEL_END_MARGIN:
                tick_event.run_early(sim)
                if getattr(channel, "is_finished", False):
                    return  # cancelled during that tick; the tick resumed the rotation
        channel.stopped_at = sim.current_time
        if getattr(sim, "verbose", True):
            sim_log(sim, f"{channel.name} channel stopped after {getattr(channel, 'current_tick', 0)} ticks.")
        from src.swtorsim.abilities import finish_channel
        finish_channel(channel, sim, successful=False, schedule_next=True)


class CastFinishEvent(Event):
    """Fired when an ability with a cast time finishes casting."""

    def __init__(self, caster, target, ability, entry_effect_ids):
        super().__init__(f"Cast Finish {getattr(ability, 'name', 'Ability')}")
        self.caster = caster
        self.target = target
        self.ability = ability
        self.entry_effect_ids = entry_effect_ids
        # Identifies the cast this event finishes: a cancelled cast's event must not complete a later cast of the
        # same ability that is still in flight.
        self.cast_started_at = getattr(caster, "active_cast_started_at", None)

    def resolve(self, sim):
        """Completes the cast if uninterrupted, executes entry effects, and dispatches ``on_ability_post_activate``."""
        # Safeguard: if cast was interrupted or cancelled (or this is the event of an earlier cast), abort
        if getattr(self.caster, "active_cast", None) is not self.ability:
            return
        if getattr(self.caster, "active_cast_started_at", None) != self.cast_started_at:
            return

        self.caster.active_cast = None
        self.caster.is_casting = False
        self.caster.cast_finished_at = sim.current_time  # a held press goes off now (unlocks.py)

        # Timed casts pay their resource cost on completion (cost modifiers evaluated now).
        # If the pool can no longer cover the cost, the cast fails without executing effects.
        resource = getattr(self.caster, "resource", None)
        if resource is not None and hasattr(self.caster, "calculate_resource_cost"):
            final_spend = self.caster.calculate_resource_cost(
                self.ability.name, getattr(self.ability, "energy_cost", 0.0), apply=True
            )
            if final_spend > 0.0:
                if not resource.spend(final_spend):
                    if getattr(sim, "verbose", True):
                        sim_log(sim, f"{self.caster.name} failed casting {self.ability.name} (insufficient resource)")
                    schedule_next_decision(self.caster, getattr(self.caster, "current_target", self.target), sim)
                    return
                if getattr(sim, "tracer", None) is not None:
                    sim.tracer.record_resource_change(
                        timestamp=sim.current_time,
                        entity_name=self.caster.name,
                        resource_type=getattr(resource, "pool_type", "Resource"),
                        current=resource.current,
                        delta=-final_spend,
                        reason=f"Cast {self.ability.name}",
                    )

        if getattr(sim, "verbose", True):
            sim_log(sim, f"{self.caster.name} finished casting {self.ability.name}")

        # A timed cast's cooldown starts when its bar finishes, not at the press [log] (user's Marksmanship dummy log,
        # 2026-12-24, docs/engine_mechanics.md 6.5). Set before the entry effects and post-activate, so what they do
        # to cooldowns applies to this one [choice].
        if hasattr(self.ability, "start_cooldown"):
            self.ability.start_cooldown(self.caster, sim.current_time)

        activation = object()
        prev_activation = getattr(sim, "current_activation", None) if sim is not None else None
        if sim is not None:
            sim.current_activation = activation
        try:
            for entry_id in self.entry_effect_ids:
                self.ability.execute_effect(entry_id, self.caster, self.target, sim)

            if sim is not None and hasattr(sim, "triggers") and getattr(self.ability, "fires_cast_events", True):
                sim.triggers.dispatch(
                    "on_ability_post_activate",
                    sim,
                    {
                        "caster": self.caster,
                        "target": self.target,
                        "enemy_target": self.target,
                        "ability_spec": getattr(self.ability, "fqn", None),
                        "tags": getattr(self.ability, "tags", ()),
                        "from_actor": 2,
                        "activation": activation,
                    },
                )
        finally:
            if sim is not None:
                sim.current_activation = prev_activation

        schedule_next_decision(self.caster, getattr(self.caster, "current_target", self.target), sim)

class ResourceTick(Event):
    """Passive resource regen tick.

    Fires every `regen_tick_base / (1 + Alacrity)` s (pool's base: 1.0 s), with
    Alacrity read at each tick. Each tick adds `rate x regen_tick_base`, so the rate per second
    stays `rate x (1 + Alacrity)`.
    """
    def __init__(self, player: "Player"):
        super().__init__(f"Resource Passive Tick")
        self.player = player

    @staticmethod
    def base_interval(player: "Player") -> float:
        """The pool's tick spacing at 0 Alacrity."""
        return float(getattr(getattr(player, "resource", None), "regen_tick_base", 1.0))

    @staticmethod
    def next_interval(player: "Player") -> float:
        """Seconds until the next tick at the player's current Alacrity."""
        alacrity_pct = player.stats.get("Alacrity", 0.0)
        return ResourceTick.base_interval(player) / (1.0 + alacrity_pct)

    def resolve(self, sim):
        """Generates one tick of resource and schedules the next tick."""
        old_val = getattr(self.player.resource, "current", 0.0)
        self.player.resource.tick_passive_regen(self.base_interval(self.player), 1.0, player=self.player) #generate
        if getattr(sim, "tracer", None) is not None:
            sim.tracer.record_resource_change(
                timestamp=sim.current_time,
                entity_name=self.player.name,
                resource_type=getattr(self.player.resource, "pool_type", "Resource"),
                current=self.player.resource.current,
                delta=self.player.resource.current - old_val,
                reason="Passive Regen Tick",
            )
        sim.schedule_relative(self.next_interval(self.player), self) #schedule next

class ResourceGainEvent(Event):
    """Represents one-time resource gain events."""

    def __init__(self, player, amount: float, source: str = "Resource Gain"):
        super().__init__("Resource Gain")
        self.player = player
        self.amount = float(amount)
        self.source = source

    def resolve(self, sim):
        """Adds the resource value to the resource pool and records trace telemetry."""
        if not hasattr(self.player, "resource") or self.player.resource is None:
            return
        old_val = getattr(self.player.resource, "current", 0.0)
        self.player.resource.generate(self.amount)
        new_val = getattr(self.player.resource, "current", 0.0)
        if getattr(sim, "tracer", None) is not None:
            # The amount actually gained (capped at the pool's max, or at 0 Heat when venting), same sign convention
            # as the requested amount: a Heat gain is a vent, so it lowers the value.
            pool_type = str(getattr(self.player.resource, "pool_type", "")).lower()
            gained = (old_val - new_val) if pool_type == "heat" else (new_val - old_val)
            sim.tracer.record_resource_change(
                timestamp=sim.current_time,
                entity_name=self.player.name,
                resource_type=getattr(self.player.resource, "pool_type", "Resource"),
                current=new_val,
                delta=gained,
                reason=self.source,
            )

class ChargeRestoreEvent(Event):
    """Represents a single charge restore event"""
    def __init__(self, caster: "Player", ability):
        super().__init__("Charge Restore")
        self.caster = caster
        self.ability = ability

    def resolve(self, sim):
        """Delegates charge restoration to the ability if this event is still active"""
        if self.ability.active_charge_event is not self:
            return

        self.ability.restore_charge(self.caster, sim, amount=1, from_timer=True)


class DelayedBranchEvent(Event):
    """Executes an ability branch after a delay (e.g. on_timer_expired secondary strikes)."""
    same_due_rank = 2  # an effect timer running out, as EffectExpire

    def __init__(self, branch, caster, target, ability=None, context=None):
        super().__init__(f"Delayed Branch: {getattr(ability, 'name', 'Ability')}")
        self.branch = branch
        self.caster = caster
        self.target = target
        self.ability = ability
        self.context = context or {}
        self.from_pre_combat = is_pre_combat_active(caster)

    def resolve(self, sim):
        """Executes the delayed branch if neither caster nor target is dead."""
        if getattr(self.target, "is_dead", False) or getattr(self.caster, "is_dead", False):
            return
        with _pre_combat_origin(self.caster, self.from_pre_combat):
            self.branch.execute(
                sim,
                self.caster,
                self.target,
                context=self.context,
                ability=self.ability,
            )

class ProjectileImpactEvent(Event):
    """Fired when an in-flight projectile arrives at its target, triggering on_travel_complete branches."""

    def __init__(self, effect, caster, target, ability=None, context=None):
        abl_name = getattr(ability, "name", "Ability")
        super().__init__(f"Projectile Impact: {abl_name}")
        self.effect = effect
        self.caster = caster
        self.target = target
        self.ability = ability
        self.context = context or {}
        self.from_pre_combat = is_pre_combat_active(caster)

    def resolve(self, sim):
        """Dispatches ``on_travel_complete`` branches on the projectile's effect."""
        if getattr(self.target, "is_dead", False) or getattr(self.caster, "is_dead", False):
            return
        if self.effect:
            with _pre_combat_origin(self.caster, self.from_pre_combat):
                self.effect.execute_triggered_branches(
                    "on_travel_complete",
                    sim,
                    self.caster,
                    self.target,
                    context=self.context,
                    ability=self.ability,
                )

