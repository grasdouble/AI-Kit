#!/usr/bin/env python3
import json
from pathlib import Path
import subprocess
import sys


sys.dont_write_bytecode = True
from ..._registry import ProjectError, git_checkout, load_config, repo_parts
from ..._request_records import read_record, request_path
from ..._reservations import git_common_dir, git_output, linked_worktree, reservation_owner, reservations_for
from .._orca import OrcaError, orca


LIMIT = 1000
ACTIVE_STATES = {"working", "waiting", "needs-input"}
KNOWN_AGENT_STATES = ACTIVE_STATES | {"idle", "done"}


def canonical_path(value):
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise ProjectError("Orca returned a non-absolute repository path.")
    return Path(value).resolve(strict=True)


def registered_local_repo(checkout):
    result = orca("repo", "list")
    rows = result["repos"]
    if not isinstance(rows, list):
        raise ProjectError("Orca returned an invalid repository inventory.")

    expected = checkout.resolve(strict=True)
    matches = []
    for row in rows:
        if not isinstance(row, dict):
            raise ProjectError("Orca returned an invalid repository row.")
        if row.get("kind") != "git" or not isinstance(row.get("path"), str):
            continue
        try:
            path = Path(row["path"]).resolve(strict=True)
        except OSError:
            continue
        if path == expected:
            matches.append(row)

    if not matches:
        raise LookupError("The managed Git checkout is not registered in local Orca; it was not registered by this command.")
    if len(matches) != 1:
        raise ProjectError("Several local Orca Git registrations match this exact managed checkout.")

    listed = matches[0]
    if listed.get("sshConnectionId") not in (None, ""):
        raise ProjectError("The exact Git registration is remote, not a local repository.")
    repo_id = listed.get("id")
    if not isinstance(repo_id, str) or not repo_id:
        raise ProjectError("Orca returned a repository registration without an exact ID.")

    detail = orca("repo", "show", "--repo", f"id:{repo_id}")["repo"]
    if (detail.get("id") != repo_id or detail.get("kind") != "git"
            or detail.get("sshConnectionId") not in (None, "")
            or canonical_path(detail.get("path")) != expected):
        raise ProjectError("Orca's exact repository registration does not match the managed local checkout.")
    return repo_id


def validate_inventory(result, repo_id):
    rows = result["worktrees"]
    host_scope = result["hostScope"]
    host_ids = host_scope["hostIds"]
    omitted = host_scope["omittedHostIds"]
    if not isinstance(rows, list) or not isinstance(host_ids, list) or not isinstance(omitted, list):
        raise ProjectError("Orca returned an invalid worktree inventory.")
    if any(not isinstance(row, dict) for row in rows):
        raise ProjectError("Orca returned an invalid worktree row.")
    if any(row.get("repoId") != repo_id for row in rows):
        raise ProjectError("Orca returned a worktree outside the exact registered repository.")
    complete = (
        result.get("truncated") is False
        and isinstance(result.get("totalCount"), int)
        and not isinstance(result.get("totalCount"), bool)
        and result["totalCount"] == len(rows)
        and "local" in host_ids
        and not omitted
    )
    return rows, {
        "complete": complete,
        "totalCount": result.get("totalCount"),
        "returned": len(rows),
        "truncated": result.get("truncated"),
        "hostIds": host_ids,
        "omittedHostIds": omitted,
    }


def branch_name(row):
    git = row.get("git")
    branch = row.get("branch") or (git.get("branch") if isinstance(git, dict) else None)
    if isinstance(branch, str) and branch.startswith("refs/heads/"):
        return branch[len("refs/heads/"):]
    return branch


def verify_linked_worktree(row, checkout, common_dir):
    path_value = row.get("path")
    git = row.get("git")
    if not isinstance(path_value, str) or not Path(path_value).is_absolute():
        raise ProjectError("Orca worktree path is not absolute.")
    if not isinstance(git, dict):
        raise ProjectError("Orca did not identify this as a Git worktree.")
    if git.get("isBare") is not False or git.get("isMainWorktree") is not False:
        raise ProjectError("Orca did not verify a linked non-main Git worktree.")
    if git.get("path") != path_value:
        raise ProjectError("Orca's Git path does not match its worktree path.")

    return linked_worktree(checkout, common_dir, Path(path_value))


def dirty_state(path):
    status = git_output(
        path,
        "status",
        "--porcelain",
        "-z",
        "--untracked-files=all",
        "--ignore-submodules=none",
    )
    entries = status.split(b"\0")
    count = 0
    index = 0
    while index < len(entries) and entries[index]:
        entry = entries[index]
        count += 1
        index += 2 if entry[:2].find(b"R") >= 0 or entry[:2].find(b"C") >= 0 else 1
    return {"localDirty": count > 0, "localChangeCount": count}


def validate_activity_inventory(result):
    rows = result["worktrees"]
    host_scope = result["hostScope"]
    host_ids = host_scope["hostIds"]
    omitted = host_scope["omittedHostIds"]
    if (not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows)
            or not isinstance(host_ids, list) or not isinstance(omitted, list)):
        raise ProjectError("Orca returned an invalid Worker activity inventory.")
    complete = (
        result.get("truncated") is False
        and isinstance(result.get("totalCount"), int)
        and not isinstance(result.get("totalCount"), bool)
        and result["totalCount"] == len(rows)
        and "local" in host_ids
        and not omitted
    )
    return rows, complete


def active_workers(worktree_id, inventory, complete):
    if not complete:
        return None, "unverified"
    rows = [
        row for row in inventory
        if row.get("worktreeId") == worktree_id and row.get("hostId") == "local"
    ]
    if len(rows) != 1 or not isinstance(rows[0].get("agents"), list):
        return None, "unverified"

    workers = []
    partial = False
    for agent in rows[0]["agents"]:
        if not isinstance(agent, dict):
            partial = True
            workers.append({"state": None, "activity": "unverified"})
            continue
        state = agent.get("state")
        waiting = agent.get("agentWait") is not None
        if waiting or state in ACTIVE_STATES:
            activity = "active"
        elif state in KNOWN_AGENT_STATES:
            continue
        else:
            activity = "unverified"
            partial = True
        workers.append({
            "name": agent.get("conversationName") or agent.get("displayName") or agent.get("agentType"),
            "address": agent.get("address"),
            "sessionId": agent.get("orcaSessionId"),
            "state": state,
            "activity": activity,
        })
    return workers, "partial" if partial else "verified"


def describe_worktree(row, repo_id, request_id, checkout, common_dir, reservations, reservations_repo,
                      activity_rows, activity_complete):
    identifier = row.get("id")
    reasons = []
    if row.get("hostId") != "local":
        reasons.append("not_local")
    if row.get("isMainWorktree") is not False:
        reasons.append("main_worktree" if row.get("isMainWorktree") is True else "main_worktree_unverified")
    if row.get("isArchived") is not False:
        reasons.append("archived" if row.get("isArchived") is True else "archive_state_unverified")
    if row.get("isBare") is not False:
        reasons.append("bare_repository" if row.get("isBare") is True else "bare_state_unverified")

    git = row.get("git")
    if not isinstance(git, dict):
        reasons.append("not_linked_git_worktree")
    elif git.get("isBare") is not False or git.get("isMainWorktree") is not False:
        if git.get("isBare") is True:
            reasons.append("bare_repository")
        elif git.get("isMainWorktree") is True:
            reasons.append("main_worktree")
        else:
            reasons.append("git_link_state_unverified")

    path_value = row.get("path")
    linked_path = None
    link_error = None
    if row.get("hostId") == "local" and row.get("isMainWorktree") is False and row.get("isArchived") is False:
        try:
            linked_path = verify_linked_worktree(row, checkout, common_dir)
        except (OSError, ProjectError, subprocess.TimeoutExpired) as error:
            reasons.append("linked_checkout_unverified")
            link_error = str(error)

    if not (isinstance(identifier, str) and isinstance(path_value, str)
            and identifier == f"{repo_id}::{path_value}"):
        reasons.append("worktree_identity_unverified")
        assignment = {"state": "unknown", "ownerRequestId": None}
    elif linked_path is None:
        assignment = {"state": "unknown", "ownerRequestId": None}
    else:
        owner = reservations.get(str(linked_path))
        if owner is not None:
            try:
                owner = reservation_owner(reservations_repo, checkout, linked_path)
            except (OSError, ProjectError, subprocess.TimeoutExpired) as error:
                owner = None
                reasons.append("creation_evidence_unverified")
                link_error = str(error)
        if owner is None:
            reasons.append("unassigned_worktree")
            state = "unassigned"
        elif owner != request_id:
            reasons.append("assigned_to_other_request")
            state = "other_request"
        else:
            state = "same_request"
        assignment = {"state": state, "ownerRequestId": owner}

    item = {
        "id": identifier,
        "displayName": row.get("displayName"),
        "branch": branch_name(row),
        "path": path_value,
        "localDirty": None,
        "localChangeCount": None,
        "localStateStatus": "not_checked",
        "activeWorkers": None,
        "activeWorkersStatus": "unverified",
        "assignment": assignment,
        "reasons": sorted(set(reasons)),
    }
    if link_error:
        item["linkedCheckoutError"] = link_error

    if linked_path is not None:
        try:
            item.update(dirty_state(linked_path))
        except (OSError, ProjectError, subprocess.TimeoutExpired) as error:
            item["localStateStatus"] = "unverified"
            item["localStateError"] = str(error)
        else:
            item["localStateStatus"] = "verified"

    if isinstance(identifier, str):
        item["activeWorkers"], item["activeWorkersStatus"] = active_workers(
            identifier, activity_rows, activity_complete,
        )
    return item


def list_candidates(repo, request_id):
    read_record(request_path(request_id), request_id)
    checkout_path = load_config().get(repo)
    if checkout_path is None:
        return {"status": "unmanaged_repository", "repository": repo}, 1
    if not checkout_path.exists() or not git_checkout(checkout_path):
        return {
            "status": "missing_repository",
            "repository": {"id": repo, "path": str(checkout_path)},
        }, 2

    try:
        checkout = checkout_path.resolve(strict=True)
        repo_id = registered_local_repo(checkout)
    except LookupError as error:
        return {
            "status": "unregistered_repository",
            "repository": {"id": repo, "path": str(checkout_path)},
            "message": str(error),
        }, 2
    except (OSError, ProjectError, OrcaError, KeyError, TypeError, ValueError, subprocess.TimeoutExpired) as error:
        return {
            "status": "unavailable",
            "repository": {"id": repo, "path": str(checkout_path)},
            "message": str(error),
        }, 2

    try:
        common_dir = git_common_dir(checkout)
        reservations = reservations_for(repo)
        listing = orca("worktree", "list", "--repo", f"id:{repo_id}", "--limit", str(LIMIT))
        rows, inventory = validate_inventory(listing, repo_id)
    except (OSError, ProjectError, OrcaError, KeyError, TypeError, ValueError, subprocess.TimeoutExpired) as error:
        return {
            "status": "unavailable",
            "repository": {"id": repo, "repoId": repo_id, "path": str(checkout)},
            "message": str(error),
        }, 2

    try:
        activity_result = orca("worktree", "ps", "--limit", str(LIMIT), "--agent-wait")
        activity_rows, activity_complete = validate_activity_inventory(activity_result)
        activity_error = None
    except (OSError, ProjectError, OrcaError, KeyError, TypeError, ValueError, subprocess.TimeoutExpired) as error:
        activity_rows, activity_complete = [], False
        activity_error = str(error)

    eligible = []
    excluded = []
    for row in rows:
        item = describe_worktree(
            row, repo_id, request_id, checkout, common_dir, reservations, repo, activity_rows, activity_complete,
        )
        if not inventory["complete"]:
            item["reasons"] = sorted(set(item["reasons"] + ["worktree_inventory_incomplete"]))
        if item["reasons"]:
            excluded.append(item)
        else:
            eligible.append(item)

    key = lambda item: (str(item.get("displayName") or "").casefold(), str(item.get("path") or ""))
    eligible.sort(key=key)
    excluded.sort(key=key)
    report_complete = inventory["complete"]
    report = {
        "status": "ok" if report_complete else "incomplete",
        "repository": {"id": repo, "repoId": repo_id, "path": str(checkout)},
        "requestId": request_id,
        "inventory": inventory,
        "activityInventory": {
            "complete": activity_complete,
            "message": activity_error,
        },
        "eligible": eligible,
        "excluded": excluded,
    }
    return report, 0 if report_complete else 2


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Identify the local Orca worktree already assigned to a request and report excluded worktrees.")
    parser.add_argument("--repo", required=True, help="Exact managed repository ID (ROOT/REPOSITORY)")
    parser.add_argument("--request", required=True, help="Exact coordination request ID")
    args = parser.parse_args()
    try:
        repo_parts(args.repo)
        if not args.request or args.request != args.request.strip() or any(ord(char) < 32 for char in args.request):
            raise ProjectError("Pass an exact, non-empty request ID without surrounding whitespace or control characters.")
        report, code = list_candidates(args.repo, args.request)
    except (OSError, ProjectError, ValueError) as error:
        report, code = {"status": "error", "message": str(error)}, 2
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
