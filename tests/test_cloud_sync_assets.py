"""Verification tests for Cloudflare Pages Functions, D1 SQL schema, and frontend cloud sync wiring."""

import json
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
            "functions/_lib/roles.js": ["resolveRoles", "DISCORD_AXIOM_ROLE_ID"],
            "functions/_lib/legality.js": ["isStatCombinationFeasible", "validateLeaderboardLegality"],
            "functions/_lib/leaderboard_rules.generated.js": ["LEADERBOARD_RULES"],
            "functions/_lib/session.js": ["createSessionToken", "verifySessionToken", "getSession"],
            "functions/api/auth/login.js": ["onRequestGet"],
            "functions/api/auth/callback.js": ["onRequestGet", "token/revoke", 'grantedScope !== "identify"'],
            "functions/api/auth/logout.js": ["onRequestPost"],
            "functions/api/auth/me.js": ["onRequestGet", "is_leaderboard_mod"],
            "functions/api/presets.js": ["onRequestGet", "onRequestPut", "onRequestPost", "onRequestDelete"],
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
            'urlStr.startsWith("/api/presets")',
            'urlStr.startsWith("/api/galactic_axiom/")',
            'urlStr.startsWith("/api/leaderboard/")',
            "initCloudAuthAndSync",
            "syncWithCloud",
            "scheduleSync",
            "mergeFiles",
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
            'id="tabPending"',
            "is_leaderboard_mod",
        ):
            self.assertIn(marker, html)
        sim_html = (SWTORSIM_ROOT / "tools" / "simulator_ui.html").read_text(encoding="utf-8")
        for marker in (
            'id="openLeaderboardMenuBtn"',
            'id="submitLeaderboardBtn"',
            "openLeaderboardSubmit",
            "getLeaderboardEligibility",
        ):
            self.assertIn(marker, sim_html)

    def test_security_headers_and_no_r2_binding(self):
        headers = (SWTORSIM_ROOT / "tools" / "web" / "_headers").read_text(encoding="utf-8")
        self.assertIn("X-Content-Type-Options: nosniff", headers)
        self.assertIn("X-Frame-Options: DENY", headers)
        self.assertIn("Referrer-Policy: strict-origin-when-cross-origin", headers)

        wrangler = (SWTORSIM_ROOT / "wrangler.toml.example").read_text(encoding="utf-8")
        self.assertNotIn("r2_buckets", wrangler)
        self.assertNotIn("AXIOM_BUCKET", wrangler)

        lb_entries = (SWTORSIM_ROOT / "functions" / "api" / "leaderboard" / "entries.js").read_text(encoding="utf-8")
        self.assertIn("can_delete:", lb_entries)

    def test_leaderboard_rules_and_exact_slot_feasibility(self):
        import json
        from tools.build_leaderboard_rules import build_leaderboard_rules

        rules = build_leaderboard_rules(env="live", max_item_rating=380, max_augment_rating=318)
        self.assertEqual(rules["max_item_rating"], 380)
        self.assertEqual(rules["max_augment_rating"], 318)
        self.assertEqual(rules["weapon_damage_caps"]["lightsaber"], {"min": 2634, "max": 3951})
        self.assertGreaterEqual(len(rules["legal_relics"]), 16)

        # The website checks entries against the committed file, so it has to match the game data and this generator.
        committed = (SWTORSIM_ROOT / "functions" / "_lib" / "leaderboard_rules.generated.js").read_text(encoding="utf-8")
        self.assertEqual(
            json.loads(committed.split("LEADERBOARD_RULES = ", 1)[1].rstrip().rstrip(";")),
            json.loads(json.dumps(rules)),
            "Run tools/build_leaderboard_rules.py",
        )

        # Named after the discipline, not after its file: Medicine is medic.json, Kinetic Combat is shadow/combat.json
        self.assertEqual(len(rules["disciplines"]), 48)
        self.assertEqual(rules["disciplines"]["medicine"]["spec_path"], "data/extractor/live/disciplines/operative/medic.json")
        self.assertEqual(rules["disciplines"]["combat"]["class_name"], "Sentinel")
        self.assertEqual(rules["disciplines"]["kinetic_combat"]["class_name"], "Shadow")
        self.assertIn("thrash", rules["disciplines"]["hatred"]["abilities"])
        self.assertNotIn("ambush", rules["disciplines"]["hatred"]["abilities"])

        b = rules["stat_budget"]

        def feasible(mst, pwr, tert):
            tol = b["tolerance"]
            base_m = b["gear_mastery"] + b["base_mastery"]
            base_p = b["gear_power"] + b["base_power"]
            base_t = b["gear_tertiary"]
            m_aug = b["augments"]["mastery"]
            t_aug = b["augments"]["tertiary"]
            c_val = b["crystal_stat"]
            for stim in b["stims"]:
                for k in range(b["augment_slots"] + 1):
                    kt = b["augment_slots"] - k
                    am = k * m_aug["mastery"] + kt * t_aug["mastery"]
                    ap = k * m_aug["power"] + kt * t_aug["power"]
                    at = k * m_aug["tertiary"] + kt * t_aug["tertiary"]
                    for ct in range(b["crystal_slots"] + 1):
                        for cm in range(b["crystal_slots"] - ct + 1):
                            cp = b["crystal_slots"] - ct - cm
                            if (
                                mst <= base_m + am + stim["mastery"] + cm * c_val + tol
                                and pwr <= base_p + ap + stim["power"] + cp * c_val + tol
                                and tert <= base_t + at + stim["tertiary"] + ct * c_val + tol
                            ):
                                return True
            return False

        # Real shipped L85 IR 380 + Aug 318 builds MUST pass
        for name in ("L85_14gcd_red.json", "L85_13gcd_yellow.json"):
            data = json.loads((SWTORSIM_ROOT / "data" / "builds" / name).read_text(encoding="utf-8"))
            tert = data["Critical Rating"] + data["Alacrity Rating"] + data["Accuracy Rating"]
            self.assertTrue(
                feasible(data["Mastery"], data["Power"], tert),
                f"Real shipped build {name} must pass IR 380 + Aug 318 feasibility",
            )

        # Mixed 7 Mastery augs + 7 Tertiary augs MUST pass
        self.assertTrue(feasible(23362 + 7 * 162, 18607, 11530 - 7 * 162))

        # Cheater wearing "28 augments" (max Mastery + max Tertiary simultaneously) MUST fail
        self.assertFalse(feasible(23362 + 14 * 162, 18607, 11530))

        # Cheater adding +200 extra Tertiary beyond max Proficient Stim MUST fail
        self.assertFalse(feasible(23098, 18498, 11903 + 200))

    def test_shipped_preset_list_is_up_to_date(self):
        """Changed a preset, rotation or build? Run tools/build_shipped_presets.py (the web build does it too)."""
        from src.swtorsim.run_config import TRAINING_DUMMY_DEBUFF_IDS
        from tools.build_shipped_presets import build_shipped_presets, build_standard_fights

        js = (SWTORSIM_ROOT / "functions" / "_lib" / "shipped_presets.generated.js").read_text(encoding="utf-8")
        presets, builds = build_shipped_presets()
        self.assertIn(f"SHIPPED_PRESETS = {json.dumps(presets, indent=2)};", js)
        self.assertIn(f"SHIPPED_BUILDS = {json.dumps(builds, indent=2)};", js)
        self.assertIn(f"STANDARD_FIGHTS = {json.dumps(build_standard_fights(), indent=2)};", js)
        page = (SWTORSIM_ROOT / "tools" / "presets_ui.html").read_text(encoding="utf-8")
        self.assertIn(f"DUMMY_DEBUFFS = {len(TRAINING_DUMMY_DEBUFF_IDS)};", page)

    def test_gitignore_protects_dev_vars(self):
        gitignore = (SWTORSIM_ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn(".dev.vars", gitignore)
        self.assertIn(".wrangler/", gitignore)

    def test_privacy_page_matches_the_code(self):
        """The page states these facts to users: change the page (and its date) together with the code."""
        read = lambda path: (SWTORSIM_ROOT / path).read_text(encoding="utf-8")
        page = read("tools/privacy.html")
        self.assertEqual(page, read("dist/privacy.html"))
        session = read("functions/_lib/session.js")
        self.assertIn("SESSION_TTL_SECONDS = 60 * 60 * 24 * 14;", session)
        self.assertIn("up to 14 days", page)
        self.assertIn("OAUTH_STATE_TTL_SECONDS = 60 * 10;", session)
        self.assertIn("up to 10 minutes", page)
        for cookie in ("swtor_session", "swtor_oauth_state"):
            self.assertIn(f'"{cookie}"', session)
            self.assertIn(cookie, page)
        self.assertIn('searchParams.set("scope", "identify")', read("functions/api/auth/login.js"))
        self.assertIn("now - 30 * 24 * 60 * 60 * 1000", read("functions/api/galactic_axiom/entries.js"))
        self.assertIn("restored for 30 days", page)
        self.assertIn("VERSIONS_KEPT = 30;", read("functions/api/presets.js"))
        self.assertIn("last 30 versions", page)
        client = read("tools/web/pyodide_client.js")
        for button in ("Delete Cloud Saves", "Delete All My Data", "Sign Out & Remove My Files"):
            self.assertIn(f'makeMenuBtn("{button}"', client)
            self.assertIn(button.replace("&", "&amp;"), page)

    def test_every_page_with_a_sign_in_links_the_privacy_page(self):
        for name in ("pyodide_client.js", "dps_leaderboard.html", "galactic_axiom.html"):
            text = (SWTORSIM_ROOT / "dist" / name).read_text(encoding="utf-8")
            self.assertIn("Sign in with Discord", text)
            self.assertIn("privacy.html", text, name)


if __name__ == "__main__":
    unittest.main()
