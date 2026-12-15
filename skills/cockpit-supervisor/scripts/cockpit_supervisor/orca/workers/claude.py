import argparse
from functools import partial
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from uuid import uuid4

from ..._registry import ProjectError
from ..worker_core.orchestration import (attach, open_terminal, orca_session, preflight, previous_terminal, require,
                                         session_places, terminal_command, terminal_inventory, wait_for_terminal)
from ..worker_core.sessions import events, session_lock, session_uuid, transcript_mark, wait_for_task as verify_task


def validate_options(options):
    model = options.get("model") if isinstance(options, dict) else None
    if not isinstance(model, str) or not re.fullmatch(r"claude-[a-z][a-z0-9-]*-[0-9][a-z0-9-]*", model) or options.keys() != {"model"}:
        raise ProjectError("Set only worker.claude-cli.model to an exact Claude model ID, not an alias.")
    return options


def validate_recorded_profile(profile):
    if profile.keys() != {"cli", "options", "session"}:
        raise ProjectError("The original Worker Launch Profile does not identify a supported CLI.")
    validate_options(profile["options"])
    session = profile["session"]
    if (not isinstance(session, dict) or session.keys() != {"id", "claim", "configDir"}
            or not isinstance(session["claim"], str) or not re.fullmatch(r"[0-9a-f]{32}", session["claim"])
            or not isinstance(session["configDir"], str) or not Path(session["configDir"]).is_absolute()):
        raise ProjectError("The saved Claude profile does not bind an exact managed terminal session.")
    session_uuid(session["id"])


def new_claim():
    return uuid4().hex


def config_dir():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").resolve()


def owner(session):
    with session_lock("claude", session, "terminal", probe=True) as (fd, file):
        return json.load(file) if fd is None else None


def active_sessions(path, config, session):
    result = subprocess.run(["claude", "agents", "--json"], cwd=path, capture_output=True, timeout=15,
                            env={**os.environ, "CLAUDE_CONFIG_DIR": str(config)})
    if result.returncode:
        raise ProjectError(f"Cannot inspect active Claude sessions (exit {result.returncode}).")
    entries = json.loads(result.stdout)
    if not isinstance(entries, list):
        raise ProjectError("Claude did not return a session inventory.")
    return [entry for entry in entries if entry["sessionId"] == session and entry.get("pid")]


def verify_owner(path, session, claim, config=None):
    current = owner(session)
    if not current or current["claim"] != claim or current["cwd"] != str(path):
        raise ProjectError("The terminal does not hold the exact managed Claude session lock.")
    actual = Path(current["configDir"])
    if config is not None and actual != config:
        raise ProjectError("The managed Claude terminal uses a different config directory.")
    active = active_sessions(path, actual, session)
    if len(active) != 1 or active[0]["pid"] != current["pid"] or Path(active[0]["cwd"]).resolve() != path:
        raise ProjectError("Claude does not report one active process for the locked session in this worktree.")
    if owner(session) != current:
        raise ProjectError("The Claude session lock changed while verifying the terminal.")
    return actual


def transcript_for(config, session):
    paths = list((config / "projects").glob(f"*/{session_uuid(session)}.jsonl"))
    if not paths:
        return None
    if len(paths) != 1 or paths[0].is_symlink() or not paths[0].is_file():
        raise ProjectError("Cannot identify a unique local transcript for the Claude session.")
    return paths[0].resolve(strict=True)


def check_transcript(path, config, session, transcript):
    if transcript_for(config, session) != transcript:
        raise ProjectError("The exact Claude transcript is missing or does not match the recorded config directory and UUID.")
    if active_sessions(path, config, session):
        raise ProjectError("The exact Claude session is already running; do not start a competing process.")


def task_in_transcript(transcript, session, path, task, *, offset=0):
    for row in events(transcript, offset):
        if (row.get("type"), row.get("sessionId"), row.get("cwd"), row.get("isSidechain")) != (
                "user", session, str(path), False):
            continue
        message = row["message"]
        if message["role"] != "user":
            continue
        content = message["content"]
        if isinstance(content, list):
            content = "\n".join(block["text"] for block in content if block.get("type") == "text")
        if re.match(r"(?:Please carry out this task from my Orca coordinator by following the brief I pasted below\. *\n\n"
                    r"<pasted_content id=\"\d+\">\n)?"
                    r"You are working inside Orca, a multi-agent IDE\. You are a dispatched worker\.\n"
                    r"Your coordinator receives mail you send with no recipient\.\n"
                    r"Your task ID is: " + re.escape(task) + r"\n", content):
            return True
    return False


def wait_for_task(config, session, path, task, *, transcript=None, before=None):
    return verify_task(partial(transcript_for, config, session), partial(task_in_transcript, session=session, path=path, task=task),
                       transcript=transcript, before=before)


def launch_command(path, session, claim, model, *, config=None, transcript=None):
    command = terminal_command("claude", str(path), session, claim, model)
    if transcript is not None:
        command.extend(("--config", str(config), "--transcript", str(transcript)))
    return command


def launch_terminal():
    parser = argparse.ArgumentParser(description="Hold a local Claude session lock for the lifetime of an Orca terminal process.")
    parser.add_argument("worktree", type=Path)
    parser.add_argument("session")
    parser.add_argument("claim")
    parser.add_argument("model")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--transcript", type=Path)
    args = parser.parse_args()
    path, config = Path.cwd().resolve(), config_dir()
    try:
        with session_lock("claude", args.session, "terminal") as (fd, file):
            if path != args.worktree:
                raise ProjectError("Orca did not start Claude in the exact assigned worktree.")
            if args.transcript is not None:
                if args.config != config:
                    raise ProjectError("The Claude config directory changed; restore it before resuming.")
                check_transcript(path, config, args.session, args.transcript)
                selector = ("--resume", str(args.transcript))
            else:
                if transcript_for(config, args.session) is not None or active_sessions(path, config, args.session):
                    raise ProjectError("The fresh Claude UUID is already in use.")
                selector = ("--session-id", args.session)
            file.seek(0)
            json.dump({"cwd": str(path), "configDir": str(config), "claim": args.claim, "pid": os.getpid()}, file)
            file.truncate()
            file.flush()
            os.set_inheritable(fd, True)
            os.execvp("claude", ["claude", *selector, "--permission-mode", "manual", "--model", args.model])
    except (OSError, ProjectError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as error:
        sys.exit(f"Claude Worker: {error}")


def start(args, report, path, identifier, task, profile):
    report["launchProfile"] = profile
    session, claim = str(uuid4()), new_claim()
    report["claudeSessionId"] = session
    with session_lock("claude", session):
        command = launch_command(path, session, claim, profile["options"]["model"])
        terminal = open_terminal(args, report, identifier, command)
        wait_for_terminal(terminal, identifier, report)
        report["stage"] = "session_identity"
        config = verify_owner(path, session, claim)
        profile["session"] = {"id": session, "claim": claim, "configDir": str(config)}
        task_id = attach(args, report, terminal, identifier, task, profile)
        report["stage"] = "transcript_verification"
        report["transcript"] = wait_for_task(config, session, path, task_id)
    report.update(status="started", stage="verified", session="fresh")


def resume(args, report, profile, transcript):
    saved = profile["session"]
    session, claim, config = saved["id"], saved["claim"], Path(saved["configDir"])
    require(not (args.omp_session or args.copilot_session)
            and (args.claude_session is None or session_uuid(args.claude_session) == session),
            "The supplied session ID does not match the recorded Claude Worker.")
    report.update(claudeSessionId=session, transcript=str(transcript))
    with session_lock("claude", session):
        # Inspect the assignment only after taking the operation lock.
        path, identifier, record, task = preflight(args)
        require(transcript_for(config, session) == transcript
                and task_in_transcript(transcript, session, path, args.previous_task),
                "The transcript does not prove the exact Claude session, worktree and previous incoming Task.")
        old_terminal = previous_terminal(args, record, identifier)
        terminals = terminal_inventory(identifier)
        prior_orca = args.orca_session.removeprefix("orca_session_id:") if args.orca_session else None
        report["previousTerminal"] = old_terminal
        if old_terminal in terminals:
            if prior_orca:
                require(orca_session(identifier, old_terminal) == prior_orca,
                        "The original terminal reports a different Orca session.")
            verify_owner(path, session, claim, config)
            handle = old_terminal
            report.update(terminal=handle, session="live")
        else:
            require(not (prior_orca and session_places(prior_orca)),
                    "The original Orca session is still open; do not launch another terminal.")
            require(owner(session) is None, "The exact Claude session still has a managed terminal lock.")
            check_transcript(path, config, session, transcript)
            claim = new_claim()
            command = launch_command(path, session, claim, profile["options"]["model"], config=config,
                                     transcript=transcript)
            handle = open_terminal(args, report, identifier, command)
            report["session"] = "reopened"
        wait_for_terminal(handle, identifier, report)
        report["stage"] = "session_identity"
        verify_owner(path, session, claim, config)
        before = transcript_mark(transcript)
        profile["session"]["claim"] = claim
        task_id = attach(args, report, handle, identifier, task, profile)
        report["stage"] = "transcript_verification"
        wait_for_task(config, session, path, task_id, transcript=transcript, before=before)
        report["orcaSessionId"] = orca_session(identifier, handle)
        report.update(status="resumed", stage="verified")
