"""Tests for per-debuff selection on the Operation Training Dummy debuff module."""

import unittest

from src.swtorsim.combat_math import BUCKET_1, BUCKET_2, handle_target_debuffs
from src.swtorsim.config_load import load_training_dummy_armor_debuffs
from src.swtorsim.effects import EffectCollection
from src.swtorsim.entities import Dummy
from src.swtorsim.run_config import (
    TRAINING_DUMMY_DEBUFF_IDS,
    TRAINING_DUMMY_DEBUFFS,
    RunConfig,
    resolve_training_dummy_debuffs,
    validate_run_config,
)
from src.swtorsim.web_gui import get_simulator_catalog


def _minimal_run_config(**overrides) -> RunConfig:
    defaults = dict(
        spec_path="data/extractor/live/disciplines/assassin_deception.json",
        class_name="Assassin",
        spec="Deception",
        stats_path="data/builds/assassin_deception_build.json",
        rotation_path="data/rotations/assassin/deception/deception_standard.json",
        tactical_fqn="abl.itm.tactical.sin_shad.dec_inf.may_cause_injury",
        legendary_fqns=[],
    )
    defaults.update(overrides)
    return RunConfig(**defaults)


class TestDummyDebuffSelection(unittest.TestCase):
    def test_load_all_when_none(self):
        debuffs = load_training_dummy_armor_debuffs()
        self.assertEqual(len(debuffs), 7)
        expected_names = {d["effect_name"] for d in TRAINING_DUMMY_DEBUFFS}
        self.assertEqual(set(debuffs.keys()), expected_names)

    def test_load_empty_list_returns_empty_dict(self):
        debuffs = load_training_dummy_armor_debuffs(enabled_debuffs=[])
        self.assertEqual(debuffs, {})

    def test_load_subset_filters_debuffs(self):
        debuffs = load_training_dummy_armor_debuffs(
            enabled_debuffs=["sundered", "vulnerable", "overwhelmed"]
        )
        self.assertEqual(
            set(debuffs.keys()),
            {"Sundered (Physical)", "Vulnerable (Force)", "Overwhelmed (Mental)"},
        )

    def test_load_unknown_debuff_raises(self):
        with self.assertRaises(ValueError):
            load_training_dummy_armor_debuffs(enabled_debuffs=["not_a_debuff"])

    def test_resolve_training_dummy_debuffs_matrix(self):
        # Legacy True + None -> all 7
        cfg_all = _minimal_run_config(training_dummy_armor_debuff=True, training_dummy_debuffs=None)
        self.assertEqual(resolve_training_dummy_debuffs(cfg_all), list(TRAINING_DUMMY_DEBUFF_IDS))

        # Legacy False + None -> []
        cfg_off = _minimal_run_config(training_dummy_armor_debuff=False, training_dummy_debuffs=None)
        self.assertEqual(resolve_training_dummy_debuffs(cfg_off), [])

        # Master False overrides explicit list
        cfg_master_off = _minimal_run_config(
            training_dummy_armor_debuff=False,
            training_dummy_debuffs=["sundered"],
        )
        self.assertEqual(resolve_training_dummy_debuffs(cfg_master_off), [])

        # Explicit subset deduplicates while preserving order
        cfg_sub = _minimal_run_config(
            training_dummy_armor_debuff=True,
            training_dummy_debuffs=["assailable", "sundered", "assailable"],
        )
        self.assertEqual(resolve_training_dummy_debuffs(cfg_sub), ["assailable", "sundered"])

        # Explicit empty list -> []
        cfg_empty = _minimal_run_config(
            training_dummy_armor_debuff=True,
            training_dummy_debuffs=[],
        )
        self.assertEqual(resolve_training_dummy_debuffs(cfg_empty), [])

    def test_validate_run_config_rejects_unknown_debuff(self):
        cfg = _minimal_run_config(
            training_dummy_armor_debuff=True,
            training_dummy_debuffs=["sundered", "bogus_debuff"],
        )
        with self.assertRaises(ValueError) as ctx:
            validate_run_config(cfg)
        self.assertIn("Unknown training_dummy_debuffs: bogus_debuff", str(ctx.exception))

    def test_combat_math_applies_only_selected_debuffs(self):
        # Only Vulnerable (+5% Force) and Overwhelmed (+10% AoE) — no Sundered, no Beat Down
        selected = load_training_dummy_armor_debuffs(
            enabled_debuffs=["vulnerable", "overwhelmed"]
        )
        target = Dummy("Target Dummy", hp=10_000_000)
        target.effects = EffectCollection(selected)
        target.recalculate_stats()

        # Armor must stay at full 17225 because Sundered is not selected
        self.assertEqual(target.stats["Armor"], 17225)

        # Force single-target hit gets +5% in BUCKET_1, 0 in BUCKET_2
        buckets_force = {BUCKET_1: 0.0, BUCKET_2: 0.0}
        mods_force = {"bonus_crit_chance": 0.0}
        handle_target_debuffs(target, frozenset(), "abl.test", 3, 2, buckets_force, mods_force)
        self.assertAlmostEqual(buckets_force[BUCKET_1], 0.05, places=6)
        self.assertAlmostEqual(buckets_force[BUCKET_2], 0.0, places=6)

        # Melee AoE hit gets 0 in BUCKET_1 (Beat Down off), +10% in BUCKET_2 (Overwhelmed on)
        buckets_melee_aoe = {BUCKET_1: 0.0, BUCKET_2: 0.0}
        mods_melee = {"bonus_crit_chance": 0.0}
        handle_target_debuffs(
            target,
            frozenset({"tag.abl.utility.is_aoe"}),
            "abl.test",
            1,
            1,
            buckets_melee_aoe,
            mods_melee,
        )
        self.assertAlmostEqual(buckets_melee_aoe[BUCKET_1], 0.0, places=6)
        self.assertAlmostEqual(buckets_melee_aoe[BUCKET_2], 0.10, places=6)

    def test_catalog_exposes_training_dummy_debuffs(self):
        catalog = get_simulator_catalog()
        entries = catalog.get("training_dummy_debuffs")
        self.assertIsInstance(entries, list)
        self.assertEqual([e["id"] for e in entries], list(TRAINING_DUMMY_DEBUFF_IDS))
        for e in entries:
            self.assertTrue(e.get("label"))
            self.assertTrue(e.get("effect_name"))
            self.assertTrue(e.get("description"))


if __name__ == "__main__":
    unittest.main()
