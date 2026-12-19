"""Unit tests for cross-faction mirroring of SwtorSim run configs and rotations."""

import json
import tempfile
import unittest
from pathlib import Path

from src.swtorsim.config_load import load_json_file
from src.swtorsim.mirror import (
    DEFAULT_MIRROR_OVERRIDES_PATH,
    DEFAULT_MIRRORS_PATH,
    DISCIPLINE_MIRROR_PAIRS,
    MIRRORED_FROM_KEY,
    MirrorIndex,
    build_mirror_spec_path,
    get_mirror_discipline,
    is_generated_mirror,
    load_mirror_index,
    mirror_choices,
    mirror_filename,
    mirror_rotation_data,
    mirror_rotation_path,
    mirror_run_config_data,
    parse_discipline_rel,
    resolve_mirrors_path,
)
from src.swtorsim.rotation_builder import mirror_and_save_rotation
from src.swtorsim.web_gui import mirror_and_save_run_config

SWTORSIM_ROOT = Path(__file__).resolve().parents[1]


def _sample_arsenal_config() -> dict:
    """Self-contained Arsenal RunConfig dict so tests never break when user presets change."""
    return {
        "class": "Mercenary",
        "spec": "Arsenal",
        "spec_path": "data/extractor/live/disciplines/mercenary/arsenal.json",
        "environment": "live",
        "stats_path": "data/builds/L80_13gcd.json",
        "rotation_path": "data/rotations/mercenary/arsenal/Arsenal_TestRot.json",
        "choices": {
            "23": 1,
            "27": 1,
            "39": 1,
            "43": 1,
            "51": 1,
            "64": 1,
            "68": 1,
            "73": 1,
        },
        "tactical_fqn": "abl.itm.tactical.sow.bh_tr.mer_com.ars_gun.dmg_sust_01",
        "legendary_fqns": [
            "abl.itm.legendary.bh_tr.mer_com.concentrated_fire",
            "abl.itm.legendary.bh_tr.mer_com.overclocked_sensors",
        ],
        "relic_fqns": [
            "abl.itm.relic.onhit.primary_stat.scales_with_item_rating",
            "abl.itm.relic.onhit.dps_critrating.scales_with_item_rating",
        ],
    }


def _sample_hatred_config() -> dict:
    """Self-contained Hatred RunConfig dict for rule/ability mirroring tests."""
    return {
        "class": "Assassin",
        "spec": "Hatred",
        "spec_path": "data/extractor/live/disciplines/assassin/hatred.json",
        "environment": "live",
        "choices": {},
        "tactical_fqn": "abl.itm.tactical.sow.inq_con.sin_shad.hat_sen.dmg_sust_01",
        "legendary_fqns": [],
        "relic_fqns": [],
    }


class TestMirror(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mirror_index = MirrorIndex.from_file(DEFAULT_MIRRORS_PATH)

    def test_all_discipline_pairs_exist_on_disk(self) -> None:
        for (rep_cls, rep_spec), (imp_cls, imp_spec) in DISCIPLINE_MIRROR_PAIRS:
            rep_file = SWTORSIM_ROOT / "data" / "extractor" / "live" / "disciplines" / rep_cls / f"{rep_spec}.json"
            imp_file = SWTORSIM_ROOT / "data" / "extractor" / "live" / "disciplines" / imp_cls / f"{imp_spec}.json"
            self.assertTrue(rep_file.is_file(), f"Missing republic discipline: {rep_file}")
            self.assertTrue(imp_file.is_file(), f"Missing empire discipline: {imp_file}")

    def test_discipline_path_helpers(self) -> None:
        self.assertEqual(
            parse_discipline_rel("data/extractor/pts/disciplines/marauder/annihilation.json"),
            ("marauder", "annihilation"),
        )
        self.assertEqual(get_mirror_discipline("powertech", "firebug"), ("specialist", "plasmatech", "rep"))
        self.assertEqual(get_mirror_discipline("shadow", "combat"), ("assassin", "darkness", "imp"))

        mirrored_path, faction = build_mirror_spec_path(
            "data/extractor/pts/disciplines/marauder/annihilation.json", env="pts"
        )
        self.assertEqual(mirrored_path, "data/extractor/pts/disciplines/sentinel/watchman.json")
        self.assertEqual(faction, "rep")

    def test_mirror_choices_handles_permuted_skill_tree_slots(self) -> None:
        anni = load_json_file(
            str(SWTORSIM_ROOT / "data" / "extractor" / "live" / "disciplines" / "marauder" / "annihilation.json")
        )
        watch = load_json_file(
            str(SWTORSIM_ROOT / "data" / "extractor" / "live" / "disciplines" / "sentinel" / "watchman.json")
        )
        # In Annihilation: 23:2 = draining_center (Watchman 23:3 = melting_center),
        # 39:1 = blood_wave + rupture (Watchman 39:2 = flaming_wave + cauterize).
        mapped, warnings = mirror_choices(
            anni,
            watch,
            {"23": 2, "39": 1},
            self.mirror_index,
            target_faction="rep",
        )
        self.assertEqual(warnings, [])
        self.assertEqual(mapped["23"], 3)
        self.assertEqual(mapped["39"], 2)

    def test_mirror_run_config_arsenal_to_gunnery(self) -> None:
        arsenal_cfg = _sample_arsenal_config()
        cfg_res, _ctx = mirror_run_config_data(arsenal_cfg, self.mirror_index, root=SWTORSIM_ROOT)

        self.assertEqual(cfg_res.warnings, [])
        self.assertEqual(cfg_res.data["class"], "Commando")
        self.assertEqual(cfg_res.data["spec"], "Gunnery")
        self.assertEqual(cfg_res.data["spec_path"], "data/extractor/live/disciplines/commando/gunnery.json")
        self.assertEqual(cfg_res.data["rotation_path"], "data/rotations/commando/gunnery/Gunnery_TestRot.json")
        self.assertEqual(cfg_res.data["tactical_fqn"], arsenal_cfg["tactical_fqn"])
        self.assertEqual(cfg_res.data["legendary_fqns"], arsenal_cfg["legendary_fqns"])

    def test_mirror_rotation_rules_and_fqn_and_custom_path(self) -> None:
        self.assertEqual(
            mirror_rotation_path("data/rotations/custom/assassin/hatred/MyRot.json", "shadow", "serenity"),
            "data/rotations/custom/shadow/serenity/MyRot.json",
        )
        _, ctx = mirror_run_config_data(_sample_hatred_config(), self.mirror_index, root=SWTORSIM_ROOT)

        sample_rot = {
            "pre_combat": [
                {"ability": "recklessness"},
                {"swap_tactical": "abl.itm.tactical.sow.inq_con.sin_shad.hat_sen.dmg_sust_01"},
            ],
            "sequence": [
                {
                    "type": "priority_block",
                    "name": "Test",
                    "pool": [
                        {
                            "ability_id": "death_field",
                            "rules": {
                                "all": [
                                    {"caster_has_buff": "Recklessness"},
                                    {"target_hp_pct": {"pct": 0.3, "comparison": "lte", "bypass_if_buff_active": "Recklessness"}},
                                ]
                            },
                        },
                        {"ability_id": "abl.flurry.sith_inquisitor.saber_strike_optimize", "rules": {}},
                    ],
                }
            ],
            "weave": [
                {"ability_id": "unknown_ability_xyz", "rules": {}},
            ],
        }
        rot_res = mirror_rotation_data(
            sample_rot,
            ctx["maps"],
            self.mirror_index,
            target_faction=ctx["target_faction"],
        )
        self.assertEqual(rot_res.data["pre_combat"][0]["ability"], "force_potency")
        pool = rot_res.data["sequence"][0]["pool"]
        self.assertEqual(pool[0]["ability_id"], "force_in_balance")
        self.assertEqual(pool[0]["rules"]["all"][0]["caster_has_buff"], "Force Potency")
        self.assertEqual(
            pool[0]["rules"]["all"][1]["target_hp_pct"]["bypass_if_buff_active"],
            "Force Potency",
        )
        self.assertEqual(pool[1]["ability_id"], "abl.flurry.jedi_consular.saber_strike_optimize")
        self.assertEqual(rot_res.warnings, ["Unmapped ability_id: 'unknown_ability_xyz'"])

    def test_overrides_and_env_mirror_resolution(self) -> None:
        idx = load_mirror_index(
            env="live",
            mirrors_path=DEFAULT_MIRRORS_PATH,
            overrides_path=DEFAULT_MIRROR_OVERRIDES_PATH,
            root=SWTORSIM_ROOT,
        )
        self.assertEqual(
            idx.translate_fqn("abl.sith_warrior.skill.mods.tier1.overwhelming_slashes", "rep"),
            "abl.jedi_knight.skill.mods.tier1.debilitating_slashes",
        )
        self.assertEqual(
            idx.translate_fqn("abl.smuggler.skill.mods.tier1.flourish_burst", "imp"),
            "abl.agent.skill.mods.tier1.shatter_snipe",
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            (tmp_root / "data").mkdir(parents=True)
            (tmp_root / "data" / "mirrors_live.json").write_text("[]", encoding="utf-8")
            self.assertEqual(resolve_mirrors_path("pts", root=tmp_root), tmp_root / "data" / "mirrors_live.json")
            (tmp_root / "data" / "mirrors_pts.json").write_text("[]", encoding="utf-8")
            self.assertEqual(resolve_mirrors_path("pts", root=tmp_root), tmp_root / "data" / "mirrors_pts.json")

    def test_mirrored_from_marker_and_builder_mirror_save(self) -> None:
        arsenal_cfg = _sample_arsenal_config()
        self.assertFalse(is_generated_mirror(arsenal_cfg))
        cfg_res, _ctx = mirror_run_config_data(
            arsenal_cfg, self.mirror_index, root=SWTORSIM_ROOT, source_label="Arsenal.json"
        )
        self.assertTrue(is_generated_mirror(cfg_res.data))
        self.assertEqual(cfg_res.data[MIRRORED_FROM_KEY], "Arsenal.json")

        payload = {
            "spec_path": "data/extractor/live/disciplines/assassin/hatred.json",
            "env": "live",
            "class_folder": "assassin",
            "spec_folder": "hatred",
            "choices": {},
            "filename": "TestMirrorUnit.json",
            "steps": [{"type": "fixed", "ability_id": "death_field"}],
            "pre_combat": [{"ability": "recklessness"}],
            "weave": [],
        }
        res = mirror_and_save_rotation(payload, root=SWTORSIM_ROOT)
        saved_path = SWTORSIM_ROOT / res["path"]
        try:
            self.assertTrue(res["ok"])
            self.assertEqual(res["path"], "data/rotations/custom/shadow/serenity/TestMirrorUnit.json")
            self.assertTrue(saved_path.is_file())
            saved_doc = json.loads(saved_path.read_text(encoding="utf-8"))
            self.assertEqual(saved_doc[MIRRORED_FROM_KEY], "data/rotations/custom/assassin/hatred/TestMirrorUnit.json")
            self.assertEqual(saved_doc["pre_combat"][0]["ability"], "force_potency")
            self.assertEqual(saved_doc["sequence"][0]["ability_id"], "force_in_balance")
        finally:
            if saved_path.is_file():
                saved_path.unlink()

    def test_web_gui_mirror_and_save_run_config_remaps_tree_and_rotation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src_rot = Path(tmp) / "Arsenal_TempRot.json"
            src_rot.write_text(
                json.dumps({"sequence": [{"type": "fixed", "ability_id": "tracer_missile"}]}),
                encoding="utf-8",
            )
            arsenal_cfg = _sample_arsenal_config()
            arsenal_cfg["rotation_path"] = str(src_rot)

            res = mirror_and_save_run_config(
                {
                    "run_config": arsenal_cfg,
                    "filename": "TestMirrorGunnery.json",
                    "source_label": "Arsenal.json",
                },
                root=SWTORSIM_ROOT,
            )
            cfg_file = SWTORSIM_ROOT / res["path"]
            rot_file = SWTORSIM_ROOT / res["rotation_path"] if res.get("rotation_path") else None
            try:
                self.assertTrue(res["ok"])
                self.assertEqual(res["warnings"], [])
                self.assertEqual(res["target_class"], "Commando")
                self.assertEqual(res["target_spec"], "Gunnery")
                self.assertEqual(res["path"], "data/run_config/custom/TestMirrorGunnery.json")
                self.assertEqual(res["rotation_path"], "data/rotations/custom/commando/gunnery/Gunnery_TempRot.json")
                self.assertTrue(cfg_file.is_file())
                self.assertTrue(rot_file is not None and rot_file.is_file())
                saved_cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
                self.assertEqual(saved_cfg[MIRRORED_FROM_KEY], "Arsenal.json")
                self.assertEqual(saved_cfg["rotation_path"], res["rotation_path"])
                self.assertEqual(saved_cfg["tactical_fqn"], arsenal_cfg["tactical_fqn"])
                self.assertEqual(saved_cfg["legendary_fqns"], arsenal_cfg["legendary_fqns"])
                saved_rot = json.loads(rot_file.read_text(encoding="utf-8"))
                self.assertEqual(saved_rot["sequence"][0]["ability_id"], "grav_round")
            finally:
                if cfg_file.is_file():
                    cfg_file.unlink()
                if rot_file is not None and rot_file.is_file():
                    rot_file.unlink()

    def test_mirror_filename_and_suggest_only(self) -> None:
        self.assertEqual(
            mirror_filename(
                "Annihilation_Rotation_fixed.json",
                source_class="Marauder",
                source_spec="Annihilation",
                target_class="Sentinel",
                target_spec="Watchman",
            ),
            "Watchman_Rotation_fixed.json",
        )
        self.assertEqual(
            mirror_filename(
                "Dirty Fighting.json",
                source_class="Gunslinger",
                source_spec="Dirty Fighting",
                target_class="Sniper",
                target_spec="Virulence",
            ),
            "Virulence.json",
        )
        s_rot = mirror_and_save_rotation(
            {
                "spec_path": "data/extractor/live/disciplines/marauder/annihilation.json",
                "env": "live",
                "filename": "Annihilation_Parse.json",
                "suggest_only": True,
            },
            root=SWTORSIM_ROOT,
        )
        self.assertEqual(s_rot["suggested_filename"], "Watchman_Parse.json")
        self.assertEqual(s_rot["target_spec"], "Watchman")

        s_cfg = mirror_and_save_run_config(
            {"run_config": _sample_arsenal_config(), "source_label": "Arsenal_PTS.json", "suggest_only": True},
            root=SWTORSIM_ROOT,
        )
        self.assertEqual(s_cfg["suggested_filename"], "Gunnery_PTS.json")
        self.assertEqual(s_cfg["target_spec"], "Gunnery")

    def test_pyodide_bridge_mirror_actions(self) -> None:
        from src.swtorsim.pyodide_bridge import dispatch

        rot_suggest = json.loads(
            dispatch(
                "MIRROR_ROTATION",
                json.dumps(
                    {
                        "spec_path": "data/extractor/live/disciplines/marauder/annihilation.json",
                        "env": "live",
                        "filename": "Annihilation_Rot.json",
                        "suggest_only": True,
                    }
                ),
            )
        )
        self.assertTrue(rot_suggest["ok"])
        self.assertEqual(rot_suggest["suggested_filename"], "Watchman_Rot.json")

        cfg_suggest = json.loads(
            dispatch(
                "MIRROR_RUN_CONFIG",
                json.dumps(
                    {
                        "run_config": _sample_arsenal_config(),
                        "source_label": "Arsenal.json",
                        "suggest_only": True,
                    }
                ),
            )
        )
        self.assertTrue(cfg_suggest["ok"])
        self.assertEqual(cfg_suggest["suggested_filename"], "Gunnery.json")

    def test_shared_blueprint_effects_and_pre_combat_wait_until(self) -> None:
        vir_cfg = {
            "class": "Sniper",
            "spec": "Virulence",
            "spec_path": "data/extractor/live/disciplines/sniper/virulence.json",
            "environment": "live",
            "choices": {"23": 2, "27": 2, "39": 3, "43": 2, "51": 2, "64": 1, "68": 3, "73": 1},
            "tactical_fqn": "abl.itm.tactical.sow.age_smu.sni_gun.vir_dir.dmg_burst_01",
            "legendary_fqns": [],
            "relic_fqns": [],
        }
        df_cfg_res, ctx_i2r = mirror_run_config_data(vir_cfg, self.mirror_index, root=SWTORSIM_ROOT)
        _, ctx_r2i = mirror_run_config_data(df_cfg_res.data, self.mirror_index, root=SWTORSIM_ROOT)

        sample_vir_rot = {
            "pre_combat": [
                {"ability": "crouch"},
                {
                    "wait_until": {
                        "caster_has_buff": "Calculated Pursuit",
                        "ability_cooldown": {"name": "Adrenaline Probe", "value": 1.5, "comparison": "lt"},
                    },
                    "max_wait": 15,
                },
            ],
            "sequence": [
                {
                    "type": "priority_block",
                    "name": "Choke Rules",
                    "pool": [
                        {
                            "ability_id": "cull",
                            "rules": {
                                "all": [
                                    {"target_has_debuff": "Poison Choke (Corrosive Dart)"},
                                    {"target_debuff_remaining": {"name": "Poison Choke (Corrosive Grenade)", "value": 3.0, "comparison": "gt"}},
                                    {"caster_has_buff": "Calculated Pursuit"},
                                ]
                            },
                        }
                    ],
                }
            ],
        }

        df_rot = mirror_rotation_data(
            sample_vir_rot, ctx_i2r["maps"], self.mirror_index, target_faction=ctx_i2r["target_faction"]
        )
        self.assertEqual(df_rot.warnings, [])
        self.assertEqual(df_rot.data["pre_combat"][1]["wait_until"]["caster_has_buff"], "Hot Pursuit")
        self.assertEqual(df_rot.data["pre_combat"][1]["wait_until"]["ability_cooldown"]["name"], "Cool Head")
        df_rules = df_rot.data["sequence"][0]["pool"][0]["rules"]["all"]
        self.assertEqual(df_rules[0]["target_has_debuff"], "Blood Choke (Vital Shot)")
        self.assertEqual(df_rules[1]["target_debuff_remaining"]["name"], "Blood Choke (Shrap Bomb)")
        self.assertEqual(df_rules[2]["caster_has_buff"], "Hot Pursuit")

        # Round-trip Dirty Fighting -> Virulence
        back_rot = mirror_rotation_data(
            df_rot.data, ctx_r2i["maps"], self.mirror_index, target_faction=ctx_r2i["target_faction"]
        )
        self.assertEqual(back_rot.warnings, [])
        self.assertEqual(back_rot.data["pre_combat"][1]["wait_until"]["caster_has_buff"], "Calculated Pursuit")
        back_rules = back_rot.data["sequence"][0]["pool"][0]["rules"]["all"]
        self.assertEqual(back_rules[0]["target_has_debuff"], "Poison Choke (Corrosive Dart)")
        self.assertEqual(back_rules[1]["target_debuff_remaining"]["name"], "Poison Choke (Corrosive Grenade)")
        self.assertEqual(back_rules[2]["caster_has_buff"], "Calculated Pursuit")


if __name__ == "__main__":
    unittest.main()
