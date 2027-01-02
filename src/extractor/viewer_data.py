"""Game node viewer data: one local database per game version, and the lookups the viewer page needs.

`build_database` reads the game archives once (nodes, strings, the combat graph, what each discipline loads) into a
single SQLite file; `ViewerData` answers from that file and decodes any other node on demand. The simulator does not
use this database.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
from collections import Counter, OrderedDict
from pathlib import Path
from typing import Any, Callable, Iterable

from extractor.abilities import _build_ability_payload, build_id_to_fqn
from extractor.bkt import BucketNodeEntry, extract_node_payload, list_node_entries, normalize_node_payload, parse_bucket_names_from_info
from extractor.config import (
    ABILITY_REPLACEMENT_NODE_ID,
    ALWAYS_EXTRACTED_ABILITY_FQNS,
    DATA_DIR,
    DEFAULT_ITEM_RATING,
    ITEM_FQN_PREFIXES,
    LOC_ENGLISH_KEY,
    LOC_STR_BUCKET_FIELD,
    LOC_STR_ID_FIELD,
    ORIGIN_STORIES,
)
from extractor.disciplines import (
    _EXCLUDED_ABILITY_PREFIXES,
    _apc_bases_from_discipline_apc,
    _build_discipline_payload,
    _build_skill_tree,
    _entries_from_apc_list_field,
    _field_value,
    _find_replacement_record,
    _first_field_value,
    _lookup_list_to_dict,
    _replacements_for_apcs,
)
from extractor.dump import _collect_edges
from extractor.extract import is_relevant_path
from extractor.gear import _equip_ability_fqn, _item_name
from extractor.gom.client_gom import parse_client_gom
from extractor.gom.gom import GomLookup, parse_gom_js
from extractor.graph import (
    BucketStore,
    NodeIndexEntry,
    NodeRecord,
    discover_adrenal_ability_nodes,
    discover_apc_base_nodes,
    discover_dis_nodes,
    discover_fqn_prefix_nodes,
    discover_item_ability_nodes,
    discover_scaled_relic_ability_nodes,
    resolve_fields,
    traverse_combat_graph,
)
from extractor.hashlist import load_hash_dictionary
from extractor.ids import u64_str
from extractor.mod_stats import decode_stat_name
from extractor.myp_archive import discover_archives, iter_archive_files
from extractor.node import ParsedNode, parse_node_fields
from extractor.stable_ids import TagResolver, parse_tag_hashes
from extractor.standard_rating import load_standard_rating_table, standard_rating_for_item_rating
from extractor.stb import StringTable
from extractor.strings import StringResolver
from extractor.talents import _build_talent_payload
from extractor.viewer_bosses import (
    ARMOR,
    DIFFICULTY,
    MINOR,
    MODES,
    accuracy_of,
    adds_of_folder,
    always_accurate,
    OUR_NAMES,
    answer,
    attack_parts,
    casters_of,
    fired_by,
    fight_of,
    fight_of_npc,
    fight_title,
    hidden_folder,
    folded,
    for_a_while,
    in_all,
    is_dcd,
    is_leftover,
    is_minor,
    lair_folder,
    lasting,
    modes_of,
    most,
    npc_modes,
    one_name,
    operation_in,
    rules,
    protections,
    reaches_others,
    set_off_part,
    without_difficulty,
    words,
    tag_givers,
    more_stacks, with_givers, with_more_stacks,
    worth_listing,
)
from extractor.viewer_attacks import saved_plan
from extractor.viewer_fights import fight_plan, plain
from extractor.viewer_story import Story, handed_on, story
from extractor.viewer_tags import counted, is_tag, tag_index
from extractor.viewer_effects import (
    DAMAGE_TYPES,
    Known,
    Stat,
    always_on,
    asked_abilities,
    asks_whether_you_have,
    buff_as_ability,
    description_numbers,
    text_condition,
    effect_holders,
    changes,
    checks_effect,
    cooldowns,
    for_discipline,
    hits,
    missing_targets,
    reach,
    read_stat_table,
    requirements,
    results,
    settled,
    switched_places,
    tag_names,
    with_and_without,
)

SCHEMA_VERSION = "1"
BOSS_RANKS = {6: 2, 5: 1, 9: 1, 10: 1, 11: 1}  # cbtToughnessEnum: boss_raid first, then boss_1 to boss_4
_RAID_BOSS_NPCS, _RAID_BOSS_NAME = "4611686093228169994", "4611686085827061597"  # fields inside phsRaidBossInfoList
NAME_LISTS = ("hashes.bin", "gom.js", "fnv1a64.js")

# The class labels the game itself uses inside item FQNs (`abl.itm.tactical.sow.inq_con.sin_shad...`).
_ORIGIN_LABELS = {
    "sith_inquisitor": ("inq_con",), "jedi_consular": ("inq_con",),
    "sith_warrior": ("war_kni",), "jedi_knight": ("war_kni",),
    "agent": ("age_smu",), "smuggler": ("age_smu",),
    "bounty_hunter": ("bh_tr", "bou_tro"), "trooper": ("bh_tr", "bou_tro"),
}
_STYLE_LABELS = (
    (("assassin", "shadow"), ("sin_shad",)),
    (("sorcerer", "sage"), ("sorc_sage",)),
    (("marauder", "sentinel"), ("mar_sen",)),
    (("juggernaut", "guardian"), ("jug_gua", "jug_guar")),
    (("mercenary", "commando"), ("mer_com", "merc_com")),
    (("powertech", "specialist"), ("powertech", "pow_vang")),
    (("sniper", "gunslinger"), ("sni_gun",)),
    (("operative", "scoundrel"), ("op_sco", "ope_sco")),
)
_ALL_STYLE_LABELS = frozenset(label for _styles, labels in _STYLE_LABELS for label in labels)

_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE files (path TEXT PRIMARY KEY, data BLOB);
CREATE TABLE nodes (id TEXT PRIMARY KEY, fqn TEXT, class_id TEXT, class TEXT, bucket TEXT,
                    style INTEGER, bitset INTEGER, offset INTEGER, data_offset INTEGER, data_length INTEGER) WITHOUT ROWID;
CREATE TABLE payloads (fqn TEXT PRIMARY KEY, name TEXT, icon TEXT, kind TEXT, json TEXT);
CREATE TABLE refs (src TEXT, dst TEXT);
CREATE TABLE disciplines (fqn TEXT PRIMARY KEY, json TEXT);
"""


class _BlobStrings(StringResolver):
    """String tables read through a callable instead of from loose files."""

    def __init__(self, read: Callable[[str], bytes | None]):
        self._read = read
        self._tables: dict[str, StringTable | None] = {}

    def load_bucket(self, bucket_name: str) -> StringTable | None:
        bucket_name = self._STB_BUCKET_ALIASES.get(bucket_name, bucket_name)
        if bucket_name not in self._tables:
            data = self._read(f"str/{bucket_name}.stb") or self._read(f"str/{bucket_name.replace('.', '/')}.stb")
            self._tables[bucket_name] = StringTable(data) if data else None
        return self._tables[bucket_name]


class _MemoryStore(BucketStore):
    """BucketStore over buckets already in memory (database build)."""

    def __init__(self, files: dict[str, bytes]):
        super().__init__(Path("."))
        self._files = files

    def build_index(self, gom: GomLookup) -> None:
        for name in parse_bucket_names_from_info(self._files["buckets.info"]):
            data = self._files.get(f"buckets/{name}".lower())
            if data is None:
                continue
            for entry in list_node_entries(data, bucket_path=name):
                node_id = u64_str(entry.node_id)
                self._entries_by_id[node_id] = entry
                self.index[node_id] = NodeIndexEntry(
                    node_id=node_id,
                    fqn=entry.fqn,
                    base_class_id=u64_str(entry.base_class_id),
                    base_class_name=gom.class_name(entry.base_class_id),
                    bucket_path=name,
                    stream_style=entry.stream_style,
                    bitset=entry.bitset,
                    content_offset=entry.content_offset,
                )
                self.fqn_to_id[entry.fqn] = node_id

    def get_payload(self, node_id: str) -> bytes:
        entry = self._entries_by_id[node_id]
        return extract_node_payload(self._files[f"buckets/{entry.bucket_path}".lower()], entry)


def _short_path(path: str) -> str | None:
    """Archive path -> key in the `files` table."""
    norm = path.replace("\\", "/").lower()
    if norm.endswith("/buckets.info"):
        return "buckets.info"
    if norm.endswith("/client.gom"):
        return "client.gom"
    if "/systemgenerated/buckets/" in norm:
        return "buckets/" + norm.rsplit("/", 1)[-1]
    if "/en-us/str/" in norm:
        return "str/" + norm.split("/en-us/str/", 1)[1]
    return None


def _archive_signature(archives: list[Path]) -> dict[str, list[int]]:
    result = {}
    for path in archives:
        stat = path.stat()
        result[path.name] = [stat.st_size, int(stat.st_mtime)]
    return result


def _apc_entries(record: NodeRecord | None) -> list[str]:
    entries: list[str] = []
    for name in ("ablPackageAbilitiesList", "ablPackageTalentsList"):
        for entry in _entries_from_apc_list_field(_field_value(record, name)) if record else []:
            if entry not in entries:
                entries.append(entry)
    return entries


def gear_scope(fqn: str, origin: str, style: str) -> str | None:
    """'class' or 'any' when an implant / tactical can belong to this combat style, None when it is another's."""
    parts = fqn.split(".")
    if "generic" in parts:
        return "any"
    if not any(label in parts for label in _ORIGIN_LABELS.get(origin, ())):
        return None
    own = next((labels for styles, labels in _STYLE_LABELS if style in styles), ())
    named = [part for part in parts if part in _ALL_STYLE_LABELS]
    return "class" if not named or any(part in own for part in named) else None


def discipline_view(
    record: NodeRecord,
    records_by_fqn: dict[str, NodeRecord],
    replacement_record: NodeRecord | None,
    gear: dict[str, str],
) -> dict[str, Any]:
    """Everything a discipline loads, grouped by what adds it. Every entry says whether the character ends up with it.

    Statuses: `loaded`, `replaced` (always), `choice_replaced` (only when that tree choice is picked), `tree`
    (listed by a package but handed out by the skill tree), `class_only` (only the class package lists it; not given
    in game), `hidden` (weapon proficiency or legacy entry), `choice` (skill tree) and `gear`.
    """
    final = _build_discipline_payload(record, records_by_fqn, replacement_record)
    active = set(final["active_abilities"])
    discipline_apc = _field_value(record, "disDisciplinePackageIds")["list"][0]
    class_base, style_base = _apc_bases_from_discipline_apc(discipline_apc)
    mods_apc = _field_value(record, "disDisciplineUtilityPackageId")
    tree = _build_skill_tree(
        _lookup_list_to_dict(
            _first_field_value(record, "disDisciplineUtilityBitToUnlockedAsset", "disAbilitiesList")
        ),
        _first_field_value(
            record,
            "disDisciplineUnlockLevelToListOfUtilityChoices",
            "disDisciplineUnlockLevelToUtilityBits",
            "disLevelToAbilities",
        )
        or [],
    )
    tree_level = {fqn: level for level, picks in tree.items() for fqns in picks.values() for fqn in fqns}
    replaced_by: dict[str, list[str]] = {}
    for new, old in _replacements_for_apcs(replacement_record, (class_base, style_base, discipline_apc, mods_apc)):
        if new in active or new in tree_level:
            replaced_by.setdefault(old, []).append(new)
    elsewhere = set(_apc_entries(records_by_fqn.get(style_base))) | set(_apc_entries(records_by_fqn.get(discipline_apc)))

    def entry(fqn: str, source: str) -> dict[str, Any]:
        row: dict[str, Any] = {"fqn": fqn, "status": "loaded"}
        always = [new for new in replaced_by.get(fqn, []) if new in active]
        picks = [new for new in replaced_by.get(fqn, []) if new in tree_level]
        if fqn.startswith(_EXCLUDED_ABILITY_PREFIXES):
            row["status"] = "hidden"
        elif fqn in tree_level:
            row.update(status="tree", level=tree_level[fqn])
        elif always:
            row.update(status="replaced", by=always)
        elif source == class_base and fqn.startswith("abl.") and fqn not in elsewhere:
            row["status"] = "class_only"
        elif picks:
            row.update(status="choice_replaced", by=picks, level=tree_level[picks[0]])
        elif fqn not in active:
            row["status"] = "not_given"
        return row

    origin, style = discipline_apc.split(".")[1:3]
    dis_style = record.entry.fqn.split(".")[1]
    groups = [
        {"title": title, "source": source, "entries": [entry(f, source) for f in _apc_entries(records_by_fqn.get(source))]}
        for title, source in (
            (f"{final['package_name']} (discipline)", discipline_apc),
            (f"{final['tab_name']} (combat style)", style_base),
            (f"{origin.replace('_', ' ').title()} (class)", class_base),
        )
    ]
    groups.insert(1, {
        "title": "Skill tree",
        "source": record.entry.fqn,
        "entries": [
            {"fqn": fqn, "status": "choice", "level": level, "choice": choice}
            for level, picks in sorted(tree.items(), key=lambda item: int(item[0]))
            for choice, fqns in picks.items()
            for fqn in fqns
        ],
    })
    for scope, title in (("class", f"Implants and tacticals: {final['tab_name']}"), ("any", "Implants and tacticals: any class")):
        entries = [
            {"fqn": fqn, "status": "gear", "item": item}
            for item, fqn in sorted(gear.items())
            if gear_scope(fqn, origin, dis_style) == scope
        ]
        groups.append({"title": title, "source": None, "entries": entries})
    return {
        "fqn": record.entry.fqn,
        "style": final["tab_name"],
        "name": final["package_name"],
        "origin": origin,
        "groups": groups,
    }


def _gear_items(store: BucketStore, gom: GomLookup, strings: StringResolver) -> dict[str, str]:
    """Implant / tactical display name -> equip ability FQN."""
    items: dict[str, str] = {}
    seen: set[str] = set()
    for fqn in discover_fqn_prefix_nodes(store, ITEM_FQN_PREFIXES):
        node_id = store.fqn_to_id[fqn]
        if store.index[node_id].base_class_name != "itmItem":
            continue
        parsed = store.parse_node(node_id, gom)
        ability = _equip_ability_fqn(resolve_fields(parsed.fields, store, strings, gom))
        name = _item_name(strings, parsed.fields)
        if ability and name and ability not in seen:
            seen.add(ability)
            items[name] = ability
    return items


def payload_kind(payload: dict[str, Any]) -> str:
    return "talent" if payload["fqn"].startswith("tal.") else str(payload.get("type") or "ability")


def build_database(
    assets: Path,
    db_path: Path,
    *,
    names_dir: Path = DATA_DIR,
    pts: bool = False,
    log: Callable[[str], None] = print,
) -> None:
    """Read the game archives into a new database and swap it in when complete. Uses the saved name lists only."""
    missing = [name for name in NAME_LISTS if not (names_dir / name).exists()]
    if missing:
        raise FileNotFoundError(f"Missing name lists in {names_dir}: {', '.join(missing)}. Run run_extractor.py once.")
    started = time.time()

    def step(text: str) -> None:
        log(f"[INFO] {time.time() - started:5.0f}s  {text}")

    archives = discover_archives(assets, pts=pts)
    if not archives:
        raise FileNotFoundError(f"No .tor archives found under {assets}")
    step("Reading file names")
    wanted = {h: p for h, p in load_hash_dictionary(names_dir / "hashes.bin").items() if is_relevant_path(p)}
    step("Unpacking nodes and text from the game")
    files: dict[str, bytes] = {}
    for archive in archives:
        for path, data in iter_archive_files(archive, wanted, hash_filter=set(wanted)):
            key = _short_path(path)
            if key:
                files[key] = data
    if "buckets.info" not in files or "client.gom" not in files:
        raise RuntimeError("The game's node files were not found in the archives. The saved name lists may be outdated.")

    step("Indexing every node")
    gom = GomLookup(names=parse_gom_js(names_dir / "gom.js"), client_gom=parse_client_gom(files["client.gom"]))
    tags = parse_tag_hashes(names_dir / "fnv1a64.js")
    store = _MemoryStore(files)
    store.build_index(gom)
    strings = _BlobStrings(files.get)

    step(f"{len(store.index):,} nodes found. Following what every discipline loads")
    records = traverse_combat_graph(
        store, gom, strings,
        roots=discover_dis_nodes(store),
        additional_roots=[
            *discover_item_ability_nodes(store),
            *discover_scaled_relic_ability_nodes(store),
            *discover_adrenal_ability_nodes(store),
            *discover_apc_base_nodes(store, ORIGIN_STORIES),
            *ALWAYS_EXTRACTED_ABILITY_FQNS,
        ],
        additional_node_ids=[ABILITY_REPLACEMENT_NODE_ID],
        tag_resolver=TagResolver(tags),
    )
    by_fqn = {record.entry.fqn: record for record in records.values()}
    rating = standard_rating_for_item_rating(load_standard_rating_table(store, gom, strings), DEFAULT_ITEM_RATING)

    step(f"Decoding {len(records):,} combat nodes")
    id_to_fqn = build_id_to_fqn(records)
    payloads = []
    for record in records.values():
        if record.entry.base_class_name == "ablAbility":
            payload = _build_ability_payload(record, by_fqn, id_to_fqn=id_to_fqn, standard_rating=rating)
        elif record.entry.base_class_name == "talTalent":
            payload = _build_talent_payload(record)
        else:
            continue
        payloads.append((record.entry.fqn, payload.get("name"), payload.get("icon"), payload_kind(payload),
                         json.dumps(payload, ensure_ascii=False)))
    gear = _gear_items(store, gom, strings)
    replacement = _find_replacement_record(records)
    views = [
        discipline_view(record, by_fqn, replacement, gear)
        for fqn, record in sorted(by_fqn.items()) if fqn.startswith("dis.")
    ]

    step("Saving")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    new_path = db_path.with_name(db_path.name + ".new")
    new_path.unlink(missing_ok=True)
    db = sqlite3.connect(new_path)
    try:
        db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA cache_size=-200000;" + _SCHEMA)
        db.executemany("INSERT INTO files VALUES (?,?)", files.items())
        db.executemany(
            "INSERT INTO nodes VALUES (?,?,?,?,?,?,?,?,?,?)",
            ((e.node_id, e.fqn, e.base_class_id, e.base_class_name, e.bucket_path.lower(), e.stream_style, e.bitset,
              e.content_offset, raw.data_offset, raw.data_length)
             for e in sorted(store.index.values(), key=lambda e: e.node_id)  # in key order: far faster to insert
             for raw in (store._entries_by_id[e.node_id],)),
        )
        db.executemany("INSERT INTO payloads VALUES (?,?,?,?,?)", payloads)
        db.executemany("INSERT INTO refs VALUES (?,?)", ((edge["from"], edge["to"]) for edge in _collect_edges(records)))
        db.executemany("INSERT INTO disciplines VALUES (?,?)", ((v["fqn"], json.dumps(v, ensure_ascii=False)) for v in views))
        meta = {
            "schema": SCHEMA_VERSION, "built": time.strftime("%Y-%m-%d %H:%M"), "assets": str(assets),
            "pts": pts, "archives": _archive_signature(archives), "tags": tags, "nodes": len(store.index),
        }
        db.executemany("INSERT INTO meta VALUES (?,?)", ((k, json.dumps(v)) for k, v in meta.items()))
        db.executescript("CREATE INDEX nodes_fqn ON nodes(fqn); CREATE INDEX refs_dst ON refs(dst);")
        db.commit()
    finally:
        db.close()
    os.replace(new_path, db_path)
    step(f"[OK] Ready: {db_path}")


class _LazyIndex:
    """`BucketStore.index` look-alike that reads single rows from the database."""

    def __init__(self, data: ViewerData):
        self._data = data
        self._cache: dict[str, NodeIndexEntry | None] = {}

    def get(self, node_id: Any, default: Any = None) -> NodeIndexEntry | None:
        key = str(node_id)
        if key not in self._cache:
            if len(self._cache) > 50_000:
                self._cache.clear()
            self._cache[key] = self._data.entry_by_id(key)
        return self._cache[key] or default

    def __contains__(self, node_id: Any) -> bool:
        return self.get(node_id) is not None

    def __getitem__(self, node_id: Any) -> NodeIndexEntry:
        entry = self.get(node_id)
        if entry is None:
            raise KeyError(node_id)
        return entry


# The unlocked class buffs (`tal.legacy.buff_unlock.*`) are named after the two classes that share one.
CLASS_BUFFS = {"agent_smuggler": "Agent and Smuggler", "consular_inquisitor": "Consular and Inquisitor", "knight_warrior": "Knight and Warrior",
               "trooper_bounty_hunter": "Trooper and Bounty Hunter"}
RESOURCES = {"ablForceCost": "Force", "ablEnergyCost": "energy", "ablActionPointCost": "action points"}
DESCRIPTION_KEY = "2806211896052149513"  # the normal description in `locTextRetrieverMap`, the same for every node


def _walk(value: Any):
    """Every dict inside a decoded payload."""
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


_REMOVES = frozenset({"dispel", "remove_effect"})


def _action_text(action: dict[str, Any]) -> str:
    """`modify_meta_stat STAT_x 0.1`: the action with the stat and amount it names."""
    ints, floats = action.get("ints") or {}, action.get("floats") or {}
    parts = [str(action["action_type"])]
    if "stat" in ints:
        parts.append(decode_stat_name(ints["stat"]))
    amount = next((floats[key] for key in ("amount", "amount_max", "amount_percent") if floats.get(key)), None)
    if amount is not None:
        parts.append(f"{amount:g}")
    return " ".join(parts)


def _known_as(target: dict[str, Any]) -> set[str]:
    """The names another ability can use for this one: its FQN, its tags and the tags of its effects."""
    keys = {target["fqn"], *(target.get("tags") or [])}
    for effect in target.get("effects") or []:
        keys.update(effect.get("tags") or [])
    return keys


def touches(source: dict[str, Any], target: dict[str, Any]) -> list[dict[str, str]]:
    """How one ability / talent affects or watches another, by the exact ability or tag it names."""
    keys = _known_as(target)
    return [row for row in mentions(source) if row["via"] in keys]


def mentions(source: dict[str, Any]) -> list[dict[str, str]]:
    """Every ability or tag an ability / talent names, what it does with it, and where (`effect.branch`)."""
    found: list[dict[str, str]] = []

    def add(how: str, what: str, via: Any, place: str) -> None:
        row = {"how": how, "what": what, "via": via, "place": place}
        if isinstance(via, str) and via and via != "0" and row not in found:
            found.append(row)

    for i, change in enumerate(source.get("stat_changes") or []):
        value = change.get("value")
        add("changes", f"{change.get('name')} {value:g}" if value is not None else str(change.get("name")),
            (change.get("impact") or {}).get("fqn"), f"stat.{i}")
    for effect in source.get("effects") or []:
        outside = {key: value for key, value in effect.items() if key != "branches"}
        for place, part in [(str(effect.get("number")), outside),
                            *((f"{effect.get('number')}.{b}", branch) for b, branch in enumerate(effect["branches"]))]:
            for item in _walk(part):
                if "action_type" in item:
                    how = "removes" if item["action_type"] in _REMOVES else "changes"
                    for via in (*(item.get("tags") or []), (item.get("ints") or {}).get("ability_spec")):
                        add(how, _action_text(item), via, place)
                elif "trigger" in item:
                    for via in item.get("tags") or []:
                        add("reacts to", str(item["trigger"]), via, place)
                elif "actor" in item and "type" in item:
                    for via in (*(item.get("tags") or []), item.get("ability_spec") if item["type"] == "has_effect" else None):
                        add("checks for", str(item["type"]), via, place)
    return found


_HIT_TRIGGERS = frozenset({"on_damage_dealt", "on_pre_damage_dealt", "on_damage_taken", "on_pre_damage_taken"})
_USE_TRIGGERS = frozenset({"on_ability_activate", "on_ability_post_activate"})


def damage_hits(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Every damage action as the event a trigger sees: weapon mode (2 melee, 3 ranged, 0 none), spell type
    (1 none, 2 tech, 3 force), damage type and tags, all as stored in the game files."""
    modes = {"melee": 2, "ranged": 3}
    return [
        {"weapon_mode": modes.get(hit["channel"], 0), "spell_type": {"tech": 2, "force": 3}.get(hit["channel"], 1),
         "damage_type": hit["damage_type"], "tags": hit["tags"]}
        for hit in hits(payload) if not hit["heal"]
    ]


def sets_off(source: dict[str, Any], trigger: dict[str, Any], hits: list[dict[str, Any]] | None = None) -> bool:
    """Whether a hit or use of `source` passes a trigger's fixed filters (kind of hit, tags, named ability).

    Chance, cooldown, crit and the branch's own conditions depend on the fight and are not judged here. Weapon hits
    take the weapon's damage type, so a damage type filter never rules them out. `hits` is `damage_hits(source)` when
    the caller already has it.
    """
    ints = trigger.get("ints") or {}
    spec = ints.get("ability_spec")
    if spec and spec != "0" and spec != source["fqn"]:
        return False
    wanted, excluded = set(trigger.get("tags") or []), set(trigger.get("excluded_tags") or [])

    def tags_pass(tags: set[str]) -> bool:
        return not (tags & excluded) and (not wanted or bool(tags & wanted))

    if trigger["trigger"] in _USE_TRIGGERS:
        return source.get("type") == "active" and tags_pass(set(source.get("tags") or []))
    if trigger["trigger"] not in _HIT_TRIGGERS:
        return False
    if "taken" in trigger["trigger"] and not (wanted or spec or (ints.get("weapon_mode") or 1) != 1):
        return False  # any damage taken, mostly from the enemy
    return any(
        tags_pass(hit["tags"])
        and (ints.get("weapon_mode") or 1) in (1, hit["weapon_mode"])
        and (ints.get("spell_type") or 1) in (1, hit["spell_type"])
        and (ints.get("damage_type") or 5) in (5, hit["damage_type"] or ints.get("damage_type"))
        for hit in (damage_hits(source) if hits is None else hits)
    )


def _hit_kind(trigger: dict[str, Any]) -> str:
    """`melee hits`, `internal hits`, or just `hits`."""
    ints = trigger.get("ints") or {}
    kinds = ({2: "melee", 3: "ranged"}.get(ints.get("weapon_mode")), {2: "tech", 3: "force"}.get(ints.get("spell_type")),
             DAMAGE_TYPES.get(ints.get("damage_type")))
    return " ".join([*(kind for kind in kinds if kind), "hits"])


def _is_filtered(trigger: dict[str, Any]) -> bool:
    """Whether a hit / use trigger is limited to some kind of hit, tag or ability, and not simply to any."""
    ints = trigger.get("ints") or {}
    return bool(trigger.get("tags") or ints.get("ability_spec") or (ints.get("weapon_mode") or 1) != 1
                or (ints.get("spell_type") or 1) != 1 or (ints.get("damage_type") or 5) != 5)


def _reactions(source: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """The triggers about hits or ability use that are limited to some kind of hit, tag or ability."""
    return [
        (f"{effect.get('number')}.{b}", trigger)
        for effect in source.get("effects") or []
        for b, branch in enumerate(effect["branches"])
        for trigger in (branch.get("triggers") or [])
        if trigger["trigger"] in _HIT_TRIGGERS | _USE_TRIGGERS and _is_filtered(trigger)
    ]


BOOST = "boosts its type"


class Loaded:
    """One thing a discipline can have, with what the link rules need worked out once."""

    def __init__(self, payload: dict[str, Any], stats: dict[str, Stat], when: dict[str, Any] | None = None):
        self.payload, self.fqn = payload, payload["fqn"]
        self.needs = requirements(payload, when or {})
        self.keys, self.hits, self.damage = _known_as(payload), hits(payload), damage_hits(payload)
        self.mentions, self.reactions, self.changes = mentions(payload), _reactions(payload), changes(payload, stats)
        names = {effect.get("number"): effect.get("name") for effect in payload.get("effects") or []}
        self.applies: dict[str, list[str]] = {}  # place -> names of the effects it applies
        for number, callers in effect_callers(payload).items():
            for caller in callers:
                if names.get(number) and names[number] != payload.get("name"):
                    self.applies.setdefault(f"{caller['effect']}.{caller['branch']}", []).append(names[number])


def node_links(source: Loaded, target: Loaded) -> list[dict[str, Any]]:
    """Every way `source` acts on, checks or reacts to `target`. `place` is the effect and branch of `source`.

    `boosts its type` is a change that names no ability but a kind of hit the target has (all melee damage...).
    """
    links: list[dict[str, Any]] = []
    for row in source.changes:
        part = reach(row, target.payload, target.hits) if row["named"] or row["scope"] else None
        if part is not None:
            place = row["place"] if row["place"].startswith("stat.") else row["place"].rsplit(".", 1)[0]
            links.append({"how": "removes" if row["kind"] in _REMOVES else "changes" if row["named"] else BOOST,
                          "what": f"{row['amount']} {row['label']}".strip(), "part": part, "place": place,
                          "via": ", ".join(name for name in row["named"] if name in target.keys) or row["stat"]})
    links += [dict(row) for row in source.mentions if row["via"] in target.keys and (
        row["how"] == "checks for" and not (row["via"] == target.fqn and always_on(target.payload))  # that is `switched_by`
        or row["how"] == "reacts to" and row["what"] not in _HIT_TRIGGERS | _USE_TRIGGERS)]
    for place, trigger in source.reactions:
        if sets_off(target.payload, trigger, target.damage):
            named = sorted(set(trigger.get("tags") or []) & target.keys)
            kind = _hit_kind(trigger)
            links.append({"how": "reacts to", "what": trigger["trigger"], "via": ", ".join(named) or kind, "kind": kind,
                          "place": place})
    for link in links:
        if link["how"] == "reacts to" and source.applies.get(link["place"]):
            link["then"] = source.applies[link["place"]]
        needs = [{"has": has, "any": list(fqns)} for has, fqns in source.needs.get(link["place"], []) if target.fqn not in fqns]
        if needs:
            link["needs"] = needs
    return [link for i, link in enumerate(links) if link not in links[:i]]


def class_links(loaded: list[Loaded]) -> list[dict[str, Any]]:
    """Every pair where one ability / talent acts on, checks or reacts to another: `from`, `to` and how."""
    return [
        {"from": source.fqn, "to": target.fqn, "how": sorted({link["how"] for link in links})}
        for source in loaded for target in loaded if source is not target
        for links in (node_links(source, target),) if links
    ]


def effect_callers(payload: dict[str, Any]) -> dict[int, list[dict[str, Any]]]:
    """Effect number -> the effects (and their branches) of the same ability that apply it with `call_effect`."""
    callers: dict[int, list[dict[str, Any]]] = {}
    for effect in payload.get("effects") or []:
        for position, branch in enumerate(effect["branches"]):
            for action in branch.get("actions") or []:
                if action["action_type"] == "call_effect":
                    row = {"effect": effect["number"], "branch": position}
                    if action.get("results"):
                        row["results"] = action["results"]
                    rows = callers.setdefault(action["effect"], [])
                    if row not in rows:
                        rows.append(row)
    return callers


def ability_casters(payload: dict[str, Any], target: str) -> list[dict[str, Any]]:
    """The branches of an ability that make another ability fire (`execute_ability`)."""
    return [
        {"effect": effect["number"], "effect_name": effect.get("name"), "branch": branch}
        for effect in payload.get("effects") or []
        for branch in effect["branches"]
        if any(action["action_type"] == "execute_ability" and (action.get("ints") or {}).get("ability_spec") == target
               for action in branch.get("actions") or [])
    ]


_QUOTED_FQN = re.compile(r'"((?:abl|tal)\.[^"\\]+)"')
_NOTHING: dict[str, Any] = {"changed_by": [], "affects": [], "set_off_by": {}, "results": {}, "never": [], "when": {}, "cooldowns": {}, "limits": {}, "holders": {}}


class ViewerData:
    """Read-only access to a built database; safe to call from several request threads."""

    def __init__(self, db_path: Path, *, names_dir: Path = DATA_DIR):
        if not db_path.exists():
            raise FileNotFoundError(db_path)
        self._lock = threading.RLock()
        self._db_path = db_path
        self._db = sqlite3.connect(f"file:{db_path.resolve().as_posix()}?mode=ro", uri=True, check_same_thread=False)
        self.meta = {key: json.loads(value) for key, value in self._db.execute("SELECT key, value FROM meta")}
        if self.meta.get("schema") != SCHEMA_VERSION:
            raise RuntimeError("The viewer database is from an older version. Rebuild it with --refresh.")
        self._gom = GomLookup(names=parse_gom_js(names_dir / "gom.js"), client_gom=parse_client_gom(self._file("client.gom")))
        self._tags = TagResolver(self.meta.pop("tags"))
        self._strings = _BlobStrings(self._file)
        self._buckets: OrderedDict[str, bytes] = OrderedDict()
        self.index = _LazyIndex(self)
        stats = self._entry("fqn", "modStatData")
        self._stats = read_stat_table(self._record(stats).resolved_fields) if stats else {}
        self._listed: frozenset[str] | None = None
        self._gone: frozenset[str] = frozenset()
        self._named_in: dict[str, set[str]] = {}  # filled by _read_names, like the next one
        self._effect_tags: dict[str, set[str]] = {}
        self._tag_index: dict[str, dict[str, Any]] | None = None
        self._class_parts: set[str] | None = None
        self._names_of: dict[str, set[str]] | None = None
        self._mentions_of: dict[str, list[str]] = {}
        self._styles_of: dict[str, set[str]] | None = None
        self._unreached: dict[str, dict[str, Any]] = {}
        self._classes: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._fights: dict[str, dict[str, Any]] | None = None
        self._plans: dict[str, dict[str, Any]] = {}
        self._plan_raid, self._plan_cache = "", {}
        self._story_raid: str | None = None
        self._passes: dict[str, dict[tuple[str, str], list[dict[str, Any]]]] = {}
        self._story_cache: dict[Any, Any] = {}
        self._names: dict[str, dict[str, Any]] | None = None
        self._attacks: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
        self._awhile: dict[str, list[dict[str, Any]]] = {}  # what changes hits for a while, for the fights in `_attacks`
        self._givers: dict[str, list[dict[str, Any]]] | None = None
        self._players: list[dict[str, Any]] | None = None
        self._protected: dict[tuple[str, bool], list[dict[str, Any]]] = {}

    def close(self) -> None:
        self._db.close()

    def _file(self, path: str) -> bytes | None:
        row = self._db.execute("SELECT data FROM files WHERE path = ?", (path,)).fetchone()
        return row[0] if row else None

    def _bucket(self, name: str) -> bytes:
        if name not in self._buckets:
            self._buckets[name] = self._file(f"buckets/{name}") or b""
            if len(self._buckets) > 24:
                self._buckets.popitem(last=False)
        self._buckets.move_to_end(name)
        return self._buckets[name]

    def _entry(self, where: str, value: str) -> NodeIndexEntry | None:
        row = self._db.execute(
            f"SELECT id, fqn, class_id, class, bucket, style, bitset, offset FROM nodes WHERE {where} = ?", (value,)
        ).fetchone()
        return NodeIndexEntry(*row) if row else None

    def entry_by_id(self, node_id: str) -> NodeIndexEntry | None:
        return self._entry("id", node_id)

    def _parsed(self, entry: NodeIndexEntry) -> ParsedNode:
        offset, length = self._db.execute(
            "SELECT data_offset, data_length FROM nodes WHERE id = ?", (entry.node_id,)
        ).fetchone()
        packed = self._bucket(entry.bucket_path)[offset : offset + length]
        raw = normalize_node_payload(packed, entry.content_offset, entry.bitset)
        return parse_node_fields(raw, entry.stream_style, self._gom.fields)

    def _record(self, entry: NodeIndexEntry) -> NodeRecord:
        parsed = self._parsed(entry)
        resolved = resolve_fields(parsed.fields, self, self._strings, self._gom, self._tags)
        return NodeRecord(entry=entry, parsed=parsed, resolved_fields=resolved)

    def _payload(self, record: NodeRecord) -> dict[str, Any] | None:
        row = self._db.execute("SELECT json FROM payloads WHERE fqn = ?", (record.entry.fqn,)).fetchone()
        if row:
            return json.loads(row[0])
        if record.entry.base_class_name == "talTalent":
            return _build_talent_payload(record)
        if record.entry.base_class_name != "ablAbility":
            return None
        prefix = record.entry.fqn + "/"
        rows = self._db.execute(
            "SELECT id, fqn, class_id, class, bucket, style, bitset, offset FROM nodes WHERE fqn >= ? AND fqn < ?",
            (prefix, record.entry.fqn + "0"),
        ).fetchall()
        related = {row[1]: self._record(NodeIndexEntry(*row)) for row in rows}
        ids = {item.entry.node_id: fqn for fqn, item in related.items()}
        return _build_ability_payload(record, related, id_to_fqn=ids)

    def summaries(self, fqns: list[str]) -> dict[str, dict[str, Any]]:
        """Name, icon and kind of combat nodes, by FQN."""
        result: dict[str, dict[str, Any]] = {}
        fqns = sorted(set(fqns))
        with self._lock:
            for start in range(0, len(fqns), 500):
                part = fqns[start : start + 500]
                marks = ",".join("?" * len(part))
                for fqn, name, icon, kind in self._db.execute(
                    f"SELECT fqn, name, icon, kind FROM payloads WHERE fqn IN ({marks})", part
                ):
                    result[fqn] = {"name": name, "icon": icon, "kind": kind}
        return result

    def disciplines(self) -> list[dict[str, str]]:
        with self._lock:
            views = [json.loads(row[0]) for row in self._db.execute("SELECT json FROM disciplines")]
        return [{key: view[key] for key in ("fqn", "style", "name", "origin")} for view in views]

    def _view(self, fqn: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT json FROM disciplines WHERE fqn = ?", (fqn,)).fetchone()
        return json.loads(row[0]) if row else None

    def discipline(self, fqn: str) -> dict[str, Any] | None:
        view = self._view(fqn)
        if view is not None:
            fqns = [f for group in view["groups"] for row in group["entries"] for f in (row["fqn"], *row.get("by", []))]
            view["nodes"] = self.summaries(fqns)
        return view

    @staticmethod
    def _given(view: dict[str, Any]) -> dict[str, dict[str, Any]]:
        """What the character can really have, by FQN: no replaced, hidden or listed-only entries."""
        given: dict[str, dict[str, Any]] = {}
        for group in view["groups"]:
            for row in group["entries"]:
                if row["status"] in ("loaded", "choice_replaced", "choice", "gear"):
                    given.setdefault(row["fqn"], {**row, "group": group["title"]})
        return given

    def _class(self, fqn: str) -> dict[str, Any] | None:
        """What a discipline can have: `rows` by FQN and `loaded`. The last few disciplines are kept."""
        if fqn not in self._classes:
            view = self._view(fqn)
            if view is None:
                return None
            given, loaded, known = self._given(view), [], self._known(view)
            for key, info in given.items():
                row = self._db.execute("SELECT name, icon, kind, json FROM payloads WHERE fqn = ?", (key,)).fetchone()
                if row:
                    info.update(name=row[0], icon=row[1], kind=row[2])
                    mine, _, when = for_discipline(json.loads(row[3]), known)
                    loaded.append(Loaded(mine, self._stats, when))
            self._classes[fqn] = {"rows": given, "loaded": loaded, "known": known,
                                  "tags": tag_names([(one.payload.get("name") or one.fqn, one.payload) for one in loaded])}
            while len(self._classes) > 4:
                self._classes.popitem(last=False)
        self._classes.move_to_end(fqn)
        return self._classes[fqn]

    def _known(self, view: dict[str, Any]) -> Known:
        """What is fixed for this discipline, for the conditions in the data."""
        def listed(one: dict[str, Any]) -> set[str]:
            return {row["fqn"] for group in one["groups"] for row in group["entries"]}

        if self._listed is None:
            views = [json.loads(row[0]) for row in self._db.execute("SELECT json FROM disciplines")]
            self._listed = frozenset().union(*(listed(one) for one in views))
            # A talent or ability of a class's skills that no discipline lists can't be had any more (Hand of Darkness).
            self._gone = frozenset(fqn for kind in ("abl", "tal") for origin in _ORIGIN_LABELS
                                   for fqn in self._below(f"{kind}.{origin}.skill.") if fqn not in self._listed)
        always = {row["fqn"] for group in view["groups"] for row in group["entries"] if row["status"] == "loaded"}
        return Known(view["fqn"], frozenset(always), frozenset(listed(view)), self._listed | self._gone, self._foreign_tags(listed(view)))

    def _with_parts(self, fqns: Iterable[str]) -> set[str]:
        """These abilities and all that they name, step by step."""
        found, todo = set(), list(fqns)
        while todo:
            fqn = todo.pop()
            if fqn not in found:
                found.add(fqn)
                todo += self._named_in.get(fqn, ())
        return found

    def _foreign_tags(self, own: Iterable[str]) -> frozenset[str]:
        """Tags that some discipline's effects carry, but none that these abilities could apply. A tag that something
        outside the disciplines also carries is left out: anyone might have that."""
        self._read_names()
        if self._class_parts is None:
            self._class_parts = self._with_parts(self._listed | self._gone)
        mine = self._with_parts(own)
        return frozenset(tag for tag, carriers in self._effect_tags.items() if carriers <= self._class_parts and not carriers & mine)

    def _node_names(self, payload: dict[str, Any], found: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
        """Readable names for the tags and abilities a node mentions: `names` (name -> FQN), and how the class gets it."""
        rows, tags = (found["rows"], found["tags"]) if found else ({}, {})
        wanted = {value for item in _walk(payload) for value in (
            *(item.get("tags") or []), *(item.get("excluded_tags") or []), item.get("ability_spec"),
            item["ints"].get("ability_spec") if isinstance(item.get("ints"), dict) else None,
        ) if isinstance(value, str) and "." in value}
        own = tag_names([(payload.get("name") or payload["fqn"], payload)])
        known = self.summaries([value for value in wanted if value not in rows])
        result = {}
        for value in wanted:
            row = rows.get(value) or known.get(value)
            if row and (row.get("item") or row.get("name")):
                result[value] = {"names": {row.get("item") or row["name"]: value}, "status": row.get("status"), "level": row.get("level")}
            elif tags.get(value) or own.get(value):
                result[value] = {"names": tags.get(value) or own[value]}
        return result

    def _resources(self, payload: dict[str, Any]) -> dict[str, str]:
        """"effect.branch.action" -> the resource a restore action names (`effAction_RestoreForce`), read from the raw node. One
        effect can restore several, in the same order there."""
        places: dict[str, list[str]] = {}
        for effect in payload.get("effects") or []:
            for b, branch in enumerate(effect["branches"]):
                for a, action in enumerate(branch.get("actions") or []):
                    if action["action_type"] == "energy_recovery":
                        places.setdefault(str(effect["number"]), []).append(f"{effect['number']}.{b}.{a}")
        result: dict[str, str] = {}
        for number, actions in self._raw_actions(payload["fqn"], set(places)).items():
            kinds = [action.removeprefix("Restore") for action in actions if action in ("RestoreForce", "RestoreEnergy", "RestoreHeat", "RestoreAmmo")]
            if len(set(kinds)) == 1:
                kinds = kinds[:1] * len(places[number])
            if len(kinds) == len(places[number]):
                result.update(zip(places[number], (kind if kind == "Force" else kind.lower() for kind in kinds)))
        return result

    def _raw_actions(self, fqn: str, numbers: set[str]) -> dict[str, list[str]]:
        """Effect number -> the actions its raw node names (`effAction_...`), also those the readable decode leaves out."""
        if not numbers:
            return {}
        rows = self._db.execute(
            "SELECT id, fqn, class_id, class, bucket, style, bitset, offset FROM nodes WHERE fqn >= ? AND fqn < ?",
            (fqn + "/", fqn + "0"),
        ).fetchall()
        found: dict[str, list[str]] = {}
        for row in rows:
            number = row[1].rsplit("/", 1)[-1]
            if number in numbers:
                text = json.dumps(self._record(NodeIndexEntry(*row)).resolved_fields)
                found.setdefault(number, []).extend(re.findall(r'"effAction_(\w+)"', text))
        return found

    def _cooldown_effects(self, whole: dict[str, Any], when: dict[str, Any], loaded: list[Loaded], rows: dict[str, Any]) -> dict[str, Any]:
        """`cooldowns`, `limits` and what is left of `when`, with the class's other abilities that use the same cooldown."""
        silent = {str(e["number"]) for e in whole.get("effects") or []
                  if (e.get("duration") or 0) > 0 and not any(b.get("actions") for b in e["branches"])}
        acts = {int(number) for number, names in self._raw_actions(whole["fqn"], silent).items() if names}
        found, limits, left = cooldowns(whole, when, acts)
        for row in [*found.values(), *(row for group in limits.values() for row in group)]:
            row["shared"], tags = [], set(row["tags"])
            for other in loaded:
                if other.fqn != whole["fqn"] and any(tags & set(item.get("tags") or []) for effect in other.payload.get("effects") or []
                                                     for item in (effect, *((effect.get("conditions") or {}).get("list") or []),
                                                                  *(c for b in effect["branches"] for c in (b.get("conditions") or {}).get("list") or []))):
                    row["shared"].append({key: rows[other.fqn].get(key) for key in ("fqn", "name", "icon", "item")})
        return {"cooldowns": found, "limits": limits, "when": left}

    def class_map(self, fqn: str) -> dict[str, Any] | None:
        """Everything a discipline can have and how those things act on each other."""
        with self._lock:
            found = self._class(fqn)
            if found is None:
                return None
            if "links" not in found:
                links = {(link["from"], link["to"]): link for link in class_links(found["loaded"])}
                for target in found["rows"]:
                    for source in self._switched_by(target, found):
                        link = links.setdefault((source, target), {"from": source, "to": target, "how": []})
                        link["how"] = sorted({*link["how"], "changes"})
                found["links"] = list(links.values())
        used = {link[side] for link in found["links"] for side in ("from", "to")}
        return {"nodes": {key: row for key, row in found["rows"].items() if key in used}, "links": found["links"]}

    def _interactions(self, payload: dict[str, Any], discipline: str, known: Known | None = None) -> dict[str, Any]:
        """What the discipline loads that acts on this node (`changed_by`), what this node acts on (`affects`), which
        loaded abilities can set off each of its triggers (`set_off_by`: "effect.branch.trigger" -> rows), and what
        each of its actions does and to which abilities (`results`: "effect.branch.action" -> row)."""
        found = self._class(discipline)
        result: dict[str, Any] = {"changed_by": [], "affects": [], "set_off_by": {}, "results": {}, "never": [], "when": {}, "cooldowns": {}, "limits": {}, "holders": {}}
        rows, loaded = (found["rows"], found["loaded"]) if found else ({}, [])
        known = known or (found["known"] if found else Known())
        use, whole = settled(payload, known), payload
        payload, result["never"], result["when"] = for_discipline(payload, known)
        if not isinstance(use, bool):
            result["when"]["use"] = use
        result["names"] = self._node_names(payload, found)
        named = {fqn for info in result["names"].values() for fqn in info["names"].values()}
        known_rows = {**self.summaries([fqn for fqn in named if fqn not in rows]), **rows}
        result["icons"] = {fqn: known_rows[fqn].get("icon") for fqn in sorted(named) if fqn in known_rows}
        result["holders"] = {str(number): who for number, who in effect_holders(payload).items() if who != "you"}
        own = Loaded(payload, self._stats, result["when"])
        result.update(self._cooldown_effects(whole, result["when"], loaded, rows))
        result["results"] = results(payload, [(other.payload, other.hits) for other in loaded], self._stats)
        resources = self._resources(payload)
        for place, row in result["results"].items():
            if row["kind"] == "energy_recovery" and place in resources:
                row["text"] = row["text"].removesuffix("energy") + resources[place]
            for target in row["targets"]:
                target.update({key: rows[target["fqn"]].get(key) for key in ("name", "icon", "item", "status", "level")})
        own_triggers = [
            (f"{effect['number']}.{b}.{t}", trigger)
            for effect in payload.get("effects") or []
            for b, branch in enumerate(effect["branches"])
            for t, trigger in enumerate(branch.get("triggers") or [])
            if trigger["trigger"] in _HIT_TRIGGERS | _USE_TRIGGERS
        ]
        for other in loaded:
            row = rows[other.fqn]
            for place, trigger in own_triggers:
                if sets_off(other.payload, trigger, other.damage):
                    result["set_off_by"].setdefault(place, []).append(
                        {key: row.get(key) for key in ("fqn", "name", "icon", "kind", "status", "level", "item")})
            if other.fqn == own.fqn:
                continue
            for key, links in (("changed_by", node_links(other, own)), ("affects", node_links(own, other))):
                if links:
                    result[key].append({**row, "links": links})
        self._name_needs([link for key in ("changed_by", "affects") for row in result[key] for link in row["links"]], rows)
        return result

    def _name_needs(self, links: list[dict[str, Any]], rows: dict[str, dict[str, Any]]) -> None:
        """Turns what each link needs into words: "with the Reckless Slaughter set bonus", "if you picked Clarity"."""
        wanted = {fqn for link in links for need in link.get("needs", ()) for fqn in need["any"]}
        known = {**self.summaries([fqn for fqn in wanted if fqn not in rows]), **{fqn: rows[fqn] for fqn in wanted if fqn in rows}}
        for link in links:
            if "needs" not in link:
                continue
            texts = []
            for need in link["needs"]:
                shared = [CLASS_BUFFS.get(fqn.rsplit(".", 1)[-1]) if ".buff_unlock." in fqn else None for fqn in need["any"]]
                if all(shared):
                    texts.append(f"if you {'have' if need['has'] else 'do not have'} the unlocked {' or '.join(shared)} class buff")
                    continue
                info = [known.get(fqn) or {} for fqn in need["any"]]
                picked, have = ("picked", "have") if need["has"] else ("didn't pick", "don't have")
                name = " or ".join(dict.fromkeys(one.get("item") or one.get("name") or " ".join(fqn.split(".")[-2:]).replace("_", " ") for one, fqn in zip(info, need["any"])))
                if all(fqn.startswith("abl.itm.") for fqn in need["any"]):
                    bonus = all(".setbonus." in fqn for fqn in need["any"])
                    texts.append(("with " if need["has"] else "without ") + (f"the {name} set bonus" if bonus else name))
                elif all(one.get("status") == "choice" for one in info):
                    texts.append(f"if you {picked} {name}")
                else:
                    texts.append(f"if you {have} {name}")
            link["needs"] = list(dict.fromkeys(texts))

    def _cast_by(self, fqn: str) -> list[dict[str, Any]]:
        """Other abilities that fire this one."""
        return [
            {"fqn": source, "name": name, **row}
            for source, name, _, text in self._mentioning(fqn) if "execute_ability" in text
            for row in ability_casters(json.loads(text), fqn)
        ]

    def _read_names(self) -> None:
        """Read every stored ability, talent and gear effect once: who goes by which name, and who mentions whom."""
        if self._names_of is not None:
            return
        self._names_of, self._mentions_of = {}, {}
        self._named_in, self._effect_tags = {}, {}
        for fqn, text in self._db.execute("SELECT fqn, json FROM payloads ORDER BY rowid"):
            payload, named = json.loads(text), set(_QUOTED_FQN.findall(text)) - {fqn}
            for key in _known_as(payload):
                self._names_of.setdefault(key, set()).add(fqn)
            for tag in {tag for effect in payload.get("effects") or [] for tag in effect.get("tags") or []}:
                self._effect_tags.setdefault(tag, set()).add(fqn)
            self._named_in[fqn] = named
            for key in named:
                self._mentions_of.setdefault(key, []).append(fqn)

    def _mentioning(self, fqn: str) -> list[tuple[str, str, str, str]]:
        """FQN, name, icon and stored text of everything else that names this one, in the order of the database."""
        self._read_names()
        sources = self._mentions_of.get(fqn, [])
        return self._db.execute(
            f"SELECT fqn, name, icon, json FROM payloads WHERE fqn IN ({','.join('?' * len(sources))}) ORDER BY rowid", sources).fetchall()

    def _used_by(self, node_id: str, own_fqn: str) -> list[dict[str, Any]]:
        rows = self._db.execute(
            "SELECT DISTINCT n.fqn FROM refs r JOIN nodes n ON n.id = r.src WHERE r.dst = ? ORDER BY n.fqn", (node_id,)
        ).fetchall()
        parents: dict[str, list[str]] = {}
        for (fqn,) in rows:
            parent = fqn.split("/", 1)[0]
            if parent != own_fqn.split("/", 1)[0]:
                parents.setdefault(parent, []).append(fqn)
        known = self.summaries(list(parents))
        return [{"fqn": fqn, "from": sources, **known.get(fqn, {})} for fqn, sources in parents.items()]

    # ---------- what a talent switches on, and what reaches nothing ----------

    def _switches(self, fqn: str, discipline: str) -> list[dict[str, Any]]:
        """Abilities that ask whether you have this one, and what is different in them with and without it. `with` and
        `without` hold only what differs from the answer for that ability itself; `without` only if something runs there."""
        found, own = self._class(discipline), self._stored(fqn)
        rows, known = (found["rows"], found["known"]) if found else ({}, Known())
        result = []
        for other, name, icon, text in sorted(self._mentioning(fqn), key=lambda row: (row[1] or "", row[0])):
            # Another class's ability. One that no class lists is a part of an ability that sets it off.
            if found and other not in rows and other in self._listed:
                continue
            stored = json.loads(text)
            payload, places = self._switched(stored, known, fqn)
            if places is None:
                continue
            usual = self._interactions(json.loads(text), discipline)

            def side(fixed: Known) -> dict[str, Any]:
                return {key: value for key, value in self._interactions(json.loads(json.dumps(payload)), discipline, fixed).items() if usual.get(key) != value}

            having, lacking = with_and_without(known, fqn)
            result.append({"fqn": other, "name": name, "icon": icon, **places, "with": side(having),
                           "without": side(lacking) if places["lost"] or places["changed"] else None})
        return result

    def _choices(self, fqn: str, discipline: str) -> list[dict[str, Any]]:
        """The talents of the discipline's tree that change something in this node, by level."""
        found, payload = self._class(discipline), self._stored(fqn)
        if not found or not payload:
            return []
        rows = [row for talent, row in found["rows"].items() if row["status"] == "choice" and asks_whether_you_have(payload, talent)
                and switched_places(payload, found["known"], talent)]
        return [{key: row.get(key) for key in ("fqn", "name", "icon", "level")} for row in sorted(rows, key=lambda row: (int(row["level"] or 0), row["name"] or "", row["fqn"]))]

    def picked(self, key: str, discipline: str, talents: Iterable[str]) -> dict[str, Any] | None:
        """What is different in the answer of `node` with exactly these of its `choices` picked, and the others not."""
        with self._lock:
            entry, found = self._entry("id" if key.isdigit() else "fqn", key), self._class(discipline)
            payload = self._stored(entry.fqn) if entry else None
            if not found or not payload:
                return None
            choices = {row["fqn"] for row in self._choices(entry.fqn, discipline)}
            on, known = choices & set(talents), found["known"]
            off = choices - on
            fixed = known._replace(always=known.always | on, own=known.own - off, elsewhere=known.elsewhere | off)
            usual = self._interactions(self._stored(entry.fqn), discipline)
            return {part: value for part, value in self._interactions(payload, discipline, fixed).items()
                    if part not in ("changed_by", "affects") and usual.get(part) != value}

    def _switched(self, stored: dict[str, Any], known: Known, fqn: str) -> tuple[dict[str, Any], dict[str, list[str]] | None]:
        """What having `fqn` changes in an ability (`switched_places`), and the ability as it was compared."""
        own = self._stored(fqn)
        payload = buff_as_ability(stored, fqn) if own and always_on(own) else stored
        return payload, switched_places(payload, known, fqn) if asks_whether_you_have(payload, fqn) else None

    def _part_names(self, switcher: str, switched: str, known: Known) -> dict[str, list[str]]:
        """What having one ability switches `on` and `off` in another: the names of those effects, or of what those steps apply.
        Empty if one of them has no name of its own, so that nothing is left out silently."""
        stored = self._stored(switched)
        if not stored:
            return {}
        payload, places = self._switched(stored, known, switcher)
        effects = {str(effect["number"]): effect for effect in payload.get("effects") or []}
        found: dict[str, list[str]] = {}
        for side, those in (("on", (places or {}).get("gained", [])), ("off", (places or {}).get("lost", []))):
            for place in those:
                number, _, branch = place.partition(".")
                effect = effects.get(number) or {}
                called = [effects.get(str(action["effect"])) or {} for action in effect["branches"][int(branch)].get("actions") or []
                          if action["action_type"] == "call_effect"] if branch and effect else []
                for one in called or [effect]:
                    name = str(one.get("name") or "")
                    if not name or re.search(r"_\d+$", name) or name == payload.get("name"):
                        return {}
                    if name not in found.setdefault(side, []):
                        found[side].append(name)
        return found

    def _switched_by(self, fqn: str, found: dict[str, Any]) -> list[str]:
        """What the discipline can have that switches on part of this ability."""
        stored = self._stored(fqn)
        asked = asked_abilities(stored) - {fqn} if stored else set()
        return [other for other in found["rows"] if other in asked and self._switched(stored, found["known"], other)[1]]

    def _stored(self, fqn: str) -> dict[str, Any] | None:
        row = self._db.execute("SELECT json FROM payloads WHERE fqn = ?", (fqn,)).fetchone()
        return json.loads(row[0]) if row else None

    def _going_by(self, name: str) -> set[str]:
        """The abilities, talents and gear effects that go by an FQN or a tag."""
        self._read_names()
        return self._names_of.get(name, set())

    def _styles(self) -> dict[str, set[str]]:
        """Which combat styles list an ability, talent or gear effect."""
        if self._styles_of is None:
            self._styles_of = {}
            for one in self.disciplines():
                for group in self._view(one["fqn"])["groups"]:
                    for row in group["entries"]:
                        self._styles_of.setdefault(row["fqn"], set()).add(one["style"])
        return self._styles_of

    def _tagged(self, tag: str, fqn: str) -> list[dict[str, Any]]:
        """Who goes by a tag, by combat style. Only styles that can have `fqn`."""
        styles = self._styles()
        nodes = [{"fqn": key, **row} for key, row in self.summaries(list(self._going_by(tag))).items()]
        nodes.sort(key=lambda row: (row["name"] or "", row["fqn"]))
        found = {style: [row for row in nodes if style in styles.get(row["fqn"], ())] for style in sorted(styles.get(fqn, ()))}
        return [{"style": style, "nodes": rows} for style, rows in found.items() if rows]

    def _reaches_nothing(self, fqn: str, payload: dict[str, Any], results: dict[str, Any]) -> dict[str, Any]:
        """Effects that reach nothing in any discipline that can have this ability, by number, with what was compared."""
        if fqn in self._unreached:
            return self._unreached[fqn]
        if not missing_targets(payload, [], results):  # without a class nothing has targets: these are all that can qualify
            self._unreached[fqn] = {}
            return {}
        left: dict[str, list[dict[str, Any]]] | None = None
        for one in self.disciplines():
            view = self._view(one["fqn"])
            entries = [row for group in view["groups"] for row in group["entries"]]
            if fqn not in {row["fqn"] for row in entries if row["status"] in ("loaded", "choice_replaced", "choice", "gear")}:
                continue
            found = self._class(one["fqn"])
            here = self._interactions(json.loads(json.dumps(payload)), one["fqn"])
            rows = {number: row for number, names in missing_targets(payload, here["never"], here["results"]).items()
                    if (row := self._compared(fqn, payload, number, names, found, entries, view["name"]))}
            left = {str(effect["number"]): [] for effect in payload.get("effects") or []} if left is None else left
            left = {number: had + ([rows[number]] if number in rows else []) for number, had in left.items() if number in rows or number in here["never"]}
            if not left:
                break
        self._unreached[fqn] = {number: {"class": ", ".join(row["class"] for row in had), "rows": had[0]["rows"]}
                                for number, had in (left or {}).items() if had}
        return self._unreached[fqn]

    def _compared(self, fqn: str, payload: dict[str, Any], number: str, names: list[str], found: dict[str, Any],
                  entries: list[dict[str, Any]], discipline: str) -> dict[str, Any] | None:
        """Why an effect reaches nothing in a class: each name it asks for and what the class has instead. None if that is not
        sure: something of the class checks for the effect, or something goes by the name that no class lists."""
        effect = next(e for e in payload["effects"] if str(e["number"]) == number)
        if any(checks_effect(other.payload, fqn, set(effect.get("tags") or [])) for other in found["loaded"]):
            return None
        rows = []
        for name in names:
            going = self._going_by(name)
            if not going or any(other not in self._listed or other in found["rows"] for other in going):
                return None
            instead = [new for row in entries if row["fqn"] == name and row["status"] == "replaced" for new in row.get("by") or []]
            has = [{"fqn": new, **self.summaries([new]).get(new, {}), "same": name in _known_as(self._stored(new) or {"fqn": new})} for new in instead]
            if any(row["same"] for row in has):
                return None
            rows.append({"asks": {"fqn": name, **self.summaries([name]).get(name, {})}, "has": has, "found": [] if has else self._tagged(name, fqn)})
        return {"class": discipline, "rows": rows}

    def _extras(self, fqn: str, payload: dict[str, Any], own: dict[str, Any], discipline: str) -> dict[str, Any]:
        """`switches`; without a class also `none` (effects that reach nothing anywhere) and `tagged` (who goes by each tag)."""
        switches = self._switches(fqn, discipline)
        if discipline:
            found = self._class(discipline) or {"rows": {}, "known": Known()}
            for key, others in (("affects", [row["fqn"] for row in switches if row["fqn"] in found["rows"]]), ("changed_by", self._switched_by(fqn, found))):
                has = {row["fqn"]: row for row in own[key]}
                for other in others:
                    if other not in has:
                        own[key].append({**found["rows"][other], "links": []})
                    row = has.get(other) or own[key][-1]
                    switcher, switched = (fqn, other) if key == "affects" else (other, fqn)
                    link = {"how": "changes", "what": "switches on part of it", "via": switcher, "place": "0"}
                    parts = self._part_names(switcher, switched, found["known"])
                    row["links"].append({**link, "parts": parts} if parts else link)
            return {"switches": switches, "choices": self._choices(fqn, discipline)}
        tags = {name for row in own["results"].values() if row for name in row["named"] if name.startswith("tag.")}
        return {"switches": switches, "none": self._reaches_nothing(fqn, payload, own["results"]), "tagged": {tag: self._tagged(tag, fqn) for tag in sorted(tags)}}

    def _versions(self, record: Any, discipline: str) -> dict[str, Any]:
        """The descriptions of a node: `base`, the normal one, and `versions` with the condition the files store for each.
        `fits` says for the class whether each version is the right one, what it needs if that depends, and stays apart."""
        fields = {item["name"]: item["value"] for item in record.resolved_fields}
        texts = (fields.get("locTextRetrieverMap") or {}).get("resolved_by_key") or {} if isinstance(fields.get("locTextRetrieverMap"), dict) else {}
        found = {"base": texts.get(DESCRIPTION_KEY), "versions": [], "fits": []}
        rows = (self._class(discipline) or {"rows": {}})["rows"] if discipline else {}
        read = lambda fqn: plain(self._record(entry).resolved_fields) if (entry := self._entry("fqn", fqn)) else {}
        name = lambda fqn: (rows.get(fqn) or self.summaries([fqn]).get(fqn) or {}).get("name") or words(fqn.rsplit(".", 1)[-1])
        for row in plain(fields.get("ablDescriptionConditionalIds") or []):
            text = texts.get(str(row["value"]))
            if text:
                node = read(str(row["key"]))
                found["versions"].append({"text": text, "when": text_condition(node, self.disciplines(), "", {}, read, name)[1], "condition": str(row["key"])})
                found["fits"].append(list(text_condition(node, self.disciplines(), discipline, rows, read, name)) if discipline else [None, found["versions"][-1]["when"]])
        return found

    def node(self, key: str, discipline: str | None = None) -> dict[str, Any] | None:
        """One node by FQN or ID: raw resolved fields, the readable decode, who uses it and what changes it."""
        with self._lock:
            entry = self._entry("id" if key.isdigit() else "fqn", key)
            if entry is None:
                return None
            record = self._record(entry)
            payload = self._payload(record)
            texts, name = {}, None
            for item in record.resolved_fields:
                if item["name"] == "locTextRetrieverMap" and isinstance(item["value"], dict):
                    texts = item["value"].get("resolved_by_key") or {}
                    name = item["value"].get("resolved_text")
            for item in _walk(payload or {}):
                ints = item.get("ints")
                if "action_type" in item and isinstance(ints, dict) and "stat" in ints:
                    item["stat"] = decode_stat_name(ints["stat"])
            own = self._interactions(payload, discipline or "") if payload else {**_NOTHING, "names": {}, "icons": {}}
            return {
                "id": entry.node_id,
                "fqn": entry.fqn,
                "class": entry.base_class_name,
                "name": (payload or {}).get("name") or name,
                "texts": sorted({text for text in texts.values() if text != name}, key=len, reverse=True),
                "numbers": description_numbers(plain(next((item["value"] for item in record.resolved_fields if item["name"] == "ablDescriptionTokens"), [])), payload) if payload else [],
                **self._versions(record, discipline or ""),
                "resource": next((RESOURCES[item["name"]] for item in record.resolved_fields if item["name"] in RESOURCES), None),
                "payload": payload,
                "callers": effect_callers(payload or {}),
                "cast_by": self._cast_by(entry.fqn) if payload else [],
                "fields": record.resolved_fields,
                "used_by": self._used_by(entry.node_id, entry.fqn),
                **(self._extras(entry.fqn, payload, own, discipline or "") if payload else {"switches": []}),
                **own,
            }

    # ---------- raid bosses ----------

    def _fields(self, fqn: Any) -> dict[str, Any]:
        entry = self._entry("fqn", fqn) if isinstance(fqn, str) else None
        return {field["name"]: field["value"] for field in self._record(entry).resolved_fields} if entry else {}

    def _many(self, entries: Iterable[NodeIndexEntry | None], wanted: set[str]) -> dict[str, dict[str, Any]]:
        """Some fields of many nodes as stored, by node ID. One game file after the other, and without turning every
        number into a name: far faster than `_record` for a list."""
        rows = {entry.node_id: entry for entry in entries if entry}
        return {entry.node_id: {field.name: field.value for field in self._parsed(entry).fields if field.name in wanted}
                for entry in sorted(rows.values(), key=lambda e: (e.bucket_path, e.fqn))}

    def _npc_name(self, stored: Any) -> str | None:
        for row in (stored or {}).get("list") or []:
            if row["key"] == LOC_ENGLISH_KEY:
                info = {item["id"]: item["value"] for item in row["value"]}
                bucket = str(info.get(LOC_STR_BUCKET_FIELD) or "").removeprefix("str.")
                return self._strings.resolve(bucket, str(info.get(LOC_STR_ID_FIELD))) or None
        return None

    def _below(self, prefix: str) -> list[str]:
        """Paths that start with a prefix, without the effects inside abilities. Answered from the path index alone:
        fetching the rows as well takes seconds."""
        return [fqn for (fqn,) in self._db.execute(
            "SELECT fqn FROM nodes WHERE fqn >= ? AND fqn < ? AND instr(fqn, '/') = 0 ORDER BY fqn", (prefix, prefix + "\x7f"))]

    def _listed_bosses(self) -> list[str]:
        """The NPCs the game's raids list as their bosses."""
        raids = self._many([self._entry("fqn", fqn) for fqn in self._below("rdd.location.")], {"phsRaidBossInfoList"})
        return sorted({npc.fqn for fields in raids.values() for row in (fields.get("phsRaidBossInfoList") or {}).get("list") or []
                  for item in row if item["id"] == _RAID_BOSS_NPCS for person in item["value"]["list"]
                  for npc in (self.index.get(person["key"]),) if npc})

    def _people(self, entries: Iterable[NodeIndexEntry | None]) -> list[dict[str, Any]]:
        """NPCs with their name, rank, raid mode flags and the abilities of their class and their own."""
        people = [entry for entry in entries if entry]
        npcs = self._many(people, {"npcClassPackage", "npcAbilityPackages", "npcToughness", "locTextRetrieverMap",
                                   "spnDifficultyLevelFlags"})
        classes = self._many([self.index.get(fields.get("npcClassPackage")) for fields in npcs.values()],
                             {"chrClassDataAbilitiesPackage"})
        packages = {
            node_id: [ability.fqn for item in (fields.get("ablPackageAbilitiesList") or {}).get("list") or []
                      for ability in (self.index.get(item["key"]),) if ability]
            for node_id, fields in self._many(
                [self.index.get(package) for package in dict.fromkeys(
                    [fields.get("chrClassDataAbilitiesPackage") for fields in classes.values()]
                    + [package for fields in npcs.values() for package in (fields.get("npcAbilityPackages") or {}).get("list") or []])],
                {"ablPackageAbilitiesList"}).items()}
        found = []
        for entry in people:
            fields = npcs[entry.node_id]
            lists = [classes.get(str(fields.get("npcClassPackage")), {}).get("chrClassDataAbilitiesPackage"),
                     *((fields.get("npcAbilityPackages") or {}).get("list") or [])]
            found.append({
                "fqn": entry.fqn, "name": self._npc_name(fields.get("locTextRetrieverMap")),
                "abilities": list(dict.fromkeys(ability for package in lists for ability in packages.get(str(package), []))),
                "flags": fields.get("spnDifficultyLevelFlags"),
                "rank": BOSS_RANKS.get((fields.get("npcToughness") or {}).get("index"), 0)})
        return found

    def _has_attack(self, abilities: list[str], folder: str | None) -> bool:
        """Whether one of the abilities in this folder deals damage: helpers of a fight can have a boss's rank too."""
        return folder is not None and any(
            attack_parts(self._payload(self._record(entry)) or {}) for ability in abilities
            if without_difficulty(ability).startswith(folder + ".") for entry in (self._entry("fqn", ability),) if entry)

    def _raid_fights(self) -> dict[str, dict[str, Any]]:
        """Every raid fight: its ability paths, and the NPCs that belong to it with the abilities they list."""
        if self._fights is not None:
            return self._fights
        enemies = [fqn for prefix in ("npc.operation.", "npc.qtr.", "npc.exp.", "npc.location.flashpoint.raid.")
                   for fqn in self._below(prefix) if ".raid." in fqn or prefix == "npc.operation."]
        # A raid boss with a name that is stored with the trash: it has a fight too, though no raid lists it.
        trash = [self._entry("fqn", fqn) for fqn in enemies if ".trash." in fqn]
        ranks = self._many(trash, {"npcToughness"})
        hidden = [npc for npc in self._people(e for e in trash if BOSS_RANKS.get((ranks[e.node_id].get("npcToughness") or {}).get("index")) == 2)
                  if npc["name"] and self._has_attack(npc["abilities"], hidden_folder(npc["abilities"]))]
        listed = self._listed_bosses()
        self._lairs = (*sorted(folder for folder in set(map(lair_folder, listed)) - {None} if self._below(folder + ".")), *sorted({hidden_folder(npc["abilities"]) for npc in hidden}))
        fights: dict[str, dict[str, Any]] = {}
        for prefix in ("abl.operation.", "abl.qtr.", "abl.exp.", "abl.npc.ability.custom.flashpoint.",
                       *(lair + "." for lair in self._lairs)):
            for fqn in self._below(prefix):
                fight = fight_of(fqn, self._lairs)
                if fight:
                    fights.setdefault(fight, {"abilities": [], "npcs": []})["abilities"].append(fqn)
        known = set(fights)
        people = dict.fromkeys([*(fqn for fqn in enemies if ".boss" in fqn), *(fqn for lair in self._lairs for fqn in self._below("npc" + lair[3:] + ".")), *listed])
        done = {npc["fqn"] for npc in hidden}
        for npc in [*self._people(self._entry("fqn", fqn) for fqn in people if fqn not in done), *hidden]:
            fight = fight_of_npc(npc["fqn"], npc["abilities"], known, self._lairs)
            if fight:
                fights[fight]["npcs"].append(npc)
        self._fights = {key: fight for key, fight in fights.items() if fight["npcs"]}
        for fight in self._fights.values():
            npc_modes(fight["npcs"])
        return self._fights

    def _boss_names(self, key: str, fight: dict[str, Any]) -> list[str]:
        """In-game names of the highest-ranked NPCs that own abilities of the fight, else of those named like it."""
        last = key.rsplit(".", 1)[1]
        for rank in (2, 1):
            bosses = [npc for npc in fight["npcs"] if npc["rank"] == rank and npc["name"]]
            owners = [npc for npc in bosses if any(fight_of(ability, self._lairs) == key for ability in npc["abilities"])]
            same = [npc for npc in bosses if npc["fqn"].rsplit(".", 1)[1] in (last, f"boss_{last}", f"{last}_boss")]
            if owners or same:
                return list(dict.fromkeys(npc["name"] for npc in owners or same))
        return []

    def _all_texts(self, stored: Any) -> dict[str, str]:
        """Every text of a node by its string ID."""
        found = {}
        for row in (stored or {}).get("list") or []:
            info = {item["id"]: item["value"] for item in row["value"]}
            text_id = str(info.get(LOC_STR_ID_FIELD))
            text = self._strings.resolve(str(info.get(LOC_STR_BUCKET_FIELD) or "").removeprefix("str."), text_id)
            if text:
                found[text_id] = text.strip()
        return found

    def _fight_names(self) -> dict[str, dict[str, Any]]:
        """Operation, official name and place in the operation of every fight.

        A raid (`phsRaidPrototype`) lists its fights in order, each with a name and the NPC that stands for it. The fight
        is the one that NPC belongs to, else the one of the other NPCs in its folder. The operation is the one the achievements name together with those fights."""
        if self._names is not None:
            return self._names
        fights = self._raid_fights()

        def folder(npc: str) -> str:
            return without_difficulty("." + npc).rsplit(".", 1)[0]

        homes: dict[str, Counter] = {}
        for key, fight in fights.items():
            for npc in fight["npcs"]:
                for place in (npc["fqn"], folder(npc["fqn"])):
                    homes.setdefault(place, Counter())[key] += 1
        said = [(operation, text) for fields in self._many(
                    [self._entry("fqn", fqn) for fqn in self._below("ach.operations.")], {"locTextRetrieverMap"}).values()
                for text in self._all_texts(fields.get("locTextRetrieverMap")).values() for operation in (operation_in(text),) if operation]
        raids = [self._entry("fqn", fqn) for fqn in self._below("rdd.location.")]
        stored = self._many(raids, {"locTextRetrieverMap", "phsRaidBossInfoList", "phsRaidNameLocId", "phsRaidSupportedDifficultiesMask",
                                    "phsRaidNightmareModeDisabled"})
        result: dict[str, dict[str, Any]] = {}
        operations: dict[str, str | None] = {}  # by raid folder, for fights a raid does not list
        places: dict[str, dict[str, Any]] = {}  # by raid folder: the raid's own name and its modes
        for entry in raids:
            texts = self._all_texts(stored[entry.node_id].get("locTextRetrieverMap"))
            listed: list[tuple[str, str | None]] = []
            for row in (stored[entry.node_id].get("phsRaidBossInfoList") or {}).get("list") or []:
                for people in (item["value"]["list"] for item in row if item["id"] == _RAID_BOSS_NPCS):
                    home: Counter = Counter()
                    for npc in filter(None, (self.index.get(person["key"]) for person in people)):
                        home += homes.get(npc.fqn) or homes.get(folder(npc.fqn), Counter())
                    names = [texts.get(str(item["value"])) for person in people for item in person["value"] if item["id"] == _RAID_BOSS_NAME]
                    listed += [(name, most(home)) for name in dict.fromkeys(names) if name]
            operation = most(Counter(op for op, text in said if any(name in text for name, _ in listed)))
            keys = list(dict.fromkeys(key for _, key in listed if key))
            for order, key in enumerate(keys):
                result[key] = {"operation": operation, "order": order,
                               "name": OUR_NAMES.get(key) or one_name((name for name, k in listed if k == key), self._boss_names(key, fights[key]))}
                operations.setdefault(fight_title(key)[0], operation)
                places.setdefault(fight_title(key)[0], {
                    "place": self._strings.resolve("rdd", str(stored[entry.node_id].get("phsRaidNameLocId"))),
                    "modes": {mode for mode in modes_of(stored[entry.node_id].get("phsRaidSupportedDifficultiesMask"))
                              if mode[-1] != "M" or not stored[entry.node_id].get("phsRaidNightmareModeDisabled")}})
        for key in fights:
            result.setdefault(key, {"operation": operations.get(fight_title(key)[0]), "order": 99, "name": None})
            result[key].update(places.get(fight_title(key)[0], {"place": None, "modes": set(MODES)}))
        self._names = result
        return result

    def bosses(self) -> list[dict[str, Any]]:
        """Operations with their fights in order. Fights whose texts name no operation come last."""
        raids: dict[str, list[dict[str, Any]]] = {}
        with self._lock:
            fights, names = self._raid_fights(), self._fight_names()
            for key in sorted(fights, key=lambda key: (names[key]["order"], key)):
                raids.setdefault(names[key]["operation"] or "", []).append({
                    "key": key, "title": fight_title(key)[1], "name": names[key]["name"], "names": self._boss_names(key, fights[key]),
                    "place": None if names[key]["operation"] else names[key]["place"]})
        return [{"raid": raid or None, "fights": raids[raid]}
                for raid in sorted(raids, key=lambda raid: (not raid, raid.removeprefix("The ")))]

    def _role(self, discipline: str) -> str:
        return str(self._fields(discipline).get("disDisciplineRole")).removeprefix("chrRole")

    def players(self) -> list[dict[str, Any]]:
        """Every discipline with its role in the game files (Tank, Healer or DPS) and `base`: the armor of its kind of gear and
        what its passives always add."""
        with self._lock:
            if self._players is None:
                self._players = [{**row, "role": self._role(row["fqn"]), "base": self._base(row["fqn"])} for row in self.disciplines()]
            return self._players

    def _base(self, discipline: str) -> dict[str, float]:
        view = self._view(discipline) or {"groups": []}
        listed = {row["fqn"]: row["status"] for group in view["groups"] for row in group["entries"]}
        has = {fqn for fqn, status in listed.items() if status == "loaded"}
        kind = next((kind for kind in ("heavy", "medium") if f"abl.player.proficiency.armor.{kind}" in listed), "light")  # hidden entries
        rows = (self._db.execute("SELECT json FROM payloads WHERE fqn = ? AND kind != 'active'", (fqn,)).fetchone() for fqn in sorted(has))
        return {"armor": ARMOR[kind], **lasting(json.loads(row[0]) for row in rows if row)}

    def _fight_attacks(self, key: str) -> list[dict[str, Any]]:
        """Attacks of a fight, one row for each part the game names or that hits differently. The same attack of several
        difficulties is one row."""
        if key in self._attacks:
            self._attacks.move_to_end(key)
            return self._attacks[key]
        fight = self._raid_fights()[key]
        users: dict[str, list[str]] = {}
        owners: dict[str, list[dict[str, Any]]] = {}
        for npc in fight["npcs"]:
            for ability in npc["abilities"]:
                owners.setdefault(ability, []).append(npc)
                users.setdefault(ability, []).append(npc["name"] or words(npc["fqn"].rsplit(".", 1)[1]))
        rows: dict[tuple, dict[str, Any]] = {}
        entries = [self._entry("fqn", fqn) for fqn in dict.fromkeys([*fight["abilities"], *sorted(users)])]
        payloads = {e.fqn: self._payload(self._record(e)) or {} for e in sorted((e for e in entries if e), key=lambda e: (e.bucket_path, e.fqn))}
        fired = {fqn: fired_by(payload) for fqn, payload in payloads.items()}
        on_others = {ability for rows in fired.values() for ability, _ in rows}  # one an attack sets off can sit on a player
        for fqn, starts in casters_of(users, fired).items():
            owners[fqn] = list({npc["fqn"]: npc for start in sorted(starts) for npc in owners[start]}.values())
            users[fqn] = list(dict.fromkeys(name for start in sorted(starts) for name in users[start]))
        modes = self._fight_names()[key]["modes"]
        boosts = {fqn: gives for fqn, payload in payloads.items() if (gives := always_accurate(payload)) and not is_leftover(fqn)}
        for fqn, payload in payloads.items():
            parts = attack_parts(payload if fqn in on_others else reaches_others(payload))
            if not parts or (fqn not in users and is_leftover(fqn)):
                continue
            inside = fight_of(fqn, self._lairs) == key
            path = without_difficulty(fqn).removeprefix(key + ".").split(".") if inside else ["shared", fqn.rsplit(".", 1)[1]]
            name, difficulty = payload.get("name"), DIFFICULTY.search(fqn)
            group = words(".".join(path[:-1]))
            adds = adds_of_folder(path[:-1], fight["npcs"]) if inside and fqn not in users else []
            there = {mode for npc in owners.get(fqn) or adds for mode in npc["modes"]} or (modes_of(1 << int(difficulty[1]) - 1) if difficulty else modes)
            for part, kinds in parts:
                kind = tuple(sorted((str(k["channel"]), str(k["type"]), k["aoe"], k["dot"]) for k in kinds))
                inner = part if part != name else ""
                row = rows.setdefault((group, name or path[-1], inner, kind), {
                    "name": part or words(path[-1]), "named": bool(part), "part_of": (name or words(path[-1])) if inner else None,
                    "icon": payload.get("icon"), "group": group, "fqns": [],
                    "modes": set(), "cooldowns": set(), "users": [], "adds": [], "hits": kinds, "accuracy": [], "accuracy_assumed": False,
                    "use": (payload.get("activation") or {}).get("type")})
                row["fqns"].append(fqn)
                gives, assumed = accuracy_of(fqn, boosts, owners)
                row["accuracy"].append(gives)
                row["accuracy_assumed"] |= assumed
                row["modes"] |= there & modes
                row["adds"] = list(dict.fromkeys([*row["adds"], *(npc["name"] or words(npc["fqn"].rsplit(".", 1)[1]) for npc in adds)]))
                row["users"] = list(dict.fromkeys([*row["users"], *users.get(fqn, [])]))
                if payload.get("cooldown"):
                    row["cooldowns"].add(round(payload["cooldown"], 2))
        result = sorted(rows.values(), key=lambda r: (r["group"], not (r["users"] or r["adds"]), r["name"]))
        for row in result:
            row["accuracy"] = in_all(row["accuracy"])
            row["accuracy_assumed"] &= bool(row["accuracy"])
        self._attacks[key] = result
        self._awhile[key] = for_a_while({fqn: payload for fqn, payload in payloads.items() if not is_leftover(fqn)}, boosts)
        while len(self._attacks) > 6:
            self._awhile.pop(self._attacks.popitem(last=False)[0], None)
        return result

    def _passed_on(self, key: str) -> dict[tuple[str, str], list[dict[str, Any]]]:
        """(ability, effect) -> how that effect of the fight goes to someone else when its holder uses a certain cooldown."""
        if key not in self._passes:
            modes, cache, found = [mode for mode in MODES if mode in self._fight_names()[key]["modes"]], {}, {}
            for fqn in dict.fromkeys(fqn for row in self._fight_attacks(key) for fqn in row["fqns"]):
                for row in handed_on(self, fqn, modes, cache):
                    where = None if len(row["modes"]) == len(modes) else Story._only(set(row["modes"]), modes[0])
                    found.setdefault((fqn, row["effect"]), []).append({**row, "where": where})
            self._passes[key] = found
        return self._passes[key]

    def _answers(self, row: dict[str, Any], cooldowns: list[dict[str, Any]], passed: dict[tuple[str, str], list[dict[str, Any]]]) -> list[dict[str, Any]]:
        """What each cooldown does against an attack; `passes` if using it hands the attack to someone else."""
        given = [one for fqn in row["fqns"] for one in passed.get((fqn, row["name"]), [])]
        found = []
        for cooldown in cooldowns:
            said = answer(cooldown["protections"], row["hits"])
            own = [part for part in cooldown["protections"] if any(part["tags"] & one["tags"] for one in given)]
            if own:
                least = min(own, key=lambda part: len(part["needs"]))
                ways = [{key: one[key] for key in ("gives", "who", "if", "where")} for one in given if any(part["tags"] & one["tags"] for part in own)]
                said["passes"] = {"needs": least["needs"], "ways": [way for i, way in enumerate(ways) if way not in ways[:i]]}
            found.append(said)
        return found

    def attacks(self, key: str) -> list[dict[str, Any]]:
        """The attacks of one fight."""
        with self._lock:
            return self._fight_attacks(key)

    def _cooldowns(self, discipline: str, gear: bool = True) -> list[dict[str, Any]]:
        """Every ability a discipline can have that protects it when used, with what each protects from. `gear`: also what only
        an implant or a tactical makes work."""
        if (discipline, gear) in self._protected:
            return self._protected[discipline, gear]
        found = self._class(discipline)
        if found is None:
            return []
        rows = found["rows"]
        always = {fqn for fqn, row in rows.items() if row["status"] in ("loaded", "choice_replaced")}
        picks = {fqn: row.get("item") or row.get("name") or fqn for fqn, row in rows.items() if fqn not in always}
        worn = {f"with {picks[fqn]}" for fqn, row in rows.items() if row["status"] == "gear"}
        if self._givers is None:
            self._givers = tag_givers((fqn, json.loads(text)) for fqn, text in self._db.execute("SELECT fqn, json FROM payloads"))
        extra = more_stacks(one.payload for one in found["loaded"] if one.fqn in always and one.payload.get("type") != "active")
        payloads = {one.fqn: with_more_stacks(with_givers(one.payload, self._givers, one.fqn), extra, one.fqn) for one in found["loaded"]}
        for one in found["loaded"]:
            if rows[one.fqn]["status"] == "choice" and one.payload.get("type") != "active" and (raises := more_stacks([one.payload])):
                payloads = {fqn: with_more_stacks(payload, raises, fqn, picks[one.fqn]) for fqn, payload in payloads.items()}
        result, tank = [], self._role(discipline) == "Tank"
        for one in found["loaded"]:
            row, payload = rows[one.fqn], payloads[one.fqn]
            if payload.get("type") != "active" or row["status"] == "gear":
                continue
            own = protections(payload, discipline, always, picks)
            for other in found["loaded"]:  # what a passive, a talent, an implant or a tactical adds when this ability is used
                state = rows[other.fqn]
                if other.fqn == one.fqn or other.payload.get("type") == "active":
                    continue
                part = set_off_part(payloads[other.fqn], lambda t: t["trigger"] in _USE_TRIGGERS and sets_off(payload, t),
                                    payload.get("target_rule") or "self")
                item = state["status"] == "gear"
                name = picks[other.fqn] if item else state.get("name") or other.fqn
                pick = [] if other.fqn in always else [f"with {name}"]
                own += [{**row, "from": name, "needs": list(dict.fromkeys([*pick, *row["needs"]]))}
                        for row in (protections(part, discipline, always | {other.fqn}, picks) if part else [])
                        if not (item and is_minor(row))]  # [choice] small ones of gear are no reason to look at an ability
            own = [row for row in worth_listing(payload, own) if gear or not worn.intersection(row["needs"])]
            if own:
                result.append({"fqn": one.fqn, "name": row.get("name"), "icon": row.get("icon"), "cooldown": payload.get("cooldown") or 0,
                               "minor": folded(payload, own, tank), "dcd": is_dcd(payload), "level": row.get("level") if row["status"] == "choice" else None, "protections": own})
        result.sort(key=lambda r: (not r["dcd"], r["level"] is not None, r["name"] or ""))
        while len(self._protected) >= 12:
            self._protected.pop(next(iter(self._protected)))
        self._protected[discipline, gear] = result
        return result

    def boss(self, key: str, discipline: str, gear: bool = True) -> dict[str, Any] | None:
        """One fight: every attack, and what each defensive cooldown of a discipline does against it, with or without gear."""
        with self._lock:
            fight = self._raid_fights().get(key)
            if fight is None:
                return None
            cooldowns, attacks, passed = self._cooldowns(discipline, gear), self._fight_attacks(key), self._passed_on(key)
            names = self._fight_names()[key]
            return {
                "key": key, "raid": names["operation"], "title": fight_title(key)[1], "name": names["name"], "names": self._boss_names(key, fight),
                "place": None if names["operation"] else names["place"],
                "minor": MINOR, "with_gear": len(self._cooldowns(discipline)) - len(self._cooldowns(discipline, False)), "modes": [mode for mode in MODES if any(mode in row["modes"] for row in attacks)],
                "cooldowns": [{**{k: v for k, v in row.items() if k != "protections"},
                               "rules": rules(row["protections"]),
                               "seconds": max((p["seconds"] or 0 for p in row["protections"] if not p["late"]), default=0)} for row in cooldowns],
                "awhile": self._awhile[key],
                "attacks": [{**row, "modes": [mode for mode in MODES if mode in row["modes"]], "cooldowns": sorted(row["cooldowns"]),
                             "hits": [{k: v for k, v in hit.items() if k != "tags"} for hit in row["hits"]],
                             "answers": self._answers(row, cooldowns, passed)}
                            for row in attacks],
            }

    def plan(self, key: str) -> dict[str, Any] | None:
        """One fight: every enemy with its phases, what starts them, and its attacks, for each mode."""
        with self._lock:
            if self._raid_fights().get(key) is None:
                return None
            if key not in self._plans:
                self._plans[key] = saved_plan(self._db_path, key, self.meta["built"], lambda: self._new_plan(key))
            return self._plans[key]

    def story(self, fqn: str, mode: str) -> dict[str, Any] | None:
        """One attack of a boss from start to end, over every ability it sets off."""
        with self._lock:
            fight = fqn.split(".boss.")[0]
            if fight != self._story_raid:
                self._story_raid, self._story_cache = fight, {}
            return story(self, fqn, mode, self._story_cache)

    def _new_plan(self, key: str) -> dict[str, Any]:
        raid = key.rsplit(".", 1)[0]
        if raid != self._plan_raid:  # what is read for one raid is only kept until another one is opened
            self._plan_raid, self._plan_cache = raid, {}
        modes = self._fight_names()[key]["modes"]
        return fight_plan(self, key, [mode for mode in MODES if mode in modes], self._plan_cache)

    def _tags_of(self, discipline: str) -> dict[str, dict[str, Any]] | None:
        """`tag_index` of what a discipline can have, or with "" of every ability, talent and gear effect of players."""
        if discipline:
            found = self._class(discipline)
            if found is None:
                return None
            if "tag_index" not in found:
                found["tag_index"] = tag_index(((one.payload, one.mentions) for one in found["loaded"]), self._stats)
            return found["tag_index"]
        if self._tag_index is None:
            payloads = (json.loads(text) for text, in self._db.execute("SELECT json FROM payloads ORDER BY fqn"))
            self._tag_index = tag_index(((payload, mentions(payload)) for payload in payloads), self._stats)
        return self._tag_index

    def tags(self, discipline: str = "") -> list[list[Any]] | None:
        """Every tag that a discipline (or with "" any player ability) has or uses, with how many do."""
        with self._lock:
            index = self._tags_of(discipline)
            return None if index is None else counted(index)

    def tag(self, tag: str, discipline: str = "") -> dict[str, Any] | None:
        """Who has a tag and who uses it, and the same two numbers for all classes together."""
        with self._lock:
            index, nobody = self._tags_of(discipline), {"has": {}, "uses": {}}
            if index is None or not is_tag(tag):
                return None
            row, everywhere = index.get(tag, nobody), self._tags_of("").get(tag, nobody)
            known = self._class(discipline)["rows"] if discipline else {key: {**one, "styles": sorted(self._styles().get(key, ()))}
                                                                         for key, one in self.summaries([*row["has"], *row["uses"]]).items()}

        def rows(part: dict[str, Any], key: str) -> list[dict[str, Any]]:
            shown = ("name", "item", "icon", "kind", "status", "level", "styles")
            made = [{"fqn": fqn, **{name: known[fqn][name] for name in shown if known[fqn].get(name)}, key: value} for fqn, value in part.items()]
            return sorted(made, key=lambda one: ((one.get("item") or one.get("name") or one["fqn"]).lower(), one["fqn"]))

        return {"tag": tag, "has": rows(row["has"], "on"), "uses": rows(row["uses"], "links"), "everywhere": [len(everywhere["has"]), len(everywhere["uses"])]}

    def search(self, text: str, limit: int = 200) -> list[dict[str, Any]]:
        """Combat names first, then tags, then node paths; every word has to appear. A number looks up that node ID."""
        words = text.lower().split()
        if not words:
            return []
        likes = ["%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" for w in words]

        def where(column: str) -> str:
            return " AND ".join([f"{column} LIKE ? ESCAPE '\\'"] * len(likes))

        with self._lock:
            hits: dict[str, dict[str, Any]] = {}
            if len(words) == 1 and words[0].isdigit():
                entry = self.entry_by_id(words[0])
                if entry:
                    hits[entry.fqn] = {"fqn": entry.fqn, "class": entry.base_class_name}
            for fqn, name, icon, kind in self._db.execute(
                f"SELECT fqn, name, icon, kind FROM payloads WHERE {where('name')} ORDER BY length(name), fqn LIMIT ?",
                (*likes, limit),
            ):
                hits.setdefault(fqn, {"fqn": fqn, "name": name, "icon": icon, "kind": kind})
            for tag, has, uses in counted(self._tags_of("")):
                if len(hits) < limit and all(word in tag or word in tag.replace("_", " ") for word in words):
                    hits[tag] = {"fqn": tag, "tag": [has, uses]}
            if len(hits) < limit:
                for fqn, cls in self._db.execute(
                    f"SELECT fqn, class FROM nodes WHERE {where('fqn')} AND fqn NOT LIKE '%/%' LIMIT ?",
                    (*likes, limit - len(hits)),
                ):
                    hits.setdefault(fqn, {"fqn": fqn, "class": cls})
        known = self.summaries([f for f, row in hits.items() if "kind" not in row])
        return [{**row, **known.get(fqn, {})} for fqn, row in hits.items()]

    def game_changed(self) -> bool:
        """True when the game archives differ from the ones this database was built from."""
        try:
            archives = discover_archives(Path(self.meta["assets"]), pts=self.meta["pts"])
            return bool(archives) and _archive_signature(archives) != self.meta["archives"]
        except OSError:
            return False
