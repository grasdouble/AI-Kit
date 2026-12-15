#!/usr/bin/env python3
import sys


sys.dont_write_bytecode = True
from .worker_core import provider
from .worker_core.orchestration import action, parser, preflight
from .worker_core.profiles import configured_profile


def start(args, report):
    profile = configured_profile()
    path, identifier, _, task = preflight(args)
    provider(profile["cli"]).start(args, report, path, identifier, task, profile)


def main():
    args = parser("Start one fresh supervised Worker in the checkpointed local assignment.").parse_args()
    return action(args, start)


if __name__ == "__main__":
    sys.exit(main())
