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


def _make_fake_raea_tar_gz(binary_script: str, *, include_extra_files=True, include_symlink=True) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        script_bytes = binary_script.encode("utf-8")
        info = tarfile.TarInfo("raea/bin/raea")
        info.size = len(script_bytes)
        info.mode = 0o755
        tf.addfile(info, io.BytesIO(script_bytes))

        if include_extra_files:
            so_bytes = b"\x7fELFfake-libraea-bundle"
            so_info = tarfile.TarInfo("raea/bin/libraea_bundle.so")
            so_info.size = len(so_bytes)
            so_info.mode = 0o644
            tf.addfile(so_info, io.BytesIO(so_bytes))

            sdk_js = b"export const raeaSdk = true;\n"
            sdk_info = tarfile.TarInfo("raea/share/raea/sdk/react/js/node_modules/bevy-react/cli.js")
            sdk_info.size = len(sdk_js)
            sdk_info.mode = 0o755
            tf.addfile(sdk_info, io.BytesIO(sdk_js))

            bun_tag = b"bun-tag-marker\n"
            tag_info = tarfile.TarInfo("raea/share/raea/sdk/react/js/node_modules/bevy-react/.bun-tag-deadbeef")
            tag_info.size = len(bun_tag)
            tag_info.mode = 0o644
            tf.addfile(tag_info, io.BytesIO(bun_tag))

            if include_symlink:
                sym_info = tarfile.TarInfo("raea/share/raea/sdk/react/js/node_modules/.bin/bevy-cli")
                sym_info.type = tarfile.SYMTYPE
                sym_info.linkname = "../bevy-react/cli.js"
                tf.addfile(sym_info)
    return buf.getvalue()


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
        self.assertEqual(manifest["version"], "0.3.6")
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
        self.assertEqual(status["version"], "0.3.6")
        self.assertEqual(status["shared_runtimes_dir"], str(self.shared_dir))
        self.assertIn("packs", status)

    def test_gelatin_template_playtest_preflight_and_export(self):
        templates = [
            {"id": "phaser_2d", "name": "2D Platformer", "mode": "2d", "gameplay": "platformer"},
            {"id": "threejs_3d", "name": "3D Explorer", "mode": "3d", "gameplay": "explorer"},
            {"id": "playcanvas_3d", "name": "Physics Sandbox", "mode": "3d", "gameplay": "sandbox"},
            {"id": "godot_bridge", "name": "Top-Down Arena", "mode": "2d", "gameplay": "top_down"},
            {"id": "gelatin_3d", "name": "Gelatin 3D (Zero-Dep WebGPU)", "mode": "3d", "gameplay": "explorer"},
            {"id": "raysynapse_3d", "name": "RaySynapse 3D (Photometric WebGPU)", "mode": "3d", "gameplay": "explorer"},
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

        output = self.data_dir / "gelatin-bundle"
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
        output = self.data_dir / "raea-handoff"
        metadata = {
            "source": "shinyobjectz/raea",
            "license": "FSL-1.1-ALv2 (converts to Apache-2.0 after 2 years) — user-installed external React/TS + Rust/Bevy GPU runtime",
            "bundled": False,
        }
        for executable in (None, "/usr/local/bin/raea"):
            with self.subTest(executable=executable):
                expected_subset = {
                    **metadata,
                    "ready": executable is not None,
                    "command": "raea" if executable else None,
                    "path": executable,
                    "version": None,
                    "location": "system_path" if executable else None,
                    "shared": False,
                    "installable": True,
                }
                for tool in ("bridge_status", "runtime_status"):
                    with patch.object(APP.exports.shutil, "which", side_effect={"raea": executable}.get) as which:
                        status = self.call(tool, read_only=True)
                    which.assert_any_call("raea")
                    self.assertTrue(status["ok"], status)
                    for key, val in expected_subset.items():
                        self.assertEqual(status["bridges"]["raea"][key], val)

                with patch.object(APP.exports.shutil, "which", return_value=executable) as which:
                    result = self.call("bridge_sync_plan", {
                        "project_id": project["project_id"], "target": "raea", "output_dir": str(output),
                    }, read_only=True)
                which.assert_called_once_with("raea")
                self.assertTrue(result["ok"], result)
                plan = result["plan"]
                self.assertEqual(plan["target"], "raea")
                self.assertEqual(plan["engine"], "raea")
                self.assertEqual(plan["ready"], executable is not None)
                self.assertEqual(plan["command"], executable)
                self.assertEqual(plan["source"], metadata["source"])
                self.assertEqual(plan["license"], metadata["license"])
                self.assertIs(plan["bundled"], False)
                self.assertTrue(any("FSL-1.1-ALv2" in step for step in plan["steps"]))
                self.assertEqual(plan["scenes"], [{
                    "id": scene["id"],
                    "entities": [{"id": entity["id"], "position": entity["position"]} for entity in scene["entities"]],
                } for scene in project["scenes"]])
                self.assertEqual(plan["files"], {})
                self.assertFalse(output.exists())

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

    def test_raea_license_gate_and_read_only_enforcement(self):
        self.create_project()
        for args in ({"target": "raea"}, {"target": "raea", "accept_license": False}):
            with self.subTest(args=args):
                res = self.call("bridge_install", args)
                self.assertFalse(res["ok"])
                self.assertEqual(res["error"]["code"], "license_required")
                self.assertEqual(res["error"]["repo"], "shinyobjectz/raea")
                self.assertEqual(res["error"]["repo_url"], "https://github.com/shinyobjectz/raea")
                self.assertIn("FSL-1.1-ALv2", res["error"]["license"])

        for tool, args in (
            ("bridge_install", {"target": "raea", "accept_license": True}),
            ("bridge_remove", {"target": "raea"}),
            ("bridge_run", {"project_id": "test-game", "target": "raea"}),
        ):
            with self.subTest(read_only_tool=tool):
                res = self.call(tool, args, read_only=True)
                self.assertFalse(res["ok"])
                self.assertEqual(res["error"]["status"], 403)
                self.assertEqual(res["error"]["code"], "read_only")

    def test_raea_sha256_mismatch_is_rejected_cleanly(self):
        archive_bytes = _make_fake_raea_tar_gz("#!/bin/sh\necho raea 0.2.0\n")
        release_json = json.dumps({
            "tag_name": "v0.2.0",
            "assets": [
                {
                    "name": "raea-0.2.0-linux-x86_64.tar.gz",
                    "browser_download_url": "https://github.com/shinyobjectz/raea/releases/download/v0.2.0/raea-0.2.0-linux-x86_64.tar.gz",
                },
                {
                    "name": "raea-0.2.0-linux-x86_64.tar.gz.sha256",
                    "browser_download_url": "https://github.com/shinyobjectz/raea/releases/download/v0.2.0/raea-0.2.0-linux-x86_64.tar.gz.sha256",
                },
            ],
        }).encode("utf-8")
        wrong_sha = ("0" * 64 + "  raea-0.2.0-linux-x86_64.tar.gz\n").encode("utf-8")

        def fake_http(req, timeout=120):
            url = req.full_url
            if url.endswith("/releases/latest"):
                return _FakeHTTPResponse(release_json)
            if url.endswith(".tar.gz.sha256"):
                return _FakeHTTPResponse(wrong_sha)
            if url.endswith(".tar.gz"):
                return _FakeHTTPResponse(archive_bytes)
            raise AssertionError(f"Unexpected URL: {url}")

        with patch.object(APP.bridges, "_http_open", side_effect=fake_http):
            res = self.call("bridge_install", {"target": "raea", "accept_license": True})
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"]["status"], 422)
        self.assertEqual(res["error"]["code"], "checksum_mismatch")
        self.assertFalse((self.shared_dir / "raea").exists())

    def test_raea_install_shared_reuse_live_run_and_remove(self):
        self.create_project(template="gelatin_3d", project_id="raea-demo")
        fake_raea_script = """#!/bin/sh
set -e
DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
if [ ! -f "$DIR/libraea_bundle.so" ]; then
  echo "no libraea_bundle.so beside bin/raea" >&2
  exit 2
fi
case "$1" in
  --version)
    echo "raea 0.2.0"
    exit 0
    ;;
  check)
    test -f "$2"
    echo "raea check OK: $2"
    exit 0
    ;;
  render)
    INPUT="$2"
    OUT="$4"
    test -f "$INPUT"
    printf 'FTYPMP4_FAKE_RENDER_%s' "$(basename "$INPUT")" > "$OUT"
    echo "rendered $OUT"
    exit 0
    ;;
  *)
    echo "unknown arg: $1" >&2
    exit 1
    ;;
esac
"""
        archive_bytes = _make_fake_raea_tar_gz(
            fake_raea_script, include_extra_files=True, include_symlink=(os.name != "nt")
        )
        archive_sha = hashlib.sha256(archive_bytes).hexdigest()
        release_json = json.dumps({
            "tag_name": "v0.2.0",
            "assets": [
                {
                    "name": "raea-0.2.0-linux-x86_64.tar.gz",
                    "browser_download_url": "https://github.com/shinyobjectz/raea/releases/download/v0.2.0/raea-0.2.0-linux-x86_64.tar.gz",
                },
                {
                    "name": "raea-0.2.0-linux-x86_64.tar.gz.sha256",
                    "browser_download_url": "https://github.com/shinyobjectz/raea/releases/download/v0.2.0/raea-0.2.0-linux-x86_64.tar.gz.sha256",
                },
            ],
        }).encode("utf-8")
        sha_bytes = f"{archive_sha}  raea-0.2.0-linux-x86_64.tar.gz\n".encode("utf-8")

        def fake_http(req, timeout=120):
            url = req.full_url
            if url.endswith("/releases/latest"):
                return _FakeHTTPResponse(release_json)
            if url.endswith(".tar.gz.sha256"):
                return _FakeHTTPResponse(sha_bytes)
            if url.endswith(".tar.gz"):
                return _FakeHTTPResponse(archive_bytes)
            raise AssertionError(f"Unexpected URL: {url}")

        def win_fake_raea_proc(cmd, *, cwd=None, env=None, timeout=60):
            bin_dir = Path(cmd[0]).parent
            self.assertTrue((bin_dir / "libraea_bundle.so").is_file())
            if cmd[1] == "--version":
                return {"command": [str(p) for p in cmd], "returncode": 0, "stdout": "raea 0.2.0\n", "stderr": ""}
            if cmd[1] == "check":
                self.assertTrue(Path(cmd[2]).is_file())
                return {"command": [str(p) for p in cmd], "returncode": 0, "stdout": f"raea check OK: {cmd[2]}\n", "stderr": ""}
            if cmd[1] == "render":
                self.assertTrue(Path(cmd[2]).is_file())
                Path(cmd[4]).write_bytes(f"FTYPMP4_FAKE_RENDER_{Path(cmd[2]).name}".encode("utf-8"))
                return {"command": [str(p) for p in cmd], "returncode": 0, "stdout": f"rendered {cmd[4]}\n", "stderr": ""}
            raise AssertionError(f"Unexpected raea command: {cmd}")

        proc_ctx = patch.object(APP.bridges, "_run_subprocess", side_effect=win_fake_raea_proc) if os.name == "nt" else nullcontext()

        with proc_ctx:
            with patch.object(APP.bridges, "_http_open", side_effect=fake_http):
                installed = self.call("bridge_install", {"target": "raea", "accept_license": True})
            self.assertTrue(installed["ok"], installed)
            self.assertTrue(installed["installed"])
            self.assertFalse(installed["reused"])
            self.assertTrue(installed["shared"])
            self.assertEqual(installed["version"], "v0.2.0")
            self.assertEqual(installed["sha256"], archive_sha)
            self.assertTrue(installed["smoke_check"]["passed"])

            # Verify bundle files: bin/raea (0o755 on POSIX), bin/libraea_bundle.so, share/ dotfiles & internal symlink.
            bin_path = self.shared_dir / "raea" / "bin" / "raea"
            so_path = self.shared_dir / "raea" / "bin" / "libraea_bundle.so"
            bun_tag = self.shared_dir / "raea" / "share/raea/sdk/react/js/node_modules/bevy-react/.bun-tag-deadbeef"
            internal_sym = self.shared_dir / "raea" / "share/raea/sdk/react/js/node_modules/.bin/bevy-cli"
            self.assertTrue(bin_path.is_file())
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(bin_path.stat().st_mode) & 0o111, 0o111)
                self.assertTrue(internal_sym.is_symlink())
            self.assertTrue(so_path.is_file())
            self.assertTrue(bun_tag.is_file())
            receipt_path = self.shared_dir / "raea" / "install.json"
            self.assertTrue(receipt_path.is_file())
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            self.assertIs(receipt["managed"], True)
            self.assertEqual(receipt["backend"], "raea")
            self.assertEqual(receipt["install_root"], str(self.shared_dir / "raea"))
            self.assertEqual(receipt["entrypoint_path"], str(bin_path))

            # bridge_status and runtime_status detect shared raea immediately.
            with patch.object(APP.exports.shutil, "which", return_value=None):
                bstat = self.call("bridge_status", read_only=True)
                rstat = self.call("runtime_status", read_only=True)
            for st in (bstat, rstat):
                self.assertTrue(st["ok"], st)
                self.assertTrue(st["bridges"]["raea"]["ready"])
                self.assertTrue(st["bridges"]["raea"]["shared"])
                self.assertEqual(st["bridges"]["raea"]["location"], "shared_runtime")
                self.assertEqual(st["bridges"]["raea"]["version"], "v0.2.0")
                self.assertEqual(st["bridges"]["raea"]["path"], str(bin_path))

            # Second studio data_dir sharing the same _shared_runtimes reuses without HTTP download.
            other_studio_data = Path(self.tmp.name) / "motion_studio_data"
            other_studio_data.mkdir()
            with patch.object(APP.bridges, "_http_open", side_effect=AssertionError("Should reuse without HTTP")):
                reused = self.call(
                    "bridge_install",
                    {"target": "raea", "accept_license": True},
                    data_dir=str(other_studio_data),
                )
            self.assertTrue(reused["ok"], reused)
            self.assertTrue(reused["reused"])
            self.assertTrue(reused["shared"])
            self.assertEqual(reused["path"], str(bin_path))

            # Live bridge_run export_and_render + raea check.
            run_res = self.call("bridge_run", {
                "project_id": "raea-demo",
                "target": "raea",
                "action": "export_and_render",
                "run_check": True,
                "fps": 30,
                "duration_frames": 60,
            })
            self.assertTrue(run_res["ok"], run_res)
            self.assertTrue(run_res["success"], run_res)
            self.assertEqual(run_res["returncode"], 0)
            self.assertTrue(run_res["output_exists"])
            self.assertGreater(run_res["output_size_bytes"], 0)
            self.assertEqual(len(run_res["output_sha256"]), 64)
            self.assertEqual(run_res["check_result"]["returncode"], 0)
            self.assertIn("raea check OK", run_res["check_result"]["stdout"])
            edit_tsx = Path(run_res["entry_path"]).read_text(encoding="utf-8")
            self.assertIn('from "raea"', edit_tsx)
            self.assertIn("registerRoot", edit_tsx)
            self.assertIn("Valkyrie Hyper-Racer", edit_tsx)

            # Remove shared raea and verify bridge_status flips back to ready=False.
            removed = self.call("bridge_remove", {"target": "raea"})
            self.assertTrue(removed["ok"], removed)
            self.assertTrue(removed["removed"])
            self.assertTrue(removed["shared"])
            with patch.object(APP.exports.shutil, "which", return_value=None):
                after = self.call("bridge_status", read_only=True)
            self.assertFalse(after["bridges"]["raea"]["ready"])

    def test_raea_unsafe_tar_archives_rejected(self):
        # 1. Escaping symlink
        bad_sym_buf = io.BytesIO()
        with tarfile.open(fileobj=bad_sym_buf, mode="w:gz") as tf:
            s = tarfile.TarInfo("raea/share/escape")
            s.type = tarfile.SYMTYPE
            s.linkname = "../../../../etc/passwd"
            tf.addfile(s)
        # 2. Sensitive dotfile (.ssh)
        bad_ssh_buf = io.BytesIO()
        with tarfile.open(fileobj=bad_ssh_buf, mode="w:gz") as tf:
            f = tarfile.TarInfo("raea/.ssh/id_rsa")
            f.size = 4
            tf.addfile(f, io.BytesIO(b"nope"))

        for label, payload in (("symlink_escape", bad_sym_buf.getvalue()), ("sensitive_ssh", bad_ssh_buf.getvalue())):
            with self.subTest(case=label):
                archive_path = Path(self.tmp.name) / f"{label}.tar.gz"
                archive_path.write_bytes(payload)
                extract_dir = Path(self.tmp.name) / f"extract_{label}"
                extract_dir.mkdir()
                with self.assertRaises(APP.storage.StudioError) as ctx:
                    APP.bridges._safe_extract_raea_tar_gz(archive_path, extract_dir)
                self.assertEqual(ctx.exception.info["code"], "unsafe_archive")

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
        for pack in ("three", "playcanvas", "phaser", "rapier", "gelatin", "rigby2d"):
            self.assertTrue(status["packs"][pack]["ready"], pack)
            self.assertEqual(status["packs"][pack]["version"], "1.2.3")
            self.assertEqual(status["packs"][pack]["location"], "app_runtime")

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
        for pack in ("three", "playcanvas", "phaser", "rapier", "gelatin", "rigby2d"):
            self.assertFalse(final_status["packs"][pack]["ready"], pack)

    def test_bridge_run_requires_installed_runtime(self):
        self.create_project()
        with patch.object(APP.exports.shutil, "which", return_value=None):
            for target in ("raea", "godot", "raysynapse"):
                with self.subTest(target=target):
                    res = self.call("bridge_run", {"project_id": "test-game", "target": target})
                    self.assertFalse(res["ok"])
                    self.assertEqual(res["error"]["status"], 412)
                    self.assertEqual(res["error"]["code"], "runtime_not_installed")

    def test_raysynapse_install_export_and_remove(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            entries = {
                "package/package.json": json.dumps({"name": "raysynapse", "version": "0.1.0-alpha.12"}).encode(),
                "package/dist/index.js": b"export const createRenderer = async () => ({});\nexport const checkSupport = async () => ({ ok: true });\nexport class RaySynapseError extends Error {}\n",
                "package/dist/raysynapse.js": b"export default {};\n",
                "package/dist/raysynapse.wasm": b"\x00asm\x01\x00\x00\x00",
                "package/cli/raysynapse.mjs": b"console.log('raysynapse');\n",
                "package/docs/index.md": b"# RaySynapse Docs\n",
                "package/LICENSE": b"MIT License\n",
                "package/NOTICES.md": b"Third-party notices\n",
            }
            for name, payload in entries.items():
                ti = tarfile.TarInfo(name)
                ti.size = len(payload)
                ti.mode = 0o644
                tf.addfile(ti, io.BytesIO(payload))
        tgz_bytes = buf.getvalue()
        tgz_sha = hashlib.sha256(tgz_bytes).hexdigest()
        sums_bytes = f"{tgz_sha}  raysynapse-0.1.0-alpha.12-npm.tgz\n".encode("utf-8")
        releases_json = json.dumps([
            {
                "tag_name": "v0.1.0-alpha.12",
                "draft": False,
                "prerelease": True,
                "assets": [
                    {
                        "name": "raysynapse-0.1.0-alpha.12-npm.tgz",
                        "browser_download_url": "https://github.com/georgevibing/raysynapse/releases/download/v0.1.0-alpha.12/raysynapse-0.1.0-alpha.12-npm.tgz",
                    },
                    {
                        "name": "SHA256SUMS.txt",
                        "browser_download_url": "https://github.com/georgevibing/raysynapse/releases/download/v0.1.0-alpha.12/SHA256SUMS.txt",
                    },
                ],
            }
        ]).encode("utf-8")

        # Decline license must fail cleanly
        declined = self.call("bridge_install", {"target": "raysynapse", "accept_license": False})
        self.assertFalse(declined["ok"])
        self.assertEqual(declined["error"]["code"], "license_required")

        # Checksum mismatch must fail cleanly without leaving partial install
        def fake_bad_open(req, timeout=120):
            url = req.full_url
            if "api.github.com" in url:
                return _FakeHTTPResponse(releases_json)
            if "SHA256SUMS" in url:
                return _FakeHTTPResponse(b"0" * 64 + b"  raysynapse-0.1.0-alpha.12-npm.tgz\n")
            return _FakeHTTPResponse(tgz_bytes)

        with patch.object(APP.bridges, "_http_open", side_effect=fake_bad_open):
            bad = self.call("bridge_install", {"target": "raysynapse", "accept_license": True})
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["error"]["code"], "checksum_mismatch")
        self.assertFalse((self.shared_dir / "raysynapse" / "sdk").exists())

        # Valid install into shared runtime
        def fake_good_open(req, timeout=120):
            url = req.full_url
            if "api.github.com" in url:
                return _FakeHTTPResponse(releases_json)
            if "SHA256SUMS" in url:
                return _FakeHTTPResponse(sums_bytes)
            return _FakeHTTPResponse(tgz_bytes)

        with patch.object(APP.bridges, "_http_open", side_effect=fake_good_open):
            inst = self.call("bridge_install", {"target": "raysynapse", "accept_license": True})
        self.assertTrue(inst["ok"], inst)
        self.assertTrue(inst["installed"])
        self.assertTrue(inst["shared"])
        self.assertFalse(inst["reused"])
        self.assertEqual(inst["version"], "0.1.0-alpha.12")
        self.assertEqual(inst["sha256"], tgz_sha)

        # Second call reuses without network
        reused = self.call("bridge_install", {"target": "raysynapse", "accept_license": True})
        self.assertTrue(reused["ok"], reused)
        self.assertTrue(reused["reused"])

        status = self.call("bridge_status", read_only=True)
        self.assertTrue(status["bridges"]["raysynapse"]["ready"])
        self.assertTrue(status["bridges"]["raysynapse"]["shared"])
        self.assertEqual(status["bridges"]["raysynapse"]["version"], "0.1.0-alpha.12")

        # Create RaySynapse 3D project, build sync plan, and export runnable WebGPU workspace
        created = self.create_project(template="raysynapse_3d", project_id="rs-showcase")
        self.assertEqual(created["project"]["mode"], "3d")
        plan = self.call("bridge_sync_plan", {"project_id": "rs-showcase", "target": "raysynapse"})
        self.assertTrue(plan["ok"], plan)
        self.assertTrue(plan["plan"]["ready"])
        self.assertIn("main.mjs", plan["plan"]["files"])

        run_res = self.call("bridge_run", {
            "project_id": "rs-showcase",
            "target": "raysynapse",
            "action": "export_project",
        })
        self.assertTrue(run_res["ok"], run_res)
        self.assertTrue(run_res["success"], run_res)
        ws = Path(run_res["workspace_dir"])
        self.assertTrue((ws / "index.html").is_file())
        self.assertTrue((ws / "main.mjs").is_file())
        self.assertTrue((ws / "serve.py").is_file())
        # Zero-bloat design: serve.py mounts the shared SDK directly instead of duplicating ~16 MB per export!
        self.assertFalse((ws / "vendor").exists())
        self.assertIn(
            json.dumps(str(self.shared_dir / "raysynapse" / "sdk")),
            (ws / "serve.py").read_text(encoding="utf-8"),
        )

        # Sibling viewer directory in _shared_runtimes/raysynapse/viewer must survive SDK removal
        sibling_viewer = self.shared_dir / "raysynapse" / "viewer"
        sibling_viewer.mkdir(parents=True, exist_ok=True)
        (sibling_viewer / "marker.txt").write_text("viewer-kept", encoding="utf-8")

        rem = self.call("bridge_remove", {"target": "raysynapse"})
        self.assertTrue(rem["ok"], rem)
        self.assertTrue(rem["removed"])
        self.assertTrue((sibling_viewer / "marker.txt").is_file())
        after = self.call("bridge_status", read_only=True)
        self.assertFalse(after["bridges"]["raysynapse"]["ready"])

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

    def test_bridge_run_output_dir_guards_and_vendor_preservation(self):
        self.create_project(template="raysynapse_3d", project_id="rs-guard")
        sdk_dir = self.shared_dir / "raysynapse" / "sdk"
        (sdk_dir / "dist").mkdir(parents=True, exist_ok=True)
        (sdk_dir / "package.json").write_text(json.dumps({"name": "raysynapse", "version": "0.1.0"}), encoding="utf-8")
        (sdk_dir / "dist" / "index.js").write_text("export const createRenderer = async () => ({});\n", encoding="utf-8")
        (sdk_dir / "dist" / "raysynapse.js").write_text("export default {};\n", encoding="utf-8")
        (sdk_dir / "install.json").write_text(json.dumps({"version": "0.1.0", "target": "raysynapse"}), encoding="utf-8")

        # 1. Existing non-empty directory with unrelated vendor/ must be refused and untouched.
        existing_repo = Path(self.tmp.name) / "existing_user_repo"
        (existing_repo / "vendor").mkdir(parents=True)
        keep_file = existing_repo / "vendor" / "keep.txt"
        keep_file.write_text("do-not-delete", encoding="utf-8")
        refused = self.call(
            "bridge_run",
            {
                "project_id": "rs-guard",
                "target": "raysynapse",
                "action": "export_project",
                "output_dir": str(existing_repo),
            },
        )
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error"]["status"], 409)
        self.assertEqual(refused["error"]["code"], "output_exists")
        self.assertEqual(keep_file.read_text(encoding="utf-8"), "do-not-delete")

        # 2. Empty dedicated directory succeeds, writes marker, and allows re-export.
        dedicated = Path(self.tmp.name) / "dedicated_rs_export"
        dedicated.mkdir()
        first = self.call(
            "bridge_run",
            {
                "project_id": "rs-guard",
                "target": "raysynapse",
                "action": "export_project",
                "output_dir": str(dedicated),
            },
        )
        self.assertTrue(first["ok"], first)
        self.assertTrue((dedicated / APP.bridges.EXPORT_MARKER_NAME).is_file())

        # Legacy vendor/raysynapse is cleaned up on re-export while vendor/other.txt is preserved!
        (dedicated / "vendor" / "raysynapse").mkdir(parents=True)
        (dedicated / "vendor" / "raysynapse" / "old.js").write_text("old", encoding="utf-8")
        other_vendor = dedicated / "vendor" / "other.txt"
        other_vendor.write_text("keep-me", encoding="utf-8")
        second = self.call(
            "bridge_run",
            {
                "project_id": "rs-guard",
                "target": "raysynapse",
                "action": "export_project",
                "output_dir": str(dedicated),
            },
        )
        self.assertTrue(second["ok"], second)
        self.assertFalse((dedicated / "vendor" / "raysynapse").exists())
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
            {"target": "raea"},
            {"target": "raea", "accept_license": False},
            {"target": "godot"},
            {"target": "godot", "accept_license": False},
            {"target": "raysynapse"},
            {"target": "raysynapse", "accept_license": False},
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
        source = (ROOT / "ui/app.js").read_text(encoding="utf-8")
        code = source[source.index("function computeLocalBuildAudit"):source.index("function renderBuildAudit")]
        code += """
        function clampNum(n, lo, hi, fallback) { return n ?? fallback; }
        const proj = {assets:[{kind:'audio',size_bytes:100000},{kind:'sprite',size_bytes:33000}],
          scripts:[{id:'ok',content:"const ns='http://www.w3.org/2000/svg'; // touch-action"}],
          scenes:[{entities:[{id:'player',script_id:'ok'},{script_id:'missing'}]}]};
        console.log(JSON.stringify(computeLocalBuildAudit(proj,{max_audio_kb:32,max_texture_kb:32})));
        """
        report = json.loads(subprocess.check_output(["node", "-"], input=code, text=True))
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
