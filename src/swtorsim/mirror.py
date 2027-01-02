"""Cross-faction mirror translation for SwtorSim run configs and rotations.

Uses the verified 1:1 mirror table exported by dedicatedswtorsextractor
(stored at ``data/mirrors.json``) together with SwtorSim's own parsed blueprints
(via ``rotation_builder.discover_loadout_catalog``) to map:
  - Discipline ``class`` / ``spec`` / ``spec_path``
  - Skill tree ``choices`` (accounting for permuted slot orders)
  - Gear FQNs (``tactical_fqn``, ``legendary_fqns``, ``relic_fqns``)
  - Rotation ``pre_combat``, ``sequence``, ``weave``, and rule buff/debuff/proc/ability names
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.swtorsim.cast_timeline import ability_name_to_slug
from src.swtorsim.config_load import load_json_file
from src.swtorsim.data_access import confine_to_data
from src.swtorsim.rotation_builder import discover_loadout_catalog
from src.swtorsim.run_config import resolve_env_extractor_path

SWTORSIM_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MIRRORS_LIVE_PATH = SWTORSIM_ROOT / "data" / "mirrors_live.json"
DEFAULT_MIRRORS_PTS_PATH = SWTORSIM_ROOT / "data" / "mirrors_pts.json"
DEFAULT_MIRRORS_PATH = DEFAULT_MIRRORS_LIVE_PATH
DEFAULT_MIRROR_OVERRIDES_PATH = SWTORSIM_ROOT / "data" / "mirror_overrides.json"
MIRRORED_FROM_KEY = "_mirrored_from"


def is_generated_mirror(data: Any) -> bool:
    """True when a config or rotation dict carries the ``_mirrored_from`` marker."""
    return isinstance(data, dict) and bool(data.get(MIRRORED_FROM_KEY))


def resolve_mirrors_path(env: str = "live", root: Path = SWTORSIM_ROOT) -> Path:
    """Returns ``data/mirrors_<env>.json`` if present, else falls back to ``data/mirrors_live.json``."""
    norm_env = "pts" if str(env or "").strip().lower() == "pts" else "live"
    env_path = root / "data" / f"mirrors_{norm_env}.json"
    if env_path.is_file():
        return env_path
    return root / "data" / "mirrors_live.json"


def load_mirror_index(
    env: str = "live",
    mirrors_path: Path | str | None = None,
    overrides_path: Path | str | None = DEFAULT_MIRROR_OVERRIDES_PATH,
    root: Path = SWTORSIM_ROOT,
) -> "MirrorIndex":
    """Loads the environment-appropriate mirror table merged with optional ``data/mirror_overrides.json``."""
    base_path = Path(mirrors_path) if mirrors_path else resolve_mirrors_path(env, root=root)
    if not base_path.is_file():
        raise FileNotFoundError(f"Mirror table not found at {base_path}")
    with base_path.open("r", encoding="utf-8") as f:
        entries = json.load(f)
    if not isinstance(entries, list):
        raise ValueError(f"Expected list in mirror table {base_path}, got {type(entries).__name__}")

    merged = list(entries)
    if overrides_path:
        ov_path = Path(overrides_path)
        if ov_path.is_file():
            with ov_path.open("r", encoding="utf-8") as f:
                ov_entries = json.load(f)
            if isinstance(ov_entries, list):
                # Treat overrides strictly as a fallback for FQNs absent from mirrors.json.
                existing_fqns = {
                    str(r.get(k) or "").strip()
                    for r in entries
                    if isinstance(r, dict)
                    for k in ("rep_fqn", "imp_fqn")
                }
                existing_fqns.discard("")
                for ov in ov_entries:
                    if not isinstance(ov, dict):
                        continue
                    r_fqn = str(ov.get("rep_fqn") or "").strip()
                    i_fqn = str(ov.get("imp_fqn") or "").strip()
                    if r_fqn in existing_fqns or i_fqn in existing_fqns:
                        continue
                    merged.append(ov)
    return MirrorIndex(merged)

# Bidirectional (republic_class_folder, republic_spec_folder) <-> (empire_class_folder, empire_spec_folder)
# matching the folder names under data/extractor/<env>/disciplines/.
DISCIPLINE_MIRROR_PAIRS: tuple[tuple[tuple[str, str], tuple[str, str]], ...] = (
    (("guardian", "defense"), ("juggernaut", "immortal")),
    (("guardian", "focus"), ("juggernaut", "rage")),
    (("guardian", "vigilance"), ("juggernaut", "vengeance")),
    (("sentinel", "combat"), ("marauder", "carnage")),
    (("sentinel", "concentration"), ("marauder", "fury")),
    (("sentinel", "watchman"), ("marauder", "annihilation")),
    (("sage", "balance"), ("sorcerer", "madness")),
    (("sage", "seer"), ("sorcerer", "corruption")),
    (("sage", "telekinetics"), ("sorcerer", "lightning")),
    (("shadow", "combat"), ("assassin", "darkness")),
    (("shadow", "infiltration"), ("assassin", "deception")),
    (("shadow", "serenity"), ("assassin", "hatred")),
    (("commando", "assault_specialist"), ("mercenary", "innovative_ordnance")),
    (("commando", "combat_medic"), ("mercenary", "bodyguard")),
    (("commando", "gunnery"), ("mercenary", "arsenal")),
    (("specialist", "plasmatech"), ("powertech", "firebug")),
    (("specialist", "shield_specialist"), ("powertech", "shield_tech")),
    (("specialist", "tactics"), ("powertech", "advanced_prototype")),
    (("gunslinger", "dirty_fighting"), ("sniper", "virulence")),
    (("gunslinger", "saboteur"), ("sniper", "engineering")),
    (("gunslinger", "sharpshooter"), ("sniper", "marksmanship")),
    (("scoundrel", "ruffian"), ("operative", "lethality")),
    (("scoundrel", "sawbones"), ("operative", "medic")),
    (("scoundrel", "scrapper"), ("operative", "concealment")),
)

_SPEC_MIRROR_MAP: dict[tuple[str, str], tuple[str, str]] = {}
_SPEC_FACTION: dict[tuple[str, str], str] = {}
for _rep, _imp in DISCIPLINE_MIRROR_PAIRS:
    _SPEC_MIRROR_MAP[_rep] = _imp
    _SPEC_MIRROR_MAP[_imp] = _rep
    _SPEC_FACTION[_rep] = "rep"
    _SPEC_FACTION[_imp] = "imp"


def parse_discipline_rel(spec_path: str) -> tuple[str, str]:
    """Extracts ``(class_folder, spec_folder)`` from a discipline JSON path."""
    norm = str(spec_path or "").replace("\\", "/").strip()
    parts = [p for p in norm.split("/") if p]
    if len(parts) >= 2:
        return parts[-2].lower(), Path(parts[-1]).stem.lower()
    raise ValueError(f"Cannot parse discipline class/spec from path: {spec_path!r}")


def get_mirror_discipline(class_folder: str, spec_folder: str) -> tuple[str, str, str]:
    """Returns ``(mirror_class_folder, mirror_spec_folder, target_faction)`` where faction is ``'rep'`` or ``'imp'``."""
    key = (class_folder.strip().lower(), spec_folder.strip().lower())
    if key not in _SPEC_MIRROR_MAP:
        raise ValueError(f"Unknown discipline pair for mirroring: {key!r}")
    target = _SPEC_MIRROR_MAP[key]
    return target[0], target[1], _SPEC_FACTION[target]


def build_mirror_spec_path(source_spec_path: str, env: str | None = None) -> tuple[str, str]:
    """Returns ``(mirrored_spec_path, target_faction)`` preserving the environment (live/pts)."""
    cls_folder, spec_folder = parse_discipline_rel(source_spec_path)
    m_cls, m_spec, target_faction = get_mirror_discipline(cls_folder, spec_folder)
    active_env = (env or "").strip().lower()
    if not active_env:
        norm = str(source_spec_path).replace("\\", "/").lower()
        active_env = "pts" if "/pts/" in norm else "live"
    return f"data/extractor/{active_env}/disciplines/{m_cls}/{m_spec}.json", target_faction


@dataclass
class MirrorResult:
    """Result of mirroring a run config or rotation."""

    data: Any
    warnings: list[str] = field(default_factory=list)


class MirrorIndex:
    """Bidirectional lookup index built from ``data/mirrors.json``."""

    def __init__(self, entries: list[dict[str, Any]]):
        self.entries = entries
        self.rep_to_imp_fqn: dict[str, str] = {}
        self.imp_to_rep_fqn: dict[str, str] = {}
        self.fqn_map: dict[str, str] = {}
        self.rep_to_imp_name: dict[str, str] = {}
        self.imp_to_rep_name: dict[str, str] = {}
        self.name_map: dict[str, str] = {}

        for row in entries:
            rep_fqn = str(row.get("rep_fqn") or "").strip()
            imp_fqn = str(row.get("imp_fqn") or "").strip()
            rep_name = str(row.get("rep_name") or "").strip()
            imp_name = str(row.get("imp_name") or "").strip()
            if rep_fqn and imp_fqn:
                self.rep_to_imp_fqn[rep_fqn] = imp_fqn
                self.imp_to_rep_fqn[imp_fqn] = rep_fqn
                self.fqn_map[rep_fqn] = imp_fqn
                self.fqn_map[imp_fqn] = rep_fqn
            if rep_name and imp_name:
                self.rep_to_imp_name.setdefault(rep_name, imp_name)
                self.imp_to_rep_name.setdefault(imp_name, rep_name)
                self.name_map.setdefault(rep_name, imp_name)
                self.name_map.setdefault(imp_name, rep_name)

    @classmethod
    def from_file(cls, path: Path | str = DEFAULT_MIRRORS_PATH) -> "MirrorIndex":
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(f"Mirror table not found at {p}")
        with p.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            raise ValueError(f"Expected list in mirror table {p}, got {type(data).__name__}")
        return cls(data)

    def translate_fqn(self, fqn: str, target_faction: str | None = None) -> str:
        if not fqn:
            return fqn
        if target_faction == "imp":
            return self.rep_to_imp_fqn.get(fqn, fqn)
        if target_faction == "rep":
            return self.imp_to_rep_fqn.get(fqn, fqn)
        return self.fqn_map.get(fqn, fqn)

    def translate_name(self, name: str, target_faction: str | None = None) -> str | None:
        if not name:
            return None
        if target_faction == "imp":
            return self.rep_to_imp_name.get(name)
        if target_faction == "rep":
            return self.imp_to_rep_name.get(name)
        return self.name_map.get(name)


def mirror_choices(
    source_spec_data: dict[str, Any],
    target_spec_data: dict[str, Any],
    choices: dict[str, Any],
    mirror_index: MirrorIndex,
    target_faction: str | None = None,
) -> tuple[dict[str, int], list[str]]:
    """Remaps skill-tree ``choices`` by matching the mirrored FQN(s) in each level's slots."""
    warnings: list[str] = []
    src_tree = source_spec_data.get("skill_tree") or {}
    tgt_tree = target_spec_data.get("skill_tree") or {}
    mapped: dict[str, int] = {}

    for lvl_key, raw_slot in (choices or {}).items():
        lvl_str = str(lvl_key)
        slot_str = str(raw_slot)
        src_slots = src_tree.get(lvl_str)
        tgt_slots = tgt_tree.get(lvl_str)
        if not isinstance(src_slots, dict) or not isinstance(tgt_slots, dict):
            warnings.append(f"Skill tree level {lvl_str} missing in source or target discipline.")
            try:
                mapped[lvl_str] = int(raw_slot)
            except (TypeError, ValueError):
                mapped[lvl_str] = 1
            continue

        src_fqns = list(src_slots.get(slot_str) or [])
        mirrored_fqns = {mirror_index.translate_fqn(f, target_faction) for f in src_fqns}
        mirrored_slugs = {f.split(".")[-1] for f in mirrored_fqns if f}

        best_slot: int | None = None
        best_score = -1
        for tgt_slot_key, tgt_fqn_list in tgt_slots.items():
            tgt_set = set(tgt_fqn_list or [])
            exact_hits = len(mirrored_fqns & tgt_set)
            tgt_slugs = {f.split(".")[-1] for f in tgt_set if f}
            slug_hits = len(mirrored_slugs & tgt_slugs)
            score = exact_hits * 100 + slug_hits
            if score > best_score and score > 0:
                best_score = score
                best_slot = int(tgt_slot_key)

        if best_slot is None:
            warnings.append(
                f"Could not match skill tree choice level {lvl_str} slot {slot_str} ({src_fqns}); keeping slot {slot_str}."
            )
            try:
                best_slot = int(raw_slot)
            except (TypeError, ValueError):
                best_slot = 1

        mapped[lvl_str] = best_slot

    return mapped, warnings


def _load_parsed_blueprint(
    fqn: str,
    parsed_dir: Path | None,
    cache: dict[str, dict[str, Any] | None],
) -> dict[str, Any] | None:
    """Loads and caches a parsed ability/talent blueprint JSON from ``parsed_dir``."""
    if not fqn or parsed_dir is None:
        return None
    if fqn in cache:
        return cache[fqn]
    bp_path = confine_to_data(parsed_dir / (fqn.replace(".", "/") + ".json"))
    if not bp_path.is_file():
        cache[fqn] = None
        return None
    try:
        data = json.loads(bp_path.read_text(encoding="utf-8"))
        cache[fqn] = data if isinstance(data, dict) else None
    except (OSError, ValueError, TypeError):
        cache[fqn] = None
    return cache[fqn]


def _collect_emitted_tags(blueprint: dict[str, Any] | None) -> set[str]:
    """Collects tags emitted on a blueprint itself and on its effects."""
    if not isinstance(blueprint, dict):
        return set()
    tags: set[str] = set()
    for t in blueprint.get("tags") or []:
        if isinstance(t, str) and t:
            tags.add(t)
    for eff in blueprint.get("effects") or []:
        if not isinstance(eff, dict):
            continue
        for t in eff.get("tags") or []:
            if isinstance(t, str) and t:
                tags.add(t)
    return tags


def _shared_blueprint_effect_refs(blueprint: dict[str, Any] | None) -> dict[str, tuple[set[str], set[str]]]:
    """Maps each effect name in a shared blueprint to ``(trigger_tags, cond_specs)`` from branches calling it."""
    if not isinstance(blueprint, dict):
        return {}
    effects = blueprint.get("effects") or []
    eff_name_by_num: dict[Any, str] = {}
    for eff in effects:
        if isinstance(eff, dict) and eff.get("number") is not None:
            name = str(eff.get("name") or "").strip()
            if name:
                eff_name_by_num[eff["number"]] = name

    refs: dict[str, tuple[set[str], set[str]]] = {}
    for eff in effects:
        if not isinstance(eff, dict):
            continue
        for branch in eff.get("branches") or []:
            if not isinstance(branch, dict):
                continue
            called_names = [
                eff_name_by_num[act["effect"]]
                for act in (branch.get("actions") or [])
                if isinstance(act, dict)
                and act.get("action_type") == "call_effect"
                and act.get("effect") in eff_name_by_num
            ]
            if not called_names:
                continue
            trig_tags: set[str] = set()
            for trig in branch.get("triggers") or []:
                if isinstance(trig, dict):
                    for t in trig.get("tags") or []:
                        if isinstance(t, str) and t:
                            trig_tags.add(t)
            cond_specs: set[str] = set()
            cond_obj = branch.get("conditions")
            if isinstance(cond_obj, dict):
                for cond in cond_obj.get("list") or []:
                    if isinstance(cond, dict) and isinstance(cond.get("ability_spec"), str) and cond["ability_spec"]:
                        cond_specs.add(cond["ability_spec"])
            if not trig_tags and not cond_specs:
                continue
            for cname in called_names:
                existing_tags, existing_specs = refs.setdefault(cname, (set(), set()))
                existing_tags.update(trig_tags)
                existing_specs.update(cond_specs)
    return refs


def _collect_catalog_fqns(catalog: dict[str, Any] | None) -> set[str]:
    """Collects all ability and passive/effect-source FQNs present in a loadout catalog."""
    if not isinstance(catalog, dict):
        return set()
    fqns: set[str] = set()
    for abl in catalog.get("abilities") or []:
        if isinstance(abl, dict) and abl.get("fqn"):
            fqns.add(str(abl["fqn"]))
    for key in ("caster_buffs", "target_debuffs", "procs"):
        for item in catalog.get(key) or []:
            if isinstance(item, dict) and item.get("source_fqn"):
                fqns.add(str(item["source_fqn"]))
    return fqns


class _SharedBlueprintResolver:
    """Pairs faction-specific effects inside a shared tactical/ability blueprint via calling-branch refs."""

    def __init__(
        self,
        source_catalog: dict[str, Any],
        target_catalog: dict[str, Any],
        mirror_index: MirrorIndex,
        target_faction: str | None,
        parsed_dir: Path | None,
    ):
        self.source_catalog = source_catalog
        self.target_catalog = target_catalog
        self.mirror_index = mirror_index
        self.target_faction = target_faction
        self.parsed_dir = parsed_dir
        self._bp_cache: dict[str, dict[str, Any] | None] = {}
        self._refs_cache: dict[str, dict[str, tuple[set[str], set[str]]]] = {}
        self._tag_index_built = False
        self._src_tag_to_fqns: dict[str, set[str]] = {}
        self._tgt_fqn_to_tags: dict[str, set[str]] = {}

    def _ensure_tag_index(self) -> None:
        if self._tag_index_built or self.parsed_dir is None:
            return
        self._tag_index_built = True
        for fqn in _collect_catalog_fqns(self.source_catalog):
            bp = _load_parsed_blueprint(fqn, self.parsed_dir, self._bp_cache)
            for tag in _collect_emitted_tags(bp):
                self._src_tag_to_fqns.setdefault(tag, set()).add(fqn)
        for fqn in _collect_catalog_fqns(self.target_catalog):
            bp = _load_parsed_blueprint(fqn, self.parsed_dir, self._bp_cache)
            tags = _collect_emitted_tags(bp)
            if tags:
                self._tgt_fqn_to_tags[fqn] = tags

    def _get_refs(self, shared_fqn: str) -> dict[str, tuple[set[str], set[str]]]:
        if shared_fqn not in self._refs_cache:
            bp = _load_parsed_blueprint(shared_fqn, self.parsed_dir, self._bp_cache)
            self._refs_cache[shared_fqn] = _shared_blueprint_effect_refs(bp)
        return self._refs_cache[shared_fqn]

    def match(self, shared_fqn: str, src_name: str, candidates: list[dict[str, Any]]) -> str | None:
        if self.parsed_dir is None:
            return None
        refs = self._get_refs(shared_fqn)
        src_entry = refs.get(src_name)
        if not src_entry:
            return None
        src_trig_tags, src_cond_specs = src_entry

        mirrored_cond_specs = {
            mir
            for spec in src_cond_specs
            if (mir := self.mirror_index.translate_fqn(spec, self.target_faction)) != spec
        }

        mirrored_trig_tags: set[str] = set()
        if src_trig_tags:
            self._ensure_tag_index()
            for tag in src_trig_tags:
                for emitter_fqn in self._src_tag_to_fqns.get(tag, ()):
                    if emitter_fqn == shared_fqn:
                        continue
                    tgt_fqn = self.mirror_index.translate_fqn(emitter_fqn, self.target_faction)
                    if tgt_fqn and tgt_fqn != emitter_fqn:
                        mirrored_trig_tags.update(self._tgt_fqn_to_tags.get(tgt_fqn, ()))

        if not mirrored_cond_specs and not mirrored_trig_tags:
            return None

        best_name: str | None = None
        best_hits = 0
        tied = False
        for cand in candidates:
            cand_name = str(cand.get("name") or "").strip()
            if not cand_name or cand_name == src_name:
                continue
            cand_entry = refs.get(cand_name)
            if not cand_entry:
                continue
            cand_trig_tags, cand_cond_specs = cand_entry
            hits = len(mirrored_cond_specs & cand_cond_specs) + len(mirrored_trig_tags & cand_trig_tags)
            if hits > best_hits:
                best_hits = hits
                best_name = cand_name
                tied = False
            elif hits == best_hits and hits > 0:
                tied = True

        return best_name if (best_name is not None and not tied) else None


def _pair_named_items(
    source_items: list[dict[str, Any]],
    target_items: list[dict[str, Any]],
    mirror_index: MirrorIndex,
    target_faction: str | None,
    *,
    kind: str,
    shared_resolver: _SharedBlueprintResolver | None = None,
) -> dict[str, str]:
    """Pairs source buff/debuff/proc names to target names via their mirrored ``source_fqn``."""
    tgt_by_src_fqn: dict[str, list[dict[str, Any]]] = {}
    for item in target_items:
        src_fqn = str(item.get("source_fqn") or "").strip()
        if src_fqn:
            tgt_by_src_fqn.setdefault(src_fqn, []).append(item)

    mapping: dict[str, str] = {}
    for src in source_items:
        src_name = str(src.get("name") or "").strip()
        src_fqn = str(src.get("source_fqn") or "").strip()
        if not src_name or not src_fqn:
            continue

        mirrored_src_fqn = mirror_index.translate_fqn(src_fqn, target_faction)
        candidates = tgt_by_src_fqn.get(mirrored_src_fqn, [])
        if not candidates:
            continue

        if len(candidates) == 1:
            mapping[src_name] = str(candidates[0].get("name") or src_name)
            continue

        # For shared blueprints (e.g. cross-faction tacticals or shared abilities like Take Cover)
        # that contain both factions' effects, pair via each effect's calling-branch trigger/condition refs.
        if shared_resolver is not None and src_fqn == mirrored_src_fqn:
            resolved = shared_resolver.match(src_fqn, src_name, candidates)
            if resolved:
                mapping[src_name] = resolved
                continue

        # Disambiguate when one ability/passive produces multiple buffs, debuffs, or procs.
        best_cand = None
        best_score = -1
        tied = False
        translated_name = mirror_index.translate_name(src_name, target_faction)
        src_matches_parent = src_name == str(src.get("source_name") or "").strip()

        for cand in candidates:
            score = 0
            cand_name = str(cand.get("name") or "").strip()
            if translated_name and cand_name == translated_name:
                score += 100
            if src_matches_parent and cand_name == str(cand.get("source_name") or "").strip():
                score += 20
            if kind in ("buff", "debuff"):
                if src.get("max_stacks") == cand.get("max_stacks"):
                    score += 10
                if abs(float(src.get("duration") or 0.0) - float(cand.get("duration") or 0.0)) < 1e-6:
                    score += 10
                if kind == "debuff" and bool(src.get("is_dot")) == bool(cand.get("is_dot")):
                    score += 10
            elif kind == "proc":
                if src.get("kind") == cand.get("kind"):
                    score += 10
                if abs(float(src.get("icd") or 0.0) - float(cand.get("icd") or 0.0)) < 1e-6:
                    score += 10

            if score > best_score:
                best_score = score
                best_cand = cand
                tied = False
            elif score == best_score:
                tied = True

        if best_cand is not None and not tied:
            mapping[src_name] = str(best_cand.get("name") or src_name)
        elif translated_name and any(str(c.get("name") or "").strip() == translated_name for c in candidates):
            mapping[src_name] = translated_name

    return mapping


def build_loadout_mirror_maps(
    source_catalog: dict[str, Any],
    target_catalog: dict[str, Any],
    mirror_index: MirrorIndex,
    target_faction: str | None = None,
    parsed_dir: Path | None = None,
) -> dict[str, Any]:
    """Builds slug, ability-name, buff-name, debuff-name, and proc-name translation maps."""
    tgt_abilities_by_fqn = {
        str(a.get("fqn") or ""): a for a in (target_catalog.get("abilities") or []) if a.get("fqn")
    }
    tgt_slugs = {str(a.get("slug") or "") for a in (target_catalog.get("abilities") or []) if a.get("slug")}

    ability_slug_map: dict[str, str] = {}
    ability_name_map: dict[str, str] = {}

    for src_abl in source_catalog.get("abilities") or []:
        src_fqn = str(src_abl.get("fqn") or "")
        src_slug = str(src_abl.get("slug") or "")
        src_name = str(src_abl.get("name") or "")
        tgt_fqn = mirror_index.translate_fqn(src_fqn, target_faction)
        tgt_abl = tgt_abilities_by_fqn.get(tgt_fqn)
        if tgt_abl:
            if src_slug and tgt_abl.get("slug"):
                ability_slug_map[src_slug] = str(tgt_abl["slug"])
            if src_name and tgt_abl.get("name"):
                ability_name_map[src_name] = str(tgt_abl["name"])

    shared_resolver = (
        _SharedBlueprintResolver(source_catalog, target_catalog, mirror_index, target_faction, parsed_dir)
        if parsed_dir is not None
        else None
    )

    buff_name_map = _pair_named_items(
        source_catalog.get("caster_buffs") or [],
        target_catalog.get("caster_buffs") or [],
        mirror_index,
        target_faction,
        kind="buff",
        shared_resolver=shared_resolver,
    )
    debuff_name_map = _pair_named_items(
        source_catalog.get("target_debuffs") or [],
        target_catalog.get("target_debuffs") or [],
        mirror_index,
        target_faction,
        kind="debuff",
        shared_resolver=shared_resolver,
    )
    proc_name_map = _pair_named_items(
        source_catalog.get("procs") or [],
        target_catalog.get("procs") or [],
        mirror_index,
        target_faction,
        kind="proc",
        shared_resolver=shared_resolver,
    )

    return {
        "ability_slug_map": ability_slug_map,
        "ability_name_map": ability_name_map,
        "target_slugs": tgt_slugs,
        "target_buffs": {str(b.get("name") or "") for b in (target_catalog.get("caster_buffs") or [])},
        "target_debuffs": {str(d.get("name") or "") for d in (target_catalog.get("target_debuffs") or [])},
        "target_procs": {str(p.get("name") or "") for p in (target_catalog.get("procs") or [])},
        "target_ability_names": {str(a.get("name") or "") for a in (target_catalog.get("abilities") or [])},
        "buff_name_map": buff_name_map,
        "debuff_name_map": debuff_name_map,
        "proc_name_map": proc_name_map,
    }


def _translate_named_value(
    val: Any,
    primary_map: dict[str, str],
    valid_targets: set[str],
    mirror_index: MirrorIndex,
    target_faction: str | None,
    warnings: list[str],
    context: str,
) -> Any:
    if isinstance(val, list):
        return [
            _translate_named_value(v, primary_map, valid_targets, mirror_index, target_faction, warnings, context)
            for v in val
        ]
    if not isinstance(val, str) or not val.strip():
        return val
    name = val.strip()
    if name in primary_map:
        return primary_map[name]
    fallback = mirror_index.translate_name(name, target_faction)
    if fallback and (not valid_targets or fallback in valid_targets):
        return fallback
    if name in valid_targets:
        return name
    if fallback:
        return fallback
    warnings.append(f"Unmapped {context}: {name!r}")
    return val


def _mirror_rules(
    rules: Any,
    maps: dict[str, Any],
    mirror_index: MirrorIndex,
    target_faction: str | None,
    warnings: list[str],
) -> Any:
    if not isinstance(rules, dict):
        return copy.deepcopy(rules)

    out: dict[str, Any] = {}
    for key, val in rules.items():
        if key in ("all", "any") and isinstance(val, list):
            out[key] = [_mirror_rules(item, maps, mirror_index, target_faction, warnings) for item in val]
        elif key == "not" and isinstance(val, dict):
            out[key] = _mirror_rules(val, maps, mirror_index, target_faction, warnings)
        elif key in ("caster_has_buff", "caster_does_not_have_buff"):
            out[key] = _translate_named_value(
                val, maps["buff_name_map"], maps["target_buffs"], mirror_index, target_faction, warnings, key
            )
        elif key in ("target_has_debuff", "target_doesnt_have_debuff"):
            out[key] = _translate_named_value(
                val, maps["debuff_name_map"], maps["target_debuffs"], mirror_index, target_faction, warnings, key
            )
        elif key in ("caster_buff_stacks", "caster_buff_remaining", "target_debuff_stacks", "target_debuff_remaining"):
            is_target = key.startswith("target_")
            p_map = maps["debuff_name_map"] if is_target else maps["buff_name_map"]
            valid = maps["target_debuffs"] if is_target else maps["target_buffs"]
            if isinstance(val, dict):
                cloned = copy.deepcopy(val)
                for name_field in ("name", "buff", "debuff"):
                    if name_field in cloned and isinstance(cloned[name_field], str):
                        cloned[name_field] = _translate_named_value(
                            cloned[name_field], p_map, valid, mirror_index, target_faction, warnings, key
                        )
                out[key] = cloned
            elif isinstance(val, list) and val:
                cloned_list = list(val)
                cloned_list[0] = _translate_named_value(
                    cloned_list[0], p_map, valid, mirror_index, target_faction, warnings, key
                )
                out[key] = cloned_list
            else:
                out[key] = copy.deepcopy(val)
        elif key in ("target_hp_pct", "target_hp_below_pct", "target_hp_above_pct") and isinstance(val, dict):
            cloned = copy.deepcopy(val)
            if cloned.get("bypass_if_buff_active"):
                cloned["bypass_if_buff_active"] = _translate_named_value(
                    cloned["bypass_if_buff_active"],
                    maps["buff_name_map"],
                    maps["target_buffs"],
                    mirror_index,
                    target_faction,
                    warnings,
                    f"{key}.bypass_if_buff_active",
                )
            out[key] = cloned
        elif key in ("proc_cooldown", "proc_cooldown_above"):
            if isinstance(val, dict) and isinstance(val.get("name"), str):
                cloned = copy.deepcopy(val)
                combined_proc_map = {**maps["buff_name_map"], **maps["proc_name_map"]}
                combined_valid = maps["target_procs"] | maps["target_buffs"]
                cloned["name"] = _translate_named_value(
                    cloned["name"], combined_proc_map, combined_valid, mirror_index, target_faction, warnings, key
                )
                out[key] = cloned
            else:
                out[key] = copy.deepcopy(val)
        elif key in ("ability_cooldown", "ability_cooldown_under", "ability_cooldown_above", "ability_charges"):
            if isinstance(val, dict) and isinstance(val.get("name"), str):
                cloned = copy.deepcopy(val)
                combined_abl_map = {**maps["ability_slug_map"], **maps["ability_name_map"]}
                combined_valid = maps["target_ability_names"] | maps["target_slugs"]
                cloned["name"] = _translate_named_value(
                    cloned["name"], combined_abl_map, combined_valid, mirror_index, target_faction, warnings, key
                )
                out[key] = cloned
            else:
                out[key] = copy.deepcopy(val)
        else:
            out[key] = copy.deepcopy(val)

    return out


def _translate_ability_slug(
    ability_id: str,
    maps: dict[str, Any],
    mirror_index: MirrorIndex,
    target_faction: str | None,
    warnings: list[str],
) -> str:
    if not ability_id:
        return ability_id
    if ability_id.startswith(("abl.", "tal.")):
        translated = mirror_index.translate_fqn(ability_id, target_faction)
        if translated != ability_id:
            return translated
        warnings.append(f"Unmapped ability_id: {ability_id!r}")
        return ability_id
    if ability_id in maps["ability_slug_map"]:
        return maps["ability_slug_map"][ability_id]
    if ability_id in maps["target_slugs"]:
        return ability_id

    # Fallback: try matching by slugified rep_name / imp_name in mirrors.json.
    src_names = mirror_index.rep_to_imp_name if target_faction == "imp" else mirror_index.imp_to_rep_name
    for src_name, tgt_name in src_names.items():
        if ability_name_to_slug(src_name) == ability_id:
            cand_slug = ability_name_to_slug(tgt_name)
            if not maps["target_slugs"] or cand_slug in maps["target_slugs"]:
                return cand_slug
            return cand_slug

    warnings.append(f"Unmapped ability_id: {ability_id!r}")
    return ability_id


def _mirror_step_list(
    steps: list[Any],
    maps: dict[str, Any],
    mirror_index: MirrorIndex,
    target_faction: str | None,
    warnings: list[str],
) -> list[Any]:
    out: list[Any] = []
    for step in steps:
        if not isinstance(step, dict):
            out.append(copy.deepcopy(step))
            continue
        cloned = copy.deepcopy(step)
        if "ability_id" in cloned and isinstance(cloned["ability_id"], str):
            cloned["ability_id"] = _translate_ability_slug(
                cloned["ability_id"], maps, mirror_index, target_faction, warnings
            )
        if isinstance(cloned.get("used"), str):  # block entry marker
            cloned["used"] = _translate_ability_slug(cloned["used"], maps, mirror_index, target_faction, warnings)
        if "rules" in cloned and isinstance(cloned["rules"], dict):
            cloned["rules"] = _mirror_rules(cloned["rules"], maps, mirror_index, target_faction, warnings)
        for policy_key in ("clip", "stop"):
            if isinstance(cloned.get(policy_key), dict) and isinstance(cloned[policy_key].get("rules"), dict):
                cloned[policy_key]["rules"] = _mirror_rules(
                    cloned[policy_key]["rules"], maps, mirror_index, target_faction, warnings
                )
        if isinstance(cloned.get("pool"), list):
            new_pool = []
            for opt in cloned["pool"]:
                if not isinstance(opt, dict):
                    new_pool.append(copy.deepcopy(opt))
                    continue
                opt_copy = copy.deepcopy(opt)
                if isinstance(opt_copy.get("ability_id"), str):
                    opt_copy["ability_id"] = _translate_ability_slug(
                        opt_copy["ability_id"], maps, mirror_index, target_faction, warnings
                    )
                if isinstance(opt_copy.get("rules"), dict):
                    opt_copy["rules"] = _mirror_rules(
                        opt_copy["rules"], maps, mirror_index, target_faction, warnings
                    )
                for policy_key in ("clip", "stop"):
                    if isinstance(opt_copy.get(policy_key), dict) and isinstance(opt_copy[policy_key].get("rules"), dict):
                        opt_copy[policy_key]["rules"] = _mirror_rules(
                            opt_copy[policy_key]["rules"], maps, mirror_index, target_faction, warnings
                        )
                new_pool.append(opt_copy)
            cloned["pool"] = new_pool
        out.append(cloned)
    return out


def mirror_rotation_data(
    rotation_data: Any,
    maps: dict[str, Any],
    mirror_index: MirrorIndex,
    target_faction: str | None = None,
    source_label: str | None = None,
) -> MirrorResult:
    """Translates a rotation JSON payload (list or dict) to the mirrored discipline."""
    warnings: list[str] = []

    if isinstance(rotation_data, list):
        return MirrorResult(
            data=_mirror_step_list(rotation_data, maps, mirror_index, target_faction, warnings),
            warnings=warnings,
        )

    if not isinstance(rotation_data, dict):
        return MirrorResult(data=copy.deepcopy(rotation_data), warnings=warnings)

    out = copy.deepcopy(rotation_data)
    if source_label:
        out[MIRRORED_FROM_KEY] = source_label
    else:
        out.pop(MIRRORED_FROM_KEY, None)

    if isinstance(out.get("pre_combat"), list):
        new_pre = []
        for entry in out["pre_combat"]:
            if not isinstance(entry, dict):
                new_pre.append(copy.deepcopy(entry))
                continue
            e = copy.deepcopy(entry)
            if isinstance(e.get("ability"), str):
                e["ability"] = _translate_ability_slug(
                    e["ability"], maps, mirror_index, target_faction, warnings
                )
            if isinstance(e.get("swap_tactical"), str):
                e["swap_tactical"] = mirror_index.translate_fqn(e["swap_tactical"], target_faction)
            if isinstance(e.get("rules"), dict):
                e["rules"] = _mirror_rules(e["rules"], maps, mirror_index, target_faction, warnings)
            if isinstance(e.get("wait_until"), dict):
                e["wait_until"] = _mirror_rules(e["wait_until"], maps, mirror_index, target_faction, warnings)
            new_pre.append(e)
        out["pre_combat"] = new_pre

    if isinstance(out.get("pull_conditions"), dict):
        out["pull_conditions"] = _mirror_rules(
            out["pull_conditions"], maps, mirror_index, target_faction, warnings
        )

    for seq_key in ("sequence", "steps"):
        if isinstance(out.get(seq_key), list):
            out[seq_key] = _mirror_step_list(
                out[seq_key], maps, mirror_index, target_faction, warnings
            )

    if isinstance(out.get("weave"), list):
        out["weave"] = _mirror_step_list(out["weave"], maps, mirror_index, target_faction, warnings)

    for block in out.get("blocks") or []:
        block["steps"] = _mirror_step_list(block.get("steps") or [], maps, mirror_index, target_faction, warnings)
        if isinstance(block.get("leave"), dict):
            block["leave"] = _mirror_step_list([block["leave"]], maps, mirror_index, target_faction, warnings)[0]

    # Deduplicate warnings while preserving order.
    dedup_warnings = list(dict.fromkeys(warnings))
    return MirrorResult(data=out, warnings=dedup_warnings)


def _replace_term_case_preserving(text: str, old: str, new: str) -> str:
    """Case-insensitive replacement of ``old`` (spaced or underscored) with ``new``."""
    if not old or not new or old.lower() == new.lower():
        return text
    # Match both "Dirty Fighting" and "Dirty_Fighting" (or "dirty-fighting")
    sep_pat = re.escape(old).replace(r"\ ", r"[\s_-]+")
    def _sub(match: re.Match) -> str:
        matched = match.group(0)
        if "_" in matched:
            rep = new.replace(" ", "_")
        elif "-" in matched:
            rep = new.replace(" ", "-")
        else:
            rep = new
        if matched.islower():
            return rep.lower()
        if matched.isupper():
            return rep.upper()
        return rep
    return re.sub(sep_pat, _sub, text, flags=re.IGNORECASE)


def mirror_filename(
    filename: str,
    source_class: str = "",
    source_spec: str = "",
    target_class: str = "",
    target_spec: str = "",
    *,
    default_stem: str = "",
) -> str:
    """Translates class/spec names inside a config or rotation filename (e.g. Annihilation_Rot.json -> Watchman_Rot.json)."""
    base = Path(str(filename or "")).name
    if not base:
        base = f"{default_stem or target_spec or 'Mirrored'}.json"
    stem = Path(base).stem
    suffix = Path(base).suffix or ".json"

    out_stem = stem
    if source_spec and target_spec:
        out_stem = _replace_term_case_preserving(out_stem, source_spec, target_spec)
    if source_class and target_class:
        out_stem = _replace_term_case_preserving(out_stem, source_class, target_class)

    if out_stem == stem and default_stem and stem.lower() in ("custom_config", "customrotation", "config"):
        out_stem = default_stem
    return f"{out_stem}{suffix}"


def mirror_rotation_path(
    source_rotation_path: str,
    target_class_folder: str,
    target_spec_folder: str,
    *,
    source_class: str = "",
    source_spec: str = "",
    target_class: str = "",
    target_spec: str = "",
) -> str:
    """Computes the mirrored rotation path under ``data/rotations/[custom/]<class>/<spec>/<mirrored_filename>``."""
    norm = str(source_rotation_path).replace("\\", "/")
    parts = [p for p in norm.split("/") if p]
    raw_filename = parts[-1] if parts else "rotation.json"
    filename = mirror_filename(
        raw_filename,
        source_class=source_class,
        source_spec=source_spec,
        target_class=target_class,
        target_spec=target_spec,
    )
    is_custom = "custom" in [p.lower() for p in parts]
    if is_custom:
        return f"data/rotations/custom/{target_class_folder}/{target_spec_folder}/{filename}"
    return f"data/rotations/{target_class_folder}/{target_spec_folder}/{filename}"


# Combat Style -> (main_hand_weapon, off_hand_weapon). None means non-weapon offhand (Focus/Generator/Shield/etc.).
CLASS_WEAPONS: dict[str, tuple[str, str | None]] = {
    "juggernaut": ("lightsaber", None),
    "guardian": ("lightsaber", None),
    "marauder": ("lightsaber", "lightsaber"),
    "sentinel": ("lightsaber", "lightsaber"),
    "assassin": ("polesaber", None),
    "shadow": ("polesaber", None),
    "sorcerer": ("lightsaber", None),
    "sage": ("lightsaber", None),
    "mercenary": ("blaster", "blaster"),
    "commando": ("cannon", None),
    "sniper": ("rifle_sniper", None),
    "gunslinger": ("blaster", "blaster"),
    "operative": ("rifle", None),
    "scoundrel": ("blaster", None),
    "powertech": ("blaster", None),
    "vanguard": ("rifle", None),
    "specialist": ("rifle", None),
}


def load_weapon_damage_table(env: str = "live", root: Path = SWTORSIM_ROOT) -> dict[str, dict[str, dict[str, int]]]:
    """Loads ``by_rating`` from ``data/extractor/<env>/weapon_damage.json`` if present, else {}."""
    path = root / "data" / "extractor" / env / "weapon_damage.json"
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        by_rating = raw.get("by_rating")
        return by_rating if isinstance(by_rating, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def mirror_weapon_damage(
    out: dict[str, Any],
    src_class: str,
    tgt_class: str,
    by_rating: dict[str, dict[str, dict[str, int]]],
) -> list[str]:
    """Translates ``main_hand`` and ``off_hand`` damage when mirroring between classes with different weapons."""
    src_pair = CLASS_WEAPONS.get(src_class.strip().lower())
    tgt_pair = CLASS_WEAPONS.get(tgt_class.strip().lower())
    if not src_pair or not tgt_pair or src_pair == tgt_pair:
        return []

    src_mh, _src_oh = src_pair
    tgt_mh, tgt_oh = tgt_pair
    mh = out.get("main_hand")
    if not isinstance(mh, dict) or mh.get("min") is None or mh.get("max") is None:
        return []

    try:
        mh_min = int(round(float(mh["min"])))
        mh_max = int(round(float(mh["max"])))
    except (TypeError, ValueError):
        return []

    matched_rating: str | None = None
    for rating, weapons in by_rating.items():
        w = weapons.get(src_mh)
        if w and int(w.get("min", -1)) == mh_min and int(w.get("max", -1)) == mh_max:
            matched_rating = rating
            break

    if not matched_rating:
        return [
            f"Weapon damage ({mh_min}-{mh_max} for {src_mh}) did not match an extracted item rating; "
            f"main_hand/off_hand were not adjusted for {tgt_class}."
        ]

    tgt_weapons = by_rating.get(matched_rating, {})
    tgt_mh_dmg = tgt_weapons.get(tgt_mh)
    if not tgt_mh_dmg:
        return [
            f"No extracted {tgt_mh} weapon damage found at item rating {matched_rating} for {tgt_class}."
        ]

    out["main_hand"] = {"min": int(tgt_mh_dmg["min"]), "max": int(tgt_mh_dmg["max"])}
    if tgt_oh is not None:
        tgt_oh_dmg = tgt_weapons.get(tgt_oh)
        if tgt_oh_dmg:
            out["off_hand"] = {"min": int(tgt_oh_dmg["min"]), "max": int(tgt_oh_dmg["max"])}
        else:
            out["off_hand"] = {"min": 0, "max": 0}
            return [f"No extracted {tgt_oh} off-hand damage found at item rating {matched_rating} for {tgt_class}."]
    else:
        out["off_hand"] = {"min": 0, "max": 0}
    return []


def mirror_run_config_data(
    config_data: dict[str, Any],
    mirror_index: MirrorIndex,
    root: Path = SWTORSIM_ROOT,
    source_label: str | None = None,
) -> tuple[MirrorResult, dict[str, Any]]:
    """Mirrors a RunConfig dict and returns ``(MirrorResult(data=mirrored_config, warnings=...), context)``.

    The ``context`` dict carries ``source_catalog``, ``target_catalog``, ``target_faction``,
    ``target_class_folder``, ``target_spec_folder``, and ``maps`` for mirroring the linked rotation.
    """
    env = str(config_data.get("environment") or "live").strip().lower()
    src_spec_path = resolve_env_extractor_path(str(config_data.get("spec_path") or ""), env)
    tgt_spec_path, target_faction = build_mirror_spec_path(src_spec_path, env=env)
    tgt_cls_folder, tgt_spec_folder = parse_discipline_rel(tgt_spec_path)

    src_spec_file = root / src_spec_path
    tgt_spec_file = root / tgt_spec_path
    src_spec_data = load_json_file(str(src_spec_file))
    tgt_spec_data = load_json_file(str(tgt_spec_file))

    src_choices = config_data.get("choices") or {}
    tgt_choices, warnings = mirror_choices(
        src_spec_data, tgt_spec_data, src_choices, mirror_index, target_faction=target_faction
    )

    src_tactical = str(config_data.get("tactical_fqn") or "")
    tgt_tactical = mirror_index.translate_fqn(src_tactical, target_faction) if src_tactical else ""
    src_legendaries = list(config_data.get("legendary_fqns") or [])
    tgt_legendaries = [mirror_index.translate_fqn(f, target_faction) for f in src_legendaries]
    src_relics = list(config_data.get("relic_fqns") or [])
    tgt_relics = [mirror_index.translate_fqn(f, target_faction) for f in src_relics]

    parsed_dir = root / "data" / "extractor" / env / "parsed"
    src_catalog = discover_loadout_catalog(
        src_spec_path,
        src_choices,
        tactical_fqn=src_tactical,
        legendary_fqns=src_legendaries,
        relic_fqns=src_relics,
        parsed_dir=parsed_dir,
        env=env,
    )
    tgt_catalog = discover_loadout_catalog(
        tgt_spec_path,
        tgt_choices,
        tactical_fqn=tgt_tactical,
        legendary_fqns=tgt_legendaries,
        relic_fqns=tgt_relics,
        parsed_dir=parsed_dir,
        env=env,
    )
    maps = build_loadout_mirror_maps(
        src_catalog, tgt_catalog, mirror_index, target_faction=target_faction, parsed_dir=parsed_dir
    )

    src_cls_name = str(src_spec_data.get("tab_name") or "")
    src_spec_name = str(src_spec_data.get("package_name") or "")
    tgt_cls_name = str(tgt_spec_data.get("tab_name") or tgt_cls_folder.title())
    tgt_spec_name = str(tgt_spec_data.get("package_name") or tgt_spec_folder.title())

    out = copy.deepcopy(config_data)
    out["class"] = tgt_cls_name
    out["spec"] = tgt_spec_name
    out["spec_path"] = tgt_spec_path
    out["choices"] = tgt_choices
    src_cls_folder, _ = parse_discipline_rel(src_spec_path)
    weapon_table = load_weapon_damage_table(env=env, root=root)
    warnings.extend(mirror_weapon_damage(out, src_cls_folder, tgt_cls_folder, weapon_table))
    if "tactical_fqn" in out:
        out["tactical_fqn"] = tgt_tactical
    if "legendary_fqns" in out:
        out["legendary_fqns"] = tgt_legendaries
    if "relic_fqns" in out:
        out["relic_fqns"] = tgt_relics
    if out.get("rotation_path"):
        out["rotation_path"] = mirror_rotation_path(
            str(out["rotation_path"]),
            tgt_cls_folder,
            tgt_spec_folder,
            source_class=src_cls_name,
            source_spec=src_spec_name,
            target_class=tgt_cls_name,
            target_spec=tgt_spec_name,
        )
    if source_label:
        out[MIRRORED_FROM_KEY] = source_label
    else:
        out.pop(MIRRORED_FROM_KEY, None)

    context = {
        "source_catalog": src_catalog,
        "target_catalog": tgt_catalog,
        "target_faction": target_faction,
        "target_class_folder": tgt_cls_folder,
        "target_spec_folder": tgt_spec_folder,
        "maps": maps,
    }
    return MirrorResult(data=out, warnings=warnings), context
