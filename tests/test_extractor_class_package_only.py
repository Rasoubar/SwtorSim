"""The discipline builder drops abilities that only the class base package grants."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from extractor.disciplines import _build_discipline_payload
from extractor.graph import NodeIndexEntry, NodeRecord
from extractor.node import ParsedNode

CLASS_BASE = "apc.bounty_hunter.base"
STYLE_BASE = "apc.bounty_hunter.powertech.base"
DISC_APC = "apc.bounty_hunter.powertech.shield_tech"
MODS_APC = "apc.bounty_hunter.powertech.shield_tech_mods"


def _record(fqn: str, base_class_name: str, fields: list[dict]) -> NodeRecord:
    return NodeRecord(
        entry=NodeIndexEntry(
            node_id="1",
            fqn=fqn,
            base_class_id="0",
            base_class_name=base_class_name,
            bucket_path="",
            stream_style=1,
            bitset=0,
            content_offset=0,
        ),
        parsed=ParsedNode(),
        resolved_fields=fields,
    )


def _package(fqn: str, abilities: list[str], talents: list[str] | None = None) -> NodeRecord:
    fields = [{"name": "ablPackageAbilitiesList", "value": [{"key": a, "value": []} for a in abilities]}]
    if talents:
        fields.append({"name": "ablPackageTalentsList", "value": {"list": talents}})
    return _record(fqn, "ablPackage", fields)


def _discipline() -> NodeRecord:
    return _record(
        "dis.powertech.shield_tech",
        "disDiscipline",
        [
            {"name": "disDisciplineTabName", "value": "Powertech"},
            {"name": "disDisciplinePackageName", "value": "Shield Tech"},
            {"name": "disDisciplinePackageIds", "value": {"list": [DISC_APC]}},
            {"name": "disDisciplineUtilityPackageId", "value": MODS_APC},
        ],
    )


def _replacements(pairs: list[tuple[str, str]]) -> NodeRecord:
    return _record(
        "ablAbilityReplacementInfoPrototype",
        "ablAbilityReplacementInfo",
        [
            {
                "name": "ablAbilityReplacementMap",
                "value": [{"key": DISC_APC, "value": [{"key": new, "value": old} for new, old in pairs]}],
            }
        ],
    )


class ClassPackageOnlyAbilityTests(unittest.TestCase):
    def _build(self) -> list[str]:
        records = {
            CLASS_BASE: _package(
                CLASS_BASE,
                [
                    "abl.bounty_hunter.thermal_sensor_override",  # class package only: dropped
                    "abl.bounty_hunter.rapid_shots",  # also in the style package: kept
                    "abl.bounty_hunter.kolto_overload",  # also in the discipline package: kept
                    "abl.bounty_hunter.jet_boost",  # also in the utility package: left to the tree
                    "abl.bounty_hunter.flame_burst",  # replaced by the discipline's version: replacement decides
                ],
                talents=["tal.bounty_hunter.skill.fuel_reserves"],  # talents are never dropped
            ),
            STYLE_BASE: _package(STYLE_BASE, ["abl.bounty_hunter.rapid_shots", "abl.bounty_hunter.hunters_boon_passive"]),
            DISC_APC: _package(
                DISC_APC,
                ["abl.bounty_hunter.kolto_overload", "abl.bounty_hunter.skill.shield_tech.flame_burst_plus"],
            ),
            MODS_APC: _package(MODS_APC, ["abl.bounty_hunter.jet_boost"]),
        }
        replacement = _replacements(
            [("abl.bounty_hunter.skill.shield_tech.flame_burst_plus", "abl.bounty_hunter.flame_burst")]
        )
        return _build_discipline_payload(_discipline(), records, replacement)["active_abilities"]

    def test_class_package_only_ability_is_dropped(self):
        self.assertNotIn("abl.bounty_hunter.thermal_sensor_override", self._build())

    def test_ability_granted_by_another_package_is_kept(self):
        active = self._build()
        self.assertIn("abl.bounty_hunter.rapid_shots", active)
        self.assertIn("abl.bounty_hunter.kolto_overload", active)
        self.assertIn("abl.bounty_hunter.hunters_boon_passive", active)

    def test_class_and_utility_package_ability_is_left_to_the_tree(self):
        # Utility package abilities are tree choices, not baseline; a class base listing no longer adds one.
        self.assertNotIn("abl.bounty_hunter.jet_boost", self._build())

    def test_replacement_still_decides(self):
        active = self._build()
        self.assertIn("abl.bounty_hunter.skill.shield_tech.flame_burst_plus", active)
        self.assertNotIn("abl.bounty_hunter.flame_burst", active)

    def test_class_package_talent_is_kept(self):
        self.assertIn("tal.bounty_hunter.skill.fuel_reserves", self._build())


if __name__ == "__main__":
    unittest.main()
