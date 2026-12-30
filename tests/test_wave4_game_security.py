"""Wave-4 security and reliability regression tests for Rocko Game Studio."""
from __future__ import annotations

import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import warnings
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("rocko_game_studio_wave4_main", ROOT / "src" / "main.py")
APP = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(APP)


def _make_tar_gz(entries: list[tuple[str, str, bytes | str]]) -> bytes:
    """Build a tar.gz from (name, kind['file'|'sym'], payload_or_linkname)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, kind, data in entries:
            ti = tarfile.TarInfo(name)
            if kind == "sym":
                ti.type = tarfile.SYMTYPE
                ti.linkname = str(data)
                tf.addfile(ti)
            else:
                payload = data if isinstance(data, bytes) else str(data).encode("utf-8")
                ti.size = len(payload)
                ti.mode = 0o755 if name.endswith("/raea") else 0o644
                tf.addfile(ti, io.BytesIO(payload))
    return buf.getvalue()


class Wave4GameSecurityTests(unittest.TestCase):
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
        self.context = {"data_dir": str(self.data_dir), "actor": "wave4"}

    def call(self, tool, arguments=None, **context):
        return APP.invoke(tool, arguments or {}, {**self.context, **context})

    # --- Defect 1: Overbroad portable root policy ---

    def test_portable_root_policy_denies_bare_drives_state_roots_and_sensitive_paths(self):
        self.assertFalse(hasattr(APP.storage, "_is_non_c_portable_path"))

        roots = APP.storage.effective_roots()
        for r in roots:
            self.assertFalse(APP.storage._is_bare_drive_or_state_root(r), f"bare/state root leaked: {r}")
            self.assertNotEqual(r, APP.storage.APP_ROOT)

        # Bare drives, unconfigured non-C drives, system/state roots, and sensitive Rocko folders must fail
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

        # Poisoned env vars cannot widen roots to bare drives or sensitive directories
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

        # Valid app data & explicit workspace/export paths continue to pass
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
        # Top-level APP_ROOT/data itself is a forbidden project root; dedicated child directory succeeds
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

    # --- Defect 2: Multi-hop symlink chain escape, broken & looping symlinks ---

    def _can_create_symlinks(self) -> bool:
        probe_target = self.tmp_path / "sym_probe_target.txt"
        probe_link = self.tmp_path / "sym_probe_link"
        probe_target.write_text("ok", encoding="utf-8")
        try:
            os.symlink(str(probe_target), probe_link)
            probe_link.unlink(missing_ok=True)
            return True
        except OSError:
            return False

    def test_raea_tar_extract_rejects_multihop_symlink_escape_broken_and_loop(self):
        # Multi-hop reverse-order attack:
        # 1) raea/sub/pwn -> dir_link/../../outside.txt (lexically stage/outside.txt, passes single-pass check!)
        # 2) raea/sub/dir_link -> .. (lexically stage, turns sub/pwn into stage/../../outside.txt -> ESCAPE!)
        outside_file = self.tmp_path / "outside.txt"
        outside_file.write_text("host-secret", encoding="utf-8")
        multihop_tar = _make_tar_gz([
            ("raea/bin/raea", "file", b"#!/bin/sh\necho ok\n"),
            ("raea/sub/pwn", "sym", "dir_link/../../outside.txt"),
            ("raea/sub/dir_link", "sym", ".."),
        ])
        loop_tar = _make_tar_gz([
            ("raea/bin/raea", "file", b"#!/bin/sh\necho ok\n"),
            ("raea/share/a", "sym", "b"),
            ("raea/share/b", "sym", "a"),
        ])
        broken_tar = _make_tar_gz([
            ("raea/bin/raea", "file", b"#!/bin/sh\necho ok\n"),
            ("raea/share/dangling", "sym", "nonexistent_target"),
        ])
        valid_tar = _make_tar_gz([
            ("raea/bin/raea", "file", b"#!/bin/sh\necho ok\n"),
            ("raea/share/valid_link", "sym", "../bin/raea"),
        ])

        if self._can_create_symlinks():
            for label, payload in (("multihop", multihop_tar), ("loop", loop_tar), ("broken", broken_tar)):
                with self.subTest(case=label):
                    arc = self.tmp_path / f"{label}.tar.gz"
                    arc.write_bytes(payload)
                    stage = self.tmp_path / f"stage_{label}"
                    stage.mkdir()
                    with self.assertRaises(APP.storage.StudioError) as ctx:
                        APP.bridges._safe_extract_raea_tar_gz(arc, stage)
                    self.assertEqual(ctx.exception.info["code"], "unsafe_archive")

            # Valid internal symlink still extracts cleanly
            ok_arc = self.tmp_path / "valid.tar.gz"
            ok_arc.write_bytes(valid_tar)
            ok_stage = self.tmp_path / "stage_valid"
            ok_stage.mkdir()
            final_bin = APP.bridges._safe_extract_raea_tar_gz(ok_arc, ok_stage)
            self.assertTrue(final_bin.is_file())
            self.assertTrue((ok_stage / "share" / "valid_link").is_symlink())
        else:
            # Windows without symlink privilege: simulate symlink table to exercise Pass-2 validation directly
            for label, payload, mode in (
                ("multihop", multihop_tar, "escape"),
                ("loop", loop_tar, "loop"),
                ("broken", broken_tar, "broken"),
            ):
                with self.subTest(case=label):
                    arc = self.tmp_path / f"sim_{label}.tar.gz"
                    arc.write_bytes(payload)
                    stage = self.tmp_path / f"sim_stage_{label}"
                    stage.mkdir()
                    fake_links: dict[Path, str] = {}
                    real_resolve = Path.resolve

                    def _fake_symlink(src, dst, _links=fake_links):
                        dst_p = Path(dst)
                        _links[dst_p] = str(src)
                        dst_p.write_text("symlink-stub", encoding="utf-8")

                    def _fake_resolve(self_path, strict=False, _links=fake_links, _mode=mode, _stage=stage):
                        if self_path in _links and strict:
                            if _mode == "escape" and self_path.name == "pwn":
                                return outside_file.resolve()
                            if _mode == "loop":
                                raise RuntimeError("Symlink loop")
                            if _mode == "broken":
                                raise FileNotFoundError("broken symlink")
                        return real_resolve(self_path, strict=strict)

                    with patch.object(os, "symlink", side_effect=_fake_symlink), \
                         patch.object(Path, "resolve", _fake_resolve):
                        with self.assertRaises(APP.storage.StudioError) as ctx:
                            APP.bridges._safe_extract_raea_tar_gz(arc, stage)
                    self.assertEqual(ctx.exception.info["code"], "unsafe_archive")

    # --- Defect 3: Strict _runtime_env allow-list, bounded capture, process-group kill ---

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

        # On Linux/WSL, /mnt/c entries are stripped from inherited PATH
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

            # 1. Bounded capture: child emits 256 KiB on stdout + 256 KiB on stderr; completes cleanly & truncated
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

            # 2. Timeout kills process tree cleanly and raises 504 execution_timeout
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

    # --- Defect 4: Per-target file locks & WSL /mnt/c/ PATH filter ---

    def test_target_lock_serializes_concurrent_ops_and_times_out_on_contention(self):
        active = 0
        max_concurrent = 0
        events = []

        def worker(idx):
            nonlocal active, max_concurrent
            with APP.bridges._target_lock(self.data_dir, "raea"):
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

            # Contention timeout returns 409 bridge_busy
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

    def test_wsl_mnt_c_interop_paths_filtered_for_raea_and_godot(self):
        with patch.object(APP.bridges, "_is_posix_host", return_value=True):
            raea_c = APP.bridges._resolve_raea_binary(
                self.data_dir, which_fn=lambda name: "/mnt/c/Users/dev/raea.exe"
            )
            self.assertIsNone(raea_c)

            godot_c = APP.bridges._resolve_godot_binary(
                self.data_dir, which_fn=lambda name: "/mnt/C/Program Files/Godot/godot4.exe"
            )
            self.assertIsNone(godot_c)

            raea_linux = APP.bridges._resolve_raea_binary(
                self.data_dir, which_fn=lambda name: "/usr/local/bin/raea"
            )
            self.assertIsNotNone(raea_linux)
            self.assertEqual(raea_linux["path"], "/usr/local/bin/raea")

            godot_linux = APP.bridges._resolve_godot_binary(
                self.data_dir, which_fn=lambda name: "/usr/bin/godot4" if name == "godot4" else None
            )
            self.assertIsNotNone(godot_linux)
            self.assertEqual(godot_linux["path"], "/usr/bin/godot4")


if __name__ == "__main__":
    unittest.main()
