#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


sys.dont_write_bytecode = True
from ..._memory import CLOSED, metadata
from ..._registry import MEMORY, ProjectError
from ..._reservations import creation_owner, managed_checkout, reservation_owner, reservations_for
from ..._worktree_git import check_git
from .._orca import SETTLED_DISPATCHES, orca


BRANCH_POLICY = "worktree.remove-branch-policy.v1"
HOOK_POLICY = "worktree.archive-failure-blocking.v1"
INBOX_LIMIT = 100


def run(command):
    return subprocess.run(command, capture_output=True, timeout=15)


def git(path, *args):
    result = run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", path, *args])
    if result.returncode:
        raise ProjectError(f"Git {args[0]} failed: {os.fsdecode(result.stderr).strip() or result.returncode}")
    return os.fsdecode(result.stdout)


def check_target(repo, selector, report):
    expected_path = managed_checkout(repo)

    worktree = orca("worktree", "show", "--worktree", selector)["worktree"]
    identifier = worktree["id"]
    key = (worktree.get("identity") or {}).get("key")
    if selector not in {f"id:{identifier}", f"identity:{key}" if key else ""}:
        raise ProjectError("Orca did not resolve the exact requested worktree.")
    report["target"] = {name: worktree[name] for name in ("id", "path", "displayName", "repoId")}
    report["target"]["identity"] = key
    if worktree["hostId"] != "local" or worktree["isMainWorktree"] or worktree["isBare"] or not worktree.get("git"):
        report["blockers"].append({"code": "not_local_linked_git_worktree"})
        return None

    registration = orca("repo", "show", "--repo", f"id:{worktree['repoId']}")["repo"]
    registered_path = Path(registration["path"]).resolve(strict=True)
    if registration["kind"] != "git" or registration.get("sshConnectionId") or registered_path != expected_path:
        report["blockers"].append({"code": "repository_mismatch"})
        return None

    path = Path(worktree["path"]).resolve(strict=True)
    main_common_dir = git(registered_path, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip("\n")
    checkout = git(path, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir").splitlines()
    if path == registered_path or checkout != [str(path), main_common_dir]:
        report["blockers"].append({"code": "checkout_mismatch"})
        return None
    try:
        request = creation_owner(repo, expected_path, path)
    except ProjectError as error:
        report["blockers"].append({"code": "worktree_creation_unverified", "detail": str(error)})
        return None
    if request is not None and reservation_owner(repo, expected_path, path) != request:
        report["blockers"].append({"code": "reservation_unverified", "request": request})
        return None
    info = path.stat()
    report["target"].update(checkoutPath=str(path), checkoutIdentity=[info.st_dev, info.st_ino],
                            mainCheckout=str(registered_path), gitCommonDir=main_common_dir)
    return path


def check_requests(report):
    target_id = report["target"]["id"]
    records = set()
    for layout in ("active/*/worktrees/*.md", "archive/*/*/worktrees/*.md"):
        for worktree in MEMORY.glob(layout):
            if metadata(worktree).get("Orca worktree ID", "").removeprefix("id:") == target_id:
                records.add(worktree.parent.parent / "request.md")
    owner = reservations_for(report["repository"]).get(report["target"]["checkoutPath"])
    if owner is not None:
        ownership_records = [path for path in (
            MEMORY / "active" / owner / "request.md",
            *MEMORY.glob(f"archive/*/{owner}/request.md"),
        ) if path.is_file()]
        if len(ownership_records) != 1:
            report["blockers"].append({"code": "reservation_owner_unverified", "request": owner})
        else:
            records.add(ownership_records[0])
    runs = set()
    for record in sorted(records):
        fields = metadata(record)
        status = fields.get("Status")
        request = fields.get("Request ID", record.parent.name)
        report["requests"].append({"id": request, "status": status})
        if fields.get("Backend") != "orca":
            report["blockers"].append({"code": "not_an_orca_request", "request": request})
            continue
        if status not in CLOSED:
            report["blockers"].append({"code": "request_not_closed", "request": request, "status": status})
        run_id = fields.get("Run", "")
        if run_id.startswith("run_"):
            runs.add(run_id)
        elif run_id not in {"not created", ""}:
            report["blockers"].append({"code": "request_run_unverified", "request": request})
    for run_id in sorted(runs):
        check_run(run_id, target_id, report)


def check_run(run_id, target_id, report):
    result = orca("orchestration", "worker-list", "--run", run_id, "--limit", "100")
    if result["scope"]["run"] != run_id or result.get("nextCursor") or result.get("truncated"):
        report["blockers"].append({"code": "run_worker_inventory_incomplete", "run": run_id})
    other_workers = set()
    for worker in result["workers"]:
        address = f"dispatch:{worker['dispatchId']}"
        if worker.get("workspace") not in {target_id, None}:
            other_workers.add(address)
            if worker.get("terminal"):
                other_workers.add(worker["terminal"])
        elif worker["state"] not in SETTLED_DISPATCHES:
            report["blockers"].append({"code": "dispatch_not_settled", "dispatch": worker["dispatchId"], "state": worker["state"]})
    mailbox = orca("orchestration", "inbox", "--run", run_id, "--limit", str(INBOX_LIMIT), "--full")
    inbox = mailbox["messages"]
    if (mailbox.get("truncated") or mailbox["count"] != len(inbox) or len(inbox) >= INBOX_LIMIT
            or any(message["run_id"] != run_id for message in inbox)):
        report["blockers"].append({"code": "run_mail_incomplete", "run": run_id})
    replies = {
        (message["thread_id"], message["from_handle"], message["to_handle"])
        for message in inbox
        if message["type"] == "status" and message.get("thread_id")
    }
    for message in inbox:
        if message["type"] not in {"question", "decision_gate"} or message["to_handle"] != f"run:{run_id}":
            continue
        sender = message["from_handle"]
        if sender not in other_workers and (message["id"], message["to_handle"], sender) not in replies:
            report["blockers"].append({"code": "unanswered_worker_question", "message": message["id"], "run": run_id})


def check_activity(report):
    target_id = report["target"]["id"]
    result = orca("worktree", "ps", "--limit", "1000", "--agent-wait")
    rows = [row for row in result["worktrees"] if row["worktreeId"] == target_id and row["hostId"] == "local"]
    if result["truncated"] or len(rows) != 1:
        raise ProjectError("Orca cannot establish activity for the exact local worktree.")
    row = rows[0]
    result = orca("terminal", "list", "--worktree", f"id:{target_id}")
    terminals = result["terminals"]
    if (result["truncated"] or row.get("terminalVerdict") == "unverifiable"
            or row["unverifiableTerminalCount"] or row["liveTerminalCount"] > len(terminals)):
        report["blockers"].append({"code": "terminal_inventory_unverified"})
    for terminal in terminals:
        if terminal["worktreeId"] != target_id or terminal.get("orphaned") or not terminal.get("connected"):
            report["blockers"].append({"code": "terminal_state_unverified", "terminal": terminal["handle"]})
    for agent in row["agents"]:
        state = agent["state"]
        address = agent.get("address")
        if agent.get("agentWait") is not None or state in {"working", "waiting", "needs-input"}:
            report["blockers"].append({"code": "worker_busy_or_waiting", "agent": address, "state": state})
        elif state not in {"idle", "done"} or (agent.get("hasLivePty") and "agentWait" not in agent):
            report["blockers"].append({"code": "worker_activity_unverified", "agent": address, "state": state})
        if not (address or agent.get("orcaSessionId") or agent.get("paneKey")):
            report["blockers"].append({"code": "agent_identity_unverified"})
    if terminals or row["agents"]:
        report["confirmations"].append({
            "code": "close_terminals_and_sessions",
            "terminals": [{"handle": terminal["handle"], "title": terminal["title"]}
                          for terminal in sorted(terminals, key=lambda terminal: terminal["handle"])],
            "agents": sorted((
                {"address": agent.get("address"), "sessionId": agent.get("orcaSessionId"),
                 "paneKey": agent.get("paneKey"),
                 "title": agent.get("conversationName") or agent.get("displayName") or agent.get("agentType")}
                for agent in row["agents"]
            ), key=lambda agent: json.dumps(agent, sort_keys=True)),
        })


def exact_selector(selector):
    return any(selector.startswith(prefix) and selector != prefix for prefix in ("id:", "identity:"))


def preflight(repo, selector, run_hooks=False):
    report = {"repository": repo, "target": None, "branch": None, "requests": [], "blockers": [],
              "confirmations": [], "ignoredPaths": [], "runHooks": run_hooks,
              "manualChecks": ["known_non_reproducible_ignored_data"]}
    try:
        path = check_target(repo, selector, report)
        if path is not None:
            capabilities = orca("status")["runtime"]["capabilities"]
            if BRANCH_POLICY not in capabilities:
                report["blockers"].append({"code": "branch_preservation_unavailable"})
            if run_hooks:
                if HOOK_POLICY not in capabilities:
                    report["blockers"].append({"code": "archive_hook_failure_guard_unavailable"})
                report["confirmations"].append({"code": "run_repository_archive_hooks"})
            check_git(path, report)
            check_requests(report)
            check_activity(report)
    except (OSError, ProjectError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError, AttributeError) as error:
        report["blockers"].append({"code": "preflight_unverified", "detail": str(error)})
        report["status"] = "unavailable"
        return report
    if report["blockers"]:
        report["status"] = "blocked"
    else:
        report["status"] = "confirmation_required" if report["confirmations"] else "ready"
        snapshot = json.dumps(report, sort_keys=True, separators=(",", ":"))
        report["approval"] = hashlib.sha256(snapshot.encode("utf-8")).hexdigest()
    return report


def main():
    parser = argparse.ArgumentParser(description="Inspect removal of one local Orca worktree without changing it.")
    parser.add_argument("--repo", required=True, help="Exact managed repository ID (ROOT/REPOSITORY)")
    parser.add_argument("--worktree", required=True, help="Exact Orca id: or identity: selector")
    parser.add_argument("--run-hooks", action="store_true", help="Include repository archive hooks in the plan; never run them here")
    args = parser.parse_args()
    if not exact_selector(args.worktree):
        parser.error("--worktree must be an exact id: or identity: selector")
    report = preflight(args.repo, args.worktree, args.run_hooks)
    print(json.dumps(report, indent=2))
    return {"blocked": 1, "unavailable": 2}.get(report["status"], 0)


if __name__ == "__main__":
    sys.exit(main())
