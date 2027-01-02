"""Runtime state representations for active buffs, debuffs, DoTs, and channeled abilities."""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from src.swtorsim.healing_math import calculate_absorb
from src.swtorsim.modifiers import Modifier, extract_targets

_CHARGE_MAX_STATS = frozenset({"61", "STAT_eff_charges_max"})
_CHARGE_INITIAL_STATS = frozenset({"60", "STAT_eff_charges_initial"})
_CHARGE_CAP_STATS = _CHARGE_MAX_STATS | _CHARGE_INITIAL_STATS


def _charge_mod_applies(mod, *, fqn, name, tags) -> bool:
    """True when a max/initial-charge modifier names this effect's ability, display name, or tags."""
    if mod.applies_to(ability_fqn=fqn, ability_tags=tags):
        return True
    return bool(name) and mod.applies_to(ability_fqn=name)


def _blueprint_charge_max(eff) -> int:
    """Stack cap declared on the effect blueprint, before STAT_eff_charges_max."""
    bp = getattr(eff, "effect_blueprint", None)
    stack_charge = getattr(bp, "stack_charge", None) if bp is not None else None
    if isinstance(stack_charge, dict) and "max" in stack_charge:
        return int(stack_charge.get("max") or 1)
    if isinstance(stack_charge, dict):
        return int(stack_charge.get("nr_occurances", getattr(eff, "max_stacks", 1)) or 1)
    return int(getattr(eff, "max_stacks", 1) or 1)


def _effect_charge_mods(eff):
    if getattr(eff, "is_expired", False):
        return ()
    getter = getattr(eff, "get_effective_modifiers", None)
    mods = getter() if getter is not None else getattr(eff, "modifiers", None)
    return tuple(m for m in (mods or ()) if str(m.stat) in _CHARGE_CAP_STATS)


def reconcile_charge_caps(entity, removed_mods=()) -> None:
    """Rebuild stack caps from the blueprint plus the charge modifiers currently on this entity.

    A modifier applied in the same cast as the effect it raises (Boiling Point's +1 max charge lands
    on post-activate, after Thermal Yield's stack effect already exists) has to update that effect
    in place. Removing the modifier returns the cap to the blueprint.
    """
    effects = getattr(entity, "effects", None)
    if not effects:
        return
    live = []
    for eff in effects.values():
        mods = _effect_charge_mods(eff)
        if mods:
            live.append(mods)
    removed = tuple(m for m in (removed_mods or ()) if str(m.stat) in _CHARGE_MAX_STATS)
    if not live and not removed:
        return
    for eff in effects.values():
        if getattr(eff, "is_expired", False):
            continue
        fqn = getattr(eff, "fqn", None)
        name = getattr(eff, "name", None)
        tags = getattr(eff, "tags", frozenset()) or frozenset()
        matched = any(
            _charge_mod_applies(mod, fqn=fqn, name=name, tags=tags)
            for mods in live
            for mod in mods
            if str(mod.stat) in _CHARGE_MAX_STATS
        ) or any(_charge_mod_applies(mod, fqn=fqn, name=name, tags=tags) for mod in removed)
        if not matched:
            continue
        max_stacks = _blueprint_charge_max(eff)
        for mods in live:
            for mod in mods:
                if str(mod.stat) not in _CHARGE_MAX_STATS:
                    continue
                if not _charge_mod_applies(mod, fqn=fqn, name=name, tags=tags):
                    continue
                if mod.is_percent:
                    max_stacks = int(round(max_stacks * (1.0 + float(mod.value))))
                else:
                    max_stacks += int(mod.value)
        max_stacks = max(1, max_stacks)
        eff.max_stacks = max_stacks
        if getattr(eff, "stacks", 1) > max_stacks:
            eff.stacks = max_stacks


def damage_stack_multiplier(eff) -> int:
    """Damage multiplier from an effect's stacks: its stack count only when its stacks scale damage
    (scales_with_stack_charge), else 1."""
    stacks = getattr(eff, "stacks", 1)
    return stacks if getattr(eff, "scales_with_stacks", False) else 1


_STAT_CHANGE_ACTIONS = frozenset(
    ("modify_stat", "modify_meta_stat", "apply_conditional_meta_stat_mod", "apply_conditional_stat_mod")
)


def _is_unscoped_meta_stat(action: Dict[str, Any]) -> bool:
    """True for a modify_meta_stat that names no ability or tag: it changes nothing.

    A meta stat is per ability; every one in the game data names its abilities or tags except Critical Stims and
    Critical Feeling (stat 166), whose armor pen does not show in a live log (Collateral Strike 4151 with and without).
    """
    return action.get("action_type") == "modify_meta_stat" and not extract_targets(action)


def _branch_parts(branch: Any):
    """(triggers, conditions, actions) of a raw branch dict or an ``abilities.Branch``."""
    if isinstance(branch, dict):
        return branch.get("triggers") or [], branch.get("conditions"), branch.get("actions") or []
    return (getattr(branch, "triggers", None) or [], getattr(branch, "conditions", None),
            getattr(branch, "actions", None) or [])


def _absorb_pool(raw_branches, ability, tags, caster, target) -> int:
    """Size of the absorb bubble an effect puts up, 0 when it has none. Its ``absorb_damage`` action waits for a hit on
    the owner, so the size is worked out here, when the effect goes up."""
    for branch in raw_branches:
        for action in _branch_parts(branch)[2]:
            if action.get("action_type") == "absorb_damage":
                all_tags = frozenset(tags) | frozenset(getattr(ability, "tags", None) or ())
                return calculate_absorb(caster, action, target, getattr(ability, "fqn", None), all_tags)
    return 0


def _mentions_stack_condition(node: Any) -> bool:
    """True when a branch's condition tree tests the effect's own stack count (``if_stack_charge``)."""
    if isinstance(node, dict):
        if node.get("type") == "if_stack_charge":
            return True
        return any(_mentions_stack_condition(v) for v in node.values())
    if isinstance(node, (list, tuple)):
        return any(_mentions_stack_condition(v) for v in node)
    return False


def _stack_trigger_floor(triggers: List[Any], initial_stacks: int) -> Optional[int]:
    """Lowest stack count at which a branch's stat changes hold, from its triggers; None = from creation.

    Only a branch whose every trigger is ``on_stack_charge_increased`` waits for stacks: its count N means
    "from N stacks" (the rule the engine uses to run these branches, abilities.py), a missing count means
    "after any increase". Any other trigger (on_apply, untriggered, ...) keeps today's behaviour: from creation.
    """
    if not triggers:
        return None
    floor = None
    for trig in triggers:
        name = trig.get("trigger") if isinstance(trig, dict) else getattr(trig, "trigger", None)
        if name != "on_stack_charge_increased":
            return None
        ints = (trig.get("ints") if isinstance(trig, dict) else getattr(trig, "ints", None)) or {}
        count = int(ints.get("count") or 0)
        level = count if count > 0 else initial_stacks + 1
        floor = level if floor is None else min(floor, level)
    return floor


def _is_stack_gated(raw_branches: List[Any], initial_stacks: int) -> bool:
    """True when some stat-changing branch depends on the stack count (stack trigger or if_stack_charge)."""
    for branch in raw_branches or ():
        triggers, conditions, actions = _branch_parts(branch)
        if not any(isinstance(a, dict) and a.get("action_type") in _STAT_CHANGE_ACTIONS for a in actions):
            continue
        if _stack_trigger_floor(triggers, initial_stacks) is not None or _mentions_stack_condition(conditions):
            return True
    return False


def _resolve_branch_modifiers(
    raw_branches: List[Any],
    caster: Any = None,
    target: Any = None,
    sim: Any = None,
    stacks: int = 1,
    max_stacks: Optional[int] = None,
) -> tuple[List[Modifier], List[Dict[str, Any]], Optional[List[Optional[tuple]]]]:
    """Evaluates branch conditions and ``run_if_none_ran`` rules in index order to collect active ``Modifier`` instances and serialized branches.

    Args:
        raw_branches: Sequence of raw branch dicts (from JSON) or ``abilities.Branch`` objects.
        caster: Source entity applying or owning the effect.
        target: Target entity receiving the effect (defaults to ``caster`` when ``None``).
        sim: Optional ``Simulation`` instance for time/cooldown condition checks.
        stacks: Initial stack/charge count passed into the condition evaluation context.
        max_stacks: Stack cap; with it, stat changes that depend on the stack count get a per-level gate.

    Returns:
        ``(parsed_modifiers, serialized_branches, modifier_gates)``. Without stack-dependent stat changes,
        ``modifier_gates`` is None and the modifiers are those of the branches that pass at ``stacks``.
        Otherwise the branches are evaluated once per stack level 1..max_stacks (``if_stack_charge`` reads
        that level; a branch triggered only by ``on_stack_charge_increased`` counts from its trigger count),
        ``parsed_modifiers`` holds every change that holds at some level and ``modifier_gates`` runs parallel
        to it: None = every level, else a tuple of booleans by level (1-based; levels above it use the last).
        ``serialized_branches`` is always the pass at ``stacks``, trigger counts ignored, as before.
    """
    parsed_modifiers, serialized_branches = _resolve_branches_at(
        raw_branches, caster, target, sim, stacks, None
    )
    if not max_stacks or max_stacks <= 1 or not _is_stack_gated(raw_branches, stacks):
        return _keep_last_per_slot(parsed_modifiers), serialized_branches, None

    levels = list(range(1, int(max_stacks) + 1))
    held: Dict[tuple, set] = {}
    built: Dict[tuple, Modifier] = {}
    for level in levels:
        # Within one effect a later stat change on the same slot sets it (replaces the earlier one), per level.
        winners: Dict[tuple, tuple] = {}
        for key in _resolve_branches_at(raw_branches, caster, target, sim, level, stacks, keys_only=True):
            if key not in built:
                b_pos, a_pos = key
                built[key] = _modifier_from_action(_branch_parts(raw_branches[b_pos])[2][a_pos])
            winners[_modifier_slot(built[key])] = key
        for key in winners.values():
            held.setdefault(key, set()).add(level)
    modifiers: List[Modifier] = []
    gates: List[Optional[tuple]] = []
    for key in sorted(held):
        modifiers.append(built[key])
        on = held[key]
        gates.append(None if len(on) == len(levels) else tuple(level in on for level in levels))
    return modifiers, serialized_branches, gates


def _modifier_slot(mod: Modifier) -> tuple:
    """What a stat change sets: its stat, flat or percent, targets and conditional parts. Two changes of one effect
    on the same slot do not add; the later one (branch / action order) replaces the earlier one."""
    return (
        str(mod.stat),
        bool(mod.is_percent),
        frozenset(mod.targets or ()),
        getattr(mod, "conditional_tag", None),
        getattr(mod, "actor", None),
        bool(getattr(mod, "require_owner", False)),
        getattr(mod, "mod_type", None),
    )


def _keep_last_per_slot(mods: List[Modifier]) -> List[Modifier]:
    """The effect's stat changes with each slot set by its last change (see _modifier_slot), in their order."""
    last: Dict[tuple, int] = {}
    for i, mod in enumerate(mods):
        last[_modifier_slot(mod)] = i
    if len(last) == len(mods):
        return mods
    keep = set(last.values())
    return [mod for i, mod in enumerate(mods) if i in keep]


def _modifier_from_action(action: Dict[str, Any]) -> Modifier:
    action_type = action.get("action_type")
    if action_type == "modify_stat":
        return Modifier.from_modify_stat(action)
    if action_type == "modify_meta_stat":
        return Modifier.from_modify_meta_stat(action)
    return Modifier.from_conditional_stat_mod(action)


def _resolve_branches_at(raw_branches, caster, target, sim, stacks, initial_stacks, keys_only=False):
    """One pass over the branches at a stack count. ``initial_stacks`` None ignores triggers (the creation pass);
    otherwise a branch triggered only by stack increases must have reached its count. With ``keys_only`` returns
    the (branch position, action position) of each stat change that holds, else (modifiers, serialized branches)."""
    parsed_modifiers: List[Modifier] = []
    serialized_branches: List[Dict[str, Any]] = []
    held_keys: List[tuple] = []
    executed_branches: set[int] = set()
    branch_ctx = {
        "stack_multiplier": stacks,
        "current_stacks": stacks,
        "stacks": stacks,
        "charges": stacks,
    }
    actual_target = target if target is not None else caster

    for idx, branch in enumerate(raw_branches or ()):
        if isinstance(branch, dict):
            b_index = branch.get("index", idx + 1)
            branch_conditions = branch.get("conditions")
            run_if_none = branch.get("run_if_none_ran") or []
            actions = branch.get("actions") or []
            target_overrides = branch.get("target_overrides") or []
            serialized_branch = branch
        else:
            b_index = getattr(branch, "index", idx + 1)
            branch_conditions = getattr(branch, "conditions", None)
            run_if_none = getattr(branch, "run_if_none_ran", None) or []
            actions = getattr(branch, "actions", None) or []
            target_overrides = getattr(branch, "target_overrides", None) or []
            serialized_branch = {
                "index": b_index,
                "triggers": getattr(branch, "triggers", []),
                "conditions": branch_conditions,
                "actions": actions,
                "target_overrides": target_overrides,
                "run_if_none_ran": run_if_none,
                "is_attack": getattr(branch, "is_attack", False),
            }

        if run_if_none and any(b in executed_branches for b in run_if_none):
            continue

        if initial_stacks is not None:
            floor = _stack_trigger_floor(_branch_parts(branch)[0], initial_stacks)
            if floor is not None and stacks < floor:
                continue

        if branch_conditions:
            from src.swtorsim.requirements import validate_all
            if not validate_all(
                branch_conditions,
                caster,
                actual_target,
                sim=sim,
                context=branch_ctx,
            ):
                continue

        executed_branches.add(b_index)
        serialized_branches.append(serialized_branch)

        for a_pos, action in enumerate(actions):
            if not isinstance(action, dict) or action.get("action_type") not in _STAT_CHANGE_ACTIONS:
                continue
            if _is_unscoped_meta_stat(action):
                continue
            if keys_only:
                held_keys.append((idx, a_pos))
            else:
                parsed_modifiers.append(_modifier_from_action(action))

    if keys_only:
        return held_keys
    return parsed_modifiers, serialized_branches


class ActiveDot:
    """Tracks tick timing and state for active Damage-over-Time (DoT) effects."""
    __slots__ = ['name', 'interval', 'ticks_remaining', 'action_data']

    def __init__(self, name, interval, ticks_remaining, action_data: dict):
        self.name = name
        self.interval = interval
        self.ticks_remaining = ticks_remaining
        self.action_data = action_data


class ActiveChannel:
    """A channel in progress: a timer of the channel's length.

    The channel does not tick itself; its own passive effect ("during channel" in the game data) ticks on the
    channel's clock (events.py :: ChannelEffectTick). ``total_ticks`` / ``tick_interval`` / ``current_tick`` record
    that effect's ticks for clipping (rotation.py) and the cast timeline; they do not drive anything.
    """

    def __init__(
        self,
        name: str,
        action_data: Optional[dict] = None,
        total_ticks: int = 0,
        tick_interval: float = 1.0,
        tick_cost: float = 0.0,
        ability: Any = None,
        duration: float = 0.0,
        caster: Any = None,
        target: Any = None,
    ):
        self.name = name
        self.action_data = action_data or {}
        self.total_ticks = total_ticks
        self.remaining_ticks = total_ticks
        self.current_tick = 0
        self.tick_interval = tick_interval
        self.tick_cost = tick_cost
        self.ability = ability
        self.duration = duration
        self.caster = caster
        self.target = target
        self.is_finished = False
        self.started_at: Optional[float] = None  # sim time the channel began (clip gate)
        self.ends_at: Optional[float] = None  # sim time the channel ends unless clipped / cancelled
        self.stopped_at: Optional[float] = None  # sim time a step's stop policy ended it (rotation.py :: parse_stop_policy)
        self.early_ended = False  # ended by a press in the early-end window, last tick fired (abilities.py :: finish_channel)
        self.on_frames = False  # frame timing: ticks and end land on 0.1 s server frames (events.py :: channel_frame_time)
        self.attached_effects: list = []
        self.tick_events: list = []  # ChannelEffectTick events of the channel's ticking effect(s)


@dataclass
class ActiveEffect:
    """A live effect instance running on an actor."""

    # Identity
    fqn: str
    name: str
    number: int = 1
    tags: frozenset = frozenset()

    @property
    def canonical_id(self) -> str:
        if self.fqn and self.number is not None:
            return f"{self.fqn}:{self.number}"
        return self.fqn or self.name or f"effect_{id(self)}"

    # Timers
    expires_at: Optional[float] = None
    duration: float = 0.0
    tick_interval: Optional[float] = None

    # Stacks / Charges
    stacks: int = 1
    max_stacks: int = 1
    initial_stacks: int = 1
    scales_with_stacks: bool = False
    is_by_tag: bool = False
    slot_type: Optional[str] = None

    @property
    def charges(self) -> int:
        return self.stacks

    @charges.setter
    def charges(self, value: int):
        self.stacks = value

    @property
    def max_charges(self) -> int:
        return self.max_stacks

    # Payloads
    modifiers: List[Modifier] = field(default_factory=list)
    # Parallel to ``modifiers`` when some depend on the stack count (see _resolve_branch_modifiers): None = always,
    # else booleans by stack level. None for the whole list = no stack-dependent stat changes.
    modifier_gates: Optional[List[Optional[tuple]]] = None
    branches: List[Dict[str, Any]] = field(default_factory=list)
    immunities: set[str] = field(default_factory=set)

    # State
    is_passive: bool = False
    is_hidden: bool = False
    is_expired: bool = False
    icon: Optional[str] = None
    total_ticks: int = 0
    ticks_remaining: int = 0
    tick_generation: int = 0  # bumped by reset_timer so a pending DotTick on the old tick phase is discarded
    # Unscaled ticks inside an Alacrity-scaled duration (entities.py :: apply_effect, Supercharged Burn): the effect
    # ends on its own timer after the last whole tick, not on that tick (events.py :: DotTick).
    ends_on_timer: bool = False
    # Frame timing (events.py :: frame_effect_end): exact end before rounding to a server frame, and the time frames
    # are counted from. None = expires_at is exact.
    due_at: Optional[float] = None
    frame_anchor: Optional[float] = None
    owner_id: Optional[str] = None
    effect_blueprint: Any = field(default=None, repr=False, compare=False)
    ability_ref: Any = field(default=None, repr=False, compare=False)
    caster_ref: Any = field(default=None, repr=False, compare=False)
    absorb_pool: int = 0  # size of the absorb bubble this effect is; 0 = no bubble
    absorb_counted_at: Optional[float] = None  # when it was added to the totals (entities.py :: _count_absorb)
    # on_pre_remove runs once per instance, whichever path removes the effect (expiry, remove_effect, dispel, 0 stacks)
    pre_remove_fired: bool = field(default=False, repr=False, compare=False)
    # on_timer_expired branches armed by the application that made this instance (caster, ability, context,
    # pre_combat); run once when the instance itself runs out (events.py :: run_timer_expired_branches).
    timer_expired: Optional[Dict[str, Any]] = field(default=None, repr=False, compare=False)

    def time_remaining(self, current_time: float) -> float:
        """Returns remaining duration in seconds, or ``inf`` if permanent."""
        if self.expires_at is None:
            return float("inf")
        return max(0.0, self.expires_at - current_time)

    def modify_stacks(self, amount: int) -> None:
        """Adjusts stack count by ``amount`` (clamped to ``[0, max_stacks]``) and marks expired at 0."""
        self.stacks = max(0, min(self.stacks + amount, self.max_stacks))
        if self.stacks == 0 and self.max_stacks > 0:
            self.is_expired = True

    def set_stacks(self, value: int) -> None:
        """Sets stack count directly to ``value`` (clamped to ``[0, max_stacks]``) and marks expired at 0."""
        max_st = self.max_stacks if self.max_stacks > 0 else 1
        self.stacks = max(0, min(value, max_st))
        if self.stacks == 0 and self.max_stacks > 0:
            self.is_expired = True

    @property
    def has_stack_dependent_modifiers(self) -> bool:
        """True when a stack change can change this effect's stat changes (scaling or per-level gates)."""
        return bool(self.modifiers) and (self.scales_with_stacks or self.modifier_gates is not None)

    def _held_modifiers(self) -> List[Modifier]:
        """The modifiers whose stack gate holds at the current stack count."""
        gates = self.modifier_gates
        if gates is None:
            return self.modifiers
        level = max(1, int(self.stacks or 1))
        held = []
        for mod, gate in zip(self.modifiers, gates):
            if gate is None or gate[min(level, len(gate)) - 1]:
                held.append(mod)
        return held

    def get_effective_modifiers(self) -> List[Modifier]:
        """Returns the modifiers that hold at the current stack count, scaled by it if scales_with_stacks is enabled."""
        mods = self._held_modifiers()
        if not self.scales_with_stacks or self.stacks == 1:
            return mods
        return [
            Modifier(
                stat=m.stat,
                value=m.value * self.stacks,
                targets=m.targets,
                conditional_tag=m.conditional_tag,
                is_percent=m.is_percent,
                actor=getattr(m, "actor", None),
                require_owner=getattr(m, "require_owner", False),
                mod_type=getattr(m, "mod_type", None),
            )
            for m in mods
        ]

    def modifier_stats(self) -> frozenset:
        """Returns the stat ids (as strings) this effect's modifiers carry; stacks never change them.

        Lets callers skip effects that cannot contribute to a stat without building the
        stack-scaled modifier list. Cached per modifiers list, rebuilt if the list is swapped or resized.
        """
        mods = self.modifiers
        cache = self.__dict__.get("_modifier_stats")
        if cache is None or cache[0] is not mods or cache[1] != len(mods):
            cache = (mods, len(mods), frozenset(str(m.stat) for m in mods))
            self.__dict__["_modifier_stats"] = cache
        return cache[2]

    @classmethod
    def from_stat_changes(cls, data: Dict[str, Any]) -> "ActiveEffect":
        """Constructs a permanent passive from a blueprint containing stat_changes."""
        stat_changes = data.get("stat_changes") or []
        modifiers = [
            Modifier.from_stat_change(sc)
            for sc in stat_changes
            if isinstance(sc, dict)
        ]

        return cls(
            fqn=data["fqn"],
            name=data.get("name", data["fqn"]),
            number=1,
            tags=frozenset(data.get("tags", [])),
            expires_at=None,
            tick_interval=None,
            modifiers=modifiers,
            branches=[],
        )

    @classmethod
    def from_effect_node(
        cls,
        parent_fqn: str,
        parent_name: str,
        effect_node: Dict[str, Any],
        current_time: Optional[float] = None,
        expires_at: Optional[float] = None,
        caster: Any = None,
        target: Any = None,
        sim: Any = None,
    ) -> "ActiveEffect":
        """Constructs an active or passive ``ActiveEffect`` from a parsed blueprint effect node dict, evaluating branch conditions and ``run_if_none_ran`` rules against ``caster`` and ``target``."""
        is_passive = any(
            init.get("initializer_type") == "eff_initializer__set_passive"
            and init.get("bools", {}).get("is_passive", False)
            for init in effect_node.get("initializers", [])
        )

        duration = float(effect_node.get("duration", 0.0) or 0.0)

        if is_passive and duration <= 0.0:  # a passive effect with a duration ends [log] (Contracted Defense_3)
            computed_expires_at = None
        elif expires_at is not None:
            computed_expires_at = expires_at
        elif duration > 0.0 and current_time is not None:
            computed_expires_at = current_time + duration
        else:
            computed_expires_at = None

        stack_charge = effect_node.get("stack_charge") or {}
        max_stacks = int(stack_charge.get("max", stack_charge.get("nr_occurances", 1)) or 1)
        initial_stacks = int(stack_charge.get("initial", 1) or 1)
        if initial_stacks > max_stacks:
            max_stacks = initial_stacks
        scales_with_stacks = bool(
            stack_charge.get("scales_with_stack_charge", False)
            or effect_node.get("scales_with_stacks", False)
        )

        raw_branches = effect_node.get("branches") or []
        parsed_modifiers, serialized_branches, modifier_gates = _resolve_branch_modifiers(
            raw_branches,
            caster=caster,
            target=target if target is not None else caster,
            sim=sim,
            stacks=initial_stacks,
            max_stacks=max_stacks,
        )

        return cls(
            fqn=parent_fqn,
            name=effect_node.get("name") or parent_name,
            number=effect_node.get("number", 1),
            tags=frozenset(effect_node.get("tags", [])),
            expires_at=computed_expires_at,
            duration=duration,
            tick_interval=effect_node.get("tick_interval"),
            stacks=initial_stacks,
            max_stacks=max_stacks,
            initial_stacks=initial_stacks,
            scales_with_stacks=scales_with_stacks,
            is_by_tag=bool(stack_charge.get("is_by_tag", False)),
            slot_type=effect_node.get("slot_type"),
            modifiers=parsed_modifiers,
            modifier_gates=modifier_gates,
            branches=serialized_branches,
            is_passive=is_passive,
            effect_blueprint=effect_node,
            caster_ref=caster,
        )

    @classmethod
    def from_effect(
        cls,
        ability: Any,
        effect: Any,
        current_time: Optional[float] = None,
        expires_at: Optional[float] = None,
        caster: Any = None,
        target: Any = None,
        sim: Any = None,
    ) -> "ActiveEffect":
        """Constructs an ``ActiveEffect`` from a runtime ``Ability`` and ``abilities.Effect`` instance, evaluating branch conditions and ``run_if_none_ran`` rules against ``caster`` and ``target``."""
        blueprint = getattr(ability, "blueprint", None)
        parent_fqn = getattr(blueprint, "fqn", "") or getattr(ability, "name", "")
        parent_name = getattr(ability, "name", parent_fqn)

        is_passive = bool(getattr(effect, "is_passive", False))
        duration = float(getattr(effect, "duration", 0.0) or 0.0)

        if is_passive and duration <= 0.0:  # a passive effect with a duration ends [log] (Contracted Defense_3)
            computed_expires_at = None
        elif expires_at is not None:
            computed_expires_at = expires_at
        elif duration > 0.0 and current_time is not None:
            computed_expires_at = current_time + duration
        else:
            computed_expires_at = None

        stack_charge = getattr(effect, "stack_charge", None) or {}
        max_stacks = int(stack_charge.get("max", stack_charge.get("nr_occurances", 1)) or 1)
        initial_stacks = int(stack_charge.get("initial", 1) or 1)

        # Apply STAT_eff_charges_max (61) and STAT_eff_charges_initial (60).
        # The modifier names the parent ability (Boiling Point's +1 on Thermal Yield), not the effect's display name.
        eff_tags = frozenset(getattr(effect, "tags", None) or [])
        eff_name = getattr(effect, "name", "") or parent_name

        if caster is not None:
            caster_effects = getattr(caster, "effects", {}) or {}
            for c_eff in caster_effects.values():
                if getattr(c_eff, "is_expired", False):
                    continue
                getter = getattr(c_eff, "get_effective_modifiers", None)
                c_mods = getter() if getter is not None else getattr(c_eff, "modifiers", [])
                for mod in c_mods or ():
                    st = str(mod.stat)
                    if st in _CHARGE_MAX_STATS:
                        if _charge_mod_applies(mod, fqn=parent_fqn, name=eff_name, tags=eff_tags):
                            if mod.is_percent:
                                max_stacks = int(round(max_stacks * (1.0 + mod.value)))
                            else:
                                max_stacks += int(mod.value)
                    elif st in _CHARGE_INITIAL_STATS:
                        if _charge_mod_applies(mod, fqn=parent_fqn, name=eff_name, tags=eff_tags):
                            if mod.is_percent:
                                initial_stacks = int(round(initial_stacks * (1.0 + mod.value)))
                            else:
                                initial_stacks += int(mod.value)

        max_stacks = max(1, max_stacks)
        initial_stacks = max(0, min(initial_stacks, max_stacks))
        scales_with_stacks = bool(
            stack_charge.get("scales_with_stack_charge", False)
            or getattr(effect, "scales_with_stacks", False)
        )

        raw_branches = getattr(effect, "branches", None) or []
        parsed_modifiers, serialized_branches, modifier_gates = _resolve_branch_modifiers(
            raw_branches,
            caster=caster,
            target=target if target is not None else caster,
            sim=sim,
            stacks=initial_stacks,
            max_stacks=max_stacks,
        )

        tick_interval = getattr(effect, "tick_interval", None)
        if tick_interval is not None and float(tick_interval) <= 0.0:
            tick_interval = None

        eff_icon = getattr(effect, "icon", None) or (
            getattr(getattr(ability, "blueprint", None), "icon", None) if ability is not None else None
        )

        return cls(
            fqn=parent_fqn,
            name=getattr(effect, "name", None) or parent_name,
            number=getattr(effect, "number", 1),
            tags=frozenset(getattr(effect, "tags", None) or []),
            expires_at=computed_expires_at,
            duration=duration,
            tick_interval=tick_interval,
            stacks=initial_stacks,
            max_stacks=max_stacks,
            initial_stacks=initial_stacks,
            scales_with_stacks=scales_with_stacks,
            is_by_tag=bool(stack_charge.get("is_by_tag", False)),
            slot_type=getattr(effect, "slot_type", None),
            modifiers=parsed_modifiers,
            modifier_gates=modifier_gates,
            branches=serialized_branches,
            is_passive=is_passive,
            is_hidden=bool(getattr(effect, "is_hidden", False)),
            icon=eff_icon,
            absorb_pool=_absorb_pool(raw_branches, ability, eff_tags, caster, target),
            effect_blueprint=effect,
            ability_ref=ability,
            caster_ref=caster,
        )


class ProcData:
    """Defines trigger conditions, probability, and internal cooldowns (ICD) for passive procs."""
    __slots__ = ['name','actions','chance','icd','next_possible_proc','trigger','required_tags','affected_by_cdr',
                 'conditions']

    def __init__(self, name: str, trigger: str, actions: list,
                 required_tags: list , chance: float = 1.0, icd: float = 0.0, affected_by_cdr = False, conditions: dict = None):
        self.name = name
        self.trigger = trigger
        self.required_tags = parse_tags(required_tags)
        self.chance = chance
        self.icd = icd
        self.actions = actions
        self.next_possible_proc = 0.0
        self.affected_by_cdr = affected_by_cdr
        self.conditions = conditions if conditions is not None else {}

    @classmethod
    def from_dict(cls, data: dict, fallback_name: str) -> "ProcData":
        """Constructs a Permanent Proc from a dict config"""
        name = data.get("proc_name") or data.get("name") or fallback_name
        return cls(
            name=name,
            trigger=data.get("trigger", "hit"),
            actions=data.get("actions", []),
            required_tags=data.get("required_tags"),
            chance=data.get("chance", 1.0),
            icd=data.get("icd", 0.0),
            affected_by_cdr=data.get("affected_by_cdr", False),
            conditions=data.get("conditions")
        )


def parse_tags(raw_tags) -> frozenset | None:
    """Normalizes tags to a frozenset, or None if empty."""
    if not raw_tags:
        return None
    if isinstance(raw_tags, frozenset):
        return raw_tags
    if isinstance(raw_tags, str):
        return frozenset([raw_tags])
    return frozenset(raw_tags)


def runs_side_by_side(effect, existing) -> bool:
    """Whether applying ``effect`` leaves its running instance ``existing`` alone and adds another one next to it.

    The game's stack limit (effStackLimit, parsed as ``stack_charge["nr_occurances"]``) says how many instances may
    exist; 1 refreshes the running one. A timed effect without a limit runs once per application, each with its own
    timer and its own on_apply / on_pre_remove [log: Dual Saber Throw, Dark Echo, Hyper, Contracted Defense].
    Permanent effects (no duration, or an instance that never ends) keep refreshing [log: Thundering Blast_7]."""
    return (
        float(getattr(effect, "duration", 0.0) or 0.0) > 0.0
        and not (getattr(effect, "stack_charge", None) or {}).get("nr_occurances")
        and getattr(existing, "expires_at", None) is not None
    )


def base_effect_key(key) -> str:
    """The canonical id (``<fqn>:<number>``) of an effect key: side-by-side copies are stored as ``<id>#2``, ``#3``..."""
    return str(key).split("#", 1)[0]


class EffectCollection(dict):
    """Dictionary of active effects supporting dual canonical ID and name/tag lookups.

    Keys are canonical effect identifiers (e.g. 'abl.agent.snipe:2'). Lookups by
    display name (e.g. 'Followthrough') or source FQN automatically resolve across
    active, non-expired effect instances to maintain complete transparency with
    rotation rules, telemetry, and unit tests.
    """

    def __contains__(self, key: Any) -> bool:
        if super().__contains__(key):
            val = super().__getitem__(key)
            if not getattr(val, "is_expired", False):
                return True
        if isinstance(key, str):
            for eff in super().values():
                if getattr(eff, "is_expired", False):
                    continue
                if getattr(eff, "name", None) == key or getattr(eff, "fqn", None) == key:
                    return True
        return False

    def __getitem__(self, key: Any) -> Any:
        if super().__contains__(key):
            val = super().__getitem__(key)
            if not getattr(val, "is_expired", False):
                return val
        if isinstance(key, str):
            for eff in super().values():
                if getattr(eff, "is_expired", False):
                    continue
                if getattr(eff, "name", None) == key or getattr(eff, "fqn", None) == key:
                    return eff
        return super().__getitem__(key)

    def get(self, key: Any, default: Any = None) -> Any:
        if super().__contains__(key):
            val = super().get(key, default)
            if val is not default and not getattr(val, "is_expired", False):
                return val
        if isinstance(key, str):
            for eff in super().values():
                if getattr(eff, "is_expired", False):
                    continue
                if getattr(eff, "name", None) == key or getattr(eff, "fqn", None) == key:
                    return eff
        return default

    def pop(self, key: Any, *args) -> Any:
        if super().__contains__(key):
            return super().pop(key, *args)
        if isinstance(key, str):
            keys_to_pop = [
                k for k, eff in super().items()
                if getattr(eff, "name", None) == key or getattr(eff, "fqn", None) == key
            ]
            if keys_to_pop:
                res = None
                for k in keys_to_pop:
                    res = super().pop(k)
                return res
        if args:
            return args[0]
        raise KeyError(key)

    def get_all(self, name_or_fqn: str) -> List[ActiveEffect]:
        """Returns all active, non-expired effects matching the given name or FQN."""
        matches = []
        for eff in super().values():
            if getattr(eff, "is_expired", False):
                continue
            if getattr(eff, "name", None) == name_or_fqn or getattr(eff, "fqn", None) == name_or_fqn:
                matches.append(eff)
        return matches

