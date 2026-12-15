#!/usr/bin/env python3
import argparse
import runpy
import sys


COMMANDS = (
    "route", "registry", "resolve_repository", "inspect_request", "memory_language",
    "orca.archive_request", "orca.start_worker",
    "orca.resume_worker", "orca.worktree.create", "orca.worktree.list",
    "orca.worktree.preflight", "orca.worktree.remove",
)


def main():
    parser = argparse.ArgumentParser(description="Cockpit Supervisor commands")
    parser.add_argument("command", choices=COMMANDS)
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    sys.argv[1:] = args.arguments
    sys.dont_write_bytecode = True
    if args.command.startswith("orca.") and args.arguments not in (["--help"], ["-h"]):
        from cockpit_supervisor._registry import ProjectError
        from cockpit_supervisor.route import require_orca_origin

        try:
            require_orca_origin()
        except ProjectError as error:
            parser.exit(2, f"Error: {error}\n")
    runpy.run_module(f"cockpit_supervisor.{args.command}", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
