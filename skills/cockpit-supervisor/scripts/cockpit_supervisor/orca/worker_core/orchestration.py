import argparse
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys

from ..._memory import metadata
from ..._registry import MEMORY, ProjectError
from ..._reservations import active_request, git_common_dir, linked_worktree, managed_checkout, reservation_owner
from .._orca import OrcaError, SETTLED_DISPATCHES, orca, orca_receipt

from .profiles import save_profile


SETTLED_TASKS = {"completed", "failed", "cancelled", "canceled"}
WAIT_MS = 60_000
ERRORS = (OSError, ProjectError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError, AttributeError, KeyboardInterrupt)


def require(condition, message):
    if not condition:
        raise ProjectError(message)


def parser(description):
    cli = argparse.ArgumentParser(description=description)
    cli.add_argument("--request", required=True, help="Exact active Request ID with a checkpointed worktree assignment")
    cli.add_argument("--worktree", required=True, help="Exact id:<full local Orca worktree ID>")
    cli.add_argument("--run", required=True, help="Exact checkpointed and caller-bound Run ID")
    cli.add_argument("--setup-ready", action="store_true", required=True, help="Confirm the worktree setup gate has been satisfied")
    task = cli.add_mutually_exclusive_group(required=True)
    task.add_argument("--task", help="Exact ready Task in the Run")
    task.add_argument("--spec-file", type=Path, help="Local Worker brief, including placement")
    return cli


def action(args, callback):
    report = {"status": "blocked", "stage": "preflight", "runId": args.run, "worktree": args.worktree}
    try:
        callback(args, report)
        status = 0
    except ERRORS as error:
        if report["stage"] != "preflight":
            report["status"] = "unverified"
        report["detail"] = str(error) or type(error).__name__
        if isinstance(error, OrcaError):
            report.update(orcaCode=error.code, errorReceipt=error.receipt_id)
            if isinstance(error.result, dict):
                report["orcaRecovery"] = {key: error.result[key] for key in (
                    "requestId", "state", "stage", "failedStage", "taskId", "dispatchId", "effects",
                    "residualResources", "recovery", "next",
                ) if key in error.result}
        status = 1 if report["status"] == "blocked" else 2
    print(json.dumps(report, indent=2))
    return status


def worktree_activity(identifier):
    result = orca("worktree", "ps", "--limit", "1000", "--agent-wait")
    rows = [row for row in result["worktrees"] if row["worktreeId"] == identifier and row["hostId"] == "local"]
    require(result["truncated"] is False and len(rows) == 1, "Cannot verify the exact local worktree activity.")
    return rows[0]["agents"]


def terminal_inventory(identifier):
    result = orca("terminal", "list", "--worktree", f"id:{identifier}")
    terminals = result["terminals"]
    require(result["truncated"] is False and all(t["worktreeId"] == identifier for t in terminals),
            "Cannot verify the exact worktree terminal inventory.")
    return {t["handle"]: t for t in terminals}


def safe_assignment(run, identifier):
    handles = set()
    cursor = None
    seen = set()
    while True:
        page = orca("orchestration", "worker-list", "--run", run, "--limit", "100",
                    *(("--cursor", cursor) if cursor else ()))
        require(page["scope"]["run"] == run and not page.get("truncated"), "Cannot verify the exact Run's Workers.")
        for worker in page["workers"]:
            if worker.get("workspace") not in (identifier, None):
                continue
            dispatch = worker["dispatchId"]
            require(worker["state"] in SETTLED_DISPATCHES, f"Dispatch {dispatch} is not settled; use its existing mailbox.")
            handles.add(f"dispatch:{dispatch}")
            if worker.get("terminal"):
                handles.add(worker["terminal"])
        cursor = page.get("nextCursor")
        if not cursor:
            break
        require(cursor not in seen, "Orca repeated a Worker inventory cursor.")
        seen.add(cursor)

    mailbox = orca("orchestration", "inbox", "--run", run, "--limit", "100", "--full")
    messages = mailbox["messages"]
    require(not mailbox.get("truncated") and len(messages) == mailbox["count"] < 100
            and all(message["run_id"] == run for message in messages), "Cannot verify the complete Run mailbox.")
    replies = {(m["thread_id"], m["from_handle"], m["to_handle"]) for m in messages
               if m["type"] == "status" and m.get("thread_id")}
    for message in messages:
        if message["type"] in {"question", "decision_gate"} and handles.intersection((message["from_handle"], message["to_handle"])):
            require((message["id"], message["to_handle"], message["from_handle"]) in replies,
                    f"Question {message['id']} is still open; use its existing mailbox.")
    for agent in worktree_activity(identifier):
        require(agent["state"] in {"idle", "done"} and agent.get("agentWait") is None
                and (not agent.get("hasLivePty") or "agentWait" in agent),
                "A worktree agent is busy, waiting, or cannot be verified idle.")


def task_args(args):
    if args.task:
        result = orca("orchestration", "task-list", "--run", args.run, "--full")
        require(result["runId"] == args.run and not result.get("truncated"), "Cannot verify Tasks in the exact Run.")
        matches = [task for task in result["tasks"] if task["id"] == args.task]
        require(len(matches) == 1 and matches[0]["status"] == "ready", "The exact Task is not ready in this Run.")
        return "--task", args.task
    path = args.spec_file.resolve(strict=True)
    spec = path.read_text(encoding="utf-8").strip()
    require(spec and spec.splitlines()[-1].startswith("Placement: this machine (local), "),
            "The Worker brief must end with the local placement line.")
    return "--spec-file", str(path)


def preflight(args):
    fields = active_request(args.request)
    require(re.fullmatch(r"run_[A-Za-z0-9_-]+", args.run), "Pass the exact Run ID.")
    repo_id, sep, checkout = args.worktree.removeprefix("id:").partition("::")
    require(args.worktree.startswith("id:") and repo_id and sep and Path(checkout).is_absolute(), "Pass the exact id:<full local worktree ID>.")
    identifier = args.worktree[3:]
    request = MEMORY / "active" / args.request
    require(fields.get("Run") == args.run, "The active Request Record does not authorize dispatch in this Run.")
    records = [metadata(path) for path in (request / "worktrees").glob("*.md")]
    records = [record for record in records if record.get("Orca worktree ID", "").removeprefix("id:") == identifier]
    require(len(records) == 1, "Checkpoint the exact Orca worktree in the active request before dispatch.")
    record = records[0]
    managed = record.get("Repository ID")
    main = managed_checkout(managed)
    tree = orca("worktree", "show", "--worktree", args.worktree)["worktree"]
    require(tree["id"] == identifier and tree["repoId"] == repo_id and tree["hostId"] == "local" and tree["git"]
            and tree["isMainWorktree"] is False and tree["isBare"] is False and tree["isArchived"] is False,
            "Orca did not resolve the exact local linked Git worktree.")
    registration = orca("repo", "show", "--repo", f"id:{repo_id}")["repo"]
    require(registration["kind"] == "git" and not registration.get("sshConnectionId")
            and Path(registration["path"]).resolve(strict=True) == main, "Orca registry and managed checkout do not match.")
    path = linked_worktree(main, git_common_dir(main), Path(tree["path"]))
    require(path == Path(checkout).resolve(strict=True), "Disk does not contain the exact linked worktree.")
    owner = reservation_owner(managed, main, path)
    if owner != args.request:
        detail = f" It is reserved by request {owner}." if owner else " It has no reservation."
        raise ProjectError(f"This request does not own the linked worktree.{detail}")
    require(orca("orchestration", "run-current").get("runId") == args.run, "The calling supervisor is not bound to the exact Run.")
    orca("orchestration", "check", "--peek", "--run", args.run)
    safe_assignment(args.run, identifier)
    return path, identifier, record, task_args(args)


def session_places(session):
    result = orca("agent", "show", session)
    require(result["orcaSessionId"] == session and isinstance(result["places"], list),
            "Cannot verify the exact Orca session placement.")
    return result["places"]


def orca_session(identifier, terminal):
    rows = [agent for agent in worktree_activity(identifier) if agent.get("address") == terminal]
    require(len(rows) <= 1, "The terminal maps to multiple Orca agent rows.")
    return rows[0].get("orcaSessionId") if rows else None


def previous_terminal(args, record, identifier):
    require(record.get("Task ID") == args.previous_task and record.get("Dispatch ID") == args.previous_dispatch,
            "The previous Task and Dispatch do not match the Worktree Record.")
    report = orca("orchestration", "worker-show", "--dispatch", args.previous_dispatch, "--full")
    dispatch, worker = report["dispatch"], report["worker"]
    require(dispatch["id"] == args.previous_dispatch and dispatch["runId"] == args.run
            and dispatch["taskId"] == args.previous_task and worker["worktreeId"] == identifier
            and worker["state"] in SETTLED_DISPATCHES,
            "The original Dispatch is not settled in the exact Run, Task and worktree.")
    tasks = orca("orchestration", "task-list", "--run", args.run)
    rows = [task for task in tasks["tasks"] if task["id"] == args.previous_task]
    require(tasks["runId"] == args.run and not tasks.get("truncated") and len(rows) == 1
            and rows[0]["status"] in SETTLED_TASKS, "The original Task is not verifiably settled in the Run.")
    terminal = worker["agentTerminalHandle"]
    require(terminal and terminal == dispatch["assigneeHandle"], "Cannot establish the original Worker terminal.")
    return terminal


def terminal_command(provider, *args):
    launcher = Path(__file__).resolve().parents[1] / "_bootstrap_worker_terminal.py"
    return ["exec", sys.executable, str(launcher), provider, *args]


def open_terminal(args, report, identifier, command):
    report["stage"] = "terminal_create"
    receipt = orca_receipt("terminal", "create", "--worktree", args.worktree, "--command", shlex.join(command), timeout=65)
    terminal = receipt["result"]["terminal"]
    handle = terminal["handle"]
    report.update(terminal=handle, terminalReceipt=receipt.get("id"))
    print(json.dumps({"terminal": handle, "terminalReceipt": receipt.get("id")}), file=sys.stderr, flush=True)
    require(terminal["worktreeId"] == identifier and handle.startswith("term_"), "Orca returned a terminal for another workspace.")
    return handle


def wait_for_terminal(handle, identifier, report):
    report["stage"] = "terminal_readiness"
    wait = orca_receipt("terminal", "wait", "--terminal", handle, "--for", "tui-idle", "--timeout-ms", str(WAIT_MS),
                        timeout=WAIT_MS / 1000 + 10)["result"]["wait"]
    require(wait["handle"] == handle and wait["condition"] == "tui-idle" and wait["satisfied"] is True
            and wait["status"] == "running", "The exact Worker terminal did not become ready.")
    terminal = terminal_inventory(identifier).get(handle)
    require(terminal is not None and terminal["connected"] is True and not terminal["orphaned"],
            "The ready terminal cannot be verified in the exact workspace.")


def attach(args, report, handle, identifier, task, profile):
    report["stage"] = "worker_start"
    receipt = orca_receipt("orchestration", "worker-start", "--terminal", handle, "--run", args.run,
                           *task, "--timeout-ms", str(WAIT_MS), timeout=WAIT_MS / 1000 + 10)
    result = receipt["result"]
    for key in ("taskId", "dispatchId", "state", "next", "failedStage", "effects", "residualResources"):
        if key in result:
            report[key] = result[key]
    report["workerReceipt"] = receipt.get("id")
    require(result["runId"] == args.run and result["workspace"] == identifier and result["terminal"] == handle
            and result["taskId"] and result["dispatchId"] and (not args.task or result["taskId"] == args.task),
            "The Worker receipt did not confirm the exact Run, worktree, terminal and Task.")
    report["profileRecord"] = save_profile(args.request, args.run, identifier, result["taskId"], result["dispatchId"], profile)
    require(result["state"] == "ready", "Orca did not observe a ready Worker; reconcile the receipt before any further action.")
    return result["taskId"]
