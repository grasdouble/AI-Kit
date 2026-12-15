import hashlib
import json
from pathlib import Path
import re
import subprocess

from ..._registry import ProjectError
from ..worker_core.orchestration import (attach, open_terminal, orca_session, preflight, previous_terminal, require,
                                         session_places, terminal_inventory, wait_for_terminal)
from ..worker_core.profiles import profile_dir, write_once
from ..worker_core.sessions import events, transcript_mark


TASK_PROMPT = "You are working inside Orca, a multi-agent IDE. You are a dispatched worker.\n"
SELECTORS = {"model", "preset"}


def validate_options(options, *, recorded=False):
    if not isinstance(options, dict) or type(options.get("advisor")) is not bool:
        raise ProjectError("worker.omp.advisor must be explicitly true or false.")
    selectors = SELECTORS & options.keys()
    if len(selectors) != 1:
        raise ProjectError("Set exactly one of worker.omp.model and worker.omp.preset.")
    selector = next(iter(selectors))
    fields = {"advisor", selector}
    if recorded and selector == "preset":
        fields.add("presetFingerprint")
        fingerprint = options.get("presetFingerprint")
        if not isinstance(fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
            raise ProjectError("The saved Worker Launch Profile is missing its preset fingerprint.")
    if options.keys() != fields:
        raise ProjectError("Unknown option in worker.omp.")
    value = options[selector]
    if not isinstance(value, str) or not value.strip() or value != value.strip() or any(ord(char) < 32 for char in value):
        raise ProjectError(f"worker.omp.{selector} must be a non-empty string without surrounding whitespace or control characters.")
    if selector == "model" and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[^\s/][^\s]*", value):
        raise ProjectError("worker.omp.model must be an exact provider/model selector.")
    return options


def validate_recorded_profile(profile):
    if profile.keys() != {"cli", "options"}:
        raise ProjectError("The original Worker Launch Profile does not identify a supported CLI.")
    validate_options(profile["options"], recorded=True)


def advisor_overlay(request, enabled):
    name = "advisor-enabled.json" if enabled else "advisor-disabled.json"
    return write_once(profile_dir(request) / name, {"advisor": {"enabled": enabled}})


def query(path, *args):
    result = subprocess.run(["omp", *args], cwd=path, capture_output=True, timeout=15)
    require(result.returncode == 0, f"OMP {' '.join(args[:2])} failed (exit {result.returncode}).")
    return json.loads(result.stdout)


def prepare_launch(path, request, profile, *, fresh):
    options = profile["options"]
    overlay = advisor_overlay(request, options["advisor"])
    config = query(path, "config", "list", "--json", "--config", str(overlay))
    if fresh:
        require(config["autoResume"]["value"] is False, "OMP autoResume must be false for a fresh Worker.")
    require(config["advisor.enabled"]["value"] is options["advisor"], "Cannot apply the requested Advisor setting to OMP.")
    if "preset" in options:
        name = options["preset"]
        definition = config["modelPresets"]["value"].get(name)
        require(isinstance(definition, dict), f"OMP preset {name!r} is not available in the worktree.")
        canonical = json.dumps(definition, sort_keys=True, separators=(",", ":"))
        fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if fresh:
            options["presetFingerprint"] = fingerprint
        else:
            require(options["presetFingerprint"] == fingerprint,
                    f"The definition of OMP preset {name!r} changed since launch. Restore it or request a new session.")
        selector = "--preset", name
    else:
        model = options["model"]
        provider, model_id = model.split("/", 1)
        catalog = query(path, "models", "find", "--json", "--", model_id)
        require(any(row["provider"] == provider and row["id"] == model_id for row in catalog["models"]),
                f"OMP model {model!r} is not available in the worktree catalog.")
        selector = "--model", model
    return ["omp", *selector, "--config", str(overlay), *(["--advisor"] if options["advisor"] else [])]


def incoming_task(row, task):
    if row.get("type") != "message" or row["message"]["role"] != "user":
        return False
    content = row["message"]["content"]
    if isinstance(content, list):
        content = "\n".join(block["text"] for block in content if block.get("type") == "text")
    return content.startswith(TASK_PROMPT) and f"Your task ID is: {task}" in content.splitlines()


def transcript_evidence(transcript, session, worktree, previous_task):
    seen_session = seen_task = False
    for row in events(transcript):
        if row.get("type") == "session":
            require(row["id"] == session and Path(row["cwd"]).resolve() == worktree,
                    "The transcript session ID or worktree does not match the recorded session.")
            seen_session = True
        elif incoming_task(row, previous_task):
            seen_task = True
    require(seen_session and seen_task, "The transcript does not prove the exact session and previous incoming Task.")


def appended_task(transcript, before, task):
    current = transcript_mark(transcript)
    if current[:2] != before[:2] or current[2] <= before[2]:
        return False
    return any(incoming_task(row, task) for row in events(transcript, before[2]))


def lease(path, session, expected_held):
    evidence = query(path, "session", "lease", "--json", "--", session)
    require(isinstance(evidence["held"], list) and isinstance(evidence["unknown"], list)
            and session not in evidence["unknown"] and (session in evidence["held"]) == expected_held,
            f"The exact OMP session lease is not verifiably {'held' if expected_held else 'free'}.")


def start(args, report, path, identifier, task, profile):
    command = prepare_launch(path, args.request, profile, fresh=True)
    report["launchProfile"] = profile
    terminal = open_terminal(args, report, identifier, command)
    wait_for_terminal(terminal, identifier, report)
    attach(args, report, terminal, identifier, task, profile)
    report.update(status="started", stage="ready", session="fresh")


def resume(args, report, profile, transcript):
    path, identifier, record, task = preflight(args)
    require(not (args.claude_session or args.copilot_session) and re.fullmatch(r"[A-Za-z0-9_-]+", args.omp_session or ""),
            "Pass the exact OMP session ID with --omp-session.")
    transcript_evidence(transcript, args.omp_session, path, args.previous_task)
    old_terminal = previous_terminal(args, record, identifier)
    prior_orca = args.orca_session.removeprefix("orca_session_id:") if args.orca_session else None
    if args.orca_session:
        require(prior_orca, "Pass the exact Orca session ID or omit it if unknown.")
    terminals = terminal_inventory(identifier)
    places = session_places(prior_orca) if prior_orca else None
    report.update(previousTerminal=old_terminal, ompSessionId=args.omp_session, transcript=str(transcript))
    if old_terminal in terminals:
        terminal = terminals[old_terminal]
        require(terminal["connected"] is True and not terminal["orphaned"] and prior_orca and len(places) == 1
                and orca_session(identifier, old_terminal) == prior_orca,
                "The original terminal is present but its exact Orca session is not verifiably reusable.")
        lease(path, args.omp_session, True)
        handle = old_terminal
        report.update(terminal=handle, session="live")
        wait_for_terminal(handle, identifier, report)
    else:
        require(not places, "The original Orca session is still open; do not launch another terminal.")
        lease(path, args.omp_session, False)
        command = prepare_launch(path, args.request, profile, fresh=False)
        command.extend(("--resume", str(transcript)))
        handle = open_terminal(args, report, identifier, command)
        report["session"] = "reopened"
        wait_for_terminal(handle, identifier, report)
    report["stage"] = "session_identity"
    lease(path, args.omp_session, True)
    observed_orca = orca_session(identifier, handle)
    report["orcaSessionId"] = observed_orca
    require(not prior_orca or observed_orca in (None, prior_orca),
            "The OMP terminal does not report the same exact Orca session identity.")
    before = transcript_mark(transcript)
    task_id = attach(args, report, handle, identifier, task, profile)
    report["stage"] = "transcript_verification"
    require(appended_task(transcript, before, task_id),
            "The follow-up Task's incoming prompt is not yet verified in the original transcript; reconcile without re-dispatching.")
    if observed_orca is None:
        observed_orca = orca_session(identifier, handle)
        report["orcaSessionId"] = observed_orca
        require(not prior_orca or observed_orca == prior_orca, "The attached terminal did not prove the same exact Orca session identity.")
    report.update(status="resumed", stage="verified")
