"""Command-line interface and pipeline orchestration for the SWTOR game data extractor."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from extractor.config import (
    ABILITY_REPLACEMENT_NODE_ID,
    ALWAYS_EXTRACTED_ABILITY_FQNS,
    DATA_DIR,
    DEFAULT_ITEM_RATING,
    default_item_rating,
    ExtractorConfig,
    ITEM_ABILITY_FQN_PREFIXES,
    ORIGIN_STORIES,
    PTS_ITEM_RATING,
    RELIC_ABILITY_FQN_PREFIX,
    RELIC_SCALES_WITH_ITEM_RATING_SEGMENT,
)
from extractor.abilities import build_abilities
from extractor.adrenals import build_adrenals
from extractor.classic import ClassicTrees, build_skill_trees
from extractor.classic_gear import ClassicGear, build_gear
from extractor.combat_curves import build_combat_curves
from extractor.disciplines import build_disciplines
from extractor.mod_stats import use_stat_labels_from
from extractor.talents import build_talents
from extractor.dump import write_node_dump
from extractor.extract import extract_relevant_files
from extractor.gear import build_gear_abilities_talents
from extractor.icons import extract_ability_icons
from extractor.relics import build_relics
from extractor.weapon_damage import build_weapon_damage
from extractor.standard_rating import (
    load_standard_rating_table,
    standard_rating_for_item_rating,
)
from extractor.gom.gom import GomLookup, parse_gom_js
from extractor.gom_cache import ensure_jedipedia_gom_js
from extractor.graph import (
    BucketStore,
    discover_adrenal_ability_nodes,
    discover_apc_base_nodes,
    discover_dis_nodes,
    discover_item_ability_nodes,
    discover_scaled_relic_ability_nodes,
    traverse_combat_graph,
)
from extractor.stable_ids import (
    TagResolver,
    ensure_jedipedia_fnv1a64_js,
)
from extractor.strings import StringResolver


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Extract and parse SWTOR combat-relevant GOM nodes to JSON."
    )
    parser.add_argument(
        "--assets",
        type=Path,
        required=True,
        help="Path to SWTOR Assets folder containing .tor archives",
    )
    parser.add_argument(
        "--force-hash-update",
        action="store_true",
        help=(
            "Re-download Jedipedia hash list, gom.js, and fnv1a64.js "
            "even if cached copies exist"
        ),
    )
    environment = parser.add_mutually_exclusive_group()
    environment.add_argument(
        "--classic",
        action="store_true",
        help="Extract a SWTOR Classic client (skill trees, no disciplines) to data/extractor/classic/",
    )
    environment.add_argument(
        "--pts",
        action="store_true",
        help="Use PTS (_test_) archives instead of live",
    )
    parser.add_argument(
        "--keep-work",
        action="store_true",
        help="Keep intermediate extracted files in data/extract_work",
    )
    parser.add_argument(
        "--item-rating",
        type=int,
        default=None,
        help=(
            "Item rating used to resolve relic standard-rating scaled amounts "
            f"(default: {DEFAULT_ITEM_RATING} for live, {PTS_ITEM_RATING} for PTS)"
        ),
    )
    parser.add_argument(
        "--extract-icons",
        action="store_true",
        help=(
            "Extract referenced ability/effect icons from gfx TOR archives "
            "and write PNGs to data/extractor/<live|pts>/icons/ "
            "(served by the web GUI)"
        ),
    )
    parser.add_argument(
        "--parsed-only",
        action="store_true",
        help=(
            "Only write final parsed data (disciplines, abilities, talents, gear, relics); "
            "skip the ~400MB raw GOM node dump in extracted/"
        ),
    )
    parser.add_argument(
        "--patch",
        type=str,
        default=None,
        help="Optional game patch label (e.g. '8.0', '8.0.1') saved to data/extractor/<live|pts>/patch.json",
    )
    return parser


def run_extraction(config: ExtractorConfig) -> Path | None:
    gom_js_path = ensure_jedipedia_gom_js(
        DATA_DIR, force_download=config.force_hash_update
    )
    gom_names = parse_gom_js(gom_js_path)
    fnv1a64_js_path = ensure_jedipedia_fnv1a64_js(
        DATA_DIR,
        force_download=config.force_hash_update,
    )
    tag_resolver = TagResolver.from_jedipedia_js(fnv1a64_js_path)

    resources_root, hash_dictionary = extract_relevant_files(
        config.assets_path,
        config.work_dir,
        DATA_DIR,
        force_hash_update=config.force_hash_update,
        pts=config.pts,
    )

    gom = GomLookup.from_resources(resources_root, names=gom_names)
    store = BucketStore(resources_root)
    store.build_index(gom)

    strings = StringResolver(resources_root)
    if config.classic:
        return _build_classic(config, gom, store, strings, tag_resolver, hash_dictionary)

    dis_roots = discover_dis_nodes(store)
    if not dis_roots:
        raise RuntimeError(
            "No discipline root nodes found. Expected dis.* nodes in bucket index."
        )
    item_ability_roots = [
        *discover_item_ability_nodes(store),
        *discover_scaled_relic_ability_nodes(store),
        *discover_adrenal_ability_nodes(store),
    ]
    base_apc_roots = discover_apc_base_nodes(store, ORIGIN_STORIES)

    records = traverse_combat_graph(
        store,
        gom,
        strings,
        roots=dis_roots,
        additional_roots=[
            *item_ability_roots,
            *base_apc_roots,
            *ALWAYS_EXTRACTED_ABILITY_FQNS,
        ],
        additional_node_ids=[ABILITY_REPLACEMENT_NODE_ID],
        tag_resolver=tag_resolver,
    )

    dis_count = sum(
        1 for record in records.values() if record.entry.fqn.startswith("dis.")
    )
    item_ability_counts = {
        prefix: sum(
            1
            for record in records.values()
            if record.entry.fqn == prefix
            or record.entry.fqn.startswith(f"{prefix}.")
        )
        for prefix in ITEM_ABILITY_FQN_PREFIXES
    }
    scaled_relic_count = sum(
        1
        for record in records.values()
        if record.entry.fqn.startswith(f"{RELIC_ABILITY_FQN_PREFIX}.")
        and f".{RELIC_SCALES_WITH_ITEM_RATING_SEGMENT}" in record.entry.fqn
    )
    adrenal_count = len(discover_adrenal_ability_nodes(store))

    index_path: Path | None = None
    if not config.parsed_only:
        index_path = write_node_dump(
            records,
            config.output_dir,
            dis_roots,
            included_fqn_prefixes=ITEM_ABILITY_FQN_PREFIXES,
            flat_node_ids=frozenset({ABILITY_REPLACEMENT_NODE_ID}),
        )

    disciplines_dir = config.data_dir / "disciplines"
    discipline_count = build_disciplines(records, disciplines_dir)

    parsed_dir = config.data_dir / "parsed"
    icon_stems: set[str] = set()
    talent_count = build_talents(records, parsed_dir, icon_stems=icon_stems)
    standard_rating_table = load_standard_rating_table(store, gom, strings)
    standard_rating = standard_rating_for_item_rating(
        standard_rating_table,
        config.item_rating,
    )
    ability_count, abl_icon_stems = build_abilities(
        records,
        parsed_dir,
        standard_rating=standard_rating,
    )
    icon_stems.update(abl_icon_stems)

    icon_count = 0
    if config.extract_icons:
        icon_count = extract_ability_icons(
            icon_stems,
            assets_path=config.assets_path,
            output_dir=config.icons_dir,
            hash_dictionary=hash_dictionary,
            pts=config.pts,
            keep_work_dir=config.work_dir if config.keep_work_files else None,
        )

    gear_path = config.data_dir / "gear_abilities_talents.json"
    gear_count = build_gear_abilities_talents(store, gom, strings, gear_path)

    relics_path = config.data_dir / "relics.json"
    relic_count = build_relics(records, relics_path)

    adrenals_path = config.data_dir / "adrenals.json"
    adrenal_list_count = build_adrenals(store, adrenals_path)

    combat_curves_path = config.data_dir / "combat_curves.json"
    build_combat_curves(store, gom, combat_curves_path)

    weapon_damage_path = config.data_dir / "weapon_damage.json"
    weapon_rating_count = build_weapon_damage(store, gom, strings, weapon_damage_path)

    if not config.keep_work_files and config.work_dir.exists():
        shutil.rmtree(config.work_dir, ignore_errors=True)

    if not config.parsed_only:
        print(f"Wrote {len(records)} nodes to {config.output_dir}")
        print(f"Index: {index_path}")
    else:
        print(f"[INFO] --parsed-only enabled: skipped raw node dump in {config.output_dir}")

    print(f"dis.* nodes extracted: {dis_count}")
    print(f"Base APC nodes seeded: {len(base_apc_roots)}")
    print(f"Wrote {discipline_count} discipline files to {disciplines_dir}")
    print(f"Wrote {talent_count} talent files to {parsed_dir / 'tal'}")
    print(f"Wrote {ability_count} ability files to {parsed_dir / 'abl'}")
    if config.extract_icons:
        print(f"Wrote {icon_count} icon files to {config.icons_dir}")
    print(
        f"Relic standard rating resolved for item rating {config.item_rating}: "
        f"{standard_rating}"
    )
    print(f"Wrote {gear_count} gear entries to {gear_path}")
    print(f"Wrote {relic_count} relics to {relics_path}")
    print(f"Wrote {adrenal_list_count} adrenals to {adrenals_path}")
    print(f"Wrote combat curves to {combat_curves_path}")
    print(f"Wrote weapon damage ({weapon_rating_count} item ratings) to {weapon_damage_path}")
    if config.patch:
        patch_path = config.data_dir / "patch.json"
        patch_path.write_text(json.dumps({"patch": config.patch.strip()}, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote patch metadata ({config.patch.strip()}) to {patch_path}")
    print(f"Known tag hashes loaded: {len(tag_resolver.tags_by_hash)}")
    for prefix, count in item_ability_counts.items():
        print(f"{prefix} nodes extracted: {count}")
    print(
        f"{RELIC_ABILITY_FQN_PREFIX}.*.{RELIC_SCALES_WITH_ITEM_RATING_SEGMENT} "
        f"nodes extracted: {scaled_relic_count}"
    )
    print(f"Adrenal ability nodes extracted: {adrenal_count}")
    return index_path


def _build_classic(
    config: ExtractorConfig,
    gom: GomLookup,
    store: BucketStore,
    strings: StringResolver,
    tag_resolver: TagResolver,
    hash_dictionary: dict[int, str],
) -> Path | None:
    """SWTOR Classic: start from the skill tree packages and player gear; there are no disciplines or tacticals."""
    use_stat_labels_from(config.work_dir / "resources" / "systemgenerated" / "client.gom")
    classic = ClassicTrees(store, gom, strings)
    packages = classic.package_fqns()
    gear = ClassicGear(store, gom, strings)
    items = gear.items()
    records = traverse_combat_graph(
        store,
        gom,
        strings,
        roots=packages,
        additional_roots=[*packages, *gear.ability_roots(items)],
        tag_resolver=tag_resolver,
    )

    index_path = None if config.parsed_only else write_node_dump(records, config.output_dir, packages)
    parsed_dir = config.data_dir / "parsed"
    icon_stems: set[str] = set()
    talent_count = build_talents(records, parsed_dir, icon_stems=icon_stems, all_ranks=True)
    ability_count, ability_icons = build_abilities(records, parsed_dir)
    icon_stems |= ability_icons
    class_count = build_skill_trees(classic, config.data_dir / "skill_trees")
    build_combat_curves(store, gom, config.data_dir / "combat_curves.json")
    item_counts = build_gear(gear, items, config.data_dir)
    if config.extract_icons:
        icon_count = extract_ability_icons(
            icon_stems,
            assets_path=config.assets_path,
            output_dir=config.icons_dir,
            hash_dictionary=hash_dictionary,
        )
        print(f"Wrote {icon_count} icon files to {config.icons_dir}")
    if not config.keep_work_files and config.work_dir.exists():
        shutil.rmtree(config.work_dir, ignore_errors=True)

    print(f"Wrote items to {config.data_dir / 'items'}: {item_counts}")
    print(f"Wrote {class_count} skill tree files to {config.data_dir / 'skill_trees'}")
    print(f"Wrote {talent_count} talent files to {parsed_dir / 'tal'}")
    print(f"Wrote {ability_count} ability files to {parsed_dir / 'abl'}")
    if index_path is not None:
        print(f"Wrote {len(records)} nodes to {config.output_dir}")
    return index_path


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    config = ExtractorConfig(
        assets_path=args.assets,
        force_hash_update=args.force_hash_update,
        pts=args.pts,
        classic=args.classic,
        keep_work_files=args.keep_work,
        item_rating=(
            args.item_rating
            if args.item_rating is not None
            else default_item_rating(args.pts)
        ),
        extract_icons=args.extract_icons,
        parsed_only=args.parsed_only,
        patch=(args.patch.strip() if args.patch else None),
    )

    try:
        run_extraction(config)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
