import hashlib
import os
from pathlib import Path

from ._registry import ProjectError
from ._reservations import git_output


def check_git(path, report):
    branch = os.fsdecode(git_output(path, "symbolic-ref", "--quiet", "HEAD")).rstrip("\n")
    tip = git_output(path, "rev-parse", "--verify", "HEAD").decode("ascii").rstrip("\n")
    if not branch.startswith("refs/heads/"):
        raise ProjectError("Worktree must have a named local branch.")
    commits = git_output(path, "rev-list", tip, "--not", "--remotes")
    count = commits.count(b"\n")
    report["branch"] = {"ref": branch, "tip": tip, "commitsWithoutRemoteTrackingRef": count,
                        "unconfirmedCommitDigest": hashlib.sha256(commits).hexdigest()}
    if count:
        report["confirmations"].append({"code": "commits_without_remote_tracking_ref", "count": count})

    entries = iter(os.fsdecode(git_output(path, "status", "--porcelain", "-z", "--untracked-files=all",
                                         "--ignore-submodules=none", "--ignored=matching")).split("\0"))
    changes = []
    ignored = []
    for entry in entries:
        if not entry:
            break
        if entry.startswith("!! "):
            ignored.append(entry[3:])
            continue
        item = {"status": entry[:2], "path": entry[3:]}
        if "R" in item["status"] or "C" in item["status"]:
            item["originalPath"] = next(entries)
        changes.append(item)
    if changes:
        report["blockers"].append({"code": "dirty_checkout", "entries": changes})
    report["ignoredPaths"] = sorted(ignored)


def worktree_paths(checkout):
    rows = git_output(checkout, "worktree", "list", "--porcelain", "-z").split(b"\0")
    return sorted({str(Path(os.fsdecode(row[9:])).resolve()) for row in rows if row.startswith(b"worktree ")})


