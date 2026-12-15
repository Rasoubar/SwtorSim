"""Configuration constants, GOM node IDs, FQN prefixes, and directory paths for the extractor."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

JEDIHASH_URL = "http://swtor.jedipedia.net/ajax/getFileNames.php?env=all&format=easymyp"
GOM_JS_URL = "https://swtor.jedipedia.net/static/js/reader/gom.js"
FNV1A64_JS_URL = (
    "https://swtor.jedipedia.net/static/js/reader/lib/fnv1a64.js"
)

DATA_DIR = Path("data/extractor")
WORK_DIR = Path("data/extractor/live/extract_work")
OUTPUT_DIR = Path("data/extractor/live/extracted")
ICONS_DIR = Path("data/extractor/live/icons")

# FQN prefixes whose nodes are followed during combat graph traversal.
COMBAT_FQN_PREFIXES = (
    "apc.",
    "abl.",
    "tal.",
    "dis.",
)

ABILITY_REPLACEMENT_NODE_ID = "16141053964861013368"
STANDARD_RATING_INFO_NODE_ID = "16140953577088069180"

# Combat curve tables. FQNs differ from the names used in the parsed JSON.
DERIVED_STAT_MODIFIERS_FQN = "modDerivedStatModifiersList"
DERIVED_STAT_MAPPING_FQN = "modDerivedStatMappingList"
COMBAT_SYSTEMS_PER_LEVEL_FQN = "dcvCombatSystemsPerLevelPrototype"
STANDARD_DAMAGE_FQN = "cbtStandardDamageInfo"
STANDARD_HEALING_FQN = "cbtStandardHealingInfo"

DEFAULT_ITEM_RATING = 380
PTS_ITEM_RATING = 380


def default_item_rating(pts: bool) -> int:
    """Item rating used for relic/adrenal stat amounts when --item-rating is not given."""
    return PTS_ITEM_RATING if pts else DEFAULT_ITEM_RATING

ORIGIN_STORIES = (
    "agent",
    "bounty_hunter",
    "jedi_consular",
    "jedi_knight",
    "sith_inquisitor",
    "sith_warrior",
    "smuggler",
    "trooper",
)

# Combat-relevant item ability trees that are not reachable from player APC nodes.
ITEM_ABILITY_FQN_PREFIXES = (
    "abl.itm.legendary",
    "abl.itm.tactical.sow",
)

# Individual abilities not reachable from player APC nodes but needed for simulation.
ALWAYS_EXTRACTED_ABILITY_FQNS = (
    "abl.npc.ability.utility.training_dummy_armor_debuff",
)

# Adrenal item abilities not reachable from player APC nodes.
ADRENAL_ABILITY_FQNS = (
    "abl.itm.potion.biochem.adrenal.critical.prototype.grade11",
    "abl.itm.potion.biochem.adrenal.alacrity.artifact.grade11",
    "abl.itm.potion.biochem.adrenal.atk.artifact.grade11",
    "abl.itm.potion.biochem.adrenal.heal.artifact.grade11",
)

RELIC_ABILITY_FQN_PREFIX = "abl.itm.relic"
RELIC_SCALES_WITH_ITEM_RATING_SEGMENT = "scales_with_item_rating"

# Item nodes for tactical and legendary implants (name lookup via itm.stb).
ITEM_FQN_PREFIXES = (
    "itm.legendary",
    "itm.tactical.sow",
)

# Ability effect ID list on abl nodes.
ABL_EFFECT_IDS_FIELD = "4611686061870631192"

APC_LIST_FIELD_IDS = frozenset(
    {
        "4611686061183631195",  # ablPackageAbilitiesList
        "4611686313312184003",  # ablPackageActiveAbilitiesList
        "4611690220002920194",  # ablPackageConditionalAbilitiesList
        "4611686296953210012",  # ablPackageTalentsList
        "4611686093816269991",  # ablPackageSpecList
    }
)

COMBAT_REF_FIELD_IDS = APC_LIST_FIELD_IDS | {ABL_EFFECT_IDS_FIELD}

# Loc retriever inner field IDs.
LOC_STR_ID_FIELD = "4611686093000569992"
LOC_STR_BUCKET_FIELD = "4611686093000569993"
# English language key in loc retriever lookup lists.
LOC_ENGLISH_KEY = "15685385242400905286"

# Integer fields on disDisciplineInfo that store STB string IDs.
SKILL_TREES_STB_BUCKET = "gui.abl.player.skill_trees"

STB_STRING_FIELD_BUCKETS: dict[str, str] = {
    "4611686359990757004": SKILL_TREES_STB_BUCKET,  # disDisciplinePackageName
    "4611686359990757005": SKILL_TREES_STB_BUCKET,  # disDisciplineTabName
}

# Jedipedia: integer values under effParam_Results are this enum (1-based).
RESULTS_ENUM_ID = "4611686018505192446"
LOOKUP_LIST_VALUE_ENUM_BY_KEY: dict[str, str] = {
    "effParam_Results": RESULTS_ENUM_ID,
}


@dataclass
class ExtractorConfig:
    assets_path: Path
    force_hash_update: bool = False
    pts: bool = False
    keep_work_files: bool = False
    item_rating: int = DEFAULT_ITEM_RATING
    extract_icons: bool = False
    parsed_only: bool = False
    output_dir_override: Path | None = None
    patch: str | None = None

    @property
    def data_dir(self) -> Path:
        if self.output_dir_override:
            return self.output_dir_override
        if self.pts:
            return Path("data/extractor/pts")
        return Path("data/extractor/live")

    @property
    def work_dir(self) -> Path:
        if self.pts:
            return Path("data/extractor/pts/extract_work")
        return WORK_DIR

    @property
    def icons_dir(self) -> Path:
        if self.pts:
            return Path("data/extractor/pts/icons")
        return ICONS_DIR

    @property
    def output_dir(self) -> Path:
        if self.pts:
            return Path("data/extractor/pts/extracted")
        return OUTPUT_DIR
