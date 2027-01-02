"""Fight plans of raid bosses: the general rules, and facts read by hand from the raw nodes of a few fights."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from extractor.viewer_data import ViewerData  # noqa: E402
from extractor.viewer_fights import SELF, Plan, label_hash, truth  # noqa: E402
from extractor.viewer_story import visible  # noqa: E402

DB = Path(__file__).resolve().parents[1] / "data" / "extractor" / "viewer" / "live.db"


class RuleTests(unittest.TestCase):
    def test_names_of_things_in_a_room(self):
        self.assertEqual(SELF, 10632978767332460968)
        self.assertEqual(label_hash("ENC_CLONES_BEAMS"), 5317616881626106133)
        self.assertEqual(label_hash("dread_master_bestia"), label_hash("DREAD_MASTER_BESTIA"))

    def test_unknown_stays_unknown(self):
        both = {"op": "and", "operands": [{"condition": "a"}, {"condition": "b"}]}
        self.assertIsNone(truth(both, {"a": True, "b": None}))
        self.assertIs(truth(both, {"a": False, "b": None}), False)
        self.assertIs(truth({**both, "op": "or"}, {"a": True, "b": None}), True)
        self.assertIsNone(truth({"op": "not", "operands": [{"condition": "b"}]}, {"b": None}))

    def test_order_of_phases(self):
        start, half = {"kind": "start", "after": 0}, {"kind": "health", "at": [50.0], "after": 0}
        after = {"kind": "use", "at": [], "during": [3], "after": 5}
        self.assertEqual(Plan._in_order({1: [half], 2: [after], 3: [start]}), [3, 2, 1])
        self.assertEqual(Plan._in_order({1: [start], 2: [], 3: []}), [1, 2, 3], "without a cause the number decides")


@unittest.skipUnless(DB.is_file(), "no node viewer database on this computer")
class FightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data, cls.cache = ViewerData(DB), {}

    @classmethod
    def tearDownClass(cls):
        cls.data.close()

    def boss(self, key, name, mode="8V"):
        return next(e for e in Plan(self.data, key, mode, self.cache).page() if e["who"][0]["name"] == name and e["boss"])

    def causes(self, boss):
        return {p["phase"]: [(c["kind"], c.get("at") or [], c["after"]) for c in p["causes"]] for p in boss["phases"]}

    def test_phases_from_health_limits(self):
        """A passive keeps the boss above a health limit; reaching it sets the phase."""
        found = self.causes(self.boss("abl.operation.iokath.boss.tyth", "TYTH"))
        self.assertEqual((found[2], found[3]), ([("health", [60.0], 0)], [("health", [25.0], 0)]))

    def test_phases_from_scripts_and_abilities(self):
        boss = self.boss("abl.operation.oricon.fortress.boss.dread_master_brontes", "Dread Master Brontes")
        found = self.causes(boss)
        self.assertEqual(found[4], [("health", [50.0], 0)])
        self.assertEqual(found[3], [("death", [], 22.0)])
        self.assertEqual([p["phase"] for p in boss["phases"]][0], 1)
        self.assertEqual(found[7], [], "nothing in the files sets it")

    def test_styrak(self):
        for mode, enrage in (("8S", 520), ("8V", 480)):
            with self.subTest(mode):
                boss = self.boss("abl.qtr.1x6.raid.darvannis.boss.dread_master", "Dread Master Styrak", mode)
                self.assertEqual([p["phase"] for p in boss["phases"]], [1, 2, 3])
                self.assertEqual(self.causes(boss)[2], [("use", [15.0], 0)])
                self.assertEqual(boss["timers"][0]["seconds"], enrage)

    def test_a_script_can_change_another_enemy(self):
        """Bestia's script sends the others into phase 3 at 15% health; its own phase 1 starts with "self"."""
        key = "abl.operation.oricon.palace.boss.dread_council"
        for name in ("Dread Master Raptus", "Dread Master Tyrans"):
            with self.subTest(name):
                self.assertIn(("use", [15.0], 0), self.causes(self.boss(key, name))[3])

    def test_moves_without_damage_that_give_an_effect(self):
        """Emboldened deals no damage, but what it gives is told; a move that only talks to the script stays without."""
        for mode, amount in (("8S", "+25%"), ("8V", "+100%")):
            with self.subTest(mode):
                zorn = next(e for e in Plan(self.data, "abl.qtr.1x2.raid.denova.boss.troll", mode, self.cache).page() if e["who"][0]["name"] == "Zorn")
                rows = {row["name"]: row for row in zorn["rows"]}
                fearful, emboldened = rows["Emboldened"]["gives"]  # and not that it removes stuns
                self.assertEqual((fearful["name"], fearful["on"], fearful["facts"]), ("Fearful", "every player within 30m", ["lasts 15s"]))
                self.assertEqual(fearful["does"], [f"{amount} damage received from several attacks"])
                self.assertEqual((emboldened["name"], emboldened["on"], emboldened["does"]), ("Emboldened", "itself", []))
                self.assertIn("extreme damage", emboldened["text"])
                self.assertEqual(rows["Flurry"]["gives"], [], "an attack with damage")
                self.assertTrue(rows["Enrage"]["gives"][0]["does"][0].endswith("damage done"), "a hidden effect that does something")

    def test_moves_without_damage_are_sorted(self):
        enemies = Plan(self.data, next(key for key in self.data._raid_fights() if key.endswith(".reek")), "8V", self.cache).page()
        rows = {row["name"]: row for enemy in enemies for row in enemy["rows"]}
        self.assertEqual([g["does"] for g in rows["Grapple"]["gives"]], [["pulls to the caster"]])
        self.assertEqual((rows["Taunt Immunity"]["gives"], rows["Taunt Immunity"]["immune"]), ([], ["taunts"]))

    def test_what_players_see(self):
        self.assertTrue(visible({"icon": "a.png"}))
        self.assertFalse(visible({"icon": "a.png", "is_hidden": True}) or visible({"name": "Marker"}) or visible(None))


if __name__ == "__main__":
    unittest.main()
