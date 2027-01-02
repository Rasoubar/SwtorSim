"""Tags of the game files: who has one and who uses it. Every line is a tag as stored, nothing is guessed from its name."""

from __future__ import annotations

from typing import Any, Iterable

from extractor.viewer_effects import changes

LEAVES_OUT = "leaves out"
BEFORE, BONUS, STACK_LIMIT = "before it starts", "for a bonus", "for a stack limit"  # worded by `tagReason` in the page


def is_tag(name: Any) -> bool:
    return isinstance(name, str) and name.startswith("tag.")


def _short(name: str | None) -> str | None:
    """An effect's name without the number that only tells the steps of one ability apart (`Discharge_2`)."""
    head, _, tail = (name or "").rpartition("_")
    return head if head and tail.isdigit() else name or None


def carried(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Tag -> whether the ability itself has it (`self`), and the names of its effects that do (None: an effect without one)."""
    found: dict[str, dict[str, Any]] = {}
    for tag in payload.get("tags") or []:
        if is_tag(tag):
            found.setdefault(tag, {"self": False, "effects": []})["self"] = True
    for effect in payload.get("effects") or []:
        for tag in effect.get("tags") or []:
            if is_tag(tag):
                names = found.setdefault(tag, {"self": False, "effects": []})["effects"]
                if _short(effect.get("name")) not in names:
                    names.append(_short(effect.get("name")))
    return found


def used(payload: dict[str, Any], mentions: Iterable[dict[str, str]], stats: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Tag -> what an ability does with it: `how` as in the links between abilities, or `leaves out` for a trigger's exception."""
    found: dict[str, list[dict[str, Any]]] = {}
    names = {str(effect.get("number")): _short(effect.get("name")) for effect in payload.get("effects") or []}

    def add(tag: Any, how: str, what: str, place: str) -> None:
        row = {"how": how, "what": what, "in": names.get(place.split(".")[0])}
        if is_tag(tag) and row not in found.get(tag, ()):
            found.setdefault(tag, []).append(row)

    said: set[tuple[str, str]] = set()  # (tag, effect) that `changes` already puts in words
    for row in changes(payload, stats):
        for tag in row["named"]:
            add(tag, "removes" if row["kind"] in ("dispel", "remove_effect") else "changes", f"{row['amount']} {row['label']}".strip(), row["place"])
            said.add((tag, row["place"].split(".")[0]))
    for row in mentions:
        if row["how"] in ("changes", "removes") and (row["via"], row["place"].split(".")[0]) in said:
            continue
        add(row["via"], row["how"], row["what"], row["place"])
    for condition in (payload.get("conditions") or {}).get("list") or []:
        for tag in condition.get("tags") or []:
            add(tag, "checks for", BEFORE, "")
    for change in payload.get("stat_changes") or []:
        add(change.get("requires_tag"), "checks for", BONUS, "")
    for effect in payload.get("effects") or []:
        limit = (effect.get("stack_charge") or {}).get("relevant_tags") or []
        for tag in [limit] if isinstance(limit, str) else limit:
            add(tag, "checks for", STACK_LIMIT, str(effect.get("number")))
        for branch in effect.get("branches") or []:
            for action in branch.get("actions") or []:
                for part in ("ints", "strings"):
                    add((action.get(part) or {}).get("conditional_tag"), "checks for", BONUS, str(effect.get("number")))
            for trigger in branch.get("triggers") or []:
                for tag in trigger.get("excluded_tags") or []:
                    add(tag, LEAVES_OUT, str(trigger.get("trigger")), str(effect.get("number")))
    return found


def tag_index(sources: Iterable[tuple[dict[str, Any], Iterable[dict[str, str]]]], stats: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Tag -> `has` and `uses`, both by FQN. `sources` are (payload, its mentions)."""
    found: dict[str, dict[str, Any]] = {}
    for payload, mentions in sources:
        for tag, row in carried(payload).items():
            found.setdefault(tag, {"has": {}, "uses": {}})["has"][payload["fqn"]] = row
        for tag, rows in used(payload, mentions, stats).items():
            found.setdefault(tag, {"has": {}, "uses": {}})["uses"][payload["fqn"]] = rows
    return found


def counted(index: dict[str, dict[str, Any]]) -> list[list[Any]]:
    """[tag, how many have it, how many use it], the most used first."""
    return sorted(([tag, len(row["has"]), len(row["uses"])] for tag, row in index.items()), key=lambda row: (-min(row[1], 1), -row[2], -row[1], row[0]))
