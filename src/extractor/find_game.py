"""Finds the installed game. All OS-specific paths for it live here."""

from __future__ import annotations

import re
import sys
from pathlib import Path


def _steam_libraries() -> list[Path]:
    if sys.platform == "win32":
        return [
            Path(r"C:\Program Files (x86)\Steam"),
            Path(r"D:\Steam"),
            Path(r"D:\SteamLibrary"),
            Path(r"E:\Steam"),
            Path(r"E:\SteamLibrary"),
        ]
    home = Path.home()
    libraries: list[Path] = []
    for steam in (
        home / ".steam/steam",
        home / ".local/share/Steam",
        home / ".var/app/com.valvesoftware.Steam/.local/share/Steam",  # Flatpak
        home / "snap/steam/common/.local/share/Steam",
    ):
        libraries.append(steam)
        listing = steam / "steamapps/libraryfolders.vdf"  # names the libraries on other drives
        if listing.is_file():
            text = listing.read_text(encoding="utf-8", errors="replace")
            libraries += map(Path, re.findall(r'"path"\s+"([^"]+)"', text))
    return libraries


def _launcher_folders() -> list[Path]:
    if sys.platform == "win32":
        return [Path(r"C:\Program Files (x86)\Electronic Arts\BioWare"), Path(r"C:\Games")]
    return [Path.home() / ".wine/drive_c/Program Files (x86)/Electronic Arts/BioWare"]  # Wine's default prefix


def find_game(pts: bool = False, source: str | None = None) -> str:
    """The game's root folder; ``source`` ("steam" or "launcher") limits the search to that kind of install.

    When the game is not found this is its default location, so callers can name it: check that it exists.
    """
    folders: list[Path] = []
    if source != "launcher":
        folders += [library / "steamapps" / "common" for library in _steam_libraries()]
    if source != "steam":
        folders += _launcher_folders()
    name = "Star Wars - The Old Republic" + (" - PTS" if pts else "")
    candidates = [folder / name for folder in folders]
    return str(next((path for path in candidates if any(path.glob("Assets/*.tor"))), candidates[0]))
