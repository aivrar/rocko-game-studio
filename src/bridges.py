"""Managed local engine bridges, built-in native MIT engines, and JS pack installer."""

import base64
import datetime
import fnmatch
import hashlib
import hmac
import json
import math
import os
import re
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from contextlib import contextmanager
from pathlib import Path

from .engine import identifier, xyz
from .storage import (
    StudioError,
    app_runtime_dir,
    assert_no_symlinks,
    contained_path,
    directory,
    evict_page_cache,
    invalid,
    is_forbidden_export_root,
    json_text,
    read_regular,
    shared_runtimes_dir,
    validate_runtime_dir,
)

_ORIG_SHUTIL_WHICH = shutil.which

ROCKO_3D_LICENSE_ID = "MIT"
ROCKO_3D_LICENSE = "MIT — Native Rocko WebGL2 Cook-Torrance PBR 3D Game Runtime & Exporter"

ROCKO_TRAILER_LICENSE_ID = "MIT"
ROCKO_TRAILER_LICENSE = "MIT — Native Rocko Gameplay Trailer & Promo Card Renderer (PNG + optional FFmpeg)"

GODOT_REPO = "godotengine/godot"
GODOT_REPO_URL = "https://github.com/godotengine/godot"
GODOT_RELEASES_API = "https://api.github.com/repos/godotengine/godot/releases/latest"
GODOT_LICENSE_ID = "MIT"
GODOT_LICENSE = "MIT — Godot Engine 4 (godotengine/godot)"

OTHER_COMMANDS = {
    "material_maker": ("material-maker", "material_maker"),
    "unity_mcp": ("unity-mcp", "unity_mcp"),
    "unreal_mcp": ("unreal-enginewire-mcp", "unreal-mcp", "enginewire"),
}
GODOT_COMMANDS = ("godot4", "godot", "godot-mono")
GODOT_MCP_COMMANDS = ("godot-ai-mcp", "godot-mcp")

LEGACY_TARGET_ALIASES = {
    "raea": "rocko_trailer",
    "raysynapse": "rocko_3d",
}
REMOVED_JS_PACKS = frozenset({"gelatin", "rigby2d"})

JS_PACK_SPECS = {
    "three": {
        "npm_package": "three",
        "candidates": ("three",),
        "license": "MIT",
        "repo": "mrdoob/three.js",
    },
    "playcanvas": {
        "npm_package": "playcanvas",
        "candidates": ("playcanvas",),
        "license": "MIT",
        "repo": "playcanvas/engine",
    },
    "phaser": {
        "npm_package": "phaser",
        "candidates": ("phaser",),
        "license": "MIT",
        "repo": "phaserjs/phaser",
    },
    "rapier": {
        "npm_package": "@dimforge/rapier3d-compat",
        "candidates": (
            "@dimforge/rapier3d-compat",
            "@dimforge/rapier2d-compat",
            "@dimforge/rapier3d",
            "rapier",
        ),
        "license": "Apache-2.0",
        "repo": "dimforge/rapier.js",
    },
}

ALLOWED_DOWNLOAD_HOSTS = frozenset(
    {
        "api.github.com",
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
        "github-releases.githubusercontent.com",
        "codeload.github.com",
        "registry.npmjs.org",
    }
)
# Godot 4 Linux x86_64 zip is ~64 MB compressed. Keep bounded streaming limits.
MAX_DOWNLOAD_BYTES = 2 * 1024 * 1024 * 1024
MAX_EXTRACTED_BYTES = 4 * 1024 * 1024 * 1024
MAX_EXTRACTED_FILES = 100_000
MAX_METADATA_BYTES = 4 * 1024 * 1024
SENSITIVE_ARCHIVE_NAMES = frozenset({".ssh", ".env", ".git"})
STREAM_CHUNK_BYTES = 256 * 1024
MAX_OUTPUT_CHARS = 4_000
MAX_CAPTURE_BYTES = 64 * 1024
OUTPUT_FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\.(?:mp4|mov|webm|png)\Z")
EXPORT_MARKER_NAME = ".rocko-bridge-export.json"
USER_AGENT = "RockoGameStudio/0.4.0"
_TARGET_LOCK_TIMEOUT = 30.0
_THREAD_LOCKS = {}
_THREAD_LOCKS_GUARD = threading.Lock()
_BASE_ENV_ALLOWLIST = frozenset(
    {
        "PATH",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "TZ",
        "TERM",
        "HOME",
        "USER",
        "LOGNAME",
        "DISPLAY",
        "WAYLAND_DISPLAY",
        "XDG_RUNTIME_DIR",
        "DBUS_SESSION_BUS_ADDRESS",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "NO_COLOR",
        "VK_ICD_FILENAMES",
        "VK_DRIVER_FILES",
        "WGPU_BACKEND",
        "WGPU_POWER_PREF",
        "MESA_GL_VERSION_OVERRIDE",
        "LIBGL_ALWAYS_SOFTWARE",
        "GALLIUM_DRIVER",
    }
)
_WIN_ENV_ALLOWLIST = frozenset(
    {
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "PROCESSOR_ARCHITECTURE",
        "NUMBER_OF_PROCESSORS",
        "OS",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "COMMONPROGRAMFILES",
    }
)


def _utc_now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _truncate(text, limit=MAX_OUTPUT_CHARS):
    if not text:
        return ""
    if len(text) <= limit:
        return text
    return text[: limit - 15] + "\n...[truncated]"


def _validate_download_url(url):
    if not isinstance(url, str) or not url.strip() or len(url) > 2048:
        raise StudioError(400, "invalid_url", "Download URL must be a bounded HTTPS URL.")
    parsed = urllib.parse.urlsplit(url.strip())
    host = (parsed.hostname or "").lower()
    allowed_host = host in ALLOWED_DOWNLOAD_HOSTS or host.endswith(".githubusercontent.com")
    if parsed.scheme != "https" or not allowed_host:
        raise StudioError(400, "invalid_url", f"Blocked non-GitHub or non-HTTPS download URL: {host or url}")
    if parsed.username or parsed.password or parsed.port not in (None, 443):
        raise StudioError(400, "invalid_url", "Download URL contains disallowed credentials or port.")
    return url.strip()


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        _validate_download_url(resolved)
        return super().redirect_request(req, fp, code, msg, headers, resolved)


def _http_open(request, timeout=120):
    opener = urllib.request.build_opener(_SafeRedirectHandler())
    return opener.open(request, timeout=timeout)


def fetch_json(url, *, timeout=30):
    safe_url = _validate_download_url(url)
    req = urllib.request.Request(
        safe_url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
    )
    try:
        with _http_open(req, timeout=timeout) as resp:
            raw = resp.read(MAX_METADATA_BYTES + 1)
    except urllib.error.HTTPError as err:
        raise StudioError(
            502, "download_failed", f"Upstream request failed with HTTP {err.code}.", url=safe_url
        ) from None
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise StudioError(
            502, "download_failed", f"Network request failed: {err}", url=safe_url
        ) from None
    if len(raw) > MAX_METADATA_BYTES:
        raise StudioError(413, "size_limit", "Release metadata exceeds size limit.")
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise StudioError(502, "invalid_release_metadata", "Release metadata was not valid JSON.") from None
    if not isinstance(parsed, dict):
        raise StudioError(502, "invalid_release_metadata", "Release metadata must be a JSON object.")
    return parsed


def fetch_text(url, *, timeout=30):
    safe_url = _validate_download_url(url)
    req = urllib.request.Request(safe_url, headers={"User-Agent": USER_AGENT})
    try:
        with _http_open(req, timeout=timeout) as resp:
            raw = resp.read(MAX_METADATA_BYTES + 1)
    except urllib.error.HTTPError as err:
        raise StudioError(
            502, "download_failed", f"Checksum download failed with HTTP {err.code}.", url=safe_url
        ) from None
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise StudioError(
            502, "download_failed", f"Checksum download failed: {err}", url=safe_url
        ) from None
    if len(raw) > MAX_METADATA_BYTES:
        raise StudioError(413, "size_limit", "Checksum file exceeds size limit.")
    return raw.decode("utf-8", errors="replace")


def download_to_file(url, dest_path, *, max_bytes=MAX_DOWNLOAD_BYTES, timeout=120):
    """Stream an HTTPS download directly to disk while computing SHA-256 and SHA-512."""
    safe_url = _validate_download_url(url)
    assert_no_symlinks(dest_path)
    req = urllib.request.Request(safe_url, headers={"User-Agent": USER_AGENT})
    h256 = hashlib.sha256()
    h512 = hashlib.sha512()
    total = 0
    try:
        with _http_open(req, timeout=timeout) as resp, open(dest_path, "wb") as out:
            while True:
                chunk = resp.read(STREAM_CHUNK_BYTES)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise StudioError(
                        413, "download_size_limit", f"Download exceeded {max_bytes} byte limit."
                    )
                out.write(chunk)
                h256.update(chunk)
                h512.update(chunk)
            out.flush()
            evict_page_cache(out.fileno(), size_bytes=total)
    except StudioError:
        dest_path.unlink(missing_ok=True)
        raise
    except urllib.error.HTTPError as err:
        dest_path.unlink(missing_ok=True)
        raise StudioError(
            502, "download_failed", f"Download failed with HTTP {err.code}.", url=safe_url
        ) from None
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        dest_path.unlink(missing_ok=True)
        raise StudioError(
            502, "download_failed", f"Download failed: {err}", url=safe_url
        ) from None
    if total == 0:
        dest_path.unlink(missing_ok=True)
        raise StudioError(502, "download_failed", "Downloaded archive was empty.")
    return {"size_bytes": total, "sha256": h256.hexdigest(), "sha512": h512.hexdigest()}


def _file_sha256(path):
    hasher = hashlib.sha256()
    total = 0
    with open(path, "rb") as stream:
        while True:
            chunk = stream.read(STREAM_CHUNK_BYTES)
            if not chunk:
                break
            total += len(chunk)
            hasher.update(chunk)
        evict_page_cache(stream.fileno(), size_bytes=total)
    return hasher.hexdigest()


def _parse_checksum_for_asset(text, asset_name, *, hex_len):
    gnu_pattern = re.compile(rf"^\s*([0-9a-fA-F]{{{hex_len}}})(?:\s+\*?(.+?))?\s*$")
    bsd_pattern = re.compile(rf"^\s*SHA(?:256|512)\s*\((.+?)\)\s*=\s*([0-9a-fA-F]{{{hex_len}}})\s*$", re.I)
    target_base = Path(asset_name).name
    single_candidates = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        bsd = bsd_pattern.match(line)
        if bsd:
            cleaned = bsd.group(1).strip()
            digest_hex = bsd.group(2).lower()
            if cleaned == asset_name or Path(cleaned).name == target_base:
                return digest_hex
            continue
        match = gnu_pattern.match(line)
        if not match:
            continue
        digest_hex = match.group(1).lower()
        name_col = (match.group(2) or "").strip()
        if name_col:
            cleaned = name_col.lstrip("*").strip()
            if cleaned == asset_name or Path(cleaned).name == target_base:
                return digest_hex
            single_candidates.append((digest_hex, cleaned))
        else:
            single_candidates.append((digest_hex, ""))
    if len(single_candidates) == 1 and single_candidates[0][1] == "":
        return single_candidates[0][0]
    raise StudioError(
        422,
        "checksum_invalid",
        f"Could not find a valid {hex_len * 4}-bit checksum entry for {asset_name}.",
    )


def _verify_checksum(actual_hex, expected_hex, *, algorithm, asset_name):
    if not hmac.compare_digest(actual_hex.lower(), expected_hex.lower()):
        raise StudioError(
            422,
            "checksum_mismatch",
            f"{algorithm.upper()} verification failed for {asset_name}.",
            algorithm=algorithm,
            asset_name=asset_name,
            expected_sha256=expected_hex.lower() if algorithm == "sha256" else None,
            actual_sha256=actual_hex.lower() if algorithm == "sha256" else None,
            expected=expected_hex.lower(),
            actual=actual_hex.lower(),
        )


def _ensure_safe_dir(path, *, mode=0o755, allow_hidden_leaf=False):
    validated = validate_runtime_dir(path, allow_hidden_leaf=allow_hidden_leaf)
    with directory(validated, create=True, mode=mode):
        pass
    return validated


def _write_json_atomic(path, payload):
    assert_no_symlinks(path)
    encoded = (json_text(payload) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".receipt-", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)
    return path


def _safe_member_relpath(raw_name, *, strip_root=None):
    cleaned = raw_name.replace("\\", "/")
    if cleaned.startswith("/") or re.match(r"^[A-Za-z]:", cleaned):
        raise StudioError(422, "unsafe_archive", f"Archive contains absolute path: {raw_name}")
    parts = [part for part in cleaned.split("/") if part and part != "."]
    if not parts:
        return None
    if any(part == ".." for part in parts):
        raise StudioError(422, "unsafe_archive", f"Archive contains path traversal: {raw_name}")
    if strip_root is not None:
        if parts[0] != strip_root:
            raise StudioError(422, "unsafe_archive", "Archive root directory mismatch.")
        parts = parts[1:]
        if not parts:
            return None
    for part in parts:
        lower = part.casefold()
        if lower in SENSITIVE_ARCHIVE_NAMES or lower.startswith(".env."):
            raise StudioError(422, "unsafe_archive", f"Archive contains sensitive path component: {raw_name}")
    return Path(*parts)


def _safe_extract_godot_zip(archive_path, stage_dir):
    """Safely extract Godot 4 Linux x86_64 binary from zip to stage_dir/bin/godot4."""
    total_expanded = 0
    try:
        zf = zipfile.ZipFile(archive_path, mode="r")
    except (zipfile.BadZipFile, OSError) as err:
        raise StudioError(422, "unsafe_archive", f"Invalid zip archive: {err}") from None
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_EXTRACTED_FILES:
            raise StudioError(413, "archive_too_large", "Archive exceeds file count limit.")
        binary_info = None
        for info in infos:
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise StudioError(422, "unsafe_archive", f"Zip archive contains symlink: {info.filename}")
            rel = _safe_member_relpath(info.filename)
            if rel is None or info.is_dir():
                continue
            name = rel.name
            lower = name.lower()
            if (
                fnmatch.fnmatch(name, "Godot_v*_linux.x86_64")
                or fnmatch.fnmatch(lower, "*linux*x86_64*")
                or lower in {"godot4", "godot"}
            ) and not lower.endswith((".txt", ".md", ".sha256", ".sha512")):
                if binary_info is None or "console" not in lower:
                    binary_info = info
        if binary_info is None:
            raise StudioError(
                502, "archive_missing_binary", "Godot zip archive did not contain a Linux x86_64 binary."
            )
        bin_path = stage_dir / "bin" / "godot4"
        bin_path.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(binary_info, "r") as src, open(bin_path, "wb") as out:
            while True:
                chunk = src.read(STREAM_CHUNK_BYTES)
                if not chunk:
                    break
                total_expanded += len(chunk)
                if total_expanded > MAX_EXTRACTED_BYTES:
                    raise StudioError(413, "archive_too_large", "Extracted binary exceeds size limit.")
                out.write(chunk)
            out.flush()
            evict_page_cache(out.fileno(), size_bytes=total_expanded)
        os.chmod(bin_path, 0o755)
        return bin_path


def _is_posix_host():
    return os.name != "nt"


def _is_wsl_c_interop_path(path_str):
    if not _is_posix_host() or not isinstance(path_str, str):
        return False
    norm = path_str.replace("\\", "/").strip().lower()
    return norm == "/mnt/c" or norm.startswith("/mnt/c/") or bool(re.match(r"^/+mnt/+c(?:/|$)", norm))


def _which_non_wsl_c(name, which_fn=shutil.which):
    if _is_posix_host() and which_fn is _ORIG_SHUTIL_WHICH:
        raw_path = os.environ.get("PATH", "")
        filtered = os.pathsep.join(
            entry for entry in raw_path.split(os.pathsep) if entry and not _is_wsl_c_interop_path(entry)
        )
        found = which_fn(name, path=filtered)
    else:
        found = which_fn(name)
    if found and _is_wsl_c_interop_path(found):
        return None
    return found


def _runtime_env(runtime_dir, extra=None):
    tmp_dir = _ensure_safe_dir(runtime_dir / "tmp")
    cache_dir = _ensure_safe_dir(runtime_dir / ".npm-cache", allow_hidden_leaf=True)
    xdg_root = _ensure_safe_dir(runtime_dir / "xdg")
    xdg_cache = _ensure_safe_dir(xdg_root / "cache")
    xdg_config = _ensure_safe_dir(xdg_root / "config")
    xdg_data = _ensure_safe_dir(xdg_root / "data")
    allowlist = _BASE_ENV_ALLOWLIST if _is_posix_host() else (_BASE_ENV_ALLOWLIST | _WIN_ENV_ALLOWLIST)
    env = {}
    for key, val in os.environ.items():
        upper = key.upper()
        if upper not in allowlist:
            continue
        if upper == "PATH" and _is_posix_host():
            val = os.pathsep.join(
                entry for entry in val.split(os.pathsep) if entry and not _is_wsl_c_interop_path(entry)
            )
        env[key] = val
    env.update(
        {
            "TMPDIR": str(tmp_dir),
            "TEMP": str(tmp_dir),
            "TMP": str(tmp_dir),
            "NPM_CONFIG_CACHE": str(cache_dir),
            "XDG_CACHE_HOME": str(xdg_cache),
            "XDG_CONFIG_HOME": str(xdg_config),
            "XDG_DATA_HOME": str(xdg_data),
        }
    )
    if extra:
        env.update(extra)
    return env


def _drain_pipe_bounded(stream, out_chunks, max_bytes=MAX_CAPTURE_BYTES):
    captured = 0
    truncated = False
    try:
        while True:
            chunk = stream.read(4096)
            if not chunk:
                break
            if isinstance(chunk, str):
                chunk = chunk.encode("utf-8", errors="replace")
            if captured < max_bytes:
                keep = max_bytes - captured
                if len(chunk) > keep:
                    out_chunks.append(chunk[:keep])
                    captured += keep
                    truncated = True
                else:
                    out_chunks.append(chunk)
                    captured += len(chunk)
            else:
                truncated = True
    except OSError:
        pass
    finally:
        try:
            stream.close()
        except OSError:
            pass
    if truncated:
        out_chunks.append(b"\n...[truncated]")


def _kill_process_tree(proc):
    if os.name != "nt":
        pid = getattr(proc, "pid", None)
        if pid is not None:
            try:
                os.killpg(pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError, OSError):
                pass
        try:
            proc.wait(timeout=1.0)
            return
        except subprocess.TimeoutExpired:
            pass
        if pid is not None:
            try:
                os.killpg(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass
    else:
        pid = getattr(proc, "pid", None)
        if pid is not None:
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                pass
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=5.0)
    except subprocess.TimeoutExpired:
        pass


def _run_subprocess(cmd, *, cwd=None, env=None, timeout=60):
    popen_kwargs = {
        "cwd": str(cwd) if cwd is not None else None,
        "env": env,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "start_new_session": True,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        proc = subprocess.Popen(cmd, **popen_kwargs)
    except FileNotFoundError as err:
        raise StudioError(412, "executable_not_found", f"Executable not found: {cmd[0]}") from err
    except OSError as err:
        raise StudioError(502, "execution_failed", f"Failed to execute {cmd[0]}: {err}") from None

    out_chunks = []
    err_chunks = []
    t_out = threading.Thread(target=_drain_pipe_bounded, args=(proc.stdout, out_chunks), daemon=True)
    t_err = threading.Thread(target=_drain_pipe_bounded, args=(proc.stderr, err_chunks), daemon=True)
    t_out.start()
    t_err.start()
    try:
        returncode = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        t_out.join(timeout=2.0)
        t_err.join(timeout=2.0)
        raise StudioError(504, "execution_timeout", f"Command timed out after {timeout}s: {cmd[0]}") from None
    except BaseException:
        _kill_process_tree(proc)
        t_out.join(timeout=2.0)
        t_err.join(timeout=2.0)
        raise
    else:
        t_out.join(timeout=2.0)
        t_err.join(timeout=2.0)
        if t_out.is_alive() or t_err.is_alive():
            _kill_process_tree(proc)
            t_out.join(timeout=1.0)
            t_err.join(timeout=1.0)

    stdout_text = b"".join(out_chunks).decode("utf-8", errors="replace")
    stderr_text = b"".join(err_chunks).decode("utf-8", errors="replace")
    return {
        "command": [str(part) for part in cmd],
        "returncode": returncode,
        "stdout": _truncate(stdout_text),
        "stderr": _truncate(stderr_text),
    }


def _smoke_check_binary(bin_path, *, flags_list, runtime_dir, display_path=None):
    env = _runtime_env(runtime_dir)
    last = None
    for flags in flags_list:
        res = _run_subprocess([str(bin_path), *flags], env=env, timeout=20)
        last = res
        if res["returncode"] == 0:
            output = (res["stdout"] or res["stderr"]).strip()
            cmd_label = [str(display_path or bin_path), *flags]
            return {
                "passed": True,
                "command": cmd_label,
                "returncode": 0,
                "output": _truncate(output, 500),
            }
    raise StudioError(
        502,
        "smoke_check_failed",
        f"Installed binary failed smoke check ({bin_path.name}).",
        returncode=last["returncode"] if last else -1,
        stderr=last["stderr"] if last else "",
        stdout=last["stdout"] if last else "",
    )


def _read_installed_runtime(install_dir, binary_name):
    """Return validated receipt + binary path if install_dir holds a clean install."""
    try:
        assert_no_symlinks(install_dir)
    except StudioError:
        return None
    if not install_dir.is_dir():
        return None
    receipt_path = install_dir / "install.json"
    bin_path = install_dir / "bin" / binary_name
    for candidate in (receipt_path, install_dir / "bin", bin_path):
        try:
            info = os.lstat(candidate)
        except FileNotFoundError:
            return None
        if stat.S_ISLNK(info.st_mode):
            return None
    if not receipt_path.is_file() or not bin_path.is_file():
        return None
    if not os.access(bin_path, os.X_OK):
        return None
    try:
        with directory(install_dir) as fd:
            raw = read_regular(fd, "install.json", 128 * 1024)
        data = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, StudioError):
        return None
    if not isinstance(data, dict):
        return None
    version = data.get("version") or data.get("tag") or data.get("tag_name")
    return {
        "install_dir": str(install_dir),
        "receipt_path": str(receipt_path),
        "path": str(bin_path),
        "version": str(version) if version is not None else None,
        "sha256": data.get("binary_sha256") or data.get("archive_sha256") or data.get("sha256"),
        "license": data.get("license_detail") or data.get("license"),
        "receipt": data,
    }


def _publish_stage_dir(stage_dir, target_dir):
    """Atomically swap stage_dir into target_dir without following symlinks."""
    assert_no_symlinks(target_dir.parent)
    backup_dir = None
    try:
        existing_info = os.lstat(target_dir)
    except FileNotFoundError:
        existing_info = None
    if existing_info is not None:
        if stat.S_ISLNK(existing_info.st_mode):
            raise invalid("Refusing to overwrite symlinked runtime directory.")
        backup_dir = Path(tempfile.mkdtemp(prefix=f".{target_dir.name}-old-", dir=str(target_dir.parent)))
        backup_dir.rmdir()
        os.rename(target_dir, backup_dir)
    try:
        os.rename(stage_dir, target_dir)
    except Exception:
        if backup_dir is not None and backup_dir.exists() and not target_dir.exists():
            os.rename(backup_dir, target_dir)
        raise
    else:
        if backup_dir is not None and backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)


def _probe_js_pack(pack_id, search_roots):
    spec = JS_PACK_SPECS[pack_id]
    for location, base_dir in search_roots:
        if base_dir is None:
            continue
        for candidate in spec["candidates"]:
            pkg_json = base_dir / "node_modules" / candidate / "package.json"
            try:
                with directory(pkg_json.parent) as fd:
                    manifest = json.loads(read_regular(fd, pkg_json.name, 128 * 1024))
                if isinstance(manifest, dict) and manifest.get("name") == candidate:
                    version = manifest.get("version")
                    return {
                        "ready": True,
                        "package": candidate,
                        "npm_package": spec["npm_package"],
                        "version": str(version) if version is not None else None,
                        "path": str(pkg_json.parent),
                        "license": spec["license"],
                        "repo": spec["repo"],
                        "location": location,
                        "installable": True,
                    }
            except (OSError, ValueError, StudioError):
                continue
    return {
        "ready": False,
        "package": None,
        "npm_package": spec["npm_package"],
        "version": None,
        "path": None,
        "license": spec["license"],
        "repo": spec["repo"],
        "location": None,
        "installable": True,
    }


def _resolve_godot_binary(data_dir, which_fn=shutil.which):
    runtime_dir = app_runtime_dir(data_dir)
    shared_dir = shared_runtimes_dir(data_dir)
    installed_app = _read_installed_runtime(runtime_dir / "godot", "godot4")
    if installed_app is not None:
        return {**installed_app, "location": "app_runtime", "shared": False, "command": "godot4"}
    installed_shared = _read_installed_runtime(shared_dir / "godot", "godot4")
    if installed_shared is not None:
        return {**installed_shared, "location": "shared_runtime", "shared": True, "command": "godot4"}
    for name in GODOT_COMMANDS:
        found = _which_non_wsl_c(name, which_fn=which_fn)
        if found:
            return {
                "path": found,
                "version": None,
                "sha256": None,
                "location": "system_path",
                "shared": False,
                "command": name,
            }
    return None


def _resolve_ffmpeg_binary(which_fn=shutil.which):
    return _which_non_wsl_c("ffmpeg", which_fn=which_fn)


def probe_bridges_and_packs(data_dir, root=None, *, which_fn=shutil.which):
    """Read-only probe across built-in native engines, SHARED_RUNTIMES, data/runtime, project root, and PATH."""
    shared_dir = shared_runtimes_dir(data_dir)
    runtime_dir = app_runtime_dir(data_dir)
    ffmpeg_path = _resolve_ffmpeg_binary(which_fn=which_fn)
    bridges = {}

    # Built-in native MIT 3D engine & exporter
    bridges["rocko_3d"] = {
        "ready": True,
        "command": "builtin",
        "path": "builtin://rocko_3d",
        "version": "0.4.0",
        "location": "builtin",
        "shared": True,
        "source": "rocko-game-studio",
        "license": ROCKO_3D_LICENSE,
        "license_id": ROCKO_3D_LICENSE_ID,
        "bundled": True,
        "installable": False,
        "replaces": ["raysynapse", "gelatin"],
    }

    # Built-in native MIT gameplay trailer & promo card renderer
    bridges["rocko_trailer"] = {
        "ready": True,
        "command": "ffmpeg" if ffmpeg_path else "stdlib_png_storyboard",
        "path": ffmpeg_path or "builtin://rocko_trailer",
        "version": "0.4.0",
        "location": "builtin",
        "shared": True,
        "source": "rocko-game-studio",
        "license": ROCKO_TRAILER_LICENSE,
        "license_id": ROCKO_TRAILER_LICENSE_ID,
        "bundled": True,
        "installable": False,
        "ffmpeg_ready": ffmpeg_path is not None,
        "ffmpeg_path": ffmpeg_path,
        "replaces": ["raea"],
    }

    # Godot 4 (MIT, optional 1-click install)
    godot_info = _resolve_godot_binary(data_dir, which_fn=which_fn)
    godot_mcp_cmd = None
    for name in GODOT_MCP_COMMANDS:
        if _which_non_wsl_c(name, which_fn=which_fn):
            godot_mcp_cmd = name
            break
    bridges["godot"] = {
        "ready": godot_info is not None,
        "command": godot_info["command"] if godot_info else None,
        "path": godot_info["path"] if godot_info else None,
        "version": godot_info["version"] if godot_info else None,
        "location": godot_info["location"] if godot_info else None,
        "source": GODOT_REPO,
        "repo_url": GODOT_REPO_URL,
        "license": GODOT_LICENSE,
        "license_id": GODOT_LICENSE_ID,
        "bundled": False,
        "installable": True,
        "mcp_ready": godot_mcp_cmd is not None,
        "mcp_command": godot_mcp_cmd,
    }

    # Optional external probe-only editor bridges
    for engine_name, names in OTHER_COMMANDS.items():
        cmd = None
        cmd_path = None
        for name in names:
            found = _which_non_wsl_c(name, which_fn=which_fn)
            if found:
                cmd = name
                cmd_path = found
                break
        bridges[engine_name] = {
            "ready": cmd is not None,
            "command": cmd,
            "path": cmd_path,
            "version": None,
            "location": "system_path" if cmd_path else None,
            "installable": False,
        }

    # Industry-standard JS Engine Packs
    search_roots = [("app_runtime", runtime_dir), ("shared_runtime", shared_dir)]
    if root is not None:
        search_roots.append(("project_root", Path(root)))
    packs = {pack_id: _probe_js_pack(pack_id, search_roots) for pack_id in JS_PACK_SPECS}

    return {
        "bridges": bridges,
        "packs": packs,
        "shared_runtimes_dir": str(shared_dir),
        "app_runtime_dir": str(runtime_dir),
    }


def _select_godot_assets(release):
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise StudioError(502, "release_asset_missing", "GitHub release contained no assets.")
    archive = next(
        (
            a for a in assets
            if isinstance(a, dict)
            and isinstance(a.get("name"), str)
            and fnmatch.fnmatch(a["name"], "Godot_v*_linux.x86_64.zip")
            and "mono" not in a["name"].lower()
        ),
        None,
    )
    if archive is None or not archive.get("browser_download_url"):
        raise StudioError(
            502,
            "release_asset_missing",
            "Latest Godot release did not include a Godot_v*_linux.x86_64.zip asset.",
        )
    archive_name = archive["name"]
    sha256_asset = next(
        (
            a for a in assets
            if isinstance(a, dict)
            and isinstance(a.get("name"), str)
            and (
                a["name"] == f"{archive_name}.sha256"
                or a["name"].upper().startswith("SHA256")
            )
        ),
        None,
    )
    sha512_asset = next(
        (
            a for a in assets
            if isinstance(a, dict)
            and isinstance(a.get("name"), str)
            and (
                a["name"] == "SHA512-SUMS.txt"
                or a["name"] == f"{archive_name}.sha512"
                or "sha512" in a["name"].lower()
            )
        ),
        None,
    )
    has_sha256 = bool(sha256_asset and sha256_asset.get("browser_download_url"))
    has_sha512 = bool(sha512_asset and sha512_asset.get("browser_download_url"))
    if not has_sha256 and not has_sha512:
        raise StudioError(
            502,
            "checksum_missing",
            "Latest Godot release is missing a required SHA-256 or SHA-512 checksum asset.",
            asset_name=archive_name,
        )
    return archive, sha256_asset, sha512_asset


def _install_godot(data_dir, *, accept_license=None, force=False):
    if accept_license is not True:
        raise StudioError(
            400,
            "license_required",
            "Installing Godot 4 (MIT) requires explicit license acceptance (accept_license=True).",
            target="godot",
            repo=GODOT_REPO,
            repo_url=GODOT_REPO_URL,
            license=GODOT_LICENSE,
            license_id=GODOT_LICENSE_ID,
        )
    runtime_dir = _ensure_safe_dir(app_runtime_dir(data_dir))
    godot_dir = runtime_dir / "godot"

    if not force:
        existing = _read_installed_runtime(godot_dir, "godot4")
        if existing is not None:
            return {
                "target": "godot",
                "installed": True,
                "reused": True,
                "shared": False,
                "version": existing["version"] or "unknown",
                "license": GODOT_LICENSE,
                "repo": GODOT_REPO,
                "path": existing["path"],
                "install_dir": existing["install_dir"],
                "receipt_path": existing["receipt_path"],
                "sha256": existing["sha256"] or "",
                "smoke_check": existing["receipt"].get("smoke_check", {"reused": True}),
            }

    release = fetch_json(GODOT_RELEASES_API)
    tag = str(release.get("tag_name") or release.get("name") or "latest")
    archive_asset, sha256_asset, sha512_asset = _select_godot_assets(release)
    archive_name = archive_asset["name"]

    stage_root = Path(tempfile.mkdtemp(prefix="_staging_godot_", dir=str(runtime_dir)))
    try:
        archive_file = stage_root / "godot.zip"
        dl = download_to_file(archive_asset["browser_download_url"], archive_file)

        if sha256_asset and sha256_asset.get("browser_download_url"):
            checksum_text = fetch_text(sha256_asset["browser_download_url"])
            expected = _parse_checksum_for_asset(checksum_text, archive_name, hex_len=64)
            _verify_checksum(dl["sha256"], expected, algorithm="sha256", asset_name=archive_name)
            checksum_verified = True
            checksum_algorithm = "sha256"
        elif sha512_asset and sha512_asset.get("browser_download_url"):
            checksum_text = fetch_text(sha512_asset["browser_download_url"])
            expected = _parse_checksum_for_asset(checksum_text, archive_name, hex_len=128)
            _verify_checksum(dl["sha512"], expected, algorithm="sha512", asset_name=archive_name)
            checksum_verified = True
            checksum_algorithm = "sha512"
        else:
            raise StudioError(
                502,
                "checksum_missing",
                "Latest Godot release is missing a required SHA-256 or SHA-512 checksum asset.",
                asset_name=archive_name,
            )

        extract_dir = stage_root / "install"
        extract_dir.mkdir(parents=True, exist_ok=True)
        staged_bin = _safe_extract_godot_zip(archive_file, extract_dir)
        final_bin_path = godot_dir / "bin" / "godot4"
        smoke = _smoke_check_binary(
            staged_bin, flags_list=[["--version"]], runtime_dir=runtime_dir, display_path=final_bin_path
        )
        binary_sha256 = _file_sha256(staged_bin)
        receipt = {
            "schema_version": 1,
            "target": "godot",
            "name": "godot4",
            "repo": GODOT_REPO,
            "repo_url": GODOT_REPO_URL,
            "license": GODOT_LICENSE_ID,
            "license_detail": GODOT_LICENSE,
            "license_accepted": True,
            "version": tag,
            "asset_name": archive_name,
            "archive_sha256": dl["sha256"],
            "archive_sha512": dl["sha512"],
            "archive_size_bytes": dl["size_bytes"],
            "binary_sha256": binary_sha256,
            "binary_path": str(final_bin_path),
            "checksum_verified": checksum_verified,
            "checksum_algorithm": checksum_algorithm,
            "smoke_check": smoke,
            "installed_by": "rocko-game-studio",
            "installed_at": _utc_now(),
        }
        _write_json_atomic(extract_dir / "install.json", receipt)
        _publish_stage_dir(extract_dir, godot_dir)
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)

    return {
        "target": "godot",
        "installed": True,
        "reused": False,
        "shared": False,
        "version": tag,
        "license": GODOT_LICENSE,
        "repo": GODOT_REPO,
        "path": str(godot_dir / "bin" / "godot4"),
        "install_dir": str(godot_dir),
        "receipt_path": str(godot_dir / "install.json"),
        "sha256": dl["sha256"],
        "smoke_check": smoke,
    }


def _safe_extract_npm_tgz(archive_path, dest_dir):
    """Safely extract an npm .tgz package archive without symlinks, devices, or path traversal."""
    total_bytes = 0
    file_count = 0
    dest_resolved = dest_dir.resolve()
    try:
        with tarfile.open(archive_path, mode="r:gz") as tf:
            for member in tf.getmembers():
                file_count += 1
                if file_count > MAX_EXTRACTED_FILES:
                    raise StudioError(413, "archive_file_limit", "npm archive exceeded file count limit.")
                if (
                    member.issym()
                    or member.islnk()
                    or member.isdev()
                    or member.ischr()
                    or member.isblk()
                    or member.isfifo()
                ):
                    raise StudioError(
                        422, "unsafe_archive_entry", f"Unsafe link/device entry in npm archive: {member.name!r}"
                    )
                raw_name = re.sub(r"^(\./)+", "", member.name)
                if not raw_name:
                    continue
                if raw_name.startswith("/") or "\\" in raw_name or "\x00" in raw_name or ":" in raw_name:
                    raise StudioError(422, "unsafe_archive_entry", f"Unsafe path in npm archive: {member.name!r}")
                parts = [p for p in raw_name.split("/") if p and p != "."]
                if not parts or any(
                    p == ".." or p.lower() in SENSITIVE_ARCHIVE_NAMES or p.lower().startswith(".env.")
                    for p in parts
                ):
                    raise StudioError(422, "unsafe_archive_entry", f"Restricted path in npm archive: {member.name!r}")
                target = (dest_resolved / Path(*parts)).resolve()
                if not target.is_relative_to(dest_resolved):
                    raise StudioError(422, "unsafe_archive_entry", f"Escaping path in npm archive: {member.name!r}")
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                if not member.isreg():
                    continue
                if member.size > MAX_EXTRACTED_BYTES:
                    raise StudioError(413, "archive_size_limit", "npm archive exceeded extracted byte limit.")
                target.parent.mkdir(parents=True, exist_ok=True)
                src_f = tf.extractfile(member)
                if src_f is None:
                    continue
                written = 0
                with src_f, open(target, "wb") as out_f:
                    while True:
                        chunk = src_f.read(STREAM_CHUNK_BYTES)
                        if not chunk:
                            break
                        written += len(chunk)
                        total_bytes += len(chunk)
                        if total_bytes > MAX_EXTRACTED_BYTES:
                            raise StudioError(413, "archive_size_limit", "npm archive exceeded extracted byte limit.")
                        out_f.write(chunk)
                    out_f.flush()
                    evict_page_cache(out_f.fileno(), size_bytes=written)
    except StudioError:
        raise
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise StudioError(422, "invalid_archive", f"Failed extracting npm package archive: {exc}") from None


def _install_js_pack_from_registry(runtime_dir, npm_package):
    """Pure-Python SRI-verified tarball installer from registry.npmjs.org (no npm/Node required)."""
    encoded_pkg = urllib.parse.quote(npm_package, safe="@/")
    meta_url = f"https://registry.npmjs.org/{encoded_pkg}/latest"
    meta = fetch_json(meta_url, timeout=30)
    dist = meta.get("dist")
    if not isinstance(dist, dict) or not isinstance(dist.get("tarball"), str):
        raise StudioError(
            502,
            "invalid_release_metadata",
            f"npm registry metadata for {npm_package} lacked dist.tarball.",
            package=npm_package,
        )
    tarball_url = dist["tarball"]
    integrity = str(dist.get("integrity") or "").strip()
    shasum = str(dist.get("shasum") or "").strip().lower()

    stage_root = Path(tempfile.mkdtemp(prefix="_staging_npm_", dir=str(runtime_dir)))
    try:
        tgz_path = stage_root / "pkg.tgz"
        dl = download_to_file(tarball_url, tgz_path, timeout=120)
        sha512_token = next((tok for tok in integrity.split() if tok.startswith("sha512-")), None)
        if sha512_token:
            try:
                expected_hex = base64.b64decode(sha512_token[len("sha512-"):], validate=True).hex()
            except Exception:
                raise StudioError(
                    422, "checksum_invalid", f"Malformed SRI sha512 integrity for {npm_package}."
                ) from None
            _verify_checksum(dl["sha512"], expected_hex, algorithm="sha512", asset_name=npm_package)
        elif shasum and re.fullmatch(r"[0-9a-f]{40}", shasum):
            h1 = hashlib.sha1()
            with open(tgz_path, "rb") as stream:
                while True:
                    chunk = stream.read(STREAM_CHUNK_BYTES)
                    if not chunk:
                        break
                    h1.update(chunk)
            _verify_checksum(h1.hexdigest(), shasum, algorithm="sha1", asset_name=npm_package)
        else:
            raise StudioError(
                422, "checksum_invalid", f"npm registry entry for {npm_package} lacked integrity checksum."
            )

        extract_dir = _ensure_safe_dir(stage_root / "extract")
        _safe_extract_npm_tgz(tgz_path, extract_dir)
        pkg_root = extract_dir / "package"
        if not pkg_root.is_dir():
            subdirs = [p for p in extract_dir.iterdir() if p.is_dir()]
            if len(subdirs) == 1:
                pkg_root = subdirs[0]
            else:
                raise StudioError(422, "invalid_archive", f"Unexpected npm tarball layout for {npm_package}.")

        dest_dir = runtime_dir / "node_modules" / Path(*npm_package.split("/"))
        _ensure_safe_dir(dest_dir.parent)
        _publish_stage_dir(pkg_root, dest_dir)
        return {
            "package": npm_package,
            "version": str(meta.get("version") or ""),
            "sha512": dl["sha512"],
            "size_bytes": dl["size_bytes"],
            "method": "registry_tarball",
        }
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)


def _install_js_packs(data_dir, package_name, *, accept_license=None, which_fn=shutil.which):
    if accept_license is not True:
        raise StudioError(
            400,
            "license_required",
            "Installing JS engine packs requires explicit license acceptance (accept_license=True).",
            target="js_pack",
            package_name=package_name,
            license="MIT / Apache-2.0",
        )
    selected = list(JS_PACK_SPECS) if package_name == "all" else [package_name]
    npm_packages = [JS_PACK_SPECS[key]["npm_package"] for key in selected]
    npm_bin = _which_non_wsl_c("npm", which_fn=which_fn)

    runtime_dir = _ensure_safe_dir(app_runtime_dir(data_dir))
    install_method = "npm"
    registry_receipts = []
    rc = 0
    stdout_text = ""
    stderr_text = ""
    if npm_bin:
        cache_dir = _ensure_safe_dir(runtime_dir / ".npm-cache", allow_hidden_leaf=True)
        env = _runtime_env(runtime_dir)
        cmd = [
            npm_bin,
            "install",
            "--ignore-scripts",
            "--prefix",
            str(runtime_dir),
            "--cache",
            str(cache_dir),
            "--no-audit",
            "--no-fund",
            *npm_packages,
        ]
        res = _run_subprocess(cmd, cwd=runtime_dir, env=env, timeout=300)
        if res["returncode"] != 0:
            raise StudioError(
                502,
                "npm_install_failed",
                f"npm install exited with status {res['returncode']}.",
                returncode=res["returncode"],
                stdout=res["stdout"],
                stderr=res["stderr"],
                packages=npm_packages,
            )
        rc = res["returncode"]
        stdout_text = res["stdout"]
        stderr_text = res["stderr"]
    else:
        install_method = "registry_tarball"
        for pkg in npm_packages:
            registry_receipts.append(_install_js_pack_from_registry(runtime_dir, pkg))

    status = probe_bridges_and_packs(data_dir, which_fn=which_fn)
    packs = status["packs"]
    receipt = {
        "schema_version": 1,
        "target": "js_pack",
        "runtime_dir": str(runtime_dir),
        "install_method": install_method,
        "installed_at": _utc_now(),
        "packs": {k: packs[k] for k in JS_PACK_SPECS if packs[k]["ready"]},
    }
    if registry_receipts:
        receipt["registry_receipts"] = registry_receipts
    _write_json_atomic(runtime_dir / "js_packs.json", receipt)

    return {
        "target": "js_pack",
        "package_name": package_name,
        "installed": all(packs[key]["ready"] for key in selected),
        "reused": False,
        "shared": False,
        "install_method": install_method,
        "install_dir": str(runtime_dir / "node_modules"),
        "receipt_path": str(runtime_dir / "js_packs.json"),
        "packages": npm_packages,
        "packs": {key: packs[key] for key in selected},
        "returncode": rc,
        "stdout": stdout_text,
        "stderr": stderr_text,
    }


def _lock_path_for_target(data_dir, target):
    if target in {"raea", "raysynapse"}:
        lock_root = _ensure_safe_dir(shared_runtimes_dir(data_dir) / "_locks")
    else:
        lock_root = _ensure_safe_dir(app_runtime_dir(data_dir) / "_locks")
    safe_name = re.sub(r"[^a-z0-9_-]+", "_", str(target).lower()).strip("_") or "bridge"
    return lock_root / f"{safe_name}.lock"


@contextmanager
def _target_lock(data_dir, target):
    """Per-target in-process + cross-process exclusive file lock for install/remove/run."""
    lock_path = _lock_path_for_target(data_dir, target)
    assert_no_symlinks(lock_path)
    lock_key = str(lock_path.resolve())
    with _THREAD_LOCKS_GUARD:
        tlock = _THREAD_LOCKS.get(lock_key)
        if tlock is None:
            tlock = threading.Lock()
            _THREAD_LOCKS[lock_key] = tlock

    deadline = time.monotonic() + _TARGET_LOCK_TIMEOUT
    if not tlock.acquire(timeout=_TARGET_LOCK_TIMEOUT):
        raise StudioError(
            409,
            "bridge_busy",
            f"Another operation is currently running for bridge target '{target}'.",
            target=target,
        )
    fh = None
    os_locked = False
    try:
        if os.name != "nt" and hasattr(os, "O_NOFOLLOW"):
            fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            fh = os.fdopen(fd, "r+b")
        else:
            fh = open(lock_path, "a+b")
            fh.seek(0, os.SEEK_END)
            if fh.tell() == 0:
                fh.write(b"0")
                fh.flush()
        while True:
            try:
                if os.name != "nt":
                    import fcntl

                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                else:
                    import msvcrt

                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                os_locked = True
                break
            except (BlockingIOError, OSError):
                if time.monotonic() >= deadline:
                    raise StudioError(
                        409,
                        "bridge_busy",
                        f"Another operation is currently running for bridge target '{target}'.",
                        target=target,
                    ) from None
                time.sleep(0.05)
        yield lock_path
    finally:
        if fh is not None:
            if os_locked:
                try:
                    if os.name != "nt":
                        import fcntl

                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                    else:
                        import msvcrt

                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            try:
                fh.close()
            except OSError:
                pass
        tlock.release()


def _normalize_install_target(target, package_name=None):
    if target in LEGACY_TARGET_ALIASES:
        replacement = LEGACY_TARGET_ALIASES[target]
        raise StudioError(
            410,
            "deprecated_backend",
            f"'{target}' has been replaced by the built-in native MIT engine '{replacement}'. No download is needed.",
            target=target,
            migrated_to=replacement,
        )
    if target in {"rocko_3d", "rocko_trailer"}:
        raise StudioError(
            400,
            "builtin_engine",
            f"'{target}' is a built-in native MIT engine and is ready immediately without installation.",
            target=target,
        )
    if target in REMOVED_JS_PACKS or (target == "js_pack" and package_name in REMOVED_JS_PACKS):
        removed = target if target in REMOVED_JS_PACKS else package_name
        raise StudioError(
            410,
            "deprecated_backend",
            f"JS pack '{removed}' has been removed from the install catalog. Use built-in native Rocko engines or three/playcanvas/phaser/rapier.",
            target=removed,
            migrated_to="rocko_3d" if removed == "gelatin" else "builtin",
        )
    if target in JS_PACK_SPECS:
        return "js_pack", target
    if target == "js_pack":
        if package_name not in (*JS_PACK_SPECS, "all"):
            raise invalid("package_name must be one of three, playcanvas, phaser, rapier, or all.")
        return "js_pack", package_name
    if target == "godot":
        return "godot", None
    raise invalid("target must be godot, js_pack, or a supported JS pack name (three, playcanvas, phaser, rapier).")


def _normalize_remove_target(target, package_name=None):
    if target in {"rocko_3d", "rocko_trailer"}:
        raise StudioError(
            400,
            "cannot_remove_builtin",
            f"'{target}' is a built-in native MIT engine and cannot be removed.",
            target=target,
        )
    if target in {"raea", "raysynapse"}:
        return target, None
    if target in JS_PACK_SPECS or target in REMOVED_JS_PACKS:
        return "js_pack", target
    if target == "js_pack":
        if package_name not in (*JS_PACK_SPECS, *REMOVED_JS_PACKS, "all"):
            raise invalid("package_name must be one of three, playcanvas, phaser, rapier, or all.")
        return "js_pack", package_name
    if target == "godot":
        return "godot", None
    raise invalid("target must be godot, js_pack, a supported JS pack name, or legacy cleanup target (raea, raysynapse).")


def install_bridge(data_dir, target, *, package_name=None, accept_license=None, force=False, which_fn=shutil.which):
    norm_target, norm_pkg = _normalize_install_target(target, package_name)
    with _target_lock(data_dir, norm_target):
        if norm_target == "godot":
            return _install_godot(data_dir, accept_license=accept_license, force=bool(force))
        return _install_js_packs(data_dir, norm_pkg, accept_license=accept_license, which_fn=which_fn)


def _safe_rmtree(path):
    assert_no_symlinks(path)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(info.st_mode):
        raise invalid("Refusing to remove a symlinked runtime path.")
    if stat.S_ISDIR(info.st_mode):
        shutil.rmtree(path)
    else:
        path.unlink()
    return True


def remove_bridge(data_dir, target, *, package_name=None, which_fn=shutil.which):
    norm_target, norm_pkg = _normalize_remove_target(target, package_name)
    with _target_lock(data_dir, norm_target):
        if norm_target == "raea":
            shared_dir = shared_runtimes_dir(data_dir)
            runtime_dir = app_runtime_dir(data_dir)
            raea_shared = shared_dir / "raea"
            raea_app = runtime_dir / "raea"
            removed_shared = _safe_rmtree(raea_shared)
            removed_app = _safe_rmtree(raea_app)
            removed = removed_shared or removed_app
            return {
                "target": "raea",
                "removed": removed,
                "already_absent": not removed,
                "shared": True,
                "legacy_cleanup": True,
                "migrated_to": "rocko_trailer",
                "path": str(raea_shared if removed_shared or not removed_app else raea_app),
            }
        if norm_target == "raysynapse":
            shared_dir = shared_runtimes_dir(data_dir)
            sdk_dir = shared_dir / "raysynapse" / "sdk"
            removed = _safe_rmtree(sdk_dir)
            return {
                "target": "raysynapse",
                "removed": removed,
                "already_absent": not removed,
                "shared": True,
                "legacy_cleanup": True,
                "migrated_to": "rocko_3d",
                "path": str(sdk_dir),
            }
        if norm_target == "godot":
            runtime_dir = app_runtime_dir(data_dir)
            godot_dir = runtime_dir / "godot"
            removed = _safe_rmtree(godot_dir)
            return {
                "target": "godot",
                "removed": removed,
                "already_absent": not removed,
                "shared": False,
                "path": str(godot_dir),
            }

        # JS packs removal (including safe cleanup of removed legacy packs if left on disk)
        runtime_dir = app_runtime_dir(data_dir)
        node_modules = runtime_dir / "node_modules"
        legacy_candidates = {
            "gelatin": ("@gelatin/engine", "gelatin"),
            "rigby2d": ("@rigby2d/pixi-js", "rigby2d"),
        }
        selected = list(JS_PACK_SPECS) if norm_pkg == "all" else [norm_pkg]
        removed_any = False
        if norm_pkg == "all":
            if _safe_rmtree(node_modules):
                removed_any = True
            for meta in ("package.json", "package-lock.json", "js_packs.json"):
                if _safe_rmtree(runtime_dir / meta):
                    removed_any = True
        else:
            for key in selected:
                candidates = JS_PACK_SPECS[key]["candidates"] if key in JS_PACK_SPECS else legacy_candidates[key]
                for candidate in candidates:
                    pkg_dir = node_modules / candidate
                    if _safe_rmtree(pkg_dir):
                        removed_any = True
                    if "/" in candidate:
                        scope_dir = node_modules / candidate.split("/", 1)[0]
                        if scope_dir.is_dir() and not any(scope_dir.iterdir()):
                            scope_dir.rmdir()
        status = probe_bridges_and_packs(data_dir, which_fn=which_fn)
        if (runtime_dir / "js_packs.json").exists():
            _write_json_atomic(
                runtime_dir / "js_packs.json",
                {
                    "schema_version": 1,
                    "target": "js_pack",
                    "runtime_dir": str(runtime_dir),
                    "updated_at": _utc_now(),
                    "packs": {k: status["packs"][k] for k in JS_PACK_SPECS if status["packs"][k]["ready"]},
                },
            )
        result = {
            "target": "js_pack",
            "package_name": norm_pkg,
            "removed": removed_any,
            "already_absent": not removed_any,
            "shared": False,
            "path": str(node_modules),
            "packs": {key: status["packs"][key] for key in selected if key in status["packs"]},
        }
        if norm_pkg in REMOVED_JS_PACKS:
            result["legacy_cleanup"] = True
        return result


# ---------------------------------------------------------------------------
# Industry-Standard Godot 4 Generator
# ---------------------------------------------------------------------------
def generate_godot_files(project):
    """Build complete Godot 4 project files (project.godot, main.tscn, main.gd)."""
    is_3d = project["mode"] == "3d"
    node_type = "Node3D" if is_3d else "Node2D"
    config = (
        'config_version=5\n\n[application]\nconfig/name='
        + json.dumps(project["name"], ensure_ascii=False)
        + '\nrun/main_scene="res://main.tscn"\n\n[rendering]\nrenderer/rendering_method="gl_compatibility"\n'
    )
    nodes = [
        "[gd_scene load_steps=2 format=3]",
        "",
        '[ext_resource type="Script" path="res://main.gd" id="1"]',
        "",
        f'[node name="Main" type="{node_type}"]',
        'script = ExtResource("1")',
    ]
    scene = next(
        (s for s in project["scenes"] if s["id"] == project["active_scene"]),
        project["scenes"][0],
    )
    for index, entity in enumerate(scene["entities"], start=1):
        x, y, z = xyz(entity.get("position", [0, 0]))
        translation = f"Vector3({x}, {y}, {z})" if is_3d else f"Vector2({x}, {y})"
        nodes.extend(
            [
                "",
                f'[node name="Entity{index}" type="{node_type}" parent="."]',
                f"position = {translation}",
            ]
        )
    main_gd = (
        f"extends {node_type}\n\n"
        "func _ready() -> void:\n"
        f'\tprint("Scene loaded: " + {json.dumps(scene["name"], ensure_ascii=False)})\n'
    )
    return {
        "project.godot": config,
        "main.tscn": "\n".join(nodes) + "\n",
        "main.gd": main_gd,
    }


def _hex_to_rgb_bytes(raw_hex):
    text = str(raw_hex or "#38bdf8").strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    if len(text) != 6:
        return (56, 189, 248)
    try:
        return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
    except ValueError:
        return (56, 189, 248)


def _hex_to_linear_rgb(raw_hex):
    r, g, b = _hex_to_rgb_bytes(raw_hex)
    return [round(pow(c / 255.0, 2.2), 4) for c in (r, g, b)]


# ---------------------------------------------------------------------------
# Built-in Native MIT Engine: rocko_3d (WebGL2 Cook-Torrance PBR Exporter)
# ---------------------------------------------------------------------------
def generate_rocko_3d_files(project):
    """Build a self-contained, strict-CSP, offline MIT WebGL2 PBR 3D game workspace."""
    scene = next(
        (s for s in project["scenes"] if s["id"] == project["active_scene"]),
        project["scenes"][0],
    )
    entities_payload = []
    for idx, ent in enumerate(scene.get("entities", []), start=1):
        px, py, pz = xyz(ent.get("position", [0, 0, 0]))
        sx, sy, sz = xyz(ent.get("size", [32, 32, 32]))
        scale = 0.04 if project.get("mode") == "3d" else 0.025
        mw = max(0.35, round(abs(sx) * scale, 3))
        mh = max(0.25, round(abs(sy) * scale, 3))
        md = max(0.35, round(abs(sz) * scale, 3))
        mx = round(px * scale, 3)
        my = max(mh * 0.5, round(abs(py) * scale, 3)) if project.get("mode") == "3d" else round(mh * 0.5, 3)
        mz = round(pz * scale, 3) if project.get("mode") == "3d" else round((py - 225.0) * scale, 3)
        kind = str(ent.get("kind", "prop"))
        shape = str(ent.get("shape", "box"))
        rgb = _hex_to_linear_rgb(ent.get("color", "#38bdf8"))
        emissive = (
            [round(rgb[0] * 1.4, 3), round(rgb[1] * 1.4, 3), round(rgb[2] * 1.4, 3)]
            if kind in {"goal", "collectible"} or shape in {"portal", "booster"}
            else [0.0, 0.0, 0.0]
        )
        entities_payload.append(
            {
                "id": str(ent.get("id", f"entity-{idx}")),
                "name": str(ent.get("name", f"Entity {idx}")),
                "kind": kind,
                "shape": shape,
                "color": str(ent.get("color", "#38bdf8")),
                "position": [mx, my, mz],
                "size": [mw, mh, md],
                "base": [rgb[0], rgb[1], rgb[2], 1.0],
                "emissive": emissive,
                "metallic": 0.68 if shape in {"vehicle", "gate", "pillar"} else 0.18,
                "roughness": 0.24 if kind in {"player", "goal", "collectible"} else 0.52,
            }
        )

    scene_data = {
        "engine": "rocko_3d",
        "license": ROCKO_3D_LICENSE_ID,
        "projectId": project["project_id"],
        "projectName": project["name"],
        "mode": project["mode"],
        "gameplay": project.get("gameplay", "explorer"),
        "sceneId": scene["id"],
        "sceneName": scene["name"],
        "entities": entities_payload,
    }
    scene_json = json.dumps(scene_data, indent=2, ensure_ascii=False)
    safe_title = project["name"].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    index_html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'">
<title>{safe_title} — Rocko 3D (WebGL2 PBR)</title>
<link rel="stylesheet" href="./styles.css">
</head>
<body>
<canvas id="viewport" tabindex="0" aria-label="Rocko 3D WebGL2 PBR viewport"></canvas>
<div id="hud">
  <h1>{safe_title}</h1>
  <p>Rocko 3D Native WebGL2 PBR · WASD/Arrows move · Q/E orbit · Drag camera · R reset</p>
</div>
<div id="status" role="status">Initializing Rocko 3D runtime...</div>
<script type="module" src="./main.mjs"></script>
</body>
</html>
"""

    styles_css = """html, body {
  margin: 0;
  height: 100%;
  background: #080d18;
  color: #e2e8f0;
  font: 14px/1.45 system-ui, sans-serif;
  overflow: hidden;
}
canvas {
  display: block;
  width: 100%;
  height: 100%;
  touch-action: none;
  outline: 0;
}
#hud {
  position: fixed;
  top: 14px;
  left: 16px;
  background: rgba(10, 16, 30, 0.8);
  border: 1px solid rgba(56, 189, 248, 0.35);
  border-radius: 10px;
  padding: 10px 14px;
  pointer-events: none;
}
#hud h1 { margin: 0 0 2px; font-size: 15px; font-weight: 700; color: #f8fafc; }
#hud p { margin: 0; font-size: 12px; color: #94a3b8; }
#status {
  position: fixed;
  left: 16px;
  bottom: 16px;
  max-width: 34rem;
  background: rgba(10, 16, 30, 0.86);
  border: 1px solid rgba(148, 163, 184, 0.3);
  border-radius: 8px;
  padding: 8px 12px;
  font-size: 12.5px;
}
"""

    # Self-contained MIT WebGL2 Cook-Torrance GGX PBR renderer with Canvas2D shaded fallback.
    main_mjs = """// Rocko 3D — Native MIT WebGL2 Cook-Torrance GGX PBR Runtime (zero external dependencies)
let canvas = document.getElementById('viewport');
const statusEl = document.getElementById('status');
const setStatus = (text) => { statusEl.textContent = text; };

const VERT_SRC = `#version 300 es
precision highp float;
layout(location=0) in vec3 aPos;
layout(location=1) in vec3 aNormal;
uniform mat4 uViewProj;
uniform mat4 uModel;
out vec3 vWorldPos;
out vec3 vNormal;
void main() {
  vec4 wp = uModel * vec4(aPos, 1.0);
  vWorldPos = wp.xyz;
  vNormal = mat3(uModel) * aNormal;
  gl_Position = uViewProj * wp;
}`;

const FRAG_SRC = `#version 300 es
precision highp float;
in vec3 vWorldPos;
in vec3 vNormal;
uniform vec3 uCamPos;
uniform vec3 uBaseColor;
uniform vec3 uEmissive;
uniform float uMetallic;
uniform float uRoughness;
out vec4 outColor;
const float PI = 3.14159265359;
float distGGX(vec3 N, vec3 H, float r) {
  float a = r * r;
  float a2 = a * a;
  float ndh = max(dot(N, H), 0.0);
  float d = (ndh * ndh * (a2 - 1.0) + 1.0);
  return a2 / max(PI * d * d, 0.0001);
}
float geomSchlick(float ndv, float r) {
  float k = ((r + 1.0) * (r + 1.0)) / 8.0;
  return ndv / max(ndv * (1.0 - k) + k, 0.0001);
}
void main() {
  vec3 N = normalize(vNormal);
  vec3 V = normalize(uCamPos - vWorldPos);
  vec3 L = normalize(vec3(0.55, 0.85, 0.42));
  vec3 H = normalize(V + L);
  float rough = clamp(uRoughness, 0.08, 1.0);
  vec3 F0 = mix(vec3(0.04), uBaseColor, uMetallic);
  float ndf = distGGX(N, H, rough);
  float g = geomSchlick(max(dot(N, V), 0.0), rough) * geomSchlick(max(dot(N, L), 0.0), rough);
  vec3 fres = F0 + (1.0 - F0) * pow(clamp(1.0 - max(dot(H, V), 0.0), 0.0, 1.0), 5.0);
  vec3 spec = (ndf * g * fres) / max(4.0 * max(dot(N, V), 0.0) * max(dot(N, L), 0.0), 0.001);
  vec3 kd = (vec3(1.0) - fres) * (1.0 - uMetallic);
  float ndl = max(dot(N, L), 0.0);
  vec3 keyLight = (kd * uBaseColor / PI + spec) * vec3(2.8, 2.6, 2.35) * ndl;
  // Studio softbox IBL approximation
  float sky = clamp(N.y * 0.5 + 0.5, 0.0, 1.0);
  vec3 ibl = mix(vec3(0.07, 0.09, 0.14), vec3(0.32, 0.46, 0.68), sky) * uBaseColor * (1.0 - 0.5 * uMetallic);
  vec3 color = ibl + keyLight + uEmissive;
  color = color / (color + vec3(1.0));
  outColor = vec4(pow(max(color, vec3(0.0)), vec3(1.0 / 2.2)), 1.0);
}`;

function mat4Perspective(fov, aspect, near, far) {
  const f = 1 / Math.tan(fov / 2);
  const nf = 1 / (near - far);
  return new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * nf, -1, 0, 0, 2 * far * near * nf, 0]);
}

function mat4LookAt(eye, center, up) {
  const z = normalize([eye[0] - center[0], eye[1] - center[1], eye[2] - center[2]]);
  const x = normalize(cross(up, z));
  const y = cross(z, x);
  return new Float32Array([
    x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0,
    -dot(x, eye), -dot(y, eye), -dot(z, eye), 1,
  ]);
}

function mat4Mul(a, b) {
  const out = new Float32Array(16);
  for (let c = 0; c < 4; c += 1) {
    for (let r = 0; r < 4; r += 1) {
      out[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
    }
  }
  return out;
}

function mat4Model(pos, size, yaw) {
  const c = Math.cos(yaw);
  const s = Math.sin(yaw);
  const [sx, sy, sz] = size;
  return new Float32Array([
    c * sx, 0, -s * sx, 0, 0, sy, 0, 0, s * sz, 0, c * sz, 0, pos[0], pos[1], pos[2], 1,
  ]);
}

function cross(a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; }
function dot(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
function normalize(v) { const l = Math.hypot(v[0], v[1], v[2]) || 1; return [v[0] / l, v[1] / l, v[2] / l]; }

function unitBoxData() {
  const faces = [
    [[0, 0, 1], [[-0.5, -0.5, 0.5], [0.5, -0.5, 0.5], [0.5, 0.5, 0.5], [-0.5, 0.5, 0.5]]],
    [[0, 0, -1], [[0.5, -0.5, -0.5], [-0.5, -0.5, -0.5], [-0.5, 0.5, -0.5], [0.5, 0.5, -0.5]]],
    [[1, 0, 0], [[0.5, -0.5, 0.5], [0.5, -0.5, -0.5], [0.5, 0.5, -0.5], [0.5, 0.5, 0.5]]],
    [[-1, 0, 0], [[-0.5, -0.5, -0.5], [-0.5, -0.5, 0.5], [-0.5, 0.5, 0.5], [-0.5, 0.5, -0.5]]],
    [[0, 1, 0], [[-0.5, 0.5, 0.5], [0.5, 0.5, 0.5], [0.5, 0.5, -0.5], [-0.5, 0.5, -0.5]]],
    [[0, -1, 0], [[-0.5, -0.5, -0.5], [0.5, -0.5, -0.5], [0.5, -0.5, 0.5], [-0.5, -0.5, 0.5]]],
  ];
  const data = [];
  for (const [n, q] of faces) {
    for (const i of [0, 1, 2, 0, 2, 3]) {
      data.push(q[i][0], q[i][1], q[i][2], n[0], n[1], n[2]);
    }
  }
  return new Float32Array(data);
}

function compile(gl, type, src) {
  const sh = gl.createShader(type);
  gl.shaderSource(sh, src);
  gl.compileShader(sh);
  if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(sh) || 'shader error');
  return sh;
}

function replaceCanvasFor2D() {
  const fresh = document.createElement('canvas');
  fresh.id = canvas.id;
  fresh.tabIndex = canvas.tabIndex;
  fresh.setAttribute('aria-label', canvas.getAttribute('aria-label') || 'Rocko 3D viewport');
  canvas.replaceWith(fresh);
  canvas = fresh;
  return fresh;
}

function runCanvas2DFallback(sceneData, entities, hadWebGLContext = false) {
  const targetCanvas = hadWebGLContext ? replaceCanvasFor2D() : canvas;
  const ctx = targetCanvas.getContext('2d');
  if (!ctx) {
    setStatus('Unable to initialize 2D or WebGL2 canvas context.');
    return;
  }
  let yaw = 0.35;
  let dist = 16;
  const keys = new Set();
  window.addEventListener('keydown', (e) => keys.add(e.code));
  window.addEventListener('keyup', (e) => keys.delete(e.code));
  setStatus(`Rocko 3D Canvas2D fallback active (${entities.length} entities).`);
  const frame = () => {
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = Math.max(1, Math.floor(targetCanvas.clientWidth * dpr));
    const h = Math.max(1, Math.floor(targetCanvas.clientHeight * dpr));
    if (targetCanvas.width !== w || targetCanvas.height !== h) { targetCanvas.width = w; targetCanvas.height = h; }
    if (keys.has('KeyQ')) yaw -= 0.02;
    if (keys.has('KeyE')) yaw += 0.02;
    ctx.fillStyle = '#080d18';
    ctx.fillRect(0, 0, w, h);
    const sorted = [...entities].sort((a, b) => a.pos[2] - b.pos[2]);
    for (const item of sorted) {
      const rx = item.pos[0] * Math.cos(yaw) - item.pos[2] * Math.sin(yaw);
      const rz = item.pos[0] * Math.sin(yaw) + item.pos[2] * Math.cos(yaw);
      const sc = (w * 0.6) / Math.max(3, dist + rz);
      const sx = w * 0.5 + rx * sc;
      const sy = h * 0.58 - item.pos[1] * sc;
      const bw = Math.max(6, item.size[0] * sc);
      const bh = Math.max(6, item.size[1] * sc);
      ctx.fillStyle = item.color || '#38bdf8';
      ctx.fillRect(sx - bw * 0.5, sy - bh * 0.5, bw, bh);
      ctx.strokeStyle = 'rgba(248,250,252,0.35)';
      ctx.strokeRect(sx - bw * 0.5, sy - bh * 0.5, bw, bh);
    }
    requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
}

async function start() {
  const resp = await fetch('./scene-manifest.json');
  const sceneData = await resp.json();
  const entities = (sceneData.entities || []).map((e) => ({
    ...e,
    pos: [...(e.position || [0, 0.5, 0])],
    size: [...(e.size || [1, 1, 1])],
    yaw: 0,
  }));
  const player = entities.find((e) => e.kind === 'player') || null;
  const gl = canvas.getContext('webgl2', { antialias: true });
  if (!gl) { runCanvas2DFallback(sceneData, entities, false); return; }

  let prog;
  let vao;
  try {
    prog = gl.createProgram();
    gl.attachShader(prog, compile(gl, gl.VERTEX_SHADER, VERT_SRC));
    gl.attachShader(prog, compile(gl, gl.FRAGMENT_SHADER, FRAG_SRC));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      throw new Error(gl.getProgramInfoLog(prog) || 'program link failed');
    }
    vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    const vbo = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
    gl.bufferData(gl.ARRAY_BUFFER, unitBoxData(), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 24, 0);
    gl.enableVertexAttribArray(1);
    gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 24, 12);
  } catch (_err) {
    runCanvas2DFallback(sceneData, entities, true);
    return;
  }

  const uVP = gl.getUniformLocation(prog, 'uViewProj');
  const uModel = gl.getUniformLocation(prog, 'uModel');
  const uCam = gl.getUniformLocation(prog, 'uCamPos');
  const uBase = gl.getUniformLocation(prog, 'uBaseColor');
  const uEmissive = gl.getUniformLocation(prog, 'uEmissive');
  const uMetal = gl.getUniformLocation(prog, 'uMetallic');
  const uRough = gl.getUniformLocation(prog, 'uRoughness');

  const keys = new Set();
  let yaw = 0.35;
  let pitch = 0.38;
  let dist = 16;
  let dragging = false;
  let lastX = 0;
  let lastY = 0;
  window.addEventListener('keydown', (e) => {
    keys.add(e.code);
    if (e.code === 'KeyR') { yaw = 0.35; pitch = 0.38; dist = 16; }
  });
  window.addEventListener('keyup', (e) => keys.delete(e.code));
  canvas.addEventListener('pointerdown', (e) => { dragging = true; lastX = e.clientX; lastY = e.clientY; });
  window.addEventListener('pointerup', () => { dragging = false; });
  window.addEventListener('pointermove', (e) => {
    if (!dragging) return;
    yaw -= (e.clientX - lastX) * 0.008;
    pitch = Math.max(0.12, Math.min(1.25, pitch + (e.clientY - lastY) * 0.006));
    lastX = e.clientX; lastY = e.clientY;
  });
  canvas.addEventListener('wheel', (e) => { dist = Math.max(6, Math.min(48, dist + e.deltaY * 0.012)); }, { passive: true });

  gl.enable(gl.DEPTH_TEST);
  gl.clearColor(0.03, 0.05, 0.1, 1);
  let lastT = performance.now();
  setStatus(`Rocko 3D WebGL2 PBR running (${entities.length} entities · zero external deps).`);

  const tick = (now) => {
    const dt = Math.min(0.05, (now - lastT) / 1000);
    lastT = now;
    if (keys.has('KeyQ')) yaw -= dt * 1.4;
    if (keys.has('KeyE')) yaw += dt * 1.4;
    if (player) {
      const mx = (keys.has('KeyD') || keys.has('ArrowRight') ? 1 : 0) - (keys.has('KeyA') || keys.has('ArrowLeft') ? 1 : 0);
      const mz = (keys.has('KeyS') || keys.has('ArrowDown') ? 1 : 0) - (keys.has('KeyW') || keys.has('ArrowUp') ? 1 : 0);
      player.pos[0] += mx * 6 * dt;
      player.pos[2] += mz * 6 * dt;
    }
    for (const item of entities) {
      if (item.kind === 'collectible' || item.shape === 'portal') item.yaw += dt * 1.25;
    }

    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = Math.max(1, Math.floor(canvas.clientWidth * dpr));
    const h = Math.max(1, Math.floor(canvas.clientHeight * dpr));
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    gl.viewport(0, 0, w, h);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.useProgram(prog);
    gl.bindVertexArray(vao);

    const target = player ? [player.pos[0], player.pos[1] + 0.8, player.pos[2] - 1.5] : [0, 1.5, 0];
    const eye = [
      target[0] + Math.sin(yaw) * Math.cos(pitch) * dist,
      target[1] + Math.sin(pitch) * dist,
      target[2] + Math.cos(yaw) * Math.cos(pitch) * dist,
    ];
    const vp = mat4Mul(mat4Perspective(Math.PI / 3.4, w / h, 0.2, 200), mat4LookAt(eye, target, [0, 1, 0]));
    gl.uniformMatrix4fv(uVP, false, vp);
    gl.uniform3fv(uCam, eye);

    // Turntable studio floor
    gl.uniformMatrix4fv(uModel, false, mat4Model([0, -0.1, 0], [80, 0.2, 80], 0));
    gl.uniform3f(uBase, 0.05, 0.08, 0.14);
    gl.uniform3f(uEmissive, 0, 0, 0);
    gl.uniform1f(uMetal, 0.22);
    gl.uniform1f(uRough, 0.42);
    gl.drawArrays(gl.TRIANGLES, 0, 36);

    for (const item of entities) {
      gl.uniformMatrix4fv(uModel, false, mat4Model(item.pos, item.size, item.yaw));
      const b = item.base || [0.22, 0.74, 0.97, 1];
      const em = item.emissive || [0, 0, 0];
      gl.uniform3f(uBase, b[0], b[1], b[2]);
      gl.uniform3f(uEmissive, em[0], em[1], em[2]);
      gl.uniform1f(uMetal, item.metallic ?? 0.25);
      gl.uniform1f(uRough, item.roughness ?? 0.45);
      gl.drawArrays(gl.TRIANGLES, 0, 36);
    }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

start().catch((err) => setStatus(`Startup failed: ${String(err)}`));
"""

    serve_py = """#!/usr/bin/env python3
\"\"\"Zero-dependency loopback HTTP server for Rocko 3D WebGL2 PBR exports.\"\"\"
import http.server
import mimetypes
import sys
from pathlib import Path

mimetypes.add_type("text/javascript; charset=utf-8", ".mjs")
mimetypes.add_type("text/javascript; charset=utf-8", ".js")
ROOT = Path(__file__).resolve().parent


class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    handler = lambda *a, **kw: Handler(*a, directory=str(ROOT), **kw)
    with http.server.ThreadingHTTPServer(("127.0.0.1", port), handler) as httpd:
        print(f"Serving Rocko 3D export at http://127.0.0.1:{httpd.server_address[1]}/")
        httpd.serve_forever()
"""

    pkg_json = json.dumps(
        {
            "name": re.sub(r"[^a-z0-9-]+", "-", project["project_id"].lower()).strip("-") or "rocko-3d-game",
            "version": "0.1.0",
            "private": True,
            "type": "module",
            "license": "MIT",
            "scripts": {"serve": "python3 serve.py 8080"},
        },
        indent=2,
    ) + "\n"

    readme = (
        f"# {project['name']} — Rocko 3D (Native MIT WebGL2 PBR)\n\n"
        "Generated by **Rocko Game Studio** using the built-in MIT-licensed **Rocko 3D** WebGL2 Cook-Torrance GGX PBR runtime (zero external dependencies, strict CSP, Canvas2D fallback).\n\n"
        "## Play Locally (Zero Node.js Required)\n\n"
        "```bash\npython3 serve.py 8080\n```\n\n"
        "Then open `http://127.0.0.1:8080/` in any modern browser.\n"
    )

    return {
        "index.html": index_html,
        "styles.css": styles_css,
        "main.mjs": main_mjs,
        "scene-manifest.json": scene_json + "\n",
        "serve.py": serve_py,
        "package.json": pkg_json,
        "README.md": readme,
    }


# ---------------------------------------------------------------------------
# Built-in Native MIT Engine: rocko_trailer (Deterministic PNG + FFmpeg)
# ---------------------------------------------------------------------------
_FONT_5X7 = {
    "A": (0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11),
    "B": (0x1E, 0x11, 0x11, 0x1E, 0x11, 0x11, 0x1E),
    "C": (0x0E, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0E),
    "D": (0x1C, 0x12, 0x11, 0x11, 0x11, 0x12, 0x1C),
    "E": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F),
    "F": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10),
    "G": (0x0E, 0x11, 0x10, 0x17, 0x11, 0x11, 0x0F),
    "H": (0x11, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11),
    "I": (0x0E, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E),
    "J": (0x07, 0x02, 0x02, 0x02, 0x12, 0x12, 0x0C),
    "K": (0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11),
    "L": (0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F),
    "M": (0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11),
    "N": (0x11, 0x19, 0x15, 0x13, 0x11, 0x11, 0x11),
    "O": (0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E),
    "P": (0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10),
    "Q": (0x0E, 0x11, 0x11, 0x11, 0x15, 0x12, 0x0D),
    "R": (0x1E, 0x11, 0x11, 0x1E, 0x14, 0x12, 0x11),
    "S": (0x0F, 0x10, 0x10, 0x0E, 0x01, 0x01, 0x1E),
    "T": (0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04),
    "U": (0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E),
    "V": (0x11, 0x11, 0x11, 0x11, 0x11, 0x0A, 0x04),
    "W": (0x11, 0x11, 0x11, 0x15, 0x15, 0x1B, 0x11),
    "X": (0x11, 0x11, 0x0A, 0x04, 0x0A, 0x11, 0x11),
    "Y": (0x11, 0x11, 0x0A, 0x04, 0x04, 0x04, 0x04),
    "Z": (0x1F, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1F),
    "0": (0x0E, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0E),
    "1": (0x04, 0x0C, 0x04, 0x04, 0x04, 0x04, 0x0E),
    "2": (0x0E, 0x11, 0x01, 0x06, 0x08, 0x10, 0x1F),
    "3": (0x1E, 0x01, 0x01, 0x0E, 0x01, 0x01, 0x1E),
    "4": (0x02, 0x06, 0x0A, 0x12, 0x1F, 0x02, 0x02),
    "5": (0x1F, 0x10, 0x1E, 0x01, 0x01, 0x11, 0x0E),
    "6": (0x06, 0x08, 0x10, 0x1E, 0x11, 0x11, 0x0E),
    "7": (0x1F, 0x01, 0x02, 0x04, 0x08, 0x08, 0x08),
    "8": (0x0E, 0x11, 0x11, 0x0E, 0x11, 0x11, 0x0E),
    "9": (0x0E, 0x11, 0x11, 0x0F, 0x01, 0x02, 0x0C),
    "-": (0x00, 0x00, 0x00, 0x1F, 0x00, 0x00, 0x00),
    ".": (0x00, 0x00, 0x00, 0x00, 0x00, 0x0C, 0x0C),
    ":": (0x00, 0x0C, 0x0C, 0x00, 0x0C, 0x0C, 0x00),
    "/": (0x01, 0x02, 0x02, 0x04, 0x08, 0x08, 0x10),
    " ": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00),
}


def _png_chunk(tag, data):
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def _encode_png_rgb(width, height, rgb_bytes):
    stride = width * 3
    rows = bytearray((stride + 1) * height)
    for y in range(height):
        src = y * stride
        dst = y * (stride + 1)
        rows[dst] = 0
        rows[dst + 1 : dst + 1 + stride] = rgb_bytes[src : src + stride]
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(rows), level=1)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


def _fill_rect(buf, w, h, x0, y0, x1, y1, color):
    rx0 = max(0, min(w, int(x0)))
    rx1 = max(0, min(w, int(x1)))
    ry0 = max(0, min(h, int(y0)))
    ry1 = max(0, min(h, int(y1)))
    if rx1 <= rx0 or ry1 <= ry0:
        return
    span = bytes(color) * (rx1 - rx0)
    row_len = (rx1 - rx0) * 3
    for y in range(ry0, ry1):
        start = (y * w + rx0) * 3
        buf[start : start + row_len] = span


def _draw_text(buf, w, h, text, x, y, color, scale=2):
    cursor_x = int(x)
    for ch in str(text).upper()[:36]:
        glyph = _FONT_5X7.get(ch, _FONT_5X7[" "])
        for row_idx, bits in enumerate(glyph):
            for col_idx in range(5):
                if bits & (1 << (4 - col_idx)):
                    _fill_rect(
                        buf,
                        w,
                        h,
                        cursor_x + col_idx * scale,
                        y + row_idx * scale,
                        cursor_x + (col_idx + 1) * scale,
                        y + (row_idx + 1) * scale,
                        color,
                    )
        cursor_x += 6 * scale


def _render_trailer_frame_rgb(project, scene, frame_idx, total_frames, width, height):
    t = frame_idx / max(1, total_frames - 1)
    buf = bytearray(width * height * 3)
    # Smooth gradient slate background
    for y in range(height):
        gy = y / max(1, height - 1)
        r = int(8 + 18 * gy + 8 * math.sin(t * math.pi))
        g = int(14 + 22 * gy)
        b = int(30 + 38 * gy)
        row = bytes((r, g, b)) * width
        off = y * width * 3
        buf[off : off + width * 3] = row

    # Accent header bar and footer progress bar
    _fill_rect(buf, width, height, 0, 0, width, 6, (56, 189, 248))
    _fill_rect(buf, width, height, 0, height - 8, int(width * max(0.03, t)), height, (52, 211, 153))

    # Mini-map / level entity viewport card
    map_x0 = 24
    map_y0 = 62
    map_x1 = width - 24
    map_y1 = height - 48
    _fill_rect(buf, width, height, map_x0, map_y0, map_x1, map_y1, (11, 18, 34))
    _fill_rect(buf, width, height, map_x0, map_y0, map_x1, map_y0 + 2, (51, 65, 85))
    _fill_rect(buf, width, height, map_x0, map_y1 - 2, map_x1, map_y1, (51, 65, 85))
    _fill_rect(buf, width, height, map_x0, map_y0, map_x0 + 2, map_y1, (51, 65, 85))
    _fill_rect(buf, width, height, map_x1 - 2, map_y0, map_x1, map_y1, (51, 65, 85))

    mw = map_x1 - map_x0 - 16
    mh = map_y1 - map_y0 - 16
    is_3d = project.get("mode") == "3d"
    sw = max(1.0, float(scene.get("width", 800)))
    sh = max(1.0, float(scene.get("height", 450)))
    for idx, ent in enumerate(scene.get("entities", [])):
        px, py, pz = xyz(ent.get("position", [0, 0, 0]))
        sx, sy, _ = xyz(ent.get("size", [32, 32, 32]))
        if is_3d:
            nx = (px + 260.0) / 520.0
            nz = (pz + 260.0) / 520.0
            cx = map_x0 + 8 + nx * mw + math.sin(t * math.tau + idx) * 4.0
            cy = map_y0 + 8 + nz * mh
        else:
            cx = map_x0 + 8 + (px / sw) * mw + math.sin(t * math.tau + idx) * 2.5
            cy = map_y0 + 8 + (py / sh) * mh
        ew = max(8, min(56, sx * (mw / sw) * 1.15))
        eh = max(8, min(40, sy * (mh / sh) * 1.15))
        col = _hex_to_rgb_bytes(ent.get("color", "#38bdf8"))
        _fill_rect(buf, width, height, cx - ew * 0.5, cy - eh * 0.5, cx + ew * 0.5, cy + eh * 0.5, col)

    # Title / Beat slate text
    beat_label = "TITLE" if t < 0.25 else ("GAMEPLAY" if t < 0.65 else ("ACTION" if t < 0.85 else "PLAY NOW"))
    _draw_text(buf, width, height, project["name"][:24], 24, 22, (248, 250, 252), scale=2)
    _draw_text(buf, width, height, f"{project['mode'].upper()}  {beat_label}", 24, 44, (56, 189, 248), scale=1)
    _draw_text(buf, width, height, f"ROCKO TRAILER  F{frame_idx + 1}/{total_frames}", 24, height - 30, (148, 163, 184), scale=1)
    return bytes(buf)


def build_trailer_storyboard(project, *, fps=30, duration_frames=90):
    """Build deterministic trailer beat metadata matching actual rendered frame counts."""
    scene = next(
        (s for s in project["scenes"] if s["id"] == project["active_scene"]),
        project["scenes"][0],
    )
    requested = max(1, min(3600, int(duration_frames)))
    rendered = max(4, min(requested, 60))
    return {
        "engine": "rocko_trailer",
        "license": ROCKO_TRAILER_LICENSE_ID,
        "project_id": project["project_id"],
        "project_name": project["name"],
        "mode": project["mode"],
        "scene_id": scene["id"],
        "scene_name": scene["name"],
        "entity_count": len(scene.get("entities", [])),
        "fps": int(fps),
        "requested_frames": requested,
        "duration_frames": rendered,
        "duration_seconds": round(rendered / max(1, int(fps)), 2),
        "beats": [
            {"id": "title", "label": "Title Slate", "start_frame": 0, "end_frame": max(1, rendered // 4)},
            {"id": "intro", "label": "World Preview", "start_frame": rendered // 4, "end_frame": max(2, (rendered * 2) // 3)},
            {"id": "action", "label": "Entity Action", "start_frame": (rendered * 2) // 3, "end_frame": max(3, (rendered * 5) // 6)},
            {"id": "cta", "label": "Play Now Finale", "start_frame": (rendered * 5) // 6, "end_frame": rendered},
        ],
    }


def _compose_storyboard_sheet_png(tile_rgbs, tile_w, tile_h):
    sheet_w = tile_w * 2
    sheet_h = tile_h * 2
    sheet = bytearray(sheet_w * sheet_h * 3)
    for idx, rgb in enumerate(tile_rgbs[:4]):
        tx = (idx % 2) * tile_w
        ty = (idx // 2) * tile_h
        for row in range(tile_h):
            src_off = row * tile_w * 3
            dst_off = ((ty + row) * sheet_w + tx) * 3
            sheet[dst_off : dst_off + tile_w * 3] = rgb[src_off : src_off + tile_w * 3]
    return _encode_png_rgb(sheet_w, sheet_h, bytes(sheet))


def _render_rocko_trailer(export_dir, project, *, action, output_file, fps, duration_frames, env, which_fn):
    storyboard = build_trailer_storyboard(project, fps=fps, duration_frames=duration_frames)
    _write_export_marker(export_dir, "rocko_trailer", project["project_id"])
    sb_json_path = export_dir / "storyboard.json"
    _write_json_atomic(sb_json_path, storyboard)
    written = [str(sb_json_path)]

    if action == "check":
        return {
            "project_id": project["project_id"],
            "revision": project["revision"],
            "target": "rocko_trailer",
            "action": "check",
            "success": True,
            "returncode": 0,
            "command": ["builtin://rocko_trailer", "check"],
            "binary_path": "builtin://rocko_trailer",
            "workspace_dir": str(export_dir),
            "entry_path": str(sb_json_path),
            "files": written,
            "stdout": f"rocko_trailer storyboard validated ({storyboard['duration_frames']} frames @ {fps} fps).",
            "stderr": "",
        }

    scene = next(
        (s for s in project["scenes"] if s["id"] == project["active_scene"]),
        project["scenes"][0],
    )
    frame_w, frame_h = 320, 180
    render_count = storyboard["duration_frames"]
    frames_dir = _ensure_safe_dir(export_dir / "frames")
    assert_no_symlinks(frames_dir)
    for old_frame in frames_dir.glob("frame_*.png"):
        if not old_frame.is_symlink() and old_frame.is_file():
            old_frame.unlink()
    key_indices = [
        0,
        max(0, render_count // 3),
        max(0, (render_count * 2) // 3),
        max(0, render_count - 1),
    ]
    key_rgbs = []
    for idx in range(render_count):
        rgb = _render_trailer_frame_rgb(project, scene, idx, render_count, frame_w, frame_h)
        if idx in key_indices and len(key_rgbs) < 4:
            key_rgbs.append(rgb)
        frame_path = frames_dir / f"frame_{idx:04d}.png"
        assert_no_symlinks(frame_path)
        frame_path.write_bytes(_encode_png_rgb(frame_w, frame_h, rgb))
    while len(key_rgbs) < 4:
        key_rgbs.append(key_rgbs[-1])

    sheet_path = export_dir / "storyboard.png"
    assert_no_symlinks(sheet_path)
    sheet_path.write_bytes(_compose_storyboard_sheet_png(key_rgbs, frame_w, frame_h))
    written.append(str(sheet_path))

    out_name = output_file or "trailer.mp4"
    if not isinstance(out_name, str) or not OUTPUT_FILE_RE.fullmatch(out_name):
        raise invalid("output_file must be a safe filename ending in .mp4, .mov, .webm, or .png.")
    ext = Path(out_name).suffix.lower()
    ffmpeg_bin = _resolve_ffmpeg_binary(which_fn=which_fn)

    stdout_lines = [f"Rendered {render_count} deterministic PNG frames and storyboard.png."]
    stderr_lines = []
    encoder = "stdlib_png_storyboard"
    out_path = sheet_path
    cmd = ["builtin://rocko_trailer", "storyboard"]
    rc = 0
    fallback_reason = None

    if ext in {".mp4", ".webm", ".mov"} and ffmpeg_bin:
        target_video = export_dir / out_name
        assert_no_symlinks(target_video)
        if ext == ".webm":
            ff_cmd = [
                ffmpeg_bin, "-y", "-framerate", str(fps),
                "-i", str(frames_dir / "frame_%04d.png"),
                "-c:v", "libvpx-vp9", "-pix_fmt", "yuv420p", str(target_video),
            ]
        else:
            ff_cmd = [
                ffmpeg_bin, "-y", "-framerate", str(fps),
                "-i", str(frames_dir / "frame_%04d.png"),
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target_video),
            ]
        try:
            proc = _run_subprocess(ff_cmd, cwd=export_dir, env=env, timeout=120)
            cmd = proc["command"]
            rc = proc["returncode"]
            if proc["stdout"]:
                stdout_lines.append(proc["stdout"])
            if proc["stderr"]:
                stderr_lines.append(proc["stderr"])
            if rc == 0 and target_video.is_file():
                encoder = "ffmpeg"
                out_path = target_video
                written.append(str(target_video))
            else:
                fallback_reason = "ffmpeg_encode_failed"
                rc = 0
                stdout_lines.append("FFmpeg encoding unavailable for codec; fell back to storyboard.png.")
        except StudioError as err:
            fallback_reason = err.info.get("code", "ffmpeg_failed")
            stderr_lines.append(str(err))
            stdout_lines.append("FFmpeg invocation failed; fell back to storyboard.png.")
    elif ext in {".mp4", ".webm", ".mov"}:
        fallback_reason = "ffmpeg_not_found"
        stdout_lines.append("FFmpeg not installed; produced deterministic PNG frames and storyboard.png fallback.")
    elif ext == ".png" and out_name != "storyboard.png":
        target_png = export_dir / out_name
        assert_no_symlinks(target_png)
        shutil.copy2(sheet_path, target_png)
        out_path = target_png
        written.append(str(target_png))

    output_exists = out_path.is_file() and not out_path.is_symlink()
    result = {
        "project_id": project["project_id"],
        "revision": project["revision"],
        "target": "rocko_trailer",
        "action": action,
        "success": rc == 0 and output_exists,
        "returncode": rc,
        "command": cmd,
        "binary_path": ffmpeg_bin if encoder == "ffmpeg" else "builtin://rocko_trailer",
        "workspace_dir": str(export_dir),
        "entry_path": str(sb_json_path),
        "output_path": str(out_path),
        "output_exists": output_exists,
        "output_size_bytes": out_path.stat().st_size if output_exists else 0,
        "output_sha256": _file_sha256(out_path) if output_exists else "",
        "encoder": encoder,
        "output_format": out_path.suffix.lstrip(".").lower(),
        "frame_count": render_count,
        "files": written,
        "stdout": "\n".join(stdout_lines),
        "stderr": "\n".join(stderr_lines),
    }
    if fallback_reason:
        result["fallback_reason"] = fallback_reason
    return result


# ---------------------------------------------------------------------------
# Export Directory Guard & Bridge Runner
# ---------------------------------------------------------------------------
def _has_export_marker(export_dir, target):
    marker_path = export_dir / EXPORT_MARKER_NAME
    try:
        info = os.lstat(marker_path)
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        return False
    try:
        with directory(export_dir) as parent:
            raw = read_regular(parent, EXPORT_MARKER_NAME, 16 * 1024)
        data = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, StudioError):
        return False
    return isinstance(data, dict) and data.get("app") == "rocko-game-studio" and data.get("target") == target


def _write_export_marker(export_dir, target, project_id):
    return _write_json_atomic(
        export_dir / EXPORT_MARKER_NAME,
        {
            "schema_version": 1,
            "app": "rocko-game-studio",
            "target": target,
            "project_id": project_id,
            "updated_at": _utc_now(),
        },
    )


def _resolve_export_dir(data_dir, project, target, output_dir=None):
    safe_pid = identifier(project["project_id"], "Project ID")
    base = validate_runtime_dir(data_dir)
    if output_dir is not None:
        resolved = validate_runtime_dir(contained_path(output_dir))
        project_root = Path(project["root"]) if project.get("root") else None
        if (
            is_forbidden_export_root(resolved)
            or base.is_relative_to(resolved)
            or (project_root is not None and project_root.is_relative_to(resolved))
        ):
            raise invalid("Choose a dedicated export directory.")
        if resolved.exists():
            if any(resolved.iterdir()) and not _has_export_marker(resolved, target):
                raise StudioError(
                    409,
                    "output_exists",
                    f"Refusing to overwrite non-empty directory. Use an empty directory or an existing Rocko Game Studio {target} export directory.",
                )
        return _ensure_safe_dir(resolved)
    return _ensure_safe_dir(base / "exports" / safe_pid / target)


def _write_text_files(export_dir, files):
    written = []
    for name, content in sorted(files.items()):
        dest = export_dir / name
        assert_no_symlinks(dest)
        fd, tmp_name = tempfile.mkstemp(prefix=".export-", suffix=".tmp", dir=str(export_dir))
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(content.encode("utf-8"))
                stream.flush()
            os.replace(tmp_path, dest)
        finally:
            tmp_path.unlink(missing_ok=True)
        written.append(str(dest))
    return written


def run_bridge(
    data_dir,
    project,
    target,
    *,
    action=None,
    output_dir=None,
    output_file=None,
    fps=30,
    duration_frames=90,
    run_check=False,
    which_fn=shutil.which,
):
    """Write real workspace files for target engine and execute it live."""
    migrated_from = None
    canonical = target
    if target in LEGACY_TARGET_ALIASES:
        migrated_from = target
        canonical = LEGACY_TARGET_ALIASES[target]
    if canonical not in {"rocko_3d", "rocko_trailer", "godot"}:
        raise invalid("bridge_run target must be rocko_3d, rocko_trailer, or godot (legacy aliases: raysynapse, raea).")
    with _target_lock(data_dir, canonical):
        res = _run_bridge_unlocked(
            data_dir,
            project,
            canonical,
            action=action,
            output_dir=output_dir,
            output_file=output_file,
            fps=fps,
            duration_frames=duration_frames,
            run_check=run_check,
            which_fn=which_fn,
        )
    if migrated_from:
        res["migrated_from"] = migrated_from
    return res


def _run_bridge_unlocked(
    data_dir,
    project,
    target,
    *,
    action=None,
    output_dir=None,
    output_file=None,
    fps=30,
    duration_frames=90,
    run_check=False,
    which_fn=shutil.which,
):
    runtime_dir = _ensure_safe_dir(app_runtime_dir(data_dir))
    env = _runtime_env(runtime_dir)

    if target == "rocko_3d":
        chosen_action = action or "export_project"
        if chosen_action not in {"export_project", "export_and_verify"}:
            raise invalid("rocko_3d bridge_run action must be export_project or export_and_verify.")
        export_dir = _resolve_export_dir(data_dir, project, "rocko_3d", output_dir)
        _write_export_marker(export_dir, "rocko_3d", project["project_id"])
        files_map = generate_rocko_3d_files(project)
        written_files = _write_text_files(export_dir, files_map)

        serve_path = export_dir / "serve.py"
        compile_res = _run_subprocess(
            [os.fspath(Path(sys.executable)), "-m", "py_compile", str(serve_path)],
            cwd=export_dir,
            env=env,
            timeout=30,
        )
        stdout_lines = [f"Rocko 3D native MIT WebGL2 PBR workspace exported to {export_dir}."]
        stderr_lines = [compile_res["stderr"]] if compile_res["stderr"] else []
        rc = compile_res["returncode"]
        node_bin = _which_non_wsl_c("node", which_fn=which_fn)
        if node_bin:
            js_check = _run_subprocess(
                [node_bin, "--check", str(export_dir / "main.mjs")],
                cwd=export_dir,
                env=env,
                timeout=20,
            )
            if js_check["returncode"] != 0:
                rc = js_check["returncode"]
                if js_check["stderr"]:
                    stderr_lines.append(js_check["stderr"])
            else:
                stdout_lines.append("node --check main.mjs: OK")

        index_path = export_dir / "index.html"
        output_exists = index_path.is_file()
        return {
            "project_id": project["project_id"],
            "revision": project["revision"],
            "target": "rocko_3d",
            "action": chosen_action,
            "success": rc == 0 and output_exists,
            "returncode": rc,
            "command": ["python3", str(serve_path), "8080"],
            "binary_path": "builtin://rocko_3d",
            "workspace_dir": str(export_dir),
            "entry_path": str(export_dir / "main.mjs"),
            "output_path": str(index_path),
            "output_exists": output_exists,
            "output_size_bytes": index_path.stat().st_size if output_exists else 0,
            "output_sha256": _file_sha256(index_path) if output_exists else "",
            "files": written_files,
            "stdout": "\n".join(stdout_lines),
            "stderr": "\n".join(stderr_lines),
        }

    if target == "rocko_trailer":
        chosen_action = action or "export_and_render"
        if chosen_action not in {"export_and_render", "check"}:
            raise invalid("rocko_trailer bridge_run action must be export_and_render or check.")
        if not 1 <= fps <= 120 or not 1 <= duration_frames <= 3600:
            raise invalid("fps must be 1..120 and duration_frames must be 1..3600.")
        export_dir = _resolve_export_dir(data_dir, project, "rocko_trailer", output_dir)
        return _render_rocko_trailer(
            export_dir,
            project,
            action=chosen_action,
            output_file=output_file,
            fps=fps,
            duration_frames=duration_frames,
            env=env,
            which_fn=which_fn,
        )

    # Godot 4 export_and_verify
    chosen_action = action or "export_and_verify"
    if chosen_action != "export_and_verify":
        raise invalid("godot bridge_run action must be export_and_verify.")
    godot_info = _resolve_godot_binary(data_dir, which_fn=which_fn)
    if godot_info is None:
        raise StudioError(
            412,
            "runtime_not_installed",
            "Godot 4 is not installed. Call bridge_install(target='godot', accept_license=True) first.",
            target="godot",
        )
    export_dir = _resolve_export_dir(data_dir, project, "godot", output_dir)
    _write_export_marker(export_dir, "godot", project["project_id"])
    godot_files = generate_godot_files(project)
    files = _write_text_files(export_dir, godot_files)
    proc = _run_subprocess(
        [godot_info["path"], "--headless", "--path", str(export_dir), "--quit"],
        cwd=export_dir,
        env=env,
        timeout=120,
    )
    return {
        "project_id": project["project_id"],
        "revision": project["revision"],
        "target": "godot",
        "action": "export_and_verify",
        "success": proc["returncode"] == 0,
        "returncode": proc["returncode"],
        "command": proc["command"],
        "binary_path": godot_info["path"],
        "workspace_dir": str(export_dir),
        "entry_path": str(export_dir / "project.godot"),
        "files": files,
        "stdout": proc["stdout"],
        "stderr": proc["stderr"],
    }
