"""Standard-library contract and workflow tests for Rocko Game Studio."""

import base64
import hashlib
import importlib.util
import io
import json
import os
import stat
import subprocess
import tarfile
import tempfile
import unittest
import warnings
import zipfile
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("rocko_game_studio_main", ROOT / "src" / "main.py")
APP = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(APP)
OUTPUT_SCHEMAS = {tool["name"]: tool["output_schema"] for tool in APP.MANIFEST["tools"]}


class _FakeHTTPResponse:
    def __init__(self, payload: bytes):
        self._buf = io.BytesIO(payload)

    def read(self, n=-1):
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self._buf.close()
        return False


def _make_fake_godot_zip(binary_script: str, entry_name="Godot_v4.8-stable_linux.x86_64") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zinfo = zipfile.ZipInfo(entry_name)
        zinfo.external_attr = (0o100755 & 0xFFFF) << 16
        zf.writestr(zinfo, binary_script.encode("utf-8"))
    return buf.getvalue()


def _test_temp_parent() -> Path:
    candidate = Path(tempfile.gettempdir())
    try:
        if candidate.is_dir() and not APP.storage.is_c_drive_path(str(candidate)):
            APP.storage.contained_path(str(candidate))
            return candidate
    except APP.storage.StudioError:
        pass
    fallback = ROOT / "data"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


class GameStudioTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=_test_temp_parent())
        self.addCleanup(self.tmp.cleanup)
        self.shared_dir = Path(self.tmp.name) / "_shared_runtimes"
        env_patch = patch.dict(os.environ, {"ROCKO_SHARED_RUNTIMES_DIR": str(self.shared_dir)})
        env_patch.start()
        self.addCleanup(env_patch.stop)
        self.data_dir = Path(self.tmp.name) / "studio_data"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.context = {"data_dir": str(self.data_dir), "actor": "unittest"}

    def call(self, tool, arguments=None, **context):
        result = APP.invoke(tool, arguments or {}, {**self.context, **context})
        if tool in OUTPUT_SCHEMAS:
            APP._argument(result, OUTPUT_SCHEMAS[tool], f"{tool}.output")
        return result

    def create_project(self, template="phaser_2d", project_id="test-game"):
        result = self.call("project_create", {"name": "Test Game", "project_id": project_id, "template": template})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["revision"], 1)
        return result

    def test_manifest_is_strict_and_complete(self):
        self.assertLess((ROOT / "rocko-app.json").stat().st_size, 65536)
        manifest = APP.MANIFEST
        self.assertEqual(manifest["app_id"], "rocko-game-studio")
        self.assertEqual(manifest["version"], "0.4.0")
        self.assertLess((ROOT / "rocko-app.json").stat().st_size, 65_536)
        tools = {entry["name"]: entry for entry in manifest["tools"]}
        self.assertEqual(len(tools), 18)
        self.assertTrue({"bridge_install", "bridge_remove", "bridge_run", "build_audit"}.issubset(tools))
        forbidden = {"minLength", "maxLength", "minItems", "maxItems", "pattern"}
        for entry in tools.values():
            with self.subTest(tool=entry["name"]):
                for field_name, allow_open in (("input_schema", False), ("output_schema", True)):
                    schemas = [(entry[field_name], 0)]
                    while schemas:
                        schema, depth = schemas.pop()
                        self.assertFalse(forbidden.intersection(schema))
                        if "object" in schema["type"]:
                            props = schema.get("properties", {})
                            self.assertLessEqual(len(props), 32)
                            if allow_open and depth > 0:
                                self.assertIsInstance(schema["additionalProperties"], bool)
                            else:
                                self.assertIs(schema["additionalProperties"], False)
                        for child in schema.get("properties", {}).values():
                            schemas.append((child, depth + 1))
                        if "items" in schema:
                            schemas.append((schema["items"], depth + 1))
        self.assertEqual(tools["runtime_status"]["output_schema"]["properties"]["bridges"],
                         {"type": "object", "additionalProperties": True, "properties": {}})

    def test_project_lifecycle_revision_conflict_and_isolation(self):
        created = self.create_project()
        listed = self.call("project_list")
        self.assertIn("test-game", [item["project_id"] for item in listed["projects"]])
        loaded = self.call("project_get", {"project_id": "test-game"})
        self.assertEqual(loaded["revision"], 1)
        scene = loaded["project"]["active_scene"]
        edited = self.call("scene_edit", {"project_id": "test-game", "expected_revision": 1,
            "scene_id": scene, "operation": "add_entity", "entity": {"id": "extra", "name": "Extra"}})
        self.assertTrue(edited["ok"])
        self.assertEqual(edited["revision"], 2)
        conflict = self.call("scene_edit", {"project_id": "test-game", "expected_revision": 1,
            "scene_id": scene, "operation": "add_entity", "entity": {"id": "stale"}})
        self.assertFalse(conflict["ok"])
        self.assertEqual(conflict["error"]["status"], 409)
        ro = self.call("project_create", {"name": "Denied", "project_id": "denied"}, read_only=True)
        self.assertFalse(ro["ok"])
        self.assertEqual(self.call("project_list")["projects"][0]["project_id"], "test-game")
        self.assertTrue(created["project"]["scenes"])

    def test_script_hash_assets_and_path_boundaries(self):
        self.create_project()
        script = self.call("script_write", {"project_id": "test-game", "path": "scripts/move.js",
            "content": "export function update() { return true; }", "expected_revision": 1})
        self.assertTrue(script["ok"])
        self.assertEqual(len(script["sha256"]), 64)
        bad = self.call("script_write", {"project_id": "test-game", "path": "scripts/move.js",
            "content": "changed", "expected_sha256": "0" * 64, "expected_revision": 2})
        self.assertFalse(bad["ok"])
        procedural = self.call("asset_import", {"project_id": "test-game", "kind": "sprite",
            "asset_id": "proc", "procedural": {"color": "#abc"}, "expected_revision": 2})
        self.assertTrue(procedural["ok"])
        outside = self.call("asset_import", {"project_id": "test-game", "kind": "mesh", "path": "C:/nope.obj",
            "expected_revision": 3})
        self.assertFalse(outside["ok"])

    def test_effect_validation_plans_and_export(self):
        self.create_project()
        fx1 = self.call("fx_synth", {"kind": "particle", "preset": "spark", "seed": 17})
        fx2 = self.call("fx_synth", {"kind": "particle", "preset": "spark", "seed": 17})
        self.assertEqual(fx1, fx2)
        self.assertTrue(fx1["ok"])
        plan = self.call("playtest_plan", {"project_id": "test-game"})
        self.assertTrue(plan["ok"])
        self.assertIn("checks", plan)
        ready = self.call("preflight", {"project_id": "test-game"})
        self.assertTrue(ready["ok"])
        bridge = self.call("bridge_sync_plan", {"project_id": "test-game", "target": "godot"})
        self.assertTrue(bridge["ok"])
        self.assertIn("project.godot", bridge["plan"]["files"])
        output = self.data_dir / "bundle"
        output.mkdir()
        exported = self.call("export_html5", {"project_id": "test-game", "output_dir": str(output)})
        self.assertTrue(exported["ok"])
        self.assertTrue((output / "index.html").is_file())
        self.assertEqual(len(exported["sha256"]), 64)

    def test_session_lock_and_runtime_report(self):
        self.create_project()
        locked = self.call("game_session_state", {"project_id": "test-game", "action": "lock", "expected_revision": 0})
        self.assertTrue(locked["ok"])
        other = self.call(
            "game_session_state",
            {"project_id": "test-game", "action": "update", "cursor": {"x": 2, "y": 3}},
            actor="other",
        )
        self.assertFalse(other["ok"])
        self.assertEqual(other["error"]["status"], 409)
        self.assertEqual(other["error"]["code"], "session_locked")
        cursor_ok = self.call(
            "game_session_state",
            {
                "project_id": "test-game",
                "action": "update",
                "cursor": {"x": 10, "y": 20, "z": 5, "scene_id": "main", "entity_id": "player"},
            },
        )
        self.assertTrue(cursor_ok["ok"], cursor_ok)
        self.assertEqual(
            cursor_ok["session"]["cursors"]["unittest"],
            {"x": 10, "y": 20, "z": 5, "scene_id": "main", "entity_id": "player"},
        )
        unlocked = self.call("game_session_state", {"project_id": "test-game", "action": "unlock", "expected_revision": 2})
        self.assertTrue(unlocked["ok"])
        status = self.call("runtime_status")
        self.assertTrue(status["ok"])
        self.assertEqual(status["version"], "0.4.0")
        self.assertEqual(status["shared_runtimes_dir"], str(self.shared_dir))
        self.assertIn("packs", status)

    def test_rocko_3d_template_legacy_migration_and_export(self):
        templates = [
            {"id": "phaser_2d", "name": "2D Platformer", "mode": "2d", "gameplay": "platformer"},
            {"id": "threejs_3d", "name": "3D Explorer", "mode": "3d", "gameplay": "explorer"},
            {"id": "playcanvas_3d", "name": "Physics Sandbox", "mode": "3d", "gameplay": "sandbox"},
            {"id": "godot_bridge", "name": "Top-Down Arena", "mode": "2d", "gameplay": "top_down"},
            {"id": "rocko_3d", "name": "Rocko 3D (Native WebGL2 PBR)", "mode": "3d", "gameplay": "explorer"},
        ]
        for tool in ("project_list", "runtime_status"):
            with self.subTest(tool=tool):
                result = self.call(tool)
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["templates"], templates)

        # Native rocko_3d project creation, playtest, preflight, and HTML5 export
        project = self.create_project(template="rocko_3d", project_id="native-3d")["project"]
        self.assertEqual((project["template"], project["mode"], project["gameplay"]), ("rocko_3d", "3d", "explorer"))

        # Legacy raysynapse_3d and gelatin_3d auto-migrate cleanly on create
        for legacy in ("raysynapse_3d", "gelatin_3d"):
            with self.subTest(legacy_template=legacy):
                res = self.call("project_create", {"name": f"Legacy {legacy}", "project_id": f"mig-{legacy}", "template": legacy})
                self.assertTrue(res["ok"], res)
                self.assertEqual(res["project"]["template"], "rocko_3d")
                self.assertEqual(res["project"]["migrated_from"], legacy)
                self.assertEqual(res["project"]["mode"], "3d")

        # Existing saved legacy project in SQLite migrates cleanly on read without failing
        with APP.storage.database(self.data_dir / "game_studio.sqlite3", write=True) as conn:
            row = conn.execute("SELECT document FROM projects WHERE id=?", ("native-3d",)).fetchone()
            doc = json.loads(row[0])
            doc["template"] = "raysynapse_3d"
            conn.execute("UPDATE projects SET document=? WHERE id=?", (json.dumps(doc), "native-3d"))
        reloaded = self.call("project_get", {"project_id": "native-3d"}, read_only=True)
        self.assertTrue(reloaded["ok"], reloaded)
        self.assertEqual(reloaded["project"]["template"], "rocko_3d")
        self.assertEqual(reloaded["project"]["migrated_from"], "raysynapse_3d")

        arguments = {"project_id": "native-3d", "expected_revision": 1}
        playtest = self.call("playtest_plan", {**arguments, "frames": 60})
        self.assertTrue(playtest["ok"], playtest)
        self.assertTrue(playtest["passed"], playtest["issues"])
        preflight = self.call("preflight", arguments)
        self.assertTrue(preflight["ok"], preflight)
        self.assertTrue(preflight["export_ready"], preflight["issues"])

        # Built-in rocko_3d bridge_status, sync plan, and live export_project
        bstat = self.call("bridge_status", read_only=True)
        self.assertTrue(bstat["bridges"]["rocko_3d"]["ready"])
        self.assertTrue(bstat["bridges"]["rocko_3d"]["bundled"])
        self.assertFalse(bstat["bridges"]["rocko_3d"]["installable"])
        self.assertNotIn("raea", bstat["bridges"])
        self.assertNotIn("raysynapse", bstat["bridges"])

        plan = self.call("bridge_sync_plan", {"project_id": "native-3d", "target": "rocko_3d"}, read_only=True)
        self.assertTrue(plan["ok"], plan)
        self.assertTrue(plan["plan"]["ready"])
        self.assertTrue(plan["plan"]["bundled"])
        self.assertIn("main.mjs", plan["plan"]["files"])
        self.assertIn("styles.css", plan["plan"]["files"])

        run_res = self.call("bridge_run", {
            "project_id": "native-3d",
            "target": "rocko_3d",
            "action": "export_project",
        })
        self.assertTrue(run_res["ok"], run_res)
        self.assertTrue(run_res["success"], run_res)
        ws = Path(run_res["workspace_dir"])
        for fname in ("index.html", "styles.css", "main.mjs", "scene-manifest.json", "serve.py", "package.json", "README.md"):
            self.assertTrue((ws / fname).is_file(), fname)
        self.assertIn("Cook-Torrance", (ws / "main.mjs").read_text(encoding="utf-8"))
        self.assertIn("runCanvas2DFallback", (ws / "main.mjs").read_text(encoding="utf-8"))

        # Exported rocko_3d workspace passes strict-CSP & zero-CDN audit!
        ws_audit = self.call("build_audit", {"export_dir": str(ws)}, read_only=True)
        self.assertTrue(ws_audit["ok"], ws_audit)
        self.assertEqual(ws_audit["metrics"]["external_url_count"], 0)
        self.assertEqual(ws_audit["metrics"]["missing_ref_count"], 0)
        self.assertEqual(ws_audit["categories"]["csp_compliance"]["status"], "pass")

        output = self.data_dir / "rocko-3d-bundle"
        exported = self.call("export_html5", {**arguments, "output_dir": str(output)})
        self.assertTrue(exported["ok"], exported)
        index = (output / "index.html").read_bytes()
        self.assertEqual(exported["sha256"], hashlib.sha256(index).hexdigest())

    def test_rocko_trailer_storyboard_png_and_ffmpeg_mode(self):
        self.create_project(template="rocko_3d", project_id="trailer-demo")
        bstat = self.call("bridge_status", read_only=True)
        self.assertTrue(bstat["bridges"]["rocko_trailer"]["ready"])
        self.assertTrue(bstat["bridges"]["rocko_trailer"]["bundled"])

        # Action=check validates storyboard without creating video frames
        chk = self.call("bridge_run", {
            "project_id": "trailer-demo",
            "target": "rocko_trailer",
            "action": "check",
            "fps": 30,
            "duration_frames": 90,
        })
        self.assertTrue(chk["ok"], chk)
        self.assertTrue(chk["success"])
        self.assertTrue(Path(chk["entry_path"]).is_file())
        self.assertFalse((Path(chk["workspace_dir"]) / "frames").exists())
        sb_chk = json.loads(Path(chk["entry_path"]).read_text(encoding="utf-8"))
        # F5: Storyboard metadata matches capped 4..60 rendered frame count
        self.assertEqual(sb_chk["requested_frames"], 90)
        self.assertEqual(sb_chk["duration_frames"], 60)
        self.assertEqual(sb_chk["duration_seconds"], 2.0)
        self.assertEqual(sb_chk["beats"][-1]["end_frame"], 60)

        # Without ffmpeg -> deterministic PNG frames + storyboard.png fallback
        with patch.object(APP.exports.shutil, "which", return_value=None):
            res_fb = self.call("bridge_run", {
                "project_id": "trailer-demo",
                "target": "rocko_trailer",
                "action": "export_and_render",
                "fps": 24,
                "duration_frames": 12,
                "output_file": "promo.mp4",
            })
        self.assertTrue(res_fb["ok"], res_fb)
        self.assertTrue(res_fb["success"], res_fb)
        self.assertEqual(res_fb["encoder"], "stdlib_png_storyboard")
        self.assertEqual(res_fb["output_format"], "png")
        self.assertEqual(res_fb["fallback_reason"], "ffmpeg_not_found")
        self.assertEqual(res_fb["frame_count"], 12)
        sheet_bytes = Path(res_fb["output_path"]).read_bytes()
        self.assertTrue(sheet_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

        # F4: Re-rendering with fewer frames deletes stale frame_*.png files
        frames_dir = Path(res_fb["workspace_dir"]) / "frames"
        self.assertEqual(len(list(frames_dir.glob("frame_*.png"))), 12)
        with patch.object(APP.exports.shutil, "which", return_value=None):
            res_short = self.call("bridge_run", {
                "project_id": "trailer-demo",
                "target": "rocko_trailer",
                "action": "export_and_render",
                "fps": 24,
                "duration_frames": 5,
                "output_file": "promo.mp4",
            })
        self.assertTrue(res_short["ok"], res_short)
        self.assertEqual(res_short["frame_count"], 5)
        self.assertEqual(len(list(frames_dir.glob("frame_*.png"))), 5)
        sb_short = json.loads(Path(res_short["entry_path"]).read_text(encoding="utf-8"))
        self.assertEqual(sb_short["requested_frames"], 5)
        self.assertEqual(sb_short["duration_frames"], 5)

        # With mocked ffmpeg -> MP4 encode reported cleanly
        def fake_ff_proc(cmd, *, cwd=None, env=None, timeout=60):
            if "ffmpeg" in str(cmd[0]):
                Path(cmd[-1]).write_bytes(b"\x00\x00\x00\x18ftypmp42fake")
                return {"command": [str(c) for c in cmd], "returncode": 0, "stdout": "encoded ok", "stderr": ""}
            return {"command": [str(c) for c in cmd], "returncode": 0, "stdout": "", "stderr": ""}

        with patch.object(APP.exports.shutil, "which", side_effect=lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None), \
             patch.object(APP.bridges, "_run_subprocess", side_effect=fake_ff_proc):
            res_mp4 = self.call("bridge_run", {
                "project_id": "trailer-demo",
                "target": "rocko_trailer",
                "action": "export_and_render",
                "fps": 30,
                "duration_frames": 8,
                "output_file": "promo.mp4",
            })
        self.assertTrue(res_mp4["ok"], res_mp4)
        self.assertTrue(res_mp4["success"], res_mp4)
        self.assertEqual(res_mp4["encoder"], "ffmpeg")
        self.assertEqual(res_mp4["output_format"], "mp4")
        self.assertTrue(res_mp4["output_path"].endswith("promo.mp4"))

    def test_legacy_aliases_refuse_downloads_and_cleanup_safely(self):
        self.create_project(template="rocko_3d", project_id="alias-demo")

        # Legacy indie targets MUST NEVER download anything
        with patch.object(APP.bridges, "_http_open", side_effect=AssertionError("Must never download removed repo")):
            for args, expected_to in (
                ({"target": "raea", "accept_license": True}, "rocko_trailer"),
                ({"target": "raysynapse", "accept_license": True}, "rocko_3d"),
                ({"target": "gelatin", "accept_license": True}, "rocko_3d"),
                ({"target": "rigby2d", "accept_license": True}, "builtin"),
                ({"target": "js_pack", "package_name": "gelatin", "accept_license": True}, "rocko_3d"),
                ({"target": "js_pack", "package_name": "rigby2d", "accept_license": True}, "builtin"),
            ):
                with self.subTest(deprecated=args):
                    res = self.call("bridge_install", args)
                    self.assertFalse(res["ok"], res)
                    self.assertEqual(res["error"]["status"], 410)
                    self.assertEqual(res["error"]["code"], "deprecated_backend")
                    self.assertEqual(res["error"]["migrated_to"], expected_to)

        # Built-ins cannot be installed or removed
        for builtin in ("rocko_3d", "rocko_trailer"):
            rem = self.call("bridge_remove", {"target": builtin})
            self.assertFalse(rem["ok"])
            self.assertEqual(rem["error"]["code"], "cannot_remove_builtin")

        # Legacy bridge_sync_plan & bridge_run route cleanly with migrated_from notice
        plan_raea = self.call("bridge_sync_plan", {"project_id": "alias-demo", "target": "raea"}, read_only=True)
        self.assertTrue(plan_raea["ok"], plan_raea)
        self.assertEqual(plan_raea["plan"]["target"], "rocko_trailer")
        self.assertEqual(plan_raea["plan"]["migrated_from"], "raea")

        plan_rs = self.call("bridge_sync_plan", {"project_id": "alias-demo", "target": "raysynapse"}, read_only=True)
        self.assertTrue(plan_rs["ok"], plan_rs)
        self.assertEqual(plan_rs["plan"]["target"], "rocko_3d")
        self.assertEqual(plan_rs["plan"]["migrated_from"], "raysynapse")

        run_rs = self.call("bridge_run", {"project_id": "alias-demo", "target": "raysynapse"})
        self.assertTrue(run_rs["ok"], run_rs)
        self.assertEqual(run_rs["target"], "rocko_3d")
        self.assertEqual(run_rs["migrated_from"], "raysynapse")

        with patch.object(APP.exports.shutil, "which", return_value=None):
            run_raea = self.call("bridge_run", {"project_id": "alias-demo", "target": "raea", "action": "check"})
        self.assertTrue(run_raea["ok"], run_raea)
        self.assertEqual(run_raea["target"], "rocko_trailer")
        self.assertEqual(run_raea["migrated_from"], "raea")

        # Safe disk cleanup for leftover _shared_runtimes/{raea,raysynapse/sdk} while preserving sibling viewer/
        raea_dir = self.shared_dir / "raea"
        raea_dir.mkdir(parents=True)
        (raea_dir / "dummy").write_text("old-raea", encoding="utf-8")
        rs_sdk = self.shared_dir / "raysynapse" / "sdk"
        rs_sdk.mkdir(parents=True)
        (rs_sdk / "dummy").write_text("old-sdk", encoding="utf-8")
        sibling_viewer = self.shared_dir / "raysynapse" / "viewer"
        sibling_viewer.mkdir(parents=True)
        (sibling_viewer / "marker.txt").write_text("viewer-kept", encoding="utf-8")

        rem_raea = self.call("bridge_remove", {"target": "raea"})
        self.assertTrue(rem_raea["ok"] and rem_raea["removed"] and rem_raea["legacy_cleanup"])
        self.assertFalse(raea_dir.exists())

        rem_rs = self.call("bridge_remove", {"target": "raysynapse"})
        self.assertTrue(rem_rs["ok"] and rem_rs["removed"] and rem_rs["legacy_cleanup"])
        self.assertFalse(rs_sdk.exists())
        self.assertTrue((sibling_viewer / "marker.txt").is_file())

    def test_state_revision_bumps_host_app_sqlite_and_skips_ui_session(self):
        import sqlite3
        host_db = self.data_dir / "app.sqlite3"
        # Pre-seed host app_state with exact host-compatible columns & custom state_json
        conn = sqlite3.connect(host_db)
        try:
            conn.execute(APP.storage.HOST_APP_STATE_SCHEMA)
            conn.execute(
                "INSERT INTO app_state (id, state_json, state_revision, updated_at_ns, "
                "last_actor_kind, last_actor_id, last_actor_label, last_tool) "
                "VALUES (1, '{\"host_key\":\"keep\"}', 10, 123, 'host', 'sys', 'Host', 'init')"
            )
            conn.commit()
        finally:
            conn.close()

        ctx_host = {**self.context, "db_path": str(host_db)}

        def host_rev():
            c = sqlite3.connect(host_db)
            try:
                row = c.execute(
                    "SELECT state_revision, state_json, last_actor_kind, last_actor_id FROM app_state WHERE id=1"
                ).fetchone()
                self.assertEqual(row[1], '{"host_key":"keep"}')
                self.assertEqual(row[2], "host")
                self.assertEqual(row[3], "sys")
                return row[0]
            finally:
                c.close()

        self.assertEqual(host_rev(), 10)
        res = APP.invoke(
            "project_create",
            {"name": "Rev Check", "project_id": "rev-check", "template": "rocko_3d"},
            ctx_host,
        )
        self.assertTrue(res["ok"], res)
        r1 = host_rev()
        self.assertEqual(r1, 11)

        APP.invoke("scene_edit", {
            "project_id": "rev-check", "expected_revision": 1, "operation": "add_entity",
            "entity": {"id": "e1", "name": "E1"},
        }, ctx_host)
        r2 = host_rev()
        self.assertEqual(r2, 12)

        APP.invoke("script_write", {
            "project_id": "rev-check", "expected_revision": 2, "path": "logic.js", "content": "export const x = 1;",
        }, ctx_host)
        r3 = host_rev()
        self.assertEqual(r3, 13)

        APP.invoke("asset_import", {
            "project_id": "rev-check", "expected_revision": 3, "kind": "sprite", "asset_id": "a1",
            "procedural": {"color": "#fff"},
        }, ctx_host)
        r4 = host_rev()
        self.assertEqual(r4, 14)

        # F2: UI-actor game_session_state update MUST NOT bump host state_revision!
        ui_sess = APP.invoke(
            "game_session_state",
            {"project_id": "rev-check", "action": "update", "actor": "human", "active_scene": "main"},
            {**ctx_host, "actor": "human"},
        )
        self.assertTrue(ui_sess["ok"], ui_sess)
        self.assertEqual(host_rev(), r4)

        # Agent-actor game_session_state write DOES bump host state_revision.
        agent_sess = APP.invoke(
            "game_session_state",
            {"project_id": "rev-check", "action": "update", "log": "agent verified"},
            {**ctx_host, "actor": "agent-worker"},
        )
        self.assertTrue(agent_sess["ok"], agent_sess)
        r5 = host_rev()
        self.assertEqual(r5, r4 + 1)

        out_dir = self.data_dir / "rev-export"
        APP.invoke("export_html5", {"project_id": "rev-check", "output_dir": str(out_dir)}, ctx_host)
        r6 = host_rev()
        self.assertEqual(r6, r5 + 1)

        APP.invoke("bridge_run", {"project_id": "rev-check", "target": "rocko_3d", "action": "export_project"}, ctx_host)
        r7 = host_rev()
        self.assertEqual(r7, r6 + 1)

        APP.invoke("bridge_remove", {"target": "raea"}, ctx_host)
        r8 = host_rev()
        self.assertEqual(r8, r7 + 1)

        # Best-effort host bump failure must never fail an already-committed mutation
        with patch.object(APP.storage, "bump_host_state_revision", side_effect=OSError("host db busy")), \
             patch.object(APP.sys, "stderr", io.StringIO()) as err_buf:
            ok_after_err = APP.invoke("scene_edit", {
                "project_id": "rev-check", "expected_revision": 4, "operation": "add_entity",
                "entity": {"id": "e2", "name": "E2"},
            }, ctx_host)
        self.assertTrue(ok_after_err["ok"], ok_after_err)
        self.assertIn("host state_revision bump skipped", err_buf.getvalue())

    def test_bridge_sync_plan_stays_compact_for_120_entity_project(self):
        # F3: Even with 120 entities, bridge_sync_plan must stay well under RESPONSE_BYTES (36 KB)
        self.create_project(template="rocko_3d", project_id="big-scene")
        with APP.storage.database(self.data_dir / "game_studio.sqlite3", write=True) as conn:
            row = conn.execute("SELECT document FROM projects WHERE id=?", ("big-scene",)).fetchone()
            doc = json.loads(row[0])
            doc["scenes"][0]["entities"] = [
                {
                    "id": f"ent_{i}",
                    "name": f"Entity {i}",
                    "kind": "prop",
                    "shape": "box",
                    "position": [i * 2, 10, -i],
                    "size": [20, 20, 20],
                    "color": "#38bdf8",
                }
                for i in range(120)
            ]
            conn.execute("UPDATE projects SET document=? WHERE id=?", (json.dumps(doc), "big-scene"))

        for target in ("rocko_3d", "rocko_trailer", "godot", "unity", "unreal"):
            with self.subTest(target=target):
                res = self.call("bridge_sync_plan", {"project_id": "big-scene", "target": target}, read_only=True)
                self.assertTrue(res["ok"], res)
                encoded_bytes = len(json.dumps(res, ensure_ascii=True).encode("utf-8"))
                self.assertLess(encoded_bytes, APP.RESPONSE_BYTES // 2)
                self.assertEqual(res["plan"]["scenes"][0]["entity_count"], 120)
                self.assertTrue(res["plan"]["scenes"][0]["truncated"])
                self.assertEqual(len(res["plan"]["scenes"][0]["entities"]), 20)
                if target in ("rocko_3d", "godot"):
                    for meta in res["plan"]["files"].values():
                        self.assertIn("size_bytes", meta)
                        self.assertIn("sha256", meta)
                        self.assertEqual(len(meta["sha256"]), 64)

    def test_rocko_3d_runtime_replaces_canvas_for_webgl2_to_canvas2d_fallback(self):
        # F6: A canvas with a WebGL2 context returns null for getContext('2d'); runtime must swap canvas & catch compile errors
        proj = APP.engine.new_project("fb-test", "Fallback Test", "rocko_3d", None)
        files = APP.bridges.generate_rocko_3d_files(proj)
        js = files["main.mjs"]
        self.assertIn("replaceCanvasFor2D", js)
        self.assertIn("canvas.replaceWith(fresh)", js)
        self.assertIn("runCanvas2DFallback(sceneData, entities, true)", js)
        self.assertIn("runCanvas2DFallback(sceneData, entities, false)", js)

    def test_zero_removed_indie_repo_urls_in_src_ui_and_manifest(self):
        banned = (
            "shinyobjectz/raea",
            "georgevibing/raysynapse",
            "IanCadle/Gelatin",
            "jaisurya-dev-art/rigby2d",
            "FSL-1.1-ALv2",
        )
        targets = [
            *(ROOT / "src").glob("*.py"),
            *(ROOT / "ui").glob("*"),
            ROOT / "rocko-app.json",
        ]
        for path in targets:
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8")
            for term in banned:
                self.assertNotIn(term, text, f"{path.relative_to(ROOT)} must not contain {term}")

    def test_evict_page_cache_helper_is_safe(self):
        small_file = self.data_dir / "small.bin"
        small_file.write_bytes(b"tiny")
        self.assertFalse(APP.storage.evict_page_cache(small_file))
        with patch.object(os, "posix_fadvise", side_effect=OSError("unsupported"), create=True), \
             patch.object(os, "POSIX_FADV_DONTNEED", 4, create=True):
            self.assertFalse(APP.storage.evict_page_cache(small_file, size_bytes=8 << 20))

    def test_shared_runtime_path_derivation_and_security_rejections(self):
        apps_root = Path(self.tmp.name) / "portable_apps"
        game_data = apps_root / "rocko-game-studio" / "data"
        motion_data = apps_root / "rocko-motion-studio" / "data"
        game_data.mkdir(parents=True)
        motion_data.mkdir(parents=True)

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ROCKO_SHARED_RUNTIMES_DIR", None)
            game_shared = APP.storage.shared_runtimes_dir(game_data)
            motion_shared = APP.storage.shared_runtimes_dir(motion_data)
            self.assertEqual(game_shared, apps_root / "_shared_runtimes")
            self.assertEqual(game_shared, motion_shared)

        bad_paths = [
            "/mnt/c/shared_runtimes",
            "/mnt/C/shared_runtimes",
            "/mnt/c",
            "C:\\AgentRocko\\_shared_runtimes",
            "c:/shared",
            f"{self.tmp.name}/../escape",
            "../relative_escape",
        ]
        for bad in bad_paths:
            with self.subTest(bad_path=bad):
                with patch.dict(os.environ, {"ROCKO_SHARED_RUNTIMES_DIR": bad}):
                    res = self.call("bridge_status")
                self.assertFalse(res["ok"])
                self.assertEqual(res["error"]["status"], 400)

        real_target = Path(self.tmp.name) / "real_shared"
        real_target.mkdir()
        sym_dir = Path(self.tmp.name) / "symlink_shared"
        try:
            os.symlink(real_target, sym_dir)
            symlink_ctx = nullcontext()
        except OSError:
            # Windows without Developer Mode / admin cannot create symlinks; simulate lstat symlink mode.
            real_lstat = os.lstat

            def _fake_lstat(path, *args, **kwargs):
                if Path(path) == sym_dir:
                    return os.stat_result((stat.S_IFLNK | 0o777, 0, 0, 1, 0, 0, 0, 0, 0, 0))
                return real_lstat(path, *args, **kwargs)

            symlink_ctx = patch.object(os, "lstat", side_effect=_fake_lstat)
        with symlink_ctx, patch.dict(os.environ, {"ROCKO_SHARED_RUNTIMES_DIR": str(sym_dir)}):
            res = self.call("bridge_status")
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"]["status"], 400)

    def test_deprecated_target_read_only_enforcement(self):
        self.create_project()
        for tool, args in (
            ("bridge_install", {"target": "godot", "accept_license": True}),
            ("bridge_remove", {"target": "godot"}),
            ("bridge_run", {"project_id": "test-game", "target": "rocko_3d"}),
        ):
            with self.subTest(read_only_tool=tool):
                res = self.call(tool, args, read_only=True)
                self.assertFalse(res["ok"])
                self.assertEqual(res["error"]["status"], 403)
                self.assertEqual(res["error"]["code"], "read_only")

    def test_godot_install_sha512_verify_live_run_and_remove(self):
        self.create_project(template="threejs_3d", project_id="godot-demo")
        fake_godot_script = """#!/bin/sh
set -e
if [ "$1" = "--version" ]; then
  echo "4.8.stable.official.abcdef123"
  exit 0
fi
if [ "$1" = "--headless" ] && [ "$2" = "--path" ]; then
  PROJ="$3"
  test -f "$PROJ/project.godot"
  test -f "$PROJ/main.tscn"
  test -f "$PROJ/main.gd"
  echo "Godot Engine v4.8.stable - Headless OK"
  echo "Scene loaded: Main"
  exit 0
fi
echo "Unexpected args: $*" >&2
exit 1
"""
        zip_bytes = _make_fake_godot_zip(fake_godot_script)
        zip_sha512 = hashlib.sha512(zip_bytes).hexdigest()
        release_json = json.dumps({
            "tag_name": "4.8-stable",
            "assets": [
                {
                    "name": "Godot_v4.8-stable_mono_linux_x86_64.zip",
                    "browser_download_url": "https://github.com/godotengine/godot/releases/download/4.8-stable/Godot_v4.8-stable_mono_linux_x86_64.zip",
                },
                {
                    "name": "Godot_v4.8-stable_linux.x86_64.zip",
                    "browser_download_url": "https://github.com/godotengine/godot/releases/download/4.8-stable/Godot_v4.8-stable_linux.x86_64.zip",
                },
                {
                    "name": "SHA512-SUMS.txt",
                    "browser_download_url": "https://github.com/godotengine/godot/releases/download/4.8-stable/SHA512-SUMS.txt",
                },
            ],
        }).encode("utf-8")
        sums_bytes = (
            f"{'f' * 128}  Godot_v4.8-stable_win64.exe.zip\n"
            f"{zip_sha512}  Godot_v4.8-stable_linux.x86_64.zip\n"
        ).encode("utf-8")

        def fake_http(req, timeout=120):
            url = req.full_url
            if url.endswith("/releases/latest"):
                return _FakeHTTPResponse(release_json)
            if url.endswith("SHA512-SUMS.txt"):
                return _FakeHTTPResponse(sums_bytes)
            if url.endswith("Godot_v4.8-stable_linux.x86_64.zip"):
                return _FakeHTTPResponse(zip_bytes)
            raise AssertionError(f"Unexpected URL: {url}")

        # Verify mismatched SHA512 fails cleanly first.
        bad_sums = f"{'a' * 128}  Godot_v4.8-stable_linux.x86_64.zip\n".encode("utf-8")
        with patch.object(
            APP.bridges,
            "_http_open",
            side_effect=lambda req, timeout=120: _FakeHTTPResponse(
                release_json if req.full_url.endswith("/releases/latest")
                else (bad_sums if req.full_url.endswith("SHA512-SUMS.txt") else zip_bytes)
            ),
        ):
            bad_res = self.call("bridge_install", {"target": "godot", "accept_license": True})
        self.assertFalse(bad_res["ok"])
        self.assertEqual(bad_res["error"]["code"], "checksum_mismatch")

        def win_fake_godot_proc(cmd, *, cwd=None, env=None, timeout=60):
            if cmd[1] == "--version":
                return {"command": [str(p) for p in cmd], "returncode": 0, "stdout": "4.8.stable.official.abcdef123\n", "stderr": ""}
            if cmd[1] == "--headless" and cmd[2] == "--path":
                proj = Path(cmd[3])
                self.assertTrue((proj / "project.godot").is_file())
                self.assertTrue((proj / "main.tscn").is_file())
                self.assertTrue((proj / "main.gd").is_file())
                return {"command": [str(p) for p in cmd], "returncode": 0, "stdout": "Godot Engine v4.8.stable - Headless OK\nScene loaded: Main\n", "stderr": ""}
            raise AssertionError(f"Unexpected godot command: {cmd}")

        proc_ctx = patch.object(APP.bridges, "_run_subprocess", side_effect=win_fake_godot_proc) if os.name == "nt" else nullcontext()

        # Now install with valid SHA512-SUMS.txt.
        with proc_ctx:
            with patch.object(APP.bridges, "_http_open", side_effect=fake_http):
                installed = self.call("bridge_install", {"target": "godot", "accept_license": True})
            self.assertTrue(installed["ok"], installed)
            self.assertTrue(installed["installed"])
            self.assertFalse(installed["shared"])
            self.assertEqual(installed["version"], "4.8-stable")
            godot_bin = self.data_dir / "runtime" / "godot" / "bin" / "godot4"
            self.assertTrue(godot_bin.is_file())
            self.assertTrue((self.data_dir / "runtime" / "godot" / "install.json").is_file())

            with patch.object(APP.exports.shutil, "which", return_value=None):
                status = self.call("bridge_status", read_only=True)
            self.assertTrue(status["bridges"]["godot"]["ready"])
            self.assertEqual(status["bridges"]["godot"]["location"], "app_runtime")
            self.assertEqual(status["bridges"]["godot"]["version"], "4.8-stable")

            # Live bridge_run export_and_verify.
            run_res = self.call("bridge_run", {
                "project_id": "godot-demo",
                "target": "godot",
                "action": "export_and_verify",
            })
            self.assertTrue(run_res["ok"], run_res)
            self.assertTrue(run_res["success"], run_res)
            self.assertEqual(run_res["returncode"], 0)
            self.assertIn("Headless OK", run_res["stdout"])
            export_dir = Path(run_res["workspace_dir"])
            self.assertTrue((export_dir / "project.godot").is_file())
            self.assertTrue((export_dir / "main.tscn").is_file())
            self.assertTrue((export_dir / "main.gd").is_file())

            # Remove Godot and verify status flips back to ready=False.
            removed = self.call("bridge_remove", {"target": "godot"})
            self.assertTrue(removed["ok"])
            self.assertTrue(removed["removed"])
            with patch.object(APP.exports.shutil, "which", return_value=None):
                after = self.call("bridge_status", read_only=True)
            self.assertFalse(after["bridges"]["godot"]["ready"])

    def test_js_packs_install_detect_and_remove(self):
        recorded_calls = []

        class _FakePopen:
            def __init__(self, cmd, cwd=None, env=None, stdin=None, stdout=None, stderr=None, start_new_session=False, **kw):
                recorded_calls.append((cmd, env))
                assert cmd[1] == "install"
                assert "--ignore-scripts" in cmd
                assert "--prefix" in cmd
                assert "--cache" in cmd
                assert "--no-audit" in cmd
                assert "--no-fund" in cmd
                assert start_new_session is True
                prefix = Path(cmd[cmd.index("--prefix") + 1])
                cache = cmd[cmd.index("--cache") + 1]
                assert not cache.lower().startswith(("/mnt/c", "c:"))
                assert not env["TMPDIR"].lower().startswith(("/mnt/c", "c:"))
                pkgs = cmd[cmd.index("--no-fund") + 1:]
                for pkg in pkgs:
                    pkg_dir = prefix / "node_modules" / pkg
                    pkg_dir.mkdir(parents=True, exist_ok=True)
                    (pkg_dir / "package.json").write_text(
                        json.dumps({"name": pkg, "version": "1.2.3"}), encoding="utf-8"
                    )
                self.pid = 99999
                self.returncode = 0
                self.stdout = io.BytesIO(f"added {len(pkgs)} packages\n".encode("utf-8"))
                self.stderr = io.BytesIO(b"")

            def wait(self, timeout=None):
                return self.returncode

            def kill(self):
                pass

        with patch.object(APP.exports.shutil, "which", side_effect=lambda name: "/usr/bin/npm" if name == "npm" else None), \
             patch.object(APP.bridges.subprocess, "Popen", side_effect=_FakePopen):
            res_one = self.call("bridge_install", {
                "target": "js_pack", "package_name": "rapier", "accept_license": True,
            })
            self.assertTrue(res_one["ok"], res_one)
            self.assertTrue(res_one["installed"])
            self.assertEqual(res_one["install_method"], "npm")
            self.assertTrue(res_one["packs"]["rapier"]["ready"])
            self.assertEqual(res_one["packs"]["rapier"]["package"], "@dimforge/rapier3d-compat")

            res_all = self.call("bridge_install", {
                "target": "js_pack", "package_name": "all", "accept_license": True,
            })
            self.assertTrue(res_all["ok"], res_all)
            self.assertTrue(res_all["installed"])

        self.assertEqual(len(recorded_calls), 2)
        status = self.call("bridge_status", read_only=True)
        for pack in ("three", "playcanvas", "phaser", "rapier"):
            self.assertTrue(status["packs"][pack]["ready"], pack)
            self.assertEqual(status["packs"][pack]["version"], "1.2.3")
            self.assertEqual(status["packs"][pack]["location"], "app_runtime")
        self.assertNotIn("gelatin", status["packs"])
        self.assertNotIn("rigby2d", status["packs"])

        # Remove single scoped pack
        rem_one = self.call("bridge_remove", {"target": "js_pack", "package_name": "rapier"})
        self.assertTrue(rem_one["ok"])
        self.assertTrue(rem_one["removed"])
        mid_status = self.call("bridge_status", read_only=True)
        self.assertFalse(mid_status["packs"]["rapier"]["ready"])
        self.assertTrue(mid_status["packs"]["three"]["ready"])

        # Remove all packs
        rem_all = self.call("bridge_remove", {"target": "js_pack", "package_name": "all"})
        self.assertTrue(rem_all["ok"])
        self.assertTrue(rem_all["removed"])
        final_status = self.call("bridge_status", read_only=True)
        for pack in ("three", "playcanvas", "phaser", "rapier"):
            self.assertFalse(final_status["packs"][pack]["ready"], pack)

    def test_bridge_run_requires_installed_runtime(self):
        self.create_project()
        with patch.object(APP.exports.shutil, "which", return_value=None):
            res = self.call("bridge_run", {"project_id": "test-game", "target": "godot"})
            self.assertFalse(res["ok"])
            self.assertEqual(res["error"]["status"], 412)
            self.assertEqual(res["error"]["code"], "runtime_not_installed")

    def test_response_budget_and_warning_free_connections(self):
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always", ResourceWarning)
            self.create_project()
            for result in (self.call("project_list"), self.call("project_get", {"project_id": "test-game"}),
                           self.call("runtime_status"), self.call("bridge_status")):
                self.assertLess(len(json.dumps(result, ensure_ascii=True).encode()), APP.RESPONSE_BYTES)
        self.assertEqual([item for item in seen if issubclass(item.category, ResourceWarning)], [])

    def test_ui_serialized_entity_payload_and_script_reconciliation(self):
        self.create_project(template="threejs_3d", project_id="ui-sync")
        sc = self.call(
            "script_write",
            {
                "project_id": "ui-sync",
                "path": "behaviors/hover.json",
                "content": json.dumps({"velocity": [30, 0, 0], "spin": 1.2}),
                "expected_revision": 1,
            },
        )
        self.assertTrue(sc["ok"], sc)
        asset = self.call(
            "asset_import",
            {
                "project_id": "ui-sync",
                "kind": "material",
                "asset_id": "neon-mat",
                "procedural": {"color": "#38bdf8"},
                "license": "MIT",
                "expected_revision": 2,
            },
        )
        self.assertTrue(asset["ok"], asset)

        ui_entity_payload = {
            "project_id": "ui-sync",
            "expected_revision": 3,
            "action": "upsert_entity",
            "scene_id": "main",
            "entity_id": "drone_ui_1",
            "entity": {
                "id": "drone_ui_1",
                "name": "Patrol Drone UI",
                "kind": "enemy",
                "shape": "sphere",
                "color": "#fb7185",
                "visible": True,
                "position": [24, 40, -10],
                "velocity": [0, 0, 0],
                "size": [36, 36, 36],
                "rotation": 45,
                "physics": {
                    "body_type": "dynamic",
                    "mass": 1.5,
                    "restitution": 0.25,
                    "friction": 0.5,
                    "gravity_scale": 0.8,
                    "sensor": False,
                    "collider": {"shape": "sphere"},
                },
                "rig": {
                    "preset": "humanoid",
                    "clip": "idle",
                    "speed": 1.25,
                    "bones": [
                        {"id": "root", "parent": None, "position": [0, 0, 0]},
                        {"id": "head", "parent": "root", "position": [0, -18, 0]},
                    ],
                    "tracks": [
                        {"bone_id": "root", "keyframes": [{"t": 0, "angle": 0}, {"t": 0.5, "angle": 0.2}]}
                    ],
                },
                "vfx_preset": "spark",
                "patrol": {"axis": "x", "min": -80, "max": 80, "speed": 60},
                "script_id": "behaviors/hover.json",
                "asset_id": "neon-mat",
            },
        }
        edited = self.call("scene_edit", ui_entity_payload)
        self.assertTrue(edited["ok"], edited)
        self.assertEqual(edited["revision"], 4)

        # Also test legacy `script` alias reconciles cleanly to `script_id`
        alias_edit = self.call(
            "scene_edit",
            {
                "project_id": "ui-sync",
                "expected_revision": 4,
                "action": "upsert_entity",
                "scene_id": "main",
                "entity_id": "drone_alias",
                "entity": {
                    "id": "drone_alias",
                    "name": "Alias Drone",
                    "position": [0, 20, 0],
                    "script": "behaviors/hover.json",
                },
            },
        )
        self.assertTrue(alias_edit["ok"], alias_edit)
        alias_ent = next(
            e for e in alias_edit["project"]["scenes"][0]["entities"] if e["id"] == "drone_alias"
        )
        self.assertEqual(alias_ent["script_id"], "behaviors/hover.json")

        plan = self.call("playtest_plan", {"project_id": "ui-sync", "frames": 60})
        self.assertTrue(plan["ok"], plan)
        self.assertTrue(plan["passed"], plan["issues"])

        preflight = self.call("preflight", {"project_id": "ui-sync"})
        self.assertTrue(preflight["ok"], preflight)
        self.assertTrue(preflight["export_ready"], preflight["issues"])

    def test_bridge_run_output_dir_guards(self):
        self.create_project(template="rocko_3d", project_id="r3d-guard")

        # 1. Existing non-empty directory must be refused and untouched.
        existing_repo = Path(self.tmp.name) / "existing_user_repo"
        (existing_repo / "vendor").mkdir(parents=True)
        keep_file = existing_repo / "vendor" / "keep.txt"
        keep_file.write_text("do-not-delete", encoding="utf-8")
        refused = self.call(
            "bridge_run",
            {
                "project_id": "r3d-guard",
                "target": "rocko_3d",
                "action": "export_project",
                "output_dir": str(existing_repo),
            },
        )
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error"]["status"], 409)
        self.assertEqual(refused["error"]["code"], "output_exists")
        self.assertEqual(keep_file.read_text(encoding="utf-8"), "do-not-delete")

        # 2. Empty dedicated directory succeeds, writes marker, and allows re-export.
        dedicated = Path(self.tmp.name) / "dedicated_r3d_export"
        dedicated.mkdir()
        first = self.call(
            "bridge_run",
            {
                "project_id": "r3d-guard",
                "target": "rocko_3d",
                "action": "export_project",
                "output_dir": str(dedicated),
            },
        )
        self.assertTrue(first["ok"], first)
        self.assertTrue((dedicated / APP.bridges.EXPORT_MARKER_NAME).is_file())

        other_vendor = dedicated / "vendor" / "other.txt"
        other_vendor.parent.mkdir(parents=True)
        other_vendor.write_text("keep-me", encoding="utf-8")
        second = self.call(
            "bridge_run",
            {
                "project_id": "r3d-guard",
                "target": "rocko_3d",
                "action": "export_project",
                "output_dir": str(dedicated),
            },
        )
        self.assertTrue(second["ok"], second)
        self.assertEqual(other_vendor.read_text(encoding="utf-8"), "keep-me")

    def test_mutating_tools_preserve_temp_environment(self):
        sentinel_tmp = str(Path(self.tmp.name) / "custom_portable_tmp")
        with patch.dict(os.environ, {"TMPDIR": sentinel_tmp, "TEMP": sentinel_tmp, "TMP": sentinel_tmp}):
            self.create_project(project_id="tmp-check")
            edited = self.call(
                "scene_edit",
                {
                    "project_id": "tmp-check",
                    "expected_revision": 1,
                    "operation": "add_entity",
                    "entity": {"id": "e1", "name": "E1"},
                },
            )
            self.assertTrue(edited["ok"], edited)
            self.assertEqual(os.environ["TMPDIR"], sentinel_tmp)
            self.assertEqual(os.environ["TEMP"], sentinel_tmp)
            self.assertEqual(os.environ["TMP"], sentinel_tmp)

    def test_godot_fails_closed_without_checksum_asset(self):
        release_without_checksum = json.dumps({
            "tag_name": "4.8-stable",
            "assets": [
                {
                    "name": "Godot_v4.8-stable_linux.x86_64.zip",
                    "browser_download_url": "https://github.com/godotengine/godot/releases/download/4.8-stable/Godot_v4.8-stable_linux.x86_64.zip",
                }
            ],
        }).encode("utf-8")
        with patch.object(
            APP.bridges,
            "_http_open",
            side_effect=lambda req, timeout=120: _FakeHTTPResponse(release_without_checksum),
        ):
            res = self.call("bridge_install", {"target": "godot", "accept_license": True})
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"]["status"], 502)
        self.assertEqual(res["error"]["code"], "checksum_missing")
        self.assertFalse((self.data_dir / "runtime" / "godot").exists())

    def test_all_installers_require_explicit_accept_license_true(self):
        cases = [
            {"target": "godot"},
            {"target": "godot", "accept_license": False},
            {"target": "js_pack", "package_name": "three"},
            {"target": "js_pack", "package_name": "three", "accept_license": False},
        ]
        for args in cases:
            with self.subTest(args=args):
                res = self.call("bridge_install", args)
                self.assertFalse(res["ok"], res)
                self.assertEqual(res["error"]["status"], 400)
                self.assertEqual(res["error"]["code"], "license_required")

    def test_safe_extract_npm_tgz_sensitive_dotfiles_and_registry_staging(self):
        for bad_name in (".env", "./.env", ".env.local", ".ssh/id_rsa", "./.ssh/id_rsa", ".git/config"):
            with self.subTest(bad_name=bad_name):
                buf = io.BytesIO()
                with tarfile.open(fileobj=buf, mode="w:gz") as tf:
                    ti = tarfile.TarInfo(bad_name)
                    ti.size = 6
                    tf.addfile(ti, io.BytesIO(b"secret"))
                tgz = Path(self.tmp.name) / f"bad_{hashlib.sha256(bad_name.encode()).hexdigest()[:8]}.tgz"
                tgz.write_bytes(buf.getvalue())
                dest = Path(self.tmp.name) / f"out_{hashlib.sha256(bad_name.encode()).hexdigest()[:8]}"
                dest.mkdir()
                with self.assertRaises(APP.storage.StudioError) as ctx:
                    APP.bridges._safe_extract_npm_tgz(tgz, dest)
                self.assertEqual(ctx.exception.info["code"], "unsafe_archive_entry")

        # Pure-Python registry fallback: multi-token SRI, mkdtemp staging, zero ResourceWarnings, install_method output
        good_buf = io.BytesIO()
        with tarfile.open(fileobj=good_buf, mode="w:gz") as tf:
            pkg_bytes = json.dumps({"name": "three", "version": "0.170.0"}).encode("utf-8")
            ti = tarfile.TarInfo("./package/package.json")
            ti.size = len(pkg_bytes)
            tf.addfile(ti, io.BytesIO(pkg_bytes))
        tgz_bytes = good_buf.getvalue()
        sri_sha512 = "sha512-" + base64.b64encode(hashlib.sha512(tgz_bytes).digest()).decode("ascii")
        meta_json = json.dumps({
            "name": "three",
            "version": "0.170.0",
            "dist": {
                "tarball": "https://registry.npmjs.org/three/-/three-0.170.0.tgz",
                "integrity": f"sha256-ignored {sri_sha512}",
            },
        }).encode("utf-8")

        def fake_registry_http(req, timeout=120):
            if req.full_url.endswith("/latest"):
                return _FakeHTTPResponse(meta_json)
            return _FakeHTTPResponse(tgz_bytes)

        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always", ResourceWarning)
            with patch.object(APP.exports.shutil, "which", return_value=None), \
                 patch.object(APP.bridges, "_http_open", side_effect=fake_registry_http):
                res = self.call("bridge_install", {"target": "js_pack", "package_name": "three", "accept_license": True})
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["install_method"], "registry_tarball")
        self.assertTrue(res["packs"]["three"]["ready"])
        self.assertEqual([item for item in seen if issubclass(item.category, ResourceWarning)], [])

    def test_portable_drive_paths_and_sqlite_wal_busy_timeout(self):
        # Explicitly configured relocated non-C: workspace roots are accepted; unconfigured bare drives, C:, and system paths are rejected
        for root_env, ok_path in (("D:/games", "D:/games/demo"), ("/mnt/f/games", "/mnt/f/games/demo")):
            with patch.dict(os.environ, {"ROCKO_WORKSPACE_DIR": root_env}):
                resolved = APP.storage.contained_path(ok_path)
                self.assertTrue(resolved.is_absolute())
        for bad_path in ("D:/games/demo", "/mnt/f/games/demo", "C:/bad", "/mnt/c/bad", "/etc/passwd"):
            with self.assertRaises(APP.storage.StudioError):
                APP.storage.contained_path(bad_path)

        self.create_project(project_id="wal-check")
        db_file = self.data_dir / "game_studio.sqlite3"
        with APP.storage.database(db_file, write=False) as conn:
            self.assertIsNotNone(conn)
            jm = conn.execute("PRAGMA journal_mode").fetchone()[0]
            bt = conn.execute("PRAGMA busy_timeout").fetchone()[0]
            self.assertEqual(jm.lower(), "wal")
            self.assertEqual(bt, 30000)

    def test_build_audit_clean_project_and_exported_html5_bundle(self):
        self.create_project(template="phaser_2d", project_id="audit-clean")
        proj_audit = self.call("build_audit", {"project_id": "audit-clean"}, read_only=True)
        self.assertTrue(proj_audit["ok"], proj_audit)
        self.assertEqual(proj_audit["target_mode"], "project")
        self.assertGreaterEqual(proj_audit["score"], 90)
        self.assertEqual(proj_audit["grade"], "A")
        self.assertTrue(proj_audit["ship_ready"])
        self.assertEqual(proj_audit["metrics"]["critical_count"], 0)
        self.assertEqual(len(proj_audit["checklist"]), 6)

        export_dir = self.data_dir / "audit_clean_export"
        exported = self.call("export_html5", {"project_id": "audit-clean", "output_dir": str(export_dir)})
        self.assertTrue(exported["ok"], exported)

        exp_audit = self.call("build_audit", {"export_dir": str(export_dir)}, read_only=True)
        self.assertTrue(exp_audit["ok"], exp_audit)
        self.assertEqual(exp_audit["target_mode"], "export_dir")
        self.assertGreaterEqual(exp_audit["score"], 90)
        self.assertTrue(exp_audit["ship_ready"])
        self.assertTrue(exp_audit["metrics"]["csp_meta_present"])
        self.assertTrue(exp_audit["metrics"]["viewport_meta_present"])
        self.assertTrue(exp_audit["metrics"]["keyboard_ready"])
        self.assertEqual(exp_audit["metrics"]["external_url_count"], 0)
        self.assertEqual(exp_audit["metrics"]["missing_ref_count"], 0)
        self.assertLess(len(json.dumps(exp_audit, ensure_ascii=True).encode()), APP.RESPONSE_BYTES)

    def test_build_audit_catches_missing_assets_budgets_cdn_csp_and_frame_warnings(self):
        # 1. Exported folder with missing relative assets, oversized texture/audio, CDN leak, weak CSP, no viewport/input
        bad_dir = self.data_dir / "bad_export"
        bad_dir.mkdir(parents=True, exist_ok=True)
        (bad_dir / "huge_tex.png").write_bytes(b"\x89PNG\r\n\x1a\n" + (b"\x00" * (140 * 1024)))
        (bad_dir / "huge_sfx.wav").write_bytes(b"RIFF" + (b"\x00" * (160 * 1024)))
        (bad_dir / "styles.css").write_text(
            "body { background: url('./missing_bg.png'); }\n",
            encoding="utf-8",
        )
        (bad_dir / "game.js").write_text(
            "import { x } from './missing_mod.js';\n"
            "const bad = eval('1+1');\n"
            "document.body.innerHTML = '<span>hi</span>';\n",
            encoding="utf-8",
        )
        (bad_dir / "index.html").write_text(
            "<!doctype html><html><head>"
            "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src *; script-src 'unsafe-inline' 'unsafe-eval'\">"
            "<link rel=\"stylesheet\" href=\"./styles.css\">"
            "<script src=\"https://cdn.example.com/phaser.min.js\"></script>"
            "</head><body>"
            "<svg xmlns=\"http://www.w3.org/2000/svg\"></svg>"
            "<img src=\"./missing_hero.png\" onclick=\"start()\">"
            "<script type=\"module\" src=\"./game.js\"></script>"
            "</body></html>",
            encoding="utf-8",
        )
        res = self.call(
            "build_audit",
            {"export_dir": str(bad_dir), "max_texture_kb": 64, "max_audio_kb": 64},
            read_only=True,
        )
        self.assertTrue(res["ok"], res)
        self.assertFalse(res["ship_ready"])
        self.assertLess(res["score"], 50)
        finding_ids = {f["id"] for f in res["findings"]}
        self.assertIn("missing_relative_asset", finding_ids)
        self.assertIn("missing_css_asset", finding_ids)
        self.assertIn("missing_js_asset", finding_ids)
        self.assertIn("oversized_texture", finding_ids)
        self.assertIn("oversized_audio", finding_ids)
        self.assertIn("cdn_leak_html", finding_ids)
        self.assertIn("csp_unsafe_eval", finding_ids)
        self.assertIn("csp_weak_script_src", finding_ids)
        self.assertIn("inline_event_handler", finding_ids)
        self.assertIn("unsafe_eval_in_js", finding_ids)
        self.assertIn("innerhtml_in_js", finding_ids)
        self.assertIn("missing_viewport_meta", finding_ids)
        self.assertIn("no_input_handlers", finding_ids)
        # SVG XML namespace must NOT count as a CDN leak (only the 1 real CDN script)
        self.assertEqual(res["metrics"]["external_url_count"], 1)

        # 2. Saved project with frame-budget overload, script CSP/CDN issue, broken refs & undeclared asset license
        self.create_project(template="phaser_2d", project_id="audit-heavy")
        rev = 1
        sc = self.call(
            "script_write",
            {
                "project_id": "audit-heavy",
                "expected_revision": rev,
                "path": "scripts/bad.js",
                "content": "const url = 'https://cdn.example.com/data.json'; fetch(url); eval('1');",
            },
        )
        self.assertTrue(sc["ok"], sc)
        rev = sc["revision"]
        tex_file = self.data_dir / "big_sprite.png"
        tex_file.write_bytes(b"\x89PNG\r\n\x1a\n" + (b"\x01" * (90 * 1024)))
        imp = self.call(
            "asset_import",
            {
                "project_id": "audit-heavy",
                "expected_revision": rev,
                "asset_id": "big-tex",
                "name": "big_sprite.png",
                "path": str(tex_file),
            },
        )
        self.assertTrue(imp["ok"], imp)
        rev = imp["revision"]
        # Add 15 dynamic entities with VFX to trigger entity budget (max_entities_per_scene=12)
        for idx in range(12):
            ed = self.call(
                "scene_edit",
                {
                    "project_id": "audit-heavy",
                    "expected_revision": rev,
                    "operation": "add_entity",
                    "entity": {
                        "id": f"mob_{idx}",
                        "name": f"Mob {idx}",
                        "position": [100 + idx * 20, 200, 0],
                        "vfx_preset": "spark",
                        "physics": {"body_type": "dynamic"},
                    },
                },
            )
            self.assertTrue(ed["ok"], ed)
            rev = ed["revision"]

        proj_res = self.call(
            "build_audit",
            {"project_id": "audit-heavy", "max_texture_kb": 64, "max_entities_per_scene": 12},
            read_only=True,
        )
        self.assertTrue(proj_res["ok"], proj_res)
        self.assertFalse(proj_res["ship_ready"])
        proj_ids = {f["id"] for f in proj_res["findings"]}
        self.assertIn("scene_entity_budget", proj_ids)
        self.assertIn("oversized_texture", proj_ids)
        self.assertIn("undeclared_asset_license", proj_ids)
        self.assertIn("script_external_url", proj_ids)
        self.assertIn("script_unsafe_eval", proj_ids)
        self.assertIn("script_network_call", proj_ids)

    def test_audit_real_markup_and_unique_refs(self):
        (self.data_dir / "hero one.png").touch()
        (self.data_dir / "index.html").write_text("""
            <!-- <script src="//ignored.invalid"></script> -->
            <meta content="default-src 'none'" http-equiv=Content-Security-Policy>
            <meta name=viewport content="width=device-width">
            <img src=hero%20one.png?v=1><img data-src="unused.png" src=lost.png>
            <script src="//cdn.example/lib.js"></script>
            <style>canvas {touch-action:none;background:url(https://cdn.example/bg.png)}</style>
            <script>
            // https://example.org/docs pointerdown
            const ns = 'http://www.w3.org/2000/svg';
            import './missing.js';
            addEventListener('keydown', move);
            </script>""", encoding="utf-8")
        report = self.call("build_audit", {"export_dir": str(self.data_dir)})
        m = report["metrics"]
        self.assertEqual(m["external_url_count"], 2)
        self.assertEqual(m["missing_ref_count"], 2)
        self.assertTrue(m["keyboard_ready"] and m["viewport_meta_present"] and m["csp_meta_present"])
        self.assertFalse(m["touch_ready"])
        self.assertEqual(report["categories"]["csp_compliance"]["status"], "pass")

    def test_audit_policy_fallback_and_pointer_handler(self):
        (self.data_dir / "index.html").write_text("""
            <meta content="img-src 'self'" http-equiv="Content-Security-Policy">
            <canvas onpointerup="jump()"></canvas>
            <script>const src = 'https://cdn.example/a.js'</script>""", encoding="utf-8")
        report = self.call("build_audit", {"export_dir": str(self.data_dir)})
        self.assertTrue(report["metrics"]["touch_ready"])
        ids = {f["id"] for f in report["findings"]}
        self.assertTrue({"inline_event_handler", "csp_weak_script_src", "cdn_leak_js"} <= ids)

    def test_audit_large_game_data_and_exact_padded_budget(self):
        exact = base64.b64encode(bytes(32768)).decode()
        over = base64.b64encode(bytes(32769)).decode()
        audio = base64.b64encode(bytes(2048 * 1024 + 1)).decode()
        payload = json.dumps({"assets": [{"kind": "audio", "data": audio}]})
        (self.data_dir / "index.html").write_text(
            f'<script id="game-data" type="application/json">{payload}</script>'
            f'<img src="data:image/png;base64,{exact}">', encoding="utf-8")
        (self.data_dir / "theme.css").write_text(
            f'body{{background:url(data:image/png;base64,{over[:20]}\n{over[20:]})}}',
            encoding="utf-8")
        report = self.call("build_audit", {"export_dir": str(self.data_dir), "max_texture_kb": 32})
        self.assertEqual(report["metrics"]["textures_count"], 2)
        self.assertIn("oversized_embedded_audio", {f["id"] for f in report["findings"]})
        self.assertEqual([f["target"] for f in report["findings"] if f["id"] == "oversized_inline_texture"],
                         ["theme.css"])

    def test_audit_malformed_receipt_and_embedded_project(self):
        (self.data_dir / "receipt.json").write_text('{"files":[null]}', encoding="utf-8")
        (self.data_dir / "index.html").write_text(
            '<script id="game-data" type="application/json">{"project":{"scenes":[{}]}}</script>',
            encoding="utf-8")
        report = self.call("build_audit", {"export_dir": str(self.data_dir)})
        self.assertTrue({"invalid_receipt_json", "invalid_game_data"} <= {f["id"] for f in report["findings"]})

    def test_audit_ref_guards_and_file_limit(self):
        root = self.data_dir
        for ref in ("C:/blocked", "/mnt/c/blocked", "../outside", "%2e%2e/outside", "//server/share", "bad%00"):
            with patch.object(os, "lstat", side_effect=AssertionError("unexpected lookup")):
                self.assertIsNone(APP.exports._audit_file(root, root, ref))
        info = unittest.mock.Mock(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        with patch.object(os, "lstat", return_value=info):
            with self.assertRaises(APP.storage.StudioError):
                APP.storage.assert_no_symlinks(root)
        (root / "index.html").touch()
        (root / "game.js").touch()
        with patch.object(APP.exports, "_MAX_AUDIT_FILES", 1):
            report = self.call("build_audit", {"export_dir": str(root)})
        self.assertIn("audit_incomplete", {f["id"] for f in report["findings"]})

    def test_standalone_audit_budget_and_input(self):
        import shutil
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node binary not installed in this environment")
        source = (ROOT / "ui/app.js").read_text(encoding="utf-8")
        code = source[source.index("function computeLocalBuildAudit"):source.index("function renderBuildAudit")]
        code += """
        function clampNum(n, lo, hi, fallback) { return n ?? fallback; }
        const proj = {assets:[{kind:'audio',size_bytes:100000},{kind:'sprite',size_bytes:33000}],
          scripts:[{id:'ok',content:"const ns='http://www.w3.org/2000/svg'; // touch-action"}],
          scenes:[{entities:[{id:'player',script_id:'ok'},{script_id:'missing'}]}]};
        console.log(JSON.stringify(computeLocalBuildAudit(proj,{max_audio_kb:32,max_texture_kb:32})));
        """
        report = json.loads(subprocess.check_output([node_bin, "-"], input=code, text=True))
        self.assertFalse(report["metrics"]["touch_ready"])
        self.assertEqual(report["metrics"]["external_url_count"], 0)
        self.assertEqual(report["metrics"]["missing_ref_count"], 1)
        self.assertTrue({"oversized_texture", "oversized_audio"} <= {f["id"] for f in report["findings"]})

    def test_build_audit_validation_and_c_drive_blocking(self):
        missing_both = self.call("build_audit", {}, read_only=True)
        self.assertFalse(missing_both["ok"])
        self.assertEqual(missing_both["error"]["status"], 400)

        for bad_dir in ("C:/Windows/Temp", "/mnt/c/Users/Public", str(self.data_dir / "../escape")):
            with self.subTest(bad_dir=bad_dir):
                bad = self.call("build_audit", {"export_dir": bad_dir}, read_only=True)
                self.assertFalse(bad["ok"])
                self.assertEqual(bad["error"]["status"], 400)

        # UI Ship Audit panel and strict CSP hygiene
        ui_html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        ui_js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("unsafe-inline", ui_html)
        self.assertIn("bottom-pane-audit", ui_html)
        self.assertIn("tabular-nums", ui_html)
        self.assertIn("build_audit", ui_js)
        for ui_file in (ROOT / "ui").glob("*"):
            if ui_file.is_file():
                txt = ui_file.read_text(encoding="utf-8")
                for bad in ("innerHTML", "eval(", "new Function", "fetch(", "http://", "https://"):
                    self.assertNotIn(bad, txt, f"{ui_file.name} must not contain {bad}")

    def test_wave10_build_audit_js_asset_bases_comment_stripper_and_innerhtml_writes(self):
        bundle = self.data_dir / "nested_bundle"
        (bundle / "js").mkdir(parents=True)
        (bundle / "assets").mkdir(parents=True)
        (bundle / "assets" / "hero.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
        (bundle / "js" / "helper.js").write_text("export function go(n) { return n; }\n", encoding="utf-8")
        (bundle / "js" / "local_icon.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
        (bundle / "index.html").write_text(
            '<!doctype html><html><head>'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'self\'; style-src \'self\'; img-src \'self\'">'
            '</head><body><canvas tabindex="0"></canvas><script type="module" src="js/main.js"></script></body></html>',
            encoding="utf-8",
        )
        # 1) Nested JS file importing ./helper.js (relative to js/), loading assets/hero.png and ./assets/hero.png
        #    (relative to export_path), plus new URL('./local_icon.png', import.meta.url) (relative to js/),
        #    trailing // docs URL comment (NOT a CDN leak), and innerHTML READ (NOT an assignment)!
        (bundle / "js" / "main.js").write_text(
            "import { go } from './helper.js';\n"
            "const heroA = 'assets/hero.png';\n"
            "const heroB = './assets/hero.png';\n"
            "const localUrl = new URL('./local_icon.png', import.meta.url);\n"
            "go(1); // docs https://example.com/api-reference\n"
            "const tpl = `ok ${go(2) /* see https://example.com/notes */}`;\n"
            "const snapshot = document.body.innerHTML;\n"
            "const same = document.body.innerHTML === '';\n"
            "addEventListener('keydown', () => go(1));\n"
            "addEventListener('pointerdown', () => go(2));\n",
            encoding="utf-8",
        )
        clean = self.call("build_audit", {"export_dir": str(bundle)}, read_only=True)
        self.assertTrue(clean["ok"], clean)
        self.assertEqual(clean["findings"], [], f"Expected zero findings, got: {clean['findings']}")
        self.assertTrue(clean["ship_ready"])
        self.assertEqual(clean["metrics"]["missing_ref_count"], 0)
        self.assertEqual(clean["metrics"]["external_url_count"], 0)

        # 2) Missing ES import ./missing_mod.js (even if export_path/missing_mod.js exists!) MUST still fail,
        #    and real innerHTML/outerHTML writes (= and +=) + real quoted URLs MUST still be flagged!
        (bundle / "missing_mod.js").write_text("export const x = 1;\n", encoding="utf-8")
        (bundle / "js" / "bad.js").write_text(
            "import './missing_mod.js';\n"
            "const leak = 'https://cdn.example.com/app.js';\n"
            "el.innerHTML += '<b>x</b>';\n"
            "el.outerHTML = '<div>y</div>';\n",
            encoding="utf-8",
        )
        bad = self.call("build_audit", {"export_dir": str(bundle)}, read_only=True)
        self.assertTrue(bad["ok"], bad)
        bad_ids = {f["id"] for f in bad["findings"]}
        self.assertIn("missing_js_asset", bad_ids)
        self.assertIn("cdn_leak_js", bad_ids)
        self.assertIn("innerhtml_in_js", bad_ids)
        self.assertFalse(bad["ship_ready"])


if __name__ == "__main__":
    unittest.main()
