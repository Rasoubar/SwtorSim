"""One attack of a raid boss from start to end: the fixed phrases, and facts read by hand from raw nodes."""

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from extractor.viewer_data import ViewerData  # noqa: E402
from extractor.viewer_story import SIZE, Said, Story, listed, story  # noqa: E402

DB = Path(__file__).resolve().parents[1] / "data" / "extractor" / "viewer" / "live.db"
KENOX = "abl.operation.enigma.boss.force_user."


class PhraseTests(unittest.TestCase):
    def test_lists(self):
        self.assertEqual(listed(["a", "b", "b", "c"], "or"), "a, b or c")

    def test_modes(self):
        self.assertIsNone(Story._only(set(SIZE), "8V"))
        self.assertEqual(Story._only({"8V", "8M", "16V", "16M"}, "8V"), "not in story mode")
        self.assertEqual(Story._only({"8M", "16M"}, "8M"), "only in master mode")

    def test_rows_with_one_result(self):
        """"If A" and "unless A" with one result need no A; a tick is added to "at once"; other checks stay apart."""
        merged = lambda *rows: [[str(t) for t in row["main"]] for row in Story._merge([{"name": None, "main": list(row), "fine": []} for row in rows])]
        self.assertEqual(merged([Said("if it has A", "has", ["A"])], [Said("unless it has A", "else")]), [[]])
        self.assertEqual(merged([], [Said("every 4s", "when")]), [["at once, and every 4s"]])
        self.assertEqual(len(merged([Said("if it has A", "has", ["A"])], [Said("if it has B", "has", ["B"])])), 2)

    def test_triggers_together(self):
        gets = lambda tag: {"trigger": "on_effect_received", "tags": [tag]}
        self.assertEqual(Story._together([gets("a"), gets("b"), {"trigger": "on_tick"}])[0]["tags"], ["a", "b"])


@unittest.skipUnless(DB.is_file(), "no node viewer database on this computer")
class StoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data, cls.cache = ViewerData(DB), {}
        cls.venn = story(cls.data, KENOX + "ven_diagram.ven_cast", "8V", cls.cache)

    @classmethod
    def tearDownClass(cls):
        cls.data.close()

    def test_venn_diagram(self):
        """The cast itself holds no damage: rings, marks, overlap and puddles are in three other abilities."""
        boxes = {box["title"]: box for box in self.venn["boxes"]}
        self.assertEqual(set(boxes), {"Venn Diagram", "Damage Ring Carrier", "Protection Ring Carrier", "Damage Mark", "Protection Mark", "Feedback Active", "Overlap", "Resonating"})
        self.assertIn({"every 1s", "if the holder does not have Overlap"}, [set(line["when"]) for line in boxes["Damage Mark"]["lines"]])
        self.assertIn("The closest player to you will gain the Damage Mark", boxes["Damage Ring Carrier"]["text"])
        steps = {(link["from"], link["to"]): link["when"] for link in self.venn["links"]}
        ident = {title: box["id"] for title, box in boxes.items()}
        passed = steps[ident["Damage Mark"], ident["Damage Ring Carrier"]]
        self.assertIn("not in story mode", passed)
        self.assertIn("if the player is not a tank", passed)
        self.assertIn("when the holder gets Resilience, Global Immunity or Force Shroud", passed)
        self.assertEqual(steps[ident["Damage Ring Carrier"], ident["Damage Mark"]], ["the closest player within 5.8m"])

    def test_the_mark_itself_is_passed_on(self):
        """A holder without the ring gives the mark straight to someone else. Seen in a veteran log of 2026-12-22."""
        mark = next(box["id"] for box in self.venn["boxes"] if box["title"] == "Damage Mark")
        found = [link for link in self.venn["links"] if link["from"] == link["to"] == mark]
        self.assertEqual(len(found), 1)
        self.assertIn("the closest player within 70m", found[0]["who"])

    def test_cooldowns_that_pass_an_attack_on(self):
        found = {}
        for discipline in ("dis.assassin.darkness", "dis.juggernaut.immortal"):
            boss = self.data.boss(KENOX[:-1], discipline)
            found[discipline] = {(row["name"], cooldown["name"]): said["passes"] for row in boss["attacks"] for cooldown, said in zip(boss["cooldowns"], row["answers"]) if "passes" in said}
        self.assertEqual(set(found["dis.assassin.darkness"]), {("Venn Diagram (Damage Mark)", "Force Shroud"), ("Venn Diagram (Damage Mark)", "Force Cloak")})
        shroud, cloak = (found["dis.assassin.darkness"]["Venn Diagram (Damage Mark)", name] for name in ("Force Shroud", "Force Cloak"))
        self.assertEqual({way["where"] for way in shroud["ways"]}, {"not in story mode"})
        self.assertEqual((shroud["needs"], cloak["needs"]), ([], ["with Shroud of Madness"]))
        self.assertEqual(found["dis.juggernaut.immortal"], {})

    def test_story_mode_does_not_pass_the_mark(self):
        easy = story(self.data, KENOX + "ven_diagram.ven_cast", "8S", self.cache)
        self.assertFalse([link for link in easy["links"] if any("Force Shroud" in text for text in link["when"])])

    def test_same_files_same_words(self):
        self.assertEqual(self.venn, story(self.data, KENOX + "ven_diagram.ven_cast", "8V", {}))

    def test_damage_of_an_area(self):
        found = story(self.data, KENOX + "basic_abilities.casted_dodgeable_cone", "8V", self.cache)
        self.assertIn("Force damage (kinetic), area", [line["does"] for line in found["boxes"][0]["lines"]])

    def test_every_number_and_name_is_in_the_files(self):
        """Numbers are stored values, or those in metres (x10), as a width (x20) or in percent (x100). Titles are stored names."""
        for ability in ("ven_diagram.ven_cast", "freeze_tag.freeze_tag_cast", "basic_abilities.random_target_line_attack", "basic_abilities.dark_focus"):
            with self.subTest(ability):
                told = Story(self.data, KENOX + ability, "8V", self.cache)
                page, numbers, names = told.tell(), set(), set()
                todo, seen = [KENOX + ability], set()
                while todo:
                    fqn = todo.pop()
                    if fqn in seen:
                        continue
                    seen.add(fqn)
                    stack = [told.payload(fqn)]
                    while stack:
                        item = stack.pop()
                        if isinstance(item, dict):
                            names.add(item.get("name"))
                            stack += item.values()
                        elif isinstance(item, list):
                            stack += item
                        elif isinstance(item, (int, float)) and not isinstance(item, bool):
                            numbers |= {round(abs(item) * by, 2) for by in (1, 10, 20, 100)}
                        elif isinstance(item, str) and item.startswith("abl."):
                            todo.append(item)
                for box in page["boxes"]:
                    self.assertTrue(any(name and box["title"] in name for name in names), box["title"])
                    said = [*box["facts"], *(text for line in box["lines"] for text in [*line["when"], line["does"]])]
                    said += [text for link in page["links"] if link["to"] == box["id"] for text in link["when"]]
                    for number in re.findall(r"\d+(?:\.\d+)?", " ".join(said)):
                        self.assertIn(round(float(number), 2), numbers, said)


if __name__ == "__main__":
    unittest.main()
