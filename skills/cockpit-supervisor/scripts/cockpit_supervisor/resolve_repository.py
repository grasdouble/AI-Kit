#!/usr/bin/env python3
import json
from pathlib import Path
import sys


sys.dont_write_bytecode = True
from ._registry import ProjectError, git_checkout, load_config


def path_target(value):
    path = Path(value).expanduser()
    if not path.is_absolute():
        return None
    return path.resolve(strict=False)


def resolve(target):
    paths = load_config()
    repositories = sorted(paths)

    if target in paths:
        match = target
    else:
        supplied_path = path_target(target)
        if supplied_path is not None:
            matches = [repo for repo, path in paths.items() if supplied_path == path.resolve(strict=False)]
        else:
            folded = target.casefold()
            if "/" in target:
                matches = [repo for repo in repositories if repo.casefold() == folded]
            else:
                matches = [repo for repo in repositories
                           if repo.rpartition("/")[2].casefold() == folded or paths[repo].name.casefold() == folded]
        if len(matches) > 1:
            return {
                "status": "ambiguous",
                "target": target,
                "candidates": [{"id": repo, "path": str(paths[repo])} for repo in matches],
            }, 1
        if not matches:
            return {
                "status": "unmanaged",
                "target": target,
                "message": "No managed repository matches this checkout path, ID, or basename.",
            }, 1
        match = matches[0]

    path = paths[match]
    if not path.exists() or not git_checkout(path):
        return {
            "status": "missing",
            "repository": {"id": match, "path": str(path)},
            "message": "The managed repository checkout is missing or is no longer a Git checkout.",
        }, 2
    return {
        "status": "resolved",
        "repository": {"id": match, "path": str(path)},
    }, 0


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Resolve a managed repository by ID, exact checkout path, or unique basename.")
    parser.add_argument("target", help="ROOT/REPOSITORY ID or unique basename (case-insensitive), or exact checkout path")
    args = parser.parse_args()
    try:
        report, code = resolve(args.target)
    except (OSError, ProjectError, ValueError) as error:
        report, code = {"status": "error", "message": str(error)}, 2
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
