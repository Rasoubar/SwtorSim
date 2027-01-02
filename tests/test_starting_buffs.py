"""Tests for RunConfig starting_buffs discovery, validation, seeding, and Web GUI wiring."""

import unittest

from src.swtorsim.config_load import load_from_run_config
from src.swtorsim.run_config import load_run_config, normalize_starting_buffs
from src.swtorsim.setup import build_gainable_buff_catalog, prepare_simulation


MALICIOUSNESS_ID = "abl.sith_inquisitor.skill.hatred.mods.passive.maliciousness:2"


class TestStartingBuffs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hatred_cfg = load_run_config("data/run_config/Hatred.json")
        cls.hatred_inputs = load_from_run_config(cls.hatred_cfg)

    def test_normalize_starting_buffs_validation(self):
        self.assertEqual(normalize_starting_buffs(None), {})
        self.assertEqual(normalize_starting_buffs({}), {})
        self.assertEqual(
            normalize_starting_buffs({f" {MALICIOUSNESS_ID} ": 2}),
            {MALICIOUSNESS_ID: 2},
        )
        for bad in (
            ["maliciousness"],
            {"": 1},
            {MALICIOUSNESS_ID: 0},
            {MALICIOUSNESS_ID: -1},
            {MALICIOUSNESS_ID: True},
            {MALICIOUSNESS_ID: 1.5},
            {MALICIOUSNESS_ID: "2"},
        ):
            with self.assertRaises(ValueError):
                normalize_starting_buffs(bad)

    def test_catalog_discovers_maliciousness_and_filters_hidden_and_class_buffs(self):
        catalog = build_gainable_buff_catalog(self.hatred_inputs.loadout_blueprints)
        by_id = {entry["id"]: entry for entry in catalog}

        self.assertIn(MALICIOUSNESS_ID, by_id)
        mal = by_id[MALICIOUSNESS_ID]
        self.assertEqual(mal["name"], "Maliciousness")
        self.assertEqual(mal["max_stacks"], 2)
        self.assertAlmostEqual(mal["duration"], 20.0, places=2)
        self.assertTrue(mal["scales_with_stacks"])

        # Hidden passive listener (effect 1) and 1-hour class buffs must not appear
        self.assertNotIn("abl.sith_inquisitor.skill.hatred.mods.passive.maliciousness:1", by_id)
        self.assertNotIn("abl.sith_inquisitor.mark_of_power:4", by_id)

    def test_seed_maliciousness_two_stacks_scales_modifiers_and_clamps(self):
        sim, player, _target = prepare_simulation(
            self.hatred_inputs.rotation_config,
            self.hatred_inputs.stats_config,
            self.hatred_inputs.loadout_blueprints,
            self.hatred_cfg.dummy_hp,
            self.hatred_inputs.debuff_module,
            verbose=False,
            seed=42,
            starting_buffs={MALICIOUSNESS_ID: 99},  # intentionally above max=2 to verify clamping
        )
        eff = player.effects.get(MALICIOUSNESS_ID)
        self.assertIsNotNone(eff)
        self.assertEqual(eff.stacks, 2)
        self.assertEqual(eff.max_stacks, 2)
        self.assertAlmostEqual(eff.expires_at, 20.0, places=3)

        eff_mods = eff.get_effective_modifiers()
        self.assertTrue(eff_mods)
        # +10% per stack -> +20% at 2 stacks
        for mod in eff_mods:
            self.assertAlmostEqual(mod.value, 0.20, places=3)

    def test_seed_by_name_and_recklessness_increments_to_two(self):
        sim, player, target = prepare_simulation(
            self.hatred_inputs.rotation_config,
            self.hatred_inputs.stats_config,
            self.hatred_inputs.loadout_blueprints,
            self.hatred_cfg.dummy_hp,
            self.hatred_inputs.debuff_module,
            verbose=False,
            seed=42,
            starting_buffs={"Maliciousness": 1},
        )
        eff = player.effects.get(MALICIOUSNESS_ID)
        self.assertIsNotNone(eff)
        self.assertEqual(eff.stacks, 1)

        # Casting Recklessness should trigger Maliciousness effect 2 and bump 1 -> 2 stacks
        reck = player.ability_db["abl.sith_inquisitor.recklessness"]
        sim.current_time = 1.0
        reck.cast(player, target, sim)

        refreshed = player.effects.get(MALICIOUSNESS_ID)
        self.assertIsNotNone(refreshed)
        self.assertEqual(refreshed.stacks, 2)
        self.assertAlmostEqual(refreshed.expires_at, 21.0, places=3)

    def test_unknown_starting_buff_skips_cleanly(self):
        _sim, player, _target = prepare_simulation(
            self.hatred_inputs.rotation_config,
            self.hatred_inputs.stats_config,
            self.hatred_inputs.loadout_blueprints,
            self.hatred_cfg.dummy_hp,
            self.hatred_inputs.debuff_module,
            verbose=False,
            seed=42,
            starting_buffs={"abl.nonexistent.buff:1": 3},
        )
        self.assertNotIn("abl.nonexistent.buff:1", player.effects)

    def test_web_gui_preview_returns_gainable_buffs_and_resolves_starting_buffs(self):
        from src.swtorsim.web_gui import (
            _resolve_simulation_inputs_from_payload,
            load_run_config_bundle,
            preview_character_stats,
        )

        bundle = load_run_config_bundle("data/run_config/Hatred.json")
        payload = dict(bundle["run_config"])
        payload["starting_buffs"] = {MALICIOUSNESS_ID: 2}

        preview = preview_character_stats(payload)
        gainable = {b["id"]: b for b in preview.get("gainable_buffs", [])}
        self.assertIn(MALICIOUSNESS_ID, gainable)
        self.assertEqual(gainable[MALICIOUSNESS_ID]["max_stacks"], 2)

        resolved_cfg, _inputs = _resolve_simulation_inputs_from_payload(payload)
        self.assertEqual(resolved_cfg.starting_buffs, {MALICIOUSNESS_ID: 2})


if __name__ == "__main__":
    unittest.main()
