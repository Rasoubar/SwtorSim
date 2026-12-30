"""Pyodide WebAssembly Bridge for SwtorSim.

Provides a single dispatch interface for JavaScript Web Workers to interact
with SwtorSim's simulation engine, rotation builder, and web API functions without an HTTP server.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable

# Ensure SwtorSim root is in sys.path
SWTORSIM_ROOT = Path(__file__).resolve().parents[2]
if str(SWTORSIM_ROOT) not in sys.path:
    sys.path.insert(0, str(SWTORSIM_ROOT))

from src.swtorsim.config_load import load_json_file
from src.swtorsim.run_config import custom_rotation_rel_dir
from src.swtorsim.web_gui import (
    aggregate_batch_slices,
    execute_simulation_from_payload,
    execute_simulation_slice,
    get_class_gear_options,
    get_simulation_progress,
    get_simulator_catalog,
    load_run_config_bundle,
    preview_character_stats,
    set_simulation_progress_callback,
)
from src.swtorsim.rotation_builder import (
    _resolve_workspace_path,
    build_rotation_file_data,
    discover_loadout_catalog,
    get_workspace_catalog,
    load_builder_run_config,
    normalize_default_lead,
    normalize_pre_combat_steps,
    normalize_pull_gate,
    normalize_blocks,
    normalize_weave_steps,
    normalize_rotation_steps,
    run_dry_run_preview,
)


def register_js_progress_callback(callback_fn: Callable[..., Any]) -> None:
    """Binds a JavaScript callback function to simulation progress events."""
    def _adapter(running: bool, mode: str, completed: int, total: int, pct: float) -> None:
        try:
            callback_fn(bool(running), str(mode), int(completed), int(total), float(pct))
        except Exception:
            pass

    set_simulation_progress_callback(_adapter)


def dispatch(action: str, payload_json: str = "{}") -> str:
    """Dispatches a worker action and returns a JSON-serialized result."""
    try:
        data = json.loads(payload_json) if payload_json else {}
        result: Any = None

        if action == "GET_CATALOG":
            env = data.get("env", "live")
            result = get_simulator_catalog(env=env)

        elif action == "GET_BUILDER_CATALOG":
            env = data.get("env", "live")
            result = get_workspace_catalog(env=env)

        elif action == "GET_CLASS_GEAR":
            spec_path = data.get("spec_path", "")
            env = data.get("env", "live")
            result = get_class_gear_options(spec_path, env=env)

        elif action == "GET_BUILD_STATS":
            rel_path = data.get("path", "")
            target_file = _resolve_workspace_path(rel_path)
            if not target_file.is_file():
                return json.dumps({"error": f"Build file not found: {rel_path}"}, ensure_ascii=False)
            # Same shape as the native /api/build_stats route: the raw build JSON (Force-Tech Power kept).
            result = {
                "path": rel_path,
                "stats": load_json_file(str(target_file)),
            }

        elif action == "LOAD_RUN_CONFIG":
            rel_path = data.get("path", "")
            env = data.get("env", "live")
            result = load_run_config_bundle(rel_path, env=env)

        elif action == "LOAD_BUILDER_RUN_CONFIG":
            rel_path = data.get("path", "")
            try:
                result = load_builder_run_config(rel_path)
            except FileNotFoundError as exc:
                return json.dumps({"error": str(exc)}, ensure_ascii=False)

        elif action == "LOAD_ROTATION":
            rel_path = data.get("path", "")
            if not rel_path:
                return json.dumps({"error": "Missing 'path' parameter."}, ensure_ascii=False)
            target_file = _resolve_workspace_path(rel_path)
            if not target_file.is_file():
                return json.dumps({"error": f"Rotation file not found: {rel_path}"}, ensure_ascii=False)
            raw_data = load_json_file(str(target_file))
            steps, warnings = normalize_rotation_steps(raw_data)
            blocks, block_warnings = normalize_blocks(raw_data)
            result = {
                "path": rel_path,
                "filename": target_file.name,
                "steps": steps,
                "pre_combat": normalize_pre_combat_steps(raw_data),
                "weave": normalize_weave_steps(raw_data),
                "blocks": blocks,
                **normalize_pull_gate(raw_data),
                **normalize_default_lead(raw_data),
                "warnings": warnings + block_warnings,
            }

        elif action == "DISCOVER_LOADOUT":
            spec_path = data.get("spec_path", "")
            choices = data.get("choices") or {}
            tactical_fqn = data.get("tactical_fqn", "")
            legendary_fqns = data.get("legendary_fqns", [])
            relic_fqns = data.get("relic_fqns", [])
            env = data.get("env", "live")
            if not spec_path:
                return json.dumps({"error": "spec_path is required."}, ensure_ascii=False)
            result = discover_loadout_catalog(
                spec_path=spec_path,
                choices=choices,
                tactical_fqn=tactical_fqn,
                legendary_fqns=legendary_fqns,
                relic_fqns=relic_fqns,
                env=env,
            )

        elif action == "RUN_ROTATION_PREVIEW":
            result = run_dry_run_preview(data)

        elif action == "FORMAT_ROTATION":
            # Rotation file contents exactly as SAVE_ROTATION / the native server would write them, without
            # touching a filesystem (the browser build keeps custom files in localStorage).
            steps = data.get("steps")
            if not isinstance(steps, list):
                return json.dumps({"error": "steps must be a list."}, ensure_ascii=False)
            file_data = build_rotation_file_data(
                steps, data.get("pre_combat"), data.get("pull_conditions"), data.get("pull_max_wait"),
                weave=data.get("weave"), default_lead_time=data.get("default_lead_time"),
                blocks=data.get("blocks"),
            )
            result = {"ok": True, "content": json.dumps(file_data, indent=4, ensure_ascii=False)}

        elif action == "SAVE_ROTATION":
            class_folder = str(data.get("class_folder") or "assassin").strip().lower()
            spec_folder = str(data.get("spec_folder") or "hatred").strip().lower()
            filename = str(data.get("filename") or "StandardRotation.json").strip()
            steps = data.get("steps")
            if not isinstance(steps, list):
                return json.dumps({"error": "steps must be a list."}, ensure_ascii=False)
            if not filename.endswith(".json"):
                filename += ".json"
            filename = Path(filename).name
            # Same as the native server: saves go to the custom folder, never over a pre-set.
            target_dir = SWTORSIM_ROOT / custom_rotation_rel_dir(class_folder, spec_folder)
            target_dir.mkdir(parents=True, exist_ok=True)
            full_path = target_dir / filename
            file_data = build_rotation_file_data(
                steps, data.get("pre_combat"), data.get("pull_conditions"), data.get("pull_max_wait"),
                weave=data.get("weave"), default_lead_time=data.get("default_lead_time"),
                blocks=data.get("blocks"),
            )
            formatted =json.dumps(file_data, indent=4, ensure_ascii=False)
            formatted_crlf = formatted.replace("\r\n", "\n").replace("\n", "\r\n") + "\r\n"
            full_path.write_bytes(formatted_crlf.encode("utf-8"))
            rel_saved = full_path.relative_to(SWTORSIM_ROOT).as_posix()
            result = {"ok": True, "path": rel_saved, "filename": filename}

        elif action == "MIRROR_ROTATION":
            from src.swtorsim.rotation_builder import mirror_and_save_rotation
            result = mirror_and_save_rotation(data, root=SWTORSIM_ROOT)
            if not data.get("suggest_only") and result.get("path"):
                saved_file = SWTORSIM_ROOT / result["path"]
                if saved_file.is_file():
                    result["content"] = saved_file.read_text(encoding="utf-8")

        elif action == "MIRROR_RUN_CONFIG":
            from src.swtorsim.web_gui import mirror_and_save_run_config
            result = mirror_and_save_run_config(data, root=SWTORSIM_ROOT)
            if not data.get("suggest_only"):
                if result.get("path"):
                    cfg_file = SWTORSIM_ROOT / result["path"]
                    if cfg_file.is_file():
                        result["content"] = cfg_file.read_text(encoding="utf-8")
                if result.get("rotation_path"):
                    rot_file = SWTORSIM_ROOT / result["rotation_path"]
                    if rot_file.is_file():
                        result["rotation_content"] = rot_file.read_text(encoding="utf-8")

        elif action == "PREVIEW_STATS":
            result = preview_character_stats(data)

        elif action == "SIMULATE":
            result = execute_simulation_from_payload(data)

        elif action == "SIMULATE_SLICE":
            result = execute_simulation_slice(data)

        elif action == "AGGREGATE_BATCH":
            result = aggregate_batch_slices(data)

        elif action == "GET_PROGRESS":
            result = get_simulation_progress()

        elif action.startswith("DEBUG_"):
            # Web debugger (src/swtorsim/debug); imported only when used so the other pages start as before.
            from src.swtorsim.debug.debug_bridge import dispatch as debug_dispatch
            result = debug_dispatch(action, data)

        else:
            return json.dumps({"error": f"Unknown action: {action}"}, ensure_ascii=False)

        return json.dumps(result, ensure_ascii=False)

    except Exception as exc:
        import traceback
        traceback.print_exc()
        return json.dumps({"error": str(exc), "traceback": traceback.format_exc()}, ensure_ascii=False)
