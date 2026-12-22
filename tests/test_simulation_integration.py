import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.swtorsim.abilities import execute_single_action
from src.swtorsim.config_load import load_from_run_config
from src.swtorsim.requirements import validate_all
from src.swtorsim.run_config import load_run_config
from src.swtorsim.setup import prepare_simulation

RUN_CONFIG_PATH = (
    ROOT / "data" / "run_config" / "Hatred.json"
    if (ROOT / "data" / "run_config" / "Hatred.json").exists()
    else ROOT / "data" / "run_config" / "first_test.json"
)


class SimulationIntegrationTests(unittest.TestCase):
    """Integration and regression suite covering completed fixes and remaining simulation milestones."""

    @classmethod
    def setUpClass(cls):
        cls._previous_cwd = Path.cwd()
        os.chdir(ROOT)

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls._previous_cwd)

    def setUp(self):
        from src.swtorsim import settings as _settings
        self._flight = _settings.is_projectile_flight_time_enabled()
        self.addCleanup(_settings.set_projectile_flight_time, self._flight)
        # These tests (and their direct loadouts, which follow the global data environment) are written for
        # live data; Hatred.json itself is a PTS preset.
        self.config = load_run_config(str(RUN_CONFIG_PATH), environment="live")
        self.inputs = load_from_run_config(self.config)
        self.sim, self.player, self.target = prepare_simulation(
            self.inputs.rotation_config,
            self.inputs.stats_config,
            self.inputs.loadout_blueprints,
            self.config.dummy_hp,
            self.inputs.debuff_module,
        )
        # Flight time is always on in a run (the loader forces it on); these tests assert exact times written for
        # projectiles that land at once, so the developer switch is pinned off after the load.
        _settings.set_projectile_flight_time(False)

    # -------------------------------------------------------------------------
    # 1. Completed Fixes Verification
    # -------------------------------------------------------------------------

    def test_01_extracted_condition_logic_evaluation(self):
        """Verifies extracted AST condition trees (if_toughness, has_ability, has_effect) evaluate properly."""
        with self.subTest("target_dummy_is_boss_toughness"):
            cond = {
                "list": [
                    {
                        "id": "c1",
                        "type": "if_toughness",
                        "negated": True,
                        "actor": "target",
                        "comparison": "lte",
                        "ints": {"toughness": 3},
                    }
                ],
                "logic": {"condition": "c1"},
            }
            self.assertTrue(validate_all(cond, self.player, self.target, sim=self.sim))

        with self.subTest("has_ability_matches_loadout"):
            cond = {
                "list": [
                    {
                        "id": "c2",
                        "type": "has_ability",
                        "negated": False,
                        "actor": "caster",
                        "comparison": "gte",
                        "ability_spec": "abl.sith_inquisitor.skill.hatred.eradicate",
                        "ints": {"rank": 1},
                    }
                ],
                "logic": {"condition": "c2"},
            }
            self.assertTrue(validate_all(cond, self.player, self.target, sim=self.sim))

    def test_02_persistent_dot_lifecycle_and_ticks(self):
        """Verifies DoTs apply on_apply sub-effects, tick periodic damage, and expire cleanly."""
        self.sim.queue.clear()
        eradicate = self.player.ability_db["eradicate"]
        self.assertTrue(eradicate.cast(self.player, self.target, self.sim))

        with self.subTest("dot_and_on_apply_vulnerability_applied"):
            self.assertTrue(
                self.target.has_effect("Crushed (Eradicate)"),
                "Crushed (Eradicate) DoT should be active on target immediately after cast",
            )
            self.assertTrue(
                self.target.has_effect("Vulnerable (Force)"),
                "Vulnerable (Force) should be applied via Crushed (Eradicate)'s on_apply branch",
            )

        with self.subTest("dot_ticks_six_times_and_expires"):
            self.sim.run_timed(duration=6.5, target=self.target)
            eradicate_metrics = self.sim.tracker.breakdown.get("Eradicate", {})
            dot_metrics = self.sim.tracker.breakdown.get("Crushed (Eradicate)", {})
            self.assertEqual(
                eradicate_metrics.get("hit_count", 0),
                1,
                "Eradicate should record only the 1 initial hit under the ability name",
            )
            self.assertEqual(
                dot_metrics.get("hit_count", 0),
                6,
                "DoT ticks should be logged under the effect name 'Crushed (Eradicate)'",
            )
            self.assertFalse(
                self.target.has_effect("Crushed (Eradicate)"),
                "Crushed (Eradicate) should be expired and removed after 6 ticks",
            )

    def test_02b_creeping_terror_dot_lifecycle_and_ticks(self):
        """Verifies Creeping Terror applies DoT, ticks 6 periodic damage hits + 1 initial hit, and lasts full duration."""
        self.sim.queue.clear()
        self.target.effects.clear()
        ct = self.player.ability_db["creeping_terror"]
        self.assertTrue(ct.cast(self.player, self.target, self.sim))

        with self.subTest("creeping_terror_applied_to_target"):
            self.assertTrue(
                self.target.has_effect("Creeping Terror"),
                "Creeping Terror DoT should be active on target immediately after cast",
            )

        with self.subTest("creeping_terror_ticks_and_expires_at_full_duration"):
            # 1 initial hit + 6 periodic DoT ticks over ~16.6s with alacrity
            self.sim.run_timed(duration=18.0, target=self.target)
            ct_metrics = self.sim.tracker.breakdown.get("Creeping Terror", {})
            self.assertEqual(
                ct_metrics.get("hit_count", 0),
                7,
                "Creeping Terror should record 1 initial hit + 6 periodic DoT ticks (7 total hits)",
            )
            self.assertFalse(
                self.target.has_effect("Creeping Terror"),
                "Creeping Terror should be expired and removed after 6 ticks",
            )

    def test_03_extracted_combat_action_handlers(self):
        """Verifies extracted resource recovery, cooldown modification, charge modification, and dispel."""
        with self.subTest("energy_recovery_and_regen_force"):
            self.player.resource.spend(50.0)
            before = self.player.resource.current_value
            execute_single_action(
                self.sim,
                self.player,
                self.target,
                {"action_type": "energy_recovery", "min": 15.0, "max": 15.0, "percent": 0.0},
                "TestRecovery",
            )
            self.assertAlmostEqual(self.player.resource.current_value, before + 15.0)

        with self.subTest("modify_cooldown_percentage_reset"):
            self.player.cooldowns["Leeching Strike"] = 12.0
            execute_single_action(
                self.sim,
                self.player,
                self.target,
                {
                    "action_type": "modify_cooldown",
                    "floats": {"amount": -1.0, "amount_min": 0.0},
                    "ints": {"ability_spec": "abl.sith_inquisitor.skill.hatred.leeching_strike"},
                    "bools": {"is_percentage": True},
                    "strings": {"tag": "", "tags": ""},
                },
                "MaliciousnessProc",
            )
            self.assertNotIn("Leeching Strike", self.player.cooldowns)

        with self.subTest("dispel_removes_tagged_effect"):
            eradicate = self.player.ability_db["eradicate"]
            eradicate.cast(self.player, self.target, self.sim)
            self.assertTrue(self.target.has_effect("Crushed (Eradicate)"))
            execute_single_action(
                self.sim,
                self.player,
                self.target,
                {
                    "action_type": "dispel",
                    "tags": ["tag.abl.sith_inquisitor.demolish_dot"],
                    "floats": {"amount_max": 1.0, "amount_min": 1.0},
                    "ints": {"ability_spec": 0},
                },
                "TestDispel",
            )
            self.assertFalse(self.target.has_effect("Crushed (Eradicate)"))

    # -------------------------------------------------------------------------
    # 2. Tests for Remaining Milestones (TODO #6, #7, #8 & Full Simulation)
    # -------------------------------------------------------------------------

    def test_04_self_buff_application_recklessness(self):
        """[TODO #7] Verifies Recklessness applies its buff to the caster, not the enemy target."""
        self.sim.queue.clear()
        recklessness = self.player.ability_db["recklessness"]
        self.assertTrue(recklessness.cast(self.player, self.target, self.sim))

        self.assertTrue(
            self.player.has_effect("Recklessness"),
            "Casting Recklessness must apply the 'Recklessness' buff to the player (caster)",
        )
        self.assertFalse(
            self.target.has_effect("Recklessness"),
            "Recklessness is a self-buff and should not be applied to the target dummy",
        )
        self.assertTrue(
            validate_all({"caster_has_buff": "Recklessness"}, self.player, self.target, sim=self.sim),
            "Rotation rule {'caster_has_buff': 'Recklessness'} must evaluate to True after casting Recklessness",
        )

    def test_05_saber_strike_effect_conditions_and_nonzero_damage(self):
        """[TODO #8] Verifies Saber Strike evaluates effect-level conditions and deals >0 damage per hit."""
        self.sim.queue.clear()
        # Ensure 100% hit chance for deterministic multi-hit testing
        self.player.base_stats["Accuracy Rating"] = 999999
        self.player.recalculate_stats()
        self.player.stats["Main Accuracy"] = 2.0
        self.player.stats["Off Accuracy"] = 2.0

        saber_strike = self.player.ability_db["saber_strike"]
        self.assertTrue(saber_strike.cast(self.player, self.target, self.sim))

        ss_metrics = self.sim.tracker.breakdown.get("Saber Strike", {})
        hit_count = ss_metrics.get("hit_count", 0)
        total_damage = ss_metrics.get("total_damage", 0)

        with self.subTest("mutually_exclusive_entry_effects_do_not_both_fire"):
            self.assertEqual(
                hit_count,
                3,
                f"Saber Strike armed entry effect should deal exactly 3 flurry sub-hits (1 from branch 2 + 2 from branch 3); got {hit_count}",
            )

        with self.subTest("no_zero_damage_hits"):
            self.assertGreater(total_damage, 0, "Saber Strike should deal positive total damage")
            eff1 = saber_strike.effects[1]
            for branch in eff1.branches:
                hp_before = self.target.hp
                branch.execute(self.sim, self.player, self.target, ability=saber_strike)
                dealt = hp_before - self.target.hp
                self.assertGreater(
                    dealt,
                    0,
                    f"Saber Strike Effect 1 Branch {branch.index} dealt 0 damage (hand={branch.actions[0].get('hand')})",
                )

    def test_06_passive_registration_and_proc_icd_tracking(self):
        """[TODO #6] Verifies passives/procs (e.g. Bloodletting) are registered and proc_cooldown_above works."""
        with self.subTest("proc_registry_populated"):
            self.assertIn("Bloodletting", self.player.proc_registry)
            self.assertEqual(self.player.proc_registry["Bloodletting"]["kind"], "lockout_effect")
            self.assertEqual(self.player.proc_registry["Bloodletting"]["effect_name"], "Bloodletting_3")
            self.assertIn("Languishing Lashes", self.player.proc_registry)
            self.assertEqual(self.player.proc_registry["Languishing Lashes"]["kind"], "trigger_icd")

        with self.subTest("bloodletting_proc_cooldown_check_evaluates_lockout"):
            rule = {"proc_cooldown_above": {"name": "Bloodletting", "value": 1.5}}
            result_initial = validate_all(rule, self.player, self.target, sim=self.sim)
            self.assertFalse(result_initial, "Should be False before Bloodletting lockout is applied")

            # Apply Bloodletting_3 lockout effect directly via the Bloodletting passive ability
            bl_passive = self.player.passive_db["bloodletting"]
            bl_passive.execute_effect(3, self.player, self.player, self.sim)
            self.assertIn("Bloodletting_3", self.player.effects)
            result_locked = validate_all(rule, self.player, self.target, sim=self.sim)
            self.assertTrue(result_locked, "Should be True when Bloodletting_3 lockout has >1.5s remaining and buff is absent")

        with self.subTest("ability_cooldown_above_and_under_evaluation"):
            # When Eradicate is off cooldown (cooldown remaining <= 0)
            self.assertTrue(
                validate_all({"ability_cooldown_under": {"name": "Eradicate", "value": 2.0}}, self.player, self.target, sim=self.sim),
                "ability_cooldown_under should be True when ability is off cooldown",
            )
            self.assertFalse(
                validate_all({"ability_cooldown_above": {"name": "Eradicate", "value": 2.0}}, self.player, self.target, sim=self.sim),
                "ability_cooldown_above should be False when ability is off cooldown",
            )

            # When Eradicate has 5.0 seconds remaining on cooldown
            self.player.cooldowns["Eradicate"] = self.sim.current_time + 5.0
            self.assertTrue(
                validate_all({"ability_cooldown_above": {"name": "Eradicate", "value": 2.0}}, self.player, self.target, sim=self.sim),
                "ability_cooldown_above should be True when 5.0s > 2.0s",
            )
            self.assertFalse(
                validate_all({"ability_cooldown_above": {"name": "Eradicate", "value": 6.0}}, self.player, self.target, sim=self.sim),
                "ability_cooldown_above should be False when 5.0s < 6.0s",
            )
            self.assertFalse(
                validate_all({"ability_cooldown_under": {"name": "Eradicate", "value": 2.0}}, self.player, self.target, sim=self.sim),
                "ability_cooldown_under should be False when 5.0s > 2.0s",
            )
            self.assertTrue(
                validate_all({"ability_cooldown_under": {"name": "Eradicate", "value": 6.0}}, self.player, self.target, sim=self.sim),
                "ability_cooldown_under should be True when 5.0s < 6.0s",
            )

        with self.subTest("ability_cooldown_reads_charge_recharge_timer"):
            class _ChargeAbility:
                def __init__(self, charges, recharge_target_time):
                    self.name = "Snake Eyes"
                    self.has_charges = True
                    self.charges = charges
                    self.recharge_target_time = recharge_target_time

            now = self.sim.current_time
            self.player.ability_db["snake_eyes"] = _ChargeAbility(1, now + 60.0)
            self.assertFalse(
                validate_all({"ability_cooldown_above": {"name": "Snake Eyes", "value": 20}}, self.player, self.target, sim=self.sim),
                "a charge still in hand is not a remaining cooldown",
            )
            self.player.ability_db["snake_eyes"] = _ChargeAbility(0, now + 60.0)
            self.assertTrue(
                validate_all({"ability_cooldown_above": {"name": "Snake Eyes", "value": 20}}, self.player, self.target, sim=self.sim),
                "60s of charge recharge is above 20s",
            )
            self.assertFalse(
                validate_all({"ability_cooldown_above": {"name": "Snake Eyes", "value": 60}}, self.player, self.target, sim=self.sim),
                "remaining recharge equal to the threshold is not strictly above",
            )
            self.assertFalse(
                validate_all({"ability_cooldown_under": {"name": "Snake Eyes", "value": 20}}, self.player, self.target, sim=self.sim),
                "60s of charge recharge is not under 20s",
            )
            self.player.ability_db["snake_eyes"] = _ChargeAbility(0, now + 15.0)
            self.assertFalse(
                validate_all({"ability_cooldown_above": {"name": "Snake Eyes", "value": 20}}, self.player, self.target, sim=self.sim),
                "15s of charge recharge is not above 20s",
            )
            self.assertTrue(
                validate_all({"ability_cooldown_under": {"name": "Snake Eyes", "value": 20}}, self.player, self.target, sim=self.sim),
                "15s of charge recharge is under 20s",
            )

    def test_07_full_hatred_rotation_simulation_run(self):
        """[End-to-End] Runs a 30-second Hatred Assassin simulation and validates rotational execution."""
        # Pinned copy of the live Hatred preset and rotation. On the PTS data Bloodletting adds a 15 s buff that keeps
        # the rotation's "caster_does_not_have_buff: Bloodletting" rule from passing, so Phantom Stride never fires.
        self.config = load_run_config(str(ROOT / "tests/fixtures/run_config/Hatred.json"), environment="live")
        self.inputs = load_from_run_config(self.config)
        self.sim, self.player, self.target = prepare_simulation(
            self.inputs.rotation_config,
            self.inputs.stats_config,
            self.inputs.loadout_blueprints,
            self.config.dummy_hp,
            self.inputs.debuff_module,
        )
        try:
            self.sim.run_timed(duration=30.0, target=self.target)
        except Exception as exc:
            self.fail(f"30-second Hatred rotation simulation crashed at t={self.sim.current_time:.2f}s: {type(exc).__name__}: {exc}")

        breakdown = self.sim.tracker.breakdown

        with self.subTest("simulation_reaches_full_duration"):
            self.assertGreaterEqual(self.sim.current_time, 28.0)

        with self.subTest("core_rotational_abilities_dealt_damage"):
            expected_abilities = [
                "Eradicate",
                "Creeping Terror",
                "Discharge",
                "Leeching Strike",
                "Death Field",
            ]
            for ability_name in expected_abilities:
                with self.subTest(ability=ability_name):
                    self.assertIn(
                        ability_name,
                        breakdown,
                        f"Expected rotational ability '{ability_name}' to be cast and deal damage during 30s run",
                    )
                    self.assertGreater(
                        breakdown[ability_name]["total_damage"],
                        0,
                        f"'{ability_name}' dealt 0 total damage",
                    )

        with self.subTest("total_dps_is_positive"):
            dps = self.sim.tracker.total_damage / max(1.0, self.sim.current_time)
            self.assertGreater(dps, 5000.0, f"Expected meaningful DPS (>5,000), got {dps:.1f}")

        with self.subTest("phantom_stride_cast_via_proc_cooldown_above"):
            history_names = {name for (_entity, name) in self.sim.tracker.effect_history}
            self.assertIn(
                "Phantom Stride",
                history_names,
                "Expected Phantom Stride to be cast during the Hatred rotation once Bloodletting lockout is active",
            )

    def test_08_permanent_and_proper_named_effects_logged_in_metrics(self):
        """Verifies permanent passives/debuffs with proper names are tracked in metrics while _x effects are excluded."""
        from src.swtorsim.metrics import has_proper_effect_name

        self.assertTrue(has_proper_effect_name("Lightning Charge"))
        self.assertTrue(has_proper_effect_name("Mark of Power"))
        self.assertTrue(has_proper_effect_name("Training Dummy Armor Debuff"))
        self.assertFalse(has_proper_effect_name("Assassin's Training_1"))
        self.assertFalse(has_proper_effect_name("Raze_2"))
        self.assertFalse(has_proper_effect_name("Creeping Terror_10"))
        self.assertFalse(has_proper_effect_name("abl.sith_inquisitor.lightning_charge:1"))

        self.sim.run_timed(duration=10.0, target=self.target)
        self.sim.tracker.finalize_effects(self.sim.current_time)

        history_names = {name for (_entity, name) in self.sim.tracker.effect_history}
        self.assertIn("Lightning Charge", history_names)
        self.assertIn("Mark of Power", history_names)
        self.assertIn("Thrashing Blades", history_names)
        for expected_debuff in (
            "Sundered (Physical)",
            "Beat Down (Physical)",
            "Marked (Physical)",
            "Vulnerable (Force)",
            "Susceptible (Tech)",
            "Assailable (Mental)",
            "Overwhelmed (Mental)",
        ):
            self.assertIn(expected_debuff, history_names)
        for name in history_names:
            self.assertTrue(
                has_proper_effect_name(name),
                f"Unnamed or _x suffixed effect '{name}' should not be stored in effect_history",
            )

    def test_09_high_energy_gas_cylinder_conditional_branch_hydration(self):
        """Verifies mutually exclusive branch resolution (conditions + run_if_none_ran) on High Energy Gas Cylinder."""
        import json
        from src.swtorsim.abilities import Ability, AbilityBlueprint
        from src.swtorsim.effects import ActiveEffect
        from src.swtorsim.entities import Player

        parsed_base = (
            ROOT / "data" / "extractor" / "live" / "parsed"
            if (ROOT / "data" / "extractor" / "live" / "parsed").exists()
            else ROOT / "data" / "extractor" / "parsed"
        )
        hegc_path = (
            parsed_base
            / "abl"
            / "bounty_hunter"
            / "skill"
            / "advanced_prototype"
            / "high_energy_gas_cylinder.json"
        )
        bt_path = (
            parsed_base
            / "tal"
            / "bounty_hunter"
            / "skill"
            / "advanced_prototype"
            / "blood_tracker.json"
        )
        hegc_raw = json.loads(hegc_path.read_text(encoding="utf-8"))
        eff1_node = hegc_raw["effects"][0]
        hegc_bp = AbilityBlueprint.from_file(hegc_path)
        bt_bp = AbilityBlueprint.from_file(bt_path)
        energy_stat = "stat_cbt_damage_dealt_scale_type_energy_modifier_percentage"

        with self.subTest("case_a_player_has_blood_tracker"):
            player_with_bt = Player(
                name="Powertech",
                passives={hegc_bp.fqn: hegc_bp, bt_bp.fqn: bt_bp},
            )
            player_with_bt.passive_db[bt_bp.fqn] = Ability(bt_bp)

            eff_from_node = ActiveEffect.from_effect_node(
                hegc_bp.fqn,
                hegc_bp.name,
                eff1_node,
                caster=player_with_bt,
            )
            energy_mods_node = [m for m in eff_from_node.modifiers if m.stat == energy_stat]
            self.assertEqual(len(energy_mods_node), 1)
            self.assertAlmostEqual(energy_mods_node[0].value, 0.07, places=5)

            hegc_abl = Ability(hegc_bp)
            hegc_abl.execute_effect(1, player_with_bt, player_with_bt, self.sim)
            active_eff = player_with_bt.effects["High Energy Gas Cylinder_1"]
            energy_mods_live = [m for m in active_eff.modifiers if m.stat == energy_stat]
            self.assertEqual(len(energy_mods_live), 1)
            self.assertAlmostEqual(energy_mods_live[0].value, 0.07, places=5)

        with self.subTest("case_b_player_does_not_have_blood_tracker"):
            player_no_bt = Player(
                name="Powertech",
                passives={hegc_bp.fqn: hegc_bp},
            )

            eff_from_node = ActiveEffect.from_effect_node(
                hegc_bp.fqn,
                hegc_bp.name,
                eff1_node,
                caster=player_no_bt,
            )
            energy_mods_node = [m for m in eff_from_node.modifiers if m.stat == energy_stat]
            self.assertEqual(len(energy_mods_node), 1)
            self.assertAlmostEqual(energy_mods_node[0].value, 0.05, places=5)

            hegc_abl = Ability(hegc_bp)
            hegc_abl.execute_effect(1, player_no_bt, player_no_bt, self.sim)
            active_eff = player_no_bt.effects["High Energy Gas Cylinder_1"]
            energy_mods_live = [m for m in active_eff.modifiers if m.stat == energy_stat]
            self.assertEqual(len(energy_mods_live), 1)
            self.assertAlmostEqual(energy_mods_live[0].value, 0.05, places=5)


    def test_10_call_effect_actor_1_routes_to_target(self):
        """Verifies call_effect with to_actor='actor_1' routes to the target, not the caster."""
        action = {
            "action_type": "call_effect",
            "effect": 2,
            "from_actor": "caster",
            "to_actor": "actor_1",
        }
        called_targets = []

        class MockAbility:
            def execute_effect(self, eff_id, c, t, sim, context=None):
                called_targets.append(t)

        execute_single_action(self.sim, self.player, self.target, action, "test_action", ability=MockAbility())
        self.assertEqual(called_targets, [self.target], "to_actor='actor_1' must route to target, not caster")


    def test_11_unpredicted_damage_modifier_raises_runtime_error(self):
        """Verifies that any damage modifier lacking an authoritative bucket raises an immediate RuntimeError."""
        from src.swtorsim.combat_math import _add_to_bucket
        test_buckets = {}
        with self.assertRaises(RuntimeError) as ctx:
            _add_to_bucket(
                test_buckets,
                None,
                0.15,
                stat_identifier="STAT_unmapped_mystery_stat",
                context_desc="Test Mock Buff",
            )
        self.assertIn("FATAL: UNPREDICTED DAMAGE MODIFIER", str(ctx.exception))
        self.assertIn("STAT_unmapped_mystery_stat", str(ctx.exception))

    def test_12_agitating_energies_refreshes_dot_and_triggers_damage(self):
        """Verifies Corrosive Followthrough (once the Agitating Energies tactical, now a passive) refreshes Corrosive Dart duration and ticks extra damage on Followthrough."""
        from src.swtorsim.config_load import load_complete_loadout
        from src.swtorsim.effects import ActiveEffect

        loadout = load_complete_loadout([
            "abl.agent.corrosive_dart",
            "abl.agent.skill.marksmanship.followthrough",
            "abl.agent.skill.marksmanship.corrosive_followthrough",
        ])
        stats_config = {"class_name": "sniper", "level": 80, "stats": {}}
        sim, player, target = prepare_simulation([], stats_config, loadout, 1000000, {}, verbose=False)
        player.stats["Ranged Accuracy"] = 1.10
        player.stats["Main Accuracy"] = 1.10
        player.stats["Tech Accuracy"] = 1.10
        player.stats["Ranged Damage Min"] = 2000
        player.stats["Ranged Damage Max"] = 2000
        player.stats["Bonus Damage (Ranged)"] = 3000
        player.stats["Bonus Damage (Tech)"] = 3000
        # 1.10 accuracy against the dummy's default 0.10 defense is 0.999... in float, so the
        # extra Followthrough tick can miss and the hit-count check fails at random.
        target.stats["Defense Chance"] = 0.0
        target.stats["Resistance"] = 0.0

        cd = player.ability_db["abl.agent.corrosive_dart"]
        ft = player.ability_db["abl.agent.skill.marksmanship.followthrough"]

        cd.cast(player, target, sim)
        sim.run_timed(duration=5.0, target=target)

        cd_eff = target.effects.get("Corrosive Dart") or list(target.effects.values())[0]
        self.assertEqual(cd_eff.expires_at, 18.0)
        hits_before = sim.tracker.breakdown["Corrosive Dart"]["hit_count"]

        # Followthrough requires tag.abl.agent.follow_through proc
        player.effects["follow_through_proc"] = ActiveEffect(
            fqn="mock", name="mock", number=1, tags=frozenset(["tag.abl.agent.follow_through"])
        )
        ft.cast(player, target, sim)
        sim.run_timed(duration=6.0, target=target)

        # Duration should be refreshed to 5.0 + 18.0 = 23.0s
        self.assertEqual(cd_eff.expires_at, 23.0)
        hits_after = sim.tracker.breakdown["Corrosive Dart"]["hit_count"]
        self.assertGreater(hits_after, hits_before, "Followthrough must trigger an extra tick of Corrosive Dart")

    def test_12b_reset_timer_restarts_dot_tick_phase(self):
        """After a reset_timer proc, the next natural Corrosive Dart tick lands one full tick interval later."""
        from src.swtorsim.config_load import load_complete_loadout
        from src.swtorsim.abilities import handle_reset_timer

        loadout = load_complete_loadout(["abl.agent.corrosive_dart"])
        stats_config = {"class_name": "sniper", "level": 80, "stats": {}}
        sim, player, target = prepare_simulation([], stats_config, loadout, 1000000, {}, verbose=False)
        player.stats["Ranged Accuracy"] = 1.10
        player.stats["Main Accuracy"] = 1.10
        player.stats["Tech Accuracy"] = 1.10

        cd = player.ability_db["abl.agent.corrosive_dart"]
        cd.cast(player, target, sim)
        sim.run_timed(duration=4.0, target=target)  # natural ticks at ~3.0s; now at 4.0s

        eff_key = next(k for k, e in target.effects.items() if getattr(e, "total_ticks", 0) > 0)
        eff = target.effects[eff_key]
        interval = eff.tick_interval
        reset_time = sim.current_time  # time of the last resolved event (run_timed durations are absolute)
        handle_reset_timer(
            sim, player, target, {}, context={"owner_entity": target, "owner_effect_key": eff_key}
        )
        self.assertEqual(eff.ticks_remaining, eff.total_ticks)

        before = sim.tracker.breakdown["Corrosive Dart"]["hit_count"]
        sim.run_timed(duration=reset_time + interval - 0.2, target=target)
        self.assertEqual(
            sim.tracker.breakdown["Corrosive Dart"]["hit_count"], before,
            "No natural tick may occur before one full tick interval after the reset",
        )
        sim.run_timed(duration=reset_time + interval + 0.2, target=target)
        self.assertEqual(
            sim.tracker.breakdown["Corrosive Dart"]["hit_count"], before + 1,
            "Exactly one natural tick must land one tick interval after the reset",
        )

    def test_12c_reset_timer_keeps_the_final_tick(self):
        """A DoT that runs out after a reset_timer still deals its last tick (the one landing at expiry)."""
        from src.swtorsim.config_load import load_complete_loadout
        from src.swtorsim.abilities import handle_reset_timer

        loadout = load_complete_loadout(["abl.agent.corrosive_dart"])
        stats_config = {"class_name": "sniper", "level": 80, "stats": {}}
        sim, player, target = prepare_simulation([], stats_config, loadout, 1000000, {}, verbose=False)
        player.stats["Ranged Accuracy"] = 1.10
        player.stats["Main Accuracy"] = 1.10
        player.stats["Tech Accuracy"] = 1.10

        cd = player.ability_db["abl.agent.corrosive_dart"]
        cd.cast(player, target, sim)
        sim.run_timed(duration=4.0, target=target)

        eff_key = next(k for k, e in target.effects.items() if getattr(e, "total_ticks", 0) > 0)
        eff = target.effects[eff_key]
        reset_time = sim.current_time
        before = sim.tracker.breakdown["Corrosive Dart"]["hit_count"]
        handle_reset_timer(
            sim, player, target, {}, context={"owner_entity": target, "owner_effect_key": eff_key}
        )

        sim.run_timed(duration=reset_time + eff.duration + 1.0, target=target)
        self.assertEqual(
            sim.tracker.breakdown["Corrosive Dart"]["hit_count"] - before, eff.total_ticks,
            "A reset DoT must tick its full count again, the last tick landing at expiry",
        )
        self.assertNotIn(eff_key, target.effects)

    def test_12d_reset_timer_runs_on_refresh_branches(self):
        """reset_timer is a refresh: Bleeding (Shatter)'s on_refresh tick branch deals an instant tick, and its
        Bloodmaster on_refresh branches renew the buff without stacking the tracker (Vengeance parse: 2 instant
        Shatter ticks per Hemophilic Slash Ravage). Test 12b covers a reset whose on_refresh damage branch is gated off."""
        from src.swtorsim.config_load import load_complete_loadout
        from src.swtorsim.abilities import handle_reset_timer

        shatter = "abl.sith_warrior.skill.vengeance.shatter"
        loadout = load_complete_loadout([shatter, "tal.sith_warrior.skill.vengeance.bloodmaster"])
        stats_config = {"class_name": "juggernaut", "level": 80, "stats": {}}
        sim, player, target = prepare_simulation([], stats_config, loadout, 1000000, {}, verbose=False)
        player.resource.current_value = player.resource.max_value
        player.ability_db[shatter].cast(player, target, sim)
        sim.run_timed(duration=7.0, target=target)

        eff_key = f"{shatter}:2"
        before = sim.tracker.breakdown["Bleeding (Shatter)"]["hit_count"]
        for stat in ("Main Accuracy", "Melee Accuracy", "Force Accuracy", "Tech Accuracy"):
            player.stats[stat] = 1.10  # set after the cast: the Bloodmaster buff recalculates stats
        handle_reset_timer(
            sim, player, target, {}, context={"owner_entity": target, "owner_effect_key": eff_key}
        )

        self.assertEqual(sim.tracker.breakdown["Bleeding (Shatter)"]["hit_count"], before + 1)
        buff = player.effects[f"{shatter}:4"]
        tracker = player.effects[f"{shatter}:5"]
        self.assertAlmostEqual(buff.expires_at, sim.current_time + 12.1, places=6)
        self.assertAlmostEqual(tracker.expires_at, sim.current_time + 12.1, places=6)
        self.assertEqual(tracker.stacks, 1)

    def test_24_energy_tanks_max_energy_scaling(self):
        """Verifies tal.agent.energy_tanks increases Sniper max energy from 100 to 110."""
        from src.swtorsim.config_load import load_complete_loadout
        loadout = load_complete_loadout([
            "tal.agent.energy_tanks",
        ])
        stats_config = {"class_name": "sniper", "level": 80, "stats": {}}
        sim, player, target = prepare_simulation([], stats_config, loadout, 1000000, {}, verbose=False)
        self.assertEqual(player.resource.pool_type.lower(), "energy")
        self.assertEqual(player.resource.max_value, 110.0)
        self.assertEqual(player.resource.current_value, 110.0)

        # Spend 30 energy, energy drops to 80
        player.resource.spend(30.0)
        self.assertEqual(player.resource.current_value, 80.0)

        # Generate 50 energy, energy caps at 110
        player.resource.generate(50.0)
        self.assertEqual(player.resource.current_value, 110.0)

        # Also test Force Attunement (Sorcerer)
        sorc_loadout = load_complete_loadout([
            "tal.sith_inquisitor.skill.force_attunement",
        ])
        sorc_stats = {"class_name": "sorcerer", "level": 80, "stats": {}}
        _, sorc_player, _ = prepare_simulation([], sorc_stats, sorc_loadout, 1000000, {}, verbose=False)
        self.assertEqual(sorc_player.resource.pool_type.lower(), "force")
        self.assertEqual(sorc_player.resource.max_value, 600.0)
        self.assertEqual(sorc_player.resource.current_value, 600.0)

    def test_25_energy_barrel_channeled_cost_scaling(self):
        """Verifies Energy Barrel (+10 cost) properly applies to Penetrating Blasts and Gunslinger mirror."""
        from src.swtorsim.config_load import load_complete_loadout
        loadout = load_complete_loadout([
            "abl.agent.skill.marksmanship.penetrating_blasts",
            "abl.agent.skill.marksmanship.mods.tier3.efficient_shots",
            "abl.agent.laze_target",
        ])
        stats_config = {"class_name": "sniper", "level": 80, "stats": {}}
        sim, player, target = prepare_simulation([], stats_config, loadout, 1000000, {}, verbose=False)

        pb = player.ability_db["abl.agent.skill.marksmanship.penetrating_blasts"]
        laze = player.ability_db["abl.agent.laze_target"]

        # Base cost of PB is 0.0; with Energy Barrel active, modified cost must be 10.0
        pb_cost = player.calculate_resource_cost(pb.name, pb.energy_cost)
        self.assertEqual(pb_cost, 10.0, "Energy Barrel must increase Penetrating Blasts cost by 10.0")

        # Zero-cost ability with no modifiers remains 0.0
        laze_cost = player.calculate_resource_cost(laze.name, laze.energy_cost)
        self.assertEqual(laze_cost, 0.0, "Unmodified zero-cost ability must remain 0.0")

        # can_cast rejects when energy is insufficient for the upfront cost
        player.resource.current_value = 5.0
        self.assertFalse(pb.can_cast(player, target, sim), "PB must not be castable with insufficient energy for upfront cost")

        # can_cast allows when energy >= upfront cost
        player.resource.current_value = 50.0
        self.assertTrue(pb.can_cast(player, target, sim), "PB must be castable when energy >= upfront cost")

        # Casting PB deducts 10.0 upfront (+ 4.0 on entry tick)
        pb.cast(player, target, sim)
        self.assertEqual(player.resource.current_value, 36.0, "PB cast must deduct 10 upfront plus 4 entry tick energy")

        # Also verify Gunslinger mirror (Sharpshooter Energy Barrels on Penetrating Rounds)
        gs_loadout = load_complete_loadout([
            "abl.smuggler.skill.sharpshooter.penetrating_rounds",
            "abl.smuggler.skill.sharpshooter.mods.tier3.energy_barrels",
        ])
        gs_stats = {"class_name": "gunslinger", "level": 80, "stats": {}}
        _, gs_player, _ = prepare_simulation([], gs_stats, gs_loadout, 1000000, {}, verbose=False)
        pr = gs_player.ability_db["abl.smuggler.skill.sharpshooter.penetrating_rounds"]
        gs_cost = gs_player.calculate_resource_cost(pr.name, pr.energy_cost)
        self.assertEqual(gs_cost, 10.0, "Energy Barrels must increase Penetrating Rounds cost by 10.0 on Gunslinger")

    def test_26_penetrating_blasts_resets_followthrough_after_snipe(self):
        """Verifies PB's reset_followthrough effect fires Recoil Control's reset even when Snipe's same-named Followthrough proc is active."""
        from src.swtorsim.config_load import load_complete_loadout
        loadout = load_complete_loadout([
            "abl.agent.snipe",
            "abl.agent.skill.marksmanship.followthrough",
            "abl.agent.skill.marksmanship.penetrating_blasts",
            "abl.agent.skill.marksmanship.recoil_control",
        ])
        stats_config = {"class_name": "sniper", "level": 80, "stats": {}}
        sim, player, target = prepare_simulation([], stats_config, loadout, 10000000, {}, verbose=False)
        player.is_in_cover = True
        for k in ("Ranged Accuracy", "Main Accuracy", "Tech Accuracy"):
            player.stats[k] = 1.10

        snipe = player.ability_db["abl.agent.snipe"]
        ft = player.ability_db["abl.agent.skill.marksmanship.followthrough"]
        pb = player.ability_db["abl.agent.skill.marksmanship.penetrating_blasts"]

        def cast_and_wait(abl, wait):
            self.assertTrue(abl.can_cast(player, target, sim), f"{abl.name} must be castable")
            abl.cast(player, target, sim)
            sim.run_timed(duration=sim.current_time + wait, target=target)

        cast_and_wait(snipe, 1.6)
        cast_and_wait(ft, 1.6)
        self.assertIn(ft.name, player.cooldowns, "Followthrough must be on cooldown")
        cast_and_wait(snipe, 1.6)
        self.assertIn("Followthrough", player.effects, "Snipe must apply its Followthrough proc")
        cast_and_wait(pb, 2.5)

        self.assertIn("Recoil Control_3", player.effects, "Recoil Control reset effect must be applied by PB")
        self.assertNotIn(ft.name, player.cooldowns, "PB must fully reset Followthrough cooldown after Snipe")
        self.assertNotIn(ft.fqn, player.cooldowns)

    def test_27_canonical_effect_ids_and_collection_dual_lookup(self):
        """Verifies canonical effect ID keying and dual-lookup transparency in EffectCollection."""
        from src.swtorsim.effects import ActiveEffect, EffectCollection

        coll = EffectCollection()
        eff_snipe = ActiveEffect(fqn="abl.agent.snipe", name="Followthrough", number=2)
        eff_pb = ActiveEffect(fqn="abl.agent.skill.marksmanship.penetrating_blasts", name="Followthrough", number=3)

        coll[eff_snipe.canonical_id] = eff_snipe
        coll[eff_pb.canonical_id] = eff_pb

        # 1. Canonical keys are distinct and both exist in collection
        self.assertEqual(len(coll), 2)
        self.assertIn("abl.agent.snipe:2", coll)
        self.assertIn("abl.agent.skill.marksmanship.penetrating_blasts:3", coll)

        # 2. Dual lookup by display name resolves transparently
        self.assertIn("Followthrough", coll)
        self.assertEqual(coll["Followthrough"].name, "Followthrough")
        self.assertIsNotNone(coll.get("Followthrough"))
        self.assertEqual(len(coll.get_all("Followthrough")), 2)

        # 3. Popping one canonical instance leaves the other active and name lookup still succeeds
        coll.pop("abl.agent.snipe:2")
        self.assertEqual(len(coll), 1)
        self.assertNotIn("abl.agent.snipe:2", coll)
        self.assertIn("abl.agent.skill.marksmanship.penetrating_blasts:3", coll)
        self.assertIn("Followthrough", coll)
        self.assertEqual(coll["Followthrough"].fqn, "abl.agent.skill.marksmanship.penetrating_blasts")

        # 4. Popping by display name removes remaining matching instance
        coll.pop("Followthrough")
        self.assertEqual(len(coll), 0)
        self.assertNotIn("Followthrough", coll)

    def test_28_sundered_armor_debuff_no_double_application(self):
        """Verifies raid armor debuff (Sundered) does not double-stack when applied by an ability."""
        from src.swtorsim.config_load import load_training_dummy_armor_debuffs, load_complete_loadout

        debuffs = load_training_dummy_armor_debuffs()
        loadout = load_complete_loadout([
            "abl.agent.skill.marksmanship.penetrating_blasts",
        ])
        stats_config = {"class_name": "sniper", "level": 80, "stats": {}}
        sim, player, target = prepare_simulation([], stats_config, loadout, 10000000, debuffs, verbose=False)
        player.is_in_cover = True
        player.stats["Ranged Accuracy"] = 1.10
        player.stats["Main Accuracy"] = 1.10

        # Baseline: Target dummy with training dummy debuff has armor reduced by 20% (17225 * 0.80 = 13780)
        initial_armor = target.stats["Armor"]
        self.assertAlmostEqual(initial_armor, 13780.0, delta=1.0)

        # Cast Penetrating Blasts (applies effect #4 Sundered Physical)
        pb = player.ability_db["abl.agent.skill.marksmanship.penetrating_blasts"]
        pb.cast(player, target, sim)
        sim.run_timed(duration=2.5, target=target)

        # After PB, armor reduction MUST remain 20% (13780), NOT double-stack to 40% (10335)
        after_armor = target.stats["Armor"]
        self.assertAlmostEqual(after_armor, 13780.0, delta=1.0, msg="Sundered must not double-apply on dummy")

    def test_29_channel_effects_cleanup_retains_entry_hit_on_subsequent_casts(self):
        """Verifies channel cleanup properly clears 0-duration channel effects so on_apply hits land on recasts."""
        from src.swtorsim.config_load import load_complete_loadout

        loadout = load_complete_loadout([
            "abl.agent.skill.marksmanship.penetrating_blasts",
        ])
        stats_config = {"class_name": "sniper", "level": 80, "stats": {}}
        sim, player, target = prepare_simulation([], stats_config, loadout, 10000000, {}, verbose=False)
        player.is_in_cover = True
        player.stats["Ranged Accuracy"] = 1.10
        player.stats["Main Accuracy"] = 1.10

        pb = player.ability_db["abl.agent.skill.marksmanship.penetrating_blasts"]

        # First cast (5 ticks + 1 initial on_apply = 6 hits)
        pb.cast(player, target, sim)
        sim.run_timed(duration=2.5, target=target)
        pb_stats = sim.tracker.breakdown.get("Penetrating Blasts", {})
        self.assertEqual(pb_stats.get("hit_count"), 6)

        # Channel-bound 0-duration effect #1 must be cleared from target
        self.assertNotIn("abl.agent.skill.marksmanship.penetrating_blasts:1", target.effects)

        # Reset cooldown and recast PB (must land another 6 hits, reaching 12 hits total)
        player.cooldowns.clear()
        player.next_gcd = sim.current_time
        pb.cast(player, target, sim)
        sim.run_timed(duration=5.0, target=target)
        self.assertEqual(pb_stats.get("hit_count"), 12)


if __name__ == "__main__":
    unittest.main()
