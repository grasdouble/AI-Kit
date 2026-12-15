import sys
from pathlib import Path


sys.dont_write_bytecode = True

# The terminal starts in the target worktree, outside the coordination checkout.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cockpit_supervisor.orca.workers import claude, copilot


def main():
    launchers = {"claude": claude.launch_terminal, "copilot": copilot.launch_terminal}
    if len(sys.argv) < 2 or sys.argv[1] not in launchers:
        sys.exit("Pass a terminal launcher: claude or copilot.")
    launchers[sys.argv.pop(1)]()


if __name__ == "__main__":
    main()
