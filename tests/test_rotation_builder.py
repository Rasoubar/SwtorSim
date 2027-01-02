import json
import unittest
from pathlib import Path

from src.swtorsim.rotation_builder import (
    build_castable_catalog,
    discover_loadout_catalog,
    get_workspace_catalog,
    normalize_rotation_steps,
    run_dry_run_preview,
)
from src.swtorsim.config_load import load_from_run_config
from src.swtorsim.requirements import check_proc_cooldown_above
from src.swtorsim.run_config import load_run_config
from src.swtorsim.setup import prepare_simulation


HATRED_CHOICES = {"23": 2, "27": 1, "39": 3, "43": 1, "51": 1, "64": 1, "68": 3, "73": 1}


class TestRotationBuilder(unittest.TestCase):
    def test_workspace_catalog_loads(self):
        cat = get_workspace_catalog()
        self.assertIn("Assassin", cat["disciplines"])
        self.assertIn("Hatred", cat["disciplines"]["Assassin"])
        self.assertIn("Darkness", cat["disciplines"]["Assassin"])
        self.assertTrue(len(cat["rotations"]) >= 2)
        self.assertTrue(len(cat["conditions"]) >= 10)

    def test_discover_hatred_and_darkness_loadouts(self):
        hatred = discover_loadout_catalog(
            "data/extractor/live/disciplines/assassin/hatred.json",
            HATRED_CHOICES,
        )
        ability_slugs = {a["slug"] for a in hatred["abilities"]}
        for expected_slug in (
            "eradicate",
            "saber_strike",
            "creeping_terror",
            "discharge",
            "execution",  # Hatred's version of Assassinate
            "leeching_strike",
            "recklessness",
            "death_field",
            "thrash",
            "phantom_stride",
        ):
            self.assertIn(expected_slug, ability_slugs)

        buff_names = {b["name"] for b in hatred["caster_buffs"]}
        self.assertIn("Recklessness", buff_names)
        self.assertIn("Bloodletting", buff_names)

        debuff_names = {d["name"] for d in hatred["target_debuffs"]}
        self.assertIn("Creeping Terror", debuff_names)
        self.assertIn("Discharge", debuff_names)
        self.assertIn("Deathmark", debuff_names)

        proc_names = {p["name"] for p in hatred["procs"]}
        self.assertIn("Bloodletting", proc_names)

        darkness = discover_loadout_catalog(
            "data/extractor/live/disciplines/assassin/darkness.json",
            "data/choices/assassin/darkness/default.json",
        )
        dark_buffs = {b["name"] for b in darkness["caster_buffs"]}
        for expected_buff in ("Energize", "Harnessed Darkness", "Lightning Reflexes", "Conspirator's Cloak"):
            self.assertIn(expected_buff, dark_buffs)

        dark_debuffs = {d["name"] for d in darkness["target_debuffs"]}
        self.assertIn("Unsteady (Force)", dark_debuffs)

    def test_discover_implants_and_relics(self):
        loadout = discover_loadout_catalog(
            "data/extractor/live/disciplines/assassin/hatred.json",
            HATRED_CHOICES,
            tactical_fqn="abl.itm.tactical.sow.generic.offensive.damage_increase_on_damage_dealt_01",
            legendary_fqns=[
                "abl.itm.legendary.generic.dps.berserkers",
                "abl.itm.legendary.inq_con.sin_shad.force_training",
            ],
            relic_fqns=[
                "abl.itm.relic.onhit.primary_stat.scales_with_item_rating",
                "abl.itm.relic.onuse.dps_alacrity.scales_with_item_rating",
            ],
        )
        ability_slugs = {a["slug"] for a in loadout["abilities"]}
        # On-use Alacrity relic is an active off-GCD ability
        self.assertIn("alacrity_boost", ability_slugs)

        buff_names = {b["name"] for b in loadout["caster_buffs"]}
        self.assertIn("Mastery Surge", buff_names)
        self.assertIn("Alacrity Boost", buff_names)

        castables = build_castable_catalog(
            "data/extractor/live/disciplines/assassin/hatred.json",
            HATRED_CHOICES,
            legendary_fqns=[
                "abl.itm.legendary.generic.dps.berserkers",
                "abl.itm.legendary.inq_con.sin_shad.force_training",
            ],
            relic_fqns=["abl.itm.relic.onuse.dps_alacrity.scales_with_item_rating"],
        )
        self.assertTrue(any(c.slug == "alacrity_boost" and not c.triggers_gcd for c in castables))

    def test_normalize_existing_rotations(self):
        mali_raw = json.loads(
            Path("tests/fixtures/rotations/Hatred_Rotation.json").read_text(encoding="utf-8")
        )
        steps, warnings = normalize_rotation_steps(mali_raw)
        self.assertEqual(len(steps), len(mali_raw["sequence"] if isinstance(mali_raw, dict) else mali_raw))
        self.assertEqual(warnings, [])

        dark_raw = json.loads(
            Path("data/rotations/assassin/darkness/darkness.json").read_text(encoding="utf-8")
        )
        dark_steps, dark_warnings = normalize_rotation_steps(dark_raw)
        self.assertEqual(len(dark_steps), 1)
        # Verify misplaced rule in darkness.json was moved into rules dict
        self.assertEqual(len(dark_warnings), 1)
        discharge_row = dark_steps[0]["pool"][5]
        self.assertEqual(discharge_row["ability_id"], "discharge")
        self.assertEqual(discharge_row["rules"].get("caster_has_buff"), "Lightning Reflexes")

    def test_dry_run_preview(self):
        cfg = load_run_config("tests/fixtures/run_config/Hatred.json")
        inp = load_from_run_config(cfg)

        preview = run_dry_run_preview(
            {
                "spec_path": "data/extractor/live/disciplines/assassin/hatred.json",
                "choices": {"23": 2, "27": 1, "39": 3, "43": 1, "51": 1, "64": 1, "68": 3, "73": 1},
                "rotation": inp.rotation_config,
                "duration": 15.0,
            }
        )
        self.assertGreater(len(preview["casts"]), 5)
        self.assertGreater(preview["total_damage"], 0)


if __name__ == "__main__":
    unittest.main()
