"""Security and reliability regression tests for Rocko Game Studio."""
from __future__ import annotations

import importlib.util
import io
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import warnings
import zipfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("rocko_game_studio_wave4_main", ROOT / "src" / "main.py")
APP = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(APP)


class GameSecurityTests(unittest.TestCase):
    def setUp(self):
        base = ROOT / "data"
        base.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=base)
        self.addCleanup(self.tmp.cleanup)
        self.tmp_path = Path(self.tmp.name)
        self.shared_dir = self.tmp_path / "_shared_runtimes"
        self.data_dir = self.tmp_path / "studio_data"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        env_patch = patch.dict(os.environ, {"ROCKO_SHARED_RUNTIMES_DIR": str(self.shared_dir)})
        env_patch.start()
        self.addCleanup(env_patch.stop)
        self.context = {"data_dir": str(self.data_dir), "actor": "security-test"}

    def call(self, tool, arguments=None, **context):
        return APP.invoke(tool, arguments or {}, {**self.context, **context})

    def test_portable_root_policy_denies_bare_drives_state_roots_and_sensitive_paths(self):
        self.assertFalse(hasattr(APP.storage, "_is_non_c_portable_path"))

        roots = APP.storage.effective_roots()
        for r in roots:
            self.assertFalse(APP.storage._is_bare_drive_or_state_root(r), f"bare/state root leaked: {r}")
            self.assertNotEqual(r, APP.storage.APP_ROOT)

        denied = [
            "E:/",
            "E:\\",
            "D:/",
            "D:/random/project",
            "/mnt/e",
            "/mnt/f/games/demo",
            "/var/lib/agent-rocko",
            "/var/lib/agent-rocko/components",
            "/var/lib/agent-rocko/apps",
            "/var/lib/agent-rocko/apps/rocko-torrent/data",
            "/var/lib/agent-rocko/state",
            "/var/lib/agent-rocko/guardian-state",
            "/var/lib/agent-rocko/cli-sign-in.json",
            "E:/AgentRocko",
            "E:/AgentRocko/cli-sign-in.json",
            "E:/AgentRocko/state",
            "E:/AgentRocko/guardian-state",
            "E:/AgentRocko_apps",
            "E:/AgentRocko_apps/rocko-torrent",
            str(APP.storage.APP_ROOT),
            str(APP.storage.APP_ROOT / "src"),
            str(self.data_dir / "cli-sign-in.json"),
            str(self.data_dir / "components"),
            str(self.data_dir / "apps"),
            str(self.data_dir / "state"),
            str(self.data_dir / "guardian-state"),
            str(self.data_dir / "AgentRocko"),
            str(self.data_dir / "AgentRocko_apps"),
        ]
        for bad in denied:
            with self.subTest(bad=bad):
                with self.assertRaises(APP.storage.StudioError):
                    APP.storage.contained_path(bad)

        with patch.dict(
            os.environ,
            {
                "ROCKO_PORTABLE_ROOT": "E:/",
                "ROCKO_WORKSPACE_DIR": "E:/AgentRocko",
                "ROCKO_EXPORT_DIR": "E:/AgentRocko_apps",
                "ROCKO_APP_DATA_DIR": "E:/AgentRocko/guardian-state",
                "ROCKO_DATA_ROOT": "E:/",
            },
        ):
            for bad in ("E:/", "E:/AgentRocko/x", "E:/AgentRocko_apps/other", "E:/AgentRocko/guardian-state/x", "E:/random"):
                with self.subTest(poisoned=bad):
                    with self.assertRaises(APP.storage.StudioError):
                        APP.storage.contained_path(bad)

        valid_dir = self.data_dir / "my_game_workspace"
        valid_dir.mkdir()
        self.assertEqual(APP.storage.contained_path(str(valid_dir)), valid_dir)

        with patch.dict(os.environ, {"AR_STATE_ROOT": "E:/rocko_portable_state"}):
            self.assertTrue(
                str(APP.storage.contained_path("E:/rocko_portable_state/apps/rocko-game-studio/data/p1")).endswith("p1")
            )
            self.assertTrue(
                str(APP.storage.contained_path("E:/rocko_portable_state/workspaces/p1")).endswith("p1")
            )
            with self.assertRaises(APP.storage.StudioError):
                APP.storage.contained_path("E:/rocko_portable_state")
            with self.assertRaises(APP.storage.StudioError):
                APP.storage.contained_path("E:/rocko_portable_state/guardian-state/x")

    def test_project_create_and_bridge_status_reject_forbidden_roots(self):
        bad_create = self.call("project_create", {"name": "Bad Root", "root": str(APP.storage.APP_ROOT / "data")})
        self.assertFalse(bad_create["ok"])
        bad_core = self.call("project_create", {"name": "Core Root", "root": "E:/AgentRocko"})
        self.assertFalse(bad_core["ok"])

        good_root = self.data_dir / "valid_proj_root"
        good_root.mkdir()
        ok_create = self.call("project_create", {"name": "Good Root", "project_id": "good-root", "root": str(good_root)})
        self.assertTrue(ok_create["ok"], ok_create)

        bad_status = self.call("bridge_status", {"root": str(APP.storage.APP_ROOT / "data")})
        self.assertFalse(bad_status["ok"])
        bad_status2 = self.call("bridge_status", {"root": "E:/AgentRocko"})
        self.assertFalse(bad_status2["ok"])
        ok_status = self.call("bridge_status", {"root": str(good_root)})
        self.assertTrue(ok_status["ok"], ok_status)

    def test_godot_zip_and_npm_tgz_reject_symlinks_and_traversal(self):
        # 1. Symlink inside Godot zip archive
        bad_zip = self.tmp_path / "sym_godot.zip"
        with zipfile.ZipFile(bad_zip, "w") as zf:
            zi = zipfile.ZipInfo("Godot_v4.8-stable_linux.x86_64")
            zi.external_attr = (0o120777 & 0xFFFF) << 16
            zf.writestr(zi, "/etc/passwd")
        stage = self.tmp_path / "godot_stage"
        stage.mkdir()
        with self.assertRaises(APP.storage.StudioError) as ctx:
            APP.bridges._safe_extract_godot_zip(bad_zip, stage)
        self.assertEqual(ctx.exception.info["code"], "unsafe_archive")

        # 2. Traversal + symlink inside npm tgz
        for label, kind, name, data in (
            ("sym", tarfile.SYMTYPE, "package/escape", "../../etc/passwd"),
            ("trav", tarfile.REGTYPE, "package/../../evil.js", b"alert(1)"),
        ):
            with self.subTest(case=label):
                buf = io.BytesIO()
                with tarfile.open(fileobj=buf, mode="w:gz") as tf:
                    ti = tarfile.TarInfo(name)
                    ti.type = kind
                    if kind == tarfile.SYMTYPE:
                        ti.linkname = str(data)
                        tf.addfile(ti)
                    else:
                        ti.size = len(data)
                        tf.addfile(ti, io.BytesIO(data))
                tgz = self.tmp_path / f"{label}.tgz"
                tgz.write_bytes(buf.getvalue())
                dest = self.tmp_path / f"npm_{label}"
                dest.mkdir()
                with self.assertRaises(APP.storage.StudioError) as ctx2:
                    APP.bridges._safe_extract_npm_tgz(tgz, dest)
                self.assertEqual(ctx2.exception.info["code"], "unsafe_archive_entry")

    def test_runtime_env_strips_host_secrets_and_filters_wsl_path(self):
        runtime_dir = self.data_dir / "runtime"
        secret_vars = {
            "OPENAI_API_KEY": "sk-secret-openai",
            "ANTHROPIC_API_KEY": "sk-ant-secret",
            "GITHUB_TOKEN": "ghp_secret123",
            "AWS_SECRET_ACCESS_KEY": "aws-secret",
            "AR_AUTH_TOKEN": "rocko-internal-token",
            "CUSTOM_DB_PASSWORD": "db-password",
        }
        with patch.dict(os.environ, secret_vars):
            env = APP.bridges._runtime_env(runtime_dir)
        for key in secret_vars:
            self.assertNotIn(key, env)
        self.assertEqual(env["TMPDIR"], str(runtime_dir / "tmp"))
        self.assertEqual(env["TEMP"], str(runtime_dir / "tmp"))
        self.assertEqual(env["TMP"], str(runtime_dir / "tmp"))
        self.assertIn("XDG_CACHE_HOME", env)

        raw_path = os.pathsep.join(["/usr/local/bin", "/mnt/c/Windows/System32", "/usr/bin", "/mnt/C/Program Files/Node"])
        with patch.object(APP.bridges, "_is_posix_host", return_value=True), \
             patch.dict(os.environ, {"PATH": raw_path}):
            wsl_env = APP.bridges._runtime_env(runtime_dir)
        self.assertNotIn("/mnt/c", wsl_env["PATH"].lower())
        self.assertIn("/usr/bin", wsl_env["PATH"])

    def test_run_subprocess_bounded_capture_and_timeout_tree_kill(self):
        runtime_dir = self.data_dir / "runtime"
        env = APP.bridges._runtime_env(runtime_dir)

        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always", ResourceWarning)

            noisy = APP.bridges._run_subprocess(
                [sys.executable, "-c", "import sys; sys.stdout.write('A'*262144); sys.stderr.write('B'*262144)"],
                env=env,
                timeout=15,
            )
            self.assertEqual(noisy["returncode"], 0)
            self.assertLessEqual(len(noisy["stdout"]), APP.bridges.MAX_OUTPUT_CHARS)
            self.assertLessEqual(len(noisy["stderr"]), APP.bridges.MAX_OUTPUT_CHARS)
            self.assertIn("[truncated]", noisy["stdout"])
            self.assertIn("[truncated]", noisy["stderr"])

            child_code = (
                "import subprocess, sys, time; "
                "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
                "time.sleep(30)"
            )
            with self.assertRaises(APP.storage.StudioError) as ctx:
                APP.bridges._run_subprocess([sys.executable, "-c", child_code], env=env, timeout=0.6)
            self.assertEqual(ctx.exception.status, 504)
            self.assertEqual(ctx.exception.info["code"], "execution_timeout")

        self.assertEqual([w for w in seen if issubclass(w.category, ResourceWarning)], [])

    def test_target_lock_serializes_concurrent_ops_and_times_out_on_contention(self):
        active = 0
        max_concurrent = 0
        events = []

        def worker(idx):
            nonlocal active, max_concurrent
            with APP.bridges._target_lock(self.data_dir, "rocko_3d"):
                active += 1
                max_concurrent = max(max_concurrent, active)
                events.append(f"enter-{idx}")
                time.sleep(0.12)
                events.append(f"exit-{idx}")
                active -= 1

        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always", ResourceWarning)
            t1 = threading.Thread(target=worker, args=(1,))
            t2 = threading.Thread(target=worker, args=(2,))
            t1.start()
            t2.start()
            t1.join(timeout=5)
            t2.join(timeout=5)
            self.assertEqual(max_concurrent, 1)
            self.assertEqual(len(events), 4)

            entered = threading.Event()
            release = threading.Event()

            def holder():
                with APP.bridges._target_lock(self.data_dir, "godot"):
                    entered.set()
                    release.wait(timeout=5)

            th = threading.Thread(target=holder)
            th.start()
            self.assertTrue(entered.wait(timeout=2))
            try:
                with patch.object(APP.bridges, "_TARGET_LOCK_TIMEOUT", 0.15):
                    with self.assertRaises(APP.storage.StudioError) as ctx:
                        with APP.bridges._target_lock(self.data_dir, "godot"):
                            pass
                self.assertEqual(ctx.exception.status, 409)
                self.assertEqual(ctx.exception.info["code"], "bridge_busy")
            finally:
                release.set()
                th.join(timeout=5)

        self.assertEqual([w for w in seen if issubclass(w.category, ResourceWarning)], [])

    def test_wsl_mnt_c_interop_paths_filtered_for_godot_and_ffmpeg(self):
        with patch.object(APP.bridges, "_is_posix_host", return_value=True):
            godot_c = APP.bridges._resolve_godot_binary(
                self.data_dir, which_fn=lambda name: "/mnt/C/Program Files/Godot/godot4.exe"
            )
            self.assertIsNone(godot_c)

            ffmpeg_c = APP.bridges._resolve_ffmpeg_binary(
                which_fn=lambda name: "/mnt/c/ffmpeg/bin/ffmpeg.exe"
            )
            self.assertIsNone(ffmpeg_c)

            godot_linux = APP.bridges._resolve_godot_binary(
                self.data_dir, which_fn=lambda name: "/usr/bin/godot4" if name == "godot4" else None
            )
            self.assertIsNotNone(godot_linux)
            self.assertEqual(godot_linux["path"], "/usr/bin/godot4")

            ffmpeg_linux = APP.bridges._resolve_ffmpeg_binary(
                which_fn=lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None
            )
            self.assertEqual(ffmpeg_linux, "/usr/bin/ffmpeg")

    def test_kill_process_tree_never_calls_os_kill_on_windows(self):
        class _FakeProc:
            pid = 42424

            def wait(self, timeout=None):
                return 0

            def kill(self):
                pass

        with patch.object(os, "name", "nt"), \
             patch.object(os, "kill", side_effect=AssertionError("os.kill must never be called on nt")), \
             patch.object(APP.bridges.subprocess, "run") as mock_run:
            APP.bridges._kill_process_tree(_FakeProc())
            mock_run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
