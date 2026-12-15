from contextlib import closing, contextmanager
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from uuid import uuid4

from ._memory import metadata, require_orca_record
from ._registry import MEMORY, ProjectError, git_checkout, load_config


def active_request(request_id):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-z0-9][a-z0-9-]*", request_id):
        raise ProjectError("Pass the exact Request ID.")
    record = MEMORY / "active" / request_id / "request.md"
    if any(path.is_symlink() for path in (MEMORY.parent, MEMORY, record.parent.parent, record.parent, record)):
        raise ProjectError(f"Refusing a symbolic link in the active request path: {record}.")
    fields = metadata(record)
    if fields.get("Request ID") != request_id or fields.get("Status") not in {"in-progress", "waiting"}:
        raise ProjectError(f"Request {request_id} is not active.")
    require_orca_record(fields)
    return fields


def git_output(path, *args):
    result = subprocess.run(
        ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(path), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=15,
    )
    if result.returncode:
        message = os.fsdecode(result.stderr).strip() or f"exit status {result.returncode}"
        raise ProjectError(f"Git {args[0]} failed for {path}: {message}")
    return result.stdout


def git_common_dir(checkout):
    return git_output(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir").removesuffix(b"\n")


def linked_worktree(checkout, common_dir, path):
    if not path.is_absolute():
        raise ProjectError("The worktree path must be absolute.")
    resolved = path.resolve(strict=True)
    if resolved == checkout:
        raise ProjectError("The main checkout cannot be reserved as a worktree.")
    info = git_output(resolved, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir")
    if info.removesuffix(b"\n").rsplit(b"\n", 1) != [os.fsencode(resolved), common_dir]:
        raise ProjectError(f"{resolved} is not a linked worktree of {checkout}.")
    return resolved


@contextmanager
def _database(*, write=False):
    path = MEMORY / "worktree-reservations.sqlite3"
    if MEMORY.parent.is_symlink() or MEMORY.is_symlink() or path.is_symlink():
        raise ProjectError(f"Refusing a symbolic link in the reservation store path: {path}.")
    if not write and not path.exists():
        yield None
        return
    if write:
        MEMORY.mkdir(parents=True, exist_ok=True)
    try:
        uri = path.as_uri() + ("?mode=rwc" if write else "?mode=ro")
        with closing(sqlite3.connect(uri, uri=True)) as connection, connection:
            if write:
                connection.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE IF NOT EXISTS reservations (
                        repository TEXT NOT NULL,
                        path TEXT NOT NULL,
                        request_id TEXT NOT NULL,
                        PRIMARY KEY (repository, path)
                    ) WITHOUT ROWID;
                    CREATE TABLE IF NOT EXISTS orca_creations (
                        repository TEXT NOT NULL,
                        path TEXT NOT NULL,
                        request_id TEXT,
                        token TEXT NOT NULL,
                        PRIMARY KEY (repository, path)
                    ) WITHOUT ROWID;
                    COMMIT;
                """)
                connection.execute("BEGIN IMMEDIATE")
            yield connection
    except sqlite3.Error as error:
        raise ProjectError(f"Worktree reservations are unavailable: {error}") from error


def _reservations(connection, repository):
    return dict(connection.execute("SELECT path, request_id FROM reservations WHERE repository = ?", (repository,)))


def reservations_for(repository):
    with _database() as connection:
        return _reservations(connection, repository) if connection is not None else {}


def require_new_worktree(reservations, request_id):
    for path, owner in reservations.items():
        if owner == request_id and os.path.lexists(path):
            raise ProjectError(f"Request {request_id} already owns {path}; continue in its assigned worktree.")


def managed_checkout(repository):
    checkout = load_config().get(repository)
    if checkout is None:
        raise ProjectError(f"Repository {repository} is not managed.")
    if not git_checkout(checkout):
        raise ProjectError(f"Cannot verify the main checkout of {repository}: {checkout}.")
    return checkout


def _creation_marker(path):
    git_dir = Path(os.fsdecode(git_output(path, "rev-parse", "--absolute-git-dir").removesuffix(b"\n")))
    return git_dir / "cockpit-supervisor-creation"


def record_creation(repository, checkout, path, request_id):
    """Record proof only immediately after this process successfully creates a new checkout."""
    if checkout != managed_checkout(repository):
        raise ProjectError("The registered main checkout changed during creation.")
    if request_id is not None:
        active_request(request_id)
    path = linked_worktree(checkout, git_common_dir(checkout), Path(path))
    token = uuid4().hex
    with _database(write=True) as connection:
        connection.execute("INSERT INTO orca_creations VALUES (?, ?, ?, ?)",
                           (repository, str(path), request_id, token))
        with _creation_marker(path).open("x", encoding="ascii") as marker:
            marker.write(token)
    return path


def _creation(connection, repository, path):
    row = None if connection is None else connection.execute(
        "SELECT request_id, token FROM orca_creations WHERE repository = ? AND path = ?",
        (repository, str(path)),
    ).fetchone()
    if row is not None:
        marker = _creation_marker(path)
        if not marker.is_symlink() and marker.is_file() and marker.read_text(encoding="ascii") == row[1]:
            return row[0]
    raise ProjectError(f"Worktree {path} has no verified Cockpit Supervisor creation evidence.")


def creation_owner(repository, checkout, path):
    path = linked_worktree(checkout, git_common_dir(checkout), Path(path))
    with _database() as connection:
        return _creation(connection, repository, path)


def reservation_owner(repository, checkout, path):
    path = linked_worktree(checkout, git_common_dir(checkout), Path(path))
    with _database() as connection:
        if connection is None:
            return None
        row = connection.execute("SELECT request_id FROM reservations WHERE repository = ? AND path = ?",
                                 (repository, str(path))).fetchone()
        if row is not None and _creation(connection, repository, path) == row[0]:
            return row[0]
    return None


def reserve_worktree(repository, path, request_id):
    """Reserve a worktree created by Orca after verifying its local Git identity."""
    active_request(request_id)
    checkout = managed_checkout(repository)
    path = str(linked_worktree(checkout, git_common_dir(checkout), Path(path)))
    with _database(write=True) as connection:
        if _creation(connection, repository, path) != request_id:
            raise ProjectError(f"Worktree {path} was not created for request {request_id}.")
        reservations = _reservations(connection, repository)
        owner = reservations.get(path)
        if owner is not None and owner != request_id:
            raise ProjectError(f"Worktree {path} is already reserved by request {owner}.")
        if owner is None:
            require_new_worktree(reservations, request_id)
            connection.execute("INSERT INTO reservations VALUES (?, ?, ?)", (repository, path, request_id))
    return {"repository": repository, "path": path, "requestId": request_id}
