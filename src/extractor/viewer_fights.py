"""Fight plan of a raid boss, from the game files only and by the same rules for every boss.

Where the files keep it:
* An enemy's ability package lists each ability with a priority, the phases ("attack waves") it belongs to (0 = every phase) and
  whether it is for master mode only.
* An ability's conditions say what has to be true to use it: health, an effect that must be gone, the mode.
* Effects and scripts (`hyd.*`) set each other off: an effect calls a script event, a script event changes the phase, uses an
  ability or activates a group of enemies.
* Scripts name the things in the room by a number: the FNV-1a hash of the name in capitals (`ENC_CLONES_CENTRAL_TARGET`).

Nothing here comes from combat logs. What the files do not name is reported as not named, never guessed.
"""

from __future__ import annotations

import html
import json
import re
from collections import deque
from typing import TYPE_CHECKING, Any, Iterable

from extractor.viewer_bosses import attack_parts, fight_of, without_difficulty, words

if TYPE_CHECKING:
    from extractor.viewer_data import ViewerData

COOLDOWN, DURATION = 64, 65  # STAT_abl_time_cooldown, STAT_eff_time_duration (extractor/mod_stats.py)
SIZE = {"8S": 1, "8V": 2, "8M": 2, "16S": 3, "16V": 4, "16M": 4}  # "PHASE DIFFICULTY" in scripts, `difficulty_N` in paths
FLAG = {1: "DifficultySmallNormal", 2: "DifficultySmallHard", 3: "DifficultyLargeNormal", 4: "DifficultyLargeHard"}
NOW = {"on_apply", "on_refresh"}
AT_END = {"on_pre_remove", "on_timer_expired"}
DEEPEST = 14
STARTS = {"on spawn", "on enter combat", "on encounter aggro"}


def label_hash(name: str) -> int:
    value = 0xCBF29CE484222325
    for byte in name.upper().encode():
        value = ((value ^ byte) * 0x100000001B3) & (2**64 - 1)
    return value


SELF = label_hash("object self")


def plain(value: Any) -> Any:
    """Resolved node fields as ordinary dicts and lists."""
    if isinstance(value, list) and value and all(isinstance(i, dict) and {"name", "value", "type"} <= set(i) for i in value):
        return {i["name"] or i["id"]: plain(i["value"]) for i in value}
    if isinstance(value, dict) and "list" in value:
        return [plain(i) for i in value["list"]]
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    return [plain(i) for i in value] if isinstance(value, list) else value


def truth(logic: dict[str, Any] | None, answers: dict[str, bool | None]) -> bool | None:
    """and / or / not over yes, no and unknown."""
    if not logic:
        return True
    if "condition" in logic:
        return answers.get(str(logic["condition"]))
    parts = [truth(part, answers) for part in logic.get("operands") or []]
    if logic.get("op") == "not":
        return None if parts[0] is None else not parts[0]
    stop = logic.get("op") == "or"
    return stop if stop in parts else None if None in parts else not stop


class Files:
    """What the nodes say, read once, and which conditions a raid mode settles."""

    def __init__(self, data: "ViewerData", mode: str, cache: dict[str, Any] | None = None):
        self.data, self.mode, self.size, self.master = data, mode, SIZE[mode], mode.endswith("M")
        self.cache = cache if cache is not None else {}

    def _keep(self, what: str, key: Any, make) -> Any:
        if (what, key) not in self.cache:
            self.cache[what, key] = make()
        return self.cache[what, key]

    def fields(self, fqn: str) -> dict[str, Any]:
        def read() -> dict[str, Any]:
            entry = self.data._entry("fqn", fqn) or (self.data.entry_by_id(fqn) if fqn.isdigit() else None)
            return plain(self.data._record(entry).resolved_fields) if entry else {}
        return self._keep("fields", fqn, read)

    def payload(self, fqn: str) -> dict[str, Any]:
        def read() -> dict[str, Any]:
            entry = self.data._entry("fqn", fqn)
            return (self.data._payload(self.data._record(entry)) if entry else None) or {}
        return self._keep("payload", fqn, read)

    def _raw_conditions(self, fqn: str) -> dict[str, dict[str, Any]]:
        """Parameters of an ability's conditions by their ID: the decoded ability leaves out which modes one names."""
        def read() -> dict[str, dict[str, Any]]:
            found = {}
            rows = self.data._db.execute("SELECT fqn FROM nodes WHERE fqn >= ? AND fqn < ?", (fqn + "/", fqn + "0")).fetchall()
            for (effect,) in rows:
                for part in self.fields(effect).get("effSubEffects") or []:
                    for row in part.get("effConditions") or []:
                        value = row["value"]
                        found[str(row["key"])] = {str(p["key"]).replace("effParam_", ""): p["value"]
                                                  for name, params in value.items() if name.endswith("Params") for p in params or []}
            return found
        return self._keep("raw", fqn, read)

    def allowed(self, fqn: str, rule: dict[str, Any] | None) -> tuple[bool | None, list[dict[str, Any]]]:
        """Whether a condition can be met in this mode, and what else it asks for."""
        if not rule:
            return True, []
        raw, answers, rest = self._raw_conditions(fqn), {}, []
        for one in rule.get("list") or []:
            said: bool | None = None
            if one["type"] == "if_nightmare_mode":
                said = self.master
            elif one["type"] == "if_difficulty" and str(one["id"]) in raw:
                said = bool(raw[str(one["id"])].get(FLAG[self.size]))
            if said is None:
                rest.append(one)
            else:
                said = said != bool(one.get("negated"))
            answers[str(one["id"])] = said
        return truth(rule.get("logic"), answers), rest

    def timed(self, effect: dict[str, Any], stats: list[tuple[int, set[str], float]]) -> float:
        extra = sum(amount for stat, tags, amount in stats if stat == DURATION and tags & set(effect.get("tags") or []))
        return round((effect.get("duration") or 0) + extra, 2)


class Plan(Files):
    """One fight in one mode."""

    def __init__(self, data: "ViewerData", key: str, mode: str, cache: dict[str, Any] | None = None):
        super().__init__(data, mode, cache)
        self.key = key
        self.npcs = [npc for npc in data._raid_fights()[key]["npcs"] if mode in npc["modes"]]
        self.spawners = self._spawners()
        self.groups = {f: self._group(f) for f in self._groups()}
        self.scripts = self._scripts()
        self.labels = self._labels()
        self.enemies = [self._enemy(npc) for npc in self.npcs]
        self.by_fqn = {without_difficulty(e["fqn"]): e for e in self.enemies}
        self.owner: dict[str, list[str]] = {}
        for enemy in self.enemies:
            for script in enemy["scripts"]:
                self.owner.setdefault(script, []).append(enemy["id"])
        self._own_by_name()
        self.targets = self._targets()
        self.user: list[str] = []  # scripts of the enemy whose ability is being followed
        self.changes = self._changes()
        self.links = self._links()

    # ---------- reading ----------

    def _mine(self, kind: str) -> list[str]:
        """Nodes of a kind that are stored in the folder of this fight."""
        def read() -> list[str]:
            raid = without_difficulty(self.key).split(".boss.")[0].split(".", 1)[1]
            return [f for f in self.data._below(f"{kind}.{raid}.") if fight_of("abl" + f[3:] + ".x", (self.key,)) == self.key]
        return self._keep("mine", (self.key, kind), read)

    def _raid_nodes(self, kind: str) -> dict[str, dict[str, Any]]:
        """What links enemies, spawn points and scripts, of every node of a kind in the folders of the raid the enemies are stored in."""
        def read(raid: str) -> dict[str, dict[str, Any]]:
            found = {}
            for fqn in self.data._below(f"{kind}.{raid}."):
                node = plain(self.data._record(self.data._entry("fqn", fqn)).resolved_fields)
                found[fqn] = {part: node[part] for part in ("spnEntityList", "spnHydraScript", "spnEncounterSpawnerIdsToFqns") if part in node}
            return found
        raids = dict.fromkeys(npc["fqn"].split(".enemy.")[0].split(".", 1)[1] for npc in self.npcs if ".enemy." in npc["fqn"])
        return {f: found for raid in raids for f, found in self._keep("raid", (kind, raid), lambda: read(raid)).items()}

    def _spawners(self) -> dict[str, tuple[list[str], str | None]]:
        """Spawn points of the fight's enemies: which enemies each one brings, and its script."""
        ours, found = {without_difficulty(npc["fqn"]) for npc in self.npcs}, {}
        for fqn, node in self._raid_nodes("spn").items():
            people = list(dict.fromkeys(without_difficulty(str(one.get("spnEntityFqn"))) for one in node.get("spnEntityList") or []))
            if ours & set(people):
                found[fqn] = ([who for who in people if who in ours], node.get("spnHydraScript"))
        return found

    def _groups(self) -> list[str]:
        """Encounters in the fight's folder or with one of its spawn points."""
        with_ours = [f for f, node in self._raid_nodes("enc").items()
                     if any(str(row["value"]) in self.spawners for row in node.get("spnEncounterSpawnerIdsToFqns") or [])]
        return list(dict.fromkeys([*self._mine("enc"), *with_ours]))

    def _scripts(self) -> list[str]:
        """Scripts in the fight's folder, those of its enemies, spawn points and encounters, and what these call or keep beside them."""
        named = [self.fields(npc["fqn"]).get("npcHydraScript") for npc in self.npcs] + [script for _, script in self.spawners.values()]
        named += [group["script"] for group in self.groups.values()]
        named = [str(s) for s in dict.fromkeys(named) if s and str(s).startswith("hyd.")]
        folders = {s.rsplit(".", 1)[0] for s in named if ".boss" in s.rsplit(".", 1)[0]}
        found = [*self._mine("hyd"), *named, *(f for folder in folders for f in self.data._below(folder + "."))]
        return [f for f in dict.fromkeys(found) if ".achievement." not in f]

    def script(self, fqn: str) -> dict[str, list[dict[str, Any]]]:
        """Event -> blocks with their conditions and timed actions."""
        def read() -> dict[str, list[dict[str, Any]]]:
            events: dict[str, list[dict[str, Any]]] = {}
            for row in self.fields(fqn).get("hydScriptMap") or []:
                for block in row["value"].get("hydScriptBlocks") or []:
                    rule = block.get("hydConditionBlock") or {}
                    events.setdefault(str(row["key"]).lower(), []).append({
                        "if": rule.get("hydConditions") or [], "op": rule.get("hydConditionOperator") or "and",
                        "do": [(float(step.get("hydActionTime") or 0), step.get("hydActions") or []) for step in block.get("hydActionBlocks") or []]})
            return events
        return self._keep("script", fqn, read)

    def _group(self, fqn: str) -> dict[str, Any]:
        found = self.fields(fqn)
        spawners = [str(row["value"]) for row in found.get("spnEncounterSpawnerIdsToFqns") or []]
        people = [str(one.get("spnEntityFqn")) for spawner in spawners for one in self.fields(spawner).get("spnEntityList") or []]
        return {"script": found.get("spnEncounterHydraScript"), "people": list(dict.fromkeys(map(without_difficulty, people))),
                "scripts": [s for s in (self.fields(spawner).get("spnHydraScript") for spawner in spawners) if s]}

    def _labels(self) -> dict[int, str]:
        """Hash -> group of enemies. A room can hold copies of a group: numbered (`..1`, `.._1`) or one for a mode (`.._8NM`)."""
        tails = ["", *(f"{line}{n}" for line in ("", "_", "_0") for n in range(1, 10)),
                 *(f"_{size}{kind}" for size in (8, 16) for kind in ("", "S", "SM", "H", "HM", "V", "VM", "N", "NM", "M", "MM"))]
        return {label_hash(fqn.rsplit(".", 1)[1] + tail): fqn for fqn in self.groups for tail in tails}

    def _enemy(self, npc: dict[str, Any]) -> dict[str, Any]:
        found = self.fields(npc["fqn"])
        packages = [self.fields(str(found.get("npcClassPackage"))).get("chrClassDataAbilitiesPackage"), *(found.get("npcAbilityPackages") or [])]
        rows: dict[str, dict[str, Any]] = {}
        for package in dict.fromkeys(str(p) for p in packages if p):
            for row in self.fields(package).get("ablPackageAbilitiesList") or []:
                value = row["value"]
                if value.get("ablAbilityDataNightmareMode") and not self.master:
                    continue
                rows.setdefault(str(row["key"]), {
                    "fqn": str(row["key"]), "priority": int(value.get("ablAbilityDataPriority") or 0),
                    "phases": sorted(int(w) for w in value.get("ablAbilityDataActiveDuringAttackWaves") or [])})
        ident = without_difficulty(npc["fqn"])
        scripts = [found.get("npcHydraScript")]
        scripts += [script for people, script in self.spawners.values() if ident in people]
        for group in self.groups.values():
            if group["people"] == [ident]:
                scripts += group["scripts"]
        for fqn in rows:
            scripts += [self._script_of(effect) for effect in self.payload(fqn).get("effects") or []]
        return {"id": ident, "fqn": npc["fqn"], "name": npc["name"], "rank": npc["rank"], "abilities": list(rows.values()),
                "scripts": [s for s in dict.fromkeys(scripts) if s in self.scripts]}

    def _own_by_name(self) -> None:
        """A script that no spawn point names belongs to the enemies whose own name contains its name: `inst_bestia`."""
        plain_name = lambda text: text.rsplit(".", 1)[1].removeprefix("inst_").replace("_", "")
        for script in self.scripts:
            name = plain_name(script)
            if script not in self.owner and len(name) >= 5:
                for enemy in self.enemies:
                    if name in plain_name(enemy["id"]):
                        enemy["scripts"].append(script)
                        self.owner.setdefault(script, []).append(enemy["id"])

    def _targets(self) -> dict[int, list[str]]:
        """Hash -> enemies a script means by it: the name of the enemy or of its spawn point, or a numbered copy of it."""
        named: dict[str, list[str]] = {}
        for enemy in self.enemies:
            named.setdefault(enemy["id"].rsplit(".", 1)[1], []).append(enemy["id"])
        for fqn, (people, _) in self.spawners.items():
            named.setdefault(fqn.rsplit(".", 1)[1], []).extend(people)
        found: dict[int, list[str]] = {}
        for name, people in named.items():
            for start in ("", "npc_", "spn_", "boss_"):
                for tail in ("", *(f"{line}{n}" for line in ("", "_") for n in range(1, 10))):
                    found[label_hash(start + name + tail)] = list(dict.fromkeys(people))
        return found

    def meant(self, script: str, action: dict[str, Any]) -> tuple[str, ...]:
        """The enemies an action of a script is about: "self" is whoever has the script. Empty if the files do not name them."""
        what = int(action.get("hydObject") or 0) & (2**64 - 1)
        return tuple(self.owner.get(script, []) if what in (0, SELF) else self.targets.get(what, []))

    @staticmethod
    def _script_of(effect: dict[str, Any]) -> str | None:
        return next((i["strings"].get("script_name") for i in effect.get("initializers") or []
                     if i["initializer_type"].endswith("set_hydra_script")), None)

    def _script_for(self, effect: dict[str, Any], event: str, path: tuple) -> str | None:
        """The script an effect speaks to: the one it names, else the last one on the way here, else one of the enemy that used
        the ability, else the only script of the fight that knows the event."""
        before = [p[0] for p in reversed(path) if isinstance(p, tuple) and len(p) == 2]
        for script in (self._script_of(effect), *before, *self.user):
            if script and event in self.script(script):
                return script
        knows = [script for script in self.scripts if event in self.script(script)]
        return knows[0] if len(knows) == 1 else None

    # ---------- conditions ----------

    def _script_allows(self, block: dict[str, Any]) -> tuple[bool | None, list[str]]:
        answers, left = [], []
        for one in block["if"]:
            what, value, said = one.get("hydAction"), str(one.get("hydValue")), None
            about = int(one.get("hydObject") or 0) & (2**64 - 1)
            if what == "Is Nightmare Mode":
                said = self.master == (value == "true")
            elif what == "==" and about == label_hash("PHASE DIFFICULTY"):
                said = self.size == int(value)
            if said is not None and one.get("hydOptions") == "not":
                said = not said
            if said is None:
                left.append(f"{what}={value}")
            answers.append(said)
        if not answers:
            return True, []
        stop = block["op"] == "or"
        return (stop if stop in answers else None if None in answers else not stop), left

    # ---------- what sets off what ----------

    def use(self, fqn: str, stats: list[tuple[int, set[str], float]] = (), at: float = 0, path: tuple = ()) -> list[dict[str, Any]]:
        """Everything that follows from using an ability: a list of steps with the seconds after the use."""
        payload = self.payload(fqn)
        length = (payload.get("activation") or {}).get("duration") or 0
        channel = (payload.get("activation") or {}).get("type") == "channel"
        start = at + (0 if channel else length)
        found = [{"at": round(start, 2), "kind": "use", "ability": fqn, "path": path}]
        for effect in payload.get("effects") or []:
            if effect.get("entry"):
                found += self._effect(fqn, effect, start, stats, path + (fqn,), length if channel else 0)
        return found

    def _effect(self, fqn: str, effect: dict[str, Any], at: float, stats: Any, path: tuple, channel: float = 0,
                only: set[str] | None = None) -> list[dict[str, Any]]:
        me = (fqn, effect["number"], bool(only))
        if me in path or len(path) > DEEPEST:
            return []
        path, found, last = path + (me,), [], self.timed(effect, stats) or channel
        for branch in effect.get("branches") or []:
            allowed, _ = self.allowed(fqn, branch.get("conditions"))
            if allowed is False:
                continue
            when = None
            for trigger in branch.get("triggers") or [{"trigger": "on_apply"}]:
                name = trigger["trigger"]
                if only is not None:
                    if name in only:
                        when = 0
                elif name in NOW:
                    when = 0
                elif name == "on_tick":
                    when = (effect.get("tick_interval") or 0) * int(trigger.get("tick_number") or 1)
                elif name in AT_END and last:
                    when = last
                if when is not None:
                    break
            if when is None:
                continue
            for action in branch.get("actions") or []:
                found += self._action(fqn, effect, action, round(at + when, 2), stats, path)
        return found

    def _action(self, fqn: str, effect: dict[str, Any], action: dict[str, Any], at: float, stats: Any, path: tuple) -> list[dict[str, Any]]:
        kind = action["action_type"]
        if kind == "call_effect":
            return [step for other in self.payload(fqn).get("effects") or [] if other["number"] == action["effect"]
                    for step in self._effect(fqn, other, at, stats, path)]
        if kind in ("execute_ability", "create_area_effect", "expanding_area_of_effect"):
            other = (action.get("ints") or {}).get("ability_spec") or action.get("ability")
            return self.use(other, stats, at, path) if other and other not in path else []
        if kind == "execute_hydra_hook":
            event = "on custom:" + str((action.get("strings") or {}).get("event_name"))
            return self.event(self._script_for(effect, event.lower(), path), event, at, stats, path)
        if kind == "summon_pet":
            text = json.dumps(action)
            return [{"at": at, "kind": "spawn", "people": [without_difficulty(f) for f in dict.fromkeys(re.findall(r"npc\.[\w.]+", text))], "path": path}]
        if kind == "dispel":
            wanted, other = set(action.get("tags") or []), (action.get("ints") or {}).get("ability_spec")
            found = [{"at": at, "kind": "ends", "tags": sorted(wanted), "ability": other or None, "path": path}]
            for ability in self.known():
                for one in self.payload(ability).get("effects") or []:
                    if wanted & set(one.get("tags") or []) or (other and other == ability):
                        found += [{**step, "early": ability} for step in self._effect(ability, one, at, stats, path, only={"on_pre_remove"})]
            return found
        return []

    def event(self, script: str | None, name: str, at: float, stats: Any, path: tuple = ()) -> list[dict[str, Any]]:
        me = (script, name)
        if not script or me in path or len(path) > DEEPEST:
            return []
        path, found = path + (me,), [{"at": at, "kind": "event", "script": script, "event": name, "path": path + (me,)}]
        for block in self.script(script).get(name.lower(), []):
            allowed, left = self._script_allows(block)
            if allowed is False:
                continue
            for wait, actions in block["do"]:
                then = round(at + wait, 2)
                for action in actions:
                    what, value = action.get("hydAction"), str(action.get("hydValue") or "")
                    step = {"at": then, "script": script, "if": left, "path": path}
                    if what == "Set Attack Wave":
                        found.append({**step, "kind": "phase", "phase": int(value)})
                    elif what in ("Use Ability", "Area Cast", "Execute Ability"):
                        found += [{**s, "if": left + s.get("if", [])} for s in self.use(value, stats, then, path)]
                    elif what == "Execute Hydra Script" and ":" in value:
                        other, event = value.split(":", 1)
                        found += [{**s, "if": left + s.get("if", [])} for s in self.event(other, "on custom:" + event, then, stats, path)]
                    elif what == "Set Active and Owned":
                        group = self.labels.get(int(action.get("hydObject") or 0) & (2**64 - 1))
                        found.append({**step, "kind": "spawn", "group": group, "people": self.groups[group]["people"] if group else []})
        return found

    def known(self) -> list[str]:
        """Every ability of the fight: of its enemies and in its folder."""
        return self._keep("known", (self.key, self.mode), lambda: list(dict.fromkeys(
            [row["fqn"] for enemy in self.enemies for row in enemy["abilities"]] + self.data._raid_fights()[self.key]["abilities"])))

    def stats(self, enemy: dict[str, Any]) -> list[tuple[int, set[str], float]]:
        """What an enemy's passives change in this mode about cooldowns and durations: (stat, what it is for, seconds)."""
        found = []
        for row in enemy["abilities"]:
            payload = self.payload(row["fqn"])
            if payload.get("type") != "passive":
                continue
            for effect in payload.get("effects") or []:
                for branch in effect.get("branches") or []:
                    if not effect.get("entry") or self.allowed(row["fqn"], branch.get("conditions"))[0] is not True:
                        continue
                    for action in branch.get("actions") or []:
                        stat = (action.get("ints") or {}).get("stat")
                        if action["action_type"] == "modify_meta_stat" and stat in (COOLDOWN, DURATION):
                            found.append((stat, set(action.get("tags") or []), action["floats"]["amount"]))
        return found

    # ---------- the plan ----------

    def _changes(self) -> list[dict[str, Any]]:
        """Everything that starts something: an ability an enemy uses, a death, the start of combat. With what follows."""
        found = []
        for enemy in self.enemies:
            stats, self.user = self.stats(enemy), enemy["scripts"]
            for row in enemy["abilities"]:
                if row["priority"] and self.allowed(row["fqn"], self.payload(row["fqn"]).get("conditions"))[0] is not False:
                    found.append({"why": "use", "enemy": enemy["id"], "ability": row["fqn"], "steps": self.use(row["fqn"], stats)})
            for script in enemy["scripts"]:
                for event, why in (("on death", "death"), ("on enter combat", "combat")):
                    if event in self.script(script):
                        found.append({"why": why, "enemy": enemy["id"], "script": script, "steps": self.event(script, event, 0, stats)})
        self.user = []
        for fqn, group in self.groups.items():
            script = group["script"]
            if script in self.scripts:
                states = self._deaths(script)
                by_state: dict[str | None, list[dict[str, Any]]] = {}
                for step in self.event(script, "on death", 0, []):
                    if step["kind"] != "event" or step["script"] != script:
                        wanted = next((s.split("=", 1)[1] for s in step.get("if", []) if s.startswith("Is In State=")), None)
                        by_state.setdefault(wanted, []).append(step)
                found += [{"why": "group", "group": fqn, "script": script, "count": states.get(state), "steps": steps} for state, steps in by_state.items()]
        return found

    def _deaths(self, script: str) -> dict[str, int]:
        """A script can count deaths with states: the first moves Start to State1, and so on. State -> which death it is."""
        after = {}
        for block in self.script(script).get("on death", []):
            old = next((str(c.get("hydValue")) for c in block["if"] if c.get("hydAction") == "Is In State"), None)
            new = next((str(a.get("hydValue")) for _, actions in block["do"] for a in actions if a.get("hydAction") == "Set Dynamic Placeable State"), None)
            if old and new:
                after[old] = new
        count, state, number = {}, next((s for s in after if s not in after.values()), None), 1
        while state and state not in count:
            count[state], state, number = number, after.get(state), number + 1
        return count

    def steps_of(self, enemy: str) -> Iterable[tuple[dict[str, Any], dict[str, Any]]]:
        """Phase changes of one enemy with their cause."""
        for change in self.changes:
            for step in change["steps"]:
                if step["kind"] == "phase" and enemy in self.owner.get(step["script"], []):
                    yield change, step

    def gates(self, enemy: dict[str, Any]) -> list[dict[str, Any]]:
        """Moments after which some abilities stay locked: an ability on the enemy itself whose effects carry the tags that
        other abilities wait for. Tag -> seconds."""
        waits = {tag for row in enemy["abilities"] for tag in self.waits_for(row["fqn"])["tags"]}
        found = []
        for change in self.changes:
            for step in change["steps"]:
                if step["kind"] != "use" or not self._on(step, enemy["id"]):
                    continue
                locks = {tag: self.timed(effect, []) for effect in self.payload(step["ability"]).get("effects") or [] if effect.get("entry")
                         for tag in effect.get("tags") or [] if tag in waits and effect.get("duration")}
                if locks:
                    row = {"why": change["why"], "enemy": change.get("enemy"), "ability": change.get("ability"), "early": bool(step.get("early")),
                           "from": step.get("early"), "at": step["at"], "locks": locks, "gate": step["ability"]}
                    if not any(o["gate"] == row["gate"] and o["why"] == row["why"] and o["early"] == row["early"] for o in found):
                        found.append(row)
        return found

    def _on(self, step: dict[str, Any], enemy: str) -> bool:
        """Whether a script of this enemy used the ability: the last script on the way there."""
        last = next((p[0] for p in reversed(step["path"]) if isinstance(p, tuple) and len(p) == 2), None)
        return enemy in self.owner.get(last, [])

    def waits_for(self, fqn: str) -> dict[str, Any]:
        """What an ability needs before it can be used."""
        _, rest = self.allowed(fqn, self.payload(fqn).get("conditions"))
        return {"tags": [t for c in rest if c["type"] == "has_effect" and c.get("negated") and c.get("actor") == "caster" for t in c.get("tags") or []],
                "not_during": [c["ability_spec"] for c in rest if c["type"] == "has_effect" and c.get("negated") and c.get("actor") == "caster" and c.get("ability_spec")],
                "health": [(c["comparison"], c["floats"]["health_percent"]) for c in rest if c["type"] == "if_health"]}

    def name(self, fqn: str) -> str:
        text = html.unescape(self.payload(fqn).get("name") or "").strip()
        return text or words(fqn.rsplit(".", 1)[1])

    def ability(self, enemy: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
        payload, stats = self.payload(row["fqn"]), self.stats(enemy)
        change = sum(amount for stat, tags, amount in stats if stat == COOLDOWN and tags & {row["fqn"], *(payload.get("tags") or [])})
        steps = next((c["steps"] for c in self.changes if c["why"] == "use" and c["ability"] == row["fqn"] and c["enemy"] == enemy["id"]), [])
        spawned = list(dict.fromkeys(who for step in steps if step["kind"] == "spawn" for who in step["people"]))
        return {**row, "spawns": spawned, "unnamed": any(step["kind"] == "spawn" and not step["people"] for step in steps),
                "away": self._away(row["fqn"], stats, spawned), "name": self.name(row["fqn"]), "named": bool(payload.get("name")), "icon": payload.get("icon"),
                "cooldown": round((payload.get("cooldown") or 0) + change, 2), "time": payload.get("activation"),
                "range": payload.get("max_range"), "needs": self.waits_for(row["fqn"]),
                "hits": (hits := self._hits(row["fqn"], steps)),
                **({"gives": [], "immune": []} if hits or spawned else self._gives(row["fqn"])),
                "phases_set": sorted({step["phase"] for step in steps if step["kind"] == "phase" and not step.get("early")})}

    def _hits(self, fqn: str, steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """How an attack hits, also through the abilities it sets off, like the explosion of a grenade. Each kind once per name."""
        found: list[dict[str, Any]] = []
        for ability in dict.fromkeys([fqn, *(step["ability"] for step in steps if step["kind"] == "use" and not step.get("early"))]):
            for part, kinds in attack_parts(self.payload(ability)):
                for kind in kinds:
                    hit = {"part": part, **{k: v for k, v in kind.items() if k != "tags"}}
                    if hit not in found:
                        found.append(hit)
        return found

    def _gives(self, fqn: str) -> dict[str, Any]:
        """What a move without damage gives and does, also through the abilities it sets off."""
        from extractor.viewer_story import gives  # that module builds on this one
        return self._keep("gives", (self.mode, fqn), lambda: gives(self.data, fqn, self.mode, self.cache))

    def _away(self, fqn: str, stats: Any, spawned: list[str]) -> dict[str, Any] | None:
        """An effect of the ability that makes its user immune to all damage: for how long at most, and what ends it early."""
        for effect in self.payload(fqn).get("effects") or []:
            kinds = {a["action_type"]: a for b in effect.get("branches") or [] if any(t["trigger"] in NOW for t in b.get("triggers") or []) for a in b.get("actions") or []}
            shield = kinds.get("grant_immunity")
            if not shield or shield.get("tags") or (shield.get("ints") or {}).get("ability_spec"):
                continue
            ends = []
            for change in self.changes:
                here = change["why"] in ("death", "group") and any(
                    step["kind"] == "ends" and (set(step["tags"]) & set(effect.get("tags") or []) or step["ability"] == fqn) for step in change["steps"])
                people = self.groups[change["group"]]["people"] if change["why"] == "group" else [change.get("enemy")]
                if here and (not spawned or set(people) & set(spawned)):
                    users = sorted({e for e in self.owner.get(change["script"], []) if e in spawned}) if change["why"] == "death" else people
                    ends.append({"why": change["why"], "script": change["script"], "users": users or [change["enemy"]]})
            return {"seconds": self.timed(effect, stats) or None, "hidden": "become_stealthed" in kinds,
                    "ends": [e for i, e in enumerate(ends) if e not in ends[:i]]}
        return None

    def starts(self) -> list[dict[str, Any]]:
        """Which death brings which enemy into the fight: it reaches a script of that enemy, which then does something."""
        found = []
        for change in self.changes:
            if change["why"] not in ("death", "group"):
                continue
            for step in change["steps"]:
                if step["kind"] == "event" and step["event"].lower() not in ("on death", "on enter combat"):
                    acts = [s for s in change["steps"] if s["kind"] in ("use", "phase", "spawn") and not s.get("early") and s["path"][:len(step["path"])] == step["path"]]
                    for enemy in self.owner.get(step["script"], []):
                        row = {"why": change["why"], "enemy": change.get("enemy"), "group": change.get("group"), "count": change.get("count"), "starts": enemy,
                               "phase": next((s["phase"] for s in acts if s["kind"] == "phase"), None),
                               "uses": [s["ability"] for s in acts if s["kind"] == "use"][:1]}
                        if acts and enemy != change.get("enemy") and row not in found:
                            found.append(row)
        return found

    def timers(self, enemy: dict[str, Any]) -> list[dict[str, Any]]:
        """Clocks that start with combat and then turn something on, like an enrage."""
        found, stats = [], self.stats(enemy)
        for row in enemy["abilities"]:
            payload = self.payload(row["fqn"])
            effects = {e["number"]: e for e in payload.get("effects") or []}
            for effect in effects.values():
                for branch in effect.get("branches") or []:
                    if payload.get("type") != "passive" or not effect.get("entry") or not any(t["trigger"] == "on_enter_combat" for t in branch.get("triggers") or []):
                        continue
                    if self.allowed(row["fqn"], branch.get("conditions"))[0] is False:
                        continue
                    for action in branch.get("actions") or []:
                        clock = effects.get(action.get("effect")) if action["action_type"] == "call_effect" else None
                        ends = [a for b in (clock or {}).get("branches") or [] if any(t["trigger"] in AT_END for t in b.get("triggers") or []) for a in b.get("actions") or []]
                        if clock and clock.get("duration") and ends:
                            does = [a for e in ends if e["action_type"] == "call_effect" for b in effects[e["effect"]].get("branches") or [] for a in b.get("actions") or []]
                            damage = next((a["amount_max"] for a in does if a.get("stat") == "STAT_cbt_damage_done_modifier_percentage"), None)
                            found.append({"name": self.name(row["fqn"]), "fqn": row["fqn"], "seconds": self.timed(clock, stats), "damage": damage})
        return found

    # ---------- in order, for the page ----------

    def people(self, idents: Iterable[str]) -> list[dict[str, Any]]:
        """Names of enemies. Several can share one: then the rest of the path tells them apart ("Force Lightning")."""
        found: dict[str, list[str]] = {}
        for ident in idents:
            enemy = self.by_fqn.get(ident)
            if enemy is None:
                continue
            own = words(ident.rsplit(".", 1)[1])
            name = enemy["name"] or own
            same = sum(1 for other in self.enemies if other["name"] == enemy["name"]) > 1
            rest = " ".join(w for w in own.split() if w.lower() not in name.lower().split()) if same else ""
            found.setdefault(name, []).append(rest)
        return [{"name": name, "which": [r for r in rest if r]} for name, rest in found.items()]

    def rows(self, enemy: dict[str, Any], phase: int | None = None) -> tuple[list[dict[str, Any]], list[str]]:
        """Abilities an enemy can use in a phase, the one it prefers first; and the names of those without a visible effect."""
        shown, rest = [], []
        for row in sorted(enemy["abilities"], key=lambda r: (-r["priority"], r["fqn"])):
            if not row["priority"] or (phase is not None and not {0, phase} & set(row["phases"])):
                continue
            if self.allowed(row["fqn"], self.payload(row["fqn"]).get("conditions"))[0] is False:
                continue
            found = self.ability(enemy, row)
            if found["named"] or found["hits"] or found["spawns"] or found["unnamed"] or found["away"]:
                shown.append(found)
            else:
                rest.append(found["name"])
        return shown, rest

    def _table(self, idents: list[str], phase: int | None = None) -> dict[str, Any]:
        enemy = self.by_fqn[idents[0]]
        rows, _ = self.rows(enemy, phase)
        gates, listed = [], {row["fqn"] for row in rows}
        for gate in self.gates(enemy):
            if gate["early"] or (gate["why"] == "use" and gate["ability"] not in listed):
                continue
            after = self.name(gate["ability"]) if gate["why"] == "use" else None
            waits = {row["fqn"]: max((gate["locks"][t] for t in row["needs"]["tags"] if t in gate["locks"]), default=None) for row in rows}
            if any(waits.values()):
                gates.append({"after": after, "at": 0 if after else gate["at"], "waits": waits})
        out = []
        for row in rows:
            away = row["away"] and {**row["away"], "ends": [
                {"group": e["why"] == "group", "script": words(e["script"].rsplit(".", 1)[1].removeprefix("inst_")),
                 "people": self.people(e["users"])} for e in row["away"]["ends"]]}
            out.append({"fqn": row["fqn"], "name": row["name"], "named": row["named"], "icon": row["icon"], "cooldown": row["cooldown"], "time": row["time"],
                        "hits": row["hits"], "gives": row["gives"], "immune": row["immune"], "spawns": self.people(row["spawns"]), "unnamed": row["unnamed"], "away": away, "phases": row["phases"]})
        return {"who": self.people(idents), "rows": out, "gates": sorted(gates, key=lambda g: g["after"] or ""),
                "timers": self.timers(enemy)}

    def _alike(self, idents: Iterable[str]) -> list[list[str]]:
        """Enemies with the same abilities together."""
        found: dict[Any, list[str]] = {}
        for ident in idents:
            found.setdefault(tuple(sorted((r["fqn"], r["priority"]) for r in self.by_fqn[ident]["abilities"] if r["priority"])), []).append(ident)
        return list(found.values())

    # ---------- why a phase starts ----------

    def _links(self) -> dict[tuple, list[tuple[tuple, dict[str, Any]]]]:
        """Backwards: thing -> what sets it off, with the facts on the way. Things are ("ability", fqn), ("effect", fqn, number),
        ("event", script, event) and ("phase", number, who may change to it)."""
        into: dict[tuple, list[tuple[tuple, dict[str, Any]]]] = {}
        todo, done = deque(self.known()), set()
        holders: dict[str, list[tuple]] = {}
        listens = []

        def add(target: tuple, source: tuple, facts: dict[str, Any]) -> None:
            into.setdefault(target, []).append((source, facts))

        def follow(fqn: Any) -> None:
            if isinstance(fqn, str) and fqn.startswith("abl.") and fqn not in done:
                todo.append(fqn)

        users = {}
        for enemy in self.enemies:
            for row in enemy["abilities"]:
                users.setdefault(row["fqn"], []).append(enemy)
        folders: dict[str, dict[str, None]] = {}
        for enemy in self.enemies:
            for row in enemy["abilities"]:
                folders.setdefault(row["fqn"].rsplit(".", 1)[0], {})[enemy["id"]] = None
        holds = lambda fqn: tuple(e["id"] for e in users.get(fqn, [])) or tuple(folders.get(fqn.rsplit(".", 1)[0], {}))
        for script in self.scripts:
            for event, blocks in self.script(script).items():
                for block in blocks:
                    allowed, left = self._script_allows(block)
                    if allowed is False:
                        continue
                    for wait, actions in block["do"]:
                        facts, here = {"delay": wait, **({"if": left} if left else {})}, ("event", script, event)
                        for action in actions:
                            what, value = action.get("hydAction"), str(action.get("hydValue") or "")
                            if what == "Set Attack Wave":
                                add(("phase", int(value), self.meant(script, action)), here, facts)
                            elif what in ("Use Ability", "Area Cast", "Execute Ability"):
                                add(("ability", value), here, facts)
                                follow(value)
                            elif what == "Execute Hydra Script" and ":" in value:
                                other, name = value.split(":", 1)
                                add(("event", other, "on custom:" + name.lower()), here, facts)
        while todo:
            fqn = todo.popleft()
            if fqn in done:
                continue
            done.add(fqn)
            self.user = [script for enemy in users.get(fqn, []) for script in enemy["scripts"]]
            effects = self.payload(fqn).get("effects") or []
            limits: dict[Any, list[float]] = {}
            for effect in effects:
                for branch in effect.get("branches") or []:
                    if self.allowed(fqn, branch.get("conditions"))[0] is not False:
                        for action in branch.get("actions") or []:
                            if action["action_type"] == "set_character_min_health" and (action.get("bools") or {}).get("is_percentage"):
                                limits.setdefault(action["ints"].get("trigger_sid"), []).append(round(100 * action["floats"]["amount"], 1))
            for effect in effects:
                me = ("effect", fqn, effect["number"])
                if effect.get("entry"):
                    add(me, ("ability", fqn), {})
                for tag in effect.get("tags") or []:
                    holders.setdefault(tag, []).append(me)
                for branch in effect.get("branches") or []:
                    allowed, rest = self.allowed(fqn, branch.get("conditions"))
                    if allowed is False:
                        continue
                    base: dict[str, Any] = {}
                    has = [tag for one in rest if one["type"] == "has_effect" and not one.get("negated") for tag in one.get("tags") or []]
                    if has:
                        base["has"] = has
                    for one in rest:
                        if one["type"] == "if_health" and not one.get("negated") and one.get("comparison") in ("lt", "lte") and one["floats"].get("health_percent"):
                            base["health"] = [round(one["floats"]["health_percent"], 1)]
                        elif one["type"] == "is_object" and not one.get("negated"):
                            base["only"] = [without_difficulty(n) for n in re.findall(r"npc\.[\w.]+", json.dumps(one.get("strings") or {}))]
                    for trigger in branch.get("triggers") or [{"trigger": "on_apply"}]:
                        name, facts, sources = trigger["trigger"], dict(base), [me]
                        if name == "on_minimum_health_reached":
                            facts["health"] = sorted(set(limits.get((trigger.get("ints") or {}).get("trigger_sid"), []))) or ["?"]
                        elif name in ("on_pre_death", "on_death"):
                            facts["dies"] = [e["id"] for e in users.get(fqn, [])]
                        elif name == "on_enter_combat":
                            facts["combat"] = True
                        elif name in AT_END:
                            facts["delay"] = self.timed(effect, [])
                        elif name == "on_tick":
                            facts["delay"] = round((effect.get("tick_interval") or 0) * int(trigger.get("tick_number") or 1), 2)
                        elif name == "on_effect_received" and trigger.get("tags"):
                            sources, facts["gets"] = [], trigger["tags"]
                        elif name not in NOW:
                            facts["trigger"] = name
                        for action in branch.get("actions") or []:
                            kind, ints, targets = action["action_type"], action.get("ints") or {}, []
                            if kind == "call_effect":
                                targets = [("effect", fqn, action["effect"])]
                            elif kind in ("execute_ability", "create_area_effect", "expanding_area_of_effect"):
                                other = ints.get("ability_spec") or action.get("ability")
                                follow(other)
                                targets = [("ability", other)]
                            elif kind == "execute_hydra_hook":
                                event = "on custom:" + str((action.get("strings") or {}).get("event_name")).lower()
                                targets = [("event", self._script_for(effect, event, ()), event)]
                            elif kind == "set_attack_wave":
                                targets = [("phase", int(ints.get("attack_wave") or 0), holds(fqn))]
                            for target in targets:
                                for source in sources:
                                    add(target, source, facts)
                                if not sources:
                                    listens.append((target, trigger["tags"], facts))
        for target, tags, facts in listens:
            for source in dict.fromkeys(source for tag in tags for source in holders.get(tag, [])):
                add(target, source, facts)
        self.user = []
        return into

    def causes(self, enemy: dict[str, Any], phase: int) -> list[dict[str, Any]]:
        """What leads to a phase of an enemy, the nearest cause of every way there."""
        into, start, found = self.links, [], []
        others = [e["id"] for e in self.enemies if e["id"] != enemy["id"] and any(phase in row["phases"] for row in e["abilities"])]
        for target in into:
            if target[0] == "phase" and target[1] == phase and (enemy["id"] in target[2] or (not target[2] and not others)):
                start.append(target)
        todo, seen = deque((target, {}) for target in start), set(start)
        while todo:
            target, known = todo.popleft()
            for source, facts in into.get(target, []):
                if "only" in facts and facts["only"] and enemy["id"] not in facts["only"]:
                    continue
                now = {**known, **{k: v for k, v in facts.items() if k in ("health", "dies", "combat", "trigger") or k in ("gets", "has") and k not in known}, "delay": round(known.get("delay", 0) + facts.get("delay", 0), 2)}
                if "gets" in facts and "gets" not in known:
                    found.append({"gets": facts["gets"], "has": now.get("has") or [], "delay": now["delay"]})
                if now.get("health") or now.get("dies") or now.get("combat"):
                    found.append(now)
                    continue
                if source[0] == "event" and not source[2].startswith("on custom:"):
                    groups = [fqn for fqn, group in self.groups.items() if group["script"] == source[1]]
                    found.append({**now, "event": source[2], "script": source[1], "owners": self.owner.get(source[1], []), "groups": groups})
                    continue
                if source[0] == "ability":
                    users = [(e, row) for e in self.enemies for row in e["abilities"] if row["fqn"] == source[1]]
                    active = [(e, row) for e, row in users if row["priority"] and self.payload(source[1]).get("type") != "passive"]
                    if active:
                        found.append({**now, "uses": source[1], "users": [e["id"] for e, _ in active], "during": active[0][1]["phases"],
                                      "limit": [h for h in self.waits_for(source[1])["health"] if h[0] in ("lt", "lte")]})
                        continue
                    if users or source not in into:
                        found.append({**now, "always": source[1]})
                        continue
                if source not in seen:
                    seen.add(source)
                    todo.append((source, now))
        return [one for i, one in enumerate(found) if one not in found[:i]]

    # ---------- the answer for the page ----------

    def told(self, enemy: dict[str, Any], phase: int) -> list[dict[str, Any]]:
        """The causes of a phase as the page says them. What the files only call an event of a script is left out."""
        found = []
        for cause in self.causes(enemy, phase):
            row: dict[str, Any] | None = None
            # The start of combat only switches on a passive that waits for an effect: that effect is what starts the phase.
            waits = cause.get("gets") and not {"uses", "health", "dies"} & set(cause) and (cause.get("combat") or cause.get("event") in {None, *STARTS})
            if waits and (names := self.seen_as(cause["gets"])):
                row = {"kind": "gets", "names": names, "has": self.seen_as(cause.get("has") or [])}
            elif cause.get("health"):
                row = {"kind": "health", "at": [h for h in cause["health"] if h != "?"]}
            elif cause.get("dies"):
                row = {"kind": "death", "who": self.people(cause["dies"])}
            elif cause.get("combat") or cause.get("event") in STARTS:
                row = {"kind": "start"}
            elif cause.get("event") == "on death":
                row = {"kind": "death", "who": self.people(cause["owners"] or [who for group in cause["groups"] for who in self.groups[group]["people"]])}
            elif cause.get("uses") and cause["during"] != [phase]:
                other = [who for who in cause["users"] if who != enemy["id"]]
                row = {"kind": "use", "ability": self.name(cause["uses"]), "named": bool(self.payload(cause["uses"]).get("name")), "fqn": cause["uses"], "at": [h for _, h in cause["limit"]],
                       "who": self.people(other) if enemy["id"] not in cause["users"] else [], "during": cause["during"]}
            if row and (row["kind"] != "death" or row["who"]) and (row["kind"] != "health" or row["at"]):
                found.append({**row, "after": cause["delay"]})
        if any(row["kind"] != "gets" for row in found):  # an effect it gets is only said when nothing nearer to a player is known
            found = [row for row in found if row["kind"] != "gets"]
        found.sort(key=lambda row: (("start", "health", "death", "use", "gets").index(row["kind"]), row["after"]))
        return [row for i, row in enumerate(found) if not any({**row, "after": 0} == {**o, "after": 0} for o in found[:i])]

    def seen_as(self, tags: list[str]) -> list[str]:
        """Names of the fight's effects with one of these tags."""
        found = []
        for fqn in self.known():
            for effect in self.payload(fqn).get("effects") or []:
                name = html.unescape(effect.get("name") or "").strip()
                if set(tags) & set(effect.get("tags") or []) and name and not name[0].islower() and not re.search(r"_\d+$", name) and "HIDDEN" not in name.upper():
                    found.append(name)
        return list(dict.fromkeys(found))

    @staticmethod
    def _in_order(phases: dict[int, list[dict[str, Any]]]) -> list[int]:
        """The start first, then by falling health; a phase that follows an attack comes after the phase of that attack.
        Without any of these a phase keeps the place of its number."""
        place: dict[int, float] = {}
        for number, causes in phases.items():
            first = causes[0] if causes else None
            if first and first["kind"] == "start":
                place[number] = min(first["after"], 1000) / 1000
            else:
                health = [h for cause in causes for h in cause.get("at") or []]
                if health:
                    place[number] = 101 - max(health)
        for _ in phases:
            for number, causes in phases.items():
                if number not in place:
                    before = [place[p] for cause in causes if cause["kind"] == "use" for p in cause["during"] if p in place and p != number]
                    if before:
                        place[number] = min(before) + 0.01
        for number in sorted(phases):
            if number not in place:
                place[number] = max((place[p] for p in phases if p in place and p < number), default=0) + 0.001
        return sorted(phases, key=lambda number: (place[number], number))

    def page(self) -> list[dict[str, Any]]:
        """Every enemy with its phases, what starts them, and its attacks in the order it prefers them. Bosses first."""
        joins: dict[str, list[dict[str, Any]]] = {}
        for row in self.starts():
            dead = self.groups[row["group"]]["people"] if row["why"] == "group" else [row["enemy"]]
            said = {"count": row["count"], "who": self.people(dead)}
            if said["who"] and said not in joins.setdefault(row["starts"], []):
                joins[row["starts"]].append(said)
        found = []
        for same in self._alike(e["id"] for e in self.enemies):
            enemy, table = self.by_fqn[same[0]], self._table(same)
            if not table["rows"]:
                continue
            shown = {p for row in table["rows"] for p in row["phases"]} - {0}
            numbers = sorted(shown | {p for row in enemy["abilities"] if row["priority"] for p in row["phases"]} - {0})
            phases = {number: causes for number in numbers if (causes := self.told(enemy, number)) or number in shown}
            found.append({**table, "boss": enemy["rank"] == 2, "phases": [{"phase": n, "causes": phases[n]} for n in self._in_order(phases)],
                          "joins": joins.get(same[0], [])})
        return sorted(found, key=lambda e: (not e["boss"], -len(e["phases"]), -len(e["rows"])))


def fight_plan(data: "ViewerData", key: str, modes: list[str], cache: dict[Any, Any]) -> dict[str, Any]:
    """The plans of a fight, each once, and which one every mode uses."""
    plans: list[Any] = []
    of = {}
    for mode in modes:
        plan = Plan(data, key, mode, cache).page()
        if plan not in plans:
            plans.append(plan)
        of[mode] = plans.index(plan)
    return {"plans": plans, "of": of}
