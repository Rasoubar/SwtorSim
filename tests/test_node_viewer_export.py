"""The node viewer's files for the website (src/extractor/viewer_export.py), its build step and the simulator's links to it."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "src"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from extractor import viewer_export  # noqa: E402
from src.swtorsim import web_gui  # noqa: E402
from tools import build_web_release  # noqa: E402

VIEWER_HTML = (ROOT / "tools" / "node_viewer_ui.html").read_text(encoding="utf-8")
SIMULATOR_HTML = (ROOT / "tools" / "simulator_ui.html").read_text(encoding="utf-8")
NOTHING = {"changed_by": [], "affects": [], "set_off_by": {}, "results": {}, "never": [], "when": {}, "names": {}, "icons": {},
           "cooldowns": {}, "limits": {}, "switches": []}


class PackedTests(unittest.TestCase):
    def test_one_talent_per_level(self):
        rows = [{"fqn": fqn, "level": level} for fqn, level in (("tal.b", 27), ("tal.a", 39), ("tal.c", 39))]
        self.assertEqual(viewer_export.pick_sets(rows), ["", "tal.a", "tal.a,tal.b", "tal.b", "tal.b,tal.c", "tal.c"])

    def test_same_value_same_bytes_and_back(self):
        value = {"b": [1, "\u00e9"], "a": None}
        self.assertEqual(viewer_export.packed(value), viewer_export.packed(value))
        with tempfile.TemporaryDirectory() as tmp:
            viewer_export._write(Path(tmp), "deep/x", value)
            self.assertEqual(viewer_export.unpacked(Path(tmp) / "deep" / "x.json.gz"), value)


class ClassFileTests(unittest.TestCase):
    def test_follows_what_the_nodes_of_a_class_name(self):
        payloads = {"abl.a": {"runs": "abl.b"}, "abl.b": {"runs": ["abl.c"]}, "abl.c": {"runs": "abl.a"}, "abl.other": {}}
        data = SimpleNamespace(
            discipline=lambda dis: {"nodes": {"abl.a": {}, "abl.gone": {}}}, class_map=lambda dis: {"links": []},
            node=lambda fqn, dis: {**NOTHING, "payload": payloads[fqn], "fields": ["raw"], "affects": [dis]})
        made = viewer_export.class_file(data, "dis.x.y", set(payloads))
        self.assertEqual(list(made["nodes"]), ["abl.a", "abl.b", "abl.c"])
        self.assertEqual(made["nodes"]["abl.b"], {**NOTHING, "affects": ["dis.x.y"]})


class TagsFileTests(unittest.TestCase):
    def test_a_page_for_every_tag_of_the_list(self):
        data = SimpleNamespace(tags=lambda dis: [["tag.b", 1, 1], ["tag.a", 1, 0]], tag=lambda tag, dis: {"tag": tag, "dis": dis})
        self.assertEqual(viewer_export.tags_file(data, "dis.x"), {
            "list": [["tag.b", 1, 1], ["tag.a", 1, 0]], "of": {"tag.a": {"tag": "tag.a", "dis": "dis.x"}, "tag.b": {"tag": "tag.b", "dis": "dis.x"}}})


class FightFileTests(unittest.TestCase):
    @staticmethod
    def boss(key, dis, gear=True):
        answers = [{"level": "full"}, {"level": "part" if gear else "no"}]
        return {"key": key, "raid": "R", "cooldowns": [dis, gear], "with_gear": 1,
                "attacks": [{"name": "Hit", "answers": answers}, {"name": "Burn", "answers": answers[::-1]}]}

    def test_every_answer_can_be_put_back_together(self):
        players = [{"fqn": "dis.t", "role": "Tank"}, {"fqn": "dis.d", "role": "DPS"}]
        made, cooldowns = viewer_export.fight_file(SimpleNamespace(boss=self.boss), "f", players)
        self.assertEqual(sorted(made["of"]), ["dis.d", "dis.d|0", "dis.t"])  # only DPS specs are asked with and without gear
        self.assertEqual(len(made["answers"]), 3)
        for name, dis, gear in (("dis.t", "dis.t", True), ("dis.d", "dis.d", True), ("dis.d|0", "dis.d", False)):
            attacks = [{**attack, "answers": [made["answers"][n] for n in row]} for attack, row in zip(made["fight"]["attacks"], made["of"][name])]
            self.assertEqual({**made["fight"], **cooldowns[name], "attacks": attacks}, self.boss("f", dis, gear))


class StoriesFileTests(unittest.TestCase):
    def test_each_page_once_and_found_again_by_mode(self):
        told = lambda fqn, mode: None if fqn == "abl.gone" else {"fqn": fqn, "mode": mode, "boxes": [mode == "8S" and fqn == "abl.a"]}
        plan = {"of": {"8S": 0, "8V": 0}, "plans": [[{"rows": [{"fqn": "abl.a"}, {"fqn": "abl.gone"}]}]]}
        made = viewer_export.stories_file(SimpleNamespace(story=told), plan, [{"fqns": ["abl.a", "abl.b"]}])
        self.assertEqual(list(made["of"]), ["abl.a", "abl.b"])
        self.assertEqual(len(made["stories"]), 3)
        for fqn, row in made["of"].items():
            for mode, number in zip(made["modes"], row):
                self.assertEqual({**made["stories"][number], "mode": mode}, told(fqn, mode))


@unittest.skipUnless((ROOT / "data" / "extractor" / "viewer" / "live_web" / "stamp.txt").is_file()
                     and (ROOT / "data" / "extractor" / "viewer" / "live.db").is_file(), "no node viewer files on this computer")
class RealFilesTests(unittest.TestCase):
    """The files say the same as the viewer, on a few examples."""

    @classmethod
    def setUpClass(cls):
        cls.folder = ROOT / "data" / "extractor" / "viewer" / "live_web"
        cls.data = viewer_export.ViewerData(ROOT / "data" / "extractor" / "viewer" / "live.db")
        if viewer_export.read_stamp(cls.folder) != viewer_export.web_stamp(cls.data.meta["built"]):
            cls.data.close()
            raise unittest.SkipTest("the files are older than the viewer; a website build renews them")
        cls.index = cls.read("index")

    @classmethod
    def tearDownClass(cls):
        cls.data.close()

    @classmethod
    def read(cls, name):
        return viewer_export.unpacked(cls.folder / f"{name}.json.gz")

    @staticmethod
    def plain(value):
        return json.loads(json.dumps(value))

    def test_class_and_its_nodes(self):
        dis = "dis.assassin.hatred"
        made = self.read(f"classes/{dis}")
        self.assertEqual(made["view"], self.plain(self.data.discipline(dis)))
        self.assertEqual(made["map"], self.plain(self.data.class_map(dis)))
        numbers = {row[0]: i for i, row in enumerate(self.index)}
        for fqn in sorted(made["nodes"])[::12]:
            i = numbers[fqn]
            stored = self.read(f"nodes/{i // viewer_export.CHUNK}")[i % viewer_export.CHUNK]
            free = stored.pop("free")
            asked, alone = self.data.node(fqn, dis), self.data.node(fqn)
            self.assertEqual({**stored, **made["nodes"][fqn]}, self.plain({**viewer_export.shared_part(asked), **viewer_export.answers_of(asked, viewer_export.OWN)}), fqn)
            self.assertEqual({**stored, **free}, self.plain({**viewer_export.shared_part(alone), **viewer_export.answers_of(alone, viewer_export.FREE)}), fqn)

    def test_every_way_to_pick_talents_is_there(self):
        dis = "dis.sorcerer.madness"
        nodes, picks = self.read(f"classes/{dis}")["nodes"], self.read(f"picks/{dis}")
        self.assertEqual(set(picks), {fqn for fqn, node in nodes.items() if node["choices"]})
        for fqn, sets in picks.items():
            self.assertEqual(sorted(sets), viewer_export.pick_sets(nodes[fqn]["choices"]))
        fqn = "abl.sith_inquisitor.skill.madness.creeping_terror"
        self.assertEqual(len(picks[fqn]), 6)
        for talents, answer in picks[fqn].items():
            self.assertEqual(answer, self.plain(self.data.picked(fqn, dis, talents.split(","))), talents)

    def test_every_listed_node_of_every_class_is_there(self):
        known = {row[0] for row in self.index}
        self.assertEqual(len(known), len(self.index))
        for row in self.read("home")["disciplines"]:
            made = self.read("classes/" + row["fqn"])
            self.assertLessEqual(set(made["view"]["nodes"]) & known, set(made["nodes"]), row["fqn"])


class PageTests(unittest.TestCase):
    def test_page_and_exporter_agree_on_the_file_size(self):
        self.assertIn(f"const NODES_PER_FILE = {viewer_export.CHUNK};", VIEWER_HTML)
        # Phones: the styles and the script must switch at the same width.
        self.assertIn("@media (max-width: 820px)", VIEWER_HTML)
        self.assertIn('const PHONE = matchMedia("(max-width: 820px)")', VIEWER_HTML)

    def test_page_only_takes_a_simulator_address_of_this_computer(self):
        self.assertIn(r"/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(from)", VIEWER_HTML)

    def test_simulator_has_the_button_and_the_launch_route(self):
        menu = SIMULATOR_HTML.split('id="settingsMenu"')[1].split("</details>")[0]
        self.assertRegex(menu, r'id="openNodeViewerBtn"[^\n]*>File explorer ')
        self.assertRegex(menu, r'id="openDefensivesGuideBtn"[^\n]*>Defensives guide ')
        self.assertIn("openNodeViewer({ bosses: 1, tank: selectedDisciplineFqn() })", SIMULATOR_HTML)
        self.assertRegex(SIMULATOR_HTML, r'fetch\("/api/launch_node_viewer", \{ method: "POST"')


class BuildTests(unittest.TestCase):
    def test_without_a_database_the_last_release_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder, missing = Path(tmp), Path(tmp) / "none.db"
            (folder / "node_viewer").mkdir()
            (folder / "node_viewer" / "stamp.txt").write_text("abc", encoding="utf-8")
            with mock.patch("builtins.print"):
                self.assertTrue(build_web_release.write_node_viewer(folder, missing))
            page = (folder / "node_viewer.html").read_text(encoding="utf-8")
            self.assertIn('NODE_VIEWER_FILES = "node_viewer/"; window.NODE_VIEWER_VERSION = "abc"', page)

    def test_without_any_files_the_page_is_left_out(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(build_web_release, "DEFAULT_DIST_DIR", Path(tmp) / "dist"), \
                mock.patch("builtins.print"):
            self.assertFalse(build_web_release.write_node_viewer(Path(tmp), Path(tmp) / "none.db"))
            self.assertFalse((Path(tmp) / "node_viewer.html").exists())


class NodeLinkTests(unittest.TestCase):
    @staticmethod
    def blueprint(fqn, name, kind, *effects):
        return SimpleNamespace(fqn=fqn, name=name, type=kind, effects={i: SimpleNamespace(name=e) for i, e in enumerate(effects)})

    def test_the_loadouts_own_ability_wins_a_shared_name(self):
        made = [self.blueprint("abl.sub", "Slash", "active"), self.blueprint("tal.slash", "Slash", "passive", "Bleeding"),
                self.blueprint("abl.slash", "Slash", "active", "Slash", "Burning")]
        inputs = {"loadout_blueprints": {bp.fqn: bp for bp in made}, "selected_fqns": ["tal.slash", "abl.slash"]}
        with mock.patch.object(web_gui, "discipline_fqn_for_spec", return_value="dis.a.b"):
            links = web_gui.node_links(SimpleNamespace(spec_path="x"), inputs)
        self.assertEqual(links, {"discipline_fqn": "dis.a.b",
                                 "node_fqns": {"Slash": "abl.slash", "Bleeding": "tal.slash", "Burning": "abl.slash"}})

    def test_viewer_started_by_hand_is_used(self):
        with mock.patch.object(web_gui, "_viewer_answers", return_value=True), mock.patch.object(web_gui, "_VIEWER_PORT", None):
            self.assertEqual(web_gui.ensure_node_viewer_running(), "http://127.0.0.1:8790/")


if __name__ == "__main__":
    unittest.main()
