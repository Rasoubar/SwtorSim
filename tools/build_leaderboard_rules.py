"""Builds the data-driven DPS Leaderboard legality rules from extracted SWTOR game data.

Reads `data/extractor/<env>/{weapon_damage,gear_abilities_talents,relics,stat_caps}.json`
and `disciplines/*.json` and writes:
  - `functions/_lib/leaderboard_rules.generated.js` (Cloudflare Pages server validator)
  - `<dist_dir>/leaderboard_rules.json` (optional browser pre-check rules)

Usage:
    .\\tools\\pyclean.exe tools/build_leaderboard_rules.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

SWTORSIM_ROOT = Path(__file__).resolve().parents[1]
if str(SWTORSIM_ROOT) not in sys.path:
    sys.path.insert(0, str(SWTORSIM_ROOT))

from src.swtorsim.rotation_builder import CONDITION_METADATA
from src.swtorsim.run_config import (
    CLASS_FQN_KEYWORDS,
    LEGENDARY_PREFIX,
    TACTICAL_PREFIX,
    filter_gear_for_class,
)
from src.swtorsim.settings import get_game_patch

DEFAULT_MAX_ITEM_RATING = 380
DEFAULT_MAX_AUGMENT_RATING = 318

# Exact .tor-verified fallback for IR 380 + Aug 318 (used when stat_caps.json has not yet been re-extracted)
_FALLBACK_GEAR_380 = {
    "full_slot": {"mastery": 1829, "power": 1310, "tertiary": 918},
    "wrist_belt": {"mastery": 1829, "power": 683, "tertiary": 0},
    "relic": {"mastery": 0, "power": 423, "tertiary": 0},
}
_FALLBACK_AUG_318 = {
    "tertiary": {"mastery": 0, "power": 212, "tertiary": 162},
    "mastery": {"mastery": 162, "power": 212, "tertiary": 0},
}

# Dual-wield combat styles allowed to have non-zero offhand weapon damage
DUAL_WIELD_CLASSES = sorted({"marauder", "sentinel", "mercenary", "gunslinger"})

# Weapon types usable by each combat style (matches weapon_damage.json keys)
CLASS_WEAPON_TYPES: dict[str, list[str]] = {
    "assassin": ["polesaber"],
    "shadow": ["polesaber"],
    "sorcerer": ["lightsaber"],
    "sage": ["lightsaber"],
    "juggernaut": ["lightsaber"],
    "guardian": ["lightsaber"],
    "marauder": ["lightsaber"],
    "sentinel": ["lightsaber"],
    "operative": ["rifle", "vibroknife"],
    "scoundrel": ["blaster", "shotgun"],
    "sniper": ["rifle_sniper"],
    "gunslinger": ["blaster"],
    "mercenary": ["blaster"],
    "commando": ["cannon"],
    "powertech": ["blaster"],
    "vanguard": ["rifle"],
}


def build_leaderboard_rules(
    *,
    env: str = "live",
    max_item_rating: int = DEFAULT_MAX_ITEM_RATING,
    max_augment_rating: int = DEFAULT_MAX_AUGMENT_RATING,
    patch: str | None = None,
    swtorsim_root: Path = SWTORSIM_ROOT,
) -> dict[str, Any]:
    """Compiles the complete legal item, skill-tree, weapon, and stat-budget rulebook."""
    ext_dir = swtorsim_root / "data" / "extractor" / env
    active_patch = (patch or get_game_patch(env)).strip()

    # 1. Weapon damage caps at max_item_rating
    wd_path = ext_dir / "weapon_damage.json"
    weapon_caps: dict[str, dict[str, int]] = {}
    if wd_path.is_file():
        wd_data = json.loads(wd_path.read_text(encoding="utf-8"))
        by_rating = wd_data.get("by_rating", {})
        weapon_caps = by_rating.get(str(max_item_rating), {})
        if not weapon_caps and by_rating:
            # Pick highest rating <= max_item_rating
            eligible = [int(k) for k in by_rating.keys() if int(k) <= max_item_rating]
            if eligible:
                weapon_caps = by_rating[str(max(eligible))]

    # 2. Gear & augment stat budgets at max_item_rating / max_augment_rating
    gear_slots = _FALLBACK_GEAR_380
    aug_slots = _FALLBACK_AUG_318
    sc_path = ext_dir / "stat_caps.json"
    if sc_path.is_file():
        sc_data = json.loads(sc_path.read_text(encoding="utf-8"))
        g = sc_data.get("gear_by_rating", {}).get(str(max_item_rating))
        if isinstance(g, dict) and {"full_slot", "wrist_belt", "relic"}.issubset(g.keys()):
            gear_slots = g
        a = sc_data.get("augments_by_rating", {}).get(str(max_augment_rating))
        if isinstance(a, dict) and "tertiary" in a:
            aug_slots = {
                "tertiary": a["tertiary"],
                "mastery": a.get("mastery")
                or {
                    "mastery": a["tertiary"]["tertiary"],
                    "power": a["tertiary"]["power"],
                    "tertiary": 0,
                },
            }

    gear_mastery = gear_slots["full_slot"]["mastery"] * 10 + gear_slots["wrist_belt"]["mastery"] * 2 + gear_slots["relic"]["mastery"] * 2
    gear_power = gear_slots["full_slot"]["power"] * 10 + gear_slots["wrist_belt"]["power"] * 2 + gear_slots["relic"]["power"] * 2
    gear_tertiary = gear_slots["full_slot"]["tertiary"] * 10 + gear_slots["wrist_belt"]["tertiary"] * 2 + gear_slots["relic"]["tertiary"] * 2

    # 3. Legal relics
    relics_path = ext_dir / "relics.json"
    legal_relics: list[str] = []
    if relics_path.is_file():
        raw_relics = json.loads(relics_path.read_text(encoding="utf-8"))
        if isinstance(raw_relics, list):
            legal_relics = sorted(str(r) for r in raw_relics if isinstance(r, str))

    # 4. Legal tacticals & legendary implants per combat style
    gear_path = ext_dir / "gear_abilities_talents.json"
    tacticals_by_class: dict[str, list[str]] = {}
    legendaries_by_class: dict[str, list[str]] = {}
    if gear_path.is_file():
        gear_db = json.loads(gear_path.read_text(encoding="utf-8"))
        for cls in sorted(CLASS_WEAPON_TYPES.keys()):
            if cls not in CLASS_FQN_KEYWORDS:
                continue
            tacs = filter_gear_for_class(gear_db, TACTICAL_PREFIX, cls)
            legs = filter_gear_for_class(gear_db, LEGENDARY_PREFIX, cls)
            tacticals_by_class[cls] = sorted(set(tacs.values()))
            legendaries_by_class[cls] = sorted(set(legs.values()))

    # 5. Legal skill-tree level tiers & choice indices per discipline
    skill_trees: dict[str, dict[str, list[int]]] = {}
    disc_dir = ext_dir / "disciplines"
    if disc_dir.is_dir():
        for df in sorted(disc_dir.rglob("*.json")):
            d = json.loads(df.read_text(encoding="utf-8"))
            st = d.get("skill_tree")
            if isinstance(st, dict):
                spec_id = df.stem.lower()
                skill_trees[spec_id] = {
                    str(tier): sorted(int(choice) for choice in choices.keys())
                    for tier, choices in st.items()
                    if isinstance(choices, dict)
                }

    return {
        "patch": active_patch,
        "max_item_rating": max_item_rating,
        "max_augment_rating": max_augment_rating,
        "stat_budget": {
            "gear_mastery": gear_mastery,
            "gear_power": gear_power,
            "gear_tertiary": gear_tertiary,
            # Level 85 base stats + datacrons + class buffs (verified against L85_14gcd_red / L85_13gcd_yellow)
            "base_mastery": 1150,
            "base_power": 218,
            "max_force_tech_power": 11740,
            "tolerance": 25,
            "augment_slots": 14,
            "augments": aug_slots,
            "crystal_slots": 2,
            "crystal_stat": 41,
            "stims": [
                {"id": "versatile", "mastery": 264, "power": 109, "tertiary": 0},
                {"id": "proficient", "mastery": 0, "power": 0, "tertiary": 373},
            ],
        },
        "fight_rules": {
            "min_iterations": 1000,
            "allowed_dummy_hps": [1000000, 2500000, 6000000, 6500000, 10000000],
            "require_start_hp_pct": 100,
            "require_end_hp_pct": 0,
            "require_empty_starting_buffs": True,
            "require_empty_target_states": True,
            "require_frame_timing": True,
            "require_armor_debuff": True,
            "max_rotation_steps": 250,
        },
        "dual_wield_classes": DUAL_WIELD_CLASSES,
        "class_weapon_types": CLASS_WEAPON_TYPES,
        "weapon_damage_caps": weapon_caps,
        "legal_relics": legal_relics,
        "tacticals_by_class": tacticals_by_class,
        "legendaries_by_class": legendaries_by_class,
        "skill_trees": skill_trees,
        # Rule name -> value type, for the rotation check in functions/_lib/payload_schema.js
        "rotation_rules": {item["key"]: item["value_type"] for item in CONDITION_METADATA},
    }


def write_leaderboard_rules(
    *,
    env: str = "live",
    max_item_rating: int = DEFAULT_MAX_ITEM_RATING,
    max_augment_rating: int = DEFAULT_MAX_AUGMENT_RATING,
    patch: str | None = None,
    dist_dir: Path | None = None,
    swtorsim_root: Path = SWTORSIM_ROOT,
) -> dict[str, Any]:
    """Generates both `functions/_lib/leaderboard_rules.generated.js` and optional `dist/leaderboard_rules.json`."""
    rules = build_leaderboard_rules(
        env=env,
        max_item_rating=max_item_rating,
        max_augment_rating=max_augment_rating,
        patch=patch,
        swtorsim_root=swtorsim_root,
    )
    js_out = swtorsim_root / "functions" / "_lib" / "leaderboard_rules.generated.js"
    js_out.parent.mkdir(parents=True, exist_ok=True)
    js_text = (
        "// Auto-generated by tools/build_leaderboard_rules.py — do not hand-edit.\n"
        f"export const LEADERBOARD_RULES = {json.dumps(rules, indent=2)};\n"
    )
    js_out.write_text(js_text, encoding="utf-8")

    if dist_dir is not None:
        dist_dir.mkdir(parents=True, exist_ok=True)
        (dist_dir / "leaderboard_rules.json").write_text(
            json.dumps(rules, indent=2) + "\n", encoding="utf-8"
        )
    return rules


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate SwtorSim DPS Leaderboard legality rules.")
    parser.add_argument("--env", default="live", choices=("live", "pts"))
    parser.add_argument("--max-ir", type=int, default=DEFAULT_MAX_ITEM_RATING)
    parser.add_argument("--max-aug", type=int, default=DEFAULT_MAX_AUGMENT_RATING)
    parser.add_argument("--patch", type=str, default=None)
    parser.add_argument("--dist-dir", type=Path, default=None)
    args = parser.parse_args()
    rules = write_leaderboard_rules(
        env=args.env,
        max_item_rating=args.max_ir,
        max_augment_rating=args.max_aug,
        patch=args.patch,
        dist_dir=args.dist_dir,
    )
    print(
        f"[OK] Generated leaderboard rules (Patch {rules['patch']}, IR {rules['max_item_rating']} + "
        f"Aug {rules['max_augment_rating']}): {len(rules['legal_relics'])} relics, "
        f"{len(rules['tacticals_by_class'])} classes, {len(rules['skill_trees'])} disciplines"
    )
