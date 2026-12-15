#!/usr/bin/env python3
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


sys.dont_write_bytecode = True
from ..._registry import ProjectError, load_config, prompt, run_cli, select_repo
from ..._reservations import (active_request, managed_checkout, record_creation, require_new_worktree,
                             reservations_for, reserve_worktree)
from ..._worktree_git import worktree_paths
from .._orca import orca_command
from .list import registered_local_repo


def create_worktree(repo, path, name, request_id):
    if request_id is not None:
        active_request(request_id)
        require_new_worktree(reservations_for(repo), request_id)
    if path != managed_checkout(repo):
        raise ProjectError("The checkout no longer matches the managed registry.")
    try:
        repo_id = registered_local_repo(path)
    except LookupError:
        result = subprocess.run(orca_command("repo", "add", "--path", str(path)), stdout=subprocess.PIPE)
        if result.returncode:
            raise ProjectError(os.fsdecode(result.stdout).strip() or f"Orca repo add failed ({result.returncode}).")
        try:
            repo_id = registered_local_repo(path)
        except LookupError as error:
            raise ProjectError(f"Orca did not register a Git repository at {path}.") from error
    previous_paths = set(worktree_paths(path))
    result = subprocess.run(
        orca_command("worktree", "create", "--repo", f"id:{repo_id}", "--no-parent", "--name", name),
        stdout=subprocess.PIPE,
    )
    if result.returncode:
        sys.stdout.buffer.write(result.stdout)
        return result.returncode

    try:
        receipt = json.loads(result.stdout)
    except ValueError:
        sys.stdout.buffer.write(result.stdout)
        print("Could not read the Orca creation receipt; no creation proof or reservation was recorded. Do not retry creation.", file=sys.stderr)
        return 2
    if not isinstance(receipt, dict) or receipt.get("ok") is not True:
        sys.stdout.buffer.write(result.stdout)
        return 2
    try:
        tree = receipt["result"]["worktree"]
        if tree["id"] != f"{repo_id}::{tree['path']}" or tree["hostId"] != "local":
            raise ProjectError("The receipt does not identify a worktree in the expected local Orca repository.")
        if str(Path(tree["path"]).resolve(strict=True)) in previous_paths:
            raise ProjectError("The Orca receipt refers to a preexisting worktree; it cannot be adopted.")
        record_creation(repo, path, tree["path"], request_id)
        if request_id is not None:
            receipt["result"]["reservation"] = reserve_worktree(repo, tree["path"], request_id)
    except (OSError, ProjectError, KeyError, TypeError, ValueError, subprocess.TimeoutExpired) as error:
        receipt["ok"] = False
        receipt["error"] = {"code": "reservation_failed", "message": f"{error} Do not retry creation."}
        print(json.dumps(receipt, indent=2))
        return 2
    print(json.dumps(receipt, indent=2))
    return 0


def main():
    parser = argparse.ArgumentParser(description="Create an independent worktree in Orca.")
    parser.add_argument("repository", nargs="?")
    parser.add_argument("name", nargs="?")
    parser.add_argument("--request", help="Reserve the new worktree to this exact active request")
    args = parser.parse_args()
    repositories = load_config()
    repo = select_repo(args.repository, repositories, "No managed repositories. Use add first.")
    name = args.name
    if name is None and sys.stdin.isatty():
        name = prompt("Worktree name: ")
    if not name or not name.strip():
        raise ProjectError("Pass a non-empty worktree name.")
    if name.startswith("-"):
        raise ProjectError("A worktree name cannot start with a dash.")
    return create_worktree(repo, managed_checkout(repo), name, args.request)


if __name__ == "__main__":
    run_cli(main)
