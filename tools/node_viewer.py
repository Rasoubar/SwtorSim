r"""Game node viewer: browse what each class loads, and any other node, from your own game files.

Usage:
    .\tools\pyclean.exe tools\node_viewer.py
    .\tools\pyclean.exe tools\node_viewer.py --refresh           (after a game patch)
    .\tools\pyclean.exe tools\node_viewer.py --pts --assets "D:\Games\SWTOR PTS\Assets"

The first start reads the game files into data/extractor/viewer/, later starts reuse that.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "src"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
os.chdir(ROOT)

from extractor.config import DATA_DIR
from extractor.viewer_attacks import build_list, list_path, read_list, stamp, start_building
from extractor.viewer_data import ViewerData, build_database
from extractor.viewer_server import serve
from run_extractor import LAUNCHER_LIVE_ASSETS, LAUNCHER_PTS_ASSETS, STEAM_LIVE_ASSETS, STEAM_PTS_ASSETS


def main() -> int:
    parser = argparse.ArgumentParser(description="SwtorSim game node viewer.")
    parser.add_argument("--refresh", action="store_true", help="Read the game files again (after a patch)")
    parser.add_argument("--pts", action="store_true", help="Browse the PTS client")
    parser.add_argument("--assets", type=Path, default=None, help="Game Assets folder (default: Steam, then launcher)")
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--no-browser", action="store_true", help="Do not open the browser")
    parser.add_argument("--attack-list", action="store_true", help=argparse.SUPPRESS)  # the background run for the boss search
    args = parser.parse_args()

    env = "pts" if args.pts else "live"
    db_path = DATA_DIR / "viewer" / f"{env}.db"
    if args.refresh or not db_path.exists():
        defaults = (STEAM_PTS_ASSETS, LAUNCHER_PTS_ASSETS) if args.pts else (STEAM_LIVE_ASSETS, LAUNCHER_LIVE_ASSETS)
        assets = args.assets or next((path for path in defaults if path.is_dir()), defaults[0])
        try:
            build_database(assets, db_path, pts=args.pts)
        except PermissionError:
            print("[FAIL] The database is in use. Close the running node viewer, then try again.")
            return 1
        except (OSError, RuntimeError) as exc:
            print(f"[FAIL] {exc}")
            return 1
    data = ViewerData(db_path)
    names, wanted = list_path(db_path), stamp(data.meta["built"])
    if args.attack_list:
        build_list(data, names)
        for key in [fight["key"] for raid in data.bosses() for fight in raid["fights"]]:
            data.plan(key)  # saved next to the list, so that opening a fight plan does not take seconds
        return 0
    if data.game_changed():
        print("[WARN] The game was updated since this data was read. Restart with --refresh to update it.")
    reading = start_building([sys.executable, str(Path(__file__).resolve()), "--attack-list", *(["--pts"] if args.pts else [])], names, wanted)
    try:
        serve(data, [DATA_DIR / env / "icons", DATA_DIR / "live" / "icons"], port=args.port, open_browser=not args.no_browser,
              attacks=lambda: read_list(names, wanted))
    finally:
        if reading:
            reading.terminate()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
