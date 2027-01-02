"""Rocko Game Studio's Tier 2 Python tool entrypoint."""

import importlib.machinery
import importlib.util
import json
import sqlite3
import sys
import types
import uuid
from pathlib import Path


class _AppSourceLoader(importlib.machinery.SourceFileLoader):
    def set_data(self, path, data, **kwargs):
        """Keep app-module imports read-only in the host copy."""


# The host can load main.py directly by path without adding src to sys.path.
_SRC = Path(__file__).resolve().parent
_PACKAGE = "_rocko_game_studio_" + str(abs(hash(_SRC)))
if _PACKAGE not in sys.modules:
    _package = types.ModuleType(_PACKAGE)
    _package.__path__ = [str(_SRC)]
    sys.modules[_PACKAGE] = _package
    for _name in ("storage", "engine", "bridges", "exports"):
        _qualified = f"{_PACKAGE}.{_name}"
        _loader = _AppSourceLoader(_qualified, str(_SRC / f"{_name}.py"))
        _spec = importlib.util.spec_from_loader(_qualified, _loader)
        _module = importlib.util.module_from_spec(_spec)
        sys.modules[_qualified] = _module
        _loader.exec_module(_module)

storage = sys.modules[f"{_PACKAGE}.storage"]
engine = sys.modules[f"{_PACKAGE}.engine"]
bridges = sys.modules[f"{_PACKAGE}.bridges"]
exports = sys.modules[f"{_PACKAGE}.exports"]
DB_PATH = storage.DB_PATH
VERSION = "0.4.0"
RESPONSE_BYTES = 36_000
MANIFEST = json.loads((_SRC.parent / "rocko-app.json").read_text(encoding="utf-8"))
SCHEMAS = {tool["name"]: tool["input_schema"] for tool in MANIFEST["tools"]}


def _argument(value, schema, field):
    kinds = {
        "string": lambda: isinstance(value, str), "integer": lambda: type(value) is int,
        "number": lambda: engine.number(value, -1e15, 1e15), "object": lambda: isinstance(value, dict),
        "array": lambda: isinstance(value, list), "boolean": lambda: type(value) is bool,
        "null": lambda: value is None,
    }
    accepted = schema["type"]
    if isinstance(accepted, str):
        accepted = [accepted]
    if not any(kinds[kind]() for kind in accepted):
        raise storage.invalid(f"Invalid type for {field}.")
    if "enum" in schema and value not in schema["enum"]:
        raise storage.invalid(f"Invalid value for {field}.")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            raise storage.invalid(f"{field} must be at least {schema['minimum']}.")
        if "maximum" in schema and value > schema["maximum"]:
            raise storage.invalid(f"{field} must be at most {schema['maximum']}.")
    if isinstance(value, dict) and schema.get("additionalProperties") is False:
        properties = schema["properties"]
        if value.keys() - properties.keys():
            raise storage.invalid(f"Unexpected argument in {field}.")
        if set(schema.get("required", [])) - value.keys():
            raise storage.invalid(f"Missing required argument in {field}.")
        for key, entry in value.items():
            _argument(entry, properties[key], key)


def _bounded(value, depth=0):
    if depth > 16:
        raise storage.invalid("JSON data is nested too deeply.")
    if isinstance(value, dict):
        if len(value) > 120 or any(not isinstance(key, str) or len(key) > 80 for key in value):
            raise storage.invalid("JSON object exceeds the key budget.")
        for item in value.values():
            _bounded(item, depth + 1)
    elif isinstance(value, list):
        if len(value) > 256:
            raise storage.invalid("JSON array exceeds the item budget.")
        for item in value:
            _bounded(item, depth + 1)
    elif type(value) is int and value.bit_length() > 63:
        raise storage.invalid("JSON integer is out of range.")


def _response(result):
    # Reserve space for the host's default JSON separators and ASCII encoding.
    if len(json.dumps(result, ensure_ascii=True, allow_nan=False).encode()) >= RESPONSE_BYTES:
        raise storage.StudioError(413, "response_size_limit", "Result exceeds the response size budget.")
    return result


def _db_path(context):
    if DB_PATH != storage.DB_PATH and "data_dir" not in context:
        return DB_PATH
    return storage.database_path(context)


def _data_dir(context):
    return _db_path(context).parent


def _project_result(project, **details):
    return {"project_id": project["project_id"], "revision": project["revision"], "project": project, **details}


def _project_list(arguments, context):
    offset, limit = arguments.get("offset", 0), arguments.get("limit", 30)
    if not 0 <= offset <= 1_000_000 or not 1 <= limit <= 50:
        raise storage.invalid("Use offset 0–1000000 and limit 1–50.")
    with storage.database(_db_path(context)) as conn:
        projects, more = storage.list_projects(conn, offset, limit)
    for item in projects:
        tpl = item.get("template")
        if tpl in engine.LEGACY_TEMPLATE_ALIASES:
            item["template"] = engine.LEGACY_TEMPLATE_ALIASES[tpl]
    result = {"projects": projects, "templates": engine.TEMPLATES}
    if more:
        result["next_offset"] = offset + limit
    return result


def _is_ui_actor(context, arguments=None):
    args = arguments if isinstance(arguments, dict) else {}
    actor = str(context.get("actor") or args.get("actor") or "").strip().lower()
    return actor in {"human", "ui", "user", "canvas", "canvas_ui", "web_ui"}


def _bump_host(context, tool, arguments=None):
    try:
        storage.bump_host_state_revision(
            context,
            fallback_data_dir=_data_dir(context),
            tool=tool,
            actor=str(context.get("actor") or (arguments or {}).get("actor") or ""),
        )
    except (sqlite3.Error, OSError, storage.StudioError) as err:
        print(f"rocko-game-studio: host state_revision bump skipped ({tool}): {err}", file=sys.stderr)


def _project_create(arguments, context):
    value = arguments.get("root", arguments.get("project_root", arguments.get("root_path")))
    root = storage.contained_path(value) if value is not None else None
    if root is not None:
        if storage.is_forbidden_export_root(root):
            raise storage.invalid("The project root must be a dedicated directory inside an allowed root.")
        try:
            with storage.directory(root):
                pass
        except OSError:
            raise storage.invalid("The project root must be an existing directory inside an allowed root.") from None
    name = engine.label(arguments["name"], "Project name")
    project_id = engine.identifier(arguments.get("project_id", uuid.uuid4().hex), "Project ID")
    mode = arguments.get("mode", arguments.get("dimension"))
    mode = mode.lower() if mode else None
    template = arguments.get("template", arguments.get("template_id", "threejs_3d" if mode == "3d" else "phaser_2d"))
    project = engine.new_project(project_id, name, template, root, mode)
    with storage.database(_db_path(context), write=True) as conn:
        storage.insert_project(conn, project)
        storage.bump_state_revision(conn)
    _bump_host(context, "project_create", arguments)
    return _project_result(project)


def _asset_import(project, arguments):
    value = arguments.get("path", arguments.get("source_path"))
    kind = arguments.get("kind", arguments.get("type"))
    asset_id = engine.identifier(arguments.get("asset_id", uuid.uuid4().hex), "Asset ID")
    license_name = engine.label(arguments.get("license", "NOASSERTION"), "Asset license", 100)
    if value is None:
        if kind not in {"sprite", "material", "procedural_sprite", "procedural_material"}:
            raise storage.invalid("Provide a linked file or a procedural sprite or material kind.")
        kind = kind.removeprefix("procedural_")
        procedural = arguments.get("procedural", arguments.get("parameters", {}))
        encoded = storage.json_text(procedural).encode()
        if len(encoded) > 2048:
            raise storage.StudioError(413, "asset_size_limit", "Procedural metadata exceeds 2048 bytes.")
        asset = {"id": asset_id, "asset_id": asset_id, "kind": kind, "media_type": "application/json",
                 "procedural": procedural, "size_bytes": len(encoded), "sha256": storage.digest(encoded),
                 "name": engine.label(arguments.get("name", asset_id), "Asset name"), "license": license_name}
    else:
        root = Path(project["root"]) if project.get("root") else None
        path = storage.contained_path(value, root)
        file_type = engine.ASSET_FORMATS.get(path.suffix.lower())
        if file_type is None:
            raise storage.invalid("Supported linked assets are GLB, OBJ, WAV, MIDI, PNG and JPEG.")
        payload = storage.asset_bytes(path)
        if not payload:
            raise storage.invalid("Linked asset is empty.")
        asset = {"id": asset_id, "asset_id": asset_id, "name": engine.label(arguments.get("name", path.name), "Asset name"),
                 "kind": file_type[0], "media_type": file_type[1], "path": str(path), "license": license_name,
                 "size_bytes": len(payload), "sha256": storage.digest(payload)}
    if "source" in arguments:
        asset["source"] = engine.label(arguments["source"], "Asset source")
    if engine.find_record(project["assets"], asset_id) is not None:
        raise storage.StudioError(409, "asset_exists", "Asset ID already exists.")
    project["assets"].append(asset)
    return asset


def _mutate_project(tool, arguments, context, project_id):
    with storage.database(_db_path(context), write=True) as conn:
        project = storage.load_project(conn, project_id)
        if "expected_revision" in arguments:
            engine.revision_check(project["revision"], arguments["expected_revision"])
        details = {}
        if tool == "scene_edit":
            engine.scene_edit(project, arguments)
        elif tool == "script_write":
            script = engine.write_script(project, arguments)
            details = {"sha256": script["sha256"], "script": {
                key: value for key, value in script.items() if key != "content"
            }}
        else:
            details = {"asset": _asset_import(project, arguments)}
        project["revision"] += 1
        result = _response({"ok": True, **_project_result(project, **details)})
        storage.save_project(conn, project)
        storage.bump_state_revision(conn)
    _bump_host(context, tool, arguments)
    return result


def _session_action(arguments):
    action = arguments.get("action", arguments.get("operation"))
    if action is None:
        action = "update" if {"cursor", "active_scene", "scene_id", "log", "playtest"} & arguments.keys() else "get"
    return {"acquire": "lock", "release": "unlock", "set": "update", "append_log": "log"}.get(action, action)


def _session(tool_args, context, project_id, action):
    if action not in {"get", "lock", "unlock", "update", "log"}:
        raise storage.invalid("Session action must be get, lock, unlock, update or log.")
    with storage.database(_db_path(context), write=action != "get") as conn:
        project = storage.load_project(conn, project_id)
        session = storage.load_session(conn, project_id)
        if engine.find_record(project["scenes"], session["active_scene"]) is None:
            session["active_scene"] = project["active_scene"]
        if action == "get":
            return {"project_id": project_id, "revision": project["revision"], "session": session}
        if "expected_revision" in tool_args:
            engine.revision_check(session["revision"], tool_args["expected_revision"])
        actor = engine.label(context.get("actor") or tool_args.get("actor", ""), "Actor", 80)
        edits_scene = bool({"active_scene", "scene_id"} & tool_args.keys())
        if (action in {"lock", "unlock", "update"} or edits_scene) and session["lock_owner"] not in (None, actor):
            raise storage.StudioError(409, "session_locked", "Another actor holds the co-drive lock.",
                                      lock_owner=session["lock_owner"])
        if action in {"lock", "unlock"}:
            session["lock_owner"] = actor if action == "lock" else None
        if "cursor" in tool_args:
            session["cursors"][actor] = tool_args["cursor"]
        scene_id = tool_args.get("active_scene", tool_args.get("scene_id"))
        if scene_id is not None:
            if engine.find_record(project["scenes"], scene_id) is None:
                raise storage.invalid("Active session scene does not exist.")
            session["active_scene"] = scene_id
        entry = tool_args.get("log", tool_args.get("playtest", tool_args.get("message")))
        if action == "log" and entry is None:
            raise storage.invalid("A playtest log entry is required.")
        if entry is not None:
            if len(storage.json_text(entry)) > 512:
                raise storage.invalid("Playtest log entry exceeds 512 bytes.")
            session["playtest_log"] = [*session["playtest_log"][-19:], {"actor": actor, "entry": entry}]
        session["revision"] += 1
        storage.save_session(conn, project_id, session)
        if not _is_ui_actor(context, tool_args):
            storage.bump_state_revision(conn)
    if not _is_ui_actor(context, tool_args):
        _bump_host(context, "game_session_state", tool_args)
    return {"project_id": project_id, "revision": project["revision"], "session": session}


def _preflight(project):
    report = engine.inspect_project(project)
    _, asset_issues, linked_bytes = exports.collect_assets(project, include_data=False)
    unknown = [item["id"] for item in project["assets"] if item["license"].upper() in engine.LICENSE_MARKERS]
    license_issues = [{"asset_id": item, "check": "license", "message": "Asset license has not been declared."}
                      for item in unknown]
    document_bytes = len(storage.json_text(project))
    ready = report["passed"] and not asset_issues and not license_issues and document_bytes <= storage.PROJECT_BYTES
    return {"ready": ready, "export_ready": ready, "checks": report,
            "issues": [*report["issues"], *asset_issues, *license_issues][:50],
            "size_bytes": document_bytes, "max_project_bytes": storage.PROJECT_BYTES,
            "linked_asset_bytes": linked_bytes, "max_asset_bytes": storage.BUNDLE_ASSET_BYTES,
            "licenses": {"project": project["license"], "undeclared_assets": unknown}}


def _handle(tool, arguments, context, session_action):
    if tool == "project_create":
        return _project_create(arguments, context)
    if tool == "project_list":
        return _project_list(arguments, context)
    if tool == "runtime_status":
        db = _db_path(context)
        data_dir = db.parent
        with storage.database(db) as conn:
            health = "uninitialized" if conn is None else conn.execute("PRAGMA quick_check(1)").fetchone()[0]
        probe = exports.bridge_status(storage.APP_ROOT, data_dir=data_dir)
        return {
            "version": VERSION, "db_health": health, "storage_path": str(db), "db_path": str(db),
            "shared_runtimes_dir": probe["shared_runtimes_dir"],
            "app_runtime_dir": probe["app_runtime_dir"],
            "templates": engine.TEMPLATES, "allowed_roots": [str(root) for root in storage.effective_roots()],
            "bridges": probe["bridges"], "packs": probe["packs"],
        }
    if tool == "fx_synth":
        result = engine.synth_fx(arguments)
        if "project_id" in arguments:
            with storage.database(_db_path(context)) as conn:
                project = storage.load_project(conn, engine.identifier(arguments["project_id"], "Project ID"))
            result.update(project_id=project["project_id"], revision=project["revision"])
        return result
    if tool == "bridge_status":
        root = arguments.get("root", arguments.get("project_root"))
        if root is None and "project_id" in arguments:
            with storage.database(_db_path(context)) as conn:
                project = storage.load_project(conn, engine.identifier(arguments["project_id"], "Project ID"))
                root = project["root"]
        resolved_root = None
        if root:
            resolved_root = storage.contained_path(root)
            if storage.is_forbidden_export_root(resolved_root):
                raise storage.invalid("The project root must be a dedicated directory inside an allowed root.")
        return exports.bridge_status(
            resolved_root if resolved_root is not None else storage.APP_ROOT,
            data_dir=_data_dir(context),
        )
    if tool == "bridge_install":
        res = bridges.install_bridge(
            _data_dir(context),
            arguments["target"],
            package_name=arguments.get("package_name"),
            accept_license=arguments.get("accept_license"),
            force=arguments.get("force", False),
            which_fn=exports.shutil.which,
        )
        storage.bump_db_state_revision(_db_path(context))
        _bump_host(context, tool, arguments)
        return res
    if tool == "bridge_remove":
        res = bridges.remove_bridge(
            _data_dir(context),
            arguments["target"],
            package_name=arguments.get("package_name"),
            which_fn=exports.shutil.which,
        )
        storage.bump_db_state_revision(_db_path(context))
        _bump_host(context, tool, arguments)
        return res
    if tool == "build_audit":
        has_pid = "project_id" in arguments and bool(str(arguments["project_id"]).strip())
        has_export = "export_dir" in arguments and bool(str(arguments["export_dir"]).strip())
        if not has_pid and not has_export:
            raise storage.invalid("Provide project_id, export_dir, or both to run build_audit.")
        proj = None
        if has_pid:
            pid = engine.identifier(arguments["project_id"], "Project ID")
            with storage.database(_db_path(context)) as conn:
                proj = storage.load_project(conn, pid)
        return exports.audit_build(
            project=proj,
            export_dir=arguments["export_dir"] if has_export else None,
            max_texture_kb=arguments.get("max_texture_kb", 1024),
            max_audio_kb=arguments.get("max_audio_kb", 2048),
            max_entities_per_scene=arguments.get("max_entities_per_scene", 120),
        )
    project_id = engine.identifier(arguments["project_id"], "Project ID")
    if tool == "game_session_state":
        return _session(arguments, context, project_id, session_action)
    if tool in {"scene_edit", "script_write", "asset_import"}:
        if tool == "scene_edit" and "expected_revision" not in arguments:
            raise storage.invalid("expected_revision is required.")
        return _mutate_project(tool, arguments, context, project_id)
    with storage.database(_db_path(context)) as conn:
        project = engine.migrate_project_copy(storage.load_project(conn, project_id))
    if tool == "project_get":
        return _project_result(project)
    if "expected_revision" in arguments:
        engine.revision_check(project["revision"], arguments["expected_revision"])
    if tool == "preflight":
        return {"project_id": project_id, "revision": project["revision"], **_preflight(project)}
    if tool == "playtest_plan":
        frames = arguments.get("frames", 60 if arguments.get("run", True) else 0)
        if not 0 <= frames <= 3600:
            raise storage.invalid("Use a frame count between 0 and 3600.")
        result = engine.inspect_project(project, frames)
        return {"project_id": project_id, "revision": project["revision"], **result,
                "playwright_script": exports.PLAYWRIGHT_SCRIPT}
    if tool == "bridge_sync_plan":
        output = storage.contained_path(arguments["output_dir"]) if "output_dir" in arguments else None
        plan = exports.bridge_plan(
            project, arguments.get("target", arguments.get("engine", "godot")), output, data_dir=_data_dir(context)
        )
        return {"project_id": project_id, "revision": project["revision"], "plan": plan}
    if tool == "bridge_run":
        res = bridges.run_bridge(
            _data_dir(context),
            project,
            arguments["target"],
            action=arguments.get("action"),
            output_dir=arguments.get("output_dir"),
            output_file=arguments.get("output_file"),
            fps=arguments.get("fps", 30),
            duration_frames=arguments.get("duration_frames", 90),
            run_check=arguments.get("run_check", False),
            which_fn=exports.shutil.which,
        )
        storage.bump_db_state_revision(_db_path(context))
        _bump_host(context, tool, arguments)
        return res
    output = storage.contained_path(arguments["output_dir"])
    if storage.is_forbidden_export_root(output) or (project.get("root") and Path(project["root"]).is_relative_to(output)):
        raise storage.invalid("Choose a dedicated export directory.")
    exported = exports.export_project(project, output)
    storage.bump_db_state_revision(_db_path(context))
    _bump_host(context, "export_html5", arguments)
    return {"project_id": project_id, **exported}


def invoke(tool: str, arguments: dict, context: dict | None = None) -> dict:
    try:
        context = {} if context is None else context
        if not isinstance(context, dict):
            raise storage.invalid("Context must be an object.")
        if not isinstance(tool, str) or tool not in SCHEMAS:
            raise storage.StudioError(404, "unknown_tool", "Unknown Game Studio tool.")
        write = tool in {
            "project_create", "scene_edit", "script_write", "asset_import", "export_html5",
            "bridge_install", "bridge_remove", "bridge_run",
        }
        if context.get("read_only") and write:
            raise storage.StudioError(403, "read_only", "This operation requires a writable context.")
        _bounded(arguments)
        _argument(arguments, SCHEMAS[tool], "arguments")
        if len(storage.json_text(arguments)) > 48_000:
            raise storage.StudioError(413, "input_size_limit", "Arguments exceed the JSON size budget.")
        session_action = _session_action(arguments) if tool == "game_session_state" else None
        write = write or (session_action is not None and session_action != "get")
        if context.get("read_only") and write:
            raise storage.StudioError(403, "read_only", "This operation requires a writable context.")
        return _response({"ok": True, **_handle(tool, arguments, context, session_action)})
    except storage.StudioError as error:
        return {"ok": False, "status": error.status, "error": error.info}
    except (UnicodeError, ValueError, TypeError, RecursionError):
        return {"ok": False, "status": 400, "error": {
            "status": 400, "code": "invalid_argument", "message": "Arguments must be bounded JSON values."}}
    except (OSError, sqlite3.Error):
        return {"ok": False, "status": 503, "error": {
            "status": 503, "code": "storage_unavailable", "message": "The requested storage is unavailable."}}
