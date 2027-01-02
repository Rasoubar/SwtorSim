"""Combat telemetry tracker for damage breakdowns, execute-phase splits, and buff/debuff uptime."""

import re

ATTACK_TYPE_NAMES = {
    1: "Melee",
    2: "Ranged",
    3: "Force",
    4: "Tech",
}

DAMAGE_TYPE_NAMES = {
    1: "Kinetic",
    2: "Energy",
    3: "Elemental",
    4: "Internal",
}


def format_type_descriptor(attack_types, damage_types) -> str:
    """Formats attack and damage types into a human-readable string like 'Melee / Energy'."""
    at_str = "/".join(ATTACK_TYPE_NAMES.get(a, str(a)) for a in sorted(attack_types)) if attack_types else "Unknown"
    dt_str = "/".join(DAMAGE_TYPE_NAMES.get(d, str(d)) for d in sorted(damage_types)) if damage_types else "Unknown"
    return f"{at_str} / {dt_str}"


_UNNAMED_EFFECT_SUFFIX_RE = re.compile(r"_\d+$")


def has_proper_effect_name(name: str) -> bool:
    """Returns True if the effect has a proper display name (does not end with _x or use a raw FQN fallback)."""
    if not name or not isinstance(name, str):
        return False
    stripped = name.strip()
    if not stripped:
        return False
    if _UNNAMED_EFFECT_SUFFIX_RE.search(stripped):
        return False
    if stripped.startswith(("abl.", "tal.")):
        return False
    return True


def extract_effect_meta(effect) -> dict:
    """Extracts display/classification metadata from a live ActiveEffect for telemetry."""
    if effect is None:
        return {}
    tags = getattr(effect, "tags", None) or ()
    tags_lower = " ".join(str(t).lower() for t in tags)
    is_passive = bool(getattr(effect, "is_passive", False))
    bp = getattr(effect, "effect_blueprint", None)
    raw_hidden = bool(getattr(effect, "is_hidden", False) or (bp is not None and getattr(bp, "is_hidden", False)))
    slot_type = getattr(effect, "slot_type", None) or (getattr(bp, "slot_type", None) if bp is not None else None)
    # In SWTOR's GOM data, many visible buffs (e.g. Energy Lode, Supercharged Velocity, Dispatcher's Challenge)
    # carry is_hidden=True inside conSlotEffectPositive; only conSlotEffectOther is a true internal/hidden effect.
    is_hidden = bool(raw_hidden and slot_type == "conSlotEffectOther")
    is_lockout = "lockout" in tags_lower
    is_dot = bool(
        "damage_over_time" in tags_lower
        or "periodic_damage" in tags_lower
        or (
            (getattr(effect, "total_ticks", 0) or 0) > 0
            and not is_passive
            and getattr(effect, "slot_type", None) != "conSlotEffectPositive"
        )
    )
    icon = getattr(effect, "icon", None)
    if not icon and bp is not None:
        icon = getattr(bp, "icon", None)
    if not icon:
        abl = getattr(effect, "ability_ref", None)
        if abl is not None:
            icon = getattr(getattr(abl, "blueprint", None), "icon", None)
    fqn = getattr(effect, "fqn", None)
    return {
        "is_passive": is_passive,
        "is_hidden": is_hidden,
        "is_lockout": is_lockout,
        "is_dot": is_dot,
        "icon": icon or None,
        "fqn": fqn or None,
    }


def build_buff_rows(
    tracker: "Metrics",
    target_name: str,
    time_origin: float,
    fight_duration: float,
) -> list[dict]:
    """Formats tracker.effect_history into UI-ready buff/debuff rows with classification and stack stats."""
    rows: list[dict] = []
    meta_map = getattr(tracker, "effect_meta", {}) or {}
    for (entity_name, eff_name), windows in tracker.effect_history.items():
        if not has_proper_effect_name(eff_name):
            continue
        meta = meta_map.get((entity_name, eff_name), {})
        is_target = entity_name == target_name
        is_passive = bool(meta.get("is_passive", False))
        is_hidden = bool(meta.get("is_hidden", False))
        is_lockout = bool(meta.get("is_lockout", False))
        is_dot = bool(is_target and meta.get("is_dot", False))

        if is_lockout:
            category = "lockout"
        elif is_passive:
            category = "passive"
        elif is_hidden:
            category = "hidden"
        elif is_dot:
            category = "target_dot"
        elif is_target:
            category = "target_debuff"
        else:
            category = "player_buff"

        merged_windows: list[dict] = []
        total_active = 0.0
        weighted_stacks = 0.0
        weighted_dur = 0.0
        for w in windows:
            s_t = round(float(w["start"]) - time_origin, 2)
            e_t = round(float(w["end"]) - time_origin, 2)
            dur = round(max(0.0, float(w["duration"])), 2)
            if dur <= 0.0:
                continue
            in_fight = max(0.0, min(e_t, fight_duration) - max(s_t, 0.0))
            total_active += in_fight

            raw_segs = w.get("stack_segments") or [(w["start"], w["end"], int(w.get("max_stacks", 1)))]
            compact_segs: list[list] = []
            distinct_stacks: set[int] = set()
            for seg_s, seg_e, seg_st in raw_segs:
                rs = round(float(seg_s) - time_origin, 2)
                re_ = round(float(seg_e) - time_origin, 2)
                st = int(seg_st or 1)
                distinct_stacks.add(st)
                seg_in_fight = max(0.0, min(re_, fight_duration) - max(rs, 0.0))
                if seg_in_fight > 0.0:
                    weighted_stacks += seg_in_fight * st
                    weighted_dur += seg_in_fight
                if re_ > rs:
                    compact_segs.append([rs, re_, st])

            win_entry: dict = {
                "start": s_t,
                "end": e_t,
                "duration": dur,
                "max_stacks": int(w.get("max_stacks", 1)),
            }
            if len(distinct_stacks) > 1 and compact_segs:
                win_entry["stack_segments"] = compact_segs
            merged_windows.append(win_entry)

        if not merged_windows:
            continue
        pct = min(100.0, (total_active / fight_duration) * 100.0) if fight_duration > 0 else 0.0
        max_stacks_overall = max((w["max_stacks"] for w in merged_windows), default=1)
        avg_stacks = (weighted_stacks / weighted_dur) if weighted_dur > 0.0 else float(max_stacks_overall)
        avg_window = (total_active / len(merged_windows)) if merged_windows else 0.0
        rows.append(
            {
                "name": eff_name,
                "entity": entity_name,
                "is_target": is_target,
                "category": category,
                "is_passive": is_passive,
                "is_hidden": is_hidden,
                "is_lockout": is_lockout,
                "is_dot": is_dot,
                "icon": meta.get("icon") or "",
                "fqn": meta.get("fqn") or "",
                "count": len(merged_windows),
                "max_stacks": max_stacks_overall,
                "avg_stacks": round(avg_stacks, 2),
                "avg_window": round(avg_window, 2),
                "total_uptime": round(total_active, 2),
                "uptime_pct": round(pct, 1),
                "windows": merged_windows,
            }
        )

    cat_order = {
        "player_buff": 0,
        "target_dot": 1,
        "target_debuff": 2,
        "passive": 3,
        "lockout": 4,
        "hidden": 5,
    }
    rows.sort(key=lambda r: (cat_order.get(r["category"], 9), r["is_target"], -r["total_uptime"], r["name"].lower()))
    return rows


def build_timeline_buff_windows(buff_rows: list[dict]) -> list[dict]:
    """Returns dynamic (non-passive, non-hidden, non-lockout) buff/DoT windows for the Cast Timeline."""
    dynamic = [
        b for b in buff_rows
        if not b.get("is_passive") and not b.get("is_hidden") and not b.get("is_lockout")
    ]
    dynamic.sort(key=lambda b: (bool(b.get("is_target")), -float(b.get("total_uptime", 0.0)), b["name"].lower()))
    return [
        {
            "name": b["name"],
            "entity": b["entity"],
            "is_target": bool(b["is_target"]),
            "category": b.get("category", "target_debuff" if b["is_target"] else "player_buff"),
            "icon": b.get("icon") or "",
            "uptime_pct": b.get("uptime_pct", 0.0),
            "total_uptime": b.get("total_uptime", 0.0),
            "max_stacks": b.get("max_stacks", 1),
            "windows": [[w["start"], w["end"]] for w in b.get("windows", [])],
        }
        for b in dynamic
    ]


class Metrics:
    """Accumulates per-ability damage, critical hit counts, execute phase stats, and effect uptimes."""

    def __init__(self):
        self.total_damage = 0.0
        self.breakdown = {}
        # Healing runs only. Never part of total_damage; heals on the player are kept apart from those on the ally.
        self.total_healing = 0
        self.healing_breakdown = {}
        self.total_self_healing = 0
        self.self_healing_breakdown = {}
        # Absorb bubbles at full size, never added to healing or damage.
        self.total_absorb = 0
        self.absorb_breakdown = {}
        self.total_self_absorb = 0
        self.self_absorb_breakdown = {}
        self.total_execute_damage = 0.0
        self.execute_breakdown = {}
        self.cast_counts = {}
        self.pre_combat_casts = 0  # part of cast_counts; APM leaves them out
        self.execute_cast_counts = {}
        self.execute_start_time = None
        self.combat_start_time = None
        self.combat_end_time = None
        self.active_effects = {}
        self.effect_history = {}
        self.effect_meta = {}
        self.seed = None
        self.stall_events = []
        self._active_stall = None
        self.total_stalled_time = 0.0
        self.permanent_stall = False

    def log_rotation_stall_start(
        self,
        timestamp: float,
        seed: int | None,
        step_index: int,
        step_info: str,
        resource_current: float | None = None,
    ):
        """Records the beginning of an idle rotation stall (player ready to act off-GCD, but rotation cannot cast)."""
        if self._active_stall is None:
            self._active_stall = {
                "start": timestamp,
                "seed": seed,
                "step_index": step_index,
                "step_info": step_info,
                "resource": resource_current,
            }

    def log_rotation_stall_end(self, timestamp: float):
        """Records the resolution of a rotation stall once an action is cast."""
        if self._active_stall is not None:
            duration = max(0.0, timestamp - self._active_stall["start"])
            self.total_stalled_time += duration
            self.stall_events.append({
                **self._active_stall,
                "end": timestamp,
                "duration": duration,
                "recovered": True,
            })
            self._active_stall = None

    def finalize_stalls(self, current_time: float):
        """Closes any open stall window at fight completion, marking permanent deadlocks if unrecovered."""
        if self._active_stall is not None:
            end_time = round(current_time, 4)
            duration = round(max(0.0, end_time - self._active_stall["start"]), 4)
            self.total_stalled_time = round(self.total_stalled_time + duration, 4)
            self.permanent_stall = True
            self.stall_events.append({
                **self._active_stall,
                "end": end_time,
                "duration": duration,
                "recovered": False,
            })
            self._active_stall = None

    def get_combat_duration(self, current_time: float | None = None) -> float:
        """Returns elapsed combat duration (seconds) since combat started."""
        if self.combat_start_time is None:
            return 0.0
        end_val = current_time if current_time is not None else (self.combat_end_time or self.combat_start_time)
        return max(0.0, end_val - self.combat_start_time)

    def log_damage(
        self,
        ability_name: str,
        dmg_value: float,
        is_crit: bool,
        target,
        current_time: float,
        attack_type: int = None,
        damage_type: int = None,
    ):
        """Called on every hit, logs the damage and what caused it"""
        if self.combat_start_time is None:
            self.combat_start_time = current_time
        self.combat_end_time = current_time
        self.total_damage += dmg_value
        self._record_hit(self.breakdown, ability_name, dmg_value, is_crit, attack_type, damage_type)

        # Sub 30% phase
        if target and getattr(target, 'hp_ratio', 1.0) <= 0.30:
            if self.execute_start_time is None:
                self.execute_start_time = current_time

            self.total_execute_damage += dmg_value
            self._record_hit(self.execute_breakdown, ability_name, dmg_value, is_crit, attack_type, damage_type)

    def log_heal(self, ability_name: str, amount: int, is_crit: bool, on_self: bool = False, kind: str = "heal"):
        """Counts one heal, on the ally or on the player. ``kind``: "leech", "max_health" or "heal"."""
        if on_self:
            self.total_self_healing += amount
            breakdown = self.self_healing_breakdown
        else:
            self.total_healing += amount
            breakdown = self.healing_breakdown
        row = breakdown.setdefault(ability_name, {"total_healing": 0, "hit_count": 0, "crit_count": 0, "kinds": set()})
        row["total_healing"] += amount
        row["hit_count"] += 1
        row["crit_count"] += bool(is_crit)
        row["kinds"].add(kind)

    def _add_absorb(self, on_self: bool, amount: int) -> dict:
        """Adds to the total of the player or the ally and returns that breakdown."""
        if on_self:
            self.total_self_absorb += amount
            return self.self_absorb_breakdown
        self.total_absorb += amount
        return self.absorb_breakdown

    def log_absorb(self, name: str, amount: int, on_self: bool = False):
        """Counts one absorb bubble at its full size, on the ally or on the player."""
        breakdown = self._add_absorb(on_self, amount)
        row = breakdown.setdefault(name, {"total_absorb": 0, "count": 0, "replaced": 0})
        row["total_absorb"] += amount
        row["count"] += 1

    def log_absorb_replaced(self, name: str, amount: int, on_self: bool, at_once: bool):
        """A counted bubble was replaced while still up. It keeps counting in full, unless it was replaced in the moment
        it went up (``at_once``): then it never existed for a hit and is taken out again."""
        if not at_once:
            self._add_absorb(on_self, 0)[name]["replaced"] += 1
            return
        breakdown = self._add_absorb(on_self, -amount)
        row = breakdown[name]
        row["total_absorb"] -= amount
        row["count"] -= 1
        if not row["count"]:
            del breakdown[name]

    def log_cast(self, ability_name: str, target=None):
        """Counts one successful ability cast (the execute split uses the target's HP at cast time)."""
        self.cast_counts[ability_name] = self.cast_counts.get(ability_name, 0) + 1
        if target and getattr(target, 'hp_ratio', 1.0) <= 0.30:
            self.execute_cast_counts[ability_name] = self.execute_cast_counts.get(ability_name, 0) + 1

    @staticmethod
    def _record_hit(
        target_dict: dict,
        ability_name: str,
        dmg_value: float,
        is_crit: bool,
        attack_type: int = None,
        damage_type: int = None,
    ):
        """Helper to update damage metrics for a breakdown dictionary"""
        if ability_name not in target_dict:
            target_dict[ability_name] = {
                "total_damage": 0.0,
                "hit_count": 0,
                "crit_count": 0,
                "attack_types": set(),
                "damage_types": set(),
            }

        target_dict[ability_name]["total_damage"] += dmg_value
        target_dict[ability_name]["hit_count"] += 1
        if is_crit:
            target_dict[ability_name]["crit_count"] += 1
        if attack_type is not None:
            target_dict[ability_name]["attack_types"].add(attack_type)
        if damage_type is not None:
            target_dict[ability_name]["damage_types"].add(damage_type)

    def log_effect_applied(
        self,
        entity_name: str,
        effect_key: str,
        current_time: float,
        stacks: int = 1,
        is_passive: bool = False,
        is_hidden: bool = False,
        is_lockout: bool = False,
        is_dot: bool = False,
        icon: str | None = None,
        fqn: str | None = None,
    ):
        """Records the application or refresh/stack update of an effect."""
        if not has_proper_effect_name(effect_key):
            return
        key = (entity_name, effect_key)
        meta = self.effect_meta.get(key)
        if meta is None:
            self.effect_meta[key] = {
                "is_passive": bool(is_passive),
                "is_hidden": bool(is_hidden),
                "is_lockout": bool(is_lockout),
                "is_dot": bool(is_dot),
                "icon": icon or None,
                "fqn": fqn or None,
            }
        else:
            # A dynamic/visible re-application clears passive/hidden if the same display name is actively shown;
            # otherwise preserve non-empty icon/fqn and sticky classification flags.
            if not is_passive and meta["is_passive"]:
                meta["is_passive"] = False
            if not is_hidden and meta["is_hidden"]:
                meta["is_hidden"] = False
            if is_lockout:
                meta["is_lockout"] = True
            if is_dot:
                meta["is_dot"] = True
            if icon and not meta["icon"]:
                meta["icon"] = icon
            if fqn and not meta["fqn"]:
                meta["fqn"] = fqn

        if key not in self.active_effects:
            self.active_effects[key] = {
                "start": current_time,
                "current_stacks": stacks,
                "max_stacks": stacks,
                "stack_seg_start": current_time,
                "stack_segments": [],
            }
        else:
            entry = self.active_effects[key]
            if stacks != entry["current_stacks"]:
                if current_time > entry["stack_seg_start"]:
                    entry["stack_segments"].append(
                        (entry["stack_seg_start"], current_time, entry["current_stacks"])
                    )
                entry["stack_seg_start"] = current_time
                entry["current_stacks"] = stacks
            entry["max_stacks"] = max(entry["max_stacks"], stacks)

    @staticmethod
    def _close_effect_entry(entry: dict, current_time: float) -> dict:
        dur = max(0.0, current_time - entry["start"])
        segs = list(entry.get("stack_segments") or [])
        seg_start = entry.get("stack_seg_start", entry["start"])
        if current_time > seg_start or not segs:
            segs.append((seg_start, current_time, entry["current_stacks"]))
        return {
            "start": entry["start"],
            "end": current_time,
            "duration": dur,
            "max_stacks": entry["max_stacks"],
            "stack_segments": segs,
        }

    def log_effect_removed(self, entity_name: str, effect_key: str, current_time: float):
        """Records the removal or expiration of an active effect."""
        key = (entity_name, effect_key)
        if key in self.active_effects:
            entry = self.active_effects.pop(key)
            if key not in self.effect_history:
                self.effect_history[key] = []
            self.effect_history[key].append(self._close_effect_entry(entry, current_time))

    def finalize_effects(self, current_time: float):
        """Closes any active effect windows at fight conclusion."""
        for key, entry in list(self.active_effects.items()):
            if key not in self.effect_history:
                self.effect_history[key] = []
            self.effect_history[key].append(self._close_effect_entry(entry, current_time))
        self.active_effects.clear()

    def print_buff_breakdown(self, duration: float, include_passives: bool = False):
        """Prints a structured report of when each buff and debuff was active throughout the fight."""
        self.finalize_effects(duration)
        if not self.effect_history:
            return

        filtered = []
        hidden_count = 0
        for (entity, name), windows in self.effect_history.items():
            if not has_proper_effect_name(name):
                continue
            meta = self.effect_meta.get((entity, name), {})
            if not include_passives and (
                meta.get("is_passive") or meta.get("is_hidden") or meta.get("is_lockout")
            ):
                hidden_count += 1
                continue
            total_active = sum(w["duration"] for w in windows)
            if total_active <= 0.0:
                continue
            pct = min(100.0, (total_active / duration) * 100) if duration > 0 else 0.0
            filtered.append(((entity, name), windows, total_active, pct, meta))

        if not filtered and hidden_count == 0:
            return

        print("\n" + "=" * 96)
        title = "BUFF & EFFECT ACTIVE WINDOWS"
        if not include_passives and hidden_count:
            title += f" (dynamic only; {hidden_count} passive/hidden/lockout omitted)"
        print(title)
        print("=" * 96)
        print(f"{'Effect Name':<28} | {'Entity':<14} | {'Uptime':<8} | {'Uptime %':<8} | {'Active Intervals'}")
        print("-" * 96)

        filtered.sort(key=lambda x: (x[0][0] != "Player", -x[2]))

        for (entity, name), windows, total_active, pct, _meta in filtered:
            intervals_str = ", ".join(
                f"[{w['start']:.2f}s-{w['end']:.2f}s" + (f" x{w['max_stacks']}" if w['max_stacks'] > 1 else "") + "]"
                for w in windows
            )
            print(f"{name:<28} | {entity:<14} | {total_active:6.1f}s | {pct:6.1f}%  | {intervals_str}")
        print("=" * 96)

    def print_metrics(self, duration, show_buffs: bool = False):
        """Prints the metrics logged data"""
        fight_duration = max(0.0, duration - self.combat_start_time) if self.combat_start_time is not None else duration
        total_dps = self.total_damage / fight_duration if fight_duration > 0 else 0.0
        print("Run Damage Stats")
        print(f"Duration: {fight_duration:,.1f}s")
        print(f'Total Damage: {self.total_damage:,.0f}')
        print(f"DPS: {total_dps:,.1f}")
        print("=" * 75)

        sorted_abilities = sorted(self.breakdown.items(), key=lambda item: item[1]["total_damage"], reverse=True)
        print_ability_breakdown(fight_duration, sorted_abilities)

        if self.total_execute_damage > 0 and duration > (self.execute_start_time or 0.0):
            exec_start_ref = max(self.execute_start_time, self.combat_start_time or 0.0)
            execute_duration = max(0.0, duration - exec_start_ref)
            print("\n" + "=" * 75)
            print(f"EXECUTE PHASE (<30% HP) - DPS: {self.total_execute_damage/execute_duration:,.0f}, Duration: {execute_duration:,.1f}s")
            sorted_exec = sorted(self.execute_breakdown.items(), key=lambda item: item[1]["total_damage"], reverse=True)
            print_ability_breakdown(execute_duration, sorted_exec)

        print("=" * 75)

        if show_buffs:
            self.print_buff_breakdown(duration)

        if self.stall_events:
            print("\n" + "=" * 75)
            status_tag = "[FAIL] ROTATION PERMANENT DEADLOCK" if self.permanent_stall else "[WARN] ROTATION STALLS DETECTED"
            print(f"{status_tag}")
            pct = (self.total_stalled_time / fight_duration * 100.0) if fight_duration > 0 else 0.0
            print(f"Total Stalled Time: {self.total_stalled_time:,.2f}s ({pct:.1f}% of fight)")
            print(f"Stall Count: {len(self.stall_events)}")
            if self.seed is not None:
                print(f"RNG Seed: {self.seed}")
            longest = max(self.stall_events, key=lambda s: s["duration"])
            print(f"Longest Stall: {longest['duration']:.2f}s (from {longest['start']:.2f}s to {longest['end']:.2f}s) on step #{longest['step_index']}: {longest['step_info']}")
            if self.permanent_stall:
                last_stall = self.stall_events[-1]
                print(f"Deadlock Detail: Stopped at {last_stall['start']:.2f}s on step #{last_stall['step_index']}: {last_stall['step_info']} (Resource: {last_stall['resource']})")
            print("=" * 75)


def print_ability_breakdown(duration, sorted_abilities):
    """Prints the breakdown of damage/crit per ability including attack and damage type"""
    print(f"{'Ability Name':<25} | {'Type':<18} | {'DPS':<10} | {'Hits':<5} | {'Crit %':<6}")
    print("-" * 75)

    for name, stats in sorted_abilities:
        crit_pct = (stats["crit_count"] / stats["hit_count"]) * 100 if stats["hit_count"] > 0 else 0
        type_desc = format_type_descriptor(stats.get("attack_types", ()), stats.get("damage_types", ()))
        print(
            f"{name:<25} | {type_desc:<18} | {stats['total_damage'] / duration:<10,.0f} | {stats['hit_count']:<5} | {crit_pct:<6.1f}%"
        )
