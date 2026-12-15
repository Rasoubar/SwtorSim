"""Extracts item-rating-indexed weapon min/max damage tables from cbtWeaponPerLevelPrototype."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from extractor.gom.gom import GomLookup
from extractor.graph import BucketStore, resolve_fields
from extractor.strings import StringResolver

WEAPON_PER_LEVEL_FQN = "cbtWeaponPerLevelPrototype"
_STAT_MAX_DMG = "itmQualityType[12]"
_STAT_MIN_DMG = "itmQualityType[13]"

_STAT_SUFFIX_RE = re.compile(r"_(?:acc|alac|crit|abs|shld|def|end|mst|pwr)$")
_HAND_PREFIX_RE = re.compile(r"^(?:mainhand|offhand)_")

# Canonical weapon type keys we care about for combat simulation & mirroring.
KNOWN_WEAPON_TYPES = frozenset({
    "lightsaber",
    "polesaber",
    "blaster",
    "rifle",
    "rifle_sniper",
    "cannon",
    "vibroknife",
    "shotgun",
})


def _weapon_type_from_fqn(fqn: str) -> str | None:
    """Extracts a canonical weapon type key (e.g. 'cannon', 'rifle_sniper') from an itm.* weapon FQN."""
    tail = fqn.rsplit(".", 1)[-1].lower()
    if not (tail.startswith("mainhand_") or tail.startswith("offhand_")):
        return None
    base = _HAND_PREFIX_RE.sub("", tail)
    base = _STAT_SUFFIX_RE.sub("", base)
    return base if base in KNOWN_WEAPON_TYPES else None


def _build_per_level_lookup(
    store: BucketStore,
    gom: GomLookup,
    strings: StringResolver,
) -> dict[tuple[str, str, int], tuple[int, int]]:
    """Returns {(weapon_spec_id, quality, ilvl): (min_dmg, max_dmg)} from cbtWeaponPerLevelPrototype."""
    nid = store.fqn_to_id.get(WEAPON_PER_LEVEL_FQN)
    if nid is None:
        return {}
    parsed = store.parse_node(nid, gom)
    resolved = resolve_fields(parsed.fields, store, strings, gom)
    table = resolved[0].get("value") if resolved else None
    if not isinstance(table, list):
        return {}

    lut: dict[tuple[str, str, int], tuple[int, int]] = {}
    for entry in table:
        wid = str(entry.get("key") or "")
        for q in entry.get("value") or ():
            qname = str(q.get("key") or "")
            for ilvl_entry in q.get("value") or ():
                try:
                    ilvl = int(ilvl_entry.get("key"))
                except (TypeError, ValueError):
                    continue
                stats = {str(s.get("key")): s.get("value") for s in (ilvl_entry.get("value") or ())}
                mn = stats.get(_STAT_MIN_DMG)
                mx = stats.get(_STAT_MAX_DMG)
                if mn is not None and mx is not None and float(mx) > 0:
                    lut[(wid, qname, ilvl)] = (int(round(float(mn))), int(round(float(mx))))
    return lut


def build_weapon_damage(
    store: BucketStore,
    gom: GomLookup,
    strings: StringResolver,
    output_path: Path,
) -> int:
    """Extracts weapon min/max damage by Item Rating and weapon type into ``weapon_damage.json``."""
    lut = _build_per_level_lookup(store, gom, strings)
    by_rating: dict[int, dict[str, dict[str, int]]] = {}

    # Scan weapon items with explicit rating + weapon spec (motf = 8.0, lots = 7.x, etc.)
    for fqn, fid in sorted(store.fqn_to_id.items()):
        if not fqn or not fqn.startswith("itm.") or ".weapon." not in fqn:
            continue
        wtype = _weapon_type_from_fqn(fqn)
        if not wtype:
            continue
        try:
            resolved = resolve_fields(store.parse_node(fid, gom).fields, store, strings, gom)
        except Exception:
            continue
        fmap: dict[str, Any] = {str(f.get("name")): f.get("value") for f in resolved}
        rating_raw = fmap.get("itmEffectiveRating") or fmap.get("itmBaseRating")
        wspec = str(fmap.get("cbtWeaponSpec") or "")
        qual = str(fmap.get("itmBaseQuality") or "")
        ilvl_raw = fmap.get("itmBaseLevel")
        if not (rating_raw and wspec and qual and ilvl_raw):
            continue
        try:
            rating = int(rating_raw)
            ilvl = int(ilvl_raw)
        except (TypeError, ValueError):
            continue
        dmg = lut.get((wspec, qual, ilvl))
        if not dmg:
            continue
        slot = by_rating.setdefault(rating, {})
        if wtype not in slot:
            slot[wtype] = {"min": dmg[0], "max": dmg[1]}

    payload = {
        "by_rating": {
            str(ir): dict(sorted(weapons.items()))
            for ir, weapons in sorted(by_rating.items())
        }
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return len(payload["by_rating"])
