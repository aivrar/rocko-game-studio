"""Managed local engine bridges: shared runtimes, 1-click install/remove, and live runs."""

import base64
import datetime
import fnmatch
import hashlib
import hmac
import json
import os
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from .engine import identifier, xyz
from .storage import (
    StudioError,
    app_runtime_dir,
    assert_no_symlinks,
    contained_path,
    directory,
    invalid,
    json_text,
    read_regular,
    shared_runtimes_dir,
    validate_runtime_dir,
)

RAEA_REPO = "shinyobjectz/raea"
RAEA_REPO_URL = "https://github.com/shinyobjectz/raea"
RAEA_RELEASES_API = "https://api.github.com/repos/shinyobjectz/raea/releases/latest"
RAEA_LICENSE_ID = "FSL-1.1-ALv2"
RAEA_LICENSE = (
    "FSL-1.1-ALv2 (converts to Apache-2.0 after 2 years) "
    "— user-installed external React/TS + Rust/Bevy GPU runtime"
)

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
    "gelatin": {
        "npm_package": "@gelatin/engine",
        "candidates": ("@gelatin/engine", "gelatin"),
        "license": "MIT",
        "repo": "IanCadle/Gelatin",
    },
    "rigby2d": {
        "npm_package": "@rigby2d/pixi-js",
        "candidates": ("@rigby2d/pixi-js", "rigby2d"),
        "license": "Apache-2.0 / MIT",
        "repo": "jaisurya-dev-art/rigby2d",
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
# Raea Linux x86_64 archive is ~346 MB compressed (~900 MB extracted);
# Godot 4 Linux x86_64 zip is ~64 MB compressed. Keep generous streaming limits.
MAX_DOWNLOAD_BYTES = 2 * 1024 * 1024 * 1024
MAX_EXTRACTED_BYTES = 4 * 1024 * 1024 * 1024
MAX_EXTRACTED_FILES = 100_000
MAX_METADATA_BYTES = 4 * 1024 * 1024
SENSITIVE_ARCHIVE_NAMES = frozenset({".ssh", ".env", ".git"})
STREAM_CHUNK_BYTES = 256 * 1024
MAX_OUTPUT_CHARS = 4_000
OUTPUT_FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\.(?:mp4|mov|webm|png)\Z")
USER_AGENT = "RockoGameStudio/0.3.1"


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
            502, "download_failed", f"GitHub request failed with HTTP {err.code}.", url=safe_url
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
        raise StudioError(502, "invalid_release_metadata", "GitHub release metadata was not valid JSON.") from None
    if not isinstance(parsed, dict):
        raise StudioError(502, "invalid_release_metadata", "GitHub release metadata must be a JSON object.")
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
    with open(path, "rb") as stream:
        while True:
            chunk = stream.read(STREAM_CHUNK_BYTES)
            if not chunk:
                break
            hasher.update(chunk)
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


def _validate_internal_link_target(stage_abs, rel, linkname, *, is_hardlink=False, strip_root=None):
    norm_link = (linkname or "").replace("\\", "/")
    if not norm_link or norm_link.startswith("/") or re.match(r"^[A-Za-z]:", norm_link):
        raise StudioError(422, "unsafe_archive", f"Archive link has unsafe target: {rel} -> {linkname}")
    if is_hardlink:
        target_rel = _safe_member_relpath(norm_link, strip_root=strip_root)
        if target_rel is None:
            raise StudioError(422, "unsafe_archive", f"Archive hardlink target is invalid: {rel}")
        candidate = os.path.normpath(os.path.join(stage_abs, str(target_rel)))
    else:
        base_dir = os.path.dirname(os.path.join(stage_abs, str(rel)))
        candidate = os.path.normpath(os.path.join(base_dir, norm_link))
    if candidate != stage_abs and not candidate.startswith(stage_abs + os.sep):
        raise StudioError(422, "unsafe_archive", f"Archive link escapes extract root: {rel} -> {linkname}")
    return candidate


def _safe_extract_raea_tar_gz(archive_path, stage_dir):
    """Safely extract Raea tar.gz into stage_dir (allowing benign SDK dotfiles & internal relative symlinks)."""
    total_expanded = 0
    file_count = 0
    found_raea = None
    deferred_symlinks = []
    deferred_hardlinks = []
    stage_abs = os.path.normpath(str(stage_dir.resolve()))
    try:
        tf = tarfile.open(archive_path, mode="r:gz")
    except (tarfile.TarError, OSError) as err:
        raise StudioError(422, "unsafe_archive", f"Invalid tar.gz archive: {err}") from None
    with tf:
        members = tf.getmembers()
        top_dirs = {
            m.name.replace("\\", "/").lstrip("./").split("/", 1)[0]
            for m in members
            if m.name.replace("\\", "/").lstrip("./")
        }
        strip_root = next(iter(top_dirs)) if len(top_dirs) == 1 and any(
            "/" in m.name.replace("\\", "/").lstrip("./") for m in members
        ) else None
        for member in members:
            if member.isdev() or member.isfifo() or member.ischr() or member.isblk():
                raise StudioError(
                    422, "unsafe_archive", f"Archive contains disallowed special file: {member.name}"
                )
            rel = _safe_member_relpath(member.name, strip_root=strip_root)
            if rel is None:
                continue
            dest_abs = os.path.normpath(os.path.join(stage_abs, str(rel)))
            if dest_abs != stage_abs and not dest_abs.startswith(stage_abs + os.sep):
                raise StudioError(422, "unsafe_archive", f"Archive entry escapes extract root: {member.name}")
            if member.isdir():
                Path(dest_abs).mkdir(parents=True, exist_ok=True)
                continue
            if member.issym():
                _validate_internal_link_target(stage_abs, rel, member.linkname, is_hardlink=False)
                deferred_symlinks.append((Path(dest_abs), member.linkname))
                continue
            if member.islnk():
                target_abs = _validate_internal_link_target(
                    stage_abs, rel, member.linkname, is_hardlink=True, strip_root=strip_root
                )
                deferred_hardlinks.append((Path(dest_abs), Path(target_abs)))
                continue
            if not member.isfile():
                raise StudioError(422, "unsafe_archive", f"Archive contains non-regular file: {member.name}")
            file_count += 1
            if file_count > MAX_EXTRACTED_FILES:
                raise StudioError(413, "archive_too_large", "Archive exceeds file count limit.")
            dest = Path(dest_abs)
            dest.parent.mkdir(parents=True, exist_ok=True)
            src = tf.extractfile(member)
            if src is None:
                continue
            with src, open(dest, "wb") as out:
                while True:
                    chunk = src.read(STREAM_CHUNK_BYTES)
                    if not chunk:
                        break
                    total_expanded += len(chunk)
                    if total_expanded > MAX_EXTRACTED_BYTES:
                        raise StudioError(413, "archive_too_large", "Archive exceeds extracted size limit.")
                    out.write(chunk)
            if member.mode & 0o111:
                os.chmod(dest, 0o755)
            else:
                os.chmod(dest, 0o644)
            if dest.name == "raea" and (found_raea is None or rel == Path("bin") / "raea"):
                found_raea = dest
    # Create validated internal links only after all regular files are safely written.
    for link_dest, target_path in deferred_hardlinks:
        if target_path.is_file() and not target_path.is_symlink():
            link_dest.parent.mkdir(parents=True, exist_ok=True)
            if not link_dest.exists():
                os.link(target_path, link_dest)
    stage_resolved = stage_dir.resolve()
    for link_dest, link_target in deferred_symlinks:
        link_dest.parent.mkdir(parents=True, exist_ok=True)
        if not link_dest.exists() and not link_dest.is_symlink():
            os.symlink(link_target, link_dest)
            resolved = link_dest.resolve()
            if resolved != stage_resolved and not resolved.is_relative_to(stage_resolved):
                link_dest.unlink(missing_ok=True)
                raise StudioError(
                    422, "unsafe_archive", f"Archive symlink chain escapes extract root: {link_dest.name}"
                )
    if found_raea is None:
        raise StudioError(502, "archive_missing_binary", "Raea archive did not contain a 'raea' executable.")
    final_bin = stage_dir / "bin" / "raea"
    final_bin.parent.mkdir(parents=True, exist_ok=True)
    if found_raea.resolve() != final_bin.resolve():
        source_dir = found_raea.parent
        os.replace(found_raea, final_bin)
        for companion in list(source_dir.iterdir()):
            if companion.is_file() and not companion.is_symlink() and ".so" in companion.name:
                os.replace(companion, final_bin.parent / companion.name)
    os.chmod(final_bin, 0o755)
    return final_bin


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
        os.chmod(bin_path, 0o755)
        return bin_path


def _runtime_env(runtime_dir, extra=None):
    tmp_dir = _ensure_safe_dir(runtime_dir / "tmp")
    cache_dir = _ensure_safe_dir(runtime_dir / ".npm-cache", allow_hidden_leaf=True)
    xdg_root = _ensure_safe_dir(runtime_dir / "xdg")
    xdg_cache = _ensure_safe_dir(xdg_root / "cache")
    xdg_config = _ensure_safe_dir(xdg_root / "config")
    xdg_data = _ensure_safe_dir(xdg_root / "data")
    env = os.environ.copy()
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


def _run_subprocess(cmd, *, cwd=None, env=None, timeout=60):
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd is not None else None,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as err:
        raise StudioError(412, "executable_not_found", f"Executable not found: {cmd[0]}") from err
    except subprocess.TimeoutExpired:
        raise StudioError(504, "execution_timeout", f"Command timed out after {timeout}s: {cmd[0]}") from None
    except OSError as err:
        raise StudioError(502, "execution_failed", f"Failed to execute {cmd[0]}: {err}") from None
    return {
        "command": [str(part) for part in cmd],
        "returncode": proc.returncode,
        "stdout": _truncate(proc.stdout or ""),
        "stderr": _truncate(proc.stderr or ""),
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


def _resolve_raea_binary(data_dir, which_fn=shutil.which):
    shared_dir = shared_runtimes_dir(data_dir)
    runtime_dir = app_runtime_dir(data_dir)
    installed_shared = _read_installed_runtime(shared_dir / "raea", "raea")
    if installed_shared is not None:
        return {**installed_shared, "location": "shared_runtime", "shared": True, "command": "raea"}
    installed_app = _read_installed_runtime(runtime_dir / "raea", "raea")
    if installed_app is not None:
        return {**installed_app, "location": "app_runtime", "shared": False, "command": "raea"}
    on_path = which_fn("raea")
    if on_path:
        return {
            "path": on_path,
            "version": None,
            "sha256": None,
            "location": "system_path",
            "shared": False,
            "command": "raea",
        }
    return None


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
        found = which_fn(name)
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


def probe_bridges_and_packs(data_dir, root=None, *, which_fn=shutil.which):
    """Read-only probe across SHARED_RUNTIMES, data/runtime, project root, and PATH."""
    shared_dir = shared_runtimes_dir(data_dir)
    runtime_dir = app_runtime_dir(data_dir)
    bridges = {}

    # Godot 4
    godot_info = _resolve_godot_binary(data_dir, which_fn=which_fn)
    godot_mcp_cmd = None
    for name in GODOT_MCP_COMMANDS:
        if which_fn(name):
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

    # Optional external probe-only bridges
    for engine_name, names in OTHER_COMMANDS.items():
        cmd = None
        cmd_path = None
        for name in names:
            found = which_fn(name)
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

    # Raea (shared across Motion Studio & Game Studio)
    raea_info = _resolve_raea_binary(data_dir, which_fn=which_fn)
    bridges["raea"] = {
        "ready": raea_info is not None,
        "command": raea_info["command"] if raea_info else None,
        "path": raea_info["path"] if raea_info else None,
        "version": raea_info["version"] if raea_info else None,
        "location": raea_info["location"] if raea_info else None,
        "shared": bool(raea_info["shared"]) if raea_info else False,
        "source": RAEA_REPO,
        "repo_url": RAEA_REPO_URL,
        "license": RAEA_LICENSE,
        "license_id": RAEA_LICENSE_ID,
        "bundled": False,
        "installable": True,
    }

    # JS Engine Packs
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


def _normalize_target(target, package_name=None):
    if target in JS_PACK_SPECS:
        return "js_pack", target
    if target == "js_pack":
        if package_name not in (*JS_PACK_SPECS, "all"):
            raise invalid("package_name must be one of three, playcanvas, phaser, rapier, gelatin, rigby2d, or all.")
        return "js_pack", package_name
    if target in {"raea", "godot"}:
        return target, None
    raise invalid("target must be raea, godot, js_pack, or a supported JS pack name.")


def _select_raea_assets(release):
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise StudioError(502, "release_asset_missing", "GitHub release contained no assets.")
    archive = next(
        (
            a for a in assets
            if isinstance(a, dict)
            and isinstance(a.get("name"), str)
            and fnmatch.fnmatch(a["name"], "raea-*-linux-x86_64.tar.gz")
        ),
        None,
    )
    if archive is None:
        archive = next(
            (
                a for a in assets
                if isinstance(a, dict)
                and isinstance(a.get("name"), str)
                and fnmatch.fnmatch(a["name"].lower(), "*linux*x86_64*.tar.gz")
            ),
            None,
        )
    if archive is None or not archive.get("browser_download_url"):
        raise StudioError(
            502, "release_asset_missing", "Latest raea release did not include a Linux x86_64 .tar.gz asset."
        )
    archive_name = archive["name"]
    checksum = next(
        (
            a for a in assets
            if isinstance(a, dict) and a.get("name") == f"{archive_name}.sha256"
        ),
        None,
    )
    if checksum is None:
        checksum = next(
            (
                a for a in assets
                if isinstance(a, dict)
                and isinstance(a.get("name"), str)
                and (
                    a["name"].lower().endswith(".sha256")
                    or "sha256" in a["name"].lower()
                )
            ),
            None,
        )
    if checksum is None or not checksum.get("browser_download_url"):
        raise StudioError(
            502,
            "checksum_missing",
            "Latest raea release is missing a required .sha256 checksum asset.",
            asset_name=archive_name,
        )
    return archive, checksum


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
    return archive, sha256_asset, sha512_asset


def _install_raea(data_dir, *, accept_license=None, force=False):
    if accept_license is not True:
        raise StudioError(
            400,
            "license_required",
            "Installing raea requires explicit license acceptance (accept_license=True).",
            target="raea",
            repo=RAEA_REPO,
            repo_url=RAEA_REPO_URL,
            license=RAEA_LICENSE,
            license_id=RAEA_LICENSE_ID,
        )
    shared_dir = _ensure_safe_dir(shared_runtimes_dir(data_dir))
    runtime_dir = _ensure_safe_dir(app_runtime_dir(data_dir))
    raea_dir = shared_dir / "raea"

    if not force:
        existing = _read_installed_runtime(raea_dir, "raea")
        if existing is not None:
            return {
                "target": "raea",
                "installed": True,
                "reused": True,
                "shared": True,
                "version": existing["version"] or "unknown",
                "license": RAEA_LICENSE,
                "repo": RAEA_REPO,
                "path": existing["path"],
                "install_dir": existing["install_dir"],
                "receipt_path": existing["receipt_path"],
                "sha256": existing["sha256"] or "",
                "smoke_check": existing["receipt"].get("smoke_check", {"reused": True}),
            }

    release = fetch_json(RAEA_RELEASES_API)
    tag = str(release.get("tag_name") or release.get("name") or "latest")
    archive_asset, checksum_asset = _select_raea_assets(release)
    archive_name = archive_asset["name"]

    stage_root = Path(tempfile.mkdtemp(prefix="_staging_raea_", dir=str(shared_dir)))
    try:
        archive_file = stage_root / "archive.tar.gz"
        dl = download_to_file(archive_asset["browser_download_url"], archive_file)
        checksum_text = fetch_text(checksum_asset["browser_download_url"])
        expected_sha256 = _parse_checksum_for_asset(checksum_text, archive_name, hex_len=64)
        _verify_checksum(dl["sha256"], expected_sha256, algorithm="sha256", asset_name=archive_name)

        extract_dir = stage_root / "install"
        extract_dir.mkdir(parents=True, exist_ok=True)
        staged_bin = _safe_extract_raea_tar_gz(archive_file, extract_dir)
        final_bin_path = raea_dir / "bin" / "raea"
        smoke = _smoke_check_binary(
            staged_bin, flags_list=[["--version"], ["--help"]], runtime_dir=runtime_dir, display_path=final_bin_path
        )
        binary_sha256 = _file_sha256(staged_bin)
        receipt = {
            "schema_version": 1,
            "target": "raea",
            "name": "raea",
            "repo": RAEA_REPO,
            "repo_url": RAEA_REPO_URL,
            "license": RAEA_LICENSE_ID,
            "license_detail": RAEA_LICENSE,
            "license_accepted": True,
            "version": tag,
            "asset_name": archive_name,
            "archive_sha256": dl["sha256"],
            "archive_size_bytes": dl["size_bytes"],
            "binary_sha256": binary_sha256,
            "binary_path": str(final_bin_path),
            "checksum_verified": True,
            "smoke_check": smoke,
            "installed_by": "rocko-game-studio",
            "installed_at": _utc_now(),
        }
        _write_json_atomic(extract_dir / "install.json", receipt)
        _publish_stage_dir(extract_dir, raea_dir)
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)

    return {
        "target": "raea",
        "installed": True,
        "reused": False,
        "shared": True,
        "version": tag,
        "license": RAEA_LICENSE,
        "repo": RAEA_REPO,
        "path": str(raea_dir / "bin" / "raea"),
        "install_dir": str(raea_dir),
        "receipt_path": str(raea_dir / "install.json"),
        "sha256": dl["sha256"],
        "smoke_check": smoke,
    }


def _install_godot(data_dir, *, accept_license=None, force=False):
    if accept_license is False:
        raise StudioError(
            400,
            "license_required",
            "License acceptance was declined for Godot 4.",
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

        checksum_verified = False
        checksum_algorithm = "none"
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
                if member.issym() or member.islnk() or member.isdev() or member.ischr() or member.isblk() or member.isfifo():
                    raise StudioError(422, "unsafe_archive_entry", f"Unsafe link/device entry in npm archive: {member.name!r}")
                raw_name = member.name.lstrip("./")
                if not raw_name:
                    continue
                if raw_name.startswith("/") or "\\" in raw_name or "\x00" in raw_name or ":" in raw_name:
                    raise StudioError(422, "unsafe_archive_entry", f"Unsafe path in npm archive: {member.name!r}")
                parts = [p for p in raw_name.split("/") if p and p != "."]
                if not parts or any(p == ".." or p.lower() in SENSITIVE_ARCHIVE_NAMES for p in parts):
                    raise StudioError(422, "unsafe_archive_entry", f"Restricted path in npm archive: {member.name!r}")
                target = (dest_resolved / Path(*parts)).resolve()
                if not target.is_relative_to(dest_resolved):
                    raise StudioError(422, "unsafe_archive_entry", f"Escaping path in npm archive: {member.name!r}")
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                if not member.isreg():
                    continue
                total_bytes += member.size
                if total_bytes > MAX_EXTRACTED_BYTES:
                    raise StudioError(413, "archive_size_limit", "npm archive exceeded extracted byte limit.")
                target.parent.mkdir(parents=True, exist_ok=True)
                src_f = tf.extractfile(member)
                if src_f is None:
                    continue
                with open(target, "wb") as out_f:
                    while True:
                        chunk = src_f.read(STREAM_CHUNK_BYTES)
                        if not chunk:
                            break
                        out_f.write(chunk)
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

    stage_root = _ensure_safe_dir(runtime_dir / f"stage_npm_{os.getpid()}")
    try:
        tgz_path = stage_root / "pkg.tgz"
        dl = download_to_file(tarball_url, tgz_path, timeout=120)
        if integrity.startswith("sha512-"):
            try:
                expected_hex = base64.b64decode(integrity[len("sha512-") :], validate=True).hex()
            except Exception:
                raise StudioError(422, "checksum_invalid", f"Malformed SRI sha512 integrity for {npm_package}.") from None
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
            raise StudioError(422, "checksum_invalid", f"npm registry entry for {npm_package} lacked integrity checksum.")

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
    if accept_license is False:
        raise StudioError(
            400,
            "license_required",
            "License acceptance was declined for JS engine packs.",
            target="js_pack",
            package_name=package_name,
            license="MIT / Apache-2.0",
        )
    selected = list(JS_PACK_SPECS) if package_name == "all" else [package_name]
    npm_packages = [JS_PACK_SPECS[key]["npm_package"] for key in selected]
    npm_bin = which_fn("npm")
    # Never rely on Windows C: interop npm inside WSL when installing Linux runtimes
    if npm_bin and npm_bin.replace("\\", "/").lower().startswith("/mnt/c/"):
        npm_bin = None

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


def install_bridge(data_dir, target, *, package_name=None, accept_license=None, force=False, which_fn=shutil.which):
    norm_target, norm_pkg = _normalize_target(target, package_name)
    if norm_target == "raea":
        return _install_raea(data_dir, accept_license=accept_license, force=bool(force))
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
    norm_target, norm_pkg = _normalize_target(target, package_name)
    if norm_target == "raea":
        shared_dir = shared_runtimes_dir(data_dir)
        raea_dir = shared_dir / "raea"
        removed = _safe_rmtree(raea_dir)
        return {
            "target": "raea",
            "removed": removed,
            "already_absent": not removed,
            "shared": True,
            "path": str(raea_dir),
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

    # JS packs removal
    runtime_dir = app_runtime_dir(data_dir)
    node_modules = runtime_dir / "node_modules"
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
            for candidate in JS_PACK_SPECS[key]["candidates"]:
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
    return {
        "target": "js_pack",
        "package_name": norm_pkg,
        "removed": removed_any,
        "already_absent": not removed_any,
        "shared": False,
        "path": str(node_modules),
        "packs": {key: status["packs"][key] for key in selected},
    }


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


def generate_raea_tsx(project, *, fps=30, duration_frames=90):
    """Generate a runnable Raea React/TSX 2D/3D game scene composition (edit.tsx)."""
    scene = next(
        (s for s in project["scenes"] if s["id"] == project["active_scene"]),
        project["scenes"][0],
    )
    width = max(320, min(1920, int(round(scene.get("width", 800)))))
    height = max(240, min(1080, int(round(scene.get("height", 450)))))
    comp_id = re.sub(r"[^A-Za-z0-9_-]+", "-", project["project_id"]).strip("-") or "game-scene"
    entities_payload = [
        {
            "id": str(ent.get("id", f"entity-{idx}")),
            "name": str(ent.get("name", f"Entity {idx}")),
            "kind": str(ent.get("kind", "prop")),
            "color": str(ent.get("color", "#38bdf8")),
            "position": xyz(ent.get("position", [0, 0, 0])),
            "velocity": xyz(ent.get("velocity", [0, 0, 0])),
            "size": xyz(ent.get("size", [32, 32, 32])),
        }
        for idx, ent in enumerate(scene.get("entities", []), start=1)
    ]
    scene_data = {
        "projectId": project["project_id"],
        "projectName": project["name"],
        "mode": project["mode"],
        "gameplay": project.get("gameplay", "platformer"),
        "sceneId": scene["id"],
        "sceneName": scene["name"],
        "width": width,
        "height": height,
        "entities": entities_payload,
    }
    scene_json = json.dumps(scene_data, indent=2, ensure_ascii=False)
    return f"""import {{ AbsoluteFill, Composition, interpolate, registerRoot, useCurrentFrame }} from "raea";

interface SceneEntity {{
  id: string;
  name: string;
  kind: string;
  color: string;
  position: [number, number, number];
  velocity: [number, number, number];
  size: [number, number, number];
}}

interface ScenePayload {{
  projectId: string;
  projectName: string;
  mode: string;
  gameplay: string;
  sceneId: string;
  sceneName: string;
  width: number;
  height: number;
  entities: SceneEntity[];
}}

const SCENE_DATA: ScenePayload = {scene_json};

function projectPoint(pos: readonly [number, number, number], is3D: boolean): [number, number, number] {{
  if (!is3D) {{
    return [pos[0], pos[1], 1];
  }}
  const scale = 480 / Math.max(120, 640 + pos[2]);
  const sx = SCENE_DATA.width / 2 + pos[0] * scale;
  const sy = SCENE_DATA.height * 0.63 + (-pos[1] + pos[2] * 0.35) * scale;
  return [sx, sy, scale];
}}

function GameScenePreview() {{
  const frame = useCurrentFrame();
  const t = frame / {fps};
  const is3D = SCENE_DATA.mode === "3d";
  const hudOpacity = interpolate(frame, [0, 12], [0, 1], {{
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  }});

  return (
    <AbsoluteFill
      style={{{{
        background: "linear-gradient(180deg, #0b1120 0%, #111827 100%)",
        color: "#f8fafc",
        fontFamily: "DejaVu Sans, sans-serif",
        overflow: "hidden",
      }}}}
    >
      {{SCENE_DATA.entities.map((ent: SceneEntity, idx: number) => {{
        const animatedPos: [number, number, number] = [
          ent.position[0] + ent.velocity[0] * t,
          ent.position[1] + ent.velocity[1] * t + Math.sin(t * 2.5 + idx) * (ent.kind === "collectible" ? 6 : 0),
          ent.position[2] + ent.velocity[2] * t,
        ];
        const [x, y, scale] = projectPoint(animatedPos, is3D);
        const w = Math.max(8, ent.size[0] * scale);
        const h = Math.max(8, ent.size[1] * scale);
        return (
          <div
            key={{ent.id}}
            style={{{{
              position: "absolute",
              left: x - w / 2,
              top: y - h / 2,
              width: w,
              height: h,
              backgroundColor: ent.color,
              borderRadius: ent.kind === "enemy" || ent.kind === "goal" ? "50%" : "6px",
              border: "2px solid rgba(248, 250, 252, 0.45)",
              boxShadow: "0 6px 18px rgba(0, 0, 0, 0.4)",
            }}}}
          />
        );
      }})}}
      <div
        style={{{{
          position: "absolute",
          top: Math.max(64, Math.round(SCENE_DATA.height * 0.14)),
          left: Math.max(64, Math.round(SCENE_DATA.width * 0.08)),
          padding: "10px 18px",
          borderRadius: 10,
          backgroundColor: "rgba(15, 23, 42, 0.86)",
          border: "1px solid rgba(148, 163, 184, 0.4)",
          opacity: hudOpacity,
          fontSize: Math.max(24, Math.round(SCENE_DATA.height * 0.055)),
          fontWeight: 700,
          lineHeight: 1.25,
        }}}}
      >
        {{SCENE_DATA.projectName}} · {{SCENE_DATA.mode.toUpperCase()}}
      </div>
    </AbsoluteFill>
  );
}}

registerRoot(() => (
  <Composition
    id={json.dumps(comp_id)}
    component={{GameScenePreview}}
    width={{{width}}}
    height={{{height}}}
    fps={{{fps}}}
    durationInFrames={{{duration_frames}}}
  />
));
"""


def _resolve_export_dir(data_dir, project_id, target, output_dir=None):
    safe_pid = identifier(project_id, "Project ID")
    if output_dir is not None:
        return _ensure_safe_dir(contained_path(output_dir))
    base = validate_runtime_dir(data_dir)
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
    if target not in {"raea", "godot"}:
        raise invalid("bridge_run target must be raea or godot.")
    runtime_dir = _ensure_safe_dir(app_runtime_dir(data_dir))
    env = _runtime_env(runtime_dir)

    if target == "raea":
        chosen_action = action or "export_and_render"
        if chosen_action not in {"export_and_render", "check"}:
            raise invalid("raea bridge_run action must be export_and_render or check.")
        raea_info = _resolve_raea_binary(data_dir, which_fn=which_fn)
        if raea_info is None:
            raise StudioError(
                412,
                "runtime_not_installed",
                "raea is not installed. Call bridge_install(target='raea', accept_license=True) first.",
                target="raea",
            )
        if not 1 <= fps <= 120 or not 1 <= duration_frames <= 3600:
            raise invalid("fps must be 1..120 and duration_frames must be 1..3600.")
        out_name = output_file or "out.mp4"
        if not isinstance(out_name, str) or not OUTPUT_FILE_RE.fullmatch(out_name):
            raise invalid("output_file must be a safe filename ending in .mp4, .mov, .webm, or .png.")
        export_dir = _resolve_export_dir(data_dir, project["project_id"], "raea", output_dir)
        tsx_source = generate_raea_tsx(project, fps=fps, duration_frames=duration_frames)
        manifest_snapshot = json.dumps(
            {
                "project_id": project["project_id"],
                "name": project["name"],
                "revision": project["revision"],
                "mode": project["mode"],
                "active_scene": project["active_scene"],
                "scenes": project["scenes"],
            },
            indent=2,
            ensure_ascii=False,
        ) + "\n"
        files = _write_text_files(export_dir, {"edit.tsx": tsx_source, "scene-manifest.json": manifest_snapshot})
        entry_path = export_dir / "edit.tsx"
        out_path = export_dir / out_name
        assert_no_symlinks(out_path)

        check_result = None
        if chosen_action == "check":
            proc = _run_subprocess([raea_info["path"], "check", str(entry_path)], cwd=export_dir, env=env, timeout=120)
            return {
                "project_id": project["project_id"],
                "revision": project["revision"],
                "target": "raea",
                "action": "check",
                "success": proc["returncode"] == 0,
                "returncode": proc["returncode"],
                "command": proc["command"],
                "binary_path": raea_info["path"],
                "workspace_dir": str(export_dir),
                "entry_path": str(entry_path),
                "files": files,
                "stdout": proc["stdout"],
                "stderr": proc["stderr"],
            }

        if run_check:
            check_result = _run_subprocess(
                [raea_info["path"], "check", str(entry_path)], cwd=export_dir, env=env, timeout=120
            )
        proc = _run_subprocess(
            [raea_info["path"], "render", str(entry_path), "-o", str(out_path)],
            cwd=export_dir,
            env=env,
            timeout=300,
        )
        output_exists = False
        output_size = 0
        output_sha256 = ""
        try:
            info = os.lstat(out_path)
        except FileNotFoundError:
            info = None
        if info is not None and stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode):
            output_exists = True
            output_size = info.st_size
            output_sha256 = _file_sha256(out_path)

        result = {
            "project_id": project["project_id"],
            "revision": project["revision"],
            "target": "raea",
            "action": "export_and_render",
            "success": proc["returncode"] == 0 and output_exists,
            "returncode": proc["returncode"],
            "command": proc["command"],
            "binary_path": raea_info["path"],
            "workspace_dir": str(export_dir),
            "entry_path": str(entry_path),
            "output_path": str(out_path),
            "output_exists": output_exists,
            "output_size_bytes": output_size,
            "files": files,
            "stdout": proc["stdout"],
            "stderr": proc["stderr"],
        }
        if output_sha256:
            result["output_sha256"] = output_sha256
        if check_result is not None:
            result["check_result"] = check_result
        return result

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
    export_dir = _resolve_export_dir(data_dir, project["project_id"], "godot", output_dir)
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
