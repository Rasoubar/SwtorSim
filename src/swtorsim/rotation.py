"""Sequential and priority-based ability rotation evaluator."""

from src.swtorsim.requirements import validate_all
from src.swtorsim.settings import is_channel_early_end_enabled
from src.swtorsim.unlocks import unlock_wait

DEFAULT_OFF_GCD_LEAD_TIME: float = 0.1
EARLY_WAKE_MARGIN: float = 1e-4  # early wake-ups are rounded to 4 decimals, so they can fall just before the window


def resolve_default_lead_time(steps_config) -> float:
    """Rotation-wide lead for off-GCD steps without their own ``lead_time``.

    Read from the rotation file's ``default_lead_time`` key (dict form only); falls back to
    ``DEFAULT_OFF_GCD_LEAD_TIME`` when unset, invalid or negative.
    """
    raw = steps_config.get("default_lead_time") if isinstance(steps_config, dict) else None
    try:
        value = float(raw) if raw is not None else None
    except (TypeError, ValueError):
        value = None
    return value if value is not None and value >= 0.0 else DEFAULT_OFF_GCD_LEAD_TIME


def parse_clip_policy(raw) -> dict | None:
    """Normalizes a step's optional ``clip`` field; ``None`` (no clipping) unless it is an object.

    ``channel_min_ticks``: ticks that must have landed before a channel may be clipped.
    ``channel_min_seconds``: seconds that must have elapsed since the channel started before it may be clipped
    (at or beyond the channel's end: never). ``rules``: extra step-style rules that must pass. Omitted thresholds are 0.
    Timed casts are never clipped by a clip policy.
    """
    if not isinstance(raw, dict):
        return None
    ticks = raw.get("channel_min_ticks")
    seconds = raw.get("channel_min_seconds")
    return {
        "channel_min_ticks": max(0, int(ticks)) if ticks is not None else 0,
        "channel_min_seconds": max(0.0, float(seconds)) if seconds is not None else 0.0,
        "rules": dict(raw.get("rules") or {}),
    }


def _clip_timing(policy, player, now: float) -> tuple[bool, float | None]:
    """(window_open, wake_time) for the player's channel in flight.

    ``wake_time`` is when the window opens when that moment is known (``None`` if open, unreachable or idle).
    Timed casts are never clipped by a clip policy.
    """
    channel = getattr(player, "active_channel", None)
    if channel is None:
        return False, None

    started = getattr(channel, "started_at", None)
    ends_at = getattr(channel, "ends_at", None)
    pending_wakes: list[float] = []

    need = min(policy["channel_min_ticks"], channel.total_ticks)
    if channel.current_tick < need:
        if started is None:
            return False, None
        if getattr(channel, "on_frames", False):
            from src.swtorsim.events import channel_frame_time
            tick_wake = min(channel_frame_time(channel, need * channel.tick_interval), channel.ends_at)
        else:
            tick_wake = started + need * channel.tick_interval
        pending_wakes.append(tick_wake)

    min_seconds = policy["channel_min_seconds"]
    if min_seconds > 0.0:
        if started is None:
            return False, None
        time_opens = started + min_seconds
        if ends_at is not None and time_opens >= ends_at - 1e-6:
            return False, None
        if now < time_opens - 1e-6:
            pending_wakes.append(time_opens)

    if pending_wakes:
        return False, max(pending_wakes)
    return True, None


def clip_allowed(policy, player, target, sim) -> bool:
    """True when the player is mid cast/channel and ``policy`` lets this step interrupt it right now."""
    if policy is None:
        return False
    open_now, _ = _clip_timing(policy, player, sim.current_time)
    return open_now and validate_all(policy["rules"], player, target, sim)


def early_end_open(player, sim, ability=None) -> bool:
    """True if ``ability`` can end the running channel now and still get its last tick (CHANNEL-3 in docs/findings.md).

    A step needs no clip setting for this. Two kinds of ability can't do it: the channel's own ability (CHANNEL-5), and
    abilities off the GCD, because no log shows one ending a channel early.
    """
    if ability is None or not getattr(ability, "triggers_gcd", True) or recast_waits_for_end(player, ability):
        return False
    return early_end_reached(player, sim)


def recast_waits_for_end(player, ability) -> bool:
    """True if ``ability`` is the channel that is running now. Casting it again waits for the channel's full length.

    In the logs, casting the same channel again ended it early in only 1% of casts, against 35% for another ability. We
    don't know why. How we know: CHANNEL-5 in docs/findings.md. A step's own clip setting still cuts the channel.
    """
    running = getattr(getattr(player, "active_channel", None), "ability", None)
    if running is None or ability is None:
        return False
    fqn = getattr(ability, "fqn", None)
    return running is ability or (bool(fqn) and getattr(running, "fqn", None) == fqn)


def _hold_for_recast(player, target, sim, ability, allow_clip: bool) -> bool:
    """True if a priority list should wait, because this option casts the running channel again and could go next.

    Without this, an option lower on the list would take the press at the early-end moment.
    """
    return (
        not allow_clip
        and ability is not None
        and getattr(ability, "triggers_gcd", True)
        and early_end_reached(player, sim)
        and recast_waits_for_end(player, ability)
        and ability.can_cast(player, target, sim, allow_clip=True)
    )


def early_end_reached(player, sim) -> bool:
    """True once a press could end the running channel and still get its last tick.

    Always False when the run config turns this off (``enable_channel_early_end``): every channel then runs out.
    """
    channel = getattr(player, "active_channel", None)
    if channel is None or sim is None or not is_channel_early_end_enabled():
        return False
    from src.swtorsim.events import channel_pull_time
    pull_at = channel_pull_time(channel)
    return pull_at is not None and sim.current_time >= pull_at - 1e-6


def early_end_wake(player, sim) -> float | None:
    """When the running channel reaches its early-end moment. ``None`` if that has passed or will not come."""
    channel = getattr(player, "active_channel", None)
    if channel is None or sim is None or not is_channel_early_end_enabled():
        return None
    from src.swtorsim.events import channel_pull_time
    pull_at = channel_pull_time(channel)
    return pull_at if pull_at is not None and pull_at > sim.current_time + 1e-6 else None


def parse_stop_policy(raw) -> dict | None:
    """Normalizes a channel step's optional ``stop`` field; ``None`` (the channel runs out) unless it sets something.

    ``after_ticks``: stop once this many of the channel's ticks have landed (the tick lands first).
    ``after_seconds``: stop this many seconds after the channel started.
    ``after_gcds``: stop this many GCDs after the channel started; one GCD is the channel's own GCD (Alacrity
    included), so ``1`` stops it the moment the next GCD ability is ready.
    ``rules``: step-style rules that must also pass; from the threshold on they are checked every 0.1 s.
    Every threshold that is set must be reached (the latest wins). Omitted thresholds are 0.
    """
    if not isinstance(raw, dict):
        return None

    def number(key, cast):
        try:
            value = cast(raw.get(key)) if raw.get(key) is not None else cast(0)
        except (TypeError, ValueError):
            value = cast(0)
        return max(cast(0), value)

    policy = {
        "after_ticks": number("after_ticks", int),
        "after_seconds": number("after_seconds", float),
        "after_gcds": number("after_gcds", float),
        "rules": dict(raw.get("rules") or {}),
    }
    if not (policy["after_ticks"] or policy["after_seconds"] or policy["after_gcds"] or policy["rules"]):
        return None
    return policy


def _channel_gcd_length(channel, player) -> float | None:
    """Length of one GCD for a stop policy: the GCD the channel's own cast started (it ends at ``player.next_gcd``),
    or for an off-GCD channel the player's GCD now (``Player.calculate_gcd``, Alacrity included)."""
    started = getattr(channel, "started_at", None)
    ability = getattr(channel, "ability", None)
    next_gcd = getattr(player, "next_gcd", None)
    if (ability is None or getattr(ability, "triggers_gcd", True)) and next_gcd is not None and started is not None:
        if next_gcd > started + 1e-9:
            return next_gcd - started
    if hasattr(player, "calculate_gcd"):
        return player.calculate_gcd()
    return None


def channel_stop_time(policy, channel, player) -> float | None:
    """Sim time a stop policy ends ``channel`` (rules aside: they are checked from then on), or ``None`` when that
    moment is at or after the channel's own end (the channel runs out) or unknown."""
    if policy is None or channel is None:
        return None
    started = getattr(channel, "started_at", None)
    if started is None:
        return None
    times = [started]
    ticks = policy["after_ticks"]
    if ticks:
        total = int(getattr(channel, "total_ticks", 0) or 0)
        interval = float(getattr(channel, "tick_interval", 0.0) or 0.0)
        if ticks >= total or interval <= 0.0:
            return None
        if getattr(channel, "on_frames", False):
            from src.swtorsim.events import channel_frame_time
            times.append(channel_frame_time(channel, ticks * interval))
        else:
            times.append(started + ticks * interval)
    if policy["after_seconds"]:
        times.append(started + policy["after_seconds"])
    gcds = policy["after_gcds"]
    if gcds:
        length = _channel_gcd_length(channel, player)
        if length is None:
            return None
        at_gcd = started + gcds * length
        next_gcd = getattr(player, "next_gcd", None)
        if gcds == 1 and next_gcd is not None and abs(at_gcd - next_gcd) < 1e-9:
            at_gcd = next_gcd  # exactly the moment the next GCD ability is ready (no float noise)
        times.append(at_gcd)
    at = max(times)
    ends_at = getattr(channel, "ends_at", None)
    if ends_at is not None and at >= ends_at - 1e-6:
        return None
    return at


def arm_channel_stop(policy, ability, player, sim) -> None:
    """After a step cast ``ability``: if it started a channel and the step has a stop policy, schedule the stop."""
    if policy is None or sim is None or ability is None:
        return
    channel = getattr(player, "active_channel", None)
    if channel is None or getattr(channel, "ability", None) is not ability or getattr(channel, "is_finished", False):
        return
    at = channel_stop_time(policy, channel, player)
    if at is None:
        return
    from src.swtorsim.events import ChannelStopEvent
    sim.schedule_absolute(max(at, sim.current_time), ChannelStopEvent(channel, policy["rules"]))


def clip_wake_time(policy, player, sim) -> float | None:
    """Time the policy's timing window opens, or ``None`` (no policy, already open, unknown or unreachable)."""
    if policy is None:
        return None
    return _clip_timing(policy, player, sim.current_time)[1]


def _is_busy(player) -> bool:
    """True while the player has a cast bar or channel in flight."""
    return getattr(player, "active_channel", None) is not None or getattr(player, "active_cast", None) is not None


def _must_wait(player, sim) -> bool:
    """True while a step that may be skipped has to wait instead: the GCD, a cast or a channel is still running.

    A channel stops counting as busy at its early-end moment, because the next press can end it then. So a step that is
    skipped moves on at that moment, instead of holding up the rotation until the channel ends.
    """
    if getattr(player, "next_gcd", 0.0) > sim.current_time:
        return True
    return _is_busy(player) and not (getattr(player, "active_cast", None) is None and early_end_reached(player, sim))


def _castable_at_gcd_end(step, player, target, sim) -> bool:
    """True if a skippable ``step`` looks set to be cast when the running GCD ends.

    Cooldowns, buffs and rules are read as of that moment. Something that happens in between, like a proc from a DoT
    tick, isn't foreseen. A player doesn't know about it either.
    """
    if isinstance(step, PriorityBlockStep):
        options = [(option.get("ability_id"), option.get("rules", {})) for option in step.pool]
    else:
        options = [(step.ability_id, step.rules)]
    now = sim.current_time
    abilities = [(player.ability_db.get(ability_id), rules) for ability_id, rules in options]
    if any(ability and unlock_wait(player, ability, now) > 0.0 for ability, _ in abilities):
        return True  # just unlocked: the step waits for it (unlocks.py)
    sim.current_time = max(now, player.next_gcd)
    try:
        return any(
            bool(ability) and validate_all(rules, player, target, sim) and ability.can_cast(player, target, sim)
            for ability, rules in abilities
        )
    finally:
        sim.current_time = now


def _clip_step_open(step, player, target, sim) -> bool:
    """True when ``step`` carries a clip policy whose window is open on the channel / cast in flight.

    Such a step is tried before the loop's unresolved weave entries: those wait out the channel (OptionalAbilityStep),
    which would otherwise hold the rotation until the channel ends and the clip never happens.
    """
    if not _is_busy(player):
        return False
    if isinstance(step, PriorityBlockStep):
        policies = step.clip_policies
    else:
        policies = [getattr(step, "clip", None)]
    return any(p is not None and clip_allowed(p, player, target, sim) for p in policies)


def _clip_kw(allow_clip: bool) -> dict:
    """Extra ``cast`` / ``can_cast`` keyword: only passed when clipping, so plain calls stay unchanged."""
    return {"allow_clip": True} if allow_clip else {}


class Rotation:
    """Evaluates an ordered sequence of opener and looping priority/fixed/optional ability steps."""

    def __init__(self, name, steps_config, loop: bool = True):
        self.name = name
        self.sequence = []
        self.current_step = 0
        self.loop_start_index = 0
        self.loop = loop
        self.default_lead_time = resolve_default_lead_time(steps_config)
        # Loop-only "always weave" entries: each is tried like an optional step before every
        # sequence step from the loop anchor on. _weave_done = indices already resolved at this step.
        self.weave = []
        self._weave_done = set()
        self._active_weave_idx = None
        self._evaluating_sequence = False
        # Skipped steps (see _note_resolved): whether the last evaluate() only skipped a step, and whether it
        # completed a full loop pass in which nothing was cast.
        self.last_step_skipped = False
        self.idle_pass = False
        self._idle_steps = 0
        self._idle_time = None

        self.build_steps(steps_config)
        self.build_weave(steps_config)

    def build_steps(self, steps_config):
        """On setup builds the rotation according to config"""
        raw_list = (
            (steps_config.get("sequence") or steps_config.get("steps") or [])
            if isinstance(steps_config, dict)
            else (steps_config or [])
        )
        for step_data in raw_list:
            if step_data["type"] == "fixed":
                lead = step_data.get("lead_time") if "lead_time" in step_data else step_data.get("pre_cast_offset")
                self.sequence.append(
                    FixedAbilityStep(
                        step_data["ability_id"], lead_time=lead, clip=step_data.get("clip"), stop=step_data.get("stop")
                    )
                )
            elif step_data["type"] == "priority_block":
                lead = step_data.get("lead_time") if "lead_time" in step_data else step_data.get("pre_cast_offset")
                self.sequence.append(
                    PriorityBlockStep(
                        step_data["name"], step_data["pool"], lead_time=lead, optional=step_data.get("optional") is True
                    )
                )
            elif step_data["type"] == "optional":
                lead = step_data.get("lead_time") if "lead_time" in step_data else step_data.get("pre_cast_offset")
                self.sequence.append(
                    OptionalAbilityStep(
                        step_data["ability_id"],
                        step_data.get("rules", {}),
                        lead_time=lead,
                        clip=step_data.get("clip"),
                        stop=step_data.get("stop"),
                    )
                )
            elif step_data["type"] == "loop_anchor": #discriminates rotation from opener if applicable
                self.loop_start_index = len(self.sequence)
                continue

    def build_weave(self, steps_config):
        """Builds the loop-only weave entries from the 'weave' list of a dict rotation config."""
        raw_weave = steps_config.get("weave") if isinstance(steps_config, dict) else None
        for entry in raw_weave or []:
            if not isinstance(entry, dict) or not entry.get("ability_id"):
                continue
            lead = entry.get("lead_time") if "lead_time" in entry else entry.get("pre_cast_offset")
            self.weave.append(
                OptionalAbilityStep(
                    entry["ability_id"], entry.get("rules", {}), lead_time=lead, clip=entry.get("clip"), stop=entry.get("stop")
                )
            )

    def _unresolved_weave_entries(self):
        """(index, step) pairs for weave entries not yet resolved on the current loop step."""
        if not self.weave or self.current_step < self.loop_start_index:
            return []
        return [(i, w) for i, w in enumerate(self.weave) if i not in self._weave_done]

    def pending_weave_step(self):
        """The weave entry currently executing or next to try before the current sequence step, or None."""
        if self._active_weave_idx is not None:
            return self.weave[self._active_weave_idx]
        if self._evaluating_sequence:
            return None
        unresolved = self._unresolved_weave_entries()
        return unresolved[0][1] if unresolved else None

    def _step_lead_time(self, step, player=None, sim=None) -> float:
        """Lead time (in seconds) for a single step when its upcoming ability is off-GCD, else 0.0."""
        # 1. Direct step with ability_id (FixedAbilityStep or OptionalAbilityStep)
        ability_id = getattr(step, "ability_id", None)
        if ability_id and player is not None:
            ability = player.ability_db.get(ability_id)
            if ability and not getattr(ability, "triggers_gcd", True):
                lead = getattr(step, "lead_time", None)
                if lead is not None:
                    return max(0.0, float(lead))
                return self.default_lead_time
            if ability:
                return 0.0  # on-GCD ability: it cannot be cast early, so there is nothing to lead

        # 2. PriorityBlockStep: check the top viable candidate in the pool
        if isinstance(step, PriorityBlockStep) and player is not None:
            target = getattr(player, "current_target", None)
            for option in getattr(step, "pool", ()):
                rules = option.get("rules", {})
                if rules and not validate_all(rules, player, target, sim):
                    continue
                abl_id = option.get("ability_id")
                ability = player.ability_db.get(abl_id) if abl_id else None
                if ability and not getattr(ability, "triggers_gcd", True):
                    lead = option.get("lead_time")
                    if lead is None:
                        lead = getattr(step, "lead_time", None)
                    return max(0.0, float(lead)) if lead is not None else self.default_lead_time
                # First viable candidate in priority block is an on-GCD ability; do not lead early (an early wake-up
                # would only let a lower-priority off-GCD option jump ahead of it)
                return 0.0

        # 3. Explicit lead_time defined on step regardless of ability detection
        lead = getattr(step, "lead_time", None)
        if lead is not None and lead > 0.0:
            return float(lead)

        return 0.0

    def _reachable_steps(self) -> list[int]:
        """Positions of the steps that could be cast next: the current step and, as long as every step before them can
        be skipped, the ones behind it. The first step that can't be skipped is the last one."""
        steps: list[int] = []
        index = self.current_step
        while index < len(self.sequence) and index not in steps:
            steps.append(index)
            if not getattr(self.sequence[index], "optional", False):
                break
            index += 1
            if self.loop and index >= len(self.sequence):
                index = self.loop_start_index
        return steps

    def _evaluate_early(self, player, target, sim) -> bool:
        """Evaluates the sequence before the GCD ends, when only an off-GCD ability can be cast.

        A player who sees that the next optional step can't be used presses the step behind it. So this looks past the
        optional steps that won't be cast when the GCD ends, and casts the first off-GCD ability whose lead window is
        open. The steps it looked past are then skipped. A step that will be cast keeps its place: nothing behind it
        goes first.
        """
        now = sim.current_time
        start = self.current_step
        for index in self._reachable_steps():
            step = self.sequence[index]
            lead = self._step_lead_time(step, player, sim)
            if lead > 0.0 and now >= player.next_gcd - lead - EARLY_WAKE_MARGIN:
                self.current_step = index  # the cast timeline reads the position while the ability is cast
                if self._evaluate_sequence_step(player, target, sim):
                    return True
                self.current_step = start
            if _is_busy(player):
                break  # a cast bar or channel is still running: no step can be ruled out yet
            if not getattr(step, "optional", False) or _castable_at_gcd_end(step, player, target, sim):
                break
        return False

    def get_next_lead_time(self, player=None, current_time: float = 0.0, sim=None) -> float:
        """Returns the largest lead_time (in seconds) among upcoming off-GCD weave entries and the steps that could
        be next (``_reachable_steps``).

        ``sim`` is passed to the priority-pool rule checks so clock-based rules (proc and ability
        cooldowns) preview the same answer the real evaluation will get.
        """
        if self.current_step >= len(self.sequence):
            return 0.0
        candidates = [w for _, w in self._unresolved_weave_entries()]
        candidates.extend(self.sequence[i] for i in self._reachable_steps())
        return max((self._step_lead_time(step, player, sim) for step in candidates), default=0.0)

    def next_early_wake(self, player, sim) -> float | None:
        """Earliest upcoming lead-time wake strictly after ``sim.current_time`` and before ``player.next_gcd``."""
        if self.current_step >= len(self.sequence) or player is None or sim is None:
            return None
        next_gcd = getattr(player, "next_gcd", 0.0)
        now = sim.current_time
        if now >= next_gcd - 1e-6:
            return None
        candidates = [w for _, w in self._unresolved_weave_entries()]
        candidates.extend(self.sequence[i] for i in self._reachable_steps())
        wakes = []
        for step in candidates:
            lead = self._step_lead_time(step, player, sim)
            if lead > 0.0:
                wake = round(next_gcd - lead, 4)
                if now + 1e-6 < wake < next_gcd - 1e-6:
                    wakes.append(wake)
        return min(wakes) if wakes else None

    def next_clip_wake(self, player, sim) -> float | None:
        """Earliest time a clip window of the step being evaluated opens, or ``None``.

        ``PlayerReady`` then wakes exactly at that moment, instead of up to 0.1 s later. For on-GCD steps this includes
        the moment a channel can be ended early (``early_end_wake``).
        """
        if self.current_step >= len(self.sequence):
            return None
        unresolved = [w for _, w in self._unresolved_weave_entries()]
        steps_to_check = unresolved + [self.sequence[self.current_step]] if unresolved else [self.sequence[self.current_step]]
        wakes = []
        early_end = early_end_wake(player, sim)
        for step in steps_to_check:
            if isinstance(step, PriorityBlockStep):
                candidates = [(opt.get("ability_id"), pol) for opt, pol in zip(step.pool, step.clip_policies)]
            else:
                candidates = [(getattr(step, "ability_id", None), getattr(step, "clip", None))]
            for ability_id, policy in candidates:
                wake = clip_wake_time(policy, player, sim)
                ability = player.ability_db.get(ability_id) if ability_id else None
                presses = (
                    ability is not None
                    and getattr(ability, "triggers_gcd", True)
                    and not recast_waits_for_end(player, ability)
                )
                if early_end is not None and (presses or getattr(step, "optional", False)) and (
                    wake is None or early_end < wake
                ):
                    # From this moment on an on-GCD step can end the channel. An optional step or block also makes its
                    # decision then.
                    wake = early_end
                if wake is None:
                    continue
                if ability is None or getattr(ability, "triggers_gcd", True):
                    wake = max(wake, getattr(player, "next_gcd", 0.0))  # an on-GCD ability cannot clip before the GCD ends
                wakes.append(wake)
        return min(wakes) if wakes else None

    def evaluate(self, player, target, sim) -> bool:
        """Evaluates the current step in the sequence.
        Returns:
            bool: True if the step resolved and advanced the rotation pointer,
                  False if the step is blocked (e.g., mandatory ability on cooldown,
                  or early evaluation that cannot cast yet) or a full loop pass
                  skipped every step (``idle_pass``), so the caller retries later.
        """
        self.last_step_skipped = False
        self.idle_pass = False
        if self.current_step >= len(self.sequence):
            return False
        unresolved = self._unresolved_weave_entries()
        next_gcd = getattr(player, "next_gcd", 0.0)
        is_early = next_gcd > sim.current_time

        if unresolved:
            if is_early:
                # Try unresolved weave entries whose own lead window has opened, in list order.
                # Entries that do not cast stay unresolved so they can still fire at a later wake or next_gcd.
                for idx, weave_step in unresolved:
                    lead = self._step_lead_time(weave_step, player, sim)
                    if lead <= 0.0 or sim.current_time < next_gcd - lead - 1e-6:
                        continue
                    self._active_weave_idx = idx
                    try:
                        cast_ok = weave_step.evaluate(player, target, sim)
                    finally:
                        self._active_weave_idx = None
                    if cast_ok:
                        self._weave_done.add(idx)
                        self._note_resolved(weave_step, sim)
                        return True
                # Fall through to the sequence if an off-GCD step there is in its lead window.
                return self._evaluate_early(player, target, sim)

            # At or after next_gcd: a step whose clip window is open skips the weave wait (see _clip_step_open).
            if _clip_step_open(self.sequence[self.current_step], player, target, sim):
                if self._evaluate_sequence_step(player, target, sim):
                    return True
                if self.idle_pass:
                    return False

            # Otherwise resolve unresolved weave entries one by one in list order.
            idx, weave_step = unresolved[0]
            self._active_weave_idx = idx
            try:
                resolved = weave_step.evaluate(player, target, sim)
            finally:
                self._active_weave_idx = None
            if resolved:
                self._weave_done.add(idx)
                self._note_resolved(weave_step, sim)
                return True
            return False

        if is_early and not _is_busy(player):
            return self._evaluate_early(player, target, sim)
        return self._evaluate_sequence_step(player, target, sim)

    def _evaluate_sequence_step(self, player, target, sim) -> bool:
        """Evaluates the current sequence step (each step kind by its own class rules); on success clears the weave
        entries resolved for it and advances the pointer, wrapping to the loop anchor. False when the step is blocked,
        or when it completed a full loop pass that cast nothing (``idle_pass``; the pointer still advanced)."""
        step = self.sequence[self.current_step]
        self._evaluating_sequence = True
        try:
            step_ok = step.evaluate(player, target, sim)
        finally:
            self._evaluating_sequence = False
        if step_ok:
            self._note_resolved(step, sim, in_loop=self.loop and self.current_step >= self.loop_start_index)
            self._weave_done.clear()
            self.current_step += 1
            if self.loop and self.current_step >= len(self.sequence):
                self.current_step = self.loop_start_index
        return bool(step_ok) and not self.idle_pass

    def _note_resolved(self, step, sim, in_loop: bool = False) -> None:
        """Counts the loop steps skipped in a row at one moment and sets ``idle_pass`` after a full pass of them.

        A skipped step takes no time, so a loop whose steps can all be skipped would otherwise be evaluated forever
        at the same moment. Any cast, or time moving on, starts the count again."""
        self.last_step_skipped = step.skipped
        if not step.skipped:
            self._idle_steps = 0
            return
        if self._idle_time != sim.current_time:
            self._idle_time = sim.current_time
            self._idle_steps = 0
        if in_loop:
            self._idle_steps += 1
            if self._idle_steps >= len(self.sequence) - self.loop_start_index:
                self._idle_steps = 0
                self.idle_pass = True


class FixedAbilityStep:
    """Mandatory rotation step that blocks until its target ability is successfully cast."""

    skipped = False  # never skipped (see Rotation._note_resolved)

    def __init__(self, ability_id, lead_time: float | None = None, clip=None, stop=None):
        self.ability_id = ability_id
        self.lead_time = float(lead_time) if lead_time is not None else None
        self.clip = parse_clip_policy(clip)
        self.stop = parse_stop_policy(stop)

    def evaluate(self, player, target, sim) -> bool:
        """Mandatory step. Resolves (returns True) if the ability casts successfully.
        If evaluated early (before player.next_gcd due to lead_time):
            - If it casts successfully, resolves and advances (returns True).
            - If it cannot cast yet (e.g. cooldown/resource), returns False so it retries at next_gcd.
        """
        is_early = getattr(player, "next_gcd", 0.0) > sim.current_time
        ability = player.ability_db.get(self.ability_id)
        if is_early and (not ability or getattr(ability, "triggers_gcd", True)):
            return False
        allow_clip = _is_busy(player) and (clip_allowed(self.clip, player, target, sim) or early_end_open(player, sim, ability))
        if ability and ability.can_cast(player, target, sim, **_clip_kw(allow_clip)):
            cast_ok = ability.cast(player, target, sim, **_clip_kw(allow_clip))
            if cast_ok:
                arm_channel_stop(self.stop, ability, player, sim)
            return cast_ok
        return False


class PriorityBlockStep:
    """Priority-ordered pool of conditional ability options; casts the first available option.

    Mandatory by default: blocks until an option casts. With ``optional`` it is skipped instead when no option can
    cast once the character is free."""

    def __init__(self, name, pool, lead_time: float | None = None, optional: bool = False):
        self.name = name
        self.pool = pool
        self.optional = optional
        self.skipped = False  # the last evaluation resolved the block without a cast
        self.lead_time = float(lead_time) if lead_time is not None else None
        self.clip_policies = [parse_clip_policy(option.get("clip")) for option in pool]
        self.stop_policies = [parse_stop_policy(option.get("stop")) for option in pool]

    def evaluate(self, player, target, sim) -> bool:
        """Resolves if any valid priority option casts successfully. An optional block also resolves, without a cast,
        when no option can cast once the character is free (_skip_if_optional)."""
        self.skipped = False
        is_early = getattr(player, "next_gcd", 0.0) > sim.current_time
        tracer = getattr(sim, "tracer", None)

        # Fast path when no diagnostic tracer is attached
        if tracer is None:
            for option, clip, stop in zip(self.pool, self.clip_policies, self.stop_policies):
                wanna_cast = validate_all(option.get("rules", {}), player, target, sim)
                if wanna_cast:
                    ability = player.ability_db.get(option["ability_id"])
                    # If we are early (before next_gcd), only off-GCD abilities can be cast
                    if is_early and (not ability or getattr(ability, "triggers_gcd", True)):
                        continue
                    allow_clip = _is_busy(player) and (clip_allowed(clip, player, target, sim) or early_end_open(player, sim, ability))
                    if _hold_for_recast(player, target, sim, ability, allow_clip):
                        return False
                    if ability and ability.cast(player, target, sim, **_clip_kw(allow_clip)):
                        arm_channel_stop(stop, ability, player, sim)
                        return True
            return self._skip_if_optional(player, target, sim)

        # Diagnostic path when tracer is active
        candidates_trace = []
        for option, clip, stop in zip(self.pool, self.clip_policies, self.stop_policies):
            wanna_cast = validate_all(option.get("rules", {}), player, target, sim)
            ability = player.ability_db.get(option["ability_id"])
            allow_clip = _is_busy(player) and (clip_allowed(clip, player, target, sim) or early_end_open(player, sim, ability))
            ability_name = ability.name if ability else option["ability_id"]
            if not wanna_cast:
                candidates_trace.append({
                    "ability": ability_name,
                    "rules_passed": False,
                    "can_cast": False,
                    "reason": "Priority rules not satisfied",
                    "accepted": False,
                })
                continue
            if is_early and (not ability or getattr(ability, "triggers_gcd", True)):
                candidates_trace.append({
                    "ability": ability_name,
                    "rules_passed": True,
                    "can_cast": False,
                    "reason": "Early check (triggers GCD)",
                    "accepted": False,
                })
                continue
            if _hold_for_recast(player, target, sim, ability, allow_clip):
                return False  # recorded once the channel has ended and the block decides
            if ability:
                can_cast, reason = (
                    ability.check_cast_eligibility(player, target, sim, **_clip_kw(allow_clip))
                    if hasattr(ability, "check_cast_eligibility")
                    else (ability.can_cast(player, target, sim, **_clip_kw(allow_clip)), "Ready")
                )
                if can_cast:
                    if ability.cast(player, target, sim, **_clip_kw(allow_clip)):
                        arm_channel_stop(stop, ability, player, sim)
                        candidates_trace.append({
                            "ability": ability_name,
                            "rules_passed": True,
                            "can_cast": True,
                            "reason": "Cast initiated",
                            "accepted": True,
                        })
                        tracer.record_rotation_evaluation(
                            timestamp=sim.current_time,
                            step_index=getattr(self, "step_index", 0),
                            step_type="priority_block",
                            step_name=self.name,
                            candidates=candidates_trace,
                            chosen_ability=ability_name,
                            is_stall=False,
                        )
                        return True
                    else:
                        reason = "Cast execution returned False"

                candidates_trace.append({
                    "ability": ability_name,
                    "rules_passed": True,
                    "can_cast": False,
                    "reason": reason,
                    "accepted": False,
                })
            else:
                candidates_trace.append({
                    "ability": ability_name,
                    "rules_passed": True,
                    "can_cast": False,
                    "reason": "Ability not found in loadout",
                    "accepted": False,
                })

        skipped = self._skip_if_optional(player, target, sim)
        if self.optional and not skipped:
            return False  # still waiting: recorded once the block resolves, like an optional step
        tracer.record_rotation_evaluation(
            timestamp=sim.current_time,
            step_index=getattr(self, "step_index", 0),
            step_type="priority_block",
            step_name=self.name,
            candidates=candidates_trace,
            chosen_ability=None,
            is_stall=not is_early and not skipped,
        )
        return skipped

    def _skip_if_optional(self, player, target, sim) -> bool:
        """After no option cast: True when the block is optional and the character is free, so the rotation moves on.

        Same waiting rules as OptionalAbilityStep: never skipped while the GCD, a cast or a channel is running, and at
        a channel's early-end moment an option that can be cast once the channel ends is waited for."""
        if not self.optional or _must_wait(player, sim):
            return False
        if _is_busy(player):
            for option in self.pool:
                ability = player.ability_db.get(option["ability_id"])
                if (
                    ability
                    and validate_all(option.get("rules", {}), player, target, sim)
                    and ability.can_cast(player, target, sim, allow_clip=True)
                ):
                    return False
        self.skipped = True
        return True


class OptionalAbilityStep:
    """Non-blocking step (typically off-GCD buffs/adrenals) that attempts to cast and advances."""

    optional = True

    def __init__(self, ability_id, rules=None, lead_time: float | None = None, clip=None, stop=None):
        self.ability_id = ability_id
        self.skipped = False  # the last evaluation resolved the step without a cast
        self.rules = rules if rules is not None else {}
        self.lead_time = float(lead_time) if lead_time is not None else None
        self.clip = parse_clip_policy(clip)
        self.stop = parse_stop_policy(stop)

    def evaluate(self, player, target, sim) -> bool:
        """Non-blocking step. Tries to cast if rules allow.
        If evaluated early (before player.next_gcd due to lead_time) or during an active channel/cast:
            - If it successfully casts, resolves and advances (returns True).
            - If it cannot cast yet (rules fail, on cooldown, or busy channeling/casting),
              returns False so it retries once the character is ready.
        If evaluated when character is ready (at or after player.next_gcd and not channeling/casting):
            - Always resolves and advances (returns True) even if it did not cast.
        """
        self.skipped = False
        is_early = getattr(player, "next_gcd", 0.0) > sim.current_time
        is_channeling_or_casting = _is_busy(player)
        should_wait = _must_wait(player, sim)

        tracer = getattr(sim, "tracer", None)
        ability = player.ability_db.get(self.ability_id)
        reason = None
        wanna_cast = validate_all(self.rules, player, target, sim=sim)
        if wanna_cast:
            allow_clip = is_channeling_or_casting and (
                clip_allowed(self.clip, player, target, sim)
                or bool(ability and getattr(ability, "allow_clip", False))
                or early_end_open(player, sim, ability)
            )
            if is_channeling_or_casting and not allow_clip:
                if should_wait or (ability and ability.can_cast(player, target, sim, allow_clip=True)):
                    return False  # castable once the channel ends: wait for it
                # early-end moment and not castable anyway: skip as when ready
                if tracer is not None:
                    self._trace(tracer, sim, ability, True, False, "Cannot cast", None)
                self.skipped = True
                return True
            if is_early and (not ability or getattr(ability, "triggers_gcd", True)):
                return False
            if ability and ability.can_cast(player, target, sim, **_clip_kw(allow_clip)):
                if tracer is not None:
                    self._trace(tracer, sim, ability, True, True, "Cast initiated", self.ability_id)
                if ability.cast(player, target, sim, **_clip_kw(allow_clip)):
                    arm_channel_stop(self.stop, ability, player, sim)
                else:
                    self.skipped = True
                return True
            if ability and unlock_wait(player, ability, sim.current_time) > 0.0:
                return False  # just unlocked: it can be cast in a moment, so wait for it (unlocks.py)
            if tracer is not None and not should_wait:
                if ability and hasattr(ability, "check_cast_eligibility"):
                    reason = ability.check_cast_eligibility(player, target, sim)[1]
                else:
                    reason = "Cannot cast"
        elif tracer is not None and not should_wait:
            reason = "Optional rules not satisfied"
        if should_wait:
            return False
        if tracer is not None:
            self._trace(tracer, sim, ability, bool(wanna_cast), False, reason or "Skipped", None)
        self.skipped = True
        return True

    def _trace(self, tracer, sim, ability, rules_passed, accepted, reason, chosen):
        """Records an optional-step decision (cast or skipped) for the debugger."""
        name = ability.name if ability else self.ability_id
        tracer.record_rotation_evaluation(
            timestamp=sim.current_time,
            step_index=getattr(self, "step_index", 0),
            step_type="optional",
            step_name=name,
            candidates=[{
                "ability": name,
                "rules_passed": rules_passed,
                "can_cast": accepted,
                "reason": reason,
                "accepted": accepted,
            }],
            chosen_ability=name if chosen else None,
            is_stall=False,
        )
