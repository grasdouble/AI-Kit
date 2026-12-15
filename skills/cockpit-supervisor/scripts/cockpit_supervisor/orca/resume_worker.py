#!/usr/bin/env python3
from pathlib import Path
import sys


sys.dont_write_bytecode = True
from .worker_core import provider
from .worker_core.orchestration import action, parser, require
from .worker_core.profiles import recorded_profile


def resume(args, report):
    identifier = args.worktree.removeprefix("id:")
    profile = recorded_profile(args.request, args.run, identifier, args.previous_task, args.previous_dispatch)
    report["launchProfile"] = profile
    require(args.transcript.is_absolute() and args.transcript.suffix == ".jsonl" and args.transcript.is_file(),
            "Pass the exact absolute .jsonl transcript path.")
    provider(profile["cli"]).resume(args, report, profile, args.transcript.resolve(strict=True))


def main():
    cli = parser("Continue one exact Worker Session in the original local Run and worktree.")
    cli.add_argument("--previous-task", required=True, help="Exact previous Task ID recorded for this worker")
    cli.add_argument("--previous-dispatch", required=True, help="Exact previous Dispatch ID recorded for this worker")
    identity = cli.add_mutually_exclusive_group()
    identity.add_argument("--omp-session", help="Exact previous OMP session ID (required for OMP)")
    identity.add_argument("--claude-session", help="Verify the exact Claude UUID against the saved profile")
    identity.add_argument("--copilot-session", help="Verify the exact Copilot UUID against the saved profile")
    cli.add_argument("--transcript", type=Path, required=True, help="Exact absolute previous .jsonl transcript")
    cli.add_argument("--orca-session", help="Exact previous Orca session ID when known (required for live OMP reuse)")
    return action(cli.parse_args(), resume)


if __name__ == "__main__":
    sys.exit(main())
