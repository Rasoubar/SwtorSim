"""Build static JSON data for the SwtorSim Rotation Chart Builder.

Generates:
  - chart_catalog.json      (48 disciplines, active abilities, skill trees, tacticals, implants, icon_index)
  - chart_ability_map.json  (Imperial <-> Republic mirror map from data/mirrors_<env>.json)

100% self-contained inside SwtorSim: reads directly from
data/extractor/<env>/{parsed,disciplines,icons,gear_abilities_talents.json}
and data/mirrors_<env>.json.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

SWTORSIM_ROOT = Path(__file__).resolve().parents[1]

IMP_CLASSES = {
    "sith_inquisitor",
    "sith_warrior",
    "agent",
    "bounty_hunter",
}
PUB_CLASSES = {
    "jedi_consular",
    "jedi_knight",
    "smuggler",
    "trooper",
}

COMBAT_STYLE_META: dict[str, tuple[str, str, set[str]]] = {
    "assassin": ("imp", "inq_con", {"sin_shad"}),
    "shadow": ("pub", "inq_con", {"sin_shad"}),
    "sorcerer": ("imp", "inq_con", {"sorc_sage"}),
    "sage": ("pub", "inq_con", {"sorc_sage"}),
    "juggernaut": ("imp", "war_kni", {"jug_guar", "jug_gua"}),
    "guardian": ("pub", "war_kni", {"jug_guar", "jug_gua"}),
    "marauder": ("imp", "war_kni", {"mar_sen"}),
    "sentinel": ("pub", "war_kni", {"mar_sen"}),
    "operative": ("imp", "age_smu", {"op_sco", "ope_sco"}),
    "scoundrel": ("pub", "age_smu", {"op_sco", "ope_sco"}),
    "sniper": ("imp", "age_smu", {"sni_gun"}),
    "gunslinger": ("pub", "age_smu", {"sni_gun"}),
    "mercenary": ("imp", "bou_tro", {"merc_com", "mer_com"}),
    "commando": ("pub", "bou_tro", {"merc_com", "mer_com"}),
    "powertech": ("imp", "bou_tro", {"pow_vang", "powertech"}),
    "specialist": ("pub", "bou_tro", {"pow_vang", "powertech"}),
}

SPEC_AND_CLASS_MIRRORS: dict[str, str] = {
    "assassin": "shadow",
    "sorcerer": "sage",
    "juggernaut": "guardian",
    "marauder": "sentinel",
    "operative": "scoundrel",
    "sniper": "gunslinger",
    "mercenary": "commando",
    "powertech": "vanguard",
    "hatred": "serenity",
    "deception": "infiltration",
    "darkness": "kinetic_combat",
    "madness": "balance",
    "lightning": "telekinetics",
    "corruption": "seer",
    "vengeance": "vigilance",
    "rage": "focus",
    "immortal": "defense",
    "annihilation": "watchman",
    "carnage": "combat",
    "fury": "concentration",
    "lethality": "ruffian",
    "concealment": "scrapper",
    "medicine": "sawbones",
    "virulence": "dirty_fighting",
    "engineering": "saboteur",
    "marksmanship": "sharpshooter",
    "innovative_ordnance": "assault_specialist",
    "arsenal": "gunnery",
    "bodyguard": "combat_medic",
    "pyrotech": "plasmatech",
    "advanced_prototype": "tactics",
    "shield_tech": "shield_specialist",
}


def norm_key(text: str) -> str:
    s = text.strip().lower().replace("\u2019", "'")
    return re.sub(r"[^a-z0-9]+", "", s)


def ability_name_to_map_key(name: str) -> str:
    cleaned = name.strip().lower().replace("\u2019", "'")
    return re.sub(r"[^a-z0-9'-]+", "_", cleaned).strip("_")


def classify_fqn(fqn: str) -> str:
    parts = [p for p in fqn.split(".") if p]
    for p in parts[1:]:
        if p in IMP_CLASSES:
            return "imp"
        if p in PUB_CLASSES:
            return "pub"
    return "shared"


def _load_parsed_nodes(parsed_dir: Path) -> dict[str, dict[str, Any]]:
    by_fqn: dict[str, dict[str, Any]] = {}
    for sub in ("abl", "tal"):
        sub_dir = parsed_dir / sub
        if not sub_dir.is_dir():
            continue
        for json_file in sorted(sub_dir.rglob("*.json")):  # disk order differs per system; the first match wins
            try:
                data = json.loads(json_file.read_text(encoding="utf-8"))
            except Exception:
                continue
            fqn = str(data.get("fqn") or "").strip()
            if fqn:
                by_fqn[fqn] = data
    return by_fqn


def build_chart_catalog_data(
    env: str = "live",
    swtorsim_root: Path = SWTORSIM_ROOT,
    available_icons: set[str] | None = None,
) -> dict[str, Any]:
    """Builds the chart_catalog.json payload for the given SwtorSim environment."""
    env_dir = swtorsim_root / "data" / "extractor" / env
    parsed_dir = env_dir / "parsed"
    disciplines_dir = env_dir / "disciplines"
    gear_path = env_dir / "gear_abilities_talents.json"
    icons_dir = env_dir / "icons"

    if available_icons is None:
        available_icons = set()
        if icons_dir.is_dir():
            for f in icons_dir.glob("*.png"):
                available_icons.add(f.name.lower())

    by_fqn = _load_parsed_nodes(parsed_dir)

    def icon_url_for_node(node: dict[str, Any]) -> str:
        raw = str(node.get("icon") or "").strip().lower()
        if not raw:
            return ""
        if not raw.endswith(".png"):
            raw = f"{raw}.png"
        if raw in available_icons:
            return f"icons/{raw}"
        return ""

    # Fallback icon_index by faction (active abl.* nodes win over passives/talents)
    icon_index: dict[str, dict[str, str]] = {"imp": {}, "pub": {}, "shared": {}}
    ordered_nodes = sorted(
        by_fqn.values(),
        key=lambda n: (
            str(n.get("type") or "").lower() == "passive",
            str(n.get("fqn") or "").lower().startswith("tal."),
        ),
    )
    for node in ordered_nodes:
        name = str(node.get("name") or "").strip()
        url = icon_url_for_node(node)
        if not name or not url:
            continue
        nk = norm_key(name)
        if not nk:
            continue
        fac = classify_fqn(str(node.get("fqn") or ""))
        if nk not in icon_index[fac]:
            icon_index[fac][nk] = url
        if nk not in icon_index["shared"]:
            icon_index["shared"][nk] = url

    # Load gear tacticals & implants
    tactical_entries: list[tuple[str, str]] = []
    implant_entries: list[tuple[str, str]] = []
    if gear_path.is_file():
        gear = json.loads(gear_path.read_text(encoding="utf-8"))
        for raw_name, fqn in sorted(gear.items()):
            if not isinstance(fqn, str):
                continue
            if ".tactical." in fqn:
                tactical_entries.append((raw_name, fqn))
            elif ".legendary." in fqn:
                clean_name = re.sub(r"\s+Package$", "", raw_name).strip()
                implant_entries.append((clean_name, fqn))

    def filter_gear_for_style(
        entries: list[tuple[str, str]],
        origin_tag: str,
        style_tags: set[str],
    ) -> list[str]:
        specific: list[str] = []
        generic: list[str] = []
        alt_origin = "bh_tr" if origin_tag == "bou_tro" else origin_tag
        for name, fqn in entries:
            parts = set(fqn.lower().split("."))
            if parts & style_tags:
                specific.append(name)
            elif "generic" in parts:
                generic.append(name)
            elif (origin_tag in parts or alt_origin in parts) and not any(
                tag in parts
                for _, _, other_tags in COMBAT_STYLE_META.values()
                for tag in other_tags
                if tag not in style_tags
            ):
                specific.append(name)
        seen: set[str] = set()
        result: list[str] = []
        for item in sorted(specific) + sorted(generic):
            if item not in seen:
                seen.add(item)
                result.append(item)
        return result

    disciplines: list[dict[str, Any]] = []
    if disciplines_dir.is_dir():
        for style_dir in sorted(disciplines_dir.iterdir()):
            if not style_dir.is_dir():
                continue
            style_key = style_dir.name.lower()
            faction, origin_tag, style_tags = COMBAT_STYLE_META.get(
                style_key, ("imp", "", set())
            )
            style_tacticals = filter_gear_for_style(tactical_entries, origin_tag, style_tags)
            style_implants = filter_gear_for_style(implant_entries, origin_tag, style_tags)

            for disc_file in sorted(style_dir.glob("*.json")):
                data = json.loads(disc_file.read_text(encoding="utf-8"))
                class_name = str(data.get("tab_name") or style_key.title()).strip()
                spec_name = str(data.get("package_name") or disc_file.stem.replace("_", " ").title()).strip()

                seen_names: set[str] = set()
                abilities: list[dict[str, Any]] = []

                def add_ability_fqn(fqn_raw: str, from_tree: bool = False) -> None:
                    fqn_str = str(fqn_raw).strip()
                    if not fqn_str or fqn_str.lower().startswith("tal."):
                        return
                    node = by_fqn.get(fqn_str)
                    if not node:
                        return
                    if str(node.get("type") or "").lower() == "passive":
                        return
                    name = str(node.get("name") or "").strip()
                    if not name:
                        return
                    nk = norm_key(name)
                    if nk in seen_names:
                        return
                    seen_names.add(nk)

                    url = icon_url_for_node(node) or icon_index[faction].get(nk) or icon_index["shared"].get(nk, "")
                    triggers_gcd = node.get("triggers_gcd")
                    if triggers_gcd is None:
                        base_gcd = node.get("base_gcd")
                        off_gcd = base_gcd is not None and float(base_gcd) <= 0.0
                    else:
                        off_gcd = not bool(triggers_gcd)

                    abilities.append(
                        {
                            "name": name,
                            "key": name.replace(" ", "_"),
                            "off_gcd": off_gcd,
                            "from_tree": from_tree,
                            "icon_url": url,
                        }
                    )

                for fqn in data.get("active_abilities", []):
                    add_ability_fqn(fqn, from_tree=False)

                skill_tree: list[dict[str, Any]] = []
                raw_tree = data.get("skill_tree") or {}
                for lvl_str in sorted(raw_tree.keys(), key=lambda s: int(s) if s.isdigit() else 0):
                    lvl_num = int(lvl_str) if lvl_str.isdigit() else lvl_str
                    choices_list: list[dict[str, str]] = []
                    slots = raw_tree[lvl_str]
                    if isinstance(slots, dict):
                        for slot_key in sorted(slots.keys(), key=lambda s: int(s) if s.isdigit() else 0):
                            fqns = slots[slot_key]
                            if not fqns:
                                continue
                            primary_fqn = str(fqns[0]).strip()
                            add_ability_fqn(primary_fqn, from_tree=True)
                            node = by_fqn.get(primary_fqn)
                            if node and str(node.get("name") or "").strip():
                                name = str(node["name"]).strip()
                                nk = norm_key(name)
                                url = (
                                    icon_url_for_node(node)
                                    or icon_index[faction].get(nk)
                                    or icon_index["shared"].get(nk, "")
                                )
                                choices_list.append({"name": name, "icon_url": url})
                    if choices_list:
                        skill_tree.append({"level": lvl_num, "choices": choices_list})

                abilities.sort(key=lambda a: (a["off_gcd"], a["name"].lower()))

                disciplines.append(
                    {
                        "id": f"{style_key}/{disc_file.stem}",
                        "class_key": style_key,
                        "class_name": class_name,
                        "spec_name": spec_name,
                        "display_name": f"{spec_name} {class_name}",
                        "faction": faction,
                        "abilities": abilities,
                        "skill_tree": skill_tree,
                        "tacticals": style_tacticals,
                        "implants": style_implants,
                    }
                )

    disciplines.sort(key=lambda d: (d["faction"], d["class_name"], d["spec_name"]))

    return {
        "disciplines": disciplines,
        "all_tacticals": sorted({name for name, _ in tactical_entries}),
        "all_implants": sorted({name for name, _ in implant_entries}),
        "icon_index": icon_index,
    }


def build_chart_ability_map_data(
    env: str = "live",
    swtorsim_root: Path = SWTORSIM_ROOT,
) -> dict[str, dict[str, str]]:
    """Builds the chart_ability_map.json payload from SwtorSim's mirrors_<env>.json."""
    ability_map: dict[str, str] = dict(SPEC_AND_CLASS_MIRRORS)
    mirrors_path = swtorsim_root / "data" / f"mirrors_{env}.json"
    if mirrors_path.is_file():
        entries = json.loads(mirrors_path.read_text(encoding="utf-8"))
        for entry in entries:
            imp_name = str(entry.get("imp_name") or "").strip()
            rep_name = str(entry.get("rep_name") or "").strip()
            if not imp_name or not rep_name:
                continue
            imp_key = ability_name_to_map_key(imp_name)
            pub_key = ability_name_to_map_key(rep_name)
            if imp_key and pub_key and imp_key not in ability_map:
                ability_map[imp_key] = pub_key

    return {"ability_map": ability_map}


def write_chart_data(
    dist_dir: Path,
    env: str = "live",
    swtorsim_root: Path = SWTORSIM_ROOT,
    available_icons: set[str] | None = None,
) -> tuple[dict[str, Any], dict[str, dict[str, str]]]:
    """Generates chart_catalog.json and chart_ability_map.json into dist_dir."""
    catalog = build_chart_catalog_data(env=env, swtorsim_root=swtorsim_root, available_icons=available_icons)
    (dist_dir / "chart_catalog.json").write_text(
        json.dumps(catalog, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    ability_map = build_chart_ability_map_data(env=env, swtorsim_root=swtorsim_root)
    (dist_dir / "chart_ability_map.json").write_text(
        json.dumps(ability_map, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return catalog, ability_map


if __name__ == "__main__":
    out_dir = SWTORSIM_ROOT / "dist"
    out_dir.mkdir(parents=True, exist_ok=True)
    cat, amap = write_chart_data(out_dir, env="live")
    print(
        f"[OK] Generated {out_dir / 'chart_catalog.json'}: "
        f"{len(cat['disciplines'])} disciplines, {len(cat['all_tacticals'])} tacticals, "
        f"{len(cat['all_implants'])} implants; "
        f"{len(amap['ability_map'])} mirror entries."
    )
