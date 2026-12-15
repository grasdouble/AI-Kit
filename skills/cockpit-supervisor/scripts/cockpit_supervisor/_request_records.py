import os
from pathlib import Path
import re
import tempfile

from ._memory import metadata, reject_symlink, require_orca_record
from ._registry import MEMORY, ProjectError


def request_path(request_id):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-z0-9][a-z0-9-]*", request_id):
        raise ProjectError("Pass the exact Request ID.")
    active = MEMORY / "active" / request_id
    if os.path.lexists(active):
        return active
    archived = list((MEMORY / "archive").glob(f"*/{request_id}"))
    if len(archived) != 1:
        raise ProjectError(f"Cannot identify one request with ID {request_id}.")
    return archived[0]


def read_record(directory, request_id):
    record = directory / "request.md"
    for path in (record, *record.parents):
        if path == MEMORY.parent.parent:
            break
        reject_symlink(path)
    fields = metadata(record)
    if fields.get("Request ID") != request_id:
        raise ProjectError("The Request ID does not match the record.")
    require_orca_record(fields)
    return fields


def inspect_record(request_id):
    directory = request_path(request_id)
    fields = read_record(directory, request_id)
    return {"status": fields["Status"], "requestId": request_id,
            "supervisor": fields.get("Supervisor session"), "record": str(directory / "request.md")}


def atomic_text(path, text):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
