"""Contained filesystem access and SQLite project transactions."""

import errno
import hashlib
import json
import os
import re
import sqlite3
import stat
from contextlib import ExitStack, contextmanager
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]
APP_ID = "rocko-game-studio"
DB_PATH = APP_ROOT / "data" / "game_studio.sqlite3"
PROJECT_BYTES = 27_000
ASSET_BYTES = 4 * 1024 * 1024
BUNDLE_ASSET_BYTES = 12 * 1024 * 1024
PRIVATE_NAMES = {
    "auth", "credentials", "keyring", "private", "private-keys", "secrets", "ssh", "tokens",
}
PRIVATE_SUFFIXES = {".pem", ".key", ".pfx", ".p12", ".kdbx"}
FORBIDDEN_NAMES = frozenset({
    "agentrocko",
    "agentrocko_apps",
    "cli-sign-in.json",
    "components",
    "apps",
    "state",
    "guardian-state",
})
ALWAYS_FORBIDDEN_NAMES = frozenset({"cli-sign-in.json", "components", "guardian-state"})
_ALLOWED_APP_SUBDIRS = frozenset({"data", "workspaces", "exports"})
_POSIX_DIR_FD = os.name != "nt" and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY")
_DRIVE_ROOT_RE = re.compile(r"^[d-zD-Z]:[/\\]?$")


class StudioError(Exception):
    def __init__(self, status, code, message, **details):
        super().__init__(message)
        self.status = status
        self.info = {"status": status, "code": code, "message": message, **details}


def invalid(message):
    return StudioError(400, "invalid_argument", message)


def json_text(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(content):
    return hashlib.sha256(content).hexdigest()


def is_c_drive_path(value):
    if not isinstance(value, str):
        return False
    normalized = value.strip()
    if re.match(r"^(?:\\\\\?\\|//\?/)?[cC]:", normalized):
        return True
    slashed = normalized.replace("\\", "/")
    return bool(re.match(r"^/+mnt/+[cC](?:/|$)", slashed))


def _is_bare_drive_or_state_root(path):
    if os.name == "nt":
        if not path.anchor or path == Path(path.anchor):
            return True
    else:
        parts = path.parts
        if len(parts) <= 1:
            return True
        if len(parts) == 3 and parts[1] == "mnt" and bool(re.fullmatch(r"[a-zA-Z]", parts[2])):
            return True
        if path == Path("/var/lib/agent-rocko"):
            return True
    raw_state = (os.environ.get("AR_STATE_ROOT") or "").strip()
    if raw_state and not is_c_drive_path(raw_state):
        try:
            state_path = Path(_normalize_portable_path_str(raw_state))
            if path == state_path:
                return True
        except StudioError:
            pass
    return False


def _is_safe_root_candidate(path):
    if not path.is_absolute() or is_c_drive_path(str(path)) or _is_bare_drive_or_state_root(path):
        return False
    segs = [
        p for p in path.parts
        if p not in ("/", "\\", "") and not _DRIVE_ROOT_RE.fullmatch(p)
    ]
    if not segs:
        return False
    lowered = [s.casefold() for s in segs]
    for raw_seg, low_seg in zip(segs, lowered):
        stem = Path(low_seg).stem
        suffix = Path(low_seg).suffix
        if raw_seg == ".." or raw_seg.startswith(".") or stem in PRIVATE_NAMES or suffix in PRIVATE_SUFFIXES:
            return False
        if low_seg in ALWAYS_FORBIDDEN_NAMES or stem in ALWAYS_FORBIDDEN_NAMES:
            return False
    if lowered[-1] in FORBIDDEN_NAMES or Path(lowered[-1]).stem in FORBIDDEN_NAMES:
        return False
    for idx, low_seg in enumerate(lowered):
        if low_seg in ("apps", "agentrocko_apps"):
            # Only permit this app's own explicit data/workspaces/exports directories.
            if (
                idx + 2 >= len(lowered)
                or lowered[idx + 1] != APP_ID
                or lowered[idx + 2] not in _ALLOWED_APP_SUBDIRS
            ):
                return False
        elif low_seg in ("agentrocko", "state"):
            tail = lowered[idx + 1 :]
            ok_tail = (
                (len(tail) >= 1 and tail[0] in ("workspaces", "exports"))
                or (len(tail) >= 3 and tail[0] == "apps" and tail[1] == APP_ID and tail[2] in _ALLOWED_APP_SUBDIRS)
            )
            if not ok_tail:
                return False
    return True


def _try_normalize_root(raw):
    if not isinstance(raw, str) or not raw.strip() or is_c_drive_path(raw):
        return None
    try:
        normalized = _normalize_portable_path_str(raw.strip())
    except StudioError:
        return None
    candidate = Path(normalized)
    return candidate if candidate.is_absolute() else None


def _derive_portable_roots():
    roots = []

    def _add(candidate):
        if candidate is not None and _is_safe_root_candidate(candidate):
            roots.append(candidate)

    # Explicit app-owned data, workspace, and export directories (never bare APP_ROOT or bare drives).
    if not is_c_drive_path(str(APP_ROOT)):
        for sub in ("data", "workspaces", "exports"):
            _add(APP_ROOT / sub)

    # Explicit state-root subdirectories (never bare /var/lib/agent-rocko or bare AR_STATE_ROOT).
    state_bases = []
    raw_state = os.environ.get("AR_STATE_ROOT")
    state_env_path = _try_normalize_root(raw_state)
    if state_env_path is not None:
        state_bases.append(state_env_path)
    if os.name != "nt":
        state_bases.append(Path("/var/lib/agent-rocko"))
    for base in state_bases:
        _add(base / "apps" / APP_ID / "data")
        _add(base / "workspaces")
        _add(base / "exports")

    # Explicit app-data / workspace / export directory overrides.
    for env_name in ("ROCKO_APP_DATA_DIR", "ROCKO_WORKSPACE_DIR", "ROCKO_EXPORT_DIR"):
        cand = _try_normalize_root(os.environ.get(env_name))
        _add(cand)

    # Portable / data root overrides map only to explicit subdirs (never stripped to bare drive anchors).
    for env_name in ("ROCKO_DATA_ROOT", "ROCKO_PORTABLE_ROOT"):
        base = _try_normalize_root(os.environ.get(env_name))
        if base is None:
            continue
        if env_name == "ROCKO_DATA_ROOT":
            _add(base)
        _add(base / "apps" / APP_ID / "data")
        _add(base / "workspaces")
        _add(base / "exports")

    return tuple(dict.fromkeys(roots))


def _normalize_portable_path_str(value):
    """Normalize non-C: drive paths cleanly for POSIX/WSL or native Windows."""
    if is_c_drive_path(value):
        raise invalid("C: drive paths (/mnt/c, C:\\) are prohibited.")
    if os.name == "nt":
        mnt_match = re.match(r"^/+mnt/+([d-zD-Z])(?:/(.*))?$", value.replace("\\", "/"))
        if mnt_match:
            letter = mnt_match.group(1).upper()
            rest = (mnt_match.group(2) or "").lstrip("/")
            if ":" in rest:
                raise invalid("Path contains an invalid drive specifier.")
            return f"{letter}:/{rest}" if rest else f"{letter}:/"
        drive_match = re.match(r"^([d-zD-Z]):(?:[/\\](.*))?$", value)
        if drive_match:
            letter = drive_match.group(1).upper()
            rest = (drive_match.group(2) or "").replace("\\", "/").lstrip("/")
            if ":" in rest:
                raise invalid("Path contains an invalid drive specifier.")
            return f"{letter}:/{rest}" if rest else f"{letter}:/"
        if ":" in value or value.startswith("//") or value.startswith("\\\\"):
            raise invalid("Use a valid non-C: path.")
        return value.replace("\\", "/")
    drive_match = re.match(r"^([d-zD-Z]):(?:[/\\](.*))?$", value)
    if drive_match:
        letter = drive_match.group(1).lower()
        rest = (drive_match.group(2) or "").replace("\\", "/").lstrip("/")
        value = f"/mnt/{letter}/{rest}" if rest else f"/mnt/{letter}"
    if ":" in value or "\\" in value or value.startswith("//"):
        raise invalid("Use a Linux path or an absolute non-C: drive path.")
    return value


_INITIAL_ROOTS = _derive_portable_roots()
ROOTS = _INITIAL_ROOTS


def effective_roots():
    if ROOTS != _INITIAL_ROOTS:
        return ROOTS
    return _derive_portable_roots()


def is_forbidden_export_root(path):
    if path in effective_roots():
        return True
    return _is_bare_drive_or_state_root(path)


def contained_path(value, base=None, *, roots=None):
    if not isinstance(value, str) or not value or len(value) > 1000:
        raise invalid("A nonempty, bounded path is required.")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise invalid("Path contains a control character.")
    normalized = _normalize_portable_path_str(value)
    path = Path(normalized)
    for part in path.parts:
        if part in ("/", "\\", "") or _DRIVE_ROOT_RE.fullmatch(part):
            continue
        low = part.casefold()
        lowered = Path(low)
        if (
            part == ".."
            or part.startswith(".")
            or lowered.stem in PRIVATE_NAMES
            or lowered.suffix in PRIVATE_SUFFIXES
            or low in ALWAYS_FORBIDDEN_NAMES
            or lowered.stem in ALWAYS_FORBIDDEN_NAMES
        ):
            raise invalid("Path contains a restricted component.")
    if not path.is_absolute():
        if base is None:
            raise invalid("An absolute path is required.")
        path = base / path
        if not path.is_relative_to(base):
            raise invalid("Path is outside the project root.")
    if _is_bare_drive_or_state_root(path):
        raise invalid("Bare drive or system roots are not permitted.")
    active_roots = roots if roots is not None else effective_roots()
    matched_root = None
    for root in active_roots:
        norm_root = Path(_normalize_portable_path_str(str(root)))
        if _is_bare_drive_or_state_root(norm_root):
            continue
        if path.is_relative_to(norm_root):
            matched_root = norm_root
            break
    if matched_root is None:
        raise invalid("Path is outside the permitted portable roots.")
    for part in path.relative_to(matched_root).parts:
        low = part.casefold()
        if low in FORBIDDEN_NAMES or Path(low).stem in FORBIDDEN_NAMES:
            raise invalid("Path contains a restricted component.")
    if not _is_safe_root_candidate(matched_root):
        raise invalid("Path is outside the permitted portable roots.")
    return path


def is_link(info):
    # Windows junctions are directories with a reparse point, not S_IFLNK.
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def assert_no_symlinks(path):
    """Verify no existing component of path (or its ancestors) is a symlink."""
    for candidate in reversed((path, *path.parents)):
        try:
            info = os.lstat(candidate)
        except FileNotFoundError:
            continue
        if is_link(info):
            raise invalid("Symlinks are not permitted in runtime paths.")


def validate_runtime_dir(raw_value, *, allow_hidden_leaf=False):
    """Validate a portable runtime directory off C:, rejecting traversal and symlinks."""
    if raw_value is None:
        raise invalid("A nonempty, bounded runtime path is required.")
    value = os.fspath(raw_value)
    if not isinstance(value, str) or not value.strip() or len(value) > 1000:
        raise invalid("A nonempty, bounded runtime path is required.")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise invalid("Runtime path contains a control character.")
    if is_c_drive_path(value):
        raise invalid("C: drive paths (/mnt/c, C:\\) are prohibited for runtime storage.")
    raw_segments = [seg for seg in re.split(r"[/\\]", value) if seg]
    if ".." in raw_segments:
        raise invalid("Path traversal ('..') is prohibited in runtime paths.")
    normalized = _normalize_portable_path_str(value)
    path = Path(normalized)
    if not path.is_absolute() or _is_bare_drive_or_state_root(path):
        raise invalid("Runtime path must be a dedicated absolute path.")
    parts = path.parts
    for idx, part in enumerate(parts):
        if part in ("/", "\\", "") or _DRIVE_ROOT_RE.fullmatch(part):
            continue
        is_leaf = idx == len(parts) - 1
        low = part.casefold()
        lowered = Path(low)
        if part == ".." or (part.startswith(".") and not (allow_hidden_leaf and is_leaf)):
            raise invalid("Runtime path contains a restricted component.")
        if (
            lowered.stem in PRIVATE_NAMES
            or lowered.suffix in PRIVATE_SUFFIXES
            or low in ALWAYS_FORBIDDEN_NAMES
            or lowered.stem in ALWAYS_FORBIDDEN_NAMES
        ):
            raise invalid("Runtime path contains a restricted component.")
    if path.name.casefold() in FORBIDDEN_NAMES:
        raise invalid("Runtime path contains a restricted component.")
    assert_no_symlinks(path)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISDIR(info.st_mode):
            raise invalid("Runtime path exists and is not a directory.")
    return path


def shared_runtimes_dir(data_dir):
    """Derive portable shared runtimes dir for cross-studio reuse (off C:)."""
    env_dir = os.environ.get("ROCKO_SHARED_RUNTIMES_DIR")
    if env_dir is not None and env_dir != "":
        return validate_runtime_dir(env_dir)
    base_data = validate_runtime_dir(data_dir)
    return validate_runtime_dir(base_data.parent.parent / "_shared_runtimes")


def app_runtime_dir(data_dir):
    base_data = validate_runtime_dir(data_dir)
    return validate_runtime_dir(base_data / "runtime")


@contextmanager
def directory(path, *, create=False, mode=0o700):
    """Walk from the filesystem root without following links, even during writes."""
    if _POSIX_DIR_FD:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = os.open("/", flags)
        try:
            for name in path.parts[1:]:
                if create:
                    try:
                        os.mkdir(name, mode=mode, dir_fd=fd)
                    except FileExistsError:
                        pass
                try:
                    child = os.open(name, flags, dir_fd=fd)
                except OSError as error:
                    if error.errno in (errno.ENOTDIR, errno.ELOOP):
                        raise invalid("Directory path contains a link or non-directory component.") from None
                    raise
                os.close(fd)
                fd = child
            yield fd
        finally:
            os.close(fd)
        return

    current = Path(path.anchor)
    assert_no_symlinks(current)
    for name in path.parts[1:]:
        current = current / name
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            if not create:
                raise
            try:
                os.mkdir(current, mode=mode)
            except FileExistsError:
                pass
            info = os.lstat(current)
        if is_link(info) or not stat.S_ISDIR(info.st_mode):
            raise invalid("Directory path contains a link or non-directory component.")
    yield current


def read_regular(parent, name, maximum):
    if isinstance(parent, int):
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise invalid("Assets and output files must be regular files without links.")
            if info.st_size > maximum:
                raise StudioError(413, "size_limit", "File exceeds its size budget.")
            payload = stream.read(maximum + 1)
            if len(payload) > maximum:
                raise StudioError(413, "size_limit", "File exceeds its size budget.")
            return payload
    target = Path(parent) / name
    assert_no_symlinks(target)
    info = os.lstat(target)
    if is_link(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise invalid("Assets and output files must be regular files without links.")
    if info.st_size > maximum:
        raise StudioError(413, "size_limit", "File exceeds its size budget.")
    with open(target, "rb") as stream:
        payload = stream.read(maximum + 1)
        if len(payload) > maximum:
            raise StudioError(413, "size_limit", "File exceeds its size budget.")
        return payload


def asset_bytes(path):
    try:
        with directory(path.parent) as parent:
            return read_regular(parent, path.name, ASSET_BYTES)
    except OSError:
        raise invalid("Asset must be an accessible regular file inside an allowed root.") from None


def database_path(context):
    configured = context.get("data_dir")
    if configured is not None:
        return contained_path(configured) / DB_PATH.name
    configured = os.environ.get("ROCKO_APP_DATA_DIR")
    if configured:
        path = Path(configured)
        if not path.is_absolute():
            path = APP_ROOT / path
        return contained_path(str(path), roots=(*effective_roots(), APP_ROOT / "data")) / DB_PATH.name
    return DB_PATH


@contextmanager
def database(path, *, write=False):
    """Use WAL journaling with busy_timeout=30000 and a read-only/query-only connection for reads."""
    with ExitStack() as stack:
        try:
            parent = stack.enter_context(directory(path.parent, create=write))
        except FileNotFoundError:
            if write:
                raise
            yield None
            return
        # Refuse links and special files for SQLite and its sidecars.
        for suffix in ("", "-journal", "-wal", "-shm"):
            try:
                if isinstance(parent, int):
                    info = os.stat(path.name + suffix, dir_fd=parent, follow_symlinks=False)
                else:
                    info = os.lstat(Path(parent) / (path.name + suffix))
            except FileNotFoundError:
                if not suffix and not write:
                    yield None
                    return
            else:
                if is_link(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise invalid("SQLite storage must use regular files without links.")
        if isinstance(parent, int):
            if write:
                # Create with private permissions and never follow a substituted link.
                db_fd = os.open(
                    path.name,
                    os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                    0o600,
                    dir_fd=parent,
                )
                os.close(db_fd)
            uri = Path(f"/proc/self/fd/{parent}/{path.name}").as_uri()
            conn = sqlite3.connect(f"{uri}?mode={'rw' if write else 'ro'}&nofollow=1", uri=True, timeout=30)
        else:
            db_file = Path(parent) / path.name
            if write and not db_file.exists():
                db_fd = os.open(db_file, os.O_WRONLY | os.O_CREAT, 0o600)
                os.close(db_fd)
            uri = db_file.as_uri()
            conn = sqlite3.connect(f"{uri}?mode={'rw' if write else 'ro'}", uri=True, timeout=30)
        try:
            conn.execute("PRAGMA busy_timeout=30000")
            if write:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS projects "
                    "(id TEXT PRIMARY KEY, document TEXT NOT NULL, session TEXT NOT NULL)"
                )
                conn.execute("BEGIN IMMEDIATE")
            else:
                conn.execute("PRAGMA query_only=ON")
                conn.execute("BEGIN")
                table = conn.execute(
                    "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='projects'"
                ).fetchone()
                if table is None:
                    yield None
                    return
            yield conn
            if write:
                conn.commit()
        finally:
            conn.close()


def load_project(conn, project_id):
    row = None if conn is None else conn.execute(
        "SELECT document FROM projects WHERE id=?", (project_id,)
    ).fetchone()
    if row is None:
        raise StudioError(404, "not_found", "Project does not exist.")
    return json.loads(row[0])


def list_projects(conn, offset, limit):
    if conn is None:
        return [], False
    rows = conn.execute(
        "SELECT document FROM projects ORDER BY id LIMIT ? OFFSET ?", (limit + 1, offset)
    ).fetchall()
    summaries = []
    for (document,) in rows[:limit]:
        project = json.loads(document)
        summaries.append({key: project[key] for key in ("project_id", "name", "template", "mode", "revision")})
    return summaries, len(rows) > limit


def save_project(conn, project):
    document = json_text(project)
    if len(document) > PROJECT_BYTES:
        raise StudioError(413, "project_size_limit", "Project exceeds its JSON size budget.")
    conn.execute("UPDATE projects SET document=? WHERE id=?", (document, project["project_id"]))


def insert_project(conn, project):
    session = {"revision": 0, "lock_owner": None, "active_scene": project["active_scene"], "cursors": {}, "playtest_log": []}
    try:
        conn.execute(
            "INSERT INTO projects (id, document, session) VALUES (?, ?, ?)",
            (project["project_id"], json_text(project), json_text(session)),
        )
    except sqlite3.IntegrityError:
        raise StudioError(409, "project_exists", "Project ID already exists.") from None


def load_session(conn, project_id):
    row = conn.execute("SELECT session FROM projects WHERE id=?", (project_id,)).fetchone()
    return json.loads(row[0])


def save_session(conn, project_id, session):
    document = json_text(session)
    if len(document) > 16_000:
        raise StudioError(413, "session_size_limit", "Session exceeds its JSON size budget.")
    conn.execute("UPDATE projects SET session=? WHERE id=?", (document, project_id))
