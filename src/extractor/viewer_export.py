"""The node viewer's answers as small files, so its page also works on a website without our server.

What the website keeps: every class, the decoded abilities, talents and gear effects, and the raid boss page. What it
leaves out: raw fields, and every node that is not one of those (NPCs, items, ...). Of a boss's abilities it keeps the page
that follows an attack from start to end.

All files are gzipped JSON. The page puts them back together into the answers of `viewer_server.py`:

- `home`, `bosses`, `attacks`: the answers as they are.
- `index`: one row per node, [fqn, id, name, icon, kind, class]. The search runs on it.
- `nodes/<n>`: the part of a node that is the same for every class, and in `free` the rest without a class. Row i of the
  index is in file i // CHUNK.
- `classes/<discipline>`: its `discipline` and `map` answers, and what differs per class for each node it reaches.
- `tags`: every tag with how many have it and how many use it. `tags/<discipline>` and `tags/all`: `list`, the same for one
  class, and `of`, the page of each tag.
- `picks/<discipline>`: by node and picked talents ("tal.a,tal.b", or "" for none of them), what the diagram shows differently.
- `cooldowns`: the defensive cooldowns, by "<discipline>" and "<discipline>|0" (without gear).
- `plans/<n>`: the fight plan, the same number as in `fights`.
- `stories/<n>`: the attack pages of a fight. `stories` holds every different one once, `of` its number for each ability and mode.
- `fights/<n>`: the attacks of a fight. `answers` holds every different answer once, `of` the numbers per attack.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import shutil
import sqlite3
from contextlib import closing
from itertools import product
from multiprocessing import cpu_count, get_context
from pathlib import Path
from typing import Any, Callable, Iterable

from extractor.viewer_attacks import _PLAN_RULES, _RULES, attack_names, stamp
from extractor.viewer_data import ViewerData

CHUNK = 40
OWN = ("changed_by", "affects", "set_off_by", "results", "never", "when", "names", "icons", "cooldowns", "limits", "holders", "switches", "choices", "fits")  # differ per class
FREE = (*OWN, "none", "tagged")  # without a class
PER_CLASS_BOSS = ("cooldowns", "with_gear")

_data: ViewerData | None = None  # one per worker process


def web_stamp(built: Any) -> str:
    """Changes with the game data and with the code that turns it into files."""
    return hashlib.sha256(stamp(built, tuple(dict.fromkeys((*_RULES, *_PLAN_RULES, "viewer_story.py", "viewer_tags.py")))).encode() + Path(__file__).read_bytes()).hexdigest()[:16]


def packed(value: Any) -> bytes:
    """The same value always gives the same bytes, so an unchanged file stays unchanged in git."""
    return gzip.compress(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9, mtime=0)


def unpacked(path: Path) -> Any:
    return json.loads(gzip.decompress(path.read_bytes()))


def _write(folder: Path, name: str, value: Any) -> None:
    path = folder / f"{name}.json.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(packed(value))


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _in_order(value: Any) -> Any:
    """`names` come in any order from the viewer; here in a fixed one, also inside `switches`."""
    if isinstance(value, dict):
        return {key: dict(sorted(item.items())) if key == "names" and isinstance(item, dict) else _in_order(item) for key, item in value.items()}
    return [_in_order(item) for item in value] if isinstance(value, list) else value


def answers_of(node: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return _in_order({key: node[key] for key in keys if key in node})


def class_file(data: Any, discipline: str, known: set[str]) -> dict[str, Any]:
    """Everything the page can ask about one discipline. Nodes: what it lists, and what those name, step by step."""
    view, own = data.discipline(discipline), {}
    todo = sorted(set(view["nodes"]) & known)
    while todo:
        fqn = todo.pop()
        if fqn in own:
            continue
        node = data.node(fqn, discipline)
        own[fqn] = answers_of(node, OWN)
        todo += sorted({text for part in (node["payload"], own[fqn]) for text in _strings(part)} & known - own.keys())
    return {"view": view, "map": data.class_map(discipline), "nodes": dict(sorted(own.items()))}


def pick_sets(choices: list[dict[str, Any]]) -> list[str]:
    """Every way to pick from these talents, at most one per level: their names in order, with commas."""
    levels: dict[Any, list[str]] = {}
    for row in choices:
        levels.setdefault(row["level"], []).append(row["fqn"])
    return sorted(",".join(sorted(filter(None, picked))) for picked in product(*([None, *talents] for talents in levels.values())))


def picks_file(data: Any, discipline: str, nodes: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {fqn: {talents: _in_order(data.picked(fqn, discipline, talents.split(","))) for talents in pick_sets(node["choices"])}
            for fqn, node in nodes.items() if node.get("choices")}


def fight_file(data: Any, key: str, players: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    """(the fight, the cooldowns of every discipline)."""
    answers: list[Any] = []
    numbers: dict[str, int] = {}
    fight: dict[str, Any] = {}
    of, cooldowns = {}, {}

    def number(answer: Any) -> int:
        text = json.dumps(answer, sort_keys=True)
        if text not in numbers:
            numbers[text] = len(answers)
            answers.append(answer)
        return numbers[text]

    for player in players:
        for gear in (True, False) if player["role"] == "DPS" else (True,):  # the page only asks DPS specs about gear
            boss, name = data.boss(key, player["fqn"], gear), player["fqn"] + ("" if gear else "|0")
            of[name] = [[number(answer) for answer in attack["answers"]] for attack in boss["attacks"]]
            cooldowns[name] = {part: boss[part] for part in PER_CLASS_BOSS}
            fight = fight or {**{part: value for part, value in boss.items() if part not in PER_CLASS_BOSS},
                              "attacks": [{k: v for k, v in attack.items() if k != "answers"} for attack in boss["attacks"]]}
    return {"fight": fight, "answers": answers, "of": of}, cooldowns


def stories_file(data: Any, plan: dict[str, Any], attacks: list[dict[str, Any]]) -> dict[str, Any]:
    """The attack page of everything the fight plan and the cooldown table link to, in every mode of the fight."""
    modes = list(plan["of"])
    fqns = dict.fromkeys([row["fqn"] for enemies in plan["plans"] for enemy in enemies for row in enemy["rows"]] + [fqn for attack in attacks for fqn in attack["fqns"]])
    stories: list[Any] = []
    numbers: dict[str, int] = {}
    of: dict[str, list[int]] = {}
    for fqn in fqns:
        told = [data.story(fqn, mode) for mode in modes]
        if None in told:
            continue
        for page in told:
            page = {key: value for key, value in page.items() if key != "mode"}
            text = json.dumps(page, sort_keys=True)
            if text not in numbers:
                numbers[text] = len(stories)
                stories.append(page)
            of.setdefault(fqn, []).append(numbers[text])
    return {"modes": modes, "stories": stories, "of": of}


def tags_file(data: Any, discipline: str) -> dict[str, Any]:
    """The tag list of a class ("" for all), and the page of each tag in it."""
    rows = data.tags(discipline)
    return {"list": rows, "of": {tag: data.tag(tag, discipline) for tag in sorted(row[0] for row in rows)}}


def shared_part(node: dict[str, Any]) -> dict[str, Any]:
    """What a node says for every class. Texts of the same length come in any order from the viewer; here in a fixed one."""
    part = {k: v for k, v in node.items() if k not in (*FREE, "fields")}
    return {**part, "texts": sorted(part["texts"], key=lambda text: (-len(text), text))}


def _start(db_path: str) -> None:
    global _data
    _data = ViewerData(Path(db_path))


def _job(job: tuple[str, Any, str]) -> tuple[str, Any]:
    """One part of the work, in a worker process. Writes its own files; returns what the main process has to put together."""
    kind, what, out = job
    folder = Path(out)
    if kind == "nodes":
        number, fqns = what
        nodes = [_data.node(fqn) for fqn in fqns]
        _write(folder, f"nodes/{number}", [{**shared_part(node), "free": answers_of(node, FREE)} for node in nodes])
        return kind, [(number * CHUNK + i, [node["fqn"], node["id"], node["name"], (node["payload"] or {}).get("icon"), None, node["class"]])
                      for i, node in enumerate(nodes)]
    if kind == "tags":
        _write(folder, f"tags/{what or 'all'}", tags_file(_data, what))
        return kind, None
    if kind == "class":
        discipline, known = what
        made = class_file(_data, discipline, set(known))
        _write(folder, f"classes/{discipline}", made)
        _write(folder, f"picks/{discipline}", picks_file(_data, discipline, made["nodes"]))
        return kind, None
    number, key = what
    fight, cooldowns = fight_file(_data, key, _data.players())
    _write(folder, f"fights/{number}", fight)
    plan = _data.plan(key)
    _write(folder, f"plans/{number}", plan)
    _write(folder, f"stories/{number}", stories_file(_data, plan, fight["fight"]["attacks"]))
    return kind, (key, attack_names(fight["fight"]["attacks"]), cooldowns)


def export(db_path: Path, out: Path, *, processes: int = min(6, max(1, (cpu_count() or 2) // 2)), say: Callable[[str], None] = lambda text: None) -> None:
    """Write all files to `out`. The folder only counts as complete once `stamp.txt` is in it, which is written last."""
    with closing(sqlite3.connect(f"file:{db_path.resolve().as_posix()}?mode=ro", uri=True)) as db:
        kinds = dict(db.execute("SELECT fqn, kind FROM payloads ORDER BY fqn"))
    fqns = list(kinds)
    data = ViewerData(db_path)
    try:
        raids, players, disciplines = data.bosses(), data.players(), data.disciplines()
        tags = data.tags()
        built, wanted, pts = data.meta["built"], web_stamp(data.meta["built"]), data.meta["pts"]
    finally:
        data.close()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    fights = [fight["key"] for raid in raids for fight in raid["fights"]]
    jobs = [("fight", (i, key), str(out)) for i, key in enumerate(fights)]
    jobs += [("class", (row["fqn"], fqns), str(out)) for row in disciplines]
    jobs += [("tags", what, str(out)) for what in ("", *(row["fqn"] for row in disciplines))]
    jobs += [("nodes", (i // CHUNK, fqns[i:i + CHUNK]), str(out)) for i in range(0, len(fqns), CHUNK)]
    index: dict[int, list[Any]] = {}
    names: dict[str, Any] = {}
    cooldowns: dict[str, Any] = {}
    with get_context("spawn").Pool(processes, _start, (str(db_path),)) as pool:
        for done, (kind, result) in enumerate(pool.imap_unordered(_job, jobs), 1):
            if kind == "nodes":
                index.update(result)
            elif kind == "fight":
                key, names[key], found = result
                if cooldowns and cooldowns != found:
                    raise RuntimeError(f"{key}: the cooldowns of a class differ between fights, but the page keeps them once")
                cooldowns = found
            if done % 50 == 0:
                say(f"[INFO] Node viewer files: {done} of {len(jobs)} parts")
    _write(out, "home", {"disciplines": disciplines, "built": built, "nodes": len(fqns), "pts": pts, "game_changed": False})
    _write(out, "index", [[*row[:4], kinds[row[0]], row[5]] for _, row in sorted(index.items())])
    _write(out, "tags", tags)
    _write(out, "bosses", {"raids": raids, "players": players, "files": {key: i for i, key in enumerate(fights)}})
    _write(out, "attacks", {"fights": {key: names[key] for key in fights}, "of": len(fights)})
    _write(out, "cooldowns", cooldowns)
    (out / "stamp.txt").write_text(wanted, encoding="utf-8")


def read_stamp(folder: Path) -> str | None:
    try:
        return (folder / "stamp.txt").read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def current_files(db_path: Path, *, say: Callable[[str], None] = lambda text: None) -> Path | None:
    """The folder with the files of this database, written first if they are missing or old. None without a database."""
    if not db_path.is_file():
        return None
    out = db_path.with_name(f"{db_path.stem}_web")
    data = ViewerData(db_path)
    wanted = web_stamp(data.meta["built"])
    data.close()
    if read_stamp(out) != wanted:
        say("[INFO] Writing the node viewer's files. This takes a few minutes after a game patch or a change to the viewer.")
        export(db_path, out, say=say)
    return out
