"""Extracts item-rating-indexed DPS gear slot and augment stat budgets from SWTOR GOM item nodes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from extractor.gom.gom import GomLookup
from extractor.graph import BucketStore, resolve_fields
from extractor.strings import StringResolver

_SLOT_GROUP_BY_ENUM: dict[str, str] = {
    "conSlotEquipHumanChest": "full_slot",
    "conSlotEquipHumanGlove": "full_slot",
    "conSlotEquipHumanLeg": "full_slot",
    "conSlotEquipHumanFoot": "full_slot",
    "conSlotEquipHumanEar": "full_slot",
    "conSlotEquipHumanMeleePrimary": "full_slot",
    "conSlotEquipHumanRangedPrimary": "full_slot",
    "conSlotEquipHumanMeleeSecondary": "full_slot",
    "conSlotEquipHumanRangedSecondary": "full_slot",
    "conSlotEquipHumanWrist": "wrist_belt",
    "conSlotEquipHumanRelic": "relic",
}


def build_stat_caps(
    store: BucketStore,
    gom: GomLookup,
    strings: StringResolver,
    output_path: Path,
) -> int:
    """Extracts DPS per-slot gear budgets and augment budgets by Item Rating into ``stat_caps.json``."""
    gear_by_rating: dict[int, dict[str, dict[str, int]]] = {}
    augments_by_rating: dict[int, dict[str, dict[str, int]]] = {}

    for fqn, fid in sorted(store.fqn_to_id.items()):
        if not fqn or not fqn.startswith("itm."):
            continue
        lower = fqn.lower()
        if lower.startswith("itm.test."):
            continue
        if store.index[fid].base_class_name != "itmItem":
            continue

        is_aug = ".augment." in lower
        if not is_aug and not any(
            tok in lower for tok in (".armor.", ".weapon.", ".ear", ".relic", ".gen.motf.", ".gen.lots.")
        ):
            continue

        try:
            resolved = resolve_fields(store.parse_node(fid, gom).fields, store, strings, gom)
        except Exception:
            continue

        fmap: dict[str, Any] = {str(f.get("name")): f.get("value") for f in resolved}
        ir_raw = fmap.get("itmEffectiveRating") or fmap.get("itmBaseRating")
        stats_list = fmap.get("itmEquipModStats")
        if not ir_raw or not isinstance(stats_list, list) or not stats_list:
            continue
        try:
            ir = int(ir_raw)
        except (TypeError, ValueError):
            continue
        if ir < 300:
            continue

        stats: dict[str, float] = {}
        for entry in stats_list:
            if isinstance(entry, dict) and entry.get("key"):
                stats[str(entry["key"])] = float(entry.get("value") or 0.0)
        if not stats:
            continue

        mst = int(round(stats.get("STAT_att_mastery", 0.0)))
        pwr = int(round(stats.get("STAT_rtg_attack_power", 0.0)))
        tert = int(
            round(
                stats.get("STAT_rtg_critical_chance", 0.0)
                + stats.get("STAT_rtg_spell_haste", 0.0)
                + stats.get("STAT_rtg_accuracy", 0.0)
            )
        )
        # Skip tank/defense-only items when building DPS stat tuples
        has_tank = (
            stats.get("STAT_rtg_defense", 0.0) > 0
            or stats.get("STAT_rtg_shield", 0.0) > 0
            or stats.get("STAT_rtg_absorb", 0.0) > 0
        )
        if has_tank:
            continue

        if is_aug:
            aug_bucket = augments_by_rating.setdefault(ir, {})
            if tert > 0:
                prev = aug_bucket.get("tertiary")
                if prev is None or (tert, pwr) > (prev["tertiary"], prev["power"]):
                    aug_bucket["tertiary"] = {"mastery": mst, "power": pwr, "tertiary": tert}
            elif mst > 0:
                prev = aug_bucket.get("mastery")
                if prev is None or (mst, pwr) > (prev["mastery"], prev["power"]):
                    aug_bucket["mastery"] = {"mastery": mst, "power": pwr, "tertiary": 0}
            continue

        slots_field = fmap.get("itmSlotTypes")
        slot_names = slots_field.get("list", []) if isinstance(slots_field, dict) else []
        group = None
        for sn in slot_names:
            if sn in _SLOT_GROUP_BY_ENUM:
                group = _SLOT_GROUP_BY_ENUM[sn]
                break
        if not group:
            continue

        # Enforce role consistency per slot group so tank/non-DPS tuples are never mixed with DPS tuples
        if group == "full_slot" and (mst <= 0 or pwr <= 0 or tert <= 0):
            continue
        if group == "wrist_belt" and (mst <= 0 or pwr <= 0):
            continue
        if group == "relic" and (pwr <= 0 or mst > 0):
            # DPS relics (Focused Retribution / Serendipitous Assault / Devastating Vengeance) carry Power + Endurance, 0 Mastery
            continue

        ir_bucket = gear_by_rating.setdefault(ir, {})
        prev = ir_bucket.get(group)
        score = (tert, pwr, mst)
        if prev is None or score > (prev["tertiary"], prev["power"], prev["mastery"]):
            ir_bucket[group] = {"mastery": mst, "power": pwr, "tertiary": tert}

    payload = {
        "gear_by_rating": {
            str(ir): dict(sorted(groups.items()))
            for ir, groups in sorted(gear_by_rating.items())
        },
        "augments_by_rating": {
            str(ir): dict(sorted(augs.items()))
            for ir, augs in sorted(augments_by_rating.items())
        },
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return len(payload["gear_by_rating"])
