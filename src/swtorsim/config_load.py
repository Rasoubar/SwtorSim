"""Configuration loaders for character stats, rotations, skill-tree loadouts, and target dummy debuffs."""

import json
import os
from pathlib import Path
from typing import Any, Dict, List, NamedTuple
from src.swtorsim.abilities import AbilityBlueprint
from src.swtorsim.data_access import confine_to_data
from src.swtorsim.effects import ActiveEffect as ParsedEffect
from src.swtorsim.run_config import (
    TRAINING_DUMMY_ARMOR_DEBUFF_LABEL,
    TRAINING_DUMMY_DEBUFF_IDS,
    RunConfig,
    get_training_dummy_armor_debuff_path,
    apply_weapon_ranges,
    resolve_skill_tree_fqns,
    resolve_training_dummy_debuffs,
    validate_run_config,
)


def fqn_to_relative_path(fqn: str) -> Path:
    """Converts dot-notation FQN to a relative filesystem path."""
    path = Path(*fqn.strip().split(".")).with_suffix(".json")
    confine_to_data(Path("data", path))  # an id can hide a whole path of its own ("C:/...")
    return path


class SimulationInputs(NamedTuple):
    """Objects already expected by Tester."""

    rotation_config: Any
    stats_config: dict
    loadout_blueprints: Dict[str, AbilityBlueprint]
    debuff_module: Dict[str, Any]


def load_from_run_config(config: RunConfig) -> SimulationInputs:
    """Resolves a run config into rotation, stats, blueprints, and debuffs."""
    validate_run_config(config)
    env = getattr(config, "environment", "live")
    from src.swtorsim.settings import get_extractor_data_dir, set_data_environment
    set_data_environment(env)
    parsed_dir = str(get_extractor_data_dir(env) / "parsed")
    loadout_blueprints = load_complete_loadout(
        selected_fqns_from_config(config), parsed_dir=parsed_dir
    )
    debuff_module: dict[str, Any] = {}
    enabled_dummy_debuffs = resolve_training_dummy_debuffs(config)
    if enabled_dummy_debuffs:
        debuff_path = get_training_dummy_armor_debuff_path(env)
        debuff_module.update(
            load_training_dummy_armor_debuffs(
                debuff_path=debuff_path,
                enabled_debuffs=enabled_dummy_debuffs,
            )
        )
    debuff_module.update(load_target_state_effects(config.target_states))
    stats_config = load_character_stats_from_json(
        config.class_name, config.stats_path, config.level
    )
    apply_stats_override(stats_config["stats"], getattr(config, "stats_override", None) or {})
    apply_weapon_ranges(stats_config["stats"], config)
    return SimulationInputs(
        rotation_config=load_rotation_from_json(config.rotation_path),
        stats_config=stats_config,
        loadout_blueprints=loadout_blueprints,
        debuff_module=debuff_module,
    )


_DUMMY_DEBUFF_ROUTING = (
    (
        "sundered",
        "Sundered (Physical)",
        {"STAT_rtg_armor"},
        frozenset(("tag.abl.debuff.armor_reduced_stacks_by_tag", "tag.abl.debuff.armor_reduced", "tag.abl.dispel_type.physical")),
    ),
    (
        "beat_down",
        "Beat Down (Physical)",
        {"stat_cbt_damage_taken_scale_channel_melee_modifier_percentage"},
        frozenset(("tag.abl.debuff.melee_vulnerability", "tag.abl.dispel_type.physical")),
    ),
    (
        "marked",
        "Marked (Physical)",
        {"stat_cbt_damage_taken_scale_channel_ranged_modifier_percentage"},
        frozenset(("tag.abl.debuff.ranged_vulnerability", "tag.abl.dispel_type.physical")),
    ),
    (
        "vulnerable",
        "Vulnerable (Force)",
        {"stat_cbt_damage_taken_scale_channel_force_modifier_percentage"},
        frozenset(("tag.abl.debuff.force_vulnerability", "tag.abl.dispel_type.force")),
    ),
    (
        "susceptible",
        "Susceptible (Tech)",
        {"stat_cbt_damage_taken_scale_channel_tech_modifier_percentage"},
        frozenset(("tag.abl.debuff.tech_vulnerability", "tag.abl.dispel_type.tech")),
    ),
    (
        "assailable",
        "Assailable (Mental)",
        {
            "stat_cbt_damage_taken_scale_type_elemental_modifier_percentage",
            "stat_cbt_damage_taken_scale_type_internal_modifier_percentage",
        },
        frozenset(("tag.abl.debuff.elemental_and_internal_vulnerability", "tag.abl.dispel_type.mental")),
    ),
    (
        "overwhelmed",
        "Overwhelmed (Mental)",
        {"46", "STAT_cbt_damage_received_modifier_percentage"},
        frozenset(("tag.abl.debuff.aoe_vulnerability", "tag.abl.dispel_type.mental")),
    ),
)


def load_training_dummy_armor_debuff(debuff_path: str | None = None) -> ParsedEffect:
    """Loads the operation dummy armor debuff as a permanent target effect."""
    target_path = debuff_path or get_training_dummy_armor_debuff_path()
    data = load_json_file(target_path)
    fqn = data.get("fqn") or ""
    parsed = None
    for node in data.get("effects") or []:
        effect = ParsedEffect.from_effect_node(
            fqn, TRAINING_DUMMY_ARMOR_DEBUFF_LABEL, node
        )
        if effect.modifiers:
            parsed = effect
            break
    if parsed is None:
        raise ValueError(
            f"'{target_path}' has no stat modifiers to apply."
        )
    parsed.name = TRAINING_DUMMY_ARMOR_DEBUFF_LABEL
    return parsed


def load_training_dummy_armor_debuffs(
    debuff_path: str | None = None,
    enabled_debuffs: list[str] | tuple[str, ...] | set[str] | None = None,
) -> Dict[str, ParsedEffect]:
    """Decomposes the operation dummy armor debuff into the canonical permanent raid debuffs.

    When ``enabled_debuffs`` is None, all 7 raid debuffs are returned. Otherwise only the
    debuffs whose canonical IDs (from ``TRAINING_DUMMY_DEBUFF_IDS``) are listed are returned.
    """
    selected_set: set[str] | None = None
    if enabled_debuffs is not None:
        selected_set = set()
        for raw_id in enabled_debuffs:
            debuff_id = str(raw_id)
            if debuff_id not in TRAINING_DUMMY_DEBUFF_IDS:
                raise ValueError(
                    f"Unknown training dummy debuff '{debuff_id}' "
                    f"(known: {', '.join(TRAINING_DUMMY_DEBUFF_IDS)})."
                )
            selected_set.add(debuff_id)
        if not selected_set:
            return {}

    base_effect = load_training_dummy_armor_debuff(debuff_path=debuff_path)
    debuffs: Dict[str, ParsedEffect] = {}
    for debuff_id, debuff_name, stat_keys, tags in _DUMMY_DEBUFF_ROUTING:
        if selected_set is not None and debuff_id not in selected_set:
            continue
        matched_mods = [m for m in base_effect.modifiers if str(m.stat) in stat_keys]
        if not matched_mods:
            continue
        debuffs[debuff_name] = ParsedEffect(
            fqn=base_effect.fqn,
            name=debuff_name,
            number=base_effect.number,
            tags=tags,
            expires_at=None,
            duration=0.0,
            tick_interval=None,
            stacks=1,
            max_stacks=1,
            initial_stacks=1,
            scales_with_stacks=False,
            modifiers=matched_mods,
            branches=[],
            is_passive=True,
        )
    return debuffs


class RaidAllySource:
    """Stand-in applier of the target-state placeholders: another raid member, never the player, so a
    `from_actor: caster` condition (the player's own DoT, bleed, ...) does not see them."""

    name = "Raid Ally"


def load_target_state_effects(state_ids) -> Dict[str, ParsedEffect]:
    """Permanent tag-only dummy effects for the run config's `target_states` (TARGET_STATES ids).

    Each carries only its state tag: no stat changes, no ticks, no damage. It stands in for the same state kept up
    by other raid members, so conditions on any applier (e.g. Rail Shot's `has_effect` on
    `tag.abl.debuff.damage_over_time` with `from_actor: actor_1`) pass all fight."""
    from src.swtorsim.run_config import TARGET_STATE_FQN_PREFIX, TARGET_STATES

    by_id = {s["id"]: s for s in TARGET_STATES}
    source = RaidAllySource()
    effects: Dict[str, ParsedEffect] = {}
    for state_id in state_ids or ():
        state = by_id.get(state_id)
        if state is None:
            raise ValueError(f"Unknown target state '{state_id}' (known: {', '.join(by_id)}).")
        name = f"{state['label']} (raid)"
        effects[name] = ParsedEffect(
            fqn=TARGET_STATE_FQN_PREFIX + state_id,
            name=name,
            number=0,
            tags=frozenset((state["tag"],)),
            expires_at=None,
            duration=0.0,
            tick_interval=None,
            modifiers=[],
            branches=[],
            is_passive=True,
            caster_ref=source,
        )
    return effects


def selected_fqns_from_config(config: RunConfig) -> List[str]:
    """Baseline discipline abilities, the chosen skill-tree slots, then gear and relic FQNs."""
    spec_data = load_json_file(config.spec_path)
    baseline = spec_data.get("active_abilities", [])
    if not isinstance(baseline, list):
        raise ValueError(f"Discipline file '{config.spec_path}' active_abilities must be a list.")

    choices = getattr(config, "choices", None) or {}
    tree_fqns = resolve_skill_tree_fqns(spec_data.get("skill_tree", {}), choices)
    return [
        *baseline,
        *tree_fqns,
        config.tactical_fqn,
        *config.legendary_fqns,
        *config.relic_fqns,
    ]


_PROGRAMMATIC_ABILITY_HOOK = "6855115466292073041"


def _referenced_ability_fqns(node: Any) -> List[str]:
    """Ability FQNs a parsed ability triggers by name: execute_ability targets and programmatic-hook (custom) targets."""
    found: List[str] = []
    if isinstance(node, dict):
        action_type = node.get("action_type")
        ints = node.get("ints") if isinstance(node.get("ints"), dict) else {}
        spec = None
        if action_type == "execute_ability":
            spec = ints.get("ability_spec") or node.get("ability_spec")
        elif action_type == "custom" and str(ints.get("param1", "")) == _PROGRAMMATIC_ABILITY_HOOK:
            spec = ints.get("param2")
        if isinstance(spec, str) and spec.startswith("abl."):
            found.append(spec)
        for value in node.values():
            found.extend(_referenced_ability_fqns(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(_referenced_ability_fqns(item))
    return found


def called_ability_fqns(blueprints: Dict[str, AbilityBlueprint]) -> set[str]:
    """FQNs that a blueprint in ``blueprints`` triggers by name (same scan as ``_referenced_ability_fqns``).

    Such an ability runs its entry effects when it is called, so ``setup.py :: prepare_simulation`` does not run a
    called passive's entry effects at load (e.g. Explosive Ventilation's High Velocity Supercharged Gas).
    """
    called: set[str] = set()
    for bp in (blueprints or {}).values():
        for eff in (getattr(bp, "effects", None) or {}).values():
            for branch in getattr(eff, "branches", None) or ():
                called.update(_referenced_ability_fqns(getattr(branch, "actions", None) or []))
    return called


# Engine-made abilities: not in the game data, added to a loadout by the engine. Each is written in the same shape as
# a parsed ability file and runs through the normal ability path.
#
# Leave Cover [choice]: the game has no leave-cover ability. In the combat log, leaving cover is an
# ``Event: LeaveCover`` with no AbilityActivate (the player moves or presses a key), and nothing in the data removes the
# caster's own Crouch / Cover effect. This ability removes those effects (tag.abl.buff.cover) through ``dispel``, so
# their own on_pre_remove branches run the data's ``leave_cover`` action and cover dispels. It is off the GCD, has no
# cooldown, needs ``is_in_cover``, and does not fire the ability-cast events (no game ability is used).
LEAVE_COVER_FQN = "swtorsim.state.leave_cover"
_COVER_ABILITY_FQNS = frozenset({"abl.state.take_cover", "abl.state.take_portable_cover"})


def leave_cover_doc() -> dict:
    """Parsed-ability-shaped definition of the engine-made Leave Cover ability."""
    return {
        "fqn": LEAVE_COVER_FQN,
        "name": "Leave Cover",
        "icon": "takecover.png",
        "type": "active",
        "cooldown": 0.0,
        "energy_cost": None,
        "triggers_gcd": False,
        "base_gcd": 0.0,
        "activation": {"type": "instant", "duration": 0.0},
        "target_rule": "self",
        "tags": [],
        "fires_cast_events": False,
        "conditions": {
            "list": [{"id": "leave_cover_in_cover", "type": "is_in_cover", "negated": False, "actor": "caster"}],
            "logic": {"condition": "leave_cover_in_cover"},
        },
        "effects": [
            {
                "number": 1,
                "entry": True,
                "is_hidden": True,
                "slot_type": "conSlotEffectOther",
                "name": "Leave Cover",
                "branches": [
                    {
                        "index": 2,
                        "actions": [
                            {
                                "action_type": "dispel",
                                "tags": ["tag.abl.buff.cover"],
                                "floats": {"amount_max": 0.0, "amount_min": 0.0},
                                "ints": {"ability_spec": 0},
                            }
                        ],
                        "triggers": [{"trigger": "on_apply"}],
                    }
                ],
            }
        ],
    }


def engine_made_ability_docs(loadout_fqns) -> Dict[str, dict]:
    """Engine-made ability definitions (FQN -> parsed-ability dict) that a loadout with these FQNs gets."""
    fqns = set(loadout_fqns)
    docs: Dict[str, dict] = {}
    if fqns & _COVER_ABILITY_FQNS:
        docs[LEAVE_COVER_FQN] = leave_cover_doc()
    return docs


def load_complete_loadout(
    selected_fqns: List[str],
    parsed_dir: str | None = None,
) -> Dict[str, AbilityBlueprint]:
    """Resolves ability, talent, gear, and relic FQNs into a unified blueprint dictionary.

    Abilities that another loaded ability triggers by name (execute_ability, programmatic custom hook, e.g. Shoulder
    Cannon's missile sub-ability) are loaded too, transitively, so those triggers find their target at runtime.
    Those dependency-only blueprints come first in the result: ``Player.build_ability_db`` indexes abilities by display
    name with last-wins, and a sub-ability may share the name of the ability that triggers it ("Shoulder Cannon"), so
    the selected ability must be indexed after it.
    """
    if parsed_dir is None:
        from src.swtorsim.settings import get_extractor_data_dir
        base_parsed_path = (get_extractor_data_dir() / "parsed").resolve()
    else:
        base_parsed_path = Path(parsed_dir).resolve()
    blueprints: Dict[str, AbilityBlueprint] = {}

    queue = list(selected_fqns)
    selected = {f for f in selected_fqns if isinstance(f, str)}
    seen: set[str] = set()
    while queue:
        fqn = queue.pop(0)
        if not fqn or not isinstance(fqn, str) or not fqn.strip() or fqn in seen:
            continue
        seen.add(fqn)
        rel_path = fqn_to_relative_path(fqn)
        full_path = base_parsed_path / rel_path

        if not full_path.is_file():
            print(f"[WARN] Blueprint file not found for FQN '{fqn}': {full_path}")
            continue

        blueprint = AbilityBlueprint.from_file(full_path)
        blueprints[blueprint.fqn] = blueprint
        queue.extend(_referenced_ability_fqns(load_json_file(str(full_path))))

    ordered = {k: v for k, v in blueprints.items() if k not in selected}
    ordered.update({k: v for k, v in blueprints.items() if k in selected})
    for fqn, doc in engine_made_ability_docs(blueprints).items():
        ordered.setdefault(fqn, AbilityBlueprint.from_dict(doc))
    print(f"[OK] Loaded {len(ordered)} total blueprints into unified loadout database.")
    return ordered


# -----------------------------------------------------------------------------
# JSON Helpers & Config Loaders
# -----------------------------------------------------------------------------

def load_json_file(filepath: str) -> Any:
    """Helper to open, load, and validate JSON files safely."""
    if not filepath or not str(filepath).strip():
        raise FileNotFoundError("Configuration file path is empty.")
    confine_to_data(filepath)
    if os.path.isdir(filepath):
        raise FileNotFoundError(f"Configuration file path is a directory: {filepath}")
    if not os.path.exists(filepath):
        p = Path(filepath)
        if not p.is_absolute():
            project_root = Path(__file__).resolve().parent.parent.parent
            candidate = project_root / p
            if candidate.is_file():
                filepath = str(candidate)

    if not os.path.exists(filepath):
        p = Path(filepath)
        if not p.is_absolute():
            parts = p.parts
            project_root = Path(__file__).resolve().parent.parent.parent
            for base_dir in (project_root, Path(".")):
                curr = base_dir
                matched = True
                for part in parts:
                    found = False
                    try:
                        for child in curr.iterdir():
                            if child.name.lower() == part.lower():
                                curr = child
                                found = True
                                break
                    except Exception:
                        pass
                    if not found:
                        matched = False
                        break
                if matched and curr.is_file():
                    filepath = str(curr)
                    break

        if not os.path.exists(filepath):
            raise FileNotFoundError(f"Configuration file not found at: {filepath}")

    with open(filepath, "r", encoding="utf-8") as f:
        raw_data = json.load(f)

    if isinstance(raw_data, str):
        raw_data = json.loads(raw_data)

    return raw_data


FORCE_TECH_POWER_KEY = "Force-Tech Power"
_WEAPON_STAT_KEYS = ("Main_hand_min", "Main_hand_max", "Off_hand_min", "Off_hand_max")


def apply_stats_override(stats: dict, override: dict) -> dict:
    """Writes the run config's ``stats_override`` onto the build. Weapon ranges stay put."""
    if not isinstance(stats, dict) or not isinstance(override, dict) or not override:
        return stats
    for key, value in override.items():
        if key in _WEAPON_STAT_KEYS:
            continue
        stats[key] = value
    return expand_force_tech_power(stats)


def expand_force_tech_power(stats: dict) -> dict:
    """Copy the shared build key onto Force Power and Tech Power.

    One attack reads only one of those stats: force hits use Force Power,
    tech hits use Tech Power. The same number on both does not add twice.
    """
    if not isinstance(stats, dict) or FORCE_TECH_POWER_KEY not in stats:
        return stats
    value = stats.pop(FORCE_TECH_POWER_KEY)
    stats["Force Power"] = value
    stats["Tech Power"] = value
    return stats


def load_character_stats_from_json(class_name: str, filepath: str, level: int) -> dict:
    """Loads character stat profile JSON and formats it for the player."""
    stats_data = load_json_file(filepath)
    if isinstance(stats_data, dict):
        expand_force_tech_power(stats_data)
    return {
        "class_name": class_name,
        "level": level,
        "stats": stats_data
    }


def load_rotation_from_json(filepath: str) -> Any:
    """Loads rotation step sequences directly from a JSON file."""
    return load_json_file(filepath)