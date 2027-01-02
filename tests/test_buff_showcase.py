"""Unit tests for buff/debuff telemetry classification, stack averages, and timeline filtering."""

import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

from src.swtorsim.cast_timeline import CastTimelineRecorder
from src.swtorsim.metrics import (
    Metrics,
    build_buff_rows,
    build_timeline_buff_windows,
    extract_effect_meta,
)


REPO_ROOT = Path(__file__).resolve().parents[1]


class TestBuffShowcase(unittest.TestCase):
    def test_stack_segments_and_weighted_average(self):
        tracker = Metrics()
        # Buff active from t=0 to t=10:
        #   [0, 2): 1 stack (2s * 1 = 2)
        #   [2, 6): 2 stacks (4s * 2 = 8)
        #   [6, 10): 3 stacks (4s * 3 = 12)
        # Weighted avg = (2 + 8 + 12) / 10 = 2.2
        tracker.log_effect_applied("Player", "Maliciousness", 0.0, stacks=1, icon="maliciousness_icon")
        tracker.log_effect_applied("Player", "Maliciousness", 2.0, stacks=2)
        tracker.log_effect_applied("Player", "Maliciousness", 6.0, stacks=3)
        tracker.log_effect_removed("Player", "Maliciousness", 10.0)

        rows = build_buff_rows(tracker, target_name="Operations Dummy", time_origin=0.0, fight_duration=20.0)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["category"], "player_buff")
        self.assertEqual(row["icon"], "maliciousness_icon")
        self.assertEqual(row["max_stacks"], 3)
        self.assertAlmostEqual(row["avg_stacks"], 2.2, places=2)
        self.assertAlmostEqual(row["total_uptime"], 10.0, places=2)
        self.assertAlmostEqual(row["uptime_pct"], 50.0, places=1)
        self.assertEqual(row["windows"][0]["stack_segments"], [[0.0, 2.0, 1], [2.0, 6.0, 2], [6.0, 10.0, 3]])

    def test_classification_and_timeline_filtering(self):
        tracker = Metrics()
        tracker.log_effect_applied("Player", "Force Valor", 0.0, stacks=1, is_passive=True)
        tracker.log_effect_applied("Player", "Internal Helper", 0.0, stacks=1, is_hidden=True)
        tracker.log_effect_applied("Player", "Proc Lockout", 1.0, stacks=1, is_lockout=True)
        tracker.log_effect_removed("Player", "Proc Lockout", 7.0)
        tracker.log_effect_applied("Player", "Recklessness", 0.0, stacks=2, icon="recklessness")
        tracker.log_effect_removed("Player", "Recklessness", 8.0)
        tracker.log_effect_applied("Operations Dummy", "Creeping Terror", 1.0, stacks=1, is_dot=True, icon="ct")
        tracker.log_effect_removed("Operations Dummy", "Creeping Terror", 19.0)
        tracker.log_effect_applied("Operations Dummy", "Deathmark", 2.0, stacks=10, is_dot=False, icon="dm")
        tracker.log_effect_removed("Operations Dummy", "Deathmark", 14.0)
        tracker.finalize_effects(20.0)

        rows = build_buff_rows(tracker, target_name="Operations Dummy", time_origin=0.0, fight_duration=20.0)
        by_name = {r["name"]: r for r in rows}
        self.assertEqual(by_name["Force Valor"]["category"], "passive")
        self.assertEqual(by_name["Internal Helper"]["category"], "hidden")
        self.assertEqual(by_name["Proc Lockout"]["category"], "lockout")
        self.assertEqual(by_name["Recklessness"]["category"], "player_buff")
        self.assertEqual(by_name["Creeping Terror"]["category"], "target_dot")
        self.assertEqual(by_name["Deathmark"]["category"], "target_debuff")

        # Timeline windows should only include dynamic non-passive, non-hidden, non-lockout effects
        tl = build_timeline_buff_windows(rows)
        tl_names = [b["name"] for b in tl]
        self.assertEqual(tl_names, ["Recklessness", "Creeping Terror", "Deathmark"])
        self.assertFalse(tl[0]["is_target"])
        self.assertTrue(tl[1]["is_target"])
        self.assertEqual(tl[1]["category"], "target_dot")
        self.assertEqual(tl[2]["category"], "target_debuff")

    def test_cli_buff_breakdown_hides_passives_by_default(self):
        tracker = Metrics()
        tracker.log_effect_applied("Player", "Class Buff", 0.0, stacks=1, is_passive=True)
        tracker.log_effect_applied("Player", "Hidden Tag", 0.0, stacks=1, is_hidden=True)
        tracker.log_effect_applied("Player", "Polarity Shift", 1.0, stacks=1)
        tracker.log_effect_removed("Player", "Polarity Shift", 11.0)

        buf = io.StringIO()
        with redirect_stdout(buf):
            tracker.print_buff_breakdown(20.0)
        out = buf.getvalue()
        self.assertIn("Polarity Shift", out)
        self.assertNotIn("Class Buff", out)
        self.assertNotIn("Hidden Tag", out)
        self.assertIn("2 passive/hidden/lockout omitted", out)

        buf_all = io.StringIO()
        with redirect_stdout(buf_all):
            tracker.print_buff_breakdown(20.0, include_passives=True)
        out_all = buf_all.getvalue()
        self.assertIn("Class Buff", out_all)
        self.assertIn("Hidden Tag", out_all)

    def test_extract_effect_meta_resolves_dot_lockout_and_icon(self):
        eff = SimpleNamespace(
            is_passive=False,
            is_hidden=False,
            tags=frozenset({"tag.abl.damage_over_time"}),
            total_ticks=6,
            slot_type="conSlotEffectNegative",
            icon=None,
            effect_blueprint=SimpleNamespace(is_hidden=False, icon="dot_icon"),
            ability_ref=None,
            fqn="abl.test.dot",
        )
        meta = extract_effect_meta(eff)
        self.assertFalse(meta["is_passive"])
        self.assertFalse(meta["is_hidden"])
        self.assertFalse(meta["is_lockout"])
        self.assertTrue(meta["is_dot"])
        self.assertEqual(meta["icon"], "dot_icon")
        self.assertEqual(meta["fqn"], "abl.test.dot")

        # SWTOR GOM visible buffs like Energy Lode / Supercharged Velocity have is_hidden=True in conSlotEffectPositive
        pos_hidden = SimpleNamespace(
            is_passive=False,
            is_hidden=True,
            tags=frozenset(),
            total_ticks=0,
            slot_type="conSlotEffectPositive",
            icon="energy_lode",
            effect_blueprint=None,
            ability_ref=None,
            fqn="abl.test.energy_lode",
        )
        self.assertFalse(extract_effect_meta(pos_hidden)["is_hidden"])

        other_hidden = SimpleNamespace(
            is_passive=False,
            is_hidden=True,
            tags=frozenset(),
            total_ticks=0,
            slot_type="conSlotEffectOther",
            icon=None,
            effect_blueprint=None,
            ability_ref=None,
            fqn="abl.test.internal",
        )
        self.assertTrue(extract_effect_meta(other_hidden)["is_hidden"])

    def test_cast_timeline_recorder_keeps_all_visible_buffs_with_stacks(self):
        effects = {}
        for i in range(1, 9):
            effects[f"b{i}"] = SimpleNamespace(
                name=f"Buff {i}",
                is_expired=False,
                is_passive=False,
                is_hidden=False,
                tags=frozenset(),
                stacks=i if i == 3 else 1,
            )
        effects["hidden"] = SimpleNamespace(
            name="Secret Helper", is_expired=False, is_passive=False, is_hidden=True, slot_type="conSlotEffectOther", tags=frozenset(), stacks=1
        )
        effects["lockout"] = SimpleNamespace(
            name="ICD Lock", is_expired=False, is_passive=False, is_hidden=False, tags=frozenset({"tag.lockout"}), stacks=1
        )

        class DummyAbility:
            name = "Test Strike"
            fqn = "abl.test.strike"
            triggers_gcd = True
            activation = {"type": "instant", "duration": 0.0}
            blueprint = SimpleNamespace(icon="strike_icon", activation=None)

            def cast(self, caster, tgt, sim, *args, **kwargs):
                return True

        abl = DummyAbility()
        player = SimpleNamespace(
            ability_db={"test_strike": abl},
            effects=effects,
            active_channel=None,
            active_cast=None,
            next_gcd=1.5,
            resource=SimpleNamespace(current_value=100.0),
            rotation=SimpleNamespace(current_step=0, sequence=[]),
        )
        sim = SimpleNamespace(current_time=0.0, frame_timing=False)
        rec = CastTimelineRecorder(player).install()
        self.assertTrue(abl.cast(player, None, sim))
        self.assertEqual(len(rec.rows), 1)
        buffs = rec.rows[0]["buffs"]
        self.assertEqual(len(buffs), 8)
        self.assertIn("Buff 3 (x3)", buffs)
        self.assertIn("Buff 8", buffs)
        self.assertNotIn("Secret Helper", buffs)
        self.assertNotIn("ICD Lock", buffs)

    def test_ui_files_have_buff_showcase_controls(self):
        sim_html = (REPO_ROOT / "tools" / "simulator_ui.html").read_text(encoding="utf-8")
        for token in (
            "setBuffFilter(",
            "toggleBuffPassives(",
            "toggleBuffInternal(",
            "setBuffSort(",
            "gantt-ruler",
            "buff-cat-pill",
        ):
            self.assertIn(token, sim_html)

        tl_html = (REPO_ROOT / "tools" / "rotation_timeline_ui.html").read_text(encoding="utf-8")
        for token in ("chkShowAllBuffs", "chkShowTargetDots", "Target DoTs / Debuffs"):
            self.assertIn(token, tl_html)


if __name__ == "__main__":
    unittest.main()
