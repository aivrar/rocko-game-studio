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
DB_PATH = APP_ROOT / "data" / "game_studio.sqlite3"
ROOTS = tuple(dict.fromkeys((Path("/var/lib/agent-rocko"), Path("/mnt/e"), APP_ROOT)))
PROJECT_BYTES = 27_000
ASSET_BYTES = 4 * 1024 * 1024
BUNDLE_ASSET_BYTES = 12 * 1024 * 1024
PRIVATE_NAMES = {
    "auth", "credentials", "keyring", "private", "private-keys", "secrets", "ssh", "tokens",
}
PRIVATE_SUFFIXES = {".pem", ".key", ".pfx", ".p12", ".kdbx"}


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


def contained_path(value, base=None, *, roots=None):
    if not isinstance(value, str) or not value or len(value) > 1000:
        raise invalid("A nonempty, bounded path is required.")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise invalid("Path contains a control character.")
    if value[:2].lower() == "e:" and value[2:3] in ("/", "\\"):
        value = "/mnt/e/" + value[3:].replace("\\", "/")
    if ":" in value or "\\" in value or value.startswith("//"):
        raise invalid("Use a Linux path or an absolute E: path.")
    path = Path(value)
    for part in path.parts:
        lowered = Path(part.casefold())
        if (
            part == ".."
            or part.startswith(".")
            or lowered.stem in PRIVATE_NAMES
            or lowered.suffix in PRIVATE_SUFFIXES
        ):
            raise invalid("Path contains a restricted component.")
    if not path.is_absolute():
        if base is None:
            raise invalid("An absolute path is required.")
        path = base / path
        if not path.is_relative_to(base):
            raise invalid("Path is outside the project root.")
    if not any(path.is_relative_to(root) for root in (ROOTS if roots is None else roots)):
        raise invalid("Path must be under /var/lib/agent-rocko or /mnt/e.")
    return path


def is_c_drive_path(value):
    if not isinstance(value, str):
        return False
    normalized = value.strip()
    if re.match(r"^(?:\\\\\?\\)?[cC]:", normalized):
        return True
    slashed = normalized.replace("\\", "/")
    return bool(re.match(r"^/+mnt/+[cC](?:/|$)", slashed))


def assert_no_symlinks(path):
    """Verify no existing component of path (or its ancestors) is a symlink."""
    for candidate in reversed((path, *path.parents)):
        try:
            info = os.lstat(candidate)
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode):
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
    drive_match = re.match(r"^([d-zD-Z]):[/\\](.*)$", value)
    if drive_match:
        letter = drive_match.group(1).lower()
        rest = drive_match.group(2).replace("\\", "/")
        value = f"/mnt/{letter}/{rest}" if rest else f"/mnt/{letter}"
    if ":" in value or "\\" in value or value.startswith("//"):
        raise invalid("Use a Linux path or an absolute non-C: drive path.")
    path = Path(value)
    if not path.is_absolute():
        raise invalid("Runtime path must be absolute.")
    parts = path.parts
    for idx, part in enumerate(parts):
        if part in ("/", ""):
            continue
        is_leaf = idx == len(parts) - 1
        lowered = Path(part.casefold())
        if part == ".." or (part.startswith(".") and not (allow_hidden_leaf and is_leaf)):
            raise invalid("Runtime path contains a restricted component.")
        if lowered.stem in PRIVATE_NAMES or lowered.suffix in PRIVATE_SUFFIXES:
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


def read_regular(parent, name, maximum):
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
        return contained_path(str(path), roots=(*ROOTS, APP_ROOT)) / DB_PATH.name
    return DB_PATH


@contextmanager
def database(path, *, write=False):
    """Use DELETE journaling and a read-only/query-only connection for reads."""
    with ExitStack() as stack:
        try:
            fd = stack.enter_context(directory(path.parent, create=write))
        except FileNotFoundError:
            if write:
                raise
            yield None
            return
        # Refuse links and special files for SQLite and its possible sidecars.
        for suffix in ("", "-journal", "-wal", "-shm"):
            try:
                info = os.stat(path.name + suffix, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                if not suffix and not write:
                    yield None
                    return
            else:
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise invalid("SQLite storage must use regular files without links.")
                if suffix in {"-wal", "-shm"}:
                    raise StudioError(503, "storage_unavailable", "SQLite storage must use DELETE journaling.")
        if write:
            # Create with private permissions and never follow a substituted link.
            db_fd = os.open(path.name, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=fd)
            os.close(db_fd)
        uri = Path(f"/proc/self/fd/{fd}/{path.name}").as_uri()
        conn = sqlite3.connect(f"{uri}?mode={'rw' if write else 'ro'}&nofollow=1", uri=True, timeout=5)
        try:
            if write:
                conn.execute("PRAGMA journal_mode=DELETE")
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
