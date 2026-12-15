#!/usr/bin/env python3
import argparse
from datetime import date
import json
import os
from pathlib import Path
import re
import subprocess
import sys


sys.dont_write_bytecode = True
from .._memory import CLOSED, metadata, reject_symlink, rename_exclusive, require_orca_record
from .._registry import MEMORY, ProjectError
from ._orca import SETTLED_DISPATCHES, OrcaError, orca


SETTLED_TASKS = {"completed", "failed", "cancelled", "canceled"}
INBOX_LIMIT = 100




def check_run(run_id, blockers):
    result = orca("orchestration", "task-list", "--run", run_id)
    if result["runId"] != run_id or result.get("truncated"):
        raise ProjectError("Orca did not return the complete task inventory for the exact Run.")
    for task in result["tasks"]:
        if task["status"] not in SETTLED_TASKS:
            blockers.append({"code": "task_not_settled", "task": task["id"], "state": task["status"]})

    page = ("orchestration", "worker-list", "--run", run_id, "--limit", "100")
    result = orca(*page)
    seen = set()
    while True:
        if result["scope"]["run"] != run_id or result.get("truncated"):
            raise ProjectError("Orca did not return the complete worker inventory for the exact Run.")
        for worker in result["workers"]:
            if worker["state"] not in SETTLED_DISPATCHES:
                blockers.append({"code": "dispatch_not_settled", "dispatch": worker["dispatchId"], "state": worker["state"]})
        cursor = result.get("nextCursor")
        if not cursor:
            break
        if cursor in seen:
            raise ProjectError("Orca repeated a worker inventory cursor.")
        seen.add(cursor)
        result = orca(*page, "--cursor", cursor)

    result = orca("orchestration", "inbox", "--run", run_id, "--limit", str(INBOX_LIMIT), "--full")
    messages = result["messages"]
    if (result.get("truncated") or result["count"] != len(messages) or len(messages) >= INBOX_LIMIT
            or any(message["run_id"] != run_id for message in messages)):
        raise ProjectError("Orca did not return a verifiably complete mailbox for the exact Run.")
    replies = {
        (message["thread_id"], message["from_handle"], message["to_handle"])
        for message in messages if message["type"] == "status" and message.get("thread_id")
    }
    for message in messages:
        if message["type"] in {"question", "decision_gate"}:
            if (message["id"], message["to_handle"], message["from_handle"]) not in replies:
                blockers.append({"code": "unanswered_question", "message": message["id"]})


def inspect_worktree(record, source):
    reject_symlink(record)
    fields = metadata(record)
    identifier = fields.get("Orca worktree ID", "").removeprefix("id:")
    item = {"record": str(record.relative_to(source)), "repository": fields.get("Repository ID"), "status": "unverified"}
    repo_id, separator, path = identifier.partition("::")
    if not repo_id or not separator or not Path(path).is_absolute():
        item["detail"] = "No exact Orca worktree ID is recorded."
        return item
    item.update(id=identifier, path=path)
    try:
        worktree = orca("worktree", "show", "--worktree", f"id:{identifier}")["worktree"]
    except OrcaError as error:
        if error.code == "selector_not_found" and not os.path.lexists(path):
            item["status"] = "absent"
        else:
            item["detail"] = str(error)
        return item
    if worktree["id"] == identifier and worktree["path"] == path and worktree["hostId"] == "local" and Path(path).is_dir():
        item.update(status="present", displayName=worktree["displayName"])
    else:
        item["detail"] = "The exact local Orca worktree and checkout could not both be verified."
    return item


def archive(request_id, apply, report):
    source = MEMORY / "active" / request_id
    archive_root = MEMORY / "archive"
    destination = archive_root / date.today().strftime("%Y-%m") / request_id
    report["destination"] = str(destination)
    for path in (MEMORY.parent, MEMORY, source.parent, source, source / "request.md", archive_root, destination.parent):
        reject_symlink(path)
    fields = metadata(source / "request.md")
    if fields.get("Request ID") != request_id:
        raise ProjectError("The Request ID in request.md does not match the selected directory.")
    require_orca_record(fields)

    blockers = report["blockers"]
    if os.path.lexists(destination):
        blockers.append({"code": "archive_exists"})
    if fields.get("Status") not in CLOSED:
        blockers.append({"code": "request_not_closed", "state": fields.get("Status")})
    if blockers:
        return "blocked", 1
    run_id = fields.get("Run")
    if run_id != "not created":
        if not run_id or not re.fullmatch(r"run_[A-Za-z0-9_-]+", run_id):
            raise ProjectError("Record an exact Run ID or the 'not created' marker before archiving.")
        check_run(run_id, blockers)
        if blockers:
            return "blocked", 1

    records = source / "worktrees"
    reject_symlink(records)
    if records.exists() and not records.is_dir():
        raise ProjectError(f"Expected a worktree records directory: {records}.")
    report["worktrees"] = [inspect_worktree(record, source) for record in sorted(records.glob("*.md"))]
    if not apply:
        return "ready", 0
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        rename_exclusive(source, destination)
    except FileExistsError:
        blockers.append({"code": "archive_exists"})
        return "blocked", 1
    return "archived", 0


def main():
    parser = argparse.ArgumentParser(description="Preview or archive one closed coordination request without changing Orca state.")
    parser.add_argument("request_id", help="Exact active Request ID, not a path or a title")
    parser.add_argument("--apply", action="store_true", help="Move the request after verifying the recorded outcome and resolving any open prose notes")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-z0-9][a-z0-9-]*", args.request_id):
        parser.error("pass the exact dated Request ID (YYYY-MM-DD-slug-suffix)")

    report = {"request": args.request_id, "destination": None, "worktrees": [], "blockers": []}
    try:
        status, code = archive(args.request_id, args.apply, report)
    except (OSError, ProjectError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError, AttributeError) as error:
        report["blockers"].append({"code": "archive_unverified", "detail": str(error)})
        status, code = "unavailable", 2
    report["status"] = status
    print(json.dumps(report, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
