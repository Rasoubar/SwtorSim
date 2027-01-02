"""RunConfig schema, validation, skill-tree FQN resolution, and environment-aware path helpers."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.swtorsim.data_access import confine_to_data
from src.swtorsim.settings import (
    get_extractor_data_dir,
    get_data_environment,
    set_data_environment,
    set_stem_matching,
    set_projectile_flight_time,
    set_frame_timing,
    set_channel_early_end,
    set_unlock_delay,
    set_default_combat_distance,
    set_default_discipline,
    set_in_flashpoint_operation,
)

# Max health of the player when a run config names none [choice]: geared raiders in level 85 logs have about 640,000 to
# 790,000, whatever their role.
TYPICAL_PLAYER_MAX_HEALTH = 700_000

DISCIPLINES_DIR = "data/extractor/live/disciplines"
BUILDS_DIR = "data/builds"
ROTATIONS_DIR = "data/rotations"
# User-saved rotations live here (data/rotations/custom/<class>/<spec>/); everything else under
# ROTATIONS_DIR is a pre-set. Saves and imports only ever write here, so pre-sets are never overwritten.
CUSTOM_ROTATIONS_DIR = f"{ROTATIONS_DIR}/custom"
GEAR_PATH = "data/extractor/live/gear_abilities_talents.json"
RELICS_PATH = "data/extractor/live/relics.json"
TRAINING_DUMMY_ARMOR_DEBUFF_LABEL = "Training Dummy Armor Debuff"

# Canonical raid debuffs decomposed from the Operation Training Dummy Armor Debuff blueprint
# (config_load.py :: load_training_dummy_armor_debuffs). Users can enable any subset via
# RunConfig.training_dummy_debuffs; None falls back to all 7 when training_dummy_armor_debuff is True.
TRAINING_DUMMY_DEBUFFS: tuple[dict[str, str], ...] = (
    {"id": "sundered", "label": "Sundered", "effect_name": "Sundered (Physical)", "description": "-20% Armor"},
    {"id": "beat_down", "label": "Beat Down", "effect_name": "Beat Down (Physical)", "description": "+5% Melee damage taken"},
    {"id": "marked", "label": "Marked", "effect_name": "Marked (Physical)", "description": "+5% Ranged damage taken"},
    {"id": "vulnerable", "label": "Vulnerable", "effect_name": "Vulnerable (Force)", "description": "+5% Force damage taken"},
    {"id": "susceptible", "label": "Susceptible", "effect_name": "Susceptible (Tech)", "description": "+5% Tech damage taken"},
    {"id": "assailable", "label": "Assailable", "effect_name": "Assailable (Mental)", "description": "+7% Internal & Elemental damage taken"},
    {"id": "overwhelmed", "label": "Overwhelmed", "effect_name": "Overwhelmed (Mental)", "description": "+10% AoE damage taken"},
)
TRAINING_DUMMY_DEBUFF_IDS = tuple(d["id"] for d in TRAINING_DUMMY_DEBUFFS)


def resolve_training_dummy_debuffs(config: "RunConfig") -> list[str]:
    """Returns the ordered, deduplicated list of enabled dummy raid debuff IDs for a RunConfig."""
    if not getattr(config, "training_dummy_armor_debuff", True):
        return []
    selected = getattr(config, "training_dummy_debuffs", None)
    if selected is None:
        return list(TRAINING_DUMMY_DEBUFF_IDS)
    seen: set[str] = set()
    ordered: list[str] = []
    for debuff_id in selected:
        if debuff_id not in seen:
            seen.add(debuff_id)
            ordered.append(debuff_id)
    return ordered

# Run config `target_states`: states other raid members keep on the target, put on the dummy for the whole fight as
# tag-only placeholders (config_load.py :: load_target_state_effects). Stun is left out: the dummy is immune to it.
TARGET_STATES: tuple[dict[str, str], ...] = (
    {"id": "damage_over_time", "label": "Damage over time", "tag": "tag.abl.debuff.damage_over_time"},
    {"id": "bleed", "label": "Bleeding", "tag": "tag.abl.debuff.bleed"},
    {"id": "burn", "label": "Burning", "tag": "tag.abl.debuff.burn"},
    {"id": "accuracy_reduced", "label": "Accuracy reduced", "tag": "tag.abl.debuff.accuracy_reduced"},
)
TARGET_STATE_IDS = tuple(s["id"] for s in TARGET_STATES)
TARGET_STATE_FQN_PREFIX = "run_config.target_state."


def is_target_state_effect(effect) -> bool:
    """True for a run config target-state placeholder (config_load.py :: load_target_state_effects)."""
    return str(getattr(effect, "fqn", "") or "").startswith(TARGET_STATE_FQN_PREFIX)


def infer_run_config_environment(raw: dict[str, Any]) -> str:
    """The data set a run config belongs to.

    An ``environment`` / ``env`` field wins. Otherwise a discipline path under
    ``data/extractor/pts/`` is PTS, and every other path is live. Shipped configs
    omit the field and point ``spec_path`` at PTS, so this is what the CLI uses
    when neither ``--pts`` nor ``--live`` is passed.
    """
    if not isinstance(raw, dict):
        return "live"
    for key in ("environment", "env"):
        explicit = raw.get(key)
        if isinstance(explicit, str) and explicit.strip():
            return "pts" if explicit.strip().lower() == "pts" else "live"
    spec_path = str(raw.get("spec_path") or "").replace("\\", "/").lower()
    if "/extractor/pts/" in spec_path:
        return "pts"
    return "live"


def resolve_env_extractor_path(path_str: str, env: str | None = None) -> str:
    """Normalizes an extractor path to the specified or active environment ('live' or 'pts')."""
    if not path_str:
        return path_str
    target_env = "pts" if (env or get_data_environment()).lower().strip() == "pts" else "live"
    other_env = "live" if target_env == "pts" else "pts"
    norm = path_str.replace("\\", "/")
    if "data/extractor/disciplines/" in norm:
        norm = norm.replace("data/extractor/disciplines/", f"data/extractor/{target_env}/disciplines/", 1)
    elif f"data/extractor/{other_env}/" in norm:
        norm = norm.replace(f"data/extractor/{other_env}/", f"data/extractor/{target_env}/", 1)
    return norm


def custom_rel_dir(base: str, class_folder: str = "", spec_folder: str = "") -> str:
    """``base``[/<class>/<spec>]: the folder of a user-saved file, always inside ``base``."""
    names = [Path(str(folder or "").strip().lower()).name for folder in (class_folder, spec_folder)]
    if "" in names or ".." in names:
        return base
    return "/".join([base, *names])


def custom_rotation_rel_dir(class_folder: str = "", spec_folder: str = "") -> str:
    """Workspace-relative folder for a user-saved rotation: data/rotations/custom[/<class>/<spec>]."""
    return custom_rel_dir(CUSTOM_ROTATIONS_DIR, class_folder, spec_folder)


def rotation_catalog_location(rel_parts: tuple[str, ...]) -> tuple[str, str, bool]:
    """(class, spec, is_custom) of a rotation file from its path parts relative to ROTATIONS_DIR.

    Pre-sets are <class>/<spec>/<file>; custom files are custom/<class>/<spec>/<file>.
    """
    parts = tuple(rel_parts)
    is_custom = len(parts) >= 2 and parts[0].lower() == "custom"
    if is_custom:
        parts = parts[1:]
    cls = parts[0].lower() if len(parts) >= 2 else ""
    sp = parts[1].lower() if len(parts) >= 3 else ""
    return cls, sp, is_custom


def get_disciplines_dir(env: str | None = None) -> str:
    """Returns the disciplines directory path for the active or specified environment."""
    return str(get_extractor_data_dir(env) / "disciplines")


def get_gear_path(env: str | None = None) -> str:
    """Returns the gear abilities/talents catalog path for the active or specified environment."""
    return str(get_extractor_data_dir(env) / "gear_abilities_talents.json")


def get_relics_path(env: str | None = None) -> str:
    """Returns the relics catalog path for the active or specified environment."""
    return str(get_extractor_data_dir(env) / "relics.json")


def get_training_dummy_armor_debuff_path(env: str | None = None) -> str:
    """Returns the parsed training dummy armor/raid debuff blueprint path for the environment."""
    return str(
        get_extractor_data_dir(env)
        / "parsed"
        / "abl"
        / "npc"
        / "ability"
        / "utility"
        / "training_dummy_armor_debuff.json"
    )

TACTICAL_PREFIX = "abl.itm.tactical."
LEGENDARY_PREFIX = "abl.itm.legendary."
RELIC_PREFIX = "abl.itm.relic."

CLASS_FQN_KEYWORDS = {
    "assassin": ["sin_shad", "inq_con"],
    "shadow": ["sin_shad", "inq_con"],
    "sorcerer": ["sorc_sage", "inq_con"],
    "sage": ["sorc_sage", "inq_con"],
    "juggernaut": ["jug_guar", "jug_gua", "war_kni"],
    "guardian": ["jug_guar", "jug_gua", "war_kni"],
    "marauder": ["mar_sen", "war_kni"],
    "sentinel": ["mar_sen", "war_kni"],
    "operative": ["op_sco", "ope_sco", "age_smu"],
    "scoundrel": ["op_sco", "ope_sco", "age_smu"],
    "sniper": ["sni_gun", "age_smu"],
    "gunslinger": ["sni_gun", "age_smu"],
    "mercenary": ["mer_com", "merc_com", "bh_tr", "bou_tro"],
    "commando": ["mer_com", "merc_com", "bh_tr", "bou_tro"],
    "powertech": ["pow_vang", "powertech", "bh_tr", "bou_tro"],
    "specialist": ["pow_vang", "powertech", "bh_tr", "bou_tro"],
    "vanguard": ["pow_vang", "powertech", "bh_tr", "bou_tro"],
}

_REQUIRED_CONFIG_KEYS = (
    "spec_path",
    "stats_path",
    "rotation_path",
    "tactical_fqn",
    "legendary_fqns",
)


@dataclass
class RunConfig:
    """Selections and run settings passed from the CLI or a run config file into the loaders."""

    spec_path: str
    class_name: str
    spec: str
    stats_path: str
    rotation_path: str
    tactical_fqn: str
    legendary_fqns: list[str]
    choices: dict[str, int] = field(default_factory=dict)
    main_hand_min: float = 0.0
    main_hand_max: float = 0.0
    off_hand_min: float = 0.0
    off_hand_max: float = 0.0
    relic_fqns: list[str] = field(default_factory=list)
    mode: str = "TEST"
    iterations: int = 1000
    duration: int = 1000
    dummy_hp: int = 10_000_000
    # Dummy HP at the fight start, in % of `dummy_hp` (max HP is unchanged). 100 = full HP (default);
    # e.g. 30 starts the fight in the sub-30% phase.
    target_start_hp_pct: float = 100.0
    # Stop the fight once the dummy's HP reaches or drops below this % of `dummy_hp`. 0 = fight until death (default);
    # e.g. 30 stops the fight once the target reaches 30% HP (without triggering death/kill procs).
    target_end_hp_pct: float = 0.0
    training_dummy_armor_debuff: bool = True
    # Subset of TRAINING_DUMMY_DEBUFF_IDS to apply when training_dummy_armor_debuff is True.
    # None (default / omitted in legacy configs) applies all 7 raid debuffs.
    training_dummy_debuffs: list[str] | None = None
    # TARGET_STATES ids kept on the dummy all fight, as if other raid members applied them (off by default).
    target_states: list[str] = field(default_factory=list)
    # Caster buffs to seed at fight start: canonical effect id ("<fqn>:<effect_number>") or buff name -> stack count.
    starting_buffs: dict[str, int] = field(default_factory=dict)
    enable_stem_matching: bool = False
    # Channel ticks / ends on the game's 0.1 s server frames, timed effects before presses on the same time (on by default [log]).
    enable_frame_timing: bool = True
    # Another ability may end a channel one frame early, last tick included (on by default [log]).
    enable_channel_early_end: bool = True
    # Wait in seconds before an ability unlocked while the player is free to act can be cast (0 = off) [log].
    unlock_delay: float = 0.2
    in_flashpoint_operation: bool = True
    combat_distance: float = 30.0
    gcd_stall: float = 0.0
    incoming_attack_interval: float = 0.0
    # TEMPORARY stand-in for a defense / shield roll (see TODO.md): % of incoming attacks avoided / shielded.
    incoming_avoid_chance: float = 0.0
    incoming_shield_chance: float = 0.0
    # Only heals that are a share of max health use it; the build files have no Endurance to work it out from.
    player_max_health: int = TYPICAL_PLAYER_MAX_HEALTH
    level: int = 85
    seed: int = 42
    environment: str = "live"
    # Applied on top of the build file. The diminishing-returns sweep starts from this result.
    stats_override: dict[str, float] = field(default_factory=dict)


def normalize_pre_combat(
    precast: str | dict | list | None = None,
    pre_combat: list | None = None,
) -> list[dict]:
    """Normalizes precast ability and pre-combat sequences into a list of step dicts.

    Step kinds: ``{"ability": id}`` (optional ``target``, ``wait_for_cooldown``),
    ``{"swap_tactical": fqn}``, ``{"wait": seconds}``, and
    ``{"wait_until": rules}`` (optional ``max_wait``).

    Raises ValueError for any step it cannot interpret (unknown kind, empty ability, bad wait
    value), so an unsupported step never silently disappears from the sequence.
    """
    steps: list[dict] = []

    def _bad(item: Any, where: str, reason: str) -> ValueError:
        return ValueError(
            f"Pre-combat {where} is invalid ({reason}): {item!r}. Supported steps: "
            '"ability_id" / {"ability": id}, {"swap_tactical": fqn}, {"wait": seconds}, {"wait_until": rules}.'
        )

    def _seconds(item: Any, key: str, where: str) -> float:
        try:
            val = float(item[key])
        except (TypeError, ValueError):
            raise _bad(item, where, f"'{key}' must be a number of seconds") from None
        if val <= 0.0:
            raise _bad(item, where, f"'{key}' must be greater than 0")
        return val

    def _append_item(item: Any, where: str) -> None:
        if isinstance(item, str):
            abl_str = item.strip()
            if not abl_str:
                raise _bad(item, where, "empty ability name")
            if not steps or steps[-1].get("ability") != abl_str:
                steps.append({"ability": abl_str})
        elif isinstance(item, dict):
            if "ability" in item:
                if not isinstance(item["ability"], str) or not item["ability"].strip():
                    raise _bad(item, where, "empty ability name")
                steps.append(dict(item))
            elif "swap_tactical" in item:
                if not isinstance(item["swap_tactical"], str) or not item["swap_tactical"].strip():
                    raise _bad(item, where, "empty tactical FQN")
                step = dict(item)
                step["swap_tactical"] = item["swap_tactical"].strip()
                steps.append(step)
            elif "wait_until" in item:
                if not isinstance(item["wait_until"], dict):
                    raise _bad(item, where, "'wait_until' must be a rules object")
                step = {"wait_until": dict(item["wait_until"])}
                if item.get("max_wait") is not None:
                    step["max_wait"] = _seconds(item, "max_wait", where)
                steps.append(step)
            elif "wait" in item:
                steps.append({"wait": _seconds(item, "wait", where)})
            else:
                raise _bad(item, where, "unknown step kind")
        elif isinstance(item, (list, tuple)):
            for sub_idx, sub in enumerate(item):
                _append_item(sub, f"{where}.{sub_idx + 1}")
        else:
            raise _bad(item, where, f"unsupported type {type(item).__name__}")

    if pre_combat:
        if isinstance(pre_combat, (list, tuple)):
            for idx, entry in enumerate(pre_combat):
                _append_item(entry, f"step {idx + 1}")
        else:
            _append_item(pre_combat, "step 1")

    if precast:
        _append_item(precast, "precast")

    return steps


def parse_hand_range(value: Any, label: str) -> tuple[float, float]:
    """Parses ``{"min", "max"}``. None means that hand deals no weapon damage."""
    if value is None:
        return (0.0, 0.0)
    if not isinstance(value, dict):
        raise ValueError(f"'{label}' must be an object with 'min' and 'max', or null.")
    bounds: list[float] = []
    for bound in ("min", "max"):
        if bound not in value:
            raise ValueError(f"'{label}' is missing '{bound}'.")
        number = value[bound]
        if isinstance(number, bool) or not isinstance(number, (int, float)):
            raise ValueError(f"'{label}.{bound}' must be a number.")
        if number < 0:
            raise ValueError(f"'{label}.{bound}' must be zero or greater.")
        bounds.append(float(number))
    if bounds[0] > bounds[1]:
        raise ValueError(f"'{label}.min' must not be greater than '{label}.max'.")
    return (bounds[0], bounds[1])


def apply_weapon_ranges(stats: dict, config: RunConfig) -> None:
    """Writes the run config's weapon ranges onto the stat keys the sim already reads."""
    if not isinstance(stats, dict):
        raise ValueError("Character stats must be a JSON object.")
    stats["Main_hand_min"] = float(config.main_hand_min)
    stats["Main_hand_max"] = float(config.main_hand_max)
    stats["Off_hand_min"] = float(config.off_hand_min)
    stats["Off_hand_max"] = float(config.off_hand_max)


def load_run_config(path: str, environment: str | None = None) -> RunConfig:
    """Loads a run config JSON, fills class and spec from the discipline file, and validates it."""
    raw = _load_json(path)
    if not isinstance(raw, dict):
        raise ValueError(f"Run config '{path}' must be a JSON object.")

    missing = [key for key in _REQUIRED_CONFIG_KEYS if key not in raw]
    if missing:
        raise ValueError(
            f"Run config '{path}' is missing: {', '.join(missing)}."
        )

    raw_choices = raw.get("choices")
    if not isinstance(raw_choices, dict):
        raise ValueError(f"Run config '{path}' must specify 'choices' as an object of node id to option.")
    parsed_choices = {str(k): int(v) for k, v in raw_choices.items()}
    main_hand_min, main_hand_max = parse_hand_range(raw.get("main_hand"), "main_hand")
    off_hand_min, off_hand_max = parse_hand_range(raw.get("off_hand"), "off_hand")

    if environment is not None and str(environment).strip():
        active_env = "pts" if str(environment).strip().lower() == "pts" else "live"
    else:
        active_env = infer_run_config_environment(raw)
    spec_path = _require_config_str(raw, "spec_path")
    cand_spec = resolve_env_extractor_path(spec_path, active_env)
    if Path(confine_to_data(cand_spec)).exists():
        spec_path = cand_spec
    spec_data = _load_json(spec_path)
    class_name, spec = discipline_names(spec_data, spec_path)

    config = RunConfig(
        spec_path=spec_path,
        class_name=class_name,
        spec=spec,
        stats_path=_require_config_str(raw, "stats_path"),
        rotation_path=_require_config_str(raw, "rotation_path"),
        choices=parsed_choices,
        main_hand_min=main_hand_min,
        main_hand_max=main_hand_max,
        off_hand_min=off_hand_min,
        off_hand_max=off_hand_max,
        tactical_fqn=_require_config_str(raw, "tactical_fqn"),
        legendary_fqns=_require_config_str_list(raw, "legendary_fqns"),
        relic_fqns=_optional_config_str_list(raw, "relic_fqns"),
        mode=_optional_config_str(raw, "mode", "TEST"),
        iterations=_optional_config_int(raw, "iterations", 1000),
        duration=_optional_config_int(raw, "duration", 1000),
        dummy_hp=_optional_config_int(raw, "dummy_hp", 10_000_000),
        target_start_hp_pct=_optional_config_float(raw, "target_start_hp_pct", 100.0),
        target_end_hp_pct=_optional_config_float(raw, "target_end_hp_pct", 0.0),
        training_dummy_armor_debuff=_optional_config_bool(
            raw, "training_dummy_armor_debuff", True
        ),
        training_dummy_debuffs=_optional_config_nullable_str_list(
            raw, "training_dummy_debuffs"
        ),
        target_states=_optional_config_str_list(raw, "target_states"),
        starting_buffs=normalize_starting_buffs(raw.get("starting_buffs")),
        enable_stem_matching=_optional_config_bool(
            raw, "enable_stem_matching", False
        ),
        enable_frame_timing=_optional_config_bool(raw, "enable_frame_timing", True),
        enable_channel_early_end=_optional_config_bool(raw, "enable_channel_early_end", True),
        unlock_delay=_require_non_negative_float(raw, "unlock_delay", 0.2),
        in_flashpoint_operation=_optional_config_bool(
            raw, "in_flashpoint_operation", True
        ),
        combat_distance=_optional_config_float(
            raw, "combat_distance", 30.0
        ),
        gcd_stall=_optional_config_float(raw, "gcd_stall", 0.0),
        incoming_attack_interval=_require_non_negative_float(
            raw, "incoming_attack_interval", 0.0
        ),
        incoming_avoid_chance=_require_non_negative_float(raw, "incoming_avoid_chance", 0.0),
        incoming_shield_chance=_require_non_negative_float(raw, "incoming_shield_chance", 0.0),
        player_max_health=_optional_config_int(raw, "player_max_health", TYPICAL_PLAYER_MAX_HEALTH),
        level=_optional_config_int(raw, "level", 85),
        seed=_optional_config_int(raw, "seed", 42),
        environment=active_env,
        stats_override=_optional_stats_override(raw),
    )
    set_data_environment(config.environment)
    set_stem_matching(config.enable_stem_matching)
    # Projectile flight time is always on; an old `enable_projectile_flight_time` key in a saved config is ignored.
    set_projectile_flight_time(True)
    set_frame_timing(config.enable_frame_timing)
    set_channel_early_end(config.enable_channel_early_end)
    set_unlock_delay(config.unlock_delay)
    set_default_combat_distance(config.combat_distance)
    set_default_discipline(discipline_fqn_for_spec(config.spec_path))
    set_in_flashpoint_operation(config.in_flashpoint_operation)
    validate_run_config(config)
    return config


def validate_run_config(
    config: RunConfig,
    gear_path: str | None = None,
    relics_path: str | None = None,
) -> None:
    """Checks paths, skill-tree choices, class-filtered gear, and unique legendaries and relics."""
    env = getattr(config, "environment", "live")
    actual_gear = gear_path or get_gear_path(env)
    actual_relics = relics_path or get_relics_path(env)
    actual_debuff = get_training_dummy_armor_debuff_path(env)
    errors: list[str] = []

    for label, path in (
        ("spec_path", config.spec_path),
        ("stats_path", config.stats_path),
        ("rotation_path", config.rotation_path),
        ("gear catalog", actual_gear),
        ("relic catalog", actual_relics),
    ):
        if not isinstance(path, str) or not path.strip():
            errors.append(f"{label} must be a non-empty path.")
            continue
        if not _is_file(path):
            errors.append(f"{label} file not found: {path}")

    if config.mode not in ("TEST", "BATCH"):
        errors.append("mode must be 'TEST' or 'BATCH'.")
    for label, value in (
        ("iterations", config.iterations),
        ("duration", config.duration),
        ("dummy_hp", config.dummy_hp),
        ("level", config.level),
        ("player_max_health", config.player_max_health),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            errors.append(f"{label} must be a positive integer.")
    if isinstance(config.seed, bool) or not isinstance(config.seed, int):
        errors.append("seed must be an integer.")
    if (
        isinstance(config.gcd_stall, bool)
        or not isinstance(config.gcd_stall, (int, float))
        or not 0.0 <= config.gcd_stall <= 1.0
    ):
        errors.append("gcd_stall must be a number from 0 to 1.")
    start_pct_valid = (
        not isinstance(config.target_start_hp_pct, bool)
        and isinstance(config.target_start_hp_pct, (int, float))
        and 0.0 < config.target_start_hp_pct <= 100.0
    )
    if not start_pct_valid:
        errors.append("target_start_hp_pct must be a number greater than 0 and at most 100.")
    end_pct_valid = (
        not isinstance(config.target_end_hp_pct, bool)
        and isinstance(config.target_end_hp_pct, (int, float))
        and 0.0 <= config.target_end_hp_pct < 100.0
    )
    if not end_pct_valid:
        errors.append("target_end_hp_pct must be a number at least 0 and less than 100.")
    if start_pct_valid and end_pct_valid and config.target_end_hp_pct >= config.target_start_hp_pct:
        errors.append("target_end_hp_pct must be less than target_start_hp_pct.")
    if (
        isinstance(config.incoming_attack_interval, bool)
        or not isinstance(config.incoming_attack_interval, (int, float))
        or config.incoming_attack_interval < 0.0
    ):
        errors.append("incoming_attack_interval must be a number greater than or equal to 0.")
    for label in ("incoming_avoid_chance", "incoming_shield_chance"):
        value = getattr(config, label)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.0 <= value <= 100.0:
            errors.append(f"{label} must be a number from 0 to 100.")
    target_states = config.target_states
    if not isinstance(target_states, list) or not all(isinstance(s, str) for s in target_states):
        errors.append("target_states must be a list of names.")
    else:
        unknown = [s for s in target_states if s not in TARGET_STATE_IDS]
        if unknown:
            errors.append(
                "Unknown target_states: " + ", ".join(unknown) + " (known: " + ", ".join(TARGET_STATE_IDS) + ")."
            )
    try:
        normalize_starting_buffs(getattr(config, "starting_buffs", None))
    except ValueError as exc:
        errors.append(str(exc))
    if not isinstance(config.training_dummy_armor_debuff, bool):
        errors.append("training_dummy_armor_debuff must be true or false.")
    dummy_debuffs = config.training_dummy_debuffs
    if dummy_debuffs is not None:
        if not isinstance(dummy_debuffs, list) or not all(isinstance(d, str) for d in dummy_debuffs):
            errors.append("training_dummy_debuffs must be a list of debuff IDs or null.")
        else:
            unknown_debuffs = [d for d in dummy_debuffs if d not in TRAINING_DUMMY_DEBUFF_IDS]
            if unknown_debuffs:
                errors.append(
                    "Unknown training_dummy_debuffs: "
                    + ", ".join(unknown_debuffs)
                    + " (known: "
                    + ", ".join(TRAINING_DUMMY_DEBUFF_IDS)
                    + ")."
                )
    if (
        isinstance(config.training_dummy_armor_debuff, bool)
        and (dummy_debuffs is None or (isinstance(dummy_debuffs, list) and all(isinstance(d, str) for d in dummy_debuffs)))
        and resolve_training_dummy_debuffs(config)
        and not _is_file(actual_debuff)
    ):
        errors.append(
            "Training Dummy Armor Debuff file not found: "
            + actual_debuff
        )

    if errors:
        _raise_errors(errors)

    spec_data = _load_json(config.spec_path)
    class_name, spec = discipline_names(spec_data, config.spec_path)
    if config.class_name != class_name:
        errors.append(
            f"class_name '{config.class_name}' does not match discipline tab_name '{class_name}'."
        )
    if config.spec != spec:
        errors.append(
            f"spec '{config.spec}' does not match discipline package_name '{spec}'."
        )

    try:
        choices = config.choices or {}
        skill_tree = spec_data.get("skill_tree", {})
        resolve_skill_tree_fqns(skill_tree, choices)
    except ValueError as exc:
        errors.extend(str(exc).splitlines())

    gear_data = _load_json(actual_gear)
    relic_catalog = _load_json(actual_relics)
    if not isinstance(gear_data, dict):
        errors.append(f"Gear catalog '{actual_gear}' must be a JSON object.")
        gear_data = {}
    if not isinstance(relic_catalog, list):
        errors.append(f"Relic catalog '{actual_relics}' must be a JSON array.")
        relic_catalog = []

    errors.extend(_validate_gear_fqn(
        config.tactical_fqn,
        "tactical_fqn",
        TACTICAL_PREFIX,
        "tactical",
        config.class_name,
        gear_data,
    ))
    errors.extend(_validate_unique_fqns(
        config.legendary_fqns,
        "legendary_fqns",
        expected_count=2,
        prefix=LEGENDARY_PREFIX,
        kind="legendary implant",
        class_name=config.class_name,
        gear_data=gear_data,
    ))
    errors.extend(_validate_relics(config.relic_fqns, relic_catalog))

    if errors:
        _raise_errors(errors)


def discipline_names(spec_data: Any, spec_path: str) -> tuple[str, str]:
    """Returns (class_name, spec) from a discipline document."""
    if not isinstance(spec_data, dict):
        raise ValueError(f"Discipline file '{spec_path}' must be a JSON object.")

    class_name = spec_data.get("tab_name")
    spec = spec_data.get("package_name")
    if not isinstance(class_name, str) or not class_name.strip():
        raise ValueError(f"Discipline file '{spec_path}' is missing tab_name.")
    if not isinstance(spec, str) or not spec.strip():
        raise ValueError(f"Discipline file '{spec_path}' is missing package_name.")
    return class_name, spec


def discipline_fqn_for_spec(spec_path: str) -> str | None:
    """The discipline FQN of a discipline file: its "fqn" field, else read back from the path the extractor
    builds from that FQN (dis.<class>.<discipline> -> .../disciplines/<class>/<discipline>.json).
    None when neither is available."""
    if not spec_path:
        return None
    try:
        spec_data = _load_json(spec_path)
    except Exception:
        spec_data = None
    if isinstance(spec_data, dict) and isinstance(spec_data.get("fqn"), str) and spec_data["fqn"].startswith("dis."):
        return spec_data["fqn"]
    parts = Path(spec_path).with_suffix("").parts
    if "disciplines" in parts:
        rest = parts[len(parts) - 1 - parts[::-1].index("disciplines") + 1:]
        if rest:
            return "dis." + ".".join(rest)
    return None


def resolve_skill_tree_fqns(skill_tree: Any, choices: Any) -> list[str]:
    """Maps each skill-tree level to the FQNs in the chosen 1, 2, or 3 slot."""
    if not isinstance(skill_tree, dict):
        raise ValueError("Discipline skill_tree must be a JSON object.")
    if not isinstance(choices, dict):
        raise ValueError(
            "Choices file must be a JSON object mapping skill tree levels to 1, 2, or 3."
        )

    tree = {str(level): slots for level, slots in skill_tree.items()}
    chosen = {str(level): slot for level, slot in choices.items()}
    errors: list[str] = []

    missing = sorted(set(tree) - set(chosen), key=_level_sort_key)
    extra = sorted(set(chosen) - set(tree), key=_level_sort_key)
    if missing:
        errors.append("Choices are missing skill tree levels: " + ", ".join(missing))
    if extra:
        errors.append(
            "Choices include levels that are not in the skill tree: " + ", ".join(extra)
        )

    selected: list[str] = []
    for level in sorted(set(tree) & set(chosen), key=_level_sort_key):
        try:
            slot = normalize_choice_slot(chosen[level])
        except ValueError as exc:
            errors.append(f"Level {level}: {exc}")
            continue

        slots = tree[level]
        if not isinstance(slots, dict):
            errors.append(f"Level {level} skill tree entry must be an object.")
            continue

        slot_map = {str(key): value for key, value in slots.items()}
        fqns = slot_map.get(slot)
        if not isinstance(fqns, list):
            errors.append(f"Level {level} has no option {slot}.")
            continue

        for fqn in fqns:
            if not isinstance(fqn, str) or not fqn.strip():
                errors.append(f"Level {level} option {slot} contains an invalid FQN.")
                continue
            selected.append(fqn)

    if errors:
        raise ValueError("\n".join(errors))
    return selected


def normalize_choice_slot(value: Any) -> str:
    """Accepts 1, 2, or 3 as an int or a numeric string."""
    if isinstance(value, bool):
        raise ValueError("choice must be 1, 2, or 3.")
    if isinstance(value, int) and value in (1, 2, 3):
        return str(value)
    if isinstance(value, str) and value.strip() in {"1", "2", "3"}:
        return value.strip()
    raise ValueError("choice must be 1, 2, or 3.")


def filter_gear_for_class(
    gear_data: dict[str, str],
    prefix: str,
    class_name: str,
) -> dict[str, str]:
    """Keeps gear whose FQN has the given prefix and matches the class or is generic."""
    keywords = CLASS_FQN_KEYWORDS.get(class_name.lower())
    if keywords is None:
        raise ValueError(f"No gear filter keywords for class '{class_name}'.")

    filtered: dict[str, str] = {}
    for name, fqn in gear_data.items():
        if not isinstance(fqn, str) or not fqn.startswith(prefix):
            continue
        if "generic" in fqn or any(keyword in fqn for keyword in keywords):
            filtered[str(name)] = fqn
    return filtered


def relic_menu_label(fqn: str) -> str:
    """Shortens a relic FQN for menus by dropping the shared prefix."""
    if fqn.startswith(RELIC_PREFIX):
        return fqn[len(RELIC_PREFIX):]
    return fqn


def _validate_gear_fqn(
    fqn: Any,
    field_name: str,
    prefix: str,
    kind: str,
    class_name: str,
    gear_data: dict,
) -> list[str]:
    if not isinstance(fqn, str) or not fqn.strip():
        return [f"{field_name} must be a non-empty FQN."]

    known = {
        value
        for value in gear_data.values()
        if isinstance(value, str) and value.startswith(prefix)
    }
    if fqn not in known:
        return [f"{field_name} '{fqn}' is not a known {kind}."]

    try:
        allowed = set(filter_gear_for_class(gear_data, prefix, class_name).values())
    except ValueError as exc:
        return [str(exc)]
    if fqn not in allowed:
        return [f"{field_name} '{fqn}' is not available for class '{class_name}'."]
    return []


def _validate_unique_fqns(
    fqns: Any,
    field_name: str,
    expected_count: int,
    prefix: str,
    kind: str,
    class_name: str,
    gear_data: dict,
) -> list[str]:
    if (
        not isinstance(fqns, list)
        or any(not isinstance(fqn, str) or not fqn.strip() for fqn in fqns)
    ):
        return [f"{field_name} must be a list of FQNs."]
    if len(fqns) != expected_count:
        return [f"{field_name} must contain exactly {expected_count} FQNs."]

    errors: list[str] = []
    if len(set(fqns)) != len(fqns):
        errors.append(f"{field_name} must be unique.")
    for fqn in dict.fromkeys(fqns):
        errors.extend(_validate_gear_fqn(
            fqn, field_name, prefix, kind, class_name, gear_data
        ))
    return errors


def _validate_relics(fqns: Any, relic_catalog: list) -> list[str]:
    if (
        not isinstance(fqns, list)
        or any(not isinstance(fqn, str) or not fqn.strip() for fqn in fqns)
    ):
        return ["relic_fqns must be a list of FQNs."]
    if len(fqns) > 2:
        return ["relic_fqns must contain 0, 1, or 2 FQNs."]

    errors: list[str] = []
    if len(set(fqns)) != len(fqns):
        errors.append("relic_fqns must be unique.")

    known = {fqn for fqn in relic_catalog if isinstance(fqn, str)}
    for fqn in dict.fromkeys(fqns):
        if fqn not in known:
            errors.append(f"relic_fqns entry '{fqn}' is not a known relic.")
    return errors


def normalize_starting_buffs(raw_value: Any) -> dict[str, int]:
    """Parses ``starting_buffs`` as a mapping of effect id/name -> positive stack count. Absent means empty."""
    if raw_value is None:
        return {}
    if not isinstance(raw_value, dict):
        raise ValueError("'starting_buffs' must be an object mapping effect IDs or names to stack counts.")
    parsed: dict[str, int] = {}
    for key, stacks in raw_value.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError("starting_buffs keys must be non-empty strings.")
        if isinstance(stacks, bool) or not isinstance(stacks, int) or stacks < 1:
            raise ValueError(f"starting_buffs '{key}' must be a positive integer stack count.")
        parsed[key.strip()] = int(stacks)
    return parsed


def _optional_stats_override(raw: dict) -> dict[str, float]:
    """Stat replacements applied after the build file. Absent means no replacements."""
    value = raw.get("stats_override")
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("'stats_override' must be an object of stat names to numbers.")
    parsed: dict[str, float] = {}
    for key, number in value.items():
        if isinstance(number, bool) or not isinstance(number, (int, float)):
            raise ValueError(f"stats_override '{key}' must be a number.")
        parsed[str(key)] = float(number)
    return parsed


def _require_config_str(raw: dict, key: str) -> str:
    value = raw[key]
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"'{key}' must be a non-empty string.")
    return value


def _optional_config_str(raw: dict, key: str, default: str) -> str:
    if key not in raw:
        return default
    value = raw[key]
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"'{key}' must be a non-empty string.")
    return value


def _require_config_str_list(raw: dict, key: str) -> list[str]:
    value = raw[key]
    if not isinstance(value, list) or any(_blank_string(item) for item in value):
        raise ValueError(f"'{key}' must be a list of non-empty strings.")
    return list(value)


def _blank_string(value: Any) -> bool:
    return not isinstance(value, str) or not value.strip()


def _optional_config_str_list(raw: dict, key: str) -> list[str]:
    if key not in raw:
        return []
    return _require_config_str_list(raw, key)


def _optional_config_nullable_str_list(raw: dict, key: str) -> list[str] | None:
    if key not in raw or raw[key] is None:
        return None
    return _require_config_str_list(raw, key)


def _optional_config_bool(raw: dict, key: str, default: bool) -> bool:
    if key not in raw:
        return default
    value = raw[key]
    if not isinstance(value, bool):
        raise ValueError(f"'{key}' must be true or false.")
    return value


def _optional_config_int(raw: dict, key: str, default: int) -> int:
    if key not in raw:
        return default
    value = raw[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"'{key}' must be an integer.")
    return value


def _level_sort_key(level: str) -> tuple[int, int | str]:
    if level.isdigit():
        return (0, int(level))
    return (1, level)


def _is_file(path: str) -> bool:
    from pathlib import Path
    p = Path(confine_to_data(path))
    if p.is_file():
        return True
    if not p.is_absolute():
        project_root = Path(__file__).resolve().parent.parent.parent
        if (project_root / p).is_file():
            return True
    return False


def _load_json(path: str) -> Any:
    from src.swtorsim.config_load import load_json_file
    return load_json_file(path)


def _raise_errors(errors: list[str]) -> None:
    raise ValueError("Invalid run config:\n" + "\n".join(f"- {error}" for error in errors))

def _optional_config_float(raw: dict, key: str, default: float) -> float:
    val = raw.get(key)
    if val is None:
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        raise ValueError(f"Run config value for '{key}' must be a float.")


def _require_non_negative_float(raw: dict, key: str, default: float) -> float:
    """Reads a seconds value. Missing means ``default``. Bools and other non-numbers are rejected."""
    if key not in raw or raw.get(key) is None:
        return default
    val = raw.get(key)
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"Run config value for '{key}' must be a number.")
    return float(val)

