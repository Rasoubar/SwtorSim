"""Simulation entity initialization, passive blueprint hydration, and opening event scheduling."""

import copy
import random
import re
from pathlib import Path
from typing import Any
from src.swtorsim.engine import Simulation, sim_log
from src.swtorsim.abilities import Ability
from src.swtorsim.entities import Ally, Player, Dummy
from src.swtorsim.run_config import TYPICAL_PLAYER_MAX_HEALTH
from src.swtorsim.events import ResourceTick, PlayerReady, PreCombatRunner, DEFAULT_PRE_COMBAT_MAX_WAIT
from src.swtorsim.combat_curves import player_standard_health
from src.swtorsim.config_load import called_ability_fqns, expand_force_tech_power
from src.swtorsim.rotation import Rotation
from src.swtorsim.class_buffs import apply_class_buffs
from src.swtorsim.resources import resource_type_for_class
from src.swtorsim.run_config import normalize_pre_combat


def _strip_effect_number_suffix(effect_name: str, parent_name: str) -> str:
    """Normalizes internal effect names like 'Bloodletting_3' back to 'Bloodletting' when appropriate."""
    if not effect_name:
        return parent_name
    m = re.match(r"^(.+)_\d+$", effect_name)
    if m:
        prefix = m.group(1)
        if not parent_name or prefix.lower() == parent_name.lower():
            return parent_name or prefix
        return prefix
    return effect_name


def build_proc_registry(loadout_blueprints: dict) -> dict[str, dict[str, Any]]:
    """Builds an authoritative registry mapping canonical proc names to their lockout/ICD implementation."""
    procs_map: dict[str, dict[str, Any]] = {}
    for fqn, bp in (loadout_blueprints or {}).items():
        if str(fqn).startswith("tal."):
            continue
        parent_name = str(getattr(bp, "name", None) or fqn).strip()
        ability_type = getattr(bp, "type", "passive") or "passive"
        effects = getattr(bp, "effects", {}) or {}
        eff_iter = effects.values() if isinstance(effects, dict) else effects

        for eff in eff_iter:
            raw_eff_name = str(getattr(eff, "name", None) or parent_name).strip()
            eff_tags = [str(t) for t in (getattr(eff, "tags", None) or [])]
            initializers = getattr(eff, "initializers", None) or []
            init_types = {
                init.get("initializer_type")
                for init in initializers
                if isinstance(init, dict)
            }
            is_proc_init = "eff_initializer__set_effect_procs" in init_types
            duration = float(getattr(eff, "duration", 0.0) or 0.0)

            # 1. Explicit ICD lockout effects (e.g. Bloodletting_3, Raze_4, Mastery Surge_3)
            if any("lockout" in t.lower() for t in eff_tags):
                proc_label = _strip_effect_number_suffix(raw_eff_name, parent_name)
                procs_map[proc_label] = {
                    "name": proc_label,
                    "effect_name": raw_eff_name,
                    "source_name": parent_name,
                    "source_fqn": fqn,
                    "icd": duration,
                    "kind": "lockout_effect",
                }
                continue

            # 2. Branch trigger ICDs (interval_61) on passive/proc abilities
            if ability_type == "passive":
                for branch in getattr(eff, "branches", None) or []:
                    for trig in getattr(branch, "triggers", None) or []:
                        intervals = trig.get("intervals") or {}
                        icd_val = float(intervals.get("interval_61") or 0.0)
                        if icd_val > 0.0:
                            proc_label = _strip_effect_number_suffix(raw_eff_name, parent_name)
                            procs_map[proc_label] = {
                                "name": proc_label,
                                "source_name": parent_name,
                                "source_fqn": fqn,
                                "icd": icd_val,
                                "kind": "trigger_icd",
                            }

            # 3. Proc buff effects
            if is_proc_init and duration > 0.0:
                clean_name = _strip_effect_number_suffix(raw_eff_name, parent_name)
                if clean_name not in procs_map:
                    procs_map[clean_name] = {
                        "name": clean_name,
                        "effect_name": raw_eff_name,
                        "source_name": parent_name,
                        "source_fqn": fqn,
                        "icd": duration,
                        "kind": "proc_buff",
                    }

    return procs_map


def build_gainable_buff_catalog(loadout_blueprints: dict, player=None) -> list[dict[str, Any]]:
    """Lists caster-gainable positive buffs from ``loadout_blueprints`` for ``starting_buffs`` selection.

    Each entry is keyed canonically by ``"<parent_fqn>:<effect_number>"`` (matching ``Entity.apply_effect``).
    When ``player`` is supplied (after passives load), ``max_stacks`` reflects live ``STAT_eff_charges_max`` mods.
    """
    from src.swtorsim.effects import _CHARGE_MAX_STATS, _charge_mod_applies, _effect_charge_mods

    live_max_mods = []
    if player is not None:
        for active_eff in (getattr(player, "effects", None) or {}).values():
            mods = _effect_charge_mods(active_eff)
            if mods:
                live_max_mods.extend(m for m in mods if str(m.stat) in _CHARGE_MAX_STATS)

    entries: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for fqn, bp in (loadout_blueprints or {}).items():
        if str(fqn).startswith("tal."):
            continue
        parent_name = str(getattr(bp, "name", None) or fqn).strip()
        effects = getattr(bp, "effects", {}) or {}
        eff_iter = effects.values() if isinstance(effects, dict) else effects
        for eff in eff_iter:
            if getattr(eff, "slot_type", None) != "conSlotEffectPositive":
                continue
            if getattr(eff, "is_hidden", False) or getattr(eff, "is_passive", False):
                continue
            eff_tags = [str(t) for t in (getattr(eff, "tags", None) or ())]
            if any("lockout" in t.lower() for t in eff_tags):
                continue
            duration = float(getattr(eff, "duration", 0.0) or 0.0)
            if duration >= 3600.0:
                continue  # Class buffs are already applied permanently via apply_class_buffs
            sc = getattr(eff, "stack_charge", None) or {}
            if isinstance(sc, dict) and "max" in sc:
                max_stacks = int(sc.get("max") or 1)
            elif isinstance(sc, dict):
                max_stacks = int(sc.get("nr_occurances", 1) or 1)
            else:
                max_stacks = 1
            initial_stacks = int(sc.get("initial", 1) or 1) if isinstance(sc, dict) else 1
            if duration <= 0.0 and max_stacks <= 1:
                continue

            eff_num = getattr(eff, "number", None)
            if eff_num is None:
                continue
            eff_id = f"{fqn}:{eff_num}"
            if eff_id in seen_ids:
                continue
            seen_ids.add(eff_id)

            raw_name = str(getattr(eff, "name", None) or parent_name).strip()
            eff_name = _strip_effect_number_suffix(raw_name, parent_name)

            if live_max_mods:
                tag_set = frozenset(eff_tags)
                for mod in live_max_mods:
                    if not _charge_mod_applies(mod, fqn=fqn, name=raw_name, tags=tag_set):
                        continue
                    if mod.is_percent:
                        max_stacks = int(round(max_stacks * (1.0 + float(mod.value))))
                    else:
                        max_stacks += int(mod.value)
            max_stacks = max(1, max_stacks)

            entries.append({
                "id": eff_id,
                "name": eff_name,
                "label": eff_name,
                "source_name": parent_name,
                "source_fqn": str(fqn),
                "effect_number": eff_num,
                "max_stacks": max_stacks,
                "initial_stacks": max(1, min(initial_stacks, max_stacks)),
                "duration": round(duration, 2),
                "scales_with_stacks": bool(sc.get("scales_with_stack_charge", False)) if isinstance(sc, dict) else False,
            })

    name_counts: dict[str, int] = {}
    for item in entries:
        k = item["name"].lower()
        name_counts[k] = name_counts.get(k, 0) + 1
    for item in entries:
        if name_counts.get(item["name"].lower(), 0) > 1:
            if item["source_name"].lower() != item["name"].lower():
                item["label"] = f"{item['name']} ({item['source_name']} #{item['effect_number']})"
            else:
                item["label"] = f"{item['name']} (#{item['effect_number']})"

    entries.sort(key=lambda item: (item["name"].lower(), item["label"].lower(), item["id"]))
    return entries


def apply_starting_buffs(
    player,
    sim,
    starting_buffs: dict[str, int] | None,
    verbose: bool = True,
) -> list[str]:
    """Seeds ``starting_buffs`` (``{effect_id_or_name: stacks}``) on ``player`` before combat begins."""
    if not starting_buffs:
        return []

    by_id: dict[str, tuple[Any, Any]] = {}
    by_name: dict[str, list[tuple[Any, Any]]] = {}
    seen_abls: set[int] = set()
    for db in (getattr(player, "ability_db", None) or {}, getattr(player, "passive_db", None) or {}):
        for abl in db.values():
            if id(abl) in seen_abls:
                continue
            seen_abls.add(id(abl))
            abl_fqn = getattr(abl, "fqn", None)
            if not abl_fqn:
                continue
            effs = getattr(abl, "effects", None) or {}
            eff_iter = effs.values() if isinstance(effs, dict) else effs
            for eff in eff_iter:
                eff_num = getattr(eff, "number", None)
                if eff_num is None:
                    continue
                canonical_id = f"{abl_fqn}:{eff_num}"
                by_id[canonical_id] = (abl, eff)
                if (
                    getattr(eff, "slot_type", None) == "conSlotEffectPositive"
                    and not getattr(eff, "is_hidden", False)
                    and not getattr(eff, "is_passive", False)
                ):
                    eff_name = str(getattr(eff, "name", "") or "").strip()
                    if eff_name:
                        by_name.setdefault(eff_name.lower(), []).append((abl, eff))

    applied: list[str] = []
    for raw_key, raw_stacks in starting_buffs.items():
        key = str(raw_key or "").strip()
        if not key:
            continue
        match = by_id.get(key)
        if match is None:
            candidates = by_name.get(key.lower(), [])
            if len(candidates) == 1:
                match = candidates[0]
            elif len(candidates) > 1 and verbose:
                ids = ", ".join(f"{a.fqn}:{e.number}" for a, e in candidates)
                print(f"[WARN] Starting buff name '{key}' is ambiguous ({ids}); use a canonical ID.")
                continue
        if match is None:
            if verbose:
                print(f"[WARN] Starting buff '{key}' is not in the current loadout; skipped.")
            continue

        owner_abl, eff_bp = match
        desired_stacks = max(1, int(raw_stacks))
        active_eff = player.apply_effect(
            sim,
            owner_abl,
            eff_bp,
            caster=player,
            initial_stacks_override=desired_stacks,
        )
        canonical_id = f"{owner_abl.fqn}:{eff_bp.number}"
        applied.append(canonical_id)
        if verbose:
            sim_log(
                sim,
                f"{player.name} starts with {active_eff.name} x{active_eff.stacks}",
            )

    if applied:
        player.recalculate_stats()
    return applied


_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_TACTICAL_BP_CACHE: dict[tuple[str, str], Any] = {}


def missing_rotation_abilities(rotation, ability_db) -> list[str]:
    """Ability ids used by the rotation (fixed/optional steps, priority-pool options, weave) absent from ``ability_db``.

    The rotation skips such an id silently at run time (a priority option is passed over, a fixed step blocks), so
    a stale or misspelled id would otherwise go unnoticed. Each id is listed once, in rotation order.
    """
    ids: list[str] = []
    for step in [*getattr(rotation, "sequence", []), *getattr(rotation, "weave", [])]:
        if getattr(step, "ability_id", None):
            ids.append(step.ability_id)
        for option in getattr(step, "pool", None) or []:
            if isinstance(option, dict) and option.get("ability_id"):
                ids.append(option["ability_id"])
    for entry in getattr(rotation, "_entries", []):  # abilities that start or end a block
        ids.extend(c["used"] for c in (entry.condition, entry.block.leave) if c and c.get("used"))
    missing: list[str] = []
    for ability_id in ids:
        if ability_id not in ability_db and ability_id not in missing:
            missing.append(ability_id)
    return missing


def _register_passive_blueprint(player, bp, sim):
    """Pass 1 for one passive: registers it in ``passive_db`` and applies flat ``stat_changes``."""
    from src.swtorsim.effects import ActiveEffect
    passive_abl = Ability(bp)
    player.passive_db[bp.fqn] = passive_abl
    if passive_abl.name:
        player.passive_db[passive_abl.name.strip().lower().replace(" ", "_")] = passive_abl
    if getattr(bp, "stat_changes", None):
        eff = ActiveEffect.from_stat_changes(
            {
                "fqn": bp.fqn,
                "name": bp.name,
                "tags": list(bp.tags or []),
                "stat_changes": bp.stat_changes,
            }
        )
        eff.is_passive = True
        eff.icon = getattr(bp, "icon", None)
        eff_key = bp.name or bp.fqn
        player.effects[eff_key] = eff
        from src.swtorsim.metrics import extract_effect_meta
        meta = extract_effect_meta(eff)
        meta["is_passive"] = True
        sim.tracker.log_effect_applied(
            player.name,
            eff_key,
            sim.current_time,
            stacks=getattr(eff, "stacks", 1),
            **meta,
        )
    return passive_abl


def _load_tactical_blueprint(fqn: str):
    """Loads (and caches) a tactical blueprint from the active environment's parsed data."""
    from src.swtorsim.abilities import AbilityBlueprint
    from src.swtorsim.config_load import fqn_to_relative_path
    from src.swtorsim.settings import get_extractor_data_dir

    parsed_dir = get_extractor_data_dir() / "parsed"
    if not parsed_dir.is_absolute():
        parsed_dir = _PROJECT_ROOT / parsed_dir
    key = (str(parsed_dir), fqn)
    if key not in _TACTICAL_BP_CACHE:
        path = parsed_dir / fqn_to_relative_path(fqn)
        if not path.is_file():
            raise ValueError(f"Tactical blueprint not found for '{fqn}': {path}")
        _TACTICAL_BP_CACHE[key] = AbilityBlueprint.from_file(path)
    return _TACTICAL_BP_CACHE[key]


def validate_tactical_for_class(fqn: str, class_name: str | None) -> None:
    """Raises ValueError unless ``fqn`` is a tactical usable by ``class_name`` (or generic)."""
    from src.swtorsim.run_config import CLASS_FQN_KEYWORDS, TACTICAL_PREFIX

    if not isinstance(fqn, str) or not fqn.startswith(TACTICAL_PREFIX):
        raise ValueError(f"swap_tactical target '{fqn}' is not a tactical ({TACTICAL_PREFIX}*).")
    keywords = CLASS_FQN_KEYWORDS.get(str(class_name or "").lower())
    if keywords is not None and "generic" not in fqn and not any(k in fqn for k in keywords):
        raise ValueError(f"Tactical '{fqn}' is not available to class '{class_name}'.")


def validate_pre_combat_rules(steps: list[dict], pull_conditions: dict | None) -> None:
    """Raises ValueError for unknown rule keys in ``wait_until`` steps or pull conditions."""
    from src.swtorsim.requirements import CONDITION_REGISTRY

    def _check(rules, label):
        if not rules:
            return
        if not isinstance(rules, dict):
            raise ValueError(f"{label} must be a rules object, got {type(rules).__name__}.")
        if "list" in rules and "logic" in rules:
            return  # extracted AST condition format
        unknown = []
        for k, v in rules.items():
            if k == "all":
                if not isinstance(v, list):
                    raise ValueError(f"{label} 'all' must be a list of rule objects, got {type(v).__name__}.")
                for idx, sub in enumerate(v):
                    _check(sub, f"{label}.all[{idx}]")
            elif k not in CONDITION_REGISTRY:
                unknown.append(k)
        if unknown:
            raise ValueError(f"{label} uses unknown condition(s): {', '.join(unknown)}.")

    for idx, step in enumerate(steps or []):
        if isinstance(step, dict) and "wait_until" in step:
            _check(step.get("wait_until"), f"Pre-combat step {idx + 1} wait_until")
    _check(pull_conditions, "pull_conditions")


def prepare_tactical_swaps(player, steps: list[dict], class_name: str | None) -> None:
    """Validates every ``swap_tactical`` step and preloads its blueprint into ``player.gear_library``."""
    for step in steps:
        fqn = step.get("swap_tactical") if isinstance(step, dict) else None
        if not fqn:
            continue
        validate_tactical_for_class(fqn, class_name)
        if fqn not in player.gear_library:
            player.gear_library[fqn] = _load_tactical_blueprint(fqn)


def _unequip_passive(player, fqn: str, sim) -> None:
    """Removes a passive's registration, permanent effects and procs; timed effects it already produced are kept."""
    old_abl = player.passive_db.pop(fqn, None)
    if old_abl is not None and getattr(old_abl, "name", None):
        alias = old_abl.name.strip().lower().replace(" ", "_")
        if player.passive_db.get(alias) is old_abl:
            player.passive_db.pop(alias, None)
    old_name = getattr(old_abl, "name", None) if old_abl is not None else None

    for entity in (player, getattr(player, "current_target", None)):
        if entity is None:
            continue
        entity._sim_ref = sim
        doomed = []
        for key, eff in list(entity.effects.items()):
            from_source = (
                str(key).startswith(f"{fqn}:")
                or getattr(eff, "fqn", None) == fqn
                or (entity is player and old_name and key == old_name and getattr(eff, "is_passive", False))
            )
            if not from_source:
                continue
            is_timed = getattr(eff, "expires_at", None) is not None
            if is_timed:
                continue
            doomed.append(key)
        entity.cleanup_expired_effects(doomed)

    player.proc_registry = {
        name: info for name, info in (player.proc_registry or {}).items() if info.get("source_fqn") != fqn
    }


def _equip_passive(player, bp, sim) -> None:
    """Pass 1 + Pass 2 for a single newly equipped passive, then refreshes its proc registry."""
    passive_abl = _register_passive_blueprint(player, bp, sim)
    for entry_id in passive_abl.entry_effect_ids:
        passive_abl.execute_effect(entry_id, player, player, sim)
    player.proc_registry.update(build_proc_registry({bp.fqn: bp}))


def swap_tactical(player, new_fqn: str, sim) -> bool:
    """Instant, off-GCD, zero-cost tactical swap. Returns False when ``new_fqn`` is already equipped.

    Unequips the current tactical (registration, permanent effects, triggers, proc registry;
    timed effects it already produced are always kept), equips the new one exactly like loadout
    setup does, and recalculates stats.
    """
    new_fqn = str(new_fqn or "").strip()
    old_fqn = getattr(player, "tactical_fqn", "") or ""
    if not new_fqn or new_fqn == old_fqn:
        return False
    bp = player.gear_library.get(new_fqn)
    if bp is None:
        bp = _load_tactical_blueprint(new_fqn)
        player.gear_library[new_fqn] = bp

    player._sim_ref = sim
    if old_fqn:
        _unequip_passive(player, old_fqn, sim)
    _equip_passive(player, bp, sim)
    player.tactical_fqn = new_fqn
    player.recalculate_stats()
    for abl in player.ability_db.values():
        if hasattr(abl, "apply_charge_modifiers"):
            abl.apply_charge_modifiers(player)

    if getattr(sim, "verbose", True):
        sim_log(sim, f"{player.name} swapped tactical {old_fqn or '<none>'} -> {new_fqn}")
    tracer = getattr(sim, "tracer", None)
    if tracer is not None and hasattr(tracer, "record_tactical_swap"):
        tracer.record_tactical_swap(
            sim.current_time, player.name, old_fqn, new_fqn,
            new_name=str(getattr(bp, "name", None) or new_fqn),
        )
    return True


def apply_target_start_hp(target, start_hp_pct: float) -> None:
    """Starts ``target`` at ``start_hp_pct`` % of its max HP (run config ``target_start_hp_pct``).

    Max HP is unchanged, so ``hp_ratio`` starts at the chosen fraction (30 -> sub-30% from the first hit).
    Rounded down, never above the chosen fraction; at least 1 HP.
    """
    pct = min(100.0, max(0.0, float(start_hp_pct)))
    target.hp = max(1, int(target.max_hp * pct / 100.0))
    target.start_hp = target.hp


def apply_target_end_hp(target, end_hp_pct: float) -> None:
    """Sets ``target.end_hp`` to ``end_hp_pct`` % of its max HP (run config ``target_end_hp_pct``).

    0 means the fight runs until ``target.hp <= 0`` (death). Any value in (0, 100) stops the fight
    once ``target.hp <= target.end_hp`` without firing death/kill triggers.
    """
    pct = min(100.0, max(0.0, float(end_hp_pct)))
    target.end_hp = 0 if pct <= 0.0 else int(target.max_hp * pct / 100.0)


def prepare_simulation(
    rotation_config,
    stats_config,
    loadout_blueprints,
    dummy_hp,
    debuff_module,
    verbose: bool = True,
    seed: int | None = None,
    tracer=None,
    config=None,
    precast: str | dict | None = None,
    pre_combat: list | None = None,
    pull_conditions: dict | None = None,
    pull_max_wait: float | None = None,
    gcd_stall: float = 0.0,
    incoming_attack_interval: float = 0.0,
    incoming_avoid_chance: float = 0.0,
    incoming_shield_chance: float = 0.0,
    target_start_hp_pct: float | None = None,
    target_end_hp_pct: float | None = None,
    starting_buffs: dict[str, int] | None = None,
    healing_target: bool = False,
    player_max_health: int | None = None,
):
    """Prepares simulation entities from unified loadout blueprints.

    ``healing_target``: adds one ally for friendly casts to land on (``player.ally``). Heals on the player
    always count.
    ``player_max_health``: for self heals that are a share of max health. None reads ``config.player_max_health`` when a
    run config is given, else ``run_config.TYPICAL_PLAYER_MAX_HEALTH``. The player is always at full health.

    ``target_start_hp_pct``: dummy HP at the fight start in % of ``dummy_hp`` (max HP stays ``dummy_hp``).
    None reads ``config.target_start_hp_pct`` when a run config is given, else 100 (full HP).
    ``target_end_hp_pct``: dummy HP stop threshold in % of ``dummy_hp``.
    None reads ``config.target_end_hp_pct`` when a run config is given, else 0 (fight until death).
    """
    active_abilities = {}
    passive_blueprints = {}

    # Separate active abilities from passives/gear
    for fqn, bp in loadout_blueprints.items():
        if bp.type == "active" and not fqn.startswith("tal."):
            # Instantiate runtime Ability from blueprint
            active_abilities[fqn] = Ability(bp)
        else:
            passive_blueprints[fqn] = bp

    # Initialize Player and Target
    player = Player(
        name=stats_config.get("class_name", "Unknown"),
        abilities=active_abilities,
        passives=passive_blueprints,
        resource=resource_type_for_class(stats_config.get("class_name")),
    )
    player.proc_registry = build_proc_registry(loadout_blueprints)
    player.gcd_stall = float(gcd_stall)

    # Set up player base stats. Standard health comes from the level curve.
    player.level = stats_config.get("level", player.level)
    raw_stats = stats_config.get("stats", {})
    if not isinstance(raw_stats, dict):
        raw_stats = {}
    # Copy so a shared "Force-Tech Power" key fills both stats without mutating the caller's dict.
    raw_stats = expand_force_tech_power(dict(raw_stats))
    for stat_key, stat_value in raw_stats.items():
        if stat_key == "Standard_health":
            continue
        player.base_stats[stat_key] = stat_value
    player.base_stats["Standard_health"] = player_standard_health(player.level)
    player.recalculate_stats()

    # Set up dummy
    # The training dummy has the level of the fight.
    target = Dummy("Target Dummy", hp=dummy_hp, level=player.level)
    if target_start_hp_pct is None:
        target_start_hp_pct = getattr(config, "target_start_hp_pct", 100.0) if config is not None else 100.0
    apply_target_start_hp(target, target_start_hp_pct)
    if target_end_hp_pct is None:
        target_end_hp_pct = getattr(config, "target_end_hp_pct", 0.0) if config is not None else 0.0
    apply_target_end_hp(target, target_end_hp_pct)
    from src.swtorsim.effects import EffectCollection
    target.effects = EffectCollection(copy.deepcopy(debuff_module))
    target.recalculate_stats()

    if seed is not None:
        random.seed(seed)
    sim = Simulation(verbose=verbose, seed=seed, tracer=tracer)
    sim.incoming_attack_interval = float(incoming_attack_interval)
    # TEMPORARY stand-in for a defense / shield roll (see TODO.md; events.py :: incoming_attack_result).
    sim.incoming_avoid_chance = float(incoming_avoid_chance)
    sim.incoming_shield_chance = float(incoming_shield_chance)
    sim.incoming_attack_attacker = target
    sim.incoming_attack_victim = player
    player.current_target = target
    if healing_target:
        player.ally = Ally()
    if player_max_health is None:
        player_max_health = getattr(config, "player_max_health", TYPICAL_PLAYER_MAX_HEALTH)
    player.max_hp = player.hp = int(player_max_health)

    from src.swtorsim.metrics import extract_effect_meta
    for eff_key, eff in target.effects.items():
        sim.tracker.log_effect_applied(
            target.name,
            eff_key,
            0.0,
            stacks=getattr(eff, "stacks", 1),
            **extract_effect_meta(eff),
        )

    sim.loading = True

    # Pass 1: Register all passive blueprints in `player.passive_db` and apply flat `stat_changes`
    # before executing any `entry_effect_ids` so cross-passive `has_ability` checks (e.g. Blood Tracker)
    # are independent of dictionary iteration order. After Pass 1 completes, Pass 2 runs `entry_effect_ids`.
    instantiated_passives = [
        _register_passive_blueprint(player, bp, sim) for bp in passive_blueprints.values()
    ]

    # A passive another loaded ability calls (execute_ability / programmatic hook, e.g. Explosive Ventilation's
    # High Velocity Supercharged Gas, The Life Warden's lockout) runs its entry effects only when called: it stays
    # registered (Pass 1) so the call finds it, but nothing of it is applied at load.
    called = called_ability_fqns(loadout_blueprints)
    for passive_abl in instantiated_passives:
        if passive_abl.fqn in called:
            continue
        for entry_id in passive_abl.entry_effect_ids:
            passive_abl.execute_effect(entry_id, player, player, sim)

    # Every player gets all class buffs plus the hidden permanent bonus
    apply_class_buffs(player, sim)
    player.recalculate_stats()
    sim.loading = False

    # Apply charge modifiers to active abilities
    for abl in player.ability_db.values():
        if hasattr(abl, "apply_charge_modifiers"):
            abl.apply_charge_modifiers(player)

    # Seed any configured starting caster buffs (after passives & charge caps are active)
    resolved_starting_buffs = (
        starting_buffs
        if starting_buffs is not None
        else (getattr(config, "starting_buffs", None) or {})
    )
    if resolved_starting_buffs:
        apply_starting_buffs(player, sim, resolved_starting_buffs, verbose=verbose)

    # Assign rotation
    player.rotation = Rotation(name="Custom Profile Loop", steps_config=rotation_config, loop=True)
    if verbose:
        for ability_id in missing_rotation_abilities(player.rotation, player.ability_db):
            print(f"[WARN] Rotation ability '{ability_id}' is not in the loadout; that step or option is never cast.")

    # Resolve pre-combat / pre-cast steps from the explicit arguments or the rotation file
    rot_precast = rotation_config.get("precast") if isinstance(rotation_config, dict) else None
    rot_pre_combat = rotation_config.get("pre_combat") if isinstance(rotation_config, dict) else None

    # An explicit empty value ([] / "") overrides the rotation file; only None falls back to it.
    resolved_precast = precast if precast is not None else rot_precast
    resolved_pre_combat = pre_combat if pre_combat is not None else rot_pre_combat
    pre_combat_steps = normalize_pre_combat(resolved_precast, resolved_pre_combat)

    # Track the equipped tactical so pre-combat swaps can unequip it, and validate/preload swap targets
    from src.swtorsim.run_config import TACTICAL_PREFIX
    cfg_tactical = getattr(config, "tactical_fqn", "") if config else ""
    player.tactical_fqn = cfg_tactical or next(
        (f for f in passive_blueprints if str(f).startswith(TACTICAL_PREFIX)), ""
    )
    player.starting_tactical_fqn = player.tactical_fqn
    if player.tactical_fqn and player.tactical_fqn in passive_blueprints:
        player.gear_library[player.tactical_fqn] = passive_blueprints[player.tactical_fqn]
    prepare_tactical_swaps(player, pre_combat_steps, stats_config.get("class_name"))

    # Fight-start (pull) gate: rotation-style rules that must hold before the rotation starts
    rot_pull = rotation_config.get("pull_conditions") if isinstance(rotation_config, dict) else None
    rot_pull_wait = rotation_config.get("pull_max_wait") if isinstance(rotation_config, dict) else None
    resolved_pull = pull_conditions if pull_conditions is not None else (rot_pull or {})
    resolved_pull_wait = pull_max_wait if pull_max_wait is not None else rot_pull_wait
    validate_pre_combat_rules(pre_combat_steps, resolved_pull)

    # Schedule initial lifecycle events
    if pre_combat_steps or resolved_pull:
        runner = PreCombatRunner(
            player,
            target,
            pre_combat_steps,
            pull_conditions=resolved_pull,
            pull_max_wait=float(resolved_pull_wait) if resolved_pull_wait is not None else DEFAULT_PRE_COMBAT_MAX_WAIT,
        )
        player.pre_combat = runner
        sim.pre_combat_runner = runner
        runner.request(sim, 0.0)
    else:
        sim.schedule_absolute(0.0, PlayerReady(player, target))
    first_regen_tick = random.uniform(0.0, ResourceTick.next_interval(player))
    sim.schedule_absolute(first_regen_tick, ResourceTick(player))

    if tracer is not None:
        tracer.record_initial_state(
            player=player,
            target=target,
            config=config,
            loadout_blueprints=loadout_blueprints,
            rotation_config=rotation_config,
        )

    return sim, player, target
