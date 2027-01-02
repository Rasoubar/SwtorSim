"""Rotation blocks: steps outside the loop with an entry point, a leave rule and a place to come back to."""

import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace

from src.swtorsim.cast_timeline import rotation_steps_of
from src.swtorsim.mirror import mirror_rotation_data
from src.swtorsim.rotation import MAX_BLOCK_PASSES, Rotation
from src.swtorsim.rotation_builder import build_rotation_file_data, normalize_blocks, normalize_rotation_steps
from src.swtorsim.web_gui import execute_simulation_from_payload

ROOT = Path(__file__).resolve().parents[1]
ANCHOR = {"type": "loop_anchor"}
OPENER_RETURN = {"type": "opener_return"}


def _js_runtime():
    """Node, or the one inside VS Code when Node is not installed."""
    node = shutil.which("node")
    if node:
        return node, dict(os.environ)
    code = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "Code.exe"
    if code.is_file():
        return str(code), {**os.environ, "ELECTRON_RUN_AS_NODE": "1"}
    return None


def fixed(name):
    return {"type": "fixed", "ability_id": name}


def optional(name, **extra):
    return {"type": "optional", "ability_id": name, "rules": {}, **extra}


def enter(block="B", **condition):
    return {"type": "block_enter", "block": block, **condition}


def back(block="B"):
    return {"type": "block_return", "block": block}


def block(*steps, name="B", **extra):
    return {"name": name, "steps": list(steps), **extra}


class _Ability:
    def __init__(self, name, fight, off_gcd, ready):
        self.name = name
        self.fight = fight
        self.triggers_gcd = not off_gcd
        self.ready = ready

    def can_cast(self, player, target, sim, allow_clip=False):
        return self.ready(sim.current_time)

    def cast(self, player, target, sim, allow_clip=False):
        if not self.can_cast(player, target, sim):
            return False
        self.fight.log.append(self.name)
        self.fight.times.append(round(sim.current_time, 3))
        counts = sim.tracker.cast_counts
        counts[self.name] = counts.get(self.name, 0) + 1
        if self.triggers_gcd:
            player.next_gcd = sim.current_time + 1.0
        return True


class _Fight:
    """One decision per second, plus the early ones the rotation asks for. Lower-case abilities have a GCD, others not."""

    def __init__(self, steps, blocks=(), weave=(), ready=None, loop=True):
        self.log = []
        self.times = []
        names = set("abcdefghxyRS")
        ready = ready or {}
        self.sim = SimpleNamespace(current_time=0.0, tracer=None, tracker=SimpleNamespace(cast_counts={}))
        self.player = SimpleNamespace(
            ability_db={n: _Ability(n, self, n.isupper(), ready.get(n, lambda now: True)) for n in names},
            next_gcd=0.0, active_channel=None, active_cast=None, current_target=None, pre_combat=None,
        )
        self.rotation = Rotation("r", {"sequence": list(steps), "blocks": list(blocks), "weave": list(weave)}, loop=loop)

    def play(self, casts):
        """The first ``casts`` casts, as one string."""
        for _ in range(3000):
            if len(self.log) >= casts:
                break
            if not self.rotation.evaluate(self.player, None, self.sim):
                now, ready_at = self.sim.current_time, self.player.next_gcd
                wake = self.rotation.next_early_wake(self.player, self.sim)
                self.sim.current_time = wake if wake else ready_at if ready_at > now else round(now + 0.1, 3)
        return "".join(self.log[:casts])


class BlockPlayTests(unittest.TestCase):
    def test_block_without_rules_runs_once_and_comes_back_after_the_entry(self):
        fight = _Fight([fixed("a"), enter(), fixed("b")], [block(fixed("x"), fixed("y"))])
        self.assertEqual(fight.play(8), "axybaxyb")

    def test_block_repeats_until_the_ability_was_used(self):
        fight = _Fight(
            [fixed("a"), enter(), fixed("b")],
            [block(fixed("x"), fixed("y"), optional("R"), leave={"used": "R"})],
            ready={"R": lambda now: now >= 4.9},
        )
        self.assertEqual(fight.play(9), "axyxyRbax")

    def test_leaves_in_the_middle_of_a_pass(self):
        fight = _Fight(
            [fixed("a"), enter(), fixed("b")], [block(optional("R"), fixed("x"), fixed("y"), leave={"used": "R"})],
        )
        self.assertEqual(fight.play(3), "aRb")

    def test_an_earlier_use_does_not_end_the_block(self):
        fight = _Fight(
            [fixed("a"), optional("R"), enter(), fixed("b")],
            [block(fixed("x"), optional("R"), leave={"used": "R"})],
            ready={"R": lambda now: now < 1.0 or now >= 2.9},
        )
        self.assertEqual(fight.play(5), "aRxxR")

    def test_a_use_on_cooldown_ability_ends_the_block(self):
        fight = _Fight(
            [ANCHOR, fixed("a"), enter(), fixed("b")], [block(fixed("x"), fixed("y"), leave={"used": "R"})],
            weave=[optional("R")], ready={"R": lambda now: 1.8 <= now < 2.0},
        )
        self.assertEqual(fight.play(5), "axRba")

    def test_entry_rule_used_only_counts_uses_since_the_last_time(self):
        ready = {"R": lambda now: 2.8 <= now < 3.5}  # off cooldown once, in the second pass
        fight = _Fight([fixed("a"), optional("R"), enter(used="R"), fixed("b")], [block(fixed("x"))], ready=ready)
        self.assertEqual(fight.play(8), "abaRxbab")

    def test_a_use_in_the_opener_does_not_start_a_block_of_the_loop(self):
        fight = _Fight(
            [fixed("c"), fixed("a"), ANCHOR, enter(used="c"), fixed("b")], [block(fixed("x"))],
        )
        self.assertEqual(fight.play(5), "cabbb")

    def test_comes_back_at_the_chosen_step(self):
        steps = [fixed("a"), enter(), fixed("b"), fixed("c"), back(), fixed("d")]
        self.assertEqual(_Fight(steps, [block(fixed("x"))]).play(6), "axdaxd")

    def test_coming_back_behind_the_last_step_starts_the_loop_again(self):
        steps = [fixed("c"), ANCHOR, fixed("a"), enter(), fixed("b"), back()]
        self.assertEqual(_Fight(steps, [block(fixed("x"))]).play(5), "caxax")

    def test_a_loop_block_never_comes_back_into_the_opener(self):
        steps = [back(), fixed("c"), ANCHOR, fixed("a"), enter(), fixed("b")]
        self.assertEqual(_Fight(steps, [block(fixed("x"))]).play(6), "caxbax")

    def test_opener_goes_on_at_the_chosen_loop_step(self):
        steps = [fixed("x"), ANCHOR, fixed("a"), fixed("b"), OPENER_RETURN, fixed("c"), fixed("d")]
        self.assertEqual(_Fight(steps).play(8), "xcdabcda")

    def test_an_opener_block_can_go_on_in_the_loop(self):
        steps = [fixed("c"), enter(), fixed("d"), ANCHOR, fixed("a"), back(), fixed("b")]
        self.assertEqual(_Fight(steps, [block(fixed("x"))]).play(6), "cxbaba")

    def test_two_blocks_at_one_place(self):
        steps = [fixed("a"), enter("B"), enter("C"), fixed("b")]
        self.assertEqual(_Fight(steps, [block(fixed("x")), block(fixed("y"), name="C")]).play(5), "axyba")

    def test_weaves_stay_out_of_a_block_of_the_opener(self):
        steps = [fixed("a"), enter(), ANCHOR, fixed("b")]
        self.assertEqual(_Fight(steps, [block(fixed("x"))], weave=[optional("R")]).play(4), "axRb")

    def test_a_rotation_that_does_not_loop_ends(self):
        fight = _Fight([fixed("a"), fixed("b"), enter()], [block(fixed("x"))], loop=False)
        self.assertEqual(fight.play(9), "abx")


class BlockSafetyTests(unittest.TestCase):
    def test_left_after_the_most_passes_and_reported(self):
        fight = _Fight([fixed("a"), enter(), fixed("b")], [block(fixed("x"), leave={"used": "S"})])
        self.assertEqual(fight.play(MAX_BLOCK_PASSES + 2), "a" + "x" * MAX_BLOCK_PASSES + "b")
        self.assertEqual(fight.rotation.block_limits, {"B": 1})

    def test_left_after_a_pass_that_casts_nothing(self):
        fight = _Fight(
            [fixed("a"), enter(), fixed("b")], [block(optional("x"), leave={"used": "S"})], ready={"x": lambda now: False},
        )
        self.assertEqual(fight.play(4), "abab")
        self.assertEqual(fight.times[:3], [0.0, 1.0, 2.0])
        self.assertEqual(fight.rotation.block_limits, {})

    def test_blocks_that_lead_to_each_other_do_not_hang(self):
        never = lambda now: False  # noqa: E731
        steps = [enter("B"), back("C"), fixed("a"), enter("C"), back("B"), optional("b")]
        blocks = [block(optional("x")), block(optional("y"), name="C")]
        fight = _Fight(steps, blocks, ready={n: never for n in "abxy"})
        self.assertEqual(fight.play(1), "")

    def test_a_loop_and_block_without_a_cast_wait_instead_of_hanging(self):
        fight = _Fight([enter(), optional("a")], [block(optional("x"))], ready={"a": lambda n: n >= 3, "x": lambda n: False})
        self.assertEqual(fight.play(1), "a")

    def test_a_block_nothing_enters_and_unknown_names_change_nothing(self):
        steps = [fixed("a"), enter("typo"), back("typo"), fixed("b")]
        fight = _Fight(steps, [block(fixed("x")), block(name="empty")])
        self.assertEqual(fight.play(5), "ababa")
        self.assertEqual(len(fight.rotation.sequence), 2)


class BlockEarlyPressTests(unittest.TestCase):
    """Off-GCD abilities are pressed before the GCD ends, also across the edge of a block."""

    def test_first_step_of_a_block(self):
        fight = _Fight([fixed("a"), enter(), fixed("b")], [block(optional("R", lead_time=0.4), fixed("x"))])
        self.assertEqual(fight.play(3), "aRx")
        self.assertEqual(fight.times, [0.0, 0.6, 1.0])

    def test_first_step_after_a_block(self):
        fight = _Fight([fixed("a"), enter(), optional("R", lead_time=0.4), fixed("b")], [block(fixed("x"))])
        self.assertEqual(fight.play(4), "axRb")
        self.assertEqual(fight.times, [0.0, 1.0, 1.6, 2.0])

    def test_looking_ahead_does_not_decide_an_entry(self):
        fight = _Fight([fixed("a"), enter(used="R"), fixed("b")], [block(fixed("x"))])
        fight.rotation.evaluate(fight.player, None, fight.sim)
        before = fight.rotation._place
        fight.sim.current_time = 0.5
        self.assertFalse(fight.rotation.evaluate(fight.player, None, fight.sim))
        fight.rotation.next_early_wake(fight.player, fight.sim)
        self.assertEqual(fight.rotation._place, before)


class BlockFileTests(unittest.TestCase):
    STEPS = [fixed("a"), enter(used="R", rules={"target_hp_pct": {"pct": 0.3, "comparison": "lte"}}), back(), ANCHOR, OPENER_RETURN]
    BLOCKS = [block(fixed("x"), optional("S"), leave={"used": "S"})]

    def test_save_and_load_keep_everything(self):
        saved = json.loads(json.dumps(build_rotation_file_data(self.STEPS, None, blocks=self.BLOCKS)))
        self.assertEqual(normalize_rotation_steps(saved), (self.STEPS, []))
        self.assertEqual(normalize_blocks(saved), (self.BLOCKS, []))

    def test_a_rotation_without_blocks_is_saved_as_before(self):
        self.assertEqual(build_rotation_file_data([fixed("a")], None), [fixed("a")])
        self.assertEqual(normalize_blocks([fixed("a")]), ([], []))

    def test_left_out_parts_are_reported(self):
        clean, warnings = normalize_blocks([block(fixed("x"), enter()), block(fixed("y"))])
        self.assertEqual(clean, [block(fixed("x"))])
        text = "\n".join(warnings)
        for part in ("markers inside a block", "no name of its own"):
            self.assertIn(part, text)

    def test_mirror_translates_blocks(self):
        maps = {"ability_slug_map": {"rabid": "valor", "x": "y", "R": "S"}, "target_slugs": set()}
        data = {"sequence": [enter(used="rabid")], "blocks": [block(fixed("x"), leave={"used": "R"})]}
        out = mirror_rotation_data(data, maps, None).data
        self.assertEqual(out["sequence"][0]["used"], "valor")
        self.assertEqual((out["blocks"][0]["steps"][0]["ability_id"], out["blocks"][0]["leave"]["used"]), ("y", "S"))


def _page(name):
    return (ROOT / "tools" / name).read_text(encoding="utf-8")


def _js(source, *names):
    """Top-level functions of a page or script (closing brace at the function's own indent)."""
    return "\n".join(re.search(rf"^( *)function {n}\(.*?^\1}}$", source, re.S | re.M).group(0) for n in names)


def _run_js(source, expression):
    runtime = _js_runtime()
    if runtime is None:
        raise unittest.SkipTest("no JavaScript runtime on this computer")
    code = f"{source}\nprocess.stdout.write(JSON.stringify({expression}));"
    out = subprocess.run([runtime[0], "-e", code], env=runtime[1], capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


class BlockEditorTests(unittest.TestCase):
    """The Rotation Builder keeps main steps and blocks in one list."""

    MAIN = [fixed("a"), ANCHOR, enter(used="R"), fixed("b"), back(), fixed("c")]
    BLOCKS = [block(fixed("x"), optional("R"), leave={"used": "R"}), block(fixed("y"), name="C")]

    @classmethod
    def setUpClass(cls):
        page = _page("rotation_builder_ui.html")
        cls.source = (
            'const STEP_TYPES = ["fixed", "optional", "priority_block"]; const isRealStep = (s) => STEP_TYPES.includes(s.type);'
            "const resolveAbilityDisplay = (id) => (id === 'gone' ? null : { slug: id, name: id });\n"
            + _js(page, "joinBlocks", "splitBlocks", "mainEnd", "blockEnd", "tidyMarkers", "lintBlocks", "vizExecSteps")
        )

    def _js(self, expression):
        return _run_js(self.source, expression)

    def test_file_to_editor_and_back(self):
        out = self._js(f"splitBlocks(joinBlocks({json.dumps(self.MAIN)}, {json.dumps(self.BLOCKS)}))")
        self.assertEqual(out, {"steps": self.MAIN, "blocks": self.BLOCKS})

    def test_step_numbers_are_the_engines(self):
        config = {"sequence": self.MAIN, "blocks": self.BLOCKS}
        engine = [s.ability_id for s in Rotation("r", config).sequence]
        editor = self._js(f"vizExecSteps(joinBlocks({json.dumps(self.MAIN)}, {json.dumps(self.BLOCKS)}))")
        self.assertEqual([e["step"]["ability_id"] for e in editor["exec"]], engine)
        self.assertEqual((editor["mainCount"], [(b["first"], b["last"]) for b in editor["blocks"]]), (3, [(4, 5), (6, 6)]))
        views = [s["ability_id"] for s in rotation_steps_of(config) if s["type"] in ("fixed", "optional", "priority_block")]
        self.assertEqual(views, engine)

    def test_a_marker_moved_into_a_block_goes_back_to_the_loop(self):
        flat = [fixed("a"), {"type": "block_start", "name": "B"}, fixed("x"), enter()]
        self.assertEqual(self._js(f"tidyMarkers({json.dumps(flat)})"), [flat[0], flat[3], flat[1], flat[2]])

    def test_linter(self):
        good = f"lintBlocks(joinBlocks({json.dumps(self.MAIN)}, {json.dumps(self.BLOCKS[:1])}), [])"
        self.assertEqual(self._js(good), [])
        main = [OPENER_RETURN, back(), ANCHOR, enter(), enter("typo"), fixed("a")]
        blocks = [block(fixed("x"), leave={"used": "S"}), block(name="Empty", leave={"used": "gone"})]
        text = "\n".join(self._js(f"lintBlocks(joinBlocks({json.dumps(main)}, {json.dumps(blocks)}), [])"))
        for part in ("below the End Of Opener", "back into the opener", "'typo', which does not exist", "nothing in it",
                     "'Empty' has no steps", "'Empty' has no entry", "'gone' (Empty) is not in"):
            self.assertIn(part, text)
        self.assertNotIn("nothing in it", "\n".join(self._js(
            f"lintBlocks(joinBlocks({json.dumps(main)}, {json.dumps(blocks[:1])}), [{{ability_id: 'S'}}])")))

    def test_every_way_out_of_the_editor_carries_the_blocks(self):
        page = _page("rotation_builder_ui.html")
        self.assertEqual(page.count("...splitBlocks(rotationSteps),"), 2)  # save and mirror
        self.assertIn("blocks: splitBlocks(rotationSteps).blocks,", page)  # preview
        self.assertIn("if (blocks.length) data.blocks = blocks;", page)  # download and raw JSON
        self.assertIn("blocks: payload.blocks,", _page("web/pyodide_client.js"))
        self.assertNotRegex(page, r"rotationSteps\.push\(\{\s+type: \"(fixed|loop_anchor)\"")  # would land in the last block


class BlockViewTests(unittest.TestCase):
    def test_share_image_describes_blocks(self):
        source = (
            "const shareAbility = (snap, id) => ({ name: id }); const shareFlattenRules = () => []; const shareRuleText = () => '';\n"
            + _js(_page("share_image.js"), "shareBlocks")
        )
        config = {
            "sequence": [fixed("o"), ANCHOR, fixed("a"), enter(used="R"), OPENER_RETURN, fixed("b"), fixed("c"), back()],
            "blocks": [block(fixed("x"), leave={"used": "S"})],
        }
        out = _run_js(source, f"shareBlocks({{}}, {json.dumps(rotation_steps_of(config))})")
        self.assertEqual((len(out["opener"]), len(out["loop"]), out["openerEnters"]), (1, 3, 3))
        self.assertEqual(
            out["blocks"][0]["text"],
            "Enters before step 3 if R was used. Repeats until S was used, then goes on with step 2.",
        )

    def test_map_has_a_lane_per_block(self):
        page = _page("rotation_map_ui.html")
        self.assertIn("STATE.blocks.map((b, i) => blockLaneHtml(", page)
        for op in ("blockAdd", "openerReturn", "blockMarker"):
            self.assertIn(f'op: "{op}"', page)
            self.assertIn(f'case "{op}":', _page("rotation_builder_ui.html"))

    def test_results_warn_about_a_block_that_never_ends(self):
        self.assertIn("stalls.block_limits", _page("simulator_ui.html"))


class BlockRealFightTests(unittest.TestCase):
    """The Carnage rotation with a Rabid block, in the real engine."""

    @classmethod
    def setUpClass(cls):
        cls.config = json.loads((ROOT / "data" / "run_config" / "Carnage.json").read_text(encoding="utf-8"))
        cls.rotation = json.loads((ROOT / cls.config["rotation_path"]).read_text(encoding="utf-8"))

    def _run(self, rotation, **payload):
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rotation.json"
            path.write_text(json.dumps(rotation), encoding="utf-8")
            return execute_simulation_from_payload(
                {**self.config, "mode": "TEST", "dummy_hp": 3_000_000, "rotation_path": str(path), **payload}
            )

    def _with_block(self, leave):
        """A plain Carnage rotation that builds its own Rage; Rabid leads into a block of Massacre and builders."""
        def best_of(name, *ids):
            return {"type": "priority_block", "name": name, "pool": [{"ability_id": i, "rules": {}} for i in ids]}

        steps = [
            optional("berserk"), optional("rabid"), enter("Rabid", used="rabid"),
            best_of("Main", "ravage", "battering_assault", "devastating_blast", "massacre", "assault"),
        ]
        inner = block(best_of("In Rabid", "massacre", "battering_assault", "assault"), optional("berserk"), name="Rabid", leave=leave)
        return {**self.rotation, "sequence": steps, "blocks": [inner]}

    def test_rabid_block_ends_with_berserk(self):
        result = self._run(self._with_block({"used": "berserk"}))
        casts = [c for c in result["cast_timeline"]["casts"] if c["phase"] == "rotation"]
        inside = [c["step_index"] > 3 for c in casts]
        starts = [i for i in range(1, len(casts)) if inside[i] and not inside[i - 1]]
        ends = [i for i in range(len(casts) - 1) if inside[i] and not inside[i + 1]]
        self.assertGreaterEqual(len(ends), 1)
        self.assertEqual({casts[i - 1]["slug"] for i in starts}, {"rabid"})
        self.assertEqual({casts[i]["slug"] for i in ends}, {"berserk"})
        self.assertEqual(sum(c["slug"] == "berserk" for c, i in zip(casts, inside) if i), len(ends))
        self.assertTrue(result["killed_target"])
        self.assertNotIn("block_limits", result["stalls"])

    def test_batch_reports_a_block_that_never_ends(self):
        result = self._run(self._with_block({"used": "saber_ward"}), mode="BATCH", iterations=2, dummy_hp=4_000_000)
        self.assertEqual(result["stalls"]["block_limits"], {"Rabid": 2})


if __name__ == "__main__":
    unittest.main()
