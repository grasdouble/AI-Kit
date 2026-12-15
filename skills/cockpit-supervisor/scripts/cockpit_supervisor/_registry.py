import json
import os
from pathlib import Path
import re
import subprocess
import sys


LOCAL_DIR = Path(__file__).resolve().parents[2] / ".local"
CONFIG = LOCAL_DIR / "projects.local.json"
MEMORY = LOCAL_DIR / "memory"


class ProjectError(Exception):
    pass


def repo_parts(repo):
    if isinstance(repo, str):
        root, separator, name = repo.partition("/")
        if (separator and "/" not in name and "\\" not in repo
                and all(part not in ("", ".", "..") and part == part.strip() for part in (root, name))
                and not any(ord(char) < 32 or ord(char) == 127 for char in repo)):
            return root, name
    raise ProjectError(f"Invalid repository ID: {repo!r}; expected ROOT/REPOSITORY.")


def validate_config(data):
    if not isinstance(data, dict) or data.keys() - {"repositories", "memory_language", "worker"}:
        raise ProjectError("Expected only repositories, memory_language and worker in the registry.")
    if not isinstance(data.get("repositories"), list):
        raise ProjectError("Expected a repositories array in the registry.")
    language = data.get("memory_language", "en")
    if not isinstance(language, str) or not re.fullmatch(r"[a-z]{2,3}", language):
        raise ProjectError("Set memory_language to a lowercase two- or three-letter language code or omit it.")
    repositories = {}
    paths = set()
    for entry in data["repositories"]:
        if not isinstance(entry, dict) or entry.keys() != {"id", "path"} or not isinstance(entry["path"], str):
            raise ProjectError("Each repository must contain an id and an absolute canonical path.")
        repo, raw_path = entry["id"], entry["path"]
        repo_parts(repo)
        path = Path(raw_path)
        if not path.is_absolute() or str(path.resolve()) != raw_path:
            raise ProjectError(f"Repository {repo} does not have an absolute canonical path: {raw_path!r}.")
        if repo in repositories or path in paths:
            raise ProjectError(f"Duplicate repository ID or checkout path for {repo}.")
        repositories[repo] = path
        paths.add(path)
    return repositories


def _read_config():
    if CONFIG.parent.is_symlink() or CONFIG.is_symlink():
        raise ProjectError(f"Refusing a symbolic link in the local registry path: {CONFIG}.")
    try:
        data = json.loads(CONFIG.read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = {"repositories": []}
    except ValueError as error:
        raise ProjectError(f"Invalid configuration in {CONFIG}: {error}") from error
    return validate_config(data), data


def load_config():
    repositories, _ = _read_config()
    return repositories


def memory_language():
    _, data = _read_config()
    return data.get("memory_language", "en")


def worker_config():
    _, data = _read_config()
    return data.get("worker")


def git_checkout(path):
    marker = path / ".git"
    if path.is_symlink() or not (marker.is_dir() or marker.is_file()):
        return False
    probe = subprocess.run(
        ["git", "-C", path, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-dir", "--git-common-dir"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    if probe.returncode:
        return False
    paths = probe.stdout.removesuffix(b"\n").split(b"\n")
    return len(paths) == 3 and paths[0] == os.fsencode(path) and paths[1] == paths[2]


def prompt(message):
    try:
        print(message, end="", file=sys.stderr, flush=True)
        return input()
    except EOFError as error:
        raise ProjectError("Input ended before a selection was made.") from error


def select_repo(repo, candidates, empty_message):
    if repo is not None:
        repo_parts(repo)
        if repo not in candidates:
            raise ProjectError(f"{repo!r} is not available for this command.")
        return repo
    if not candidates:
        raise ProjectError(empty_message)
    if not sys.stdin.isatty():
        raise ProjectError("Pass a repository ID (ROOT/REPOSITORY) when running non-interactively.")
    choices = sorted(candidates)
    for index, choice in enumerate(choices, start=1):
        print(f"{index}. {choice}", file=sys.stderr)
    selection = prompt("Repository number: ")
    if not selection.isascii() or not selection.isdecimal() or len(selection) > len(str(len(choices))):
        raise ProjectError("Invalid repository number.")
    index = int(selection)
    if not 1 <= index <= len(choices):
        raise ProjectError("Invalid repository number.")
    return choices[index - 1]


def run_cli(main):
    try:
        sys.exit(main())
    except (OSError, ProjectError) as error:
        sys.exit(f"Error: {error}")
    except KeyboardInterrupt:
        sys.exit(130)
