"""Ability, Effect, and Branch blueprint models, action handlers, and runtime Ability execution."""

import random
import json
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from pathlib import Path
from src.swtorsim.combat_math import accuracy_roll
from src.swtorsim.effects import damage_stack_multiplier, runs_side_by_side
from src.swtorsim.entities import Dummy, Player
from src.swtorsim.events import (
    ChargeRestoreEvent,
    DamageHit,
    HealHit,
    HitGroup,
    ResourceGainEvent,
    frame_ceil,
    is_pre_combat_active,
    start_combat,
)
from src.swtorsim.requirements import is_ally_of, is_enemy_of, owner_effect_stacks, validate_all
from src.swtorsim.engine import sim_log
from src.swtorsim.metrics import has_proper_effect_name
from src.swtorsim.unlocks import note_cooldown_reset, unlock_wait
from src.swtorsim.triggers import _LIFECYCLE_TRIGGERS, _collect_trigger_mods, effective_proc_chance



# --- Effect Data Structures & Execution ---


def _requires_friend(conditions) -> bool:
    """True when the conditions ask for a friend or party member (not negated)."""
    if isinstance(conditions, dict):
        if conditions.get("type") in ("is_friend", "is_party_member"):
            return not conditions.get("negated")
        return any(_requires_friend(value) for value in conditions.values())
    return isinstance(conditions, list) and any(_requires_friend(value) for value in conditions)


def _resolve_target_overrides(overrides, current_target, caster, context=None, conditions=None):
    """Resolves extracted target_overrides against caster, enemy_target, and trigger context.

    ``conditions``: those of the branch or effect. In a healing run an area that asks for a friend finds the ally."""
    if not overrides:
        return current_target
    if all(isinstance(o, dict) and o.get("type") == "companion" for o in overrides):
        return None  # there is no companion
    ally = getattr(caster, "ally", None)
    enemy_target = (
        (context or {}).get("enemy_target")
        or getattr(caster, "current_target", None)
        or current_target
    )
    if ally is not None and enemy_target is ally:  # the context of a friendly cast
        enemy_target = getattr(caster, "current_target", None)
    resolved = current_target
    for override in overrides:
        o_type = override.get("type") if isinstance(override, dict) else None
        if o_type == "caster":
            resolved = caster
        elif o_type in ("aoe_sphere", "aoe_cone"):
            if ally is not None and _requires_friend(conditions):
                resolved = ally
                continue
            if caster is not None:
                if is_pre_combat_active(caster):
                    # Sphere / cone AoEs cast during pre-combat (out of range of the dummy) hit 0 targets; every other
                    # pre-combat attack lands and can start the fight.
                    resolved = None
                    continue
            resolved = enemy_target
        elif o_type in ("enemies_list", "primary_target"):
            resolved = enemy_target
        elif o_type == "party_members":
            # In single-actor simulation, party members resolves to caster
            resolved = caster
        elif o_type == "trigger_target" and context and "target" in context:
            resolved = context["target"]
        elif o_type == "trigger_caster" and context and "caster" in context:
            resolved = context["caster"]
    return resolved

def damage_source_name(context, ability_name):
    """Breakdown label for a damage hit: the effect's display name when it has a real one
    (e.g. 'Radiation Burns'), else the parent ability name. Empty names and the extractor's
    auto-generated 'Parent_N' names for unnamed helper effects fall back to the ability."""
    ctx = context or {}
    eff = ctx.get("effect") or getattr(ctx.get("active_effect"), "effect_blueprint", None)
    name = getattr(eff, "name", None)
    if isinstance(name, str) and has_proper_effect_name(name):
        return name.strip()
    return ability_name


HIT_RESULTS = {"effResultOk", "effResultGlance", "effResultCrit"}
FAIL_RESULTS = {"effResultMiss", "effResultImmune", "effResultResisted"}


@dataclass(slots=True)
class Branch:
    """A conditional execution branch inside an Effect containing triggers, conditions, and actions."""

    index: int
    triggers: List[Dict[str, Any]] = field(default_factory=list)
    conditions: Optional[Dict[str, Any]] = None
    actions: List[Dict[str, Any]] = field(default_factory=list)
    target_overrides: List[Dict[str, Any]] = field(default_factory=list)
    run_if_none_ran: List[int] = field(default_factory=list)
    is_attack: bool = False

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Branch":
        """Hydrates a Branch blueprint from a parsed JSON dictionary."""
        return cls(
            index=data.get("index", 0),
            triggers=data.get("triggers", []),
            conditions=data.get("conditions"),
            actions=data.get("actions", []),
            target_overrides=data.get("target_overrides", []),
            run_if_none_ran=data.get("run_if_none_ran", []),
            is_attack=(
                bool(data["is_attack"])
                if "is_attack" in data
                else any(
                    isinstance(a, dict) and a.get("action_type") == "damage"
                    for a in data.get("actions", [])
                )
            ),
        )

    def execute(self, sim, caster, target, context=None, ability=None, proc_chance=None) -> tuple[bool, bool]:
        """Evaluates branch conditions and sequentially executes its actions.

        ``proc_chance`` (0-100) is rolled only after the conditions pass, so a branch whose
        conditions fail never draws from the RNG.

        Returns ``(branch_ran, branch_succeeded)``.
        """
        actual_target = _resolve_target_overrides(self.target_overrides, target, caster, context, self.conditions)
        if actual_target is None and self.target_overrides:
            return False, True

        if self.conditions:
            if not validate_all(self.conditions, caster, actual_target, sim=sim, context=context):
                return False, True

        if proc_chance is not None and proc_chance < 100.0 and random.random() * 100.0 > proc_chance:
            return False, True

        source_name = ability.name if ability else "Unknown"
        combat_outcomes: list[bool] = []
        crit_flags: list = []  # True / False / None (unknown), parallel to combat_outcomes

        # A branch whose damage action is followed by more actions (main + off-hand hits, or a hit followed by
        # call_effect etc.) resolves from one state: post-hit triggers (buff consumption, procs) wait until the
        # whole branch has run. A branch whose only damage action is its last action dispatches immediately.
        group = None
        previous_group = None
        if sim is not None:
            previous_group = getattr(sim, "hit_group", None)
            if any(a.get("action_type") == "damage" for a in self.actions[:-1]):
                group = HitGroup()
            if group is not None or previous_group is not None:
                sim.hit_group = group
        try:
            for action in self.actions:
                action_type = action.get("action_type")

                req = set(action.get("results") or ())
                if (action.get("combat_math_only", False) or req) and combat_outcomes:
                    agg = all if action.get("match_all", False) else any
                    hit = agg(combat_outcomes)
                    if req and req <= FAIL_RESULTS:
                        passed = not hit  # only when the attack failed
                    elif req == {"effResultCrit"}:
                        vals = [(f if f is not None else o)  # unknown crit: fall back to "hit"
                                for f, o in zip(crit_flags, combat_outcomes)]
                        passed = agg(vals)
                    else:
                        passed = hit  # any-hit gate
                    if not passed:
                        continue

                action_source = source_name
                if action_type in ("damage", "heal"):
                    action_source = damage_source_name(context, source_name)

                success = execute_single_action(
                    sim, caster, actual_target, action, action_source, ability=ability, context=context
                )

                if action_type == "damage":
                    combat_outcomes.append(bool(success))
                    crit_flags.append(getattr(success, "crit", None) if success else False)
                elif not success:
                    return True, False
        finally:
            if group is not None or previous_group is not None:
                sim.hit_group = previous_group
            if group is not None:
                group.seal(sim)

        branch_success = any(combat_outcomes) if combat_outcomes else True
        return True, branch_success


@dataclass(slots=True)
class Effect:
    """An ability or talent effect node containing branches, tags, stack limits, and timing metadata."""

    number: int
    entry: bool
    duration: float = 0.0
    tick_interval: float = 0.0
    eff_ignore_alacrity: bool = False
    is_passive: bool = False
    is_hidden: bool = False
    slot_type: Optional[str] = None
    name: Optional[str] = None
    icon: Optional[str] = None
    tags: List[str] = field(default_factory=list)
    branches: List[Any] = field(default_factory=list)
    stack_charge: Optional[Dict[str, Any]] = None
    conditions: Optional[Dict[str, Any]] = None
    target_overrides: List[Any] = field(default_factory=list)
    initializers: List[Dict[str, Any]] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Effect":
        """Hydrates an Effect blueprint from a parsed JSON dictionary."""
        initializers = list(data.get("initializers") or [])
        is_passive = any(
            init.get("initializer_type") == "eff_initializer__set_passive"
            and init.get("bools", {}).get("is_passive", False)
            for init in initializers
            if isinstance(init, dict)
        )

        raw_duration = data.get("duration")
        raw_tick = data.get("tick_interval")

        return cls(
            number=data["number"],
            entry=bool(data.get("entry", False)),
            duration=float(raw_duration) if raw_duration is not None else 0.0,
            tick_interval=float(raw_tick) if raw_tick is not None else 0.0,
            eff_ignore_alacrity=bool(data.get("effIgnoreAlacrity", False)),
            is_passive=is_passive,
            is_hidden=bool(data.get("is_hidden", False)),
            slot_type=data.get("slot_type"),
            name=data.get("name"),
            icon=data.get("icon"),
            tags=data.get("tags") or [],
            branches=[Branch.from_dict(b) for b in data.get("branches", [])],
            stack_charge=data.get("stack_charge"),
            conditions=data.get("conditions"),
            target_overrides=list(data.get("target_overrides") or []),
            initializers=initializers,
        )

    @property
    def is_persistent(self) -> bool:
        """True if the effect is a timed buff/debuff or permanent passive."""
        return self.duration > 0.0 or self.is_passive

    @property
    def is_instant(self) -> bool:
        """True if the effect evaluates immediately and does not live on an actor."""
        return not self.is_persistent

    def _starts_combat(self, sim, caster, effect_target) -> bool:
        """Whether applying this lasting effect puts the player in combat (events.py :: start_combat): a debuff-slot
        effect (``conSlotEffectNegative``) of the player on an enemy, hidden or not. Internal carriers
        (``conSlotEffectOther``: Dual Saber Throw, Shoulder Cannon missiles) do not; their damage does [log].
        Effects applied while the character loads never start the fight."""
        if sim is None or self.slot_type != "conSlotEffectNegative" or getattr(sim, "loading", False):
            return False
        return bool(getattr(caster, "is_player", False)) and is_enemy_of(effect_target, caster)

    def _gate_branch_ran(self, index, trigger_name, executed_branches, caster, target, sim, context) -> bool:
        """Whether the else-gated branch ``index`` counts as having run for this event.

        A branch that listens to the current trigger counts only if it ran in this event. A branch that listens to a
        different trigger can never run here (Suppressive Fire's cancel is ``on_apply``, its spend branch ``on_tick``),
        so it counts when its conditions pass: the else branch fires only when the gated branch could not run."""
        if index in executed_branches:
            return True
        gate = next((b for b in self.branches if getattr(b, "index", None) == index), None)
        if gate is None:
            return False
        triggers = getattr(gate, "triggers", None) or []
        if not triggers or any(t.get("trigger") == trigger_name for t in triggers):
            return False
        if not gate.conditions:
            return True
        gate_target = _resolve_target_overrides(gate.target_overrides, target, caster, context, gate.conditions)
        if gate_target is None and gate.target_overrides:
            return False
        return bool(validate_all(gate.conditions, caster, gate_target, sim=sim, context=context))

    def execute_triggered_branches(
        self,
        trigger_name: str,
        sim,
        caster,
        target,
        context=None,
        ability=None,
        include_untriggered: bool = False,
        tick_number: Optional[int] = None,
    ):
        """Executes branches matching trigger_name (and optionally untriggered branches)."""
        branch_context = dict(context) if context else {}
        branch_context.pop("proc_caller_tags", None)
        branch_context.pop("called_effect_tags", None)
        # A hit carries its own effect's tags (plus its ability's), never those of the effect that started it [log].
        branch_context["effect_tags"] = set(self.tags or ())
        branch_context["effect"] = self
        executed_branches = set()
        for branch in self.branches:
            triggers = getattr(branch, "triggers", [])
            proc_chance = None
            if not triggers:
                if not include_untriggered:
                    continue
            else:
                matched = False
                for t in triggers:
                    if t.get("trigger") != trigger_name:
                        continue
                    if trigger_name == "on_tick" and tick_number is not None:
                        t_num = t.get("tick_number") or 0
                        if t_num not in (0, tick_number):
                            continue
                    if trigger_name in ("on_stack_charge_increased", "on_stack_charge_decreased"):
                        ints = t.get("ints") or {}
                        req_count = ints.get("count") if "count" in ints else t.get("count")
                        if req_count is not None and int(req_count) > 0:
                            # The owner effect's live stacks: on the modify_stack_charge path the context's
                            # current_stacks is copied from the calling branch.
                            current_stacks = owner_effect_stacks(branch_context)
                            if current_stacks is None:
                                current_stacks = branch_context.get("current_stacks")
                            if current_stacks is not None and int(current_stacks) < int(req_count):
                                continue
                    if trigger_name == "on_channeling_ended":
                        bools = t.get("bools") or {}
                        if "is_successful" in bools and "is_successful" in branch_context:
                            if bools["is_successful"] != branch_context["is_successful"]:
                                continue
                    if trigger_name in _LIFECYCLE_TRIGGERS:
                        # The TriggerManager never dispatches lifecycle triggers, so their proc chance is
                        # honored here (Deathmark's 50% stack refund, Forked Darkness' 25% per DoT tick).
                        proc_chance = (t.get("floats") or {}).get("proc_chance_percent")
                        if proc_chance is not None:
                            # Stat 228 bonuses, matched as on the bus: trigger tags + the owning effect's tags.
                            _, proc_chance_mods = _collect_trigger_mods(caster)
                            proc_chance = effective_proc_chance(
                                proc_chance,
                                proc_chance_mods,
                                getattr(ability, "fqn", None),
                                set(t.get("tags") or ()) | set(self.tags or ()),
                            )
                    matched = True
                    break
                if not matched:
                    continue

            if branch.run_if_none_ran and any(
                self._gate_branch_ran(b, trigger_name, executed_branches, caster, target, sim, branch_context)
                for b in branch.run_if_none_ran
            ):
                continue

            ran, success = branch.execute(
                sim, caster, target, context=branch_context, ability=ability, proc_chance=proc_chance
            )
            if ran:
                executed_branches.add(branch.index)


    def schedule_timer_branches(self, sim, caster, target, context=None, ability=None, active_effect=None):
        """Arms the effect's on_timer_expired branches.

        A lasting effect with ``effStackLimit = 1`` (``stack_charge["nr_occurances"] == 1``) runs them when that
        instance runs out (events.py :: run_timer_expired_branches): the delay in the data is the effect's duration,
        so they follow its Alacrity-scaled end, and a refresh, which replaces the instance, leaves one pending run
        [log: Ataru Form_2]. Effects without ``effStackLimit = 1`` (e.g. Shoulder Cannon_2, Thrash, Voltaic Slash)
        do not replace the earlier instance's timer, so each application schedules its own DelayedBranchEvent at the
        effect's (Alacrity-scaled) duration. Instant effects also use DelayedBranchEvent at their raw delay."""
        if sim is None:
            return
        branch_context = dict(context) if context else {}
        branch_context.pop("proc_caller_tags", None)
        branch_context.pop("called_effect_tags", None)
        # A hit carries its own effect's tags (plus its ability's), never those of the effect that started it [log].
        branch_context["effect_tags"] = set(self.tags or ())
        branch_context["effect"] = self

        single_instance = int((self.stack_charge or {}).get("nr_occurances", 0) or 0) == 1
        if active_effect is not None and single_instance:
            if any(
                t.get("trigger") == "on_timer_expired"
                for b in self.branches
                for t in getattr(b, "triggers", [])
            ):
                active_effect.timer_expired = {
                    "caster": caster,
                    "ability": ability,
                    "context": branch_context,
                    "pre_combat": is_pre_combat_active(caster),
                }
            return

        for branch in self.branches:
            triggers = getattr(branch, "triggers", [])
            for t in triggers:
                if t.get("trigger") == "on_timer_expired":
                    delay = (
                        float(getattr(active_effect, "duration", 0.0) or 0.0)
                        if active_effect is not None
                        else 0.0
                    ) or float(t.get("delay", 0.0) or 0.0)
                    if delay > 0.0:
                        from src.swtorsim.events import DelayedBranchEvent, frame_ceil

                        timer = DelayedBranchEvent(
                            branch,
                            caster,
                            target,
                            ability=ability,
                            context=branch_context,
                        )
                        if getattr(sim, "frame_timing", False):
                            timer.exact_due = sim.current_time + delay
                            delay = frame_ceil(delay)  # an effect timer lands on its frame, like EffectExpire
                        sim.schedule_relative(delay, timer)
                    break

    def _announce_passed_on_tags(self, sim, caster, effect_target, ability, context) -> None:
        """Announces the calling proc's tags when this called effect fails its own conditions.

        Mind Trap broken by a hit calls Sapped Mind, which never starts (nobody has Insulation), yet Gyroscopic
        Alignment Jets restarts as if it received Mind Trap's sleep tag; it does not when Mind Trap runs out [log: 2 of 2
        breaks, 2027-01-02]. That the failed call is the cause is inferred. This effect's own tags are not announced:
        nothing was received, and no log shows it. Without passed-on tags (any call not made by a bus proc) this does
        nothing."""
        passed_on = frozenset((context or {}).get("called_effect_tags") or ())
        if not passed_on or ability is None or effect_target is None or not hasattr(sim, "triggers"):
            return
        if hasattr(effect_target, "is_immune_to_effect") and effect_target.is_immune_to_effect(self):
            return
        sim.triggers.dispatch("on_effect_received", sim, {
            "caster": caster or effect_target,
            "target": effect_target,
            "tags": passed_on,
            "effect_tags": passed_on,
            "ability_spec": getattr(ability, "fqn", None),
            "include_effect_refreshes": False,
        })

    def execute(self, sim, caster, target, context=None, ability=None):
        """Resolves an effect: routes persistent effects to actor, or resolves instant branches."""
        effect_target = _resolve_target_overrides(self.target_overrides, target, caster, context, self.conditions)
        if effect_target is None and self.target_overrides:
            return
        if not self.target_overrides:
            has_caster_trigger = any(
                t.get("trigger") in ("on_damage_dealt", "on_ability_activate")
                # Retaliation buffs (Cloak of Pain, Rebuke): the owner takes the hit and the branch answers the
                # attacker (trigger_caster), so the owner is the caster even if the ability is tagged aggressive.
                or (
                    t.get("trigger") == "on_damage_taken"
                    and any(o.get("type") == "trigger_caster" for o in (getattr(b, "target_overrides", None) or []))
                )
                for b in self.branches
                for t in getattr(b, "triggers", [])
            )
            if has_caster_trigger:
                effect_target = caster

        if self.conditions:
            if not validate_all(self.conditions, caster, effect_target, sim=sim, context=context):
                self._announce_passed_on_tags(sim, caster, effect_target, ability, context)
                return

        if hasattr(effect_target, "is_immune_to_effect") and effect_target.is_immune_to_effect(self):
            return

        if self.is_persistent:
            parent_fqn = (
                getattr(getattr(ability, "blueprint", None), "fqn", None)
                or getattr(ability, "fqn", None)
                or getattr(ability, "name", "")
            )
            canonical_id = (
                f"{parent_fqn}:{self.number}"
                if parent_fqn and self.number is not None
                else (self.name or str(id(self)))
            )
            existing = effect_target.effects.get(canonical_id)
            was_refreshed = (
                existing is not None
                and not getattr(existing, "is_expired", False)
                and not runs_side_by_side(self, existing)
            )
            old_stacks = getattr(existing, "stacks", 0) if was_refreshed else 0
            called_tags = frozenset((context or {}).get("called_effect_tags") or ())
            if self._starts_combat(sim, caster, effect_target):
                start_combat(sim, caster, effect_target)
            effect_key, effect_instance, duration = effect_target.apply_effect(
                sim, ability, self, caster, extra_dispatch_tags=called_tags
            )
            if caster is not None and getattr(caster, "active_channel", None) is not None:
                active_chan = caster.active_channel
                if getattr(active_chan, "ability", None) is ability or getattr(ability, "fqn", None) == getattr(getattr(active_chan, "ability", None), "fqn", None):
                    if hasattr(active_chan, "attached_effects"):
                        active_chan.attached_effects.append((effect_target, effect_key, effect_instance))
            cur_stacks = getattr(effect_instance, "stacks", 1)
            stack_increased = was_refreshed and (cur_stacks > old_stacks)

            branch_ctx = dict(context) if context else {}
            branch_ctx["stack_multiplier"] = damage_stack_multiplier(effect_instance)
            branch_ctx["current_stacks"] = cur_stacks
            branch_ctx["active_effect"] = effect_instance
            branch_ctx["owner_effect_key"] = effect_key
            branch_ctx["owner_entity"] = effect_target
            branch_ctx["effect"] = self

            self.execute_triggered_branches(
                "on_refresh" if was_refreshed else "on_apply",
                sim,
                caster,
                effect_target,
                context=branch_ctx,
                ability=ability,
                include_untriggered=False,
            )
            if stack_increased:
                self.execute_triggered_branches(
                    "on_stack_charge_increased",
                    sim,
                    caster,
                    effect_target,
                    context=branch_ctx,
                    ability=ability,
                    include_untriggered=False,
                )
            self.schedule_timer_branches(
                sim, caster, effect_target, context=branch_ctx, ability=ability, active_effect=effect_instance
            )
            return

        # An instant effect never reaches Entity.apply_effect, which is where lasting effects are announced. Announce it
        # the same way, so listeners keyed on its tags hear it: Tactical Advantage / Upper Hand gain a stack when an
        # instant `ta_granter` / `uh_granter` effect (Corrosive Return, Fatality, Lethal Strike, ...) is received.
        if sim is not None and ability is not None and effect_target is not None and hasattr(sim, "triggers"):
            dispatch_tags = frozenset(self.tags) | frozenset((context or {}).get("called_effect_tags") or ())
            eff_ctx = {
                "caster": caster or effect_target,
                "target": effect_target,
                "tags": dispatch_tags,
                "effect_tags": dispatch_tags,
                "ability_spec": getattr(ability, "fqn", None),
                "include_effect_refreshes": False,
            }
            sim.triggers.dispatch("on_effect_applied", sim, eff_ctx)
            sim.triggers.dispatch("on_effect_received", sim, eff_ctx)

        self.execute_triggered_branches(
            "on_apply",
            sim,
            caster,
            effect_target,
            context=context,
            ability=ability,
            include_untriggered=True,
        )
        self.schedule_timer_branches(sim, caster, effect_target, context=context, ability=ability)


# ablTargetRule values (as emitted by the extractor) that never aim an ability at the enemy.
_NON_HOSTILE_TARGET_RULES = frozenset(
    {"self", "friendly", "friendly_dead", "companion", "grouped", "ground_self", "cover_object"}
)
# Branch triggers that run as part of the cast itself (applying, ticking, ending the cast's own effects). Any other
# trigger listens for a later event (on_damage_dealt, on_damage_taken, ...). Used by Ability._reaches_past_caster_at_cast.
_CAST_TIME_TRIGGERS = frozenset(
    {"on_apply", "on_refresh", "on_pre_remove", "on_tick", "on_timer_expired", "on_stack_charge_increased"}
)


@dataclass(slots=True)
class AbilityBlueprint:
    """Immutable parsed representation of an active ability, passive ability, or talent JSON blueprint."""

    fqn: str
    name: str
    type: str  # "active" or "passive"
    energy_cost: float
    base_gcd: float
    cooldown: float
    triggers_gcd: bool = False
    tags: List[str] = field(default_factory=list)
    icon: Optional[str] = None
    max_charges: Optional[int] = None
    abl_ignore_alacrity: bool = False
    activation: Optional[Dict[str, Any]] = None
    conditions: Optional[Dict[str, Any]] = None
    stat_changes: List[Dict[str, Any]] = field(default_factory=list)
    effects: Dict[int, Effect] = field(default_factory=dict)
    entry_effect_ids: List[int] = field(default_factory=list)
    file_path: Optional[Path] = None
    target_rule: Optional[str] = None  # extracted ablTargetRule ("attackable", "friendly", "self", ...); None in older data
    min_range: Optional[float] = None  # extracted ablMinRange, decameters (1.0 = 10 m)
    max_range: Optional[float] = None  # extracted ablMaxRange, decameters (1.0 = 10 m)
    # False only for engine-made abilities that are not abilities in the game (Leave Cover): their cast does not
    # dispatch on_ability_activate / on_ability_post_activate.
    fires_cast_events: bool = True

    @classmethod
    def from_dict(cls, data: Dict[str, Any], file_path: Optional[Path] = None) -> "AbilityBlueprint":
        """Constructs an AbilityBlueprint from a parsed ability or talent JSON dictionary."""
        effects_map: Dict[int, Effect] = {}
        entry_ids: List[int] = []

        for eff_data in data.get("effects") or []:
            effect = Effect.from_dict(eff_data)
            effects_map[effect.number] = effect
            if effect.entry:
                entry_ids.append(effect.number)

        # 1. Default missing type to "passive"
        ability_type = data.get("type") or "passive"

        raw_cost = data.get("energy_cost")
        raw_gcd = data.get("base_gcd")
        raw_cd = data.get("cooldown")
        raw_charges = data.get("max_charges")

        # 2. Derive base_gcd and triggers_gcd correctly based on ability_type
        if raw_gcd is not None:
            base_gcd = float(raw_gcd)
        else:
            base_gcd = 1.5 if ability_type == "active" else 0.0

        if "triggers_gcd" in data:
            triggers_gcd = bool(data["triggers_gcd"])
        else:
            triggers_gcd = (ability_type == "active")

        return cls(
            fqn=data.get("fqn") or "",
            name=data.get("name") or "Unknown Ability",
            type=ability_type,
            energy_cost=float(raw_cost) if raw_cost is not None else 0.0,
            base_gcd=base_gcd,
            cooldown=float(raw_cd) if raw_cd is not None else 0.0,
            triggers_gcd=triggers_gcd,
            tags=data.get("tags") or [],
            icon=data.get("icon"),
            max_charges=int(raw_charges) if raw_charges is not None else None,
            abl_ignore_alacrity=bool(data.get("ablIgnoreAlacrity", False)),
            activation=data.get("activation"),
            conditions=data.get("conditions"),
            stat_changes=list(data.get("stat_changes") or []),
            effects=effects_map,
            entry_effect_ids=entry_ids,
            file_path=file_path,
            target_rule=data.get("target_rule"),
            min_range=float(data["min_range"]) if data.get("min_range") is not None else None,
            max_range=float(data["max_range"]) if data.get("max_range") is not None else None,
            fires_cast_events=data.get("fires_cast_events") is not False,
        )

    @classmethod
    def from_file(cls, filepath: Path) -> "AbilityBlueprint":
        """Loads and parses an AbilityBlueprint directly from a JSON file path."""
        with filepath.open("r", encoding="utf-8") as f:
            return cls.from_dict(json.load(f), file_path=filepath)
# --- Action Handlers ---

NOOP_ACTION_TYPES = frozenset(
    {
        "ballistic_impulse",
        "ballistic_to_caster",
        "teleport_to_target",
        "dive_to_point",
        "swap_caster_position_with_target",
        "stun",
        "mark_as_neutralized",
        "taunt",
        "taunt_damage_reduce",
        "ability_interrupt",
        "ability_activate",
        "set_posture",
        "revive",
        "summon_pet",
        "execute_hydra_hook",
        "custom",
        "modify_stat",
        "modify_meta_stat",
        "apply_conditional_stat_mod",
        "apply_conditional_meta_stat_mod",
        "regen_health",
        "spend_health",
        "absorb_damage",  # the live effect holds the size of its bubble (effects.py :: ActiveEffect.absorb_pool)
        "reflect_damage",
        "redirect_damage",
        "grant_temporary_ability_package",
        "god_damage",
        "insta_kill",
    }
)


def execute_single_action(sim, caster, target, action, source_name, ability=None, context=None):
    """Calls the appropriate function for the action type."""
    if not validate_all(action.get("conditions", {}), caster, target, sim=sim, context=context):
        return False
    if "chance" in action and random.random() > action["chance"]:
        return False

    action_type = action.get("action_type")
    delay = action.get("delay", 0.0)

    if action_type == "damage":
        return handle_damage_action(sim, caster, target, action, source_name, delay, ability=ability, context=context)
    elif action_type == "heal":
        handle_heal_action(sim, caster, target, action, source_name, delay, ability=ability, context=context)
    elif action_type in (
        "resource_gain",
        "energy_recovery",
        "regen_force",
        "regen_energy",
        "restore_action_points",
    ):
        handle_resource_gain_action(
            sim,
            caster,
            action,
            delay,
            ability=ability,
            source_name=source_name,
            context=context,
        )
    elif action_type in ("spend_energy", "spend_force"):
        handle_resource_spend_action(
            caster,
            action,
            sim=sim,
            source_name=source_name,
            ability=ability,
            context=context,
        )
    elif action_type in ("cooldown_mod", "modify_cooldown", "modify_recharge_time"):
        handle_cooldown_modification(sim, caster, action)
    elif action_type in ("grant_charge", "modify_ability_stack_charge"):
        handle_restore_charge(sim, caster, action)
    elif action_type == "modify_stack_charge":
        handle_modify_stack_charge(sim, caster, target, action, context=context)
    elif action_type == "set_effect_stack_charge":
        handle_set_effect_stack_charge(sim, caster, target, action, ability=ability, context=context)
    elif action_type in ("buff_remove", "remove_effect", "dispel"):
        handle_buff_remove_action(sim, caster, target, action, ability=ability, context=context)
    elif action_type == "ability_deactivate":
        handle_ability_deactivate(sim, caster, action, ability=ability, context=context)
    elif action_type == "execute_ability":
        handle_execute_ability(sim, caster, target, action)
    elif action_type == "invoke_projectile":
        handle_invoke_projectile(sim, caster, target, action, ability=ability, context=context)
    elif action_type == "reset_timer":
        handle_reset_timer(sim, caster, target, action, ability=ability, context=context)
    elif action_type == "modify_active_duration":
        handle_modify_active_duration(sim, caster, target, action, ability=ability, context=context)
    elif action_type == "take_cover":
        handle_take_cover(caster, target, action, is_portable=False)
    elif action_type == "take_portable_cover":
        handle_take_cover(caster, target, action, is_portable=True)
    elif action_type == "leave_cover":
        handle_leave_cover(caster, target, action)
    elif action_type == "become_stealthed":
        handle_become_stealthed(caster, target, action)
    elif action_type == "enter_combat":
        handle_enter_combat(caster, target, action, sim=sim)
    elif action_type == "exit_combat":
        handle_exit_combat(caster, target, action, sim=sim)
    elif action_type == "ability_cancel":
        handle_ability_cancel(caster, target, action)
    elif action_type == "cooldown":
        handle_cooldown_action(sim, caster, action, ability=ability, context=context)
    elif action_type == "global_cooldown":
        handle_global_cooldown(sim, caster, action)
    elif action_type == "custom":
        handle_custom_action(sim, caster, target, action, context=context)
    elif action_type == "grant_immunity":
        handle_grant_immunity(sim, caster, target, action, context=context)
    elif action_type == "call_effect":
        if ability and "effect" in action:
            to_act = str(action.get("to_actor", "")).lower()
            call_target = caster if to_act in ("caster", "self", "2") else target
            call_ctx = context
            if context and ("proc_caller_tags" in context or "called_effect_tags" in context):
                call_ctx = {
                    k: v for k, v in context.items()
                    if k not in ("proc_caller_tags", "called_effect_tags")
                }
                caller_tags = context.get("proc_caller_tags")
                if caller_tags:
                    call_ctx["called_effect_tags"] = frozenset(caller_tags)
            ability.execute_effect(action["effect"], caster, call_target, sim, context=call_ctx)
    elif action_type in NOOP_ACTION_TYPES:
        pass
    else:
        raise ValueError(
            f"CRITICAL ENGINE ERROR: Unrecognized action_type '{action_type}' "
            f"triggered by '{source_name}'. Please check your JSON blueprints."
        )
    return True


def _find_target_abilities(caster, action):
    """Resolves target Ability instances from caster.ability_db using legacy or extracted action keys."""
    ability_db = getattr(caster, "ability_db", {})
    if not ability_db:
        return []

    ints = action.get("ints") or {}
    strings = action.get("strings") or {}
    spec = action.get("target_ability") or action.get("ability_spec") or ints.get("ability_spec")

    tag_set = set(action.get("target_tags") or []) | set(action.get("tags") or [])
    for k in ("tag", "tags"):
        val = strings.get(k)
        if val:
            tag_set.update(t.strip() for t in val.split(",") if t.strip())

    matched = []
    seen_ids = set()
    base_stem = str(spec).split(".")[-1] if spec else ""
    for key, abl in ability_db.items():
        if id(abl) in seen_ids:
            continue
        if spec and spec != 0:
            abl_fqn = getattr(abl, "fqn", "") or ""
            from src.swtorsim.settings import is_stem_matching_enabled
            if (
                key == spec
                or abl_fqn == spec
                or getattr(abl, "name", None) == spec
                or (is_stem_matching_enabled() and base_stem and abl_fqn.endswith(f".{base_stem}_plus"))
            ):
                matched.append(abl)
                seen_ids.add(id(abl))
                continue
        if tag_set and (tag_set & set(getattr(abl, "tags", ()))):
            matched.append(abl)
            seen_ids.add(id(abl))
    return matched

class HitResult:
    """Truthy when the attack landed. crit is None when unknown (delayed hit)."""
    __slots__ = ("hit", "crit")
    def __init__(self, hit: bool, crit=None):
        self.hit = hit
        self.crit = crit
    def __bool__(self):
        return self.hit

def handle_damage_action(sim, caster, target, action, source_name, delay, ability=None, context=None):
    """Rolls accuracy then schedules or executes the hit (accounting for flurry multi-blow actions)."""
    hand = action.get("hand", "main")
    if hand == "off" and getattr(caster, "stats", {}).get("Off_hand_max", 0) <= 0:
        return True
    # A weapon hit on an effect tick (Ravage, Mad Dash, Blade Barrage, Blade Blitz) is a direct hit unless the effect is
    # tagged as periodic damage: it fires melee / ranged hit triggers such as Deadly Saber.
    is_periodic = (bool((context or {}).get("is_periodic", False)) and "hand" not in action) or any(
        t.endswith(".periodic_damage") or t == "tag.abl.debuff.damage_over_time"
        for t in (context or {}).get("effect_tags", ())
    )

    flurry_count = int(action.get("flurry_max") or action.get("flurry_min") or 1)
    if flurry_count < 1:
        flurry_count = 1

    combined_tags = (
        set(action.get("tags") or ())
        | set(getattr(ability, "tags", ()) or ())
        | set((context or {}).get("effect_tags") or ())
    )
    from_proc = getattr(ability, "type", "active") == "passive"
    action_data = dict(action)
    action_data["is_periodic"] = is_periodic

    # Resolve canonical attack_type (1 Melee, 2 Ranged, 3 Force, 4 Tech) and spell_type (1 Weapon, 2 Tech, 3 Force)
    ability_fqn = getattr(ability, "fqn", "") or ""
    tags_str = " ".join(str(t).lower() for t in combined_tags)

    if "hand" in action:
        action_data.setdefault("spell_type", 1)
        slots = set(str(s) for s in (action.get("slots") or ()))
        if slots & {"2", "4"}:
            action_data["attack_type"] = 2
        elif slots & {"3", "5"}:
            action_data["attack_type"] = 1
        elif "attack_type" not in action_data or action_data["attack_type"] == 1:
            is_ranged = (
                "ranged_attack" in tags_str
                or "ranged_ability" in tags_str
                or any(cls in ability_fqn.lower() for cls in (".agent.", ".smuggler.", ".bounty_hunter.", ".trooper."))
            )
            action_data["attack_type"] = 2 if is_ranged else 1
    else:
        # Spell damage: the game's effParam_SpellType decides, 2 = Tech, 3 = Force (the extractor writes
        # it on every spell damage action, with attack_type 4 / 3 to match).
        if action.get("spell_type") == 2 or action.get("attack_type") == 4:
            action_data["attack_type"] = 4
            action_data["spell_type"] = 2
        else:
            action_data["attack_type"] = 3
            action_data["spell_type"] = 3

    stack_mult = (context or {}).get("stack_multiplier", 1)

    base_coeff = float(action.get("coeff", 0.0) or 0.0) * stack_mult
    base_shp_min = float(action.get("shp_min", 0.0) or 0.0) * stack_mult
    base_shp_max = float(action.get("shp_max", 0.0) or 0.0) * stack_mult
    raw_amp = float(action.get("amp", 0.0) or 0.0)

    if flurry_count > 1:
        action_data["coeff"] = base_coeff / flurry_count
        action_data["shp_min"] = base_shp_min / flurry_count
        action_data["shp_max"] = base_shp_max / flurry_count
        action_data["amp"] = ((1.0 + raw_amp) / flurry_count) - 1.0
    else:
        action_data["coeff"] = base_coeff
        action_data["shp_min"] = base_shp_min
        action_data["shp_max"] = base_shp_max

    hit_any = False
    crit_any = False
    crit_known = True
    group = getattr(sim, "hit_group", None)
    for i in range(flurry_count):
        if not accuracy_roll(
            caster,
            hand=hand,
            attack_type=action_data.get("attack_type", 1),
            ability_fqn=getattr(ability, "fqn", None),
            action_tags=combined_tags,
            target=target,
        ):
            continue
        hit_any = True
        hit_event = DamageHit(
            caster,
            target,
            action_data,
            source_name,
            tags=combined_tags,
            from_proc=from_proc,
            ability_fqn=getattr(ability, "fqn", None),
            group=group,
        )
        if delay > 0.0:
            if group is not None:
                group.hit_scheduled()
                hit_event.counted = True
            sim.schedule_relative(delay, hit_event)
            crit_known = False
        else:
            hit_event.resolve(sim)
            crit_any = crit_any or hit_event.is_crit

    return HitResult(hit_any, crit_any if (crit_known or crit_any) else None)



def handle_heal_action(sim, caster, target, action, source_name, delay, ability=None, context=None):
    """Schedules or executes a heal on the player, or on the ally of a healing run. Nobody else can be healed.

    Nothing happens while the character is loaded: its passives are applied then, not cast."""
    if (target is not caster and not is_ally_of(target, caster)) or getattr(sim, "loading", False):
        return
    ctx = context or {}
    heal = HealHit(
        caster,
        target,
        action,
        source_name,
        tags=set(action.get("tags") or ()) | set(getattr(ability, "tags", ()) or ()) | set(ctx.get("effect_tags") or ()),
        ability_fqn=getattr(ability, "fqn", None),
        stack_multiplier=ctx.get("stack_multiplier", 1),
        is_periodic=bool(ctx.get("is_periodic", False)),
    )
    if delay > 0.0:
        sim.schedule_relative(delay, heal)
    else:
        heal.resolve(sim)


def handle_resource_gain_action(
    sim,
    caster,
    action,
    delay: float = 0.0,
    ability: Any = None,
    source_name: str = "",
    context: Optional[dict[str, Any]] = None,
):
    """Schedules or executes the resource gain event (legacy & extracted schemas)."""
    floats = action.get("floats") or {}
    flat = (
        action.get("value")
        or action.get("max")
        or action.get("min")
        or floats.get("amount")
        or floats.get("amount_max")
        or floats.get("amount_min")
        or 0.0
    )
    pct = (
        action.get("percent")
        or floats.get("amount_percent")
        or floats.get("amount_percent_of_max")
        or 0.0
    )
    max_res = getattr(getattr(caster, "resource", None), "max_value", 0.0) or 0.0
    regen = float(flat) + float(pct) * float(max_res)
    if regen <= 0.0:
        return
    # Evaluate action resource restore modifiers
    pct_bonus = 0.0
    flat_bonus = 0.0
    if hasattr(caster, "effects"):
        pool_type = getattr(getattr(caster, "resource", None), "pool_type", "").lower()
        is_ap = pool_type in ("rage", "focus")
        is_force = pool_type in ("force",)
        is_tech = pool_type in ("energy", "heat", "ammo")

        abl_fqn = getattr(ability, "fqn", None)
        abl_tags = getattr(ability, "tags", frozenset()) or frozenset()
        if not isinstance(abl_tags, frozenset):
            abl_tags = frozenset(abl_tags)

        for eff in caster.effects.values():
            if getattr(eff, "is_expired", False):
                continue
            getter = getattr(eff, "get_effective_modifiers", None)
            eff_mods = getter() if getter is not None else getattr(eff, "modifiers", [])
            for mod in eff_mods:
                stat = str(mod.stat)
                val = float(mod.value)

                if is_ap:
                    if stat in ("91", "STAT_eff_action_restore_action_points_modifier_percentage"):
                        if not mod.targets or mod.applies_to(ability_fqn=abl_fqn, ability_tags=abl_tags):
                            pct_bonus += val
                    elif stat in ("90", "STAT_eff_action_restore_action_points_modifier_fixed"):
                        if not mod.targets or mod.applies_to(ability_fqn=abl_fqn, ability_tags=abl_tags):
                            flat_bonus += val

                elif is_force:
                    if stat in ("93", "STAT_eff_action_restore_force_modifier_percentage"):
                        if not mod.targets or mod.applies_to(ability_fqn=abl_fqn, ability_tags=abl_tags):
                            pct_bonus += val
                    elif stat in ("92", "STAT_eff_action_restore_force_modifier_fixed"):
                        if not mod.targets or mod.applies_to(ability_fqn=abl_fqn, ability_tags=abl_tags):
                            flat_bonus += val

                elif is_tech:
                    if stat in ("95", "STAT_eff_action_restore_energy_modifier_percentage"):
                        if not mod.targets or mod.applies_to(ability_fqn=abl_fqn, ability_tags=abl_tags):
                            pct_bonus += val
                    elif stat in ("94", "STAT_eff_action_restore_energy_modifier_fixed"):
                        if not mod.targets or mod.applies_to(ability_fqn=abl_fqn, ability_tags=abl_tags):
                            flat_bonus += val

    regen = max(0.0, (regen * (1.0 + pct_bonus)) + flat_bonus)
    if regen <= 0.0:
        return

    # Determine descriptive reason for telemetry / logs
    if context and context.get("is_proc"):
        raw_key = str(context.get("owner_effect_key") or "")
        clean_key = raw_key.rsplit("_", 1)[0] if ("_" in raw_key and raw_key.rsplit("_", 1)[1].isdigit()) else raw_key
        origin = (
            getattr(ability, "name", None)
            or clean_key
            or source_name
            or "Proc"
        )
        reason = f"Proc: {origin}"
    elif context and context.get("owner_effect_key"):
        raw_key = str(context["owner_effect_key"])
        origin = raw_key.rsplit("_", 1)[0] if ("_" in raw_key and raw_key.rsplit("_", 1)[1].isdigit()) else raw_key
        reason = f"Proc: {origin}"
    else:
        origin = (
            source_name
            or getattr(ability, "name", None)
            or (getattr(context.get("effect"), "name", None) if context else None)
            or "Resource Gain"
        )
        reason = f"{origin}"

    gain_event = ResourceGainEvent(caster, regen, source=reason)
    if delay > 0.0:
        sim.schedule_relative(delay, gain_event)
    else:
        gain_event.resolve(sim)


def handle_resource_spend_action(
    caster,
    action,
    sim=None,
    source_name: str = "",
    ability: Any = None,
    context: Optional[dict[str, Any]] = None,
):
    """Spends resources for extracted spend_energy / spend_force actions."""
    resource = getattr(caster, "resource", None)
    if resource is None:
        return
    floats = action.get("floats") or {}
    flat = floats.get("amount", 0.0)
    pct_max = floats.get("amount_percent_of_max", 0.0)
    pct_cur = floats.get("amount_percent_of_current", 0.0)
    spend = (
        float(flat)
        + float(pct_max) * float(getattr(resource, "max_value", 0.0))
        + float(pct_cur) * float(getattr(resource, "current_value", 0.0))
    )
    if spend > 0.0:
        resource.spend(spend)
        if sim is not None and getattr(sim, "tracer", None) is not None:
            if context and context.get("is_proc"):
                raw_key = str(context.get("owner_effect_key") or "")
                clean_key = raw_key.rsplit("_", 1)[0] if ("_" in raw_key and raw_key.rsplit("_", 1)[1].isdigit()) else raw_key
                origin = (
                    getattr(ability, "name", None)
                    or clean_key
                    or source_name
                    or "Proc"
                )
                reason = f"Proc Spend: {origin}"
            else:
                origin = source_name or getattr(ability, "name", None) or "Resource Spend"
                reason = f"Spend: {origin}"
            sim.tracer.record_resource_change(
                timestamp=sim.current_time,
                entity_name=caster.name,
                resource_type=getattr(resource, "pool_type", "Resource"),
                current=resource.current,
                delta=-spend,
                reason=reason,
            )


def handle_cooldown_modification(sim, caster, action):
    """Applies cooldown or recharge reductions/resets to targeted abilities."""
    cooldown_dict = getattr(caster, "cooldowns", {})
    floats = action.get("floats") or {}
    bools = action.get("bools") or {}
    action_type = action.get("action_type")
    is_pct = bool(bools.get("is_percentage", False))
    amount = float(action.get("value", floats.get("amount", 0.0)))
    is_reset = bool(action.get("reset", False)) or (is_pct and amount <= -1.0)

    for abl in _find_target_abilities(caster, action):
        if abl.has_charges:
            # Charge abilities (any max_charges, 1 included) take only modify_recharge_time, which moves the running
            # recharge timer; modify_cooldown is skipped for them, paired or not (docs/engine_mechanics.md).
            if action_type == "modify_cooldown":
                continue
            if abl.charges < abl.max_charges and getattr(abl, "active_charge_event", None) is not None:
                delta = (amount * abl.recharge_time) if is_pct else amount
                target_time = getattr(abl, "recharge_target_time", None)
                if target_time is not None:
                    new_target = max(sim.current_time, round(target_time + delta, 4))
                    if new_target <= sim.current_time:
                        abl.active_charge_event = None
                        abl.recharge_target_time = None
                        abl.restore_charge(caster, sim, amount=1, from_timer=True)
                    else:
                        from src.swtorsim.events import ChargeRestoreEvent
                        new_ev = ChargeRestoreEvent(caster, abl)
                        abl.active_charge_event = new_ev
                        abl.recharge_target_time = new_target
                        sim.schedule_absolute(new_target, new_ev)
            continue

        for cd_key in (abl.name, abl.fqn):
            if cd_key not in cooldown_dict:
                continue
            if cooldown_dict[cd_key] <= sim.current_time:
                del cooldown_dict[cd_key]
                continue
            ready_anyway_at = cooldown_dict[cd_key]
            if is_reset:
                del cooldown_dict[cd_key]
                note_cooldown_reset(caster, sim, abl, ready_anyway_at)
            else:
                if is_pct:
                    scaled_cd = (
                        caster.calculate_cooldown(abl.cooldown, ability=abl)
                        if hasattr(caster, "calculate_cooldown")
                        else abl.cooldown
                    )
                    delta = amount * scaled_cd
                else:
                    delta = amount
                new_cd = max(sim.current_time, cooldown_dict[cd_key] + delta)
                if new_cd <= sim.current_time:
                    del cooldown_dict[cd_key]
                    note_cooldown_reset(caster, sim, abl, ready_anyway_at)
                else:
                    cooldown_dict[cd_key] = new_cd


def handle_restore_charge(sim, caster, action):
    """Modifies charges on the target ability (legacy grant_charge & extracted modify_ability_stack_charge)."""
    floats = action.get("floats") or {}
    raw_amount = action.get(
        "amount",
        floats.get("amount_min", floats.get("amount_max", 1)),
    )
    amount = int(round(float(raw_amount)))
    if amount == 0:
        return
    # reset_current_recharge: a grant that leaves the ability below max restarts its running recharge from now
    # (user check in live 2026-12-09: Energizing Speed's Force Speed grant at 0 Volt Rush charges).
    reset_recharge = bool((action.get("bools") or {}).get("reset_current_recharge", False))

    for ability in _find_target_abilities(caster, action):
        if amount > 0:
            ability.restore_charge(caster, sim, amount=amount, from_timer=False)
            if (
                reset_recharge
                and ability.has_charges
                and ability.charges is not None
                and ability.charges < ability.max_charges
            ):
                ability.schedule_recharge(caster, sim)
        else:
            for _ in range(abs(amount)):
                ability.consume_charge(caster, sim)


def remove_effect_firing_pre_remove(sim, entity, effect_key, fallback_caster=None):
    """Runs an effect's on_pre_remove branches (once per instance), then removes it from the entity.

    Used by every action that removes an effect before its natural expiry (remove_effect, dispel,
    buff_remove, stacks reaching 0), so early removal behaves like EffectExpire / DotTick expiry.
    """
    eff = dict.get(entity.effects, effect_key)  # raw lookup: a 0-stack effect is flagged expired but still stored
    if eff is None:
        eff = entity.effects.get(effect_key)  # legacy name / FQN keys
    bp = getattr(eff, "effect_blueprint", None)
    if (
        eff is not None
        and not getattr(eff, "pre_remove_fired", False)
        and hasattr(bp, "execute_triggered_branches")
    ):
        eff.pre_remove_fired = True
        stacks = getattr(eff, "stacks", 1)
        bp.execute_triggered_branches(
            "on_pre_remove",
            sim,
            getattr(eff, "caster_ref", None) or fallback_caster,
            entity,
            context={
                "stack_multiplier": damage_stack_multiplier(eff),
                "current_stacks": stacks,
                "active_effect": eff,
                "owner_effect_key": effect_key,
                "owner_entity": entity,
                "effect": bp,
            },
            ability=getattr(eff, "ability_ref", None),
        )
    entity.cleanup_expired_effects([effect_key])


def _logged_effect_name(eff, fallback: str) -> str:
    """Name the buff report already uses for this effect, so a stack change updates that row."""
    name = getattr(eff, "name", None)
    if isinstance(name, str) and name.strip():
        return name
    return fallback


def _defines_stack_capacity(effect) -> bool:
    """True when the effect's blueprint declares a stack charge limit (``stack_charge`` with a ``max``)."""
    bp = getattr(effect, "effect_blueprint", None)
    stack_charge = bp.get("stack_charge") if isinstance(bp, dict) else getattr(bp, "stack_charge", None)
    return isinstance(stack_charge, dict) and "max" in stack_charge


def handle_modify_stack_charge(sim, caster, target, action, context=None):
    """Modifies stacks on an active effect (e.g. Deathmark consuming a stack, Deadly Saber charges)."""
    floats = action.get("floats") or {}
    delta = int(round(float(floats.get("amount_min", floats.get("amount_max", 0.0)))))
    if delta == 0:
        return

    owner_entity = (context or {}).get("owner_entity") or target
    owner_key = (context or {}).get("owner_effect_key")

    # Search by tag if action specifies tags
    search_tags = set(action.get("tags") or [])
    tag_str = (action.get("strings") or {}).get("tag")
    if tag_str:
        search_tags.add(tag_str)

    ints = action.get("ints") or {}
    ability_spec = ints.get("ability_spec")
    if ability_spec in (0, "0"):
        ability_spec = None

    eff = None

    # 1. Explicit tag target search
    if search_tags:
        entities = [owner_entity]
        if caster is not None and caster is not owner_entity:
            entities.append(caster)
        if target is not None and target not in entities:
            entities.append(target)

        for ent in entities:
            for k, e in getattr(ent, "effects", {}).items():
                if not getattr(e, "is_expired", False) and (set(getattr(e, "tags", ())) & search_tags):
                    eff = e
                    owner_key = k
                    owner_entity = ent
                    break
            if eff is not None:
                break

    # 2. Explicit ability_spec target search
    elif ability_spec:
        entities = [owner_entity]
        if caster is not None and caster is not owner_entity:
            entities.append(caster)
        if target is not None and target not in entities:
            entities.append(target)

        base_stem = str(ability_spec).split(".")[-1]
        from src.swtorsim.settings import is_stem_matching_enabled
        stem_enabled = is_stem_matching_enabled()

        # The action names only the ability (the game data carries no effect id): it acts on that ability's effect
        # that declares a stack charge (live and PTS data: exactly one per target ability). Its other effects are
        # not stack holders; with no such effect active the action does nothing.
        for ent in entities:
            for k, e in getattr(ent, "effects", {}).items():
                if not getattr(e, "is_expired", False) and _defines_stack_capacity(e):
                    e_fqn = getattr(e, "fqn", "") or ""
                    abl_ref = getattr(e, "ability_ref", None)
                    abl_fqn = getattr(abl_ref, "fqn", "") or ""
                    matches = (e_fqn == ability_spec or abl_fqn == ability_spec)
                    if not matches and stem_enabled and (
                        e_fqn.endswith(f".{base_stem}_plus") or abl_fqn.endswith(f".{base_stem}_plus")
                    ):
                        matches = True
                    if matches:
                        eff = e
                        owner_key = k
                        owner_entity = ent
                        break
            if eff is not None:
                break

    # 3. Fallback to origin/triggering effect
    else:
        if owner_key:
            eff = getattr(owner_entity, "effects", {}).get(owner_key)
        # A stack-loss branch refunding the stack it just lost: the effect sits at 0 stacks
        # (flagged expired, not yet cleaned up), so the refund keeps it alive.
        lost = (context or {}).get("active_effect")
        if (
            eff is None
            and delta > 0
            and lost is not None
            and (context or {}).get("from_stack_event")
            and getattr(lost, "stacks", 1) <= 0
            and dict.get(getattr(owner_entity, "effects", {}), owner_key) is lost
        ):
            lost.is_expired = False
            eff = lost

    if eff is None or getattr(eff, "is_expired", False):
        return

    old_stacks = eff.stacks
    eff.modify_stacks(delta)
    cur_stacks = eff.stacks
    if cur_stacks > 0 and cur_stacks != old_stacks:
        _recalculate_for_stack_change(owner_entity, eff)

    if cur_stacks > 0 and sim is not None and hasattr(sim, "tracker") and sim.tracker is not None:
        from src.swtorsim.metrics import extract_effect_meta
        sim.tracker.log_effect_applied(
            owner_entity.name,
            _logged_effect_name(eff, owner_key),
            getattr(sim, "current_time", 0.0),
            stacks=cur_stacks,
            **extract_effect_meta(eff),
        )

    if delta > 0 and cur_stacks > old_stacks:
        blueprint = getattr(eff, "effect_blueprint", None)
        if blueprint and hasattr(blueprint, "execute_triggered_branches"):
            ctx = {
                **(context or {}),
                "stack_multiplier": damage_stack_multiplier(eff),
                "owner_effect_key": owner_key,
                "owner_entity": owner_entity,
            }
            blueprint.execute_triggered_branches(
                "on_stack_charge_increased",
                sim,
                getattr(eff, "caster_ref", caster),
                owner_entity,
                context=ctx,
                ability=getattr(eff, "ability_ref", None),
                include_untriggered=False,
            )
    elif delta < 0 and cur_stacks < old_stacks and not (context or {}).get("from_stack_event"):
        # The effect's own on_stack_charge_decreased branches (never subscribed on the event bus).
        # from_stack_event stops a branch that itself removes a stack from re-entering here.
        blueprint = getattr(eff, "effect_blueprint", None)
        if blueprint and hasattr(blueprint, "execute_triggered_branches"):
            ctx = {
                **(context or {}),
                "stack_multiplier": damage_stack_multiplier(eff),
                "current_stacks": cur_stacks,
                "owner_effect_key": owner_key,
                "owner_entity": owner_entity,
                "active_effect": eff,
                "from_stack_event": True,
            }
            blueprint.execute_triggered_branches(
                "on_stack_charge_decreased",
                sim,
                getattr(eff, "caster_ref", None) or caster,
                owner_entity,
                context=ctx,
                ability=getattr(eff, "ability_ref", None),
                include_untriggered=False,
            )
    if getattr(eff, "stacks", 1) <= 0:
        remove_effect_firing_pre_remove(sim, owner_entity, owner_key, fallback_caster=caster)


def handle_set_effect_stack_charge(sim, caster, target, action, ability=None, context=None):
    """Sets stacks on an active effect to a fixed value (e.g. Ward of the Continuum capping Dark Ward at 10 charges)."""
    floats = action.get("floats") or {}
    amount_raw = floats.get(
        "amount",
        floats.get(
            "amount_min",
            floats.get(
                "amount_max",
                action.get("amount", action.get("value", action.get("count", 0.0))),
            ),
        ),
    )
    target_stacks = int(round(float(amount_raw)))

    owner_entity = (context or {}).get("owner_entity") or target
    owner_key = (context or {}).get("owner_effect_key")

    search_tags = set(action.get("tags") or [])
    tag_str = (action.get("strings") or {}).get("tag")
    if tag_str:
        search_tags.add(tag_str)

    ints = action.get("ints") or {}
    ability_spec = ints.get("ability_spec") or action.get("ability_spec")
    if ability_spec in (0, "0"):
        ability_spec = None

    eff = None

    # 1. Explicit tag target search
    if search_tags:
        entities = [owner_entity]
        if caster is not None and caster is not owner_entity:
            entities.append(caster)
        if target is not None and target not in entities:
            entities.append(target)

        for ent in entities:
            for k, e in getattr(ent, "effects", {}).items():
                if not getattr(e, "is_expired", False) and (set(getattr(e, "tags", ())) & search_tags):
                    eff = e
                    owner_key = k
                    owner_entity = ent
                    break
            if eff is not None:
                break

    # 2. Explicit ability_spec target search
    elif ability_spec:
        entities = [owner_entity]
        if caster is not None and caster is not owner_entity:
            entities.append(caster)
        if target is not None and target not in entities:
            entities.append(target)

        base_stem = str(ability_spec).split(".")[-1]
        from src.swtorsim.settings import is_stem_matching_enabled
        stem_enabled = is_stem_matching_enabled()

        for ent in entities:
            for k, e in getattr(ent, "effects", {}).items():
                if not getattr(e, "is_expired", False):
                    e_fqn = getattr(e, "fqn", "") or ""
                    abl_ref = getattr(e, "ability_ref", None)
                    abl_fqn = getattr(abl_ref, "fqn", "") or ""
                    matches = (e_fqn == ability_spec or abl_fqn == ability_spec)
                    if not matches and stem_enabled and (
                        e_fqn.endswith(f".{base_stem}_plus") or abl_fqn.endswith(f".{base_stem}_plus")
                    ):
                        matches = True
                    if matches:
                        eff = e
                        owner_key = k
                        owner_entity = ent
                        break
            if eff is not None:
                break

    # 3. Fallback to origin/triggering effect
    else:
        if owner_key:
            eff = getattr(owner_entity, "effects", {}).get(owner_key)

    if eff is None or getattr(eff, "is_expired", False):
        return

    eff.set_stacks(target_stacks)

    if getattr(eff, "stacks", 1) > 0 and sim is not None and hasattr(sim, "tracker") and sim.tracker is not None:
        from src.swtorsim.metrics import extract_effect_meta
        sim.tracker.log_effect_applied(
            owner_entity.name,
            _logged_effect_name(eff, owner_key),
            getattr(sim, "current_time", 0.0),
            stacks=eff.stacks,
            **extract_effect_meta(eff),
        )

    if getattr(eff, "stacks", 1) > 0:
        _recalculate_for_stack_change(owner_entity, eff)

    if getattr(eff, "stacks", 1) <= 0:
        remove_effect_firing_pre_remove(sim, owner_entity, owner_key, fallback_caster=caster)


def _recalculate_for_stack_change(owner_entity, eff) -> None:
    """Refresh the owner's cached stats after a stack change that can change the effect's stat changes
    (stack-scaled values or per-level gates). An effect dropping to 0 stacks is removed, which recalculates."""
    if getattr(eff, "has_stack_dependent_modifiers", False) and hasattr(owner_entity, "recalculate_stats"):
        owner_entity.recalculate_stats()


def handle_buff_remove_action(sim, caster, target, action, ability=None, context=None):
    """Removes active effects from caster/target (buff_remove, remove_effect, dispel)."""
    action_type = action.get("action_type")
    effect_name = action.get("effect_name")
    if effect_name and caster.has_effect(effect_name):
        remove_effect_firing_pre_remove(sim, caster, effect_name, fallback_caster=caster)
        if getattr(sim, "verbose", True):
            sim_log(sim, f"{caster.name} consumed/removed buff: {effect_name}")
        return

    if action_type == "remove_effect":
        owner_key = (context or {}).get("owner_effect_key")
        owner_entity = (context or {}).get("owner_entity")
        if owner_key and owner_entity is not None and owner_key in getattr(owner_entity, "effects", {}):
            remove_effect_firing_pre_remove(sim, owner_entity, owner_key, fallback_caster=caster)
            return
        # remove_effect has no parameters in the game data: it means "the effect this branch belongs to". With no
        # owning effect (it is gone, or the branch is an instant sub-effect that is never applied, such as the
        # Volatile Substance / Blood Boiler explosions) there is nothing to remove. Never sweep the ability's other
        # effects: that would strip unrelated siblings (e.g. Hidden Power, or debuffs the same branch just applied).
        return

    if action_type == "dispel":
        ints = action.get("ints") or {}
        strings = action.get("strings") or {}
        spec = ints.get("ability_spec")
        dispel_tags = set(action.get("tags") or [])
        if strings.get("tag"):
            dispel_tags.add(strings["tag"])

        for actor in (caster, target):
            effects_dict = getattr(actor, "effects", {})
            to_remove = []
            for k, eff in effects_dict.items():
                eff_fqn = getattr(eff, "fqn", None) or getattr(getattr(eff, "ability_ref", None), "fqn", None)
                if spec and spec != 0 and (eff_fqn == spec or getattr(eff, "name", None) == spec):
                    to_remove.append(k)
                elif dispel_tags and (dispel_tags & set(getattr(eff, "tags", ()))):
                    to_remove.append(k)
            if to_remove:
                if sim is not None and hasattr(sim, "triggers"):
                    for k in to_remove:
                        eff_inst = effects_dict.get(k)
                        if eff_inst:
                            sim.triggers.dispatch(
                                "on_effect_dispelled",
                                sim,
                                {
                                    "caster": caster,
                                    "target": actor,
                                    "enemy_target": actor,
                                    "tags": frozenset(getattr(eff_inst, "tags", ())),
                                    "ability_spec": getattr(eff_inst, "ability_fqn", None),
                                },
                            )
                for k in to_remove:
                    remove_effect_firing_pre_remove(sim, actor, k, fallback_caster=caster)


# `ability_spec` of every ability_deactivate in the live data (21 abilities): the ability the action belongs to.
_DEACTIVATE_SELF_SPEC = "16141085011603438878"


def handle_ability_deactivate(sim, caster, action, ability=None, context=None):
    """Switches the action's own ability off: removes the lasting passive entry effects it left on the caster.

    Leaving Stealth ends Dark Embrace / Shadow's Respite this way; their on_pre_remove starts the 15 s version. Timed
    effects and effects started by call_effect stay.
    """
    context = context or {}
    owner_key = context.get("owner_effect_key")
    if ability is None:
        ability = getattr(context.get("active_effect"), "ability_ref", None)
    fqn = getattr(ability, "fqn", None)
    spec = (action.get("ints") or {}).get("ability_spec")
    if not fqn or (spec and str(spec) not in (_DEACTIVATE_SELF_SPEC, fqn)):
        return
    entry_ids = set(getattr(ability, "entry_effect_ids", ()) or ())
    keys = [
        key for key, eff in caster.effects.items()
        if key != owner_key
        and getattr(eff, "fqn", None) == fqn
        and getattr(eff, "number", None) in entry_ids
        and getattr(eff, "is_passive", False)
        and not getattr(eff, "duration", 0.0)
        and not getattr(eff, "is_expired", False)
    ]
    for key in keys:
        if key in caster.effects:  # an earlier removal can take this one with it
            remove_effect_firing_pre_remove(sim, caster, key, fallback_caster=caster)


def handle_execute_ability(sim, caster, target, action):
    """Executes entry effects of a sub-ability referenced by execute_ability."""
    ints = action.get("ints") or {}
    spec = ints.get("ability_spec") or action.get("ability_spec")
    if not spec or spec == 0:
        return
    sub_ability = (
        getattr(caster, "ability_db", {}).get(spec)
        or getattr(caster, "passive_db", {}).get(spec)
    )
    if sub_ability is None:
        return
    for entry_id in getattr(sub_ability, "entry_effect_ids", ()):
        if hasattr(sub_ability, "execute_effect"):
            sub_ability.execute_effect(entry_id, caster, target, sim)
        elif entry_id in getattr(sub_ability, "effects", {}):
            sub_ability.effects[entry_id].execute(sim, caster, target, ability=sub_ability)


# --- Ability Container ---


class Ability:
    """Represents a combat ability with resource management, charges, and effect delegation."""

    def __init__(self, blueprint):
        self.blueprint = blueprint
        self.name = blueprint.name
        self.fqn = blueprint.fqn
        self.type = blueprint.type
        self.cooldown = blueprint.cooldown
        self.base_gcd = blueprint.base_gcd
        self.energy_cost = blueprint.energy_cost
        self.triggers_gcd = blueprint.triggers_gcd #this is stupid and you should be ashamed
        self.abl_ignore_alacrity = getattr(blueprint, "abl_ignore_alacrity", False)
        self.fires_cast_events = getattr(blueprint, "fires_cast_events", True)
        self.activation = getattr(blueprint, "activation", None)
        self.tags = frozenset(blueprint.tags or [])
        self.conditions = {}

        # Effect graph
        self.effects = blueprint.effects
        self.entry_effect_ids = blueprint.entry_effect_ids

        # Charges
        self.max_charges: Optional[int] = blueprint.max_charges
        self.charges: Optional[int] = blueprint.max_charges
        self.recharge_time = getattr(blueprint, "recharge_time", self.cooldown)
        self.active_charge_event = None
        self.recharge_target_time: Optional[float] = None

    @property
    def has_charges(self) -> bool:
        return self.max_charges is not None and self.max_charges > 0

    @property
    def _looks_hostile(self) -> bool:
        """Tag/damage heuristic: tagged aggressive/basic attack, or any branch deals damage (regardless of other
        tags, e.g. Obliterate carries only class tags)."""
        return (
            "tag.abl.utility.aggressive_action" in self.tags
            or "tag.abl.utility.is_basic_attack" in self.tags
            or any(
                getattr(b, "is_attack", False)
                for eff in self.effects.values()
                for b in getattr(eff, "branches", ())
            )
        )

    @property
    def targets_enemy(self) -> bool:
        """True when the cast is aimed at the enemy (ability-level conditions and the cast target).

        Uses the extracted ``target_rule`` (the game's ablTargetRule) when present: ``attackable`` aims at the enemy;
        self/friendly/companion/grouped/cover rules aim at the caster (a self-centered AoE such as Sweeping Slash
        still reaches enemies through its own aoe target overrides). ``ground``, ``any`` and data extracted before
        ``target_rule`` existed aim at the enemy when the ability's own conditions require a target other than the
        caster (Holotraverse: ``any`` rule, negated ``is_target_caster``), else fall back to the tag/damage
        heuristic."""
        rule = getattr(self.blueprint, "target_rule", None)
        if rule == "attackable":
            return True
        if rule in _NON_HOSTILE_TARGET_RULES:
            return False
        if self._requires_non_caster_target:
            return True
        return self._looks_hostile

    def cast_target(self, caster, target):
        """Who the cast lands on when the rotation aims at ``target``: that enemy, the ally of a healing run
        (``friendly`` abilities), else the caster. A cast aimed at the caster stays there."""
        if self.targets_enemy:
            return target
        ally = getattr(caster, "ally", None)
        if ally is not None and target is not caster and getattr(self.blueprint, "target_rule", None) == "friendly":
            return ally
        return caster

    def aimed_at_wrong_target(self, caster, target) -> bool:
        """True for an ``attackable`` ability aimed at the caster or the ally: the game's ablTargetRule refuses it."""
        return (
            getattr(self.blueprint, "target_rule", None) == "attackable"
            and target is not None
            and not is_enemy_of(target, caster)
        )

    def range_limits_m(self, caster) -> tuple[Optional[float], Optional[float]]:
        """(min, max) cast range in meters, or None for a side the data does not set.

        The extracted ablMinRange / ablMaxRange are decameters (1.0 = 10 m), like in_range condition floats. Active
        modifiers on STAT_abl_range_min (72) / STAT_abl_range_max (71) that apply to this ability are added in the
        same unit [data] (Lightning Swarm: +0.5 to tag.abl.sith_inquisitor.force_attack = +5 m); percent ones scale
        the base first (base * (1 + pct) + flat), as cooldown modifiers do [choice: no percent range modifier was
        found to check against].
        """
        from src.swtorsim.entities import _effect_modifiers

        bp = self.blueprint
        bases = {"min": getattr(bp, "min_range", None), "max": getattr(bp, "max_range", None)}
        stats = {"min": ("72", "STAT_abl_range_min"), "max": ("71", "STAT_abl_range_max")}
        flat = {"min": 0.0, "max": 0.0}
        pct = {"min": 0.0, "max": 0.0}
        for effect in (getattr(caster, "effects", None) or {}).values():
            if getattr(effect, "is_expired", False):
                continue
            for mod in _effect_modifiers(effect):
                stat = str(mod.stat)
                for side, ids in stats.items():
                    if stat in ids and mod.applies_to(ability_fqn=self.fqn, ability_tags=self.tags):
                        if mod.is_percent:
                            pct[side] += float(mod.value)
                        else:
                            flat[side] += float(mod.value)
        out = {}
        for side, base in bases.items():
            out[side] = None if base is None else max(0.0, (base * (1.0 + pct[side]) + flat[side]) * 10.0)
        return out["min"], out["max"]

    def in_cast_range(self, caster, target) -> bool:
        """True when the target is within this ability's own max range (ablMaxRange).

        Only for abilities aimed at the enemy (``targets_enemy``); self/friendly ones target the caster at 0 m. The
        distance is the target's ``combat_distance`` (run config), as for the in_range condition; a ground ability
        is taken as placed on the target [choice: the sim has no ground positions].

        The min range (ablMinRange, ``range_limits_m``'s first value) is not checked [choice: the sim has no movement
        and a player steps back to cast a gap closer such as Force Charge; at a fixed melee distance it would block
        casts a player makes].
        """
        if not self.targets_enemy:
            return True
        _min_m, max_m = self.range_limits_m(caster)
        if max_m is None or max_m <= 0.0:
            return True
        distance = getattr(target, "combat_distance", None)
        if distance is None:
            distance = getattr(caster, "combat_distance", None)
        if distance is None:
            from src.swtorsim.settings import get_default_combat_distance
            distance = get_default_combat_distance()
        eps = 1e-5  # float32 widening noise (0.4f * 10 = 4.0000001 m), as in requirements.py in_range
        return distance <= max_m + eps

    @property
    def _requires_non_caster_target(self) -> bool:
        """True when the ability conditions' top-level AND contains a negated ``is_target_caster`` (the target must
        not be the caster). The enemy is then the only target the sim can give it."""
        conds = self.conditions or getattr(self.blueprint, "conditions", None) or {}
        if not isinstance(conds, dict):
            return False
        logic = conds.get("logic") or {}
        if logic.get("op") != "and":
            return False
        required_ids = {op.get("condition") for op in logic.get("operands", ()) if isinstance(op, dict)}
        return any(
            c.get("type") == "is_target_caster" and c.get("negated") and c.get("id") in required_ids
            for c in conds.get("list", ())
            if isinstance(c, dict)
        )

    @property
    def is_aggressive(self) -> bool:
        """True for a hostile action: casting it enters combat and breaks stealth. Attackable abilities and anything
        the tag/damage heuristic flags, including self-centered damaging AoEs whose rule is ``self``. Aiming at the
        enemy only because the conditions exclude the caster (Holotraverse) does not make a cast hostile.

        An ability aimed at the caster or a friend (self / friendly / ... rules) is hostile only when what it runs at
        the cast reaches past the caster (``_reaches_past_caster_at_cast``): Deadly Saber is tagged aggressive, but
        the cast only gives the caster stacks; its damage comes later, from hits it listens for."""
        rule = getattr(self.blueprint, "target_rule", None)
        if rule == "attackable":
            return True
        if rule in _NON_HOSTILE_TARGET_RULES:
            return self._looks_hostile and self._reaches_past_caster_at_cast
        return self._looks_hostile

    @property
    def _reaches_past_caster_at_cast(self) -> bool:
        """True when a branch run by the cast itself attacks or aims at someone other than the caster.

        Walks the entry effects and the effects their branches call (``call_effect``), through branches whose
        triggers are all cast-time ones (``_CAST_TIME_TRIGGERS``, or no trigger). Branches that listen for later
        events (``on_damage_dealt``, ``on_damage_taken``, ...) are not part of the cast. A branch reaches past the
        caster when it attacks or has a target override other than ``caster`` (area, trigger target, ...)."""
        effects = self.effects or {}
        stack = [num for num, eff in effects.items() if getattr(eff, "entry", False)]
        seen = set()
        while stack:
            num = stack.pop()
            if num in seen or num not in effects:
                continue
            seen.add(num)
            for branch in getattr(effects[num], "branches", ()) or ():
                triggers = {t.get("trigger") for t in (getattr(branch, "triggers", None) or ()) if isinstance(t, dict)}
                if triggers and not triggers <= _CAST_TIME_TRIGGERS:
                    continue
                if getattr(branch, "is_attack", False):
                    return True
                for override in getattr(branch, "target_overrides", None) or ():
                    if not (isinstance(override, dict) and override.get("type") == "caster"):
                        return True
                for action in getattr(branch, "actions", None) or ():
                    if isinstance(action, dict) and action.get("action_type") == "call_effect":
                        stack.append(action.get("effect"))
        return False

    @property
    def is_channel(self) -> bool:
        act = self.activation or getattr(self.blueprint, "activation", None) or {}
        return isinstance(act, dict) and act.get("type") == "channel"

    @property
    def activation_duration(self) -> float:
        act = self.activation or getattr(self.blueprint, "activation", None) or {}
        return float(act.get("duration", 0.0)) if isinstance(act, dict) else 0.0

    def execute_effect(self, effect_id, caster, target, sim, context=None):
        """Delegates effect execution directly to the target Effect instance."""
        effect = self.effects.get(effect_id)
        if effect:
            effect.execute(sim, caster, target, context=context, ability=self)

    def execute_branch(self, sim, branch, caster, target, context=None) -> bool:
        """Executes a triggered branch on this ability and returns whether it ran."""
        ran, _success = branch.execute(sim, caster, target, context=context, ability=self)
        return ran

    def apply_charge_modifiers(self, caster):
        """Updates max_charges and current charges if player passives/talents grant extra charges."""
        if hasattr(caster, "calculate_ability_max_charges"):
            base_max = getattr(self.blueprint, "max_charges", None)
            new_max = caster.calculate_ability_max_charges(base_max, ability=self)
            if new_max is not None and new_max != self.max_charges:
                diff = new_max - (self.max_charges or 1)
                self.max_charges = new_max
                if self.charges is None:
                    self.charges = new_max
                elif diff > 0:
                    self.charges += diff
                else:
                    # Losing a bonus charge caps what is held; it never hands back a spent one.
                    self.charges = min(self.charges, new_max)
                    if self.charges >= new_max:
                        # Already full at the new cap: the running recharge no longer has anything to restore.
                        self.active_charge_event = None
                        self.recharge_target_time = None

    def schedule_recharge(self, caster, sim, start: float | None = None):
        """Snapshots CDR, creates a new event reference, and schedules it ``start`` (default: now) + the recharge."""
        if hasattr(caster, "calculate_recharge_time"):
            actual_recharge = caster.calculate_recharge_time(self.recharge_time, ability=self)
        else:
            actual_recharge = caster.calculate_cooldown(self.recharge_time, ability=self)
        event = ChargeRestoreEvent(caster, self)
        self.active_charge_event = event
        begin = sim.current_time if start is None else start
        self.recharge_target_time = round(begin + actual_recharge, 4)
        sim.schedule_absolute(begin + actual_recharge, event)

    def consume_charge(self, caster, sim, start: float | None = None):
        """Deducts a charge and initiates the recharge chain (from ``start``, default now) if dropping from max."""
        if not self.has_charges or self.charges is None or self.charges < 1:
            return

        was_at_max = (self.charges == self.max_charges)
        self.charges -= 1

        if was_at_max:
            self.schedule_recharge(caster, sim, start=start)

    def restore_charge(self, caster, sim, amount: int = 1, from_timer: bool = False):
        """Grants charge(s), handles max capacity cleanup, and chains timers if needed."""
        if not self.has_charges or self.charges is None or self.max_charges is None:
            return

        self.charges = min(self.max_charges, self.charges + amount)
        if getattr(sim, "verbose", True):
            sim_log(sim, f"{self.name} charge restored ({self.charges}/{self.max_charges})")

        if self.charges == self.max_charges:
            self.active_charge_event = None
            self.recharge_target_time = None
        elif from_timer:
            self.schedule_recharge(caster, sim)

    def can_cast(self, caster: "Player", target: "Dummy", sim, allow_clip: bool = False) -> bool:
        """Checks if the ability is ready to cast based on GCD, cooldown, cost, and conditions."""
        if hasattr(self, "apply_charge_modifiers") and caster is not None:
            self.apply_charge_modifiers(caster)
        if self.triggers_gcd and sim.current_time < caster.next_gcd:
            return False

        if getattr(caster, "active_channel", None) is not None and not allow_clip:
            return False

        if getattr(caster, "active_cast", None) is not None and not allow_clip:
            return False

        if self.has_charges and self.charges < 1:
            return False

        cd_rem = caster.cooldowns.get(self.name, 0.0) - sim.current_time
        if cd_rem > 1e-4:
            return False

        if unlock_wait(caster, self, sim.current_time) > 0.0:
            return False

        modified_cost = caster.calculate_resource_cost(self.name, self.energy_cost, apply=False)
        if not caster.resource.can_afford(modified_cost):
            return False

        if self.aimed_at_wrong_target(caster, target):
            return False

        if not self.in_cast_range(caster, target):
            return False

        ability_target = self.cast_target(caster, target)
        conds = self.conditions or getattr(self.blueprint, "conditions", None) or {}
        return validate_all(conds, caster, ability_target, sim=sim)

    def check_cast_eligibility(self, caster: "Player", target: "Dummy", sim, allow_clip: bool = False) -> tuple[bool, str]:
        """Evaluates whether the ability can be cast and returns (can_cast, reason). Intended for diagnostic tracers."""
        if hasattr(self, "apply_charge_modifiers") and caster is not None:
            self.apply_charge_modifiers(caster)
        if self.triggers_gcd and sim.current_time < caster.next_gcd:
            gcd_rem = max(0.0, caster.next_gcd - sim.current_time)
            return False, f"On GCD ({gcd_rem:.2f}s remaining)"

        if getattr(caster, "active_channel", None) is not None and not allow_clip:
            return False, f"Active channel: {getattr(caster.active_channel, 'ability_name', 'Channel')}"

        if getattr(caster, "active_cast", None) is not None and not allow_clip:
            return False, f"Active cast: {getattr(caster.active_cast, 'ability_name', 'Cast')}"

        if self.has_charges and self.charges < 1:
            return False, f"No charges (0/{self.max_charges})"

        cd_rem = caster.cooldowns.get(self.name, 0.0) - sim.current_time
        if cd_rem > 1e-4:
            return False, f"On cooldown ({cd_rem:.2f}s remaining)"

        wait = unlock_wait(caster, self, sim.current_time)
        if wait > 0.0:
            return False, f"Just unlocked (usable in {wait:.2f}s)"

        modified_cost = caster.calculate_resource_cost(self.name, self.energy_cost, apply=False)
        if not caster.resource.can_afford(modified_cost):
            return False, f"Insufficient resource (needs {modified_cost:.1f}, has {caster.resource.current:.1f})"

        if self.aimed_at_wrong_target(caster, target):
            return False, "Can only be aimed at an enemy"

        if not self.in_cast_range(caster, target):
            _min_m, max_m = self.range_limits_m(caster)
            dist = getattr(target, "combat_distance", None)
            return False, f"Out of range (max {max_m:g} m, target at {dist if dist is not None else '?'} m)"

        ability_target = self.cast_target(caster, target)
        conds = self.conditions or getattr(self.blueprint, "conditions", None) or {}
        if not validate_all(conds, caster, ability_target, sim=sim):
            return False, "Conditions / requirements not met"

        return True, "Ready"


    def apply_cooldown_locks(self, caster, sim, converted_cast_time: float = 0.0, scaled_cast_time: float = 0.0):
        """Starts the timers that a press sets off: the GCD, and the cooldown or the recharge of a spent charge.

        Normally they all count from the press. There are two exceptions:

        - **An ability with a cast bar.** Its cooldown starts when the bar finishes (start_cooldown), so a cancelled cast
          costs no cooldown. Only the GCD starts here. See CAST-1 in docs/findings.md. A charge is still spent at the
          press; that is an assumption.
        - **A press that ended a channel early.** An instant's GCD counts from the press, or from the moment the channel's
          last tick was due if that is later. Everything else counts from the moment the channel would have ended. See
          CHANNEL-4 in docs/findings.md; for cooldowns and recharges that is an assumption.

        ``converted_cast_time``: the normal cast time of an ability that an effect made instant.
        ``scaled_cast_time``: the cast time of an ability with a cast bar. A bar shorter than the GCD shortens the GCD.
        For both, see Player.calculate_gcd.
        """
        start = early_end_clock_start(caster, sim.current_time)
        pulled_gcd_from = None if scaled_cast_time > 0.0 else early_end_gcd_start(caster, sim.current_time)
        if not self.triggers_gcd:
            caster.next_gcd = max(getattr(caster, "next_gcd", 0.0), round(sim.current_time, 4))
        if self.triggers_gcd:
            if converted_cast_time > 0.0:
                gcd = caster.calculate_gcd(self.base_gcd, ability=self, converted_cast_time=converted_cast_time)
            elif scaled_cast_time > 0.0:
                gcd = caster.calculate_gcd(self.base_gcd, ability=self, scaled_cast_time=scaled_cast_time)
            else:
                gcd = caster.calculate_gcd(self.base_gcd, ability=self)
            if pulled_gcd_from is not None and gcd > 0.0:
                # After an early end: add the exact GCD first, then move the result to a step of that channel.
                exact = caster.calculate_gcd(
                    self.base_gcd, ability=self, converted_cast_time=converted_cast_time, unrounded=True
                )
                from_time, grid = pulled_gcd_from
                gcd_end = grid + frame_ceil(from_time + exact - grid)
                caster.next_gcd = round(gcd_end + _gcd_stall_delay(caster), 4)
            else:
                caster.next_gcd = round(start + gcd + _gcd_stall_delay(caster), 4)
            caster.gcd_ends_at = caster.next_gcd

        if self.has_charges:
            self.consume_charge(caster, sim, start=start)
        elif scaled_cast_time <= 0.0:
            self.start_cooldown(caster, start)

    def start_cooldown(self, caster, start: float):
        """Puts the ability on cooldown from ``start``. Abilities with charges recharge instead (consume_charge)."""
        if self.cooldown > 0.0 and not self.has_charges:
            caster.cooldowns[self.name] = round(start + caster.calculate_cooldown(self.cooldown, ability=self), 4)

    def cast(self, caster, target, sim, allow_clip: bool = False):
        """Executes the ability: spends resources, locks cooldowns, and triggers entry effects."""
        if not self.can_cast(caster, target, sim, allow_clip=allow_clip):
            return False

        if getattr(caster, "active_channel", None) is not None:
            old_channel = caster.active_channel
            sim_log(sim, f"{caster.name} interrupted channel to cast {self.name}!")
            finish_channel(old_channel, sim, successful=False, pull_last_tick=True)  # a press can keep the last tick
            caster.active_channel = None
            caster.is_channeling = False
            # The channel's last tick may just have spent the resource this press needs, so check the press again. If it
            # can't be cast any more, the channel stays ended and the rotation decides anew. That is our choice.
            # Without this check the ability was cast without being paid for.
            if getattr(old_channel, "on_frames", False) and not self.can_cast(caster, target, sim):
                sim_log(sim, f"{caster.name} cannot cast {self.name} after {getattr(old_channel, 'name', 'the channel')}'s last tick")
                return False

        if getattr(caster, "active_cast", None) is not None:
            sim_log(sim, f"{caster.name} interrupted cast to cast {self.name}!")
            caster.active_cast = None
            caster.is_casting = False

        # Resolve activation up front: timed casts (activation type "cast" with a positive scaled
        # cast time) pay their resource cost on completion in CastFinishEvent, not at cast start.
        activation = self.activation or getattr(self.blueprint, "activation", None) or {}
        act_type = activation.get("type") if isinstance(activation, dict) else None
        act_dur = float(activation.get("duration", 0.0)) if isinstance(activation, dict) else 0.0
        if act_type == "channel" and hasattr(caster, "stat_cap"):
            # A channel-time cap of 0 (Force Grip on Force Choke, Stasis Mastery on Force Stasis: LimitMax with no
            # value) means no channel: the talent turns off the "during channel" effect and turns on a 4 s DoT.
            cap = caster.stat_cap(CHANNEL_TIME_STATS, ability=self)
            if cap is not None and cap <= 0.0:
                act_type, act_dur = "instant", 0.0
            elif cap is not None:
                sim_log(sim, f"[WARN] {self.name}: channel-time cap {cap} s is not modelled; channel unchanged.")
        scaled_cast_time = 0.0
        if act_type == "cast" and act_dur > 0.0:
            scaled_cast_time = (
                caster.calculate_cast_time(act_dur, ability=self)
                if hasattr(caster, "calculate_cast_time")
                else act_dur
            )
        is_timed_cast = scaled_cast_time > 0.0 and sim is not None
        # A cast whose cast time an effect reduced to 0 (Convection, Tracer Beacon, Lightning Storm): its data cast
        # time feeds the GCD (Player.calculate_gcd).
        converted_cast_time = act_dur if (act_type == "cast" and act_dur > 0.0 and scaled_cast_time <= 0.0) else 0.0

        final_spend = 0.0
        if not is_timed_cast:
            final_spend = caster.calculate_resource_cost(self.name, self.energy_cost, apply=True)
            caster.resource.spend(final_spend)
        if getattr(sim, "tracer", None) is not None:
            is_chan = act_type == "channel"
            dur = (
                caster.calculate_channel_duration(act_dur, ability=self)
                if is_chan
                else (caster.calculate_cast_time(act_dur, ability=self) if act_dur > 0.0 else 0.0)
            )
            sim.tracer.record_cast_start(
                timestamp=sim.current_time,
                caster_name=caster.name,
                ability_name=self.name,
                ability_fqn=self.fqn,
                duration=dur,
                is_channel=is_chan,
                target_name=target.name if target else "",
            )
            if final_spend > 0:
                sim.tracer.record_resource_change(
                    timestamp=sim.current_time,
                    entity_name=caster.name,
                    resource_type=getattr(caster.resource, "pool_type", "Resource"),
                    current=caster.resource.current,
                    delta=-final_spend,
                    reason=f"Cast {self.name}",
                )
        if getattr(sim, "verbose", True):
            sim_log(sim, f"{caster.name} casts {self.name}")

        self.apply_cooldown_locks(
            caster,
            sim,
            converted_cast_time=converted_cast_time,
            scaled_cast_time=scaled_cast_time if is_timed_cast else 0.0,
        )

        if sim is not None and hasattr(sim, "triggers") and self.fires_cast_events:
            sim.triggers.dispatch(
                "on_ability_activate",
                sim,
                {
                    "caster": caster,
                    "target": target,
                    "enemy_target": target,
                    "ability_spec": self.fqn,
                    "tags": self.tags,
                    "from_actor": 2,
                },
            )

        caster.current_target = target
        is_aggressive = self.is_aggressive
        # A cast that resolves now (instant, or a cast time reduced to 0) breaks stealth after its entry effects, so
        # its branches see the stealth it was pressed from: Backstab / Back Blast take their stealth branch from a
        # Stealth opener (user, in game). A hit landing inside the cast still breaks stealth when it lands. Channels
        # and cast bars break it at the press, as before.
        resolves_now = not (act_type == "channel" and act_dur > 0.0) and not is_timed_cast
        defer_stealth_break = is_aggressive and resolves_now and hasattr(caster, "break_stealth")
        if is_aggressive and not defer_stealth_break and hasattr(caster, "break_stealth"):
            caster.break_stealth(sim)
        ability_target = self.cast_target(caster, target)

        # Route by channel or cast activation (resolved above, before resource spending)
        activation = object()
        prev_activation = getattr(sim, "current_activation", None) if sim is not None else None
        if sim is not None:
            sim.current_activation = activation

        def dispatch_post_activate():
            if sim is not None and hasattr(sim, "triggers") and self.fires_cast_events:
                sim.triggers.dispatch(
                    "on_ability_post_activate",
                    sim,
                    {
                        "caster": caster,
                        "target": ability_target if ability_target is getattr(caster, "ally", None) else target,
                        "enemy_target": target,
                        "ability_spec": self.fqn,
                        "tags": self.tags,
                        "from_actor": 2,
                        "activation": activation,
                    },
                )

        try:
            if act_type == "channel" and act_dur > 0.0:
                self._start_channel(caster, ability_target, sim, act_dur)
                dispatch_post_activate()
            elif act_type == "cast" and act_dur > 0.0 and is_timed_cast:
                caster.active_cast = self
                caster.is_casting = True
                caster.active_cast_started_at = sim.current_time
                caster.active_cast_duration = scaled_cast_time
                from src.swtorsim.events import CastFinishEvent, cast_finish_time
                sim.schedule_absolute(
                    cast_finish_time(sim.current_time, scaled_cast_time, bool(getattr(sim, "frame_timing", False))),
                    CastFinishEvent(
                        caster=caster,
                        target=ability_target,
                        ability=self,
                        entry_effect_ids=list(self.entry_effect_ids),
                    ),
                )
            elif act_type == "cast" and act_dur > 0.0:
                # A cast whose cast time is reduced to 0 resolves now, in the cast-finish order: entry effects, then
                # post-activate (Convection's +10% on Lightning Bolt is removed at the bolt's post-activate).
                for entry_id in self.entry_effect_ids:
                    self.execute_effect(entry_id, caster, ability_target, sim)
                dispatch_post_activate()
            else:
                # Instant: post-activate runs before the entry effects, so what it spends or grants is settled before
                # the hits are calculated and their damage triggers fire. Energize grants Energize_3 (+50% Force crit
                # damage on Shock, 1s) at Shock's post-activate, while Shock's hit removes Energize; War Machine marks
                # Adrenaline Rush at its post-activate for that cast's entry effect; Corrosive Return needs the Tactical
                # Advantage that Corrosive Assault spends at post-activate to be gone when its hit lands.
                dispatch_post_activate()
                for entry_id in self.entry_effect_ids:
                    self.execute_effect(entry_id, caster, ability_target, sim)
        finally:
            if sim is not None:
                sim.current_activation = prev_activation
            if defer_stealth_break:
                caster.break_stealth(sim)

        tracker = getattr(sim, "tracker", None)
        if tracker is not None:
            tracker.log_cast(self.name or self.fqn, target)
            if getattr(getattr(sim, "pre_combat_runner", None), "active", False):
                tracker.pre_combat_casts += 1

        return True

    def _start_channel(self, caster, ability_target, sim, channel_duration: float):
        """Starts a channel. ``channel_duration`` is its length in the game data, before talents and Alacrity.

        In the game data a channel is only a timer. What you see ticking is an effect the ability puts on someone, marked
        "during channel" (passive, with no duration of its own). Effect.execute links every effect the ability applies
        to the running channel. The one with a tick interval then ticks by itself (ChannelEffectTick), and all of the
        "during channel" ones are removed when the channel ends (finish_channel).
        """
        from src.swtorsim.effects import ActiveChannel
        from src.swtorsim.events import ChannelEffectTick, ChannelEndEvent, CHANNEL_END_MARGIN, channel_frame_time

        ignore_alacrity = self.abl_ignore_alacrity or getattr(self.blueprint, "abl_ignore_alacrity", False)
        scaled_duration = (
            caster.calculate_channel_duration(channel_duration, ability=self)
            if hasattr(caster, "calculate_channel_duration")
            else (caster.scale_time_modifier(channel_duration) if not ignore_alacrity else channel_duration)
        )

        channel = ActiveChannel(
            name=self.name,
            total_ticks=0,
            tick_interval=0.0,
            tick_cost=0.0,
            ability=self,
            duration=scaled_duration,
            caster=caster,
            target=ability_target,
        )
        channel.started_at = sim.current_time if sim is not None else None
        channel.ends_at = (channel.started_at + scaled_duration) if channel.started_at is not None else None
        # The ticks and the channel's end land on 0.1 s steps, counted from the channel's start. Its length stays the
        # same (CHANNEL-1 and CHANNEL-2 in docs/findings.md).
        channel.on_frames = bool(getattr(sim, "frame_timing", False)) and channel.started_at is not None
        if channel.on_frames:
            channel.ends_at = channel_frame_time(channel, scaled_duration)
        # Fix the length and the tick speed now, before the channel does anything. Blazing Bolts' first hit gives a speed
        # buff (Supercharged Velocity), and in game that buff doesn't change the channel that gave it (CHANNEL-8 in
        # docs/findings.md).
        tick_by_effect = {
            number: channel_tick_interval(caster, self, eff)
            for number, eff in self.effects.items()
            if getattr(eff, "is_passive", False) and float(getattr(eff, "tick_interval", 0.0) or 0.0) > 0.0
        }
        # Set before the entry effects run: Effect.execute attaches what they apply to this channel.
        caster.active_channel = channel
        caster.is_channeling = True

        # Execute on_apply / entry effects immediately for initial impact
        for entry_id in self.entry_effect_ids:
            self.execute_effect(entry_id, caster, ability_target, sim)

        # If on_apply triggered ability_cancel, do not schedule ticks and return actor to ready
        if getattr(channel, "is_finished", False):
            cleanup_channel_effects(channel, sim)
            if sim is not None:
                from src.swtorsim.events import schedule_next_decision
                schedule_next_decision(caster, getattr(caster, "current_target", ability_target), sim)
            return

        # Find the effect that ticks. The game data has exactly one per channel, and none for Force Choke and Force
        # Stasis. Should there ever be more, they all tick, and the first one is used for the channel's tick count.
        ticking = [
            (holder, key, inst)
            for holder, key, inst in channel.attached_effects
            if _is_channel_bound(inst)
            and float(getattr(getattr(inst, "effect_blueprint", None), "tick_interval", 0.0) or 0.0) > 0.0
            and getattr(holder, "effects", {}).get(key) is inst
        ]
        if len(ticking) > 1:
            sim_log(sim, f"[WARN] {self.name}: {len(ticking)} ticking channel effects; clip counts use the first.")
        for index, (holder, key, inst) in enumerate(ticking):
            blueprint = inst.effect_blueprint
            interval = tick_by_effect.get(getattr(blueprint, "number", None))
            if interval is None:  # applied by this ability but not one of its own effects
                interval = channel_tick_interval(caster, self, blueprint)
            if interval <= 0.0:
                continue
            if index == 0:
                channel.tick_interval = interval
                channel.total_ticks = int(math.floor((scaled_duration + CHANNEL_END_MARGIN) / interval))
                channel.remaining_ticks = channel.total_ticks
            if sim is not None:
                tick_event = ChannelEffectTick(channel, holder, key, inst, interval, counts_for_channel=(index == 0))
                channel.tick_events.append(tick_event)
                if not channel.on_frames:
                    tick_event.schedule(sim, sim.current_time + interval)
                elif interval <= scaled_duration + CHANNEL_END_MARGIN:  # a tick past the end never runs
                    tick_event.schedule(sim, min(channel_frame_time(channel, interval), channel.ends_at))

        if sim is not None:
            if channel.on_frames:
                sim.schedule_absolute(channel.ends_at, ChannelEndEvent(channel))
            else:
                sim.schedule_relative(scaled_duration, ChannelEndEvent(channel))

def handle_invoke_projectile(sim, caster, target, action, ability=None, context=None):
    """Resolves or schedules on_travel_complete for projectile actions based on distance & travel speed."""
    parent_effect = (context or {}).get("effect")
    if parent_effect is None:
        return

    from src.swtorsim.settings import is_projectile_flight_time_enabled, get_default_combat_distance

    floats = action.get("floats")
    travel_speed = float(floats.get("travel_speed", 0.0)) if isinstance(floats, dict) else 0.0

    bools = action.get("bools")
    is_timed_projectile = bool(bools.get("timed_projectile", False)) if isinstance(bools, dict) else False

    time_to_hit = 0.0
    if is_timed_projectile:
        # Timed projectiles (e.g. Saber Throw, Dual Saber Throw) use a fixed flight
        # time (interval "41", seconds) that does not depend on distance or speed.
        # Always active: the flight time toggle only gates distance-based projectiles.
        intervals = action.get("intervals")
        fixed_time = intervals.get("41") if isinstance(intervals, dict) else None
        time_to_hit = max(0.0, float(fixed_time or 0.0))
    elif is_projectile_flight_time_enabled() and travel_speed > 0.0:
        distance = getattr(target, "combat_distance", None)
        if distance is None:
            distance = get_default_combat_distance()
        if distance > 0.0:
            time_to_hit = distance / (travel_speed * 10.0)

    if time_to_hit > 0.0 and sim is not None:
        from src.swtorsim.events import ProjectileImpactEvent
        sim.schedule_relative(
            time_to_hit,
            ProjectileImpactEvent(
                parent_effect,
                caster,
                target,
                ability=ability,
                context=context,
            ),
        )
    else:
        parent_effect.execute_triggered_branches(
            "on_travel_complete",
            sim,
            caster,
            target,
            context=context,
            ability=ability,
        )

def handle_reset_timer(sim, caster, target, action, ability=None, context=None):
    """Resets the duration and ticks of the active effect on owner_entity back to full."""
    if not isinstance(context, dict):
        return

    owner_entity = context.get("owner_entity")
    effect_key = context.get("owner_effect_key")
    if owner_entity is None or effect_key is None:
        return

    active_effect = getattr(owner_entity, "effects", {}).get(effect_key)
    if active_effect is None or getattr(active_effect, "is_expired", False):
        return

    current_time = sim.current_time if sim is not None else 0.0
    duration = getattr(active_effect, "duration", 0.0)
    if duration <= 0.0:
        eff_bp = getattr(active_effect, "effect_blueprint", None)
        duration = float(getattr(eff_bp, "duration", 0.0) if eff_bp else 0.0)

    total_ticks = getattr(active_effect, "total_ticks", 0)
    tick_interval = getattr(active_effect, "tick_interval", None)
    ticking = total_ticks > 0 and bool(tick_interval) and tick_interval > 0.0

    if duration > 0.0:
        from src.swtorsim.events import frame_effect_end
        new_expires_at = current_time + duration
        active_effect.expires_at = new_expires_at
        if getattr(sim, "frame_timing", False):
            new_expires_at = frame_effect_end(active_effect, current_time, new_expires_at)
        # A ticking effect expires through its own final DotTick, exactly like a fresh application.
        # An EffectExpire at the same timestamp would be resolved first and swallow that last tick.
        if sim is not None and not ticking:
            from src.swtorsim.events import EffectExpire
            sim.schedule_absolute(new_expires_at, EffectExpire(owner_entity, effect_key, active_effect))

    if total_ticks > 0:
        active_effect.ticks_remaining = total_ticks
        if sim is not None and ticking:
            # Parsed logs show the next natural tick lands one full tick interval after a reset, so
            # restart the tick phase: invalidate the pending DotTick and schedule a fresh one.
            from src.swtorsim.events import DotTick
            active_effect.tick_generation = getattr(active_effect, "tick_generation", 0) + 1
            source = getattr(active_effect, "caster_ref", None) or caster
            tick = DotTick(
                source,
                owner_entity,
                active_effect,
                effect_key=effect_key,
                frame_anchor=getattr(active_effect, "frame_anchor", None),
            )
            sim.schedule_absolute(tick.next_tick_time(current_time), tick)

    # A reset is a refresh in the game: the effect's on_refresh branches run, as on a reapply [log] (a Vengeance parse
    # shows Bleeding (Shatter), whose tick branch also triggers on_refresh, dealing 2 instant ticks on every
    # Hemophilic Slash Ravage reset, while Eviscerate / Draining Scream, whose tick branches do not, deal 1).
    eff_bp = getattr(active_effect, "effect_blueprint", None)
    if eff_bp is not None and hasattr(eff_bp, "execute_triggered_branches"):
        branch_ctx = dict(context)
        branch_ctx["stack_multiplier"] = damage_stack_multiplier(active_effect)
        branch_ctx["current_stacks"] = getattr(active_effect, "stacks", 1)
        branch_ctx["active_effect"] = active_effect
        branch_ctx["owner_effect_key"] = effect_key
        branch_ctx["owner_entity"] = owner_entity
        eff_bp.execute_triggered_branches(
            "on_refresh",
            sim,
            getattr(active_effect, "caster_ref", None) or caster,
            owner_entity,
            context=branch_ctx,
            ability=getattr(active_effect, "ability_ref", None) or ability,
            include_untriggered=False,
        )

def handle_modify_active_duration(sim, caster, target, action, ability=None, context=None):
    """Modifies the active duration of target effect(s) by adding action['duration'] seconds."""
    duration_delta = float(action.get("duration", 0.0) or 0.0)
    if duration_delta == 0.0:
        intervals = action.get("intervals")
        if isinstance(intervals, dict) and "18" in intervals:
            duration_delta = float(intervals["18"] or 0.0)
    if duration_delta == 0.0:
        return

    # Determine target actor (1 = caster, 2 = target)
    ints = action.get("ints")
    actor_id = ints.get("actor", 1) if isinstance(ints, dict) else 1
    actor = caster if actor_id == 1 else target
    if actor is None or not hasattr(actor, "effects"):
        return

    action_tags = frozenset(action.get("tags") or [])
    current_time = sim.current_time if sim is not None else 0.0

    matching_effects = []
    if action_tags:
        for eff_key, eff_inst in actor.effects.items():
            if getattr(eff_inst, "is_expired", False):
                continue
            eff_tags = getattr(eff_inst, "tags", frozenset())
            if eff_tags & action_tags:
                matching_effects.append((eff_key, eff_inst))
    else:
        if isinstance(context, dict):
            owner_key = context.get("owner_effect_key")
            if owner_key and owner_key in actor.effects:
                eff_inst = actor.effects[owner_key]
                if not getattr(eff_inst, "is_expired", False):
                    matching_effects.append((owner_key, eff_inst))

    for eff_key, active_eff in matching_effects:
        if active_eff.expires_at is not None:
            due_at = getattr(active_eff, "due_at", None)
            if due_at is not None:
                # Frame timing: move the exact end, then put it on its frame.
                from src.swtorsim.events import frame_effect_end
                new_expires_at = frame_effect_end(
                    active_eff, active_eff.frame_anchor, max(current_time, due_at + duration_delta)
                )
            else:
                new_expires_at = max(current_time, active_eff.expires_at + duration_delta)
                active_eff.expires_at = new_expires_at
            if sim is not None:
                from src.swtorsim.events import EffectExpire
                sim.schedule_absolute(new_expires_at, EffectExpire(actor, eff_key, active_eff))

def _resolve_state_actor(caster, target, action):
    """Resolves whether a state-changing action applies to the caster or the target."""
    if not isinstance(action, dict):
        return caster
    if action.get("to_actor") == "target" or action.get("ints", {}).get("actor") == 2:
        return target
    return caster


def handle_take_cover(caster, target, action, is_portable: bool = False):
    """Sets the actor in cover state."""
    actor = _resolve_state_actor(caster, target, action)
    if actor is not None:
        actor.is_in_cover = True
        if is_portable:
            actor.is_in_portable_cover = True


def handle_leave_cover(caster, target, action):
    """Clears the actor's cover state."""
    actor = _resolve_state_actor(caster, target, action)
    if actor is not None:
        actor.is_in_cover = False
        actor.is_in_portable_cover = False


def handle_become_stealthed(caster, target, action):
    """Enters stealth mode on the actor."""
    actor = _resolve_state_actor(caster, target, action)
    if actor is not None:
        actor.is_stealthed = True


def handle_enter_combat(caster, target, action, sim=None):
    """Puts the actor into combat state."""
    actor = _resolve_state_actor(caster, target, action)
    if actor is not None:
        actor.in_combat = True
        if sim is not None and hasattr(sim, "triggers"):
            sim.triggers.dispatch("on_enter_combat", sim, {"caster": caster, "target": target, "actor": actor})


def handle_exit_combat(caster, target, action, sim=None):
    """Drops the actor from combat state."""
    actor = _resolve_state_actor(caster, target, action)
    if actor is not None:
        actor.in_combat = False
        if sim is not None and hasattr(sim, "triggers"):
            sim.triggers.dispatch("on_exit_combat", sim, {"caster": caster, "target": target, "actor": actor})

def handle_grant_immunity(sim, caster, target, action, context=None):
    """Handles effAction_GrantImmunity by registering immunity tags on the target or active effect."""
    actor = _resolve_state_actor(caster, target, action) or target or caster
    if actor is None:
        return True
    tags = action.get("tags") or []
    if not tags:
        val = (action.get("strings") or {}).get("tag")
        if val:
            tags = [t.strip() for t in val.split(",") if t.strip()]
    if not tags:
        return True
    active_effect = (context or {}).get("active_effect")
    if active_effect is not None and hasattr(active_effect, "immunities"):
        active_effect.immunities.update(tags)
    elif hasattr(actor, "_base_immunities"):
        actor._base_immunities.update(tags)
    return True

def cleanup_channel_effects(channel, sim):
    """Cleans up channel-bound active effects applied during the channel, executing their on_pre_remove triggers."""
    if channel is None:
        return
    attached = getattr(channel, "attached_effects", [])
    if not attached:
        return
    for actor, effect_key, eff_inst in list(attached):
        # Only the channel's passive effects end with it; effects with their own duration run on their own clock.
        if not _is_channel_bound(eff_inst):
            continue
        effects_dict = getattr(actor, "effects", {})
        if effect_key in effects_dict and effects_dict[effect_key] is eff_inst:
            bp = getattr(eff_inst, "effect_blueprint", None)
            ability = getattr(eff_inst, "ability_ref", None) or getattr(channel, "ability", None)
            caster = getattr(eff_inst, "caster_ref", None) or getattr(channel, "caster", None)
            if bp and hasattr(bp, "execute_triggered_branches") and not getattr(eff_inst, "pre_remove_fired", False):
                eff_inst.pre_remove_fired = True
                expire_ctx = {
                    "stack_multiplier": damage_stack_multiplier(eff_inst),
                    "current_stacks": getattr(eff_inst, "stacks", 1),
                    "active_effect": eff_inst,
                    "owner_effect_key": effect_key,
                    "owner_entity": actor,
                    "effect": bp,
                }
                bp.execute_triggered_branches(
                    "on_pre_remove",
                    sim,
                    caster,
                    actor,
                    context=expire_ctx,
                    ability=ability,
                )
            actor.cleanup_expired_effects([effect_key])


CHANNEL_TIME_STATS = frozenset({"63", "STAT_abl_time_channeling"})


def _is_channel_bound(eff_inst) -> bool:
    """True for an effect that lasts exactly as long as the channel that applied it.

    In the game data these are the passive effects (effIsPassive, shown as "during channel"). None of them has a
    duration of its own. For an effect without game data we go by that: no duration means it belongs to the channel.
    """
    blueprint = getattr(eff_inst, "effect_blueprint", None)
    if blueprint is not None:
        return bool(getattr(blueprint, "is_passive", False))
    return not getattr(eff_inst, "duration", 0.0) > 0.0


def channel_tick_interval(caster, ability, effect) -> float:
    """Seconds between a channel's ticks, after talents (stat 67) and speed bonuses.

    The ticks use the same speed as the channel itself: Alacrity plus the channel-speed bonus (stat 257), or neither if
    the ability ignores Alacrity. So a buff that shortens the channel never costs a tick: Penetrating Blasts keeps its 5
    ticks under Sniper Volley (CHANNEL-8 in docs/findings.md).
    """
    raw_tick = float(getattr(effect, "tick_interval", 0.0) or 0.0)
    if raw_tick <= 0.0:
        return 0.0
    tick = (
        caster.calculate_effect_tick(raw_tick, ability=ability, effect=effect)
        if hasattr(caster, "calculate_effect_tick")
        else raw_tick
    )
    if getattr(ability, "abl_ignore_alacrity", False) or getattr(getattr(ability, "blueprint", None), "abl_ignore_alacrity", False):
        return tick
    if hasattr(caster, "channel_speed_bonus") and hasattr(caster, "stats"):
        return tick / (1.0 + caster.stats.get("Alacrity", 0.0) + caster.channel_speed_bonus(ability))
    return caster.scale_time_modifier(tick) if hasattr(caster, "scale_time_modifier") else tick


def finish_channel(channel, sim, successful: bool, schedule_next: bool = False, pull_last_tick: bool = False) -> bool:
    """Ends a channel, whatever ended it: its time ran out, another cast, a cancel or an interrupt.

    In this order:

    1. Ticks that still count land.
    2. The caster is free again.
    3. Everything that waits for "a channel ended" runs (on_channeling_ended). The channel's own effect is still on, so
       it can react too, as Kolto Waves does when it is cut short.
    4. The channel's "during channel" effects are removed.
    5. If ``schedule_next``, the rotation is asked what to do next.

    ``successful``: the channel ran its full length.
    ``pull_last_tick``: a press ended it. If the press came late enough, the last tick still lands and the channel
    counts as completed (CHANNEL-3 and CHANNEL-6 in docs/findings.md).

    Returns False if the channel was already over, or if one of those last ticks ended it.
    """
    if channel is None or getattr(channel, "is_finished", False):
        return False
    early_end = False
    if not successful and sim is not None and getattr(channel, "on_frames", False):
        # Which ticks still land? One that is due at this very moment always does (CHANNEL-7 in docs/findings.md). The
        # last tick also does if a press ended the channel at most one step before it (CHANNEL-3). All others are lost.
        from src.swtorsim.events import CHANNEL_END_MARGIN, channel_exact_end, channel_normal_end, channel_pull_time
        pull_at = channel_pull_time(channel) if pull_last_tick else None
        pulling = pull_at is not None and sim.current_time >= pull_at - CHANNEL_END_MARGIN
        early_end = pulling
        if pulling and getattr(channel, "caster", None) is not None:
            # Remember when this channel would have ended: the timers of the next ability need it (apply_cooldown_locks).
            channel.caster.pulled_channel_end = (
                sim.current_time, channel_normal_end(channel), channel_exact_end(channel)
            )
        for tick_event in list(getattr(channel, "tick_events", ())):
            # Running a tick can queue the next one, and that one may have to land now as well. So look again each time.
            while tick_event.due_at is not None:
                due_now = tick_event.due_at <= sim.current_time + CHANNEL_END_MARGIN
                is_last = (
                    getattr(tick_event, "counts_for_channel", False)
                    and getattr(tick_event, "ticks_done", 0) + 1 >= getattr(channel, "total_ticks", 0)
                )
                if not (due_now or (pulling and is_last)):
                    break
                tick_event.run_early(sim)
                if getattr(channel, "is_finished", False):
                    return False  # that tick cancelled the channel itself
    if early_end:
        # The channel counts as completed, so effects that need a full channel still happen (Maddening Torrent's
        # Deathmark, Force Torrent's Force). This is an assumption: no log shows it (CHANNEL-6 in docs/findings.md).
        successful = True
        channel.early_ended = True  # tells the cast timeline (cast_timeline.py) that the channel was not cut short
    caster = getattr(channel, "caster", None)
    channel.is_finished = True
    if caster is not None and getattr(caster, "active_channel", None) is channel:
        caster.active_channel = None
        caster.is_channeling = False
    ability = getattr(channel, "ability", None)
    if sim is not None and hasattr(sim, "triggers"):
        sim.triggers.dispatch(
            "on_channeling_ended",
            sim,
            {
                "caster": caster,
                "target": getattr(channel, "target", None),
                "enemy_target": getattr(channel, "target", None),
                "ability_spec": getattr(ability, "fqn", None),
                "tags": getattr(ability, "tags", ()),
                "is_successful": successful,
            },
        )
    cleanup_channel_effects(channel, sim)
    if schedule_next and sim is not None and caster is not None:
        from src.swtorsim.events import schedule_next_decision
        # Self-target channels (Force Barrier) target the caster; the rotation resumes on the caster's enemy target.
        schedule_next_decision(caster, getattr(caster, "current_target", getattr(channel, "target", None)), sim)
    return True


def handle_ability_cancel(caster, target, action):
    """Cancels active channel or cast on the actor."""
    actor = _resolve_state_actor(caster, target, action)
    if actor is None:
        return
    active_channel = getattr(actor, "active_channel", None)
    if active_channel is not None:
        finish_channel(active_channel, getattr(actor, "_sim_ref", None), successful=False)
        actor.active_channel = None
        actor.is_channeling = False

    active_cast = getattr(actor, "active_cast", None)
    if active_cast is not None:
        actor.active_cast = None
        actor.is_casting = False


def handle_cooldown_action(sim, caster, action, ability=None, context=None):
    """Triggers a cooldown on the ability or specified ability spec."""
    if caster is None or sim is None:
        return

    target_abl = ability
    if target_abl is None and isinstance(context, dict):
        target_abl = context.get("ability")

    ints = action.get("ints", {})
    spec = ints.get("timer_spec") or ints.get("ability_spec") or action.get("ability_spec")
    if spec and hasattr(caster, "ability_db") and spec in caster.ability_db:
        target_abl = caster.ability_db[spec]

    if target_abl is None:
        return

    cd_val = float(getattr(target_abl, "cooldown", 0.0) or 0.0)
    if cd_val <= 0.0:
        bp = getattr(target_abl, "blueprint", None)
        cd_val = float(getattr(bp, "cooldown", 0.0) or 0.0)

    custom_cd = action.get("floats", {}).get("duration") or action.get("duration")
    if custom_cd is not None and float(custom_cd) > 0.0:
        cd_val = float(custom_cd)

    if cd_val > 0.0:
        ignore_alacrity = bool(action.get("bools", {}).get("ignore_alacrity", False))
        if ignore_alacrity:
            final_cd = cd_val
        elif hasattr(caster, "calculate_cooldown"):
            final_cd = caster.calculate_cooldown(cd_val, ability=target_abl)
        else:
            final_cd = cd_val
        abl_name = getattr(target_abl, "name", None) or getattr(target_abl, "fqn", "")
        current_cd = caster.cooldowns.get(abl_name, 0.0)
        new_cd = round(sim.current_time + final_cd, 4)
        caster.cooldowns[abl_name] = max(current_cd, new_cd)


GCD_STALL_SECONDS = 0.1


def _gcd_stall_delay(caster) -> float:
    """Lag model: sometimes makes the GCD 0.1 s longer. ``caster.gcd_stall`` is the chance.

    At 0 no random number is drawn, so a fight with a fixed seed stays exactly the same.
    """
    chance = getattr(caster, "gcd_stall", 0.0)
    if chance > 0.0 and random.random() < chance:
        return GCD_STALL_SECONDS
    return 0.0


def early_end_clock_start(caster, now: float) -> float:
    """When the timers of something ``caster`` starts at ``now`` begin to count.

    Normally that is ``now``. Right after a channel was ended early, it is the moment that channel would have ended
    (CHANNEL-4 in docs/findings.md; for cooldowns and recharges this is an assumption). An instant's GCD uses
    early_end_gcd_start instead.

    ``caster.pulled_channel_end`` holds the last early end: (press, normal end, exact time the last tick was due). One
    left over from an earlier fight is ignored, because its press lies after ``now``.
    """
    record = getattr(caster, "pulled_channel_end", None)
    if not record or record[1] is None:
        return now
    pressed_at, normal_end = record[0], record[1]
    if pressed_at - 1e-6 <= now < normal_end:
        return normal_end
    return now


def early_end_gcd_start(caster, now: float):
    """When an instant's GCD begins to count right after a channel was ended early. ``None`` at any other time.

    Returns ``(start, step)``. ``start`` is ``now``, or the exact time the last tick was due if that is later. ``step`` is
    one of that channel's steps; the GCD ends on a step counted from there (CHANNEL-4 in docs/findings.md).
    """
    record = getattr(caster, "pulled_channel_end", None)
    if not record or len(record) < 3 or record[1] is None or record[2] is None:
        return None
    pressed_at, normal_end, exact_end = record[0], record[1], record[2]
    if pressed_at - 1e-6 <= now < normal_end:
        return max(now, exact_end), normal_end
    return None


def handle_global_cooldown(sim, caster, action):
    """Triggers a global cooldown lock on the actor."""
    if caster is None or sim is None:
        return
    base_gcd = float(
        action.get("duration")
        or (action.get("intervals", {}).get("18") if isinstance(action.get("intervals"), dict) else None)
        or (action.get("floats", {}).get("duration") if isinstance(action.get("floats"), dict) else None)
        or 1.5
    )
    if hasattr(caster, "calculate_gcd"):
        gcd = caster.calculate_gcd(base_gcd)
    else:
        gcd = base_gcd
    caster.next_gcd = max(getattr(caster, "next_gcd", 0.0), round(sim.current_time + gcd, 4))
    caster.gcd_ends_at = caster.next_gcd


def handle_custom_action(sim, caster, target, action, context=None):
    """Handles engine-level custom action hooks (such as programmatic ability triggers)."""
    if caster is None:
        return
    ints = action.get("ints", {}) if isinstance(action, dict) else {}
    param1 = str(ints.get("param1", ""))

    # 6855115466292073041: BioWare programmatic ability trigger hook
    # (used by Force Cloak, Cloaking Screen, Disappearing Act, and Shoulder Cannon)
    if param1 == "6855115466292073041":
        spec = ints.get("param2")
        if not spec:
            return
        target_abl = getattr(caster, "ability_db", {}).get(spec)
        if target_abl is None:
            return

        # The triggered ability runs against the branch's own target: the caster for the stealth
        # abilities (non-aggressive, so their branch target is the caster), the enemy for Shoulder Cannon.
        hook_target = target if target is not None else caster
        entry_effect_ids = getattr(target_abl, "entry_effect_ids", ()) or ()
        for entry_id in entry_effect_ids:
            if hasattr(target_abl, "execute_effect"):
                target_abl.execute_effect(entry_id, caster, hook_target, sim, context=context)
