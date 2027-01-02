"""The names of all raid boss attacks, for the "What hit me?" search of the node viewer.

Reading every fight takes minutes, so a second process does it once in the background and saves the list next to the
database (`<env>_attacks.json`, git-ignored). It is written after each fight: the search works with what is there so far.
A new database or a change to the rules starts it over.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

WORKING = 120  # seconds without a new fight after which nobody is working on the list any more
_RULES = ("viewer_bosses.py", "viewer_data.py", "viewer_effects.py")
_PLAN_RULES = ("viewer_bosses.py", "viewer_effects.py", "viewer_fights.py", "viewer_story.py")


def list_path(db_path: Path) -> Path:
    return db_path.with_name(f"{db_path.stem}_attacks.json")


def stamp(built: Any, rules: tuple[str, ...] = _RULES) -> str:
    """Changes with the database and with the code that turns it into attacks."""
    code = hashlib.sha256(b"".join((Path(__file__).parent / name).read_bytes() for name in rules)).hexdigest()
    return f"{built} {code[:16]}"


def saved_plan(db_path: Path, key: str, built: Any, make: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """The fight plan of a boss. Working one out takes 5 to 15 seconds, so it is kept in `<env>_plans` next to the database."""
    path, wanted = db_path.with_name(f"{db_path.stem}_plans") / f"{key}.json", stamp(built, _PLAN_RULES)
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        if found["stamp"] == wanted:
            return found["plan"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    plan = make()
    path.parent.mkdir(exist_ok=True)
    _write(path, {"stamp": wanted, "plan": plan})
    return plan


def read_list(path: Path, wanted: str) -> dict[str, Any]:
    """`fights` read so far with their attack names, and `of` how many. Empty if there is no list for this database."""
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        if found["stamp"] == wanted:
            return {"fights": found["fights"], "of": found["of"]}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {"fights": {}, "of": 0}


def attack_names(rows: list[dict[str, Any]]) -> list[list[str]]:
    """[name, the attack it is part of] of every attack with a name in the game."""
    return sorted([name, part] for name, part in {(row["name"], row["part_of"] or "") for row in rows if row["named"]})


def _write(path: Path, value: dict[str, Any]) -> None:
    draft = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    draft.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    for _ in range(50):
        try:
            os.replace(draft, path)
            return
        except PermissionError:  # the viewer is reading it right now
            time.sleep(0.1)
    draft.unlink(missing_ok=True)


def build_list(data: Any, path: Path) -> None:
    """Read the fights that are missing, one after the other."""
    wanted = stamp(data.meta["built"])
    keys = [fight["key"] for raid in data.bosses() for fight in raid["fights"]]
    fights = {key: names for key, names in read_list(path, wanted)["fights"].items() if key in keys}
    for key in keys:
        if key not in fights:
            fights[key] = attack_names(data.attacks(key))
            _write(path, {"stamp": wanted, "of": len(keys), "fights": fights})


def start_building(command: list[str], path: Path, wanted: str) -> subprocess.Popen | None:
    """Start `command` in the background if the list is not complete and no other viewer is working on it."""
    found = read_list(path, wanted)
    if found["of"] and len(found["fights"]) >= found["of"]:
        return None
    if found["of"] and time.time() - path.stat().st_mtime < WORKING:
        return None
    low = subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    return subprocess.Popen(command, creationflags=low, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
