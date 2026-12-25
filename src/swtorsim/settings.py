"""Global simulation settings and engine feature toggles."""

import json
from pathlib import Path

DEFAULT_GAME_PATCH: str = "8.0"

ENABLE_STEM_MATCHING: bool = False
# Always on [log]: distance-based projectiles land after distance / (speed x 10). There is no run-config or UI option for it;
# set_projectile_flight_time stays only as a developer switch (tests, tools/ability_sheet.py).
ENABLE_PROJECTILE_FLIGHT_TIME: bool = True
ENABLE_FRAME_TIMING: bool = True
# On [log]: another ability may end a channel one server step early, last tick included (docs/engine_mechanics.md 6.6).
ENABLE_CHANNEL_EARLY_END: bool = True
# Seconds before an ability unlocked while the player is already free to act can be cast [log] (unlocks.py).
UNLOCK_DELAY: float = 0.2
DEFAULT_COMBAT_DISTANCE: float = 30.0
DEFAULT_DISCIPLINE_FQN: str | None = None
IN_FLASHPOINT_OPERATION: bool = True
DATA_ENVIRONMENT: str = "live"


def set_data_environment(env: str) -> None:
    """Configures the active data environment ('live' or 'pts')."""
    global DATA_ENVIRONMENT
    DATA_ENVIRONMENT = "pts" if str(env).lower().strip() == "pts" else "live"


def get_data_environment() -> str:
    """Returns the active data environment ('live' or 'pts')."""
    return DATA_ENVIRONMENT


def is_pts_environment() -> bool:
    """Returns True if the active environment is PTS."""
    return DATA_ENVIRONMENT == "pts"


def get_extractor_data_dir(env: str | None = None) -> Path:
    """Returns Path to the extractor directory for the requested or active environment."""
    selected = (env if env is not None else DATA_ENVIRONMENT).lower().strip()
    if selected == "pts":
        return Path("data/extractor/pts")
    return Path("data/extractor/live")


def get_game_patch(env: str | None = None) -> str:
    """Returns the game patch label (e.g. '8.0') from data/extractor/<env>/patch.json, else DEFAULT_GAME_PATCH."""
    patch_file = get_extractor_data_dir(env) / "patch.json"
    if patch_file.is_file():
        try:
            data = json.loads(patch_file.read_text(encoding="utf-8"))
            val = str(data.get("patch") or "").strip()
            if val:
                return val
        except (OSError, ValueError, TypeError):
            pass
    return DEFAULT_GAME_PATCH


def stamp_game_patch(html: str, patch: str | None = None) -> str:
    """Replaces the default 'Patch 8.0' header subtitle with the active patch label."""
    label = (patch or get_game_patch()).strip() or DEFAULT_GAME_PATCH
    return (
        html.replace('title="Game Patch 8.0">Patch 8.0<', f'title="Game Patch {label}">Patch {label}<')
        .replace('title="Game Patch 8.0"', f'title="Game Patch {label}"')
    )


def set_stem_matching(enabled: bool) -> None:
    """Configures whether ability stem matching (e.g. matching 'assassinate' to 'assassinate_plus') is active."""
    global ENABLE_STEM_MATCHING
    ENABLE_STEM_MATCHING = bool(enabled)


def is_stem_matching_enabled() -> bool:
    """Returns True if stem matching is currently enabled."""
    return ENABLE_STEM_MATCHING


def set_projectile_flight_time(enabled: bool) -> None:
    """Configures whether projectile travel flight time delay is enabled."""
    global ENABLE_PROJECTILE_FLIGHT_TIME
    ENABLE_PROJECTILE_FLIGHT_TIME = bool(enabled)


def is_projectile_flight_time_enabled() -> bool:
    """Returns True if projectile travel flight time delay is enabled."""
    return ENABLE_PROJECTILE_FLIGHT_TIME


def set_frame_timing(enabled: bool) -> None:
    """Configures whether channel ticks, channel ends and same-time ordering follow the game's 0.1 s server frames."""
    global ENABLE_FRAME_TIMING
    ENABLE_FRAME_TIMING = bool(enabled)


def is_frame_timing_enabled() -> bool:
    """Returns True if the 0.1 s server-frame timing is enabled (see docs/engine_mechanics.md)."""
    return ENABLE_FRAME_TIMING


def set_channel_early_end(enabled: bool) -> None:
    """Configures whether another ability may end a channel one server frame early (a recast of the same one never does)."""
    global ENABLE_CHANNEL_EARLY_END
    ENABLE_CHANNEL_EARLY_END = bool(enabled)


def is_channel_early_end_enabled() -> bool:
    """Returns True if another ability may end a channel early (needs frame timing)."""
    return ENABLE_CHANNEL_EARLY_END


def set_unlock_delay(seconds: float) -> None:
    """Sets the wait before an ability unlocked while the player is free to act can be cast (0 turns it off)."""
    global UNLOCK_DELAY
    UNLOCK_DELAY = max(0.0, float(seconds))


def get_unlock_delay() -> float:
    """Returns the surprise-unlock wait in seconds (see unlocks.py)."""
    return UNLOCK_DELAY


def set_default_combat_distance(distance: float) -> None:
    """Sets default combat distance in meters between caster and target."""
    global DEFAULT_COMBAT_DISTANCE
    DEFAULT_COMBAT_DISTANCE = float(distance)


def get_default_combat_distance() -> float:
    """Returns default combat distance in meters."""
    return DEFAULT_COMBAT_DISTANCE


def set_default_discipline(discipline_fqn: str | None) -> None:
    """Sets the run's discipline FQN (dis.<class>.<discipline>), read by new Player objects."""
    global DEFAULT_DISCIPLINE_FQN
    DEFAULT_DISCIPLINE_FQN = discipline_fqn or None


def get_default_discipline() -> str | None:
    """Returns the run's discipline FQN, or None when no run config set one."""
    return DEFAULT_DISCIPLINE_FQN


def set_in_flashpoint_operation(enabled: bool) -> None:
    """Configures whether the simulation environment is an Operation/Flashpoint encounter."""
    global IN_FLASHPOINT_OPERATION
    IN_FLASHPOINT_OPERATION = bool(enabled)


def is_in_flashpoint_operation() -> bool:
    """Returns True if the current simulation environment is an Operation/Flashpoint encounter."""
    return IN_FLASHPOINT_OPERATION


def snapshot_engine_settings() -> dict:
    """Returns a picklable copy of every engine toggle, for forwarding to spawned worker processes."""
    return {
        "enable_stem_matching": ENABLE_STEM_MATCHING,
        "enable_projectile_flight_time": ENABLE_PROJECTILE_FLIGHT_TIME,
        "enable_frame_timing": ENABLE_FRAME_TIMING,
        "enable_channel_early_end": ENABLE_CHANNEL_EARLY_END,
        "unlock_delay": UNLOCK_DELAY,
        "combat_distance": DEFAULT_COMBAT_DISTANCE,
        "discipline_fqn": DEFAULT_DISCIPLINE_FQN,
        "in_flashpoint_operation": IN_FLASHPOINT_OPERATION,
        "environment": DATA_ENVIRONMENT,
    }


def apply_engine_settings(snapshot: dict) -> None:
    """Applies a snapshot from snapshot_engine_settings() in the current (worker) process."""
    set_stem_matching(snapshot["enable_stem_matching"])
    set_projectile_flight_time(snapshot["enable_projectile_flight_time"])
    set_frame_timing(snapshot.get("enable_frame_timing", True))
    set_channel_early_end(snapshot.get("enable_channel_early_end", True))
    set_unlock_delay(snapshot.get("unlock_delay", 0.2))
    set_default_combat_distance(snapshot["combat_distance"])
    set_default_discipline(snapshot.get("discipline_fqn"))
    set_in_flashpoint_operation(snapshot["in_flashpoint_operation"])
    set_data_environment(snapshot["environment"])
