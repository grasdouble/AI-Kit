from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import time

from ..._registry import ProjectError


def session_uuid(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", value):
        raise ProjectError("Pass an exact lowercase session UUID.")
    return value


@contextmanager
def session_lock(agent, session, kind="operation", *, probe=False):
    directory = Path.home() / ".orca-worker-locks"
    directory.mkdir(mode=0o700, exist_ok=True)
    # Never unlink a lock file: another process may still refer to its inode.
    fd = os.open(directory / f"{agent}-{session_uuid(session)}.{kind}", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+", encoding="utf-8") as file:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if not probe:
                raise ProjectError(f"{agent.capitalize()} session {session} already holds the {kind} lock; do not retry concurrently.") from None
            yield None, file
        else:
            yield fd, file


def transcript_mark(transcript):
    stats = transcript.stat()
    return stats.st_dev, stats.st_ino, stats.st_size


def events(transcript, offset=0):
    with transcript.open("rb") as stream:
        stream.seek(offset)
        for line in stream:
            if not line.endswith(b"\n"):
                break
            yield json.loads(line)


def verified_offset(transcript, before):
    if before is None:
        return 0
    after = transcript_mark(transcript)
    if after[:2] != before[:2] or after[2] < before[2]:
        raise ProjectError("The Worker transcript was replaced or truncated; do not retry automatically.")
    return before[2]


def wait_for_task(find_transcript, matches, *, transcript=None, before=None):
    deadline = time.monotonic() + 10
    while True:
        found = find_transcript()
        if found is not None:
            if transcript is not None and found != transcript:
                raise ProjectError("The Worker transcript path changed during dispatch.")
            if matches(found, offset=verified_offset(found, before)):
                return str(found)
        if time.monotonic() >= deadline:
            raise ProjectError("The new Task prompt is not verified in the Worker transcript; reconcile without re-dispatching.")
        time.sleep(0.25)
