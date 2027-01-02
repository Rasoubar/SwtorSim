"""SwtorSim Web Release Builder.

Packages SwtorSim into a fully standalone client-side web application in dist/
powered by Pyodide (Python WebAssembly).

Usage:
    python tools/build_web_release.py
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
from pathlib import Path

SWTORSIM_ROOT = Path(__file__).resolve().parents[1]
DIST_DIR = SWTORSIM_ROOT / "dist"
DEFAULT_DIST_DIR = DIST_DIR  # build_web_release() can build somewhere else (its own DIST_DIR); this is the default
WEB_TOOLS_DIR = SWTORSIM_ROOT / "tools" / "web"
SIM_UI_PATH = SWTORSIM_ROOT / "tools" / "simulator_ui.html"
ROT_UI_PATH = SWTORSIM_ROOT / "tools" / "rotation_builder_ui.html"
TIMELINE_UI_PATH = SWTORSIM_ROOT / "tools" / "rotation_timeline_ui.html"
MAP_UI_PATH = SWTORSIM_ROOT / "tools" / "rotation_map_ui.html"
RULE_FORM_JS_PATH = SWTORSIM_ROOT / "tools" / "rotation_rule_form.js"
SHARE_IMAGE_JS_PATH = SWTORSIM_ROOT / "tools" / "share_image.js"
TUTORIAL_JS_PATH = SWTORSIM_ROOT / "tools" / "tutorial_showcase.js"
CREDITS_JS_PATH = SWTORSIM_ROOT / "tools" / "credits_modal.js"
SAVE_FILE_JS_PATH = SWTORSIM_ROOT / "tools" / "save_file.js"
PRESETS_PAGE_PATH = SWTORSIM_ROOT / "tools" / "presets_ui.html"
PRIVACY_PAGE_PATH = SWTORSIM_ROOT / "tools" / "privacy.html"
CREDITS_MD_PATH = SWTORSIM_ROOT / "CREDITS.md"
DEBUGGER_UI_PATH = SWTORSIM_ROOT / "tools" / "debugger_ui.html"
CHART_UI_PATH = SWTORSIM_ROOT / "tools" / "rotation_chart_ui.html"
CHART_PRESETS_DIR = SWTORSIM_ROOT / "data" / "chart_presets"
GALACTIC_AXIOM_UI_PATH = SWTORSIM_ROOT / "tools" / "galactic_axiom_ui.html"
GALACTIC_AXIOM_DIR = SWTORSIM_ROOT / "data" / "galactic_axiom"
LEADERBOARD_UI_PATH = SWTORSIM_ROOT / "tools" / "dps_leaderboard_ui.html"
MAINTENANCE_UI_PATH = SWTORSIM_ROOT / "tools" / "maintenance_ui.html"
NODE_VIEWER_UI_PATH = SWTORSIM_ROOT / "tools" / "node_viewer_ui.html"
NODE_VIEWER_DB_PATH = SWTORSIM_ROOT / "data" / "extractor" / "viewer" / "live.db"
MAINTENANCE_ENTRYPOINTS = (
    "index.html",
    "rotation_builder.html",
    "rotation_chart.html",
    "galactic_axiom.html",
    "dps_leaderboard.html",
    "presets.html",
    "timeline.html",
    "map.html",
    "debugger.html",
    "node_viewer.html",
)

# Import bundle builder
sys.path.insert(0, str(SWTORSIM_ROOT))
from src.swtorsim.settings import get_game_patch, stamp_game_patch
from tools.build_chart_catalog import write_chart_data
from tools.build_leaderboard_rules import write_leaderboard_rules
from tools.build_shipped_presets import write_shipped_presets
from tools.measure_presets import measure_presets
from tools.bundle_pyodide_assets import build_asset_bundle


def inject_pyodide_client(
    html_content: str,
    version: int | None = None,
    include_pts: bool | None = None,
) -> str:
    """Injects the pyodide_client.js script tag (and optional SWTORSIM_HAS_PTS flag) before </head>."""
    v_str = f"?v={version}" if version else ""
    flag_tag = ""
    if include_pts is not None:
        flag_tag = f'  <script>window.SWTORSIM_HAS_PTS = {"true" if include_pts else "false"};</script>\n'
    tag = f'{flag_tag}  <script src="pyodide_client.js{v_str}"></script>\n</head>'
    if '</head>' in html_content:
        return html_content.replace('</head>', tag, 1)
    return html_content + f'\n{flag_tag}<script src="pyodide_client.js{v_str}"></script>'


def check_debug_engine_is_current() -> bool:
    """False when the generated debugger copies of the engine are stale (they ship in the asset bundle)."""
    sys.path.insert(0, str(SWTORSIM_ROOT / "tools"))
    try:
        import gen_debug_engine

        return gen_debug_engine.is_up_to_date()
    except Exception as exc:  # an engine change that moved a patch anchor surfaces here
        print(f"[FAIL] The debugger's generated engine copy cannot be checked: {exc}")
        return False


def write_debugger_page(
    dist_dir: Path,
    version: int | None = None,
    include_pts: bool | None = None,
    patch: str | None = None,
) -> bool:
    """Writes the debugger page as ``debugger.html`` with the Pyodide client injected; False if the source is missing."""
    if not DEBUGGER_UI_PATH.is_file():
        print(f"[FAIL] debugger_ui.html not found at {DEBUGGER_UI_PATH}")
        return False
    html = stamp_game_patch(DEBUGGER_UI_PATH.read_text(encoding="utf-8"), patch=patch)
    (dist_dir / "debugger.html").write_text(
        inject_pyodide_client(html, version=version, include_pts=include_pts),
        encoding="utf-8",
    )
    return True


def write_node_viewer(dist_dir: Path, db_path: Path = NODE_VIEWER_DB_PATH) -> bool:
    """Writes ``node_viewer.html`` and its files (``node_viewer/``, see src/extractor/viewer_export.py); False if there are none.

    The files come from this computer's viewer database. Without one, those of the last release are kept.
    """
    if str(SWTORSIM_ROOT / "src") not in sys.path:
        sys.path.insert(0, str(SWTORSIM_ROOT / "src"))
    from extractor.viewer_export import current_files, read_stamp

    target = dist_dir / "node_viewer"
    files = current_files(db_path, say=print)
    if files is None:
        print("[WARN] No node viewer database here (run tools/node_viewer.py once): its files are kept from the last release.")
        files = next((folder for folder in (target, DEFAULT_DIST_DIR / "node_viewer") if read_stamp(folder)), None)
        if files is None:
            print("[FAIL] There is no last release of the node viewer either: the page is left out.")
            return False
    if files != target:
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(files, target)
    settings = f'<script>window.NODE_VIEWER_FILES = "node_viewer/"; window.NODE_VIEWER_VERSION = "{read_stamp(target)}";</script>\n</head>'
    html = NODE_VIEWER_UI_PATH.read_text(encoding="utf-8")
    (dist_dir / "node_viewer.html").write_text(html.replace("</head>", settings, 1), encoding="utf-8")
    return True


def build_web_release(
    dist_dir: Path | None = None,
    include_pts: bool = False,
    patch: str | None = None,
) -> None:
    """Builds the static web app into ``dist_dir`` (default: dist/). Pass ``include_pts=True`` to also bundle PTS."""
    DIST_DIR = Path(dist_dir) if dist_dir else DEFAULT_DIST_DIR  # shadows the module default for this build
    build_version = int(time.time())
    active_patch = (patch or get_game_patch("live")).strip()
    mode_label = "Live + PTS" if include_pts else "Live only"
    print(f"[INFO] Starting SwtorSim Web Release Build (v{build_version}, {mode_label}, Patch {active_patch})...")
    if not check_debug_engine_is_current():
        print("[FAIL] The generated debug engine is stale: run tools/gen_debug_engine.py, then build again.")
        raise SystemExit(1)
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Build runtime assets archive
    print("\n--- Step 1: Packaging Runtime Assets Archive ---")
    assets_zip = DIST_DIR / "swtorsim_assets.zip"
    build_asset_bundle(assets_zip, include_pts=include_pts)

    # 2. Copy Web Worker and Client Bridge scripts
    print("\n--- Step 2: Copying Web Worker & API Bridge ---")
    worker_src = WEB_TOOLS_DIR / "sim_worker.js"
    client_src = WEB_TOOLS_DIR / "pyodide_client.js"

    shutil.copy2(worker_src, DIST_DIR / "sim_worker.js")
    # Inject cache-busting asset URL into pyodide_client.js
    client_content = client_src.read_text(encoding="utf-8")
    client_content = client_content.replace('"swtorsim_assets.zip"', f'"swtorsim_assets.zip?v={build_version}"')
    (DIST_DIR / "pyodide_client.js").write_text(client_content, encoding="utf-8")
    headers_src = WEB_TOOLS_DIR / "_headers"
    if headers_src.is_file():
        shutil.copy2(headers_src, DIST_DIR / "_headers")
        print(f"[OK] Copied {headers_src.name} -> dist/ (Cloudflare Pages headers)")
    print(f"[OK] Copied {worker_src.name} -> dist/")
    print(f"[OK] Copied {client_src.name} -> dist/")

    # Copy icons to dist/icons (all lowercase so case-sensitive web hosts match both exact and .toLowerCase() requests)
    icon_dirs = [
        WEB_TOOLS_DIR / "icons",
        SWTORSIM_ROOT / "data" / "extractor" / "live" / "icons",
    ]
    if include_pts:
        icon_dirs.append(SWTORSIM_ROOT / "data" / "extractor" / "pts" / "icons")
    dist_icons = DIST_DIR / "icons"
    if dist_icons.exists():
        shutil.rmtree(dist_icons)
    dist_icons.mkdir(parents=True, exist_ok=True)
    copied_icons: set[str] = set()
    for icons_src in icon_dirs:
        if not icons_src.is_dir():
            continue
        for icon_file in icons_src.glob("*.png"):
            lower_name = icon_file.name.lower()
            if lower_name in copied_icons:
                continue
            shutil.copy2(icon_file, dist_icons / lower_name)
            copied_icons.add(lower_name)
    print(f"[OK] Copied {len(copied_icons)} icons -> dist/icons/")

    # 3. Process & copy simulator UI as index.html
    print("\n--- Step 3: Preparing HTML Entrypoints ---")
    if SIM_UI_PATH.is_file():
        sim_html = stamp_game_patch(SIM_UI_PATH.read_text(encoding="utf-8"), patch=active_patch)
        injected_sim = inject_pyodide_client(sim_html, version=build_version, include_pts=include_pts)
        (DIST_DIR / "index.html").write_text(injected_sim, encoding="utf-8")
        print("[OK] Generated dist/index.html (Combat Simulator Dashboard)")
    else:
        print(f"[FAIL] simulator_ui.html not found at {SIM_UI_PATH}")

    # 4. Process & copy rotation builder UI
    if ROT_UI_PATH.is_file():
        rot_html = stamp_game_patch(ROT_UI_PATH.read_text(encoding="utf-8"), patch=active_patch)
        injected_rot = inject_pyodide_client(rot_html, version=build_version, include_pts=include_pts)
        (DIST_DIR / "rotation_builder.html").write_text(injected_rot, encoding="utf-8")
        print("[OK] Generated dist/rotation_builder.html (Rotation Builder)")

    # 5. Copy the Cast Timeline pop-out (static page; talks to the builder over BroadcastChannel)
    if TIMELINE_UI_PATH.is_file():
        shutil.copy2(TIMELINE_UI_PATH, DIST_DIR / "timeline.html")
        print("[OK] Copied dist/timeline.html (Cast Timeline window)")
    else:
        print(f"[FAIL] rotation_timeline_ui.html not found at {TIMELINE_UI_PATH}")

    # 6. Copy the Rotation Map pop-out (static page; talks to the builder over BroadcastChannel)
    if MAP_UI_PATH.is_file():
        shutil.copy2(MAP_UI_PATH, DIST_DIR / "map.html")
        print("[OK] Copied dist/map.html (Rotation Map window)")
    else:
        print(f"[FAIL] rotation_map_ui.html not found at {MAP_UI_PATH}")

    # 7. Copy the rule form script loaded by rotation_builder.html and map.html
    if RULE_FORM_JS_PATH.is_file():
        shutil.copy2(RULE_FORM_JS_PATH, DIST_DIR / "rule_form.js")
        print("[OK] Copied dist/rule_form.js (rule form shared by the builder and the map)")
    else:
        print(f"[FAIL] rotation_rule_form.js not found at {RULE_FORM_JS_PATH}")

    # 7b. Copy the Share Image script loaded by index.html (simulator) and rotation_builder.html
    if SHARE_IMAGE_JS_PATH.is_file():
        shutil.copy2(SHARE_IMAGE_JS_PATH, DIST_DIR / "share_image.js")
        print("[OK] Copied dist/share_image.js (share image shared by the simulator and the builder)")
    else:
        print(f"[FAIL] share_image.js not found at {SHARE_IMAGE_JS_PATH}")

    # 8. Copy the in-page tutorial showcase script
    if TUTORIAL_JS_PATH.is_file():
        shutil.copy2(TUTORIAL_JS_PATH, DIST_DIR / "tutorial_showcase.js")
        print("[OK] Copied dist/tutorial_showcase.js (in-page tutorial showcase)")
    else:
        print(f"[FAIL] tutorial_showcase.js not found at {TUTORIAL_JS_PATH}")

    # 9. Copy the About & Credits modal script & CREDITS.md
    if CREDITS_JS_PATH.is_file():
        shutil.copy2(CREDITS_JS_PATH, DIST_DIR / "credits_modal.js")
        print("[OK] Copied dist/credits_modal.js (About & Credits modal)")
    else:
        print(f"[FAIL] credits_modal.js not found at {CREDITS_JS_PATH}")

    shutil.copy2(SAVE_FILE_JS_PATH, DIST_DIR / "save_file.js")
    print("[OK] Copied dist/save_file.js (asks before an import replaces a file)")

    shutil.copy2(PRESETS_PAGE_PATH, DIST_DIR / "presets.html")
    print("[OK] Copied dist/presets.html (presets for everyone)")

    shutil.copy2(PRIVACY_PAGE_PATH, DIST_DIR / "privacy.html")
    print("[OK] Copied dist/privacy.html (privacy page)")

    if CREDITS_MD_PATH.is_file():
        shutil.copy2(CREDITS_MD_PATH, DIST_DIR / "CREDITS.md")
        print("[OK] Copied dist/CREDITS.md (single source of truth for credits)")
    else:
        print(f"[FAIL] CREDITS.md not found at {CREDITS_MD_PATH}")

    # 10. The debugger page (traces, hit math, proc and damage checks); engine files ship in the asset bundle
    if write_debugger_page(DIST_DIR, build_version, include_pts=include_pts, patch=active_patch):
        print("[OK] Generated dist/debugger.html (Debugger)")

    # 10b. The game node viewer (static page; reads prepared files, no Pyodide needed)
    if write_node_viewer(DIST_DIR):
        print("[OK] Generated dist/node_viewer.html and dist/node_viewer/ (Node Viewer)")

    # 11. Rotation Chart Builder (100% static page; no Pyodide needed)
    if CHART_UI_PATH.is_file():
        shutil.copy2(CHART_UI_PATH, DIST_DIR / "rotation_chart.html")
        print("[OK] Copied dist/rotation_chart.html (Rotation Chart Builder)")
    else:
        print(f"[FAIL] rotation_chart_ui.html not found at {CHART_UI_PATH}")

    if CHART_PRESETS_DIR.is_dir():
        dist_presets = DIST_DIR / "chart_presets"
        if dist_presets.exists():
            shutil.rmtree(dist_presets)
        shutil.copytree(CHART_PRESETS_DIR, dist_presets)
        print(f"[OK] Copied dist/chart_presets/ ({len(list(dist_presets.glob('*.json')))} files)")

    chart_cat, chart_map = write_chart_data(
        DIST_DIR,
        env="live",
        swtorsim_root=SWTORSIM_ROOT,
        available_icons=copied_icons,
    )
    print(
        f"[OK] Generated dist/chart_catalog.json ({len(chart_cat['disciplines'])} disciplines, "
        f"{len(chart_cat['all_tacticals'])} tacticals, {len(chart_cat['all_implants'])} implants) "
        f"& dist/chart_ability_map.json ({len(chart_map['ability_map'])} mirrors)"
    )

    # 12. Galactic Axiom Rotation Showcase (100% static page; no Pyodide needed)
    if GALACTIC_AXIOM_UI_PATH.is_file():
        shutil.copy2(GALACTIC_AXIOM_UI_PATH, DIST_DIR / "galactic_axiom.html")
        print("[OK] Copied dist/galactic_axiom.html (Galactic Axiom Rotation Showcase)")
    else:
        print(f"[FAIL] galactic_axiom_ui.html not found at {GALACTIC_AXIOM_UI_PATH}")

    if GALACTIC_AXIOM_DIR.is_dir():
        dist_ga = DIST_DIR / "galactic_axiom"
        if dist_ga.exists():
            shutil.rmtree(dist_ga)
        shutil.copytree(GALACTIC_AXIOM_DIR, dist_ga)
        ga_files = sum(1 for p in dist_ga.rglob("*") if p.is_file())
        print(f"[OK] Copied dist/galactic_axiom/ ({ga_files} files)")

    # 13. DPS Leaderboard (100% static page; talks to /api/leaderboard/*)
    if LEADERBOARD_UI_PATH.is_file():
        shutil.copy2(LEADERBOARD_UI_PATH, DIST_DIR / "dps_leaderboard.html")
        print("[OK] Copied dist/dps_leaderboard.html (DPS Leaderboard)")
    else:
        print(f"[FAIL] dps_leaderboard_ui.html not found at {LEADERBOARD_UI_PATH}")

    print(f"[OK] Listed {write_shipped_presets()} presets in functions/_lib/shipped_presets.generated.js")
    measure_presets()

    lb_rules = write_leaderboard_rules(env="live", patch=active_patch, dist_dir=DIST_DIR)
    print(
        f"[OK] Generated leaderboard rules (IR {lb_rules['max_item_rating']} + Aug {lb_rules['max_augment_rating']}): "
        f"dist/leaderboard_rules.json & functions/_lib/leaderboard_rules.generated.js"
    )

    print("\n" + "=" * 65)
    print("  [OK] WEB RELEASE BUILD COMPLETE!")
    print("=" * 65)
    print(f"Distribution output directory: {DIST_DIR}")
    print("\nTo test locally in your browser:")
    print("    python -m http.server 8080 -d dist")
    print("    Open: http://localhost:8080")
    print("\nTo deploy:")
    print("    Publish the contents of dist/ directly to GitHub Pages,")
    print("    Cloudflare Pages, Vercel, Netlify, or any static host.")
    print("=" * 65 + "\n")


def build_maintenance_release(dist_dir: Path | None = None) -> None:
    """Publishes the standalone hard-maintenance page to every HTML entrypoint in ``dist_dir``."""
    target_dir = Path(dist_dir) if dist_dir else DEFAULT_DIST_DIR
    if not MAINTENANCE_UI_PATH.is_file():
        print(f"[FAIL] maintenance_ui.html not found at {MAINTENANCE_UI_PATH}")
        raise SystemExit(1)
    target_dir.mkdir(parents=True, exist_ok=True)
    html = MAINTENANCE_UI_PATH.read_text(encoding="utf-8")
    for name in MAINTENANCE_ENTRYPOINTS:
        (target_dir / name).write_text(html, encoding="utf-8")
    headers_src = WEB_TOOLS_DIR / "_headers"
    if headers_src.is_file():
        shutil.copy2(headers_src, target_dir / "_headers")
    print(f"[OK] Published 8.0 maintenance page to {target_dir} ({', '.join(MAINTENANCE_ENTRYPOINTS)})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build SwtorSim static web release into dist/.")
    parser.add_argument(
        "--maintenance",
        action="store_true",
        help="Publish the hard maintenance page to all HTML entrypoints instead of the full simulator.",
    )
    parser.add_argument(
        "--pts",
        action="store_true",
        help="Include PTS data, icons, and the Live/PTS switcher in the web build (default: live-only).",
    )
    parser.add_argument(
        "--patch",
        type=str,
        default=None,
        help="Optional game patch label override (defaults to data/extractor/live/patch.json or 8.0).",
    )
    parser.add_argument(
        "--dist-dir",
        type=Path,
        default=None,
        help="Optional output directory (defaults to dist/).",
    )
    args = parser.parse_args()
    if args.dist_dir:
        args.dist_dir = args.dist_dir.resolve()
    os.chdir(SWTORSIM_ROOT)  # the data folders (data/extractor/...) are relative to it, whatever folder this was started from
    if args.maintenance:
        build_maintenance_release(dist_dir=args.dist_dir)
    else:
        build_web_release(dist_dir=args.dist_dir, include_pts=args.pts, patch=args.patch)
