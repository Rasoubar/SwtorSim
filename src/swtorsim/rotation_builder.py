"""Browser-based rotation builder for authoring SwtorSim rotation JSON files."""

import argparse
import json
import os
import re
import sys
import webbrowser
from dataclasses import dataclass
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

SWTORSIM_ROOT = Path(__file__).resolve().parents[2]
if str(SWTORSIM_ROOT) not in sys.path:
    sys.path.insert(0, str(SWTORSIM_ROOT))

from src.swtorsim.cli import index_disciplines
from src.swtorsim.config_load import engine_made_ability_docs, fqn_to_relative_path, load_json_file
from src.swtorsim.data_access import confine_to_data, place_file
from src.swtorsim.local_server import LocalRequestHandler
from src.swtorsim.run_config import (
    BUILDS_DIR,
    DISCIPLINES_DIR,
    GEAR_PATH,
    LEGENDARY_PREFIX,
    RELICS_PATH,
    ROTATIONS_DIR,
    TACTICAL_PREFIX,
    custom_rotation_rel_dir,
    discipline_names,
    filter_gear_for_class,
    get_disciplines_dir,
    get_gear_path,
    get_relics_path,
    normalize_pre_combat,
    parse_hand_range,
    relic_menu_label,
    rotation_catalog_location,
    resolve_env_extractor_path,
    resolve_skill_tree_fqns,
)
from src.swtorsim.settings import get_extractor_data_dir
from src.swtorsim.cast_timeline import CastTimelineRecorder, ability_name_to_slug  # noqa: F401

PARSED_DIR = SWTORSIM_ROOT / "data" / "extractor" / "live" / "parsed"
UI_HTML_PATH = SWTORSIM_ROOT / "tools" / "rotation_builder_ui.html"
TIMELINE_UI_PATH = SWTORSIM_ROOT / "tools" / "rotation_timeline_ui.html"
MAP_UI_PATH = SWTORSIM_ROOT / "tools" / "rotation_map_ui.html"
CHART_UI_PATH = SWTORSIM_ROOT / "tools" / "rotation_chart_ui.html"
CHART_PRESETS_DIR = SWTORSIM_ROOT / "data" / "chart_presets"
GALACTIC_AXIOM_UI_PATH = SWTORSIM_ROOT / "tools" / "galactic_axiom_ui.html"
GALACTIC_AXIOM_DIR = SWTORSIM_ROOT / "data" / "galactic_axiom"
RULE_FORM_JS_PATH = SWTORSIM_ROOT / "tools" / "rotation_rule_form.js"
SHARE_IMAGE_JS_PATH = SWTORSIM_ROOT / "tools" / "share_image.js"
TUTORIAL_JS_PATH = SWTORSIM_ROOT / "tools" / "tutorial_showcase.js"
CREDITS_JS_PATH = SWTORSIM_ROOT / "tools" / "credits_modal.js"
SAVE_FILE_JS_PATH = SWTORSIM_ROOT / "tools" / "save_file.js"
CREDITS_MD_PATH = SWTORSIM_ROOT / "CREDITS.md"


# ---------------------------------------------------------------------------
# Data Structures & Catalog Discovery
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CastableAbility:
    """Metadata for a castable active ability discovered from a discipline loadout."""

    fqn: str
    name: str
    triggers_gcd: bool
    slug: str = ""
    cooldown: float = 0.0
    energy_cost: float = 0.0
    max_charges: int | None = None
    activation_type: str = "instant"
    activation_duration: float = 0.0


# ability_name_to_slug lives in src/swtorsim/cast_timeline.py (shared with the simulator); re-exported here.


def _resolve_workspace_path(rel_or_abs: str | Path) -> Path:
    """Resolves a path relative to SWTORSIM_ROOT if it is not already absolute/existing."""
    if not rel_or_abs or not str(rel_or_abs).strip():
        return Path("")
    p = Path(confine_to_data(rel_or_abs))
    if p.exists() and p != Path("."):
        return p.resolve()
    candidate = SWTORSIM_ROOT / p
    if candidate.exists() and candidate != SWTORSIM_ROOT:
        return candidate.resolve()
    return candidate


def loadout_fqns(
    spec_data: dict,
    choices: dict,
    tactical_fqn: str = "",
    legendary_fqns: list[str] | None = None,
    relic_fqns: list[str] | None = None,
) -> list[str]:
    """Baseline discipline abilities plus chosen skill-tree slots and optional gear/relics."""
    baseline = spec_data.get("active_abilities", [])
    if not isinstance(baseline, list):
        raise ValueError("Discipline file active_abilities must be a list.")

    tree_fqns = resolve_skill_tree_fqns(spec_data.get("skill_tree", {}), choices)
    extra: list[str] = []
    if tactical_fqn:
        extra.append(tactical_fqn)
    if legendary_fqns:
        extra.extend(f for f in legendary_fqns if f)
    if relic_fqns:
        extra.extend(f for f in relic_fqns if f)

    ordered: list[str] = []
    seen: set[str] = set()
    for fqn in [*baseline, *tree_fqns, *extra]:
        if not isinstance(fqn, str) or not fqn.strip():
            print(f"[WARN] Skipping invalid ability id: {fqn!r}")
            continue
        if fqn in seen:
            continue
        seen.add(fqn)
        ordered.append(fqn)
    return ordered


def build_castable_catalog(
    spec_path: str,
    choices_path: str | dict,
    parsed_dir: Path | None = None,
    tactical_fqn: str = "",
    legendary_fqns: list[str] | None = None,
    relic_fqns: list[str] | None = None,
    env: str = "live",
) -> list[CastableAbility]:
    """Returns active abilities for a discipline, skill-tree selection, and optional gear/relics, sorted by name."""
    active_env = str(env).lower().strip()
    if parsed_dir is None or parsed_dir == PARSED_DIR:
        parsed_dir = SWTORSIM_ROOT / get_extractor_data_dir(active_env) / "parsed"
    resolved_spec = _resolve_workspace_path(spec_path)
    spec_data = load_json_file(str(resolved_spec))
    if isinstance(choices_path, dict):
        choices = choices_path
    elif choices_path and Path(choices_path).is_file():
        resolved_choices = _resolve_workspace_path(choices_path)
        choices = load_json_file(str(resolved_choices))
    else:
        choices = {}

    actives: list[CastableAbility] = []
    passive_count = 0
    talent_count = 0

    for fqn in loadout_fqns(
        spec_data,
        choices,
        tactical_fqn=tactical_fqn,
        legendary_fqns=legendary_fqns,
        relic_fqns=relic_fqns,
    ):
        if fqn.startswith("tal."):
            talent_count += 1
            continue

        full_path = parsed_dir / fqn_to_relative_path(fqn)
        if not full_path.is_file():
            print(f"[WARN] Blueprint file not found for FQN '{fqn}': {full_path}")
            continue

        data = load_json_file(str(full_path))
        ability_type = data.get("type")
        if ability_type == "passive":
            passive_count += 1
            continue
        if ability_type != "active":
            print(
                f"[WARN] Skipping '{fqn}': type is {ability_type!r}, "
                "expected 'active' or 'passive'."
            )
            continue

        name = data.get("name")
        if not isinstance(name, str) or not name.strip():
            name = fqn
        activation = data.get("activation") or {}
        actives.append(
            CastableAbility(
                fqn=fqn,
                name=name,
                triggers_gcd=data.get("triggers_gcd") is not False,
                slug=ability_name_to_slug(name, fqn),
                cooldown=float(data.get("cooldown") or 0.0),
                energy_cost=float(data.get("energy_cost") or 0.0),
                max_charges=int(data["max_charges"]) if data.get("max_charges") is not None else None,
                activation_type=str(activation.get("type") or "instant"),
                activation_duration=float(activation.get("duration") or 0.0),
            )
        )

    actives.sort(key=lambda ability: (ability.name.lower(), ability.fqn))
    on_gcd = sum(ability.triggers_gcd for ability in actives)
    off_gcd = len(actives) - on_gcd
    print(
        f"[OK] Castable abilities: {len(actives)} "
        f"({on_gcd} on GCD, {off_gcd} off-GCD). "
        f"Omitted {passive_count} passives and {talent_count} talents."
    )
    return actives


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


def discover_loadout_catalog(
    spec_path: str,
    choices: dict | str,
    tactical_fqn: str = "",
    legendary_fqns: list[str] | None = None,
    relic_fqns: list[str] | None = None,
    parsed_dir: Path | None = None,
    env: str = "live",
) -> dict[str, Any]:
    active_env = str(env).lower().strip()
    cand = resolve_env_extractor_path(spec_path, active_env)
    if _resolve_workspace_path(cand).is_file():
        spec_path = cand
    if parsed_dir is None or parsed_dir == PARSED_DIR:
        parsed_dir = SWTORSIM_ROOT / get_extractor_data_dir(active_env) / "parsed"
    """
    Inspects all blueprints in a loadout (discipline + skill tree + tactical + legendaries + relics)
    and auto-discovers:
      - Castable active abilities (with slug, FQN, cooldown, cost, GCD, cast/channel info)
      - Caster buffs & proc buffs (with max stacks, duration, source)
      - Target debuffs & DoTs (with max stacks, duration, tick info, source)
      - Procs & ICD lockouts (for proc_cooldown_above)
      - Skill tree choice metadata (level -> slot -> ability/talent names)
    """
    resolved_spec = _resolve_workspace_path(spec_path)
    spec_data = load_json_file(str(resolved_spec))
    class_name, spec_name = discipline_names(spec_data, str(resolved_spec))
    default_class_folder, default_spec_folder = rotation_folder_defaults(str(resolved_spec))

    choices_dict: dict = {}
    if isinstance(choices, str) and choices.strip():
        resolved_choices = _resolve_workspace_path(choices)
        if resolved_choices.is_file():
            try:
                loaded = load_json_file(str(resolved_choices))
                if isinstance(loaded, dict):
                    choices_dict = loaded
            except Exception:
                choices_dict = {}
    elif isinstance(choices, dict):
        choices_dict = dict(choices)

    # Normalize skill tree choices to default to 1 if any level is missing
    skill_tree_raw = spec_data.get("skill_tree", {})
    normalized_choices: dict[str, int] = {}
    for lvl in skill_tree_raw:
        val = choices_dict.get(str(lvl), choices_dict.get(int(lvl) if str(lvl).isdigit() else lvl, 1))
        try:
            slot_int = int(val)
            if slot_int not in (1, 2, 3):
                slot_int = 1
        except (ValueError, TypeError):
            slot_int = 1
        normalized_choices[str(lvl)] = slot_int

    # Build human-readable skill tree metadata
    skill_tree_info: dict[str, dict[str, list[dict[str, str]]]] = {}
    for lvl, slots in sorted(skill_tree_raw.items(), key=lambda item: int(item[0]) if str(item[0]).isdigit() else 999):
        lvl_str = str(lvl)
        skill_tree_info[lvl_str] = {}
        if isinstance(slots, dict):
            for slot_key, fqns in slots.items():
                entries = []
                for fqn in fqns or []:
                    bp_path = parsed_dir / fqn_to_relative_path(fqn)
                    bp_name = fqn.split(".")[-1].replace("_", " ").title()
                    bp_type = "talent" if fqn.startswith("tal.") else "ability"
                    bp_icon = ""
                    if bp_path.is_file():
                        try:
                            bp_doc = load_json_file(str(bp_path))
                            bp_name = bp_doc.get("name") or bp_name
                            bp_type = bp_doc.get("type") or bp_type
                            bp_icon = bp_doc.get("icon") or ""
                        except Exception:
                            pass
                    entries.append({"fqn": fqn, "name": bp_name, "type": bp_type, "icon": bp_icon})
                skill_tree_info[lvl_str][str(slot_key)] = entries

    initial_fqns = loadout_fqns(
        spec_data,
        normalized_choices,
        tactical_fqn=tactical_fqn,
        legendary_fqns=legendary_fqns,
        relic_fqns=relic_fqns,
    )

    # Expand sub-abilities referenced by execute_ability or custom actions
    all_fqns: list[str] = []
    seen_fqns: set[str] = set()
    queue = list(initial_fqns)
    loaded_docs: dict[str, dict] = {}

    while queue:
        fqn = queue.pop(0)
        if not fqn or fqn in seen_fqns:
            continue
        seen_fqns.add(fqn)
        all_fqns.append(fqn)

        bp_path = parsed_dir / fqn_to_relative_path(fqn)
        if not bp_path.is_file():
            continue
        try:
            doc = load_json_file(str(bp_path))
        except Exception:
            continue
        loaded_docs[fqn] = doc

        for eff in doc.get("effects") or []:
            for branch in eff.get("branches") or []:
                for act in branch.get("actions") or []:
                    if not isinstance(act, dict):
                        continue
                    a_type = act.get("action_type")
                    ints = act.get("ints") or {}
                    if a_type == "execute_ability":
                        sub_spec = ints.get("ability_spec") or act.get("ability_spec")
                        if isinstance(sub_spec, str) and sub_spec and sub_spec not in seen_fqns:
                            queue.append(sub_spec)
                    elif a_type == "custom" and str(ints.get("param1", "")) == "6855115466292073041":
                        sub_spec = ints.get("param2")
                        if isinstance(sub_spec, str) and sub_spec and sub_spec not in seen_fqns:
                            queue.append(sub_spec)

    # Engine-made abilities (Leave Cover), from the same definitions the simulator loads.
    initial_fqns = list(initial_fqns)
    for fqn, doc in engine_made_ability_docs(all_fqns).items():
        if fqn not in seen_fqns:
            seen_fqns.add(fqn)
            all_fqns.append(fqn)
            initial_fqns.append(fqn)
            loaded_docs[fqn] = doc

    abilities_list: list[dict[str, Any]] = []
    caster_buffs_map: dict[str, dict[str, Any]] = {}
    target_debuffs_map: dict[str, dict[str, Any]] = {}
    procs_map: dict[str, dict[str, Any]] = {}

    initial_fqn_set = set(initial_fqns)

    for fqn in all_fqns:
        doc = loaded_docs.get(fqn)
        if not doc:
            continue

        parent_name = str(doc.get("name") or fqn).strip()
        ability_type = doc.get("type") or "passive"

        # 1. Castable active abilities (only those directly in the loadout)
        if fqn in initial_fqn_set and ability_type == "active" and not fqn.startswith("tal."):
            activation = doc.get("activation") or {}
            abilities_list.append(
                {
                    "fqn": fqn,
                    "name": parent_name,
                    "slug": ability_name_to_slug(parent_name, fqn),
                    "icon": doc.get("icon") or "",
                    "triggers_gcd": doc.get("triggers_gcd") is not False,
                    "cooldown": float(doc.get("cooldown") or 0.0),
                    "energy_cost": float(doc.get("energy_cost") or 0.0),
                    "max_charges": int(doc["max_charges"]) if doc.get("max_charges") is not None else None,
                    "activation_type": str(activation.get("type") or "instant"),
                    "activation_duration": float(activation.get("duration") or 0.0),
                }
            )

        if fqn.startswith("tal."):
            continue

        effects = doc.get("effects") or []
        is_aggressive_ability = "tag.abl.utility.aggressive_action" in (doc.get("tags") or [])

        # Map call_effect targets within this blueprint: effect_number -> set of to_actor strings
        called_to_actors: dict[int, set[str]] = {}
        called_with_enemy_override: set[int] = set()
        for eff in effects:
            for branch in eff.get("branches") or []:
                b_overrides = {
                    o.get("type")
                    for o in (branch.get("target_overrides") or [])
                    if isinstance(o, dict)
                }
                is_enemy_branch = bool(
                    b_overrides & {"trigger_target", "aoe_sphere", "aoe_cone", "enemies_list", "primary_target"}
                )
                for act in branch.get("actions") or []:
                    if isinstance(act, dict) and act.get("action_type") == "call_effect":
                        target_eff_num = act.get("effect")
                        to_actor = str(act.get("to_actor") or "")
                        if isinstance(target_eff_num, int):
                            called_to_actors.setdefault(target_eff_num, set()).add(to_actor)
                            if is_enemy_branch:
                                called_with_enemy_override.add(target_eff_num)

        for eff in effects:
            eff_num = eff.get("number", 1)
            raw_eff_name = str(eff.get("name") or parent_name).strip()
            eff_tags = [str(t) for t in (eff.get("tags") or [])]
            eff_tags_lower = " ".join(eff_tags).lower()
            initializers = eff.get("initializers") or []
            init_types = {
                init.get("initializer_type")
                for init in initializers
                if isinstance(init, dict)
            }
            is_passive_init = any(
                init.get("initializer_type") == "eff_initializer__set_passive"
                and (init.get("bools") or {}).get("is_passive", False)
                for init in initializers
                if isinstance(init, dict)
            )
            is_proc_init = "eff_initializer__set_effect_procs" in init_types
            is_hidden = bool(eff.get("is_hidden", False))
            duration = float(eff.get("duration") or 0.0)
            tick_interval = float(eff.get("tick_interval") or 0.0)
            stack_charge = eff.get("stack_charge") or {}
            max_stacks = int(stack_charge.get("max", stack_charge.get("nr_occurances", 1)) or 1)

            eff_icon = eff.get("icon") or doc.get("icon") or ""

            # Check lockout tags (e.g. tag.abl.sith_inquisitor.bloodletting_lockout)
            if any("lockout" in t.lower() for t in eff_tags):
                proc_label = _strip_effect_number_suffix(raw_eff_name, parent_name)
                procs_map[proc_label] = {
                    "name": proc_label,
                    "effect_name": raw_eff_name,
                    "source_name": parent_name,
                    "source_fqn": fqn,
                    "icd": duration,
                    "kind": "lockout_effect",
                    "icon": eff_icon,
                }
                continue

            # Check branch triggers for ICD (interval_61) on passive/proc abilities
            if ability_type == "passive":
                for branch in eff.get("branches") or []:
                    for trig in branch.get("triggers") or []:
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
                                "icon": eff_icon,
                            }

            # Skip passive container effects that don't expire
            if is_passive_init and duration <= 0.0:
                continue

            # Skip instant/transient delivery wrappers (duration <= 0.5s with is_hidden=True)
            if duration <= 0.0 and not is_proc_init and max_stacks <= 1:
                continue
            if is_hidden and duration <= 0.5 and not is_proc_init and max_stacks <= 1:
                continue

            # Inspect actions & triggers inside this effect
            has_damage_action = False
            has_negative_stat_mod = False
            has_positive_stat_mod = False
            has_target_damage_taken_trigger = False
            for branch in eff.get("branches") or []:
                for trig in branch.get("triggers") or []:
                    if trig.get("trigger") in ("on_damage_taken", "on_pre_damage_taken") and (trig.get("ints") or {}).get("actor") == 2:
                        has_target_damage_taken_trigger = True
                for act in branch.get("actions") or []:
                    if not isinstance(act, dict):
                        continue
                    a_type = act.get("action_type")
                    if a_type == "damage":
                        has_damage_action = True
                    elif a_type in ("modify_stat", "modify_meta_stat", "apply_conditional_stat_mod", "apply_conditional_meta_stat_mod"):
                        amt = act.get("amount_min")
                        if amt is None:
                            amt = (act.get("floats") or {}).get("amount", 0.0)
                        amt = float(amt or 0.0)
                        stat_str = str(act.get("stat") or (act.get("ints") or {}).get("stat") or "")
                        # Cost/cooldown reductions have negative amounts but are caster buffs
                        if stat_str in ("64", "67", "68", "69", "229") or "cost" in stat_str.lower() or "cooldown" in stat_str.lower():
                            has_positive_stat_mod = True
                        elif amt < 0:
                            has_negative_stat_mod = True
                        elif amt > 0:
                            has_positive_stat_mod = True

            # Classify as Target Debuff / DoT vs Caster Buff
            is_debuff_tag = any(
                kw in eff_tags_lower
                for kw in (
                    "debuff",
                    "damage_over_time",
                    "periodic_damage",
                    "accuracy_reduced",
                    "armor_reduced",
                    "vulnerable",
                    "marked",
                    "deathmark",
                    "slowed",
                    "stunned",
                )
            )
            is_dot = (tick_interval > 0.0 and has_damage_action) or "damage_over_time" in eff_tags_lower or "periodic_damage" in eff_tags_lower

            to_actors = called_to_actors.get(eff_num, set())
            targeted_at_enemy = (
                is_debuff_tag
                or is_dot
                or has_target_damage_taken_trigger
                or (eff_num in called_with_enemy_override and not is_proc_init)
                or (not is_proc_init and has_negative_stat_mod and not has_positive_stat_mod)
                or (not is_proc_init and is_aggressive_ability and eff.get("entry") and has_damage_action and duration > 0.0)
                or (not is_proc_init and ("actor_1" in to_actors) and has_negative_stat_mod)
            )

            clean_name = raw_eff_name
            if is_hidden and re.match(r"^.+_\d+$", raw_eff_name):
                clean_name = _strip_effect_number_suffix(raw_eff_name, parent_name)

            if targeted_at_enemy and not is_proc_init:
                existing = target_debuffs_map.get(clean_name)
                if not existing or max_stacks > existing["max_stacks"] or duration > existing["duration"]:
                    target_debuffs_map[clean_name] = {
                        "name": clean_name,
                        "source_name": parent_name,
                        "source_fqn": fqn,
                        "duration": duration,
                        "max_stacks": max_stacks,
                        "is_dot": is_dot,
                        "icon": eff_icon,
                    }
            else:
                existing = caster_buffs_map.get(clean_name)
                if not existing or max_stacks > existing["max_stacks"] or duration > existing["duration"]:
                    caster_buffs_map[clean_name] = {
                        "name": clean_name,
                        "source_name": parent_name,
                        "source_fqn": fqn,
                        "duration": duration,
                        "max_stacks": max_stacks,
                        "is_proc": is_proc_init or ability_type == "passive",
                        "icon": eff_icon,
                    }
                if is_proc_init and clean_name not in procs_map:
                    procs_map[clean_name] = {
                        "name": clean_name,
                        "source_name": parent_name,
                        "source_fqn": fqn,
                        "icd": duration,
                        "kind": "proc_buff",
                        "icon": eff_icon,
                    }

    abilities_list.sort(key=lambda a: (a["name"].lower(), a["fqn"]))
    caster_buffs_list = sorted(caster_buffs_map.values(), key=lambda b: b["name"].lower())
    target_debuffs_list = sorted(target_debuffs_map.values(), key=lambda d: d["name"].lower())
    procs_list = sorted(procs_map.values(), key=lambda p: p["name"].lower())

    # Class-filtered gear options
    gear_path = _resolve_workspace_path(get_gear_path(active_env))
    gear_data = load_json_file(str(gear_path)) if gear_path.is_file() else {}
    try:
        tacticals_map = filter_gear_for_class(gear_data, TACTICAL_PREFIX, class_name)
        legendaries_map = filter_gear_for_class(gear_data, LEGENDARY_PREFIX, class_name)
    except ValueError:
        tacticals_map = {}
        legendaries_map = {}

    tacticals_list = [{"name": k, "fqn": v} for k, v in sorted(tacticals_map.items())]
    legendaries_list = [{"name": k, "fqn": v} for k, v in sorted(legendaries_map.items())]

    return {
        "environment": active_env,
        "class_name": class_name,
        "spec_name": spec_name,
        "spec_path": spec_path,
        "default_class_folder": default_class_folder,
        "default_spec_folder": default_spec_folder,
        "choices": normalized_choices,
        "skill_tree": skill_tree_info,
        "tacticals": tacticals_list,
        "legendaries": legendaries_list,
        "abilities": abilities_list,
        "caster_buffs": caster_buffs_list,
        "target_debuffs": target_debuffs_list,
        "procs": procs_list,
    }


# ---------------------------------------------------------------------------
# Rotation Normalization & Validation
# ---------------------------------------------------------------------------

CONDITION_METADATA = [
    {
        "key": "caster_has_buff",
        "label": "Caster Has Buff",
        "category": "Caster Buffs",
        "value_type": "buff_name",
        "description": "True if the caster currently has the specified buff (or any buff in a list).",
    },
    {
        "key": "caster_does_not_have_buff",
        "label": "Caster Does NOT Have Buff",
        "category": "Caster Buffs",
        "value_type": "buff_name",
        "description": "True if the caster does NOT currently have the specified buff.",
    },
    {
        "key": "caster_buff_stacks",
        "label": "Caster Buff Stacks",
        "category": "Caster Buffs",
        "value_type": "buff_stacks",
        "description": "Checks stack/charge count on a caster buff (e.g. Harnessed Darkness >= 3).",
    },
    {
        "key": "caster_buff_remaining",
        "label": "Caster Buff Time Left",
        "category": "Caster Buffs",
        "value_type": "buff_remaining",
        "description": "Compares how many seconds are left on a caster buff (lt, lte, eq, gt, gte). A buff that is not active has 0 seconds left. A permanent buff has infinite time left.",
    },
    {
        "key": "target_has_debuff",
        "label": "Target Has Debuff / DoT",
        "category": "Target Debuffs",
        "value_type": "debuff_name",
        "description": "True if the target currently has the specified debuff or DoT.",
    },
    {
        "key": "target_doesnt_have_debuff",
        "label": "Target Does NOT Have Debuff / DoT",
        "category": "Target Debuffs",
        "value_type": "debuff_name",
        "description": "True if the target does NOT currently have the specified debuff or DoT.",
    },
    {
        "key": "target_debuff_stacks",
        "label": "Target Debuff Stacks",
        "category": "Target Debuffs",
        "value_type": "debuff_stacks",
        "description": "Checks stack count on a target debuff or DoT.",
    },
    {
        "key": "target_debuff_remaining",
        "label": "Target Debuff Time Left",
        "category": "Target Debuffs",
        "value_type": "debuff_remaining",
        "description": "Compares how many seconds are left on a target debuff or DoT (lt, lte, eq, gt, gte). One that is not active has 0 seconds left.",
    },
    {
        "key": "target_hp_pct",
        "label": "Target HP %",
        "category": "Target Health",
        "value_type": "hp_compare",
        "description": "Compares target HP ratio to a decimal fraction (e.g. 0.3 for 30%) with lt, lte, eq, gt, or gte. Optional bypass buff makes the rule true on its own.",
    },
    {
        "key": "caster_energy",
        "label": "Caster Force / Energy / Heat",
        "category": "Caster Resource",
        "value_type": "resource_compare",
        "description": "Compares the caster's primary resource to a threshold with lt, lte, eq, gt, or gte.",
    },
    {
        "key": "proc_cooldown",
        "label": "Proc Lockout / ICD (sec)",
        "category": "Cooldowns & Procs",
        "value_type": "proc_cooldown",
        "description": "Compares the proc's remaining ICD / lockout to a number of seconds. False while that proc buff is active.",
    },
    {
        "key": "ability_cooldown",
        "label": "Ability Cooldown (sec)",
        "category": "Cooldowns & Procs",
        "value_type": "ability_cooldown",
        "description": "Compares an ability's remaining cooldown to a number of seconds. A charge ability uses the time until its next charge when none are left.",
    },
    {
        "key": "ability_charges",
        "label": "Ability Charges",
        "category": "Cooldowns & Procs",
        "value_type": "ability_charges",
        "description": "Compares the charges an ability holds right now to a number (lt, lte, eq, gt, gte). An ability without charges holds 0.",
    },
    {
        "key": "target_hp_below_pct",
        "label": "Target HP Below % (Execute)",
        "category": "Target Health",
        "value_type": "hp_below",
        "picker": False,
        "description": "Legacy key. True when target HP ratio <= decimal fraction. Opening it in the builder rewrites it to target_hp_pct.",
    },
    {
        "key": "target_hp_above_pct",
        "label": "Target HP Above %",
        "category": "Target Health",
        "value_type": "hp_above",
        "picker": False,
        "description": "Legacy key. True when target HP ratio > decimal fraction. Opening it in the builder rewrites it to target_hp_pct.",
    },
    {
        "key": "caster_energy_above",
        "label": "Caster Force / Energy Above (>=",
        "category": "Caster Resource",
        "value_type": "resource_number",
        "picker": False,
        "description": "Legacy key. True when caster resource >= threshold. Opening it in the builder rewrites it to caster_energy.",
    },
    {
        "key": "caster_energy_below",
        "label": "Caster Force / Energy Below (<)",
        "category": "Caster Resource",
        "value_type": "resource_number",
        "picker": False,
        "description": "Legacy key. True when caster resource < threshold. Opening it in the builder rewrites it to caster_energy.",
    },
    {
        "key": "proc_cooldown_above",
        "label": "Proc Lockout / ICD Above (sec)",
        "category": "Cooldowns & Procs",
        "value_type": "proc_cooldown",
        "picker": False,
        "description": "Legacy key. Remaining proc ICD is > value seconds, and false while the proc buff is active.",
    },
    {
        "key": "ability_cooldown_under",
        "label": "Ability Cooldown Under (sec)",
        "category": "Cooldowns & Procs",
        "value_type": "ability_cooldown",
        "picker": False,
        "description": "Legacy key. Remaining cooldown is < value seconds.",
    },
    {
        "key": "ability_cooldown_above",
        "label": "Ability Cooldown Above (sec)",
        "category": "Cooldowns & Procs",
        "value_type": "ability_cooldown",
        "picker": False,
        "description": "Legacy key. Remaining cooldown is > value seconds.",
    },
]

KNOWN_RULE_KEYS = {item["key"] for item in CONDITION_METADATA}


def normalize_clip(raw: Any) -> dict[str, Any] | None:
    """Canonical ``clip`` policy of a step (``None`` when absent): only the keys that were set are kept."""
    if not isinstance(raw, dict):
        return None
    out: dict[str, Any] = {}
    if raw.get("channel_min_ticks") is not None:
        out["channel_min_ticks"] = max(0, int(raw["channel_min_ticks"]))
    if raw.get("channel_min_seconds") is not None:
        out["channel_min_seconds"] = max(0.0, float(raw["channel_min_seconds"]))
    if raw.get("rules"):
        out["rules"] = dict(raw["rules"])
    return out


def normalize_stop(raw: Any) -> dict[str, Any] | None:
    """Canonical ``stop`` policy of a channel step (``None`` when absent or empty): only the keys that were set are kept.

    Same fields as ``rotation.py :: parse_stop_policy`` (``after_ticks``, ``after_seconds``, ``after_gcds``, ``rules``).
    """
    if not isinstance(raw, dict):
        return None
    out: dict[str, Any] = {}
    if raw.get("after_ticks"):
        out["after_ticks"] = max(0, int(raw["after_ticks"]))
    for key in ("after_seconds", "after_gcds"):
        if raw.get(key):
            out[key] = max(0.0, float(raw[key]))
    if raw.get("rules"):
        out["rules"] = dict(raw["rules"])
    return out or None


def _put_stop(dest: dict[str, Any], src: dict[str, Any]) -> None:
    """Copies the canonical ``stop`` policy of ``src`` onto ``dest`` when it has one."""
    if (stop := normalize_stop(src.get("stop"))) is not None:
        dest["stop"] = stop


def normalize_rotation_steps(raw_steps: Any) -> tuple[list[dict[str, Any]], list[str]]:
    """
    Normalizes loaded rotation steps and repairs common hand-authored JSON issues
    (such as rule keys accidentally placed on the pool entry dict outside 'rules').
    """
    if isinstance(raw_steps, dict):
        raw_steps = raw_steps.get("sequence") or raw_steps.get("steps") or []
    if not isinstance(raw_steps, list):
        raise ValueError("Rotation file must be a JSON array of steps or contain a 'sequence' array.")

    normalized: list[dict[str, Any]] = []
    warnings: list[str] = []

    for idx, step in enumerate(raw_steps):
        if not isinstance(step, dict):
            warnings.append(f"Step #{idx + 1} was not an object and was skipped.")
            continue

        step_type = step.get("type", "fixed")
        if step_type == "loop_anchor":
            normalized.append({"type": "loop_anchor"})
        elif step_type == "opener_return":
            normalized.append({"type": "opener_return"})
        elif step_type in ("block_enter", "block_return"):
            marker = {"type": step_type, "block": str(step.get("block") or "")}
            if step_type == "block_enter":
                marker.update(_block_condition(step))
            normalized.append(marker)
        elif step_type == "fixed":
            lead_val = step.get("lead_time") if "lead_time" in step else step.get("pre_cast_offset")
            norm_fixed = {
                "type": "fixed",
                "ability_id": str(step.get("ability_id") or ""),
            }
            if lead_val is not None:
                norm_fixed["lead_time"] = float(lead_val)
            if (clip := normalize_clip(step.get("clip"))) is not None:
                norm_fixed["clip"] = clip
            _put_stop(norm_fixed, step)
            normalized.append(norm_fixed)
        elif step_type == "optional":
            rules = dict(step.get("rules") or {})
            lead_time = float(step.get("lead_time") or step.get("pre_cast_offset") or 0.0)
            for k, v in step.items():
                if k not in ("type", "ability_id", "rules", "lead_time", "pre_cast_offset") and k in KNOWN_RULE_KEYS:
                    rules[k] = v
                    warnings.append(
                        f"Step #{idx + 1} (Optional '{step.get('ability_id')}'): moved misplaced rule '{k}' into 'rules'."
                    )
            lead_val = step.get("lead_time") if "lead_time" in step else step.get("pre_cast_offset")
            norm_step = {
                "type": "optional",
                "ability_id": str(step.get("ability_id") or ""),
                "rules": rules,
            }
            if lead_val is not None:
                norm_step["lead_time"] = float(lead_val)
            if (clip := normalize_clip(step.get("clip"))) is not None:
                norm_step["clip"] = clip
            _put_stop(norm_step, step)
            normalized.append(norm_step)
        elif step_type == "priority_block":
            block_name = str(step.get("name") or f"Priority Block {idx + 1}")
            raw_pool = step.get("pool") or []
            clean_pool: list[dict[str, Any]] = []
            for row_idx, item in enumerate(raw_pool):
                if not isinstance(item, dict):
                    continue
                rules = dict(item.get("rules") or {})
                for k, v in item.items():
                    if k not in ("ability_id", "rules") and k in KNOWN_RULE_KEYS:
                        rules[k] = v
                        warnings.append(
                            f"Block '{block_name}' row #{row_idx + 1} ('{item.get('ability_id')}'): "
                            f"moved misplaced rule '{k}' into 'rules'."
                        )
                entry: dict[str, Any] = {
                    "ability_id": str(item.get("ability_id") or ""),
                    "rules": rules,
                }
                lead_val = item.get("lead_time") if "lead_time" in item else item.get("pre_cast_offset")
                if lead_val is not None:
                    entry["lead_time"] = float(lead_val)
                if (clip := normalize_clip(item.get("clip"))) is not None:
                    entry["clip"] = clip
                _put_stop(entry, item)
                clean_pool.append(entry)
            norm_block: dict[str, Any] = {
                "type": "priority_block",
                "name": block_name,
                "pool": clean_pool,
            }
            block_lead = step.get("lead_time") if "lead_time" in step else step.get("pre_cast_offset")
            if block_lead is not None:
                norm_block["lead_time"] = float(block_lead)
            if step.get("optional") is True:
                norm_block["optional"] = True
            elif step.get("optional"):
                warnings.append(f"Block '{block_name}': 'optional' must be true or false, so it was ignored.")
            normalized.append(norm_block)
        else:
            warnings.append(f"Step #{idx + 1}: unknown step type '{step_type}'.")

    return normalized, warnings


def _block_condition(raw: Any) -> dict[str, Any]:
    """``used`` / ``rules`` of a block's leave rule or entry marker, without the empty ones."""
    raw = raw if isinstance(raw, dict) else {}
    out: dict[str, Any] = {}
    if raw.get("used"):
        out["used"] = str(raw["used"])
    if raw.get("rules"):
        out["rules"] = dict(raw["rules"])
    return out


def normalize_blocks(raw: Any) -> tuple[list[dict[str, Any]], list[str]]:
    """The blocks of a rotation file (rotation.py :: Rotation.build_blocks) and warnings about parts that were left out.

    What can't work (no entry point, ...) is told by the Rotation Builder's linter, which sees every edit.

    Accepts the file wrapper (``{"blocks": [...], "sequence": [...]}``) or the block list itself.
    """
    entries = raw.get("blocks") if isinstance(raw, dict) else raw
    if entries is raw and any(isinstance(e, dict) and e.get("type") for e in raw or []):
        entries = []  # a bare step array is a rotation without blocks
    clean: list[dict[str, Any]] = []
    warnings: list[str] = []
    for idx, entry in enumerate(entries if isinstance(entries, list) else []):
        name = str(entry.get("name") or "").strip() if isinstance(entry, dict) else ""
        if not name or any(b["name"] == name for b in clean):
            warnings.append(f"Block #{idx + 1} has no name of its own and was skipped.")
            continue
        steps, step_warnings = normalize_rotation_steps(entry.get("steps") or [])
        warnings.extend(f"Block '{name}': {w}" for w in step_warnings)
        inner = [s for s in steps if s["type"] in ("fixed", "optional", "priority_block")]
        if len(inner) < len(steps):
            warnings.append(f"Block '{name}': markers inside a block do nothing and were removed.")
        block: dict[str, Any] = {"name": name, "steps": inner}
        if leave := _block_condition(entry.get("leave")):
            block["leave"] = leave
        clean.append(block)

    return clean, warnings


def normalize_pre_combat_steps(raw: Any) -> list[dict[str, Any]]:
    """Extracts the canonical pre-combat step list from a rotation file (``[]`` for bare arrays).

    Keeps only known keys per step kind and drops defaults (``wait_for_cooldown: false``) so saved
    files stay minimal. A legacy ``keep_timed_effects`` key on a swap step is dropped (timed buffs
    from the old tactical are always kept).
    """
    if not isinstance(raw, dict):
        return []
    clean: list[dict[str, Any]] = []
    for step in normalize_pre_combat(raw.get("precast"), raw.get("pre_combat")):
        if step.get("swap_tactical"):
            out: dict[str, Any] = {"swap_tactical": str(step["swap_tactical"])}
        elif "wait_until" in step:
            out = {"wait_until": dict(step.get("wait_until") or {})}
            if step.get("max_wait") is not None:
                out["max_wait"] = float(step["max_wait"])
        elif "wait" in step:
            out = {"wait": float(step["wait"])}
        else:
            out = {"ability": str(step.get("ability"))}
            if step.get("target") in ("self", "target"):
                out["target"] = step["target"]
            if step.get("wait_for_cooldown"):
                out["wait_for_cooldown"] = True
                if step.get("max_wait") is not None:
                    out["max_wait"] = float(step["max_wait"])
        clean.append(out)
    return clean


def normalize_weave_steps(raw: Any) -> list[dict[str, Any]]:
    """Extracts the loop-only "always weave" entries from a rotation file (``[]`` for bare arrays).

    Accepts the file wrapper (``{"weave": [...]}``) or the entry list itself. Each entry is
    ``{"ability_id", "rules"}`` plus an optional ``lead_time``, like an optional step without a position.
    """
    entries = raw.get("weave") if isinstance(raw, dict) else raw
    clean: list[dict[str, Any]] = []
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict) or entry.get("type") or not entry.get("ability_id"):
            continue
        out: dict[str, Any] = {"ability_id": str(entry["ability_id"]), "rules": dict(entry.get("rules") or {})}
        lead_val = entry.get("lead_time") if "lead_time" in entry else entry.get("pre_cast_offset")
        if lead_val is not None:
            out["lead_time"] = float(lead_val)
        if (clip := normalize_clip(entry.get("clip"))) is not None:
            out["clip"] = clip
        _put_stop(out, entry)
        clean.append(out)
    return clean


def normalize_pull_gate(raw: Any) -> dict[str, Any]:
    """Extracts ``pull_conditions`` / ``pull_max_wait`` from a rotation file (empty dict when unset)."""
    if not isinstance(raw, dict):
        return {}
    conds = raw.get("pull_conditions")
    if not isinstance(conds, dict) or not conds:
        return {}
    gate: dict[str, Any] = {"pull_conditions": dict(conds)}
    if raw.get("pull_max_wait") is not None:
        gate["pull_max_wait"] = float(raw["pull_max_wait"])
    return gate


def normalize_default_lead(raw: Any) -> dict[str, Any]:
    """Extracts the rotation-wide ``default_lead_time`` (seconds, >= 0) from a rotation file.

    Empty dict when unset or invalid: the engine then uses ``DEFAULT_OFF_GCD_LEAD_TIME``.
    """
    if not isinstance(raw, dict) or raw.get("default_lead_time") is None:
        return {}
    try:
        value = float(raw["default_lead_time"])
    except (TypeError, ValueError):
        return {}
    return {"default_lead_time": value} if value >= 0.0 else {}


def loaded_rotation(raw: Any) -> dict[str, Any]:
    """A rotation file as the builder page gets it: only known fields, numbers as numbers, plus repair ``warnings``."""
    steps, warnings = normalize_rotation_steps(raw)
    blocks, block_warnings = normalize_blocks(raw)
    return {
        "steps": steps,
        "pre_combat": normalize_pre_combat_steps(raw),
        "weave": normalize_weave_steps(raw),
        "blocks": blocks,
        **normalize_pull_gate(raw),
        **normalize_default_lead(raw),
        "warnings": warnings + block_warnings,
    }


def build_rotation_file_data(
    steps: list[dict[str, Any]],
    pre_combat: list[dict[str, Any]] | None,
    pull_conditions: dict[str, Any] | None = None,
    pull_max_wait: float | None = None,
    weave: list[dict[str, Any]] | None = None,
    default_lead_time: float | None = None,
    blocks: list[dict[str, Any]] | None = None,
) -> Any:
    """Rotation file payload: a bare step array, or a
    ``{"pre_combat", "pull_conditions", "default_lead_time", "weave", "blocks", "sequence"}`` wrapper when
    pre-combat steps, fight-start (pull) conditions, a rotation-wide default lead, loop-only weave entries or blocks are
    set."""
    pre = normalize_pre_combat_steps({"pre_combat": pre_combat or []})
    gate = normalize_pull_gate({"pull_conditions": pull_conditions, "pull_max_wait": pull_max_wait})
    lead = normalize_default_lead({"default_lead_time": default_lead_time})
    weave_entries = normalize_weave_steps(weave or [])
    block_list, _ = normalize_blocks(blocks or [])
    if not pre and not gate and not lead and not weave_entries and not block_list:
        return steps
    data: dict[str, Any] = {}
    if pre:
        data["pre_combat"] = pre
    data.update(gate)
    data.update(lead)
    if weave_entries:
        data["weave"] = weave_entries
    if block_list:
        data["blocks"] = block_list
    data["sequence"] = steps
    return data


def checked_rotation_file(raw: Any) -> tuple[Any, list[str]]:
    """Someone's rotation file as it may be stored: checked like a loaded one (``loaded_rotation``), plus its warnings."""
    data = loaded_rotation(raw)
    file_data = build_rotation_file_data(
        data["steps"], data["pre_combat"], data.get("pull_conditions"), data.get("pull_max_wait"),
        weave=data["weave"], default_lead_time=data.get("default_lead_time"), blocks=data["blocks"],
    )
    return file_data, data["warnings"]


def class_tactical_fqns(class_name: str, env: str = "live") -> list[str]:
    """Tactical FQNs available to ``class_name`` (class-specific and generic)."""
    gear_path = _resolve_workspace_path(get_gear_path(str(env).lower().strip()))
    gear_data = load_json_file(str(gear_path)) if gear_path.is_file() else {}
    return sorted(filter_gear_for_class(gear_data, TACTICAL_PREFIX, class_name).values())


def get_workspace_catalog(env: str = "live") -> dict[str, Any]:
    """Returns available disciplines, choices files, run configs, existing rotations, and relics."""
    active_env = str(env).lower().strip()
    disc_dir_rel = get_disciplines_dir(active_env)
    parsed_dir = SWTORSIM_ROOT / get_extractor_data_dir(active_env) / "parsed"
    relics_path_rel = get_relics_path(active_env)
    disc_dir = _resolve_workspace_path(disc_dir_rel)
    disciplines = index_disciplines(str(disc_dir))
    # Convert absolute discipline paths back to workspace-relative POSIX paths
    rel_disciplines: dict[str, dict[str, str]] = {}
    for cls_name, specs in disciplines.items():
        rel_disciplines[cls_name] = {}
        for sp_name, sp_path in specs.items():
            try:
                rel_p = Path(sp_path).resolve().relative_to(SWTORSIM_ROOT).as_posix()
            except ValueError:
                rel_p = str(sp_path)
            rel_disciplines[cls_name][sp_name] = rel_p

    def _scan_json_dir(dir_rel: str) -> list[dict[str, Any]]:
        base = _resolve_workspace_path(dir_rel)
        items: list[dict[str, Any]] = []
        if not base.is_dir():
            return items
        for path in sorted(base.rglob("*.json")):
            if not path.is_file():
                continue
            rel = path.relative_to(base)
            is_custom = any(p.lower() == "custom" for p in rel.parts)
            label = rel.with_suffix("").as_posix()
            try:
                rel_path = path.resolve().relative_to(SWTORSIM_ROOT).as_posix()
            except ValueError:
                rel_path = str(path)
            items.append({"label": label, "path": rel_path, "name": path.name, "is_custom": is_custom})
        return items

    def _scan_rotations(dir_rel: str) -> list[dict[str, Any]]:
        base = _resolve_workspace_path(dir_rel)
        items: list[dict[str, Any]] = []
        if not base.is_dir():
            return items
        for path in sorted(base.rglob("*.json")):
            if not path.is_file():
                continue
            rel = path.relative_to(base)
            cls, sp, is_custom = rotation_catalog_location(rel.parts)
            clean_label = rel.with_suffix("").as_posix()
            try:
                rel_path = path.resolve().relative_to(SWTORSIM_ROOT).as_posix()
            except ValueError:
                rel_path = str(path)
            items.append({
                "label": clean_label,
                "name": path.name,
                "path": rel_path,
                "class": cls,
                "spec": sp,
                "is_custom": is_custom,
            })
        return items

    rotations_files = _scan_rotations(ROTATIONS_DIR)
    run_configs = _scan_json_dir("data/run_config")
    builds_files = _scan_json_dir(BUILDS_DIR)

    relics_path = _resolve_workspace_path(relics_path_rel)
    relics_raw = load_json_file(str(relics_path)) if relics_path.is_file() else []
    relics_list = []
    for fqn in relics_raw:
        if not isinstance(fqn, str):
            continue
        short_lbl = relic_menu_label(fqn)
        r_name = short_lbl
        r_type = "active" if ".onuse." in fqn else "passive"
        bp_file = parsed_dir / fqn_to_relative_path(fqn)
        if bp_file.is_file():
            try:
                bp_doc = load_json_file(str(bp_file))
                r_name = bp_doc.get("name") or short_lbl
                r_type = bp_doc.get("type") or r_type
            except Exception:
                pass
        tag_lbl = "On-Use" if r_type == "active" else "Proc"
        relics_list.append(
            {
                "label": f"{r_name} [{tag_lbl}] ({short_lbl})",
                "name": r_name,
                "short_label": short_lbl,
                "type": r_type,
                "fqn": fqn,
            }
        )

    return {
        "environment": active_env,
        "disciplines": rel_disciplines,
        "choices_files": [],
        "rotations": rotations_files,
        "run_configs": run_configs,
        "builds": builds_files,
        "relics": relics_list,
        # Legacy keys stay in CONDITION_METADATA for normalization, and out of the picker.
        "conditions": [item for item in CONDITION_METADATA if item.get("picker", True)],
    }


def load_builder_run_config(rel_path: str) -> dict[str, Any]:
    """Loads a run config for the builder: its raw JSON, inline choices, and the class/spec/environment its
    ``spec_path`` points at (run configs often carry only ``spec_path``). Raises FileNotFoundError."""
    target_file = _resolve_workspace_path(rel_path)
    if not target_file.is_file():
        raise FileNotFoundError(f"Run config not found: {rel_path}")
    rc_data = load_json_file(str(target_file))
    choices_data: dict[str, Any] = {}
    inline_choices = rc_data.get("choices_override") or rc_data.get("choices")
    if isinstance(inline_choices, dict) and inline_choices:
        choices_data.update({str(k): v for k, v in inline_choices.items()})
    result: dict[str, Any] = {"run_config": rc_data, "choices": choices_data}

    spec_path = str(rc_data.get("spec_path") or "")
    if spec_path:
        norm = spec_path.replace("\\", "/")
        if "/extractor/pts/" in norm:
            result["environment"] = "pts"
        elif "/extractor/live/" in norm:
            result["environment"] = "live"
        try:
            spec_file = _resolve_workspace_path(spec_path)
            if spec_file.is_file():
                class_name, spec_name = discipline_names(load_json_file(str(spec_file)), str(spec_file))
                result["class_name"] = class_name
                result["spec_name"] = spec_name
        except Exception:
            pass  # the UI falls back to matching on spec_path alone
    return result


def _discipline_key(spec_path: str) -> tuple[str, str]:
    """(class folder, discipline file) of a discipline path; the same for its live and PTS copies."""
    path = Path(str(spec_path).replace("\\", "/"))
    return (path.parent.name.lower(), path.name.lower())


def find_preview_run_config(spec_path: str, preferred: str | None = None) -> tuple[str, dict[str, Any]] | None:
    """Run config for the preview's discipline: ``preferred`` (the config picked in the builder) when it is for the
    same discipline, else the first matching file in data/run_config (top-level files before ``custom/``).
    Returns (path, raw JSON), or None when no run config is for this discipline."""
    if not spec_path:
        return None
    key = _discipline_key(spec_path)
    candidates: list[Path] = []
    if preferred:
        candidates.append(_resolve_workspace_path(preferred))
    base = _resolve_workspace_path("data/run_config")
    if base.is_dir():
        candidates += sorted(
            base.rglob("*.json"),
            key=lambda f: (len(f.relative_to(base).parts) > 1, f.as_posix().lower()),
        )
    for path in candidates:
        if not path.is_file():
            continue
        try:
            raw = load_json_file(str(path))
        except (OSError, ValueError):
            continue
        if isinstance(raw, dict) and raw.get("spec_path") and _discipline_key(raw["spec_path"]) == key:
            try:
                rel = path.resolve().relative_to(SWTORSIM_ROOT).as_posix()
            except ValueError:
                rel = str(path)
            return rel, raw
    return None


def _preview_combat_distance(
    run_config: dict[str, Any] | None, requested: Any = None
) -> tuple[float, str]:
    """(combat_distance in m, where it came from) for the preview.

    The builder's Distance field (``requested``) when it holds a number, else the matched run config's
    ``combat_distance``, else the run config default (RunConfig.combat_distance). Source: "field", "run_config",
    "default".
    """
    from src.swtorsim.run_config import RunConfig

    def _number(raw: Any) -> float | None:
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            return None
        try:
            value = float(raw)
        except (TypeError, ValueError):
            return None
        return max(0.0, value) if value == value else None  # NaN -> not set

    for raw, source in ((requested, "field"), ((run_config or {}).get("combat_distance"), "run_config")):
        value = _number(raw)
        if value is not None:
            return value, source
    return float(RunConfig.__dataclass_fields__["combat_distance"].default), "default"


def _preview_target_states(run_config: dict[str, Any] | None, requested: Any = None) -> list[str]:
    """Run config ``target_states`` for the preview: the payload's list when given, else the matched run config's
    (like the build), else none. Unknown ids are dropped."""
    from src.swtorsim.run_config import TARGET_STATE_IDS

    raw = requested if isinstance(requested, list) else (run_config or {}).get("target_states")
    if not isinstance(raw, list):
        return []
    return [s for s in raw if isinstance(s, str) and s in TARGET_STATE_IDS]


def run_dry_run_preview(payload: dict[str, Any]) -> dict[str, Any]:
    """Runs a quick single-iteration simulation preview for the current rotation and loadout."""
    env = payload.get("env") or payload.get("environment") or "live"
    active_env = str(env).lower().strip()
    parsed_dir = SWTORSIM_ROOT / get_extractor_data_dir(active_env) / "parsed"
    level = int(payload.get("level") or (85 if active_env == "pts" else 80))
    import random
    from src.swtorsim.config_load import (
        load_character_stats_from_json,
        load_complete_loadout,
        load_target_state_effects,
        load_training_dummy_armor_debuffs,
    )
    from src.swtorsim.events import PlayerReady, ResourceTick
    from src.swtorsim.rotation import Rotation
    from src.swtorsim.settings import set_data_environment, set_stem_matching
    # Curves, debuff path and other env-aware loaders read the global environment, so pin it to the payload's.
    set_data_environment(active_env)
    from src.swtorsim.setup import prepare_simulation

    spec_path = str(_resolve_workspace_path(payload["spec_path"]))
    spec_data = load_json_file(spec_path)
    class_name, _spec_name = discipline_names(spec_data, spec_path)
    choices = payload.get("choices") or {}
    tactical_fqn = payload.get("tactical_fqn") or ""
    legendary_fqns = payload.get("legendary_fqns") or []
    relic_fqns = payload.get("relic_fqns") or []
    rotation_steps = payload.get("rotation") or []
    weave_entries = normalize_weave_steps(payload.get("weave") or [])
    default_lead = normalize_default_lead(payload)
    blocks, _ = normalize_blocks(payload.get("blocks") or [])
    if weave_entries or default_lead or blocks:
        # Loop-only weave entries, blocks and the rotation-wide default lead travel with the steps in the
        # dict form Rotation understands.
        rotation_steps = {"sequence": rotation_steps, "weave": weave_entries, "blocks": blocks, **default_lead}
    duration = min(120.0, max(5.0, float(payload.get("duration") or 30.0)))

    # Build and weapon ranges come from the run config for this discipline (the one picked in the builder if it
    # matches), so the preview runs at that config's GCD and weapon damage. Without one: the first build file and
    # no weapon damage.
    match = find_preview_run_config(payload["spec_path"], payload.get("run_config_path"))
    build_source = None
    stats_path = ""
    if match is not None:
        match_stats = _resolve_workspace_path(str(match[1].get("stats_path") or ""))
        if match_stats.is_file():
            stats_path = str(match_stats)
            build_source = match[0]
    if not stats_path:
        builds = _resolve_workspace_path(BUILDS_DIR)
        build_files = sorted(builds.glob("*.json")) if builds.is_dir() else []
        stats_path = str(build_files[0]) if build_files else ""
    if not stats_path:
        raise ValueError("No build stats JSON found in data/builds.")

    set_stem_matching(True)
    from src.swtorsim.run_config import discipline_fqn_for_spec
    from src.swtorsim.settings import set_default_discipline
    set_default_discipline(discipline_fqn_for_spec(spec_path))
    random.seed(42)

    fqns = loadout_fqns(
        spec_data,
        choices,
        tactical_fqn=tactical_fqn,
        legendary_fqns=legendary_fqns,
        relic_fqns=relic_fqns,
    )
    loadout_bps = load_complete_loadout(fqns, parsed_dir=str(parsed_dir))
    stats_cfg = load_character_stats_from_json(class_name, stats_path, level)
    if build_source is not None:
        main_min, main_max = parse_hand_range(match[1].get("main_hand"), "main_hand")
        off_min, off_max = parse_hand_range(match[1].get("off_hand"), "off_hand")
        stats_cfg["stats"].update(
            {"Main_hand_min": main_min, "Main_hand_max": main_max, "Off_hand_min": off_min, "Off_hand_max": off_max}
        )
    debuff_mod = {}
    try:
        rc_match = match[1] if match is not None else {}
        use_dummy_debuff = payload.get(
            "training_dummy_armor_debuff",
            rc_match.get("training_dummy_armor_debuff", True),
        )
        req_dummy_debuffs = payload.get("training_dummy_debuffs")
        if not isinstance(req_dummy_debuffs, list):
            req_dummy_debuffs = rc_match.get("training_dummy_debuffs")
        if use_dummy_debuff:
            debuff_mod.update(
                load_training_dummy_armor_debuffs(
                    enabled_debuffs=req_dummy_debuffs if isinstance(req_dummy_debuffs, list) else None
                )
            )
    except Exception:
        pass
    target_states = _preview_target_states(match[1] if match is not None else None, payload.get("target_states"))
    debuff_mod.update(load_target_state_effects(target_states))

    precast_opt = payload.get("precast")
    pre_combat_opt = payload.get("pre_combat")
    gate = normalize_pull_gate(payload)
    sim, player, target = prepare_simulation(
        rotation_steps,
        stats_cfg,
        loadout_bps,
        10_000_000,
        debuff_mod,
        precast=precast_opt,
        pre_combat=pre_combat_opt,
        pull_conditions=gate.get("pull_conditions"),
        pull_max_wait=gate.get("pull_max_wait"),
    )
    player.rotation = Rotation("PreviewRotation", rotation_steps)
    # Distance: the builder's Distance field, else the matched run config's (like the build), else the run config
    # default; set on both so an earlier run in the same process cannot leave its distance behind. Ability ranges
    # and in_range conditions read it.
    combat_distance, distance_source = _preview_combat_distance(
        match[1] if match is not None else None, payload.get("combat_distance")
    )
    player.combat_distance = combat_distance
    target.combat_distance = combat_distance

    # Per-cast rows (step, resource, buffs, cast/channel timing) for the preview table and Cast Timeline
    recorder = CastTimelineRecorder(player).install()

    sim.run_timed(duration=duration)

    total_dmg = getattr(sim.tracker, "total_damage", 0.0) if hasattr(sim, "tracker") and sim.tracker else (getattr(target, "start_hp", target.max_hp) - target.hp)
    combat_dur = sim.get_combat_duration() if getattr(sim, "combat_start_time", None) is not None else duration
    dps = total_dmg / combat_dur if combat_dur > 0 else 0.0

    # T0 = combat start (pre-combat rows get negative combat_time); raw sim time stays in "time"
    t0 = sim.combat_start_time if sim.combat_start_time is not None else (sim.pre_combat_end_time or 0.0)
    cast_log = recorder.finalize(t0)
    buff_windows: list[dict[str, Any]] = []
    if hasattr(sim, "tracker") and sim.tracker is not None:
        from src.swtorsim.metrics import build_buff_rows, build_timeline_buff_windows
        sim.tracker.finalize_effects(sim.current_time)
        buff_rows = build_buff_rows(sim.tracker, target.name, t0, combat_dur)
        buff_windows = build_timeline_buff_windows(buff_rows)
    runner = getattr(player, "pre_combat", None)
    swaps = [
        {**sw, "time": round(sw["t"], 2), "combat_time": round(sw["t"] - t0, 2)}
        for sw in (getattr(runner, "swaps", None) or [])
    ]
    skipped = [
        {**sk, "time": round(sk["t"], 2), "combat_time": round(sk["t"] - t0, 2)}
        for sk in (getattr(runner, "skipped", None) or [])
    ]

    return {
        "duration": duration,
        "total_damage": round(total_dmg, 0),
        "dps": round(dps, 1),
        "casts": cast_log,
        "buff_windows": buff_windows,
        "combat_start_time": round(t0, 2),
        "pre_combat_duration": round(max(0.0, t0), 2),
        "tactical_swaps": swaps,
        "pre_combat_skipped": skipped,
        "final_tactical": getattr(player, "tactical_fqn", ""),
        "build_path": Path(stats_path).name,
        "build_source": build_source,
        "combat_distance": combat_distance,
        "combat_distance_source": distance_source,
        "target_states": target_states,
        "pull_gate_wait": (
            round(runner.pull_time - runner.pull_gate_start, 2)
            if runner is not None and runner.pull_time is not None and runner.pull_gate_start is not None
            else None
        ),
    }


# ---------------------------------------------------------------------------
# Local Web Server Handler
# ---------------------------------------------------------------------------


class RotationBuilderRequestHandler(LocalRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        # Keep console output clean
        pass

    def _send_json(self, data: Any, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        route = parsed.path

        try:
            page_path = {
                "/": UI_HTML_PATH,
                "/index.html": UI_HTML_PATH,
                "/timeline": TIMELINE_UI_PATH,
                "/timeline.html": TIMELINE_UI_PATH,
                "/map": MAP_UI_PATH,
                "/map.html": MAP_UI_PATH,
                "/rotation_chart": CHART_UI_PATH,
                "/rotation_chart.html": CHART_UI_PATH,
                "/galactic_axiom": GALACTIC_AXIOM_UI_PATH,
                "/galactic_axiom.html": GALACTIC_AXIOM_UI_PATH,
            }.get(route)
            if page_path is not None:
                if not page_path.is_file():
                    self._send_json({"error": f"UI file not found at {page_path}"}, status=500)
                    return
                html_bytes = page_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(html_bytes)
                return

            # Rule form script shared by the builder page and the Rotation Map window.
            if route == "/rule_form.js":
                if not RULE_FORM_JS_PATH.is_file():
                    self._send_json({"error": f"Script not found at {RULE_FORM_JS_PATH}"}, status=500)
                    return
                js_bytes = RULE_FORM_JS_PATH.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/javascript; charset=utf-8")
                self.send_header("Content-Length", str(len(js_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(js_bytes)
                return

            # Share Image painter (rotation image), shared with the Combat Simulator page.
            if route == "/share_image.js":
                if not SHARE_IMAGE_JS_PATH.is_file():
                    self._send_json({"error": f"Script not found at {SHARE_IMAGE_JS_PATH}"}, status=500)
                    return
                js_bytes = SHARE_IMAGE_JS_PATH.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/javascript; charset=utf-8")
                self.send_header("Content-Length", str(len(js_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(js_bytes)
                return

            if route == "/chart_catalog.json":
                from tools.build_chart_catalog import build_chart_catalog_data
                self._send_json(build_chart_catalog_data(env="live", swtorsim_root=SWTORSIM_ROOT))
                return

            if route == "/chart_ability_map.json":
                from tools.build_chart_catalog import build_chart_ability_map_data
                self._send_json(build_chart_ability_map_data(env="live", swtorsim_root=SWTORSIM_ROOT))
                return

            if route.startswith("/chart_presets/"):
                rel_name = unquote(route[len("/chart_presets/"):]).strip("/")
                if not rel_name or "/" in rel_name or "\\" in rel_name or ".." in rel_name:
                    self._send_json({"error": "Invalid preset path"}, status=400)
                    return
                preset_path = CHART_PRESETS_DIR / rel_name
                if not preset_path.is_file():
                    self._send_json({"error": f"Preset not found: {rel_name}"}, status=404)
                    return
                raw = preset_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)
                return

            if route.startswith("/galactic_axiom/"):
                rel_path = unquote(route[len("/galactic_axiom/"):]).lstrip("/")
                if not rel_path or "\\" in rel_path or ".." in rel_path.split("/"):
                    self._send_json({"error": "Invalid Galactic Axiom asset path"}, status=400)
                    return
                base_dir = GALACTIC_AXIOM_DIR.resolve()
                asset_path = (GALACTIC_AXIOM_DIR / rel_path).resolve()
                try:
                    asset_path.relative_to(base_dir)
                except ValueError:
                    self._send_json({"error": "Invalid Galactic Axiom asset path"}, status=400)
                    return
                if not asset_path.is_file():
                    self._send_json({"error": f"Asset not found: {rel_path}"}, status=404)
                    return
                ctype = {
                    ".json": "application/json; charset=utf-8",
                    ".png": "image/png",
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                    ".webp": "image/webp",
                    ".gif": "image/gif",
                    ".svg": "image/svg+xml",
                }.get(asset_path.suffix.lower(), "application/octet-stream")
                raw = asset_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)
                return

            if route == "/tutorial_showcase.js":
                if not TUTORIAL_JS_PATH.is_file():
                    self._send_json({"error": f"Script not found at {TUTORIAL_JS_PATH}"}, status=500)
                    return
                js_bytes = TUTORIAL_JS_PATH.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/javascript; charset=utf-8")
                self.send_header("Content-Length", str(len(js_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(js_bytes)
                return

            if route == "/save_file.js":
                js_bytes = SAVE_FILE_JS_PATH.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/javascript; charset=utf-8")
                self.send_header("Content-Length", str(len(js_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(js_bytes)
                return

            if route == "/credits_modal.js":
                if not CREDITS_JS_PATH.is_file():
                    self._send_json({"error": f"Script not found at {CREDITS_JS_PATH}"}, status=500)
                    return
                js_bytes = CREDITS_JS_PATH.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/javascript; charset=utf-8")
                self.send_header("Content-Length", str(len(js_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(js_bytes)
                return

            if route == "/CREDITS.md":
                if not CREDITS_MD_PATH.is_file():
                    self.send_response(404)
                    self.end_headers()
                    return
                md_bytes = CREDITS_MD_PATH.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/markdown; charset=utf-8")
                self.send_header("Content-Length", str(len(md_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(md_bytes)
                return

            if route.startswith("/icons/"):
                icon_name = Path(route).name
                if not icon_name.lower().endswith(".png"):
                    icon_name = f"{icon_name}.png"
                icon_file = None
                for cand_dir in (
                    SWTORSIM_ROOT / "tools" / "web" / "icons",
                    SWTORSIM_ROOT / "data" / "extractor" / "live" / "icons",
                    SWTORSIM_ROOT / "data" / "extractor" / "pts" / "icons",
                ):
                    cand_path = cand_dir / icon_name
                    if cand_path.is_file():
                        icon_file = cand_path
                        break
                    lower_path = cand_dir / icon_name.lower()
                    if lower_path.is_file():
                        icon_file = lower_path
                        break
                if icon_file is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                png_bytes = icon_file.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(png_bytes)))
                self.send_header("Cache-Control", "public, max-age=86400")
                self.end_headers()
                self.wfile.write(png_bytes)
                return

            if route == "/api/catalog":
                qs = parse_qs(parsed.query)
                env = (qs.get("env") or ["live"])[0]
                self._send_json(get_workspace_catalog(env=env))
                return

            if route == "/api/rotation":
                qs = parse_qs(parsed.query)
                rel_path = (qs.get("path") or [""])[0]
                if not rel_path:
                    self._send_json({"error": "Missing 'path' query parameter."}, status=400)
                    return
                target_file = _resolve_workspace_path(rel_path)
                if not target_file.is_file():
                    self._send_json({"error": f"Rotation file not found: {rel_path}"}, status=404)
                    return
                raw_data = load_json_file(str(target_file))
                self._send_json({"path": rel_path, "filename": target_file.name, **loaded_rotation(raw_data)})
                return

            if route == "/api/run_config":
                qs = parse_qs(parsed.query)
                rel_path = (qs.get("path") or [""])[0]
                try:
                    bundle = load_builder_run_config(rel_path)
                except FileNotFoundError as exc:
                    self._send_json({"error": str(exc)}, status=404)
                    return
                self._send_json(bundle)
                return

            self._send_json({"error": f"Not found: {route}"}, status=404)
        except Exception as exc:
            self._send_json({"error": str(exc)}, status=500)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        route = parsed.path

        try:
            payload = self._read_json_body()

            if route == "/api/loadout":
                spec_path = payload.get("spec_path")
                choices = payload.get("choices") or {}
                tactical_fqn = payload.get("tactical_fqn") or ""
                legendary_fqns = payload.get("legendary_fqns") or []
                relic_fqns = payload.get("relic_fqns") or []
                env = payload.get("env") or "live"
                if not spec_path:
                    self._send_json({"error": "spec_path is required."}, status=400)
                    return
                result = discover_loadout_catalog(
                    spec_path=spec_path,
                    choices=choices,
                    tactical_fqn=tactical_fqn,
                    legendary_fqns=legendary_fqns,
                    relic_fqns=relic_fqns,
                    env=env,
                )
                self._send_json(result)
                return

            if route == "/api/rotation/parse":
                self._send_json(loaded_rotation(payload.get("content")))
                return

            if route == "/api/rotation/save":
                class_folder = str(payload.get("class_folder") or "assassin").strip().lower()
                spec_folder = str(payload.get("spec_folder") or "hatred").strip().lower()
                filename = str(payload.get("filename") or "StandardRotation.json").strip()
                steps = payload.get("steps")
                if not isinstance(steps, list):
                    self._send_json({"error": "steps must be a list."}, status=400)
                    return
                if not filename.endswith(".json"):
                    filename += ".json"
                # Sanitize filename
                filename = Path(filename).name
                # Saves always go to the custom folder, so a pre-set rotation is never overwritten.
                rotation_dir = SWTORSIM_ROOT / custom_rotation_rel_dir(class_folder, spec_folder)
                rotation_dir.mkdir(parents=True, exist_ok=True)
                full_path = rotation_dir / filename

                file_data = build_rotation_file_data(
                    steps, payload.get("pre_combat"), payload.get("pull_conditions"), payload.get("pull_max_wait"),
                    weave=payload.get("weave"), default_lead_time=payload.get("default_lead_time"),
                    blocks=payload.get("blocks"),
                )
                # The page asks for the check only when the rotation was imported; saving your own file replaces it.
                full_path, question = place_file(full_path, file_data, payload.get("on_conflict") or "replace")
                if question:
                    self._send_json(question, status=409)
                    return
                formatted = json.dumps(file_data, indent=4, ensure_ascii=False)
                full_path.write_text(formatted + "\n", encoding="utf-8")

                rel_saved = full_path.relative_to(SWTORSIM_ROOT).as_posix()
                print(f"[OK] Saved custom rotation to {rel_saved}")
                self._send_json({"ok": True, "path": rel_saved, "filename": full_path.name})
                return

            if route == "/api/rotation/mirror":
                result = mirror_and_save_rotation(payload)
                self._send_json(result)
                return

            if route == "/api/preview":
                result = run_dry_run_preview(payload)
                self._send_json(result)
                return

            self._send_json({"error": f"Unknown endpoint: {route}"}, status=404)
        except Exception as exc:
            self._send_json({"error": str(exc)}, status=500)


def mirror_and_save_rotation(payload: dict[str, Any], root: Path = SWTORSIM_ROOT) -> dict[str, Any]:
    """Mirrors the builder's current rotation to its cross-faction counterpart and saves it under custom/."""
    from src.swtorsim.mirror import (
        build_mirror_spec_path,
        load_mirror_index,
        mirror_filename,
        mirror_rotation_data,
        mirror_run_config_data,
    )

    spec_path = str(payload.get("spec_path") or "").strip()
    if not spec_path:
        raise ValueError("spec_path is required to mirror a rotation.")

    env = str(payload.get("env") or payload.get("environment") or "live").strip().lower()
    src_spec_resolved = resolve_env_extractor_path(spec_path, env)
    tgt_spec_path, _target_faction = build_mirror_spec_path(src_spec_resolved, env=env)
    src_spec_data = load_json_file(str(root / src_spec_resolved))
    tgt_spec_data = load_json_file(str(root / tgt_spec_path))
    src_cls_name = str(src_spec_data.get("tab_name") or "")
    src_spec_name = str(src_spec_data.get("package_name") or "")
    tgt_cls_name = str(tgt_spec_data.get("tab_name") or "")
    tgt_spec_name = str(tgt_spec_data.get("package_name") or "")

    raw_filename = str(payload.get("filename") or "CustomRotation.json").strip()
    if not raw_filename.endswith(".json"):
        raw_filename += ".json"
    raw_filename = Path(raw_filename).name
    suggested_filename = mirror_filename(
        raw_filename,
        source_class=src_cls_name,
        source_spec=src_spec_name,
        target_class=tgt_cls_name,
        target_spec=tgt_spec_name,
        default_stem=f"{tgt_spec_name.replace(' ', '_')}_Rotation" if tgt_spec_name else "",
    )

    if payload.get("suggest_only"):
        return {
            "ok": True,
            "suggested_filename": suggested_filename,
            "target_class": tgt_cls_name,
            "target_spec": tgt_spec_name,
        }

    steps = payload.get("steps")
    if not isinstance(steps, list):
        raise ValueError("steps must be a list.")

    # Use explicit target_filename if chosen by user; otherwise use mirrored default filename.
    chosen_name = str(payload.get("target_filename") or suggested_filename).strip()
    if not chosen_name.endswith(".json"):
        chosen_name += ".json"
    filename = Path(chosen_name).name

    src_class_folder = str(payload.get("class_folder") or "").strip().lower()
    src_spec_folder = str(payload.get("spec_folder") or "").strip().lower()
    source_label = (
        f"{custom_rotation_rel_dir(src_class_folder, src_spec_folder)}/{raw_filename}"
        if src_class_folder and src_spec_folder
        else raw_filename
    )

    synthetic_cfg = {
        "spec_path": spec_path,
        "environment": env,
        "choices": payload.get("choices") or {},
        "tactical_fqn": str(payload.get("tactical_fqn") or ""),
        "legendary_fqns": list(payload.get("legendary_fqns") or []),
        "relic_fqns": list(payload.get("relic_fqns") or []),
    }
    mirror_index = load_mirror_index(env=env, root=root)
    cfg_result, ctx = mirror_run_config_data(synthetic_cfg, mirror_index, root=root)

    file_data = build_rotation_file_data(
        steps,
        payload.get("pre_combat"),
        payload.get("pull_conditions"),
        payload.get("pull_max_wait"),
        weave=payload.get("weave"),
        default_lead_time=payload.get("default_lead_time"),
        blocks=payload.get("blocks"),
    )
    rot_result = mirror_rotation_data(
        file_data,
        ctx["maps"],
        mirror_index,
        target_faction=ctx["target_faction"],
        source_label=source_label,
    )

    tgt_cls = ctx["target_class_folder"]
    tgt_spec = ctx["target_spec_folder"]
    rotation_dir = root / custom_rotation_rel_dir(tgt_cls, tgt_spec)
    rotation_dir.mkdir(parents=True, exist_ok=True)
    full_path = rotation_dir / filename

    formatted = json.dumps(rot_result.data, indent=4, ensure_ascii=False)
    full_path.write_text(formatted + "\n", encoding="utf-8")

    rel_saved = full_path.relative_to(root).as_posix()
    warnings = list(dict.fromkeys([*cfg_result.warnings, *rot_result.warnings]))
    print(f"[OK] Saved mirrored custom rotation to {rel_saved}")
    return {
        "ok": True,
        "path": rel_saved,
        "filename": filename,
        "target_class": cfg_result.data.get("class", tgt_cls),
        "target_spec": cfg_result.data.get("spec", tgt_spec),
        "mirrored_choices": cfg_result.data.get("choices") or {},
        "warnings": warnings,
    }


def launch_web_builder(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    """Starts the local Rotation Builder web server."""
    os.chdir(SWTORSIM_ROOT)
    server = None
    actual_port = port
    for candidate_port in range(port, port + 20):
        try:
            server = ThreadingHTTPServer((host, candidate_port), RotationBuilderRequestHandler)
            actual_port = candidate_port
            break
        except OSError:
            continue

    if server is None:
        raise RuntimeError(f"[FAIL] Could not bind local HTTP server on ports {port}-{port + 19}.")

    url = f"http://{host}:{actual_port}"
    print("=========================================")
    print("   SWTOR SIM - WEB ROTATION BUILDER      ")
    print("=========================================")
    print(f"[OK] Server running at: {url}")
    print("[OK] Press Ctrl+C in the terminal to stop the server.")

    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[OK] Shutting down Rotation Builder server.")
    finally:
        server.server_close()


def rotation_folder_defaults(spec_path: str) -> tuple[str, str]:
    """Class and spec folder names from a discipline path, not its display names."""
    path = Path(spec_path)
    return path.parent.name, path.stem


def main():
    parser = argparse.ArgumentParser(description="SwtorSim Rotation Builder web UI")
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Port for the local Web UI server (default: 8765).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Start the Web UI server without automatically opening a browser tab.",
    )
    args = parser.parse_args()
    launch_web_builder(port=args.port, open_browser=not args.no_browser)


if __name__ == "__main__":
    main()
