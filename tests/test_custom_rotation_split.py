"""Pre-set / custom rotation split: saves and imports go to data/rotations/custom/, pre-sets are never written or deleted."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.swtorsim import pyodide_bridge
from src.swtorsim.run_config import (
    CUSTOM_ROTATIONS_DIR,
    custom_rotation_rel_dir,
    rotation_catalog_location,
)

ROOT = Path(__file__).resolve().parents[1]


def _read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def _slice(text, start_marker, length):
    start = text.index(start_marker)
    return text[start : start + length]


class CustomRotationPathTests(unittest.TestCase):
    def test_custom_dir_with_class_and_spec(self):
        self.assertEqual(custom_rotation_rel_dir("Marauder", "annihilation"), "data/rotations/custom/marauder/annihilation")

    def test_custom_dir_without_spec(self):
        self.assertEqual(custom_rotation_rel_dir("marauder", ""), CUSTOM_ROTATIONS_DIR)

    def test_custom_dir_strips_path_parts(self):
        self.assertEqual(custom_rotation_rel_dir("../marauder", "x/annihilation"), "data/rotations/custom/marauder/annihilation")

    def test_preset_location(self):
        self.assertEqual(rotation_catalog_location(("marauder", "annihilation", "Rotation.json")), ("marauder", "annihilation", False))

    def test_custom_location_strips_custom_part(self):
        self.assertEqual(
            rotation_catalog_location(("custom", "marauder", "annihilation", "Mine.json")),
            ("marauder", "annihilation", True),
        )

    def test_custom_file_without_class(self):
        self.assertEqual(rotation_catalog_location(("custom", "Mine.json")), ("", "", True))


class BridgeSaveRotationTests(unittest.TestCase):
    def test_save_writes_to_custom_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(pyodide_bridge, "SWTORSIM_ROOT", Path(tmp)):
                out = json.loads(pyodide_bridge.dispatch("SAVE_ROTATION", json.dumps({
                    "class_folder": "marauder",
                    "spec_folder": "annihilation",
                    "filename": "Rotation.json",
                    "steps": [{"type": "fixed", "ability_id": "ravage"}],
                })))
            self.assertEqual(out.get("path"), "data/rotations/custom/marauder/annihilation/Rotation.json")
            self.assertTrue((Path(tmp) / out["path"]).is_file())
            self.assertFalse((Path(tmp) / "data/rotations/marauder/annihilation/Rotation.json").exists())


class ServerRoutesTargetCustomTests(unittest.TestCase):
    def test_native_builder_save_uses_custom_dir(self):
        block = _slice(_read("src/swtorsim/rotation_builder.py"), 'if route == "/api/rotation/save":', 1400)
        self.assertIn("custom_rotation_rel_dir(class_folder, spec_folder)", block)

    def test_native_import_uses_custom_dir(self):
        block = _slice(_read("src/swtorsim/web_gui.py"), 'if route == "/api/custom_file/import":', 1200)
        self.assertIn("custom_rotation_rel_dir(class_folder, spec_folder)", block)

    def test_native_delete_refuses_presets(self):
        block = _slice(_read("src/swtorsim/web_gui.py"), 'if route == "/api/custom_file/delete":', 1000)
        self.assertNotIn("in_rotations", block)
        self.assertIn('"/custom/" not in', block)


class BrowserBuildTargetsCustomTests(unittest.TestCase):
    def setUp(self):
        self.js = _read("tools/web/pyodide_client.js")

    def test_save_path_is_custom(self):
        block = _slice(self.js, 'pathname === "/api/rotation/save"', 2600)
        self.assertIn("data/rotations/custom/${classFolder}/${specFolder}/${filename}", block)

    def test_import_folder_is_custom(self):
        block = _slice(self.js, 'pathname === "/api/custom_file/import"', 800)
        self.assertIn('let relFolder = "data/rotations/custom";', block)

    def test_delete_refuses_presets(self):
        block = _slice(self.js, 'pathname === "/api/custom_file/delete"', 800)
        self.assertIn('.includes("/custom/")', block)

    def test_old_saved_rotations_migrate_to_custom(self):
        block = _slice(self.js, "function loadCustomFilesFromStorage", 4200)
        self.assertIn('k.replace("data/rotations/", "data/rotations/custom/")', block)
        self.assertNotIn('replace("data/rotations/custom/", "data/rotations/")', block)
        self.assertIn('["rotation_path", "stats_path"]', block)


class RotationDropdownGroupsTests(unittest.TestCase):
    def test_simulator_groups_and_delete_guard(self):
        html = _read("tools/simulator_ui.html")
        self.assertIn('[["Custom", true], ["Pre-set", false]]', html)
        guard = _slice(html, "function canDeleteSelected", 400)
        self.assertNotIn('startsWith("data/rotations/")', guard)

    def test_builder_groups(self):
        self.assertIn('[["Custom", true], ["Pre-set", false]]', _read("tools/rotation_builder_ui.html"))


if __name__ == "__main__":
    unittest.main()
