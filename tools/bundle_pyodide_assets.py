"""Bundle SwtorSim runtime assets into a compact zip archive for Pyodide WebAssembly release.

Excludes large extraction artifacts (raw extracted GOM JSONs, hashes.bin, fnv1a64.js)
and packages only what the simulation engine and web UI need at runtime.
"""

from __future__ import annotations

import os
import subprocess
import sys
import zipfile
from pathlib import Path

SWTORSIM_ROOT = Path(__file__).resolve().parents[1]
DIST_DIR = SWTORSIM_ROOT / "dist"
OUTPUT_ZIP = DIST_DIR / "swtorsim_assets.zip"

EXCLUDE_PATTERNS = {
    "__pycache__",
    ".pytest_cache",
    ".idea",
    ".venv",
    ".git",
    "custom",  # Never bundle user custom rotations, builds, choices, or run configs
    "extracted",  # data/extractor/extracted (~400MB)
    "hashes.bin",  # GOM string table cache (137MB)
    "fnv1a64.js",
    "gom.js",
}

INCLUDE_DIRS = [
    ("src/swtorsim", "src/swtorsim"),
    ("data/builds", "data/builds"),
    ("data/rotations", "data/rotations"),
    ("data/run_config", "data/run_config"),
    ("data/extractor/live/parsed", "data/extractor/live/parsed"),
    ("data/extractor/live/disciplines", "data/extractor/live/disciplines"),
]

PTS_INCLUDE_DIRS = [
    ("data/extractor/pts/parsed", "data/extractor/pts/parsed"),
    ("data/extractor/pts/disciplines", "data/extractor/pts/disciplines"),
]

# Source folders whose git-ignored files are local-only work (listed in .git/info/exclude) and never shipped.
# Not applied to data/extractor/*: that folder is git-ignored as a whole but must be bundled.
SKIP_GIT_IGNORED_DIRS = {"src/swtorsim"}

INCLUDE_FILES = [
    ("data/modifier_id_mapping.csv", "data/modifier_id_mapping.csv"),
    ("data/mirrors_live.json", "data/mirrors_live.json"),
    ("data/mirror_overrides.json", "data/mirror_overrides.json"),
    ("data/extractor/live/combat_curves.json", "data/extractor/live/combat_curves.json"),
    ("data/extractor/live/adrenals.json", "data/extractor/live/adrenals.json"),
    ("data/extractor/live/gear_abilities_talents.json", "data/extractor/live/gear_abilities_talents.json"),
    ("data/extractor/live/relics.json", "data/extractor/live/relics.json"),
    ("data/extractor/live/weapon_damage.json", "data/extractor/live/weapon_damage.json"),
    ("data/extractor/live/patch.json", "data/extractor/live/patch.json"),
]

PTS_INCLUDE_FILES = [
    ("data/mirrors_pts.json", "data/mirrors_pts.json"),
    ("data/extractor/pts/combat_curves.json", "data/extractor/pts/combat_curves.json"),
    ("data/extractor/pts/adrenals.json", "data/extractor/pts/adrenals.json"),
    ("data/extractor/pts/gear_abilities_talents.json", "data/extractor/pts/gear_abilities_talents.json"),
    ("data/extractor/pts/relics.json", "data/extractor/pts/relics.json"),
    ("data/extractor/pts/weapon_damage.json", "data/extractor/pts/weapon_damage.json"),
    ("data/extractor/pts/patch.json", "data/extractor/pts/patch.json"),
]


def should_exclude(path: Path) -> bool:
    for part in path.parts:
        if part in EXCLUDE_PATTERNS:
            return True
        if part.endswith(".pyc") or part.endswith(".pyo"):
            return True
    return False


def git_ignored_files(paths: list[Path]) -> set[Path]:
    """The given files git ignores (.gitignore or .git/info/exclude). Empty if git is not available."""
    if not paths:
        return set()
    rel = [p.relative_to(SWTORSIM_ROOT).as_posix() for p in paths]
    try:
        result = subprocess.run(
            # NUL-separated (-z): text mode would turn "\n" into "\r\n" on Windows and no path would match.
            ["git", "check-ignore", "--stdin", "-z"],
            cwd=SWTORSIM_ROOT,
            input="\0".join(rel) + "\0",
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        print("[WARN] git not found: git-ignored source files are not filtered out of the bundle.")
        return set()
    if result.returncode not in (0, 1):  # 1 = nothing ignored
        print(f"[WARN] git check-ignore failed ({result.stderr.strip()}): source files are not filtered.")
        return set()
    return {SWTORSIM_ROOT / name for name in result.stdout.split("\0") if name}


def build_asset_bundle(output_path: Path = OUTPUT_ZIP, include_pts: bool = True) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    total_files = 0
    raw_bytes = 0
    dirs_to_bundle = list(INCLUDE_DIRS) + (list(PTS_INCLUDE_DIRS) if include_pts else [])
    files_to_bundle = list(INCLUDE_FILES) + (list(PTS_INCLUDE_FILES) if include_pts else [])

    print(f"[INFO] Building Pyodide asset bundle: {output_path} (include_pts={include_pts})")
    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        # 1. Directories
        for src_rel, arc_rel in dirs_to_bundle:
            src_path = SWTORSIM_ROOT / src_rel
            if not src_path.is_dir():
                print(f"[WARN] Optional directory not found: {src_rel}")
                continue
            items = [item for item in sorted(src_path.rglob("*")) if item.is_file() and not should_exclude(item)]
            if src_rel in SKIP_GIT_IGNORED_DIRS:
                ignored = git_ignored_files(items)
                for item in sorted(ignored):
                    print(f"[INFO] Not bundled (git-ignored): {item.relative_to(SWTORSIM_ROOT).as_posix()}")
                items = [item for item in items if item not in ignored]
            for item in items:
                rel_to_base = item.relative_to(src_path)
                archive_name = (Path(arc_rel) / rel_to_base).as_posix()
                zf.write(item, archive_name)
                total_files += 1
                raw_bytes += item.stat().st_size

        # 2. Individual Files
        for src_rel, arc_rel in files_to_bundle:
            src_file = SWTORSIM_ROOT / src_rel
            if not src_file.is_file():
                continue
            zf.write(src_file, arc_rel)
            total_files += 1
            raw_bytes += src_file.stat().st_size

    zip_bytes = output_path.stat().st_size
    print(f"[OK] Asset bundle created: {total_files} files packaged.")
    print(f"     Uncompressed size: {raw_bytes / (1024 * 1024):.2f} MB")
    print(f"     Compressed size:   {zip_bytes / (1024 * 1024):.2f} MB")
    return output_path


if __name__ == "__main__":
    build_asset_bundle()
