import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path

from . import _registry as registry
from ._registry import ProjectError, git_checkout, repo_parts, run_cli, validate_config
from ._request_records import atomic_text


@contextmanager
def edit_registry():
    local_dir = registry.CONFIG.parent
    if local_dir.is_symlink():
        raise ProjectError(f"Refusing a symbolic link for local skill state: {local_dir}.")
    local_dir.mkdir(exist_ok=True)
    fd = os.open(local_dir / "registry.lock",
                 os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def save(data):
    validate_config(data)
    atomic_text(registry.CONFIG, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def entry(repo, path):
    repo_parts(repo)
    path = Path(path).expanduser().resolve(strict=True)
    if not git_checkout(path):
        raise ProjectError(f"Not a main Git checkout: {path}.")
    return {"id": repo, "path": str(path)}


def import_legacy(source, developments):
    source = source.expanduser()
    if source.is_dir():
        source = source / "projects.local.json"
    if source.resolve() == registry.CONFIG.resolve():
        raise ProjectError("Choose a separate legacy registry file.")
    old = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(old, dict) or not isinstance(old.get("repositories"), list):
        raise ProjectError("Expected a legacy configuration with a repositories array of IDs.")
    root = developments.expanduser().resolve()
    data = {"repositories": [entry(repo, root.joinpath(*repo_parts(repo))) for repo in old["repositories"]]}
    if "coordination_memory_language" in old:
        data["memory_language"] = old["coordination_memory_language"]
    if "worker" in old:
        worker = old["worker"]
        if not isinstance(worker, dict):
            raise ProjectError("Expected a Worker Launch Profile object in the legacy registry.")
        profile = {"cli": worker["cli"]} if "cli" in worker else {}
        if "cli" in profile and not isinstance(profile["cli"], str):
            raise ProjectError("Expected a CLI name in the legacy Worker Launch Profile.")
        for cli, keys in {"omp": ("preset", "model", "advisor"), "claude-cli": ("model",),
                          "copilot-cli": ("model",)}.items():
            if cli in worker:
                if not isinstance(worker[cli], dict):
                    raise ProjectError(f"Expected a {cli} profile object in the legacy registry.")
                options = {key: worker[cli][key] for key in keys if key in worker[cli]}
                if any(type(value) is not (bool if key == "advisor" else str) for key, value in options.items()):
                    raise ProjectError(f"Invalid option type in the legacy {cli} profile.")
                profile[cli] = options
        data["worker"] = profile
    validate_config(data)
    return data


def discover(roots, registered):
    candidates = set()
    for root in roots:
        for path in root.expanduser().resolve(strict=True).iterdir():
            if path not in registered and git_checkout(path):
                candidates.add(str(path))
    return sorted(candidates)


def catalog(registered):
    from .orca._orca import orca

    candidates = set()
    for row in orca("repo", "list")["repos"]:
        if row.get("kind") != "git" or row.get("sshConnectionId"):
            continue
        path = Path(row["path"])
        if not path.is_absolute():
            continue
        path = path.resolve()
        if path not in registered and git_checkout(path):
            candidates.add(str(path))
    return sorted(candidates)


def main():
    parser = argparse.ArgumentParser(description="Manage the local repository registry without changing any checkout.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    add = commands.add_parser("add")
    add.add_argument("id")
    add.add_argument("path", type=Path)
    remove = commands.add_parser("remove")
    remove.add_argument("id")
    discovery = commands.add_parser("discover")
    discovery.add_argument("root", type=Path, nargs="+")
    orca_import = commands.add_parser("import-orca")
    orca_import.add_argument("--apply", nargs=2, action="append", metavar=("ID", "PATH"))
    migrate = commands.add_parser("import-legacy")
    migrate.add_argument("source", type=Path, help="Legacy projects.local.json or its containing directory")
    migrate.add_argument("--legacy-root", type=Path, default=Path.home() / "Developments",
                         help="Directory containing legacy ROOT/REPOSITORY paths (default: ~/Developments)")
    migrate.add_argument("--apply", action="store_true", help="Create a new registry after reviewing the preview")
    args = parser.parse_args()

    if args.command == "import-legacy":
        data = import_legacy(args.source, args.legacy_root)
        if args.apply:
            with edit_registry():
                if os.path.lexists(registry.CONFIG):
                    raise ProjectError("A local registry already exists; legacy import will not replace it.")
                save(data)
        print(json.dumps({"status": "imported" if args.apply else "preview", **data}, ensure_ascii=False, indent=2))
        return
    if args.command == "list":
        paths = registry.load_config()
        print(json.dumps([{"id": repo, "path": str(path), "available": git_checkout(path)}
                          for repo, path in sorted(paths.items())], ensure_ascii=False, indent=2))
        return
    if args.command == "discover" or (args.command == "import-orca" and not args.apply):
        registered = set(registry.load_config().values())
        paths = discover(args.root, registered) if args.command == "discover" else catalog(registered)
        print(json.dumps(paths, ensure_ascii=False, indent=2))
        return

    with edit_registry():
        registered, data = registry._read_config()
        if args.command == "remove":
            if args.id not in registered:
                raise ProjectError(f"Repository {args.id} is not managed.")
            data["repositories"] = [row for row in data["repositories"] if row["id"] != args.id]
        elif args.command == "add":
            data["repositories"].append(entry(args.id, args.path))
        else:
            candidates = set(catalog(set(registered.values())))
            for repo, path in args.apply:
                if path not in candidates:
                    raise ProjectError(f"Path is not an eligible exact local Orca checkout: {path}.")
                data["repositories"].append(entry(repo, path))
        save(data)
    print(json.dumps(data["repositories"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        run_cli(main)
    except (ValueError, KeyError) as error:
        raise SystemExit(f"Error: Invalid registry or native response: {error}") from None
