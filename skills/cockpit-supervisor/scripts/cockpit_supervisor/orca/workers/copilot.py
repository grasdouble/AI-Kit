import argparse
from functools import partial
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from uuid import uuid4

from ..._registry import ProjectError
from .._orca import orca
from ..worker_core.orchestration import (attach, open_terminal, orca_session, preflight, previous_terminal, require,
                                         session_places, terminal_command, terminal_inventory, wait_for_terminal)
from ..worker_core.sessions import events, session_lock, session_uuid, transcript_mark, verified_offset, wait_for_task as verify_task

MINIMUM_VERSION = (1, 0, 117)
TASK_HEADER = ("You are working inside Orca, a multi-agent IDE. You are a dispatched worker.\n"
               "Your coordinator receives mail you send with no recipient.\n"
               "Your task ID is: ")
PASTE_PREFIX = "Please carry out this task from my Orca coordinator by following the brief I pasted below. "


def validate_options(options):
    model = options.get("model") if isinstance(options, dict) else None
    if (not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]*", model)
            or model.lower() in {"auto", "default"} or options.keys() != {"model"}):
        raise ProjectError("Set only worker.copilot-cli.model to an explicit Copilot model ID.")
    return options


def validate_recorded_profile(profile):
    if profile.keys() != {"cli", "options", "session"}:
        raise ProjectError("The original Worker Launch Profile does not identify a supported CLI.")
    validate_options(profile["options"])
    session = profile["session"]
    if (not isinstance(session, dict) or session.keys() != {"id", "configDir", "pid", "started"}
            or not isinstance(session["configDir"], str) or not Path(session["configDir"]).is_absolute()
            or type(session["pid"]) is not int or session["pid"] <= 0
            or not isinstance(session["started"], str) or not session["started"]):
        raise ProjectError("The saved Copilot profile does not bind an exact terminal process.")
    session_uuid(session["id"])


def config_dir():
    return Path(os.environ.get("COPILOT_HOME") or Path.home() / ".copilot").resolve()


def session_dir(config, session):
    return config / "session-state" / session_uuid(session)


def transcript_for(config, session):
    directory = session_dir(config, session)
    log = directory / "events.jsonl"
    if directory.parent.is_symlink() or directory.is_symlink() or log.is_symlink():
        raise ProjectError("Refusing a symbolic link in the exact Copilot session path.")
    return log if log.is_file() else None


def task_in_transcript(transcript, task, *, offset=0):
    expected = TASK_HEADER + task + "\n"
    return any(row.get("type") == "user.message" and row["data"].get("hasSubmittedTask") is True
               and row["data"]["content"].removeprefix(PASTE_PREFIX).startswith(expected)
               for row in events(transcript, offset))


def wait_for_task(config, session, task, *, transcript, before):
    return verify_task(partial(transcript_for, config, session), partial(task_in_transcript, task=task),
                       transcript=transcript, before=before)


def session_started(transcript, session, path):
    return any(row.get("type") == "session.start" and row["data"].get("sessionId") == session
               and row["data"]["context"].get("cwd") == str(path) for row in events(transcript))


def require_transcript(config, session, path, transcript):
    if transcript_for(config, session) != transcript or not session_started(transcript, session, path):
        raise ProjectError("The exact Copilot journal does not prove the recorded UUID and worktree.")


def verify_context(transcript, path, model, *, before=None, event_type=None):
    context = None
    for row in events(transcript, verified_offset(transcript, before)):
        if row.get("type") in {"session.start", "session.resume"}:
            context = row
        elif row.get("type") == "session.model_change":
            context = None
    if (context is None or (event_type is not None and context["type"] != event_type)
            or context["data"].get("alreadyInUse") is not False
            or context["data"]["context"].get("cwd") != str(path)
            or context["data"].get("selectedModel") != model):
        raise ProjectError("Copilot did not prove the exact workspace and recorded model in its journal.")


def process_start(pid):
    result = subprocess.run(["ps", "-p", str(pid), "-o", "lstart="], capture_output=True, text=True, timeout=5,
                            env={**os.environ, "LC_ALL": "C"})
    return result.stdout.strip() if result.returncode == 0 else None


def verify_owner(saved):
    pid = saved["pid"]
    if process_start(pid) != saved["started"]:
        raise ProjectError("The saved Copilot process is no longer the original terminal process.")
    directory = session_dir(Path(saved["configDir"]), saved["id"])
    guard = directory / f"inuse.{pid}.lock"
    hold = f"inuse.{pid}.hold"
    result = subprocess.run(["lsof", "-n", "-a", "-p", str(pid), "-Fn"], capture_output=True, text=True, timeout=5)
    paths = (Path(line[1:]) for line in result.stdout.splitlines() if line.startswith("n") and line.endswith("/" + hold))
    held = {path for path in paths if path.parent.parent == directory.parent}
    if (result.returncode != 0 or held != {directory / hold}
            or not guard.is_file() or guard.read_text(encoding="utf-8").strip() != str(pid)):
        raise ProjectError("The terminal process does not own exactly one Copilot journal, or it is not the expected one.")


def verify_manual(handle):
    deadline = time.monotonic() + 10
    while True:
        terminal = orca("terminal", "read", "--terminal", handle, "--screen")["terminal"]
        if terminal["handle"] != handle or terminal["status"] != "running":
            break
        footer = terminal["tail"][-5:]
        if any("· Manual Approval ·" in row for row in footer):
            return
        if not any("Loading:" in row for row in footer) or time.monotonic() >= deadline:
            break
        time.sleep(0.25)
    raise ProjectError("Copilot Manual Approval is not visible in the exact terminal; do not dispatch.")


def launch_command(path, config, session, model, receipt, *, transcript=None):
    command = terminal_command("copilot", str(path), str(config), session, model, str(receipt))
    if transcript is not None:
        command.extend(("--transcript", str(transcript)))
    return command


def open_verified(args, report, identifier, path, config, session, model, *, transcript=None, before=None):
    with TemporaryDirectory(prefix="orca-copilot-launch-") as temporary:
        receipt = Path(temporary) / "identity.json"
        command = launch_command(path, config, session, model, receipt, transcript=transcript)
        handle = open_terminal(args, report, identifier, command)
        wait_for_terminal(handle, identifier, report)
        report["stage"] = "session_identity"
        saved = launch_identity(receipt, config, session)
    verify_manual(handle)
    verify_owner(saved)
    if transcript is not None:
        require_transcript(config, session, path, transcript)
        verify_context(transcript, path, model, before=before, event_type="session.resume")
    return handle, saved


def launch_identity(receipt, config, session):
    saved = json.loads(receipt.read_text(encoding="utf-8"))
    return {"id": session, "configDir": str(config), "pid": saved["pid"], "started": saved["started"]}


def launch_terminal():
    parser = argparse.ArgumentParser(description="Launch one exact local Copilot Worker with a process identity receipt.")
    parser.add_argument("worktree", type=Path)
    parser.add_argument("config", type=Path)
    parser.add_argument("session")
    parser.add_argument("model")
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--transcript", type=Path)
    args = parser.parse_args()
    try:
        path = Path.cwd().resolve()
        if path != args.worktree or config_dir() != args.config:
            raise ProjectError("Orca did not start Copilot in the recorded worktree and configuration directory.")
        result = subprocess.run(["copilot", "--version", "--no-auto-update"], capture_output=True, text=True, timeout=10)
        version = re.search(r"^GitHub Copilot CLI (\d+)\.(\d+)\.(\d+)(?:\.|\s|$)", result.stdout)
        if result.returncode != 0 or not version or tuple(map(int, version.groups())) < MINIMUM_VERSION:
            raise ProjectError("Copilot CLI 1.0.117 or newer is required for verified local session resume.")
        if args.transcript is None:
            directory = session_dir(args.config, args.session)
            if directory.exists() or directory.is_symlink():
                raise ProjectError("The fresh Copilot UUID is already in use.")
            selector = f"--session-id={args.session}"
        else:
            require_transcript(args.config, args.session, path, args.transcript)
            selector = f"--resume={args.session}"
        pid = os.getpid()
        started = process_start(pid)
        if not started:
            raise ProjectError("Cannot establish the Copilot launch process identity.")
        with args.receipt.open("x", encoding="utf-8") as file:
            json.dump({"pid": pid, "started": started}, file)
        environment = {**os.environ, "COPILOT_HOME": str(args.config), "COPILOT_ALLOW_ALL": "false"}
        environment.pop("COPILOT_ASSISTED_APPROVAL", None)
        os.execvpe("copilot", ["copilot", "--no-auto-update", "--sync-session=off", selector, f"--model={args.model}"], environment)
    except (OSError, ProjectError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as error:
        sys.exit(f"Copilot Worker: {error}")


def start(args, report, path, identifier, task, profile):
    report["launchProfile"] = profile
    session, config, model = str(uuid4()), config_dir(), profile["options"]["model"]
    report["copilotSessionId"] = session
    with session_lock("copilot", session):
        terminal, profile["session"] = open_verified(args, report, identifier, path, config, session, model)
        task_id = attach(args, report, terminal, identifier, task, profile)
        report["stage"] = "transcript_verification"
        # Copilot starts writing its journal only after the first submitted prompt.
        transcript = wait_for_task(config, session, task_id, transcript=None, before=None)
        report["transcript"] = transcript
        require_transcript(config, session, path, Path(transcript))
        verify_context(Path(transcript), path, model, event_type="session.start")
    report.update(status="started", stage="verified", session="fresh")


def resume(args, report, profile, transcript):
    saved = profile["session"]
    session, config, model = saved["id"], Path(saved["configDir"]), profile["options"]["model"]
    require(not (args.omp_session or args.claude_session)
            and (args.copilot_session is None or session_uuid(args.copilot_session) == session),
            "The supplied session ID does not match the recorded Copilot Worker.")
    report.update(copilotSessionId=session, transcript=str(transcript))
    with session_lock("copilot", session):
        path, identifier, record, task = preflight(args)
        require_transcript(config, session, path, transcript)
        require(task_in_transcript(transcript, args.previous_task),
                "The journal does not prove that the previous incoming Task belongs to the exact Copilot session.")
        old_terminal = previous_terminal(args, record, identifier)
        prior_orca = args.orca_session.removeprefix("orca_session_id:") if args.orca_session else None
        report["previousTerminal"] = old_terminal
        if old_terminal in terminal_inventory(identifier):
            if prior_orca:
                require(orca_session(identifier, old_terminal) == prior_orca,
                        "The original terminal reports a different Orca session.")
            handle = old_terminal
            report.update(terminal=handle, session="live")
            wait_for_terminal(handle, identifier, report)
            report["stage"] = "session_identity"
            verify_context(transcript, path, model)
            verify_owner(saved)
            verify_manual(handle)
        else:
            require(not (prior_orca and session_places(prior_orca)),
                    "The original Orca session is still open; do not launch another terminal.")
            require(process_start(saved["pid"]) != saved["started"],
                    "The original Copilot process is still running; do not launch another terminal.")
            handle, profile["session"] = open_verified(
                args, report, identifier, path, config, session, model, transcript=transcript, before=transcript_mark(transcript))
            report["session"] = "reopened"
        before = transcript_mark(transcript)
        task_id = attach(args, report, handle, identifier, task, profile)
        report["stage"] = "transcript_verification"
        wait_for_task(config, session, task_id, transcript=transcript, before=before)
        report["orcaSessionId"] = orca_session(identifier, handle)
        report.update(status="resumed", stage="verified")
