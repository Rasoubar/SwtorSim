"""Verification tests for Cloudflare Pages Functions, D1 SQL schema, and frontend cloud sync wiring."""

import pathlib
import sqlite3
import unittest

SWTORSIM_ROOT = pathlib.Path(__file__).resolve().parents[1]


class CloudSyncAssetsTests(unittest.TestCase):
    def test_d1_schema_executes_cleanly_in_sqlite(self):
        schema_path = SWTORSIM_ROOT / "cloudflare" / "schema.sql"
        self.assertTrue(schema_path.is_file(), "cloudflare/schema.sql must exist")
        sql = schema_path.read_text(encoding="utf-8")

        conn = sqlite3.connect(":memory:")
        try:
            conn.executescript(sql)
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            self.assertIn("user_files", tables)
            self.assertIn("axiom_images", tables)
            self.assertIn("axiom_entries", tables)
            self.assertIn("dps_leaderboard", tables)

            # Verify D1 BLOB image round-trip
            png_stub = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x00"
            conn.execute(
                "INSERT INTO axiom_images (image_key, data, content_type, byte_size, created_at) VALUES (?, ?, ?, ?, ?)",
                ("test.png", png_stub, "image/png", len(png_stub), 1000),
            )
            img_row = conn.execute(
                "SELECT data, content_type FROM axiom_images WHERE image_key = ?",
                ("test.png",),
            ).fetchone()
            self.assertEqual(img_row, (png_stub, "image/png"))

            # Verify upsert works identically to functions/api/cloud/files.js
            conn.execute(
                """INSERT INTO user_files (user_id, files_json, byte_size, updated_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET
                     files_json = excluded.files_json,
                     byte_size = excluded.byte_size,
                     updated_at = excluded.updated_at""",
                ("123456789012345678", "{}", 2, 1000),
            )
            conn.execute(
                """INSERT INTO user_files (user_id, files_json, byte_size, updated_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET
                     files_json = excluded.files_json,
                     byte_size = excluded.byte_size,
                     updated_at = excluded.updated_at""",
                ("123456789012345678", '{"a":"1"}', 9, 2000),
            )
            row = conn.execute(
                "SELECT files_json, byte_size, updated_at FROM user_files WHERE user_id = ?",
                ("123456789012345678",),
            ).fetchone()
            self.assertEqual(row, ('{"a":"1"}', 9, 2000))
        finally:
            conn.close()

    def test_pages_functions_files_and_exports_exist(self):
        expected_handlers = {
            "functions/_lib/security.js": ["verifyOrigin", "validateCustomFilesMap", "detectImageFormat"],
            "functions/_lib/roles.js": ["isAxiomUploader", "isLeaderboardMod"],
            "functions/_lib/session.js": ["createSessionToken", "verifySessionToken", "getSession"],
            "functions/api/auth/login.js": ["onRequestGet"],
            "functions/api/auth/callback.js": ["onRequestGet", "token/revoke", 'grantedScope !== "identify"'],
            "functions/api/auth/logout.js": ["onRequestPost"],
            "functions/api/auth/me.js": ["onRequestGet", "is_leaderboard_mod"],
            "functions/api/cloud/files.js": ["onRequestGet", "onRequestPut", "onRequestDelete"],
            "functions/api/galactic_axiom/entries.js": ["onRequestGet", "onRequestPost"],
            "functions/api/galactic_axiom/entries/[id].js": ["onRequestPatch", "onRequestDelete"],
            "functions/api/galactic_axiom/image/[key].js": ["onRequestGet"],
            "functions/api/leaderboard/entries.js": ["onRequestGet", "onRequestPost"],
            "functions/api/leaderboard/entries/[id].js": ["onRequestGet", "onRequestPatch", "onRequestDelete"],
        }
        for rel_path, symbols in expected_handlers.items():
            full = SWTORSIM_ROOT / rel_path
            self.assertTrue(full.is_file(), f"Missing Pages Function file: {rel_path}")
            text = full.read_text(encoding="utf-8")
            for sym in symbols:
                self.assertIn(sym, text, f"Expected symbol {sym} in {rel_path}")

    def test_pyodide_client_cloud_sync_markers(self):
        js = (SWTORSIM_ROOT / "tools" / "web" / "pyodide_client.js").read_text(encoding="utf-8")
        for marker in (
            'urlStr.startsWith("/api/auth/")',
            'urlStr.startsWith("/api/cloud/")',
            'urlStr.startsWith("/api/galactic_axiom/")',
            'urlStr.startsWith("/api/leaderboard/")',
            "initCloudAuthAndSync",
            "pullFromCloud",
            "pushToCloud",
            "scheduleCloudPush",
            "mergeLocalAndCloudFiles",
        ):
            self.assertIn(marker, js)

    def test_galactic_axiom_ui_contributor_markers(self):
        html = (SWTORSIM_ROOT / "tools" / "galactic_axiom_ui.html").read_text(encoding="utf-8")
        for marker in (
            "/api/galactic_axiom/entries",
            'if (raw.startsWith("/api/")) return raw;',
            'id="uploadModalBackdrop"',
            'id="openUploadBtn"',
            'id="editEntryBtn"',
            'id="deleteEntryBtn"',
            "maybeCompressToWebP",
            "initAxiomAuth",
        ):
            self.assertIn(marker, html)

    def test_dps_leaderboard_ui_markers(self):
        html = (SWTORSIM_ROOT / "tools" / "dps_leaderboard_ui.html").read_text(encoding="utf-8")
        for marker in (
            "/api/leaderboard/entries",
            "loadAndVerifyInSim",
            "Load & Verify in Sim",
            'id="submitModal"',
            'id="tabPending"',
            "is_leaderboard_mod",
        ):
            self.assertIn(marker, html)

    def test_security_headers_and_no_r2_binding(self):
        headers = (SWTORSIM_ROOT / "tools" / "web" / "_headers").read_text(encoding="utf-8")
        self.assertIn("X-Content-Type-Options: nosniff", headers)
        self.assertIn("X-Frame-Options: DENY", headers)
        self.assertIn("Referrer-Policy: strict-origin-when-cross-origin", headers)

        wrangler = (SWTORSIM_ROOT / "wrangler.toml").read_text(encoding="utf-8")
        self.assertNotIn("r2_buckets", wrangler)
        self.assertNotIn("AXIOM_BUCKET", wrangler)

        lb_entries = (SWTORSIM_ROOT / "functions" / "api" / "leaderboard" / "entries.js").read_text(encoding="utf-8")
        self.assertIn("can_delete:", lb_entries)

    def test_gitignore_protects_dev_vars(self):
        gitignore = (SWTORSIM_ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn(".dev.vars", gitignore)
        self.assertIn(".wrangler/", gitignore)


if __name__ == "__main__":
    unittest.main()
