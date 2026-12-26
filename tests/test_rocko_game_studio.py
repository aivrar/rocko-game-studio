"""Standard-library contract and workflow tests for Rocko Game Studio."""

import importlib.util
import json
import tempfile
import unittest
import warnings
from pathlib import Path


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
        self.assertEqual(manifest["version"], "0.1.0")
        tools = {entry["name"]: entry for entry in manifest["tools"]}
        self.assertEqual(len(tools), 14)
        for entry in tools.values():
            schema = entry["input_schema"]
            self.assertIs(schema["additionalProperties"], False)
            self.assertFalse({"minLength", "maxLength", "minItems", "maxItems", "pattern"} & set(json.dumps(schema).replace('"', ' ').split()))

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
        self.assertEqual(status["version"], "0.1.0")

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
