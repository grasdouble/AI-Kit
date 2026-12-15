import json
import os
import re
import tempfile

from ..._registry import MEMORY, ProjectError, worker_config

from . import PROVIDERS, provider


def configured_profile():
    worker = worker_config()
    if not isinstance(worker, dict) or not isinstance(worker.get("cli"), str):
        raise ProjectError("Set worker.cli and its options in projects.local.json before starting a new Worker Session.")
    cli = worker["cli"]
    if cli not in PROVIDERS:
        raise ProjectError(f"Unknown Worker CLI: {cli!r}.")
    if worker.keys() - PROVIDERS.keys() - {"cli"}:
        raise ProjectError("Unknown option in worker; options belong in the CLI-specific block.")
    if cli not in worker:
        raise ProjectError(f"The selected Worker CLI requires a worker.{cli} block in projects.local.json.")
    return {"cli": cli, "options": provider(cli).validate_options(worker[cli])}


def profile_dir(request):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-z0-9][a-z0-9-]*", request):
        raise ProjectError("Pass the exact Request ID for the Worker Launch Profile.")
    path = MEMORY / "active" / request / "worker-profiles"
    for folder in (path, path.parent, path.parent.parent, MEMORY, MEMORY.parent):
        if folder.is_symlink():
            raise ProjectError(f"Refusing a symbolic link in the Worker profile directory: {folder}.")
    return path


def dispatch_path(request, dispatch):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", dispatch):
        raise ProjectError("An exact Dispatch ID is required for the Worker Launch Profile.")
    return profile_dir(request) / f"dispatch-{dispatch}.json"


def write_once(path, data):
    path.parent.mkdir(exist_ok=True)
    if path.is_symlink():
        raise ProjectError(f"Refusing a symbolic link in the Worker profile directory: {path}.")
    temporary = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    staging = temporary.name
    try:
        with temporary:
            json.dump(data, temporary, sort_keys=True)
            temporary.write("\n")
        try:
            os.link(staging, path)
        except FileExistsError:
            if path.is_symlink() or not path.is_file() or json.loads(path.read_text(encoding="utf-8")) != data:
                raise ProjectError(f"Will not replace the existing Worker profile file: {path}.")
    finally:
        os.unlink(staging)
    return path


def save_profile(request, run, worktree, task, dispatch, profile):
    path = dispatch_path(request, dispatch)
    write_once(path, {"runId": run, "worktreeId": worktree, "taskId": task, "profile": profile})
    return str(path)


def recorded_profile(request, run, worktree, task, dispatch):
    path = dispatch_path(request, dispatch)
    if path.is_symlink() or not path.is_file():
        raise ProjectError("The original Dispatch has no saved Worker Launch Profile. Request a new session explicitly.")
    record = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(record, dict) or (record.get("runId"), record.get("worktreeId"), record.get("taskId")) != (run, worktree, task):
        raise ProjectError("The saved Worker Launch Profile does not match the original Run, worktree and Task.")
    profile = record.get("profile")
    cli = profile.get("cli") if isinstance(profile, dict) else None
    if not isinstance(cli, str) or cli not in PROVIDERS:
        raise ProjectError("The original Worker Launch Profile does not identify a supported CLI.")
    provider(cli).validate_recorded_profile(profile)
    return profile
