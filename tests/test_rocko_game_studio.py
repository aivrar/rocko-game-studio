"""Standard-library contract and workflow tests for Rocko Game Studio."""

import hashlib
import importlib.util
import json
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("rocko_game_studio_main", ROOT / "src" / "main.py")
APP = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(APP)


class GameStudioTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.tmp.cleanup)
        self.context = {"data_dir": self.tmp.name, "actor": "unittest"}

    def call(self, tool, arguments=None, **context):
        return APP.invoke(tool, arguments or {}, {**self.context, **context})

    def create_project(self, template="phaser_2d", project_id="test-game"):
        result = self.call("project_create", {"name": "Test Game", "project_id": project_id, "template": template})
        self.assertTrue(result["ok"])
        self.assertEqual(result["revision"], 1)
        return result

    def test_manifest_is_strict_and_complete(self):
        manifest = APP.MANIFEST
        self.assertEqual(manifest["app_id"], "rocko-game-studio")
        self.assertEqual(manifest["version"], "0.2.2")
        tools = {entry["name"]: entry for entry in manifest["tools"]}
        self.assertEqual(len(tools), 14)
        forbidden = {"minLength", "maxLength", "minItems", "maxItems", "pattern"}
        for entry in tools.values():
            with self.subTest(tool=entry["name"]):
                for field_name, allow_open in (("input_schema", False), ("output_schema", True)):
                    schemas = [(entry[field_name], 0)]
                    while schemas:
                        schema, depth = schemas.pop()
                        self.assertFalse(forbidden.intersection(schema))
                        if "object" in schema["type"]:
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
        output = Path(self.tmp.name) / "bundle"
        output.mkdir()
        exported = self.call("export_html5", {"project_id": "test-game", "output_dir": str(output)})
        self.assertTrue(exported["ok"])
        self.assertTrue((output / "index.html").is_file())
        self.assertEqual(len(exported["sha256"]), 64)

    def test_session_lock_and_runtime_report(self):
        self.create_project()
        locked = self.call("game_session_state", {"project_id": "test-game", "action": "lock", "expected_revision": 0})
        self.assertTrue(locked["ok"])
        other = self.call("game_session_state", {"project_id": "test-game", "action": "update", "cursor": [2, 3]}, actor="other")
        self.assertFalse(other["ok"])
        unlocked = self.call("game_session_state", {"project_id": "test-game", "action": "unlock", "expected_revision": 1})
        self.assertTrue(unlocked["ok"])
        status = self.call("runtime_status")
        self.assertTrue(status["ok"])
        self.assertEqual(status["version"], "0.2.2")

    def test_gelatin_template_playtest_preflight_and_export(self):
        templates = [
            {"id": "phaser_2d", "name": "2D Platformer", "mode": "2d", "gameplay": "platformer"},
            {"id": "threejs_3d", "name": "3D Explorer", "mode": "3d", "gameplay": "explorer"},
            {"id": "playcanvas_3d", "name": "Physics Sandbox", "mode": "3d", "gameplay": "sandbox"},
            {"id": "godot_bridge", "name": "Top-Down Arena", "mode": "2d", "gameplay": "top_down"},
            {"id": "gelatin_3d", "name": "Gelatin 3D (Zero-Dep WebGPU)", "mode": "3d", "gameplay": "explorer"},
        ]
        for tool in ("project_list", "runtime_status"):
            with self.subTest(tool=tool):
                result = self.call(tool)
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["templates"], templates)

        project = self.create_project(template="gelatin_3d")["project"]
        self.assertEqual((project["template"], project["mode"], project["gameplay"]),
                         ("gelatin_3d", "3d", "explorer"))
        arguments = {"project_id": project["project_id"], "expected_revision": 1}
        playtest = self.call("playtest_plan", {**arguments, "frames": 60})
        self.assertTrue(playtest["ok"], playtest)
        self.assertTrue(playtest["passed"], playtest["issues"])
        self.assertEqual(playtest["simulation"]["frames"], 60)
        preflight = self.call("preflight", arguments)
        self.assertTrue(preflight["ok"], preflight)
        self.assertTrue(preflight["export_ready"], preflight["issues"])

        output = Path(self.tmp.name) / "gelatin-bundle"
        exported = self.call("export_html5", {**arguments, "output_dir": str(output)})
        self.assertTrue(exported["ok"], exported)
        index = (output / "index.html").read_bytes()
        self.assertTrue(index.startswith(b"<!doctype html>"))
        self.assertIn(b"<canvas ", index)
        data = index.split(b'<script id="game-data" type="application/json">', 1)[1].split(b"</script>", 1)[0]
        self.assertEqual(json.loads(data)["project"]["template"], "gelatin_3d")
        self.assertEqual(exported["sha256"], hashlib.sha256(index).hexdigest())

    def test_raea_read_only_bridge_status_and_plan(self):
        project = self.create_project(template="gelatin_3d")["project"]
        output = Path(self.tmp.name) / "raea-handoff"
        metadata = {
            "source": "shinyobjectz/raea",
            "license": "FSL-1.1-ALv2 (converts to Apache-2.0 after 2 years) — user-installed external React/TS + Rust/Bevy GPU runtime",
            "bundled": False,
        }
        for executable in (None, "/usr/local/bin/raea"):
            with self.subTest(executable=executable):
                expected = {**metadata, "ready": executable is not None,
                            "command": "raea" if executable else None}
                for tool in ("bridge_status", "runtime_status"):
                    with patch.object(APP.exports.shutil, "which", side_effect={"raea": executable}.get) as which:
                        status = self.call(tool, read_only=True)
                    which.assert_any_call("raea")
                    self.assertTrue(status["ok"], status)
                    self.assertEqual(status["bridges"]["raea"], expected)

                with patch.object(APP.exports.shutil, "which", return_value=executable) as which:
                    result = self.call("bridge_sync_plan", {
                        "project_id": project["project_id"], "target": "raea", "output_dir": str(output),
                    }, read_only=True)
                which.assert_called_once_with("raea")
                self.assertTrue(result["ok"], result)
                plan = result["plan"]
                self.assertEqual(plan["target"], "raea")
                self.assertEqual(plan["engine"], "raea")
                self.assertEqual({key: plan[key] for key in expected}, {**expected, "command": executable})
                self.assertTrue(any("FSL-1.1-ALv2" in step for step in plan["steps"]))
                self.assertEqual(plan["scenes"], [{
                    "id": scene["id"],
                    "entities": [{"id": entity["id"], "position": entity["position"]} for entity in scene["entities"]],
                } for scene in project["scenes"]])
                self.assertEqual(plan["files"], {})
                self.assertFalse(output.exists())

    def test_response_budget_and_warning_free_connections(self):
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always", ResourceWarning)
            self.create_project()
            for result in (self.call("project_list"), self.call("project_get", {"project_id": "test-game"}),
                           self.call("runtime_status")):
                self.assertLess(len(json.dumps(result, ensure_ascii=True).encode()), APP.RESPONSE_BYTES)
        self.assertEqual([item for item in seen if issubclass(item.category, ResourceWarning)], [])


if __name__ == "__main__":
    unittest.main()
