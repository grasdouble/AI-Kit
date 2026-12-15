#!/usr/bin/env python3
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys


sys.dont_write_bytecode = True
from ..._registry import ProjectError
from .._orca import OrcaError, orca, orca_receipt
from .preflight import exact_selector, git, preflight


CHECK_ERRORS = (OSError, ProjectError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError, AttributeError)


def absent_on_disk(path):
    try:
        Path(path).lstat()
    except FileNotFoundError:
        return True
    return False


def verify(snapshot, report):
    target = snapshot["target"]
    branch = snapshot["branch"]
    result = {"absentFromOrca": None, "absentFromDisk": None, "branchTip": None, "branchUnchanged": None}
    report["verification"] = result
    issues = report["issues"]
    paths = {target["path"], target["checkoutPath"]}
    try:
        listing = orca("worktree", "list", "--repo", f"id:{target['repoId']}", "--limit", "1000")
        rows = listing["worktrees"]
        if (listing["truncated"] is not False or listing["totalCount"] != len(rows)
                or "local" not in listing["hostScope"]["hostIds"]
                or any(row["repoId"] != target["repoId"] for row in rows)):
            raise ProjectError("Orca did not return a complete local inventory for the exact repository.")
        result["absentFromOrca"] = not any(
            row["hostId"] == "local" and (row["id"] == target["id"] or row["path"] in paths)
            for row in rows
        )
    except CHECK_ERRORS as error:
        issues.append({"code": "orca_absence_unverified", "detail": str(error)})
    try:
        result["absentFromDisk"] = all(absent_on_disk(path) for path in paths)
    except OSError as error:
        issues.append({"code": "disk_absence_unverified", "detail": str(error)})
    try:
        main = target["mainCheckout"]
        if git(main, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip("\n") != target["gitCommonDir"]:
            raise ProjectError("The main checkout no longer resolves to the approved Git directory.")
        result["branchTip"] = git(main, "show-ref", "--verify", "--hash", branch["ref"]).rstrip("\n")
        result["branchUnchanged"] = result["branchTip"] == branch["tip"]
    except CHECK_ERRORS as error:
        issues.append({"code": "branch_unverified", "detail": str(error)})
    return all(result[key] is True for key in ("absentFromOrca", "absentFromDisk", "branchUnchanged"))


def remove(repo, selector, approval, run_hooks):
    snapshot = preflight(repo, selector, run_hooks)
    report = {"status": snapshot["status"], "preflight": snapshot, "receipt": None,
              "commandAcknowledged": False, "verification": None, "issues": []}
    if report["status"] in {"blocked", "unavailable"}:
        return report, 1 if report["status"] == "blocked" else 2
    if snapshot["approval"] != approval:
        report["status"] = "approval_changed"
        return report, 1

    args = ["worktree", "rm", "--worktree", f"id:{snapshot['target']['id']}"]
    if run_hooks:
        args.append("--run-hooks")
    try:
        receipt = orca_receipt(*args, timeout=120)
        report["receipt"] = receipt.get("id")
        if receipt["result"]["removed"] is not True:
            raise ProjectError("Orca did not acknowledge removal.")
        report["commandAcknowledged"] = True
    except CHECK_ERRORS as error:
        if isinstance(error, OrcaError):
            report["receipt"] = error.receipt_id
        report["issues"].append({"code": "removal_not_acknowledged", "orcaCode": getattr(error, "code", None), "detail": str(error)})

    verified = verify(snapshot, report)
    if report["commandAcknowledged"] and verified:
        report["status"] = "removed"
        return report, 0
    report["status"] = "unverified"
    return report, 2


def main():
    parser = argparse.ArgumentParser(description="Remove one exact local Orca worktree after an approved preflight, keeping its branch.")
    parser.add_argument("--repo", required=True, help="Exact managed repository ID (ROOT/REPOSITORY)")
    parser.add_argument("--worktree", required=True, help="Exact Orca id: or identity: selector used for preflight")
    parser.add_argument("--approval", required=True, help="Fingerprint from the preflight approved by the user")
    parser.add_argument("--run-hooks", action="store_true", help="Run repository archive hooks only when explicitly authorized in the preflight")
    args = parser.parse_args()
    if not exact_selector(args.worktree):
        parser.error("--worktree must be an exact id: or identity: selector")
    if not re.fullmatch(r"[0-9a-f]{64}", args.approval):
        parser.error("--approval must be the exact fingerprint from the approved preflight")
    report, code = remove(args.repo, args.worktree, args.approval, args.run_hooks)
    print(json.dumps(report, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
