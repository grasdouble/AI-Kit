import argparse
import json
import os
import subprocess
import sys

from ._registry import ProjectError
from ._request_records import read_record, request_path
from .orca._orca import orca


def require_orca_origin():
    try:
        status = orca("status")
        caller = status.get("caller")
        session_id = caller.get("orcaSessionId") if isinstance(caller, dict) else None
        verified = isinstance(session_id, str) and bool(session_id.strip())
        handle = os.environ.get("ORCA_TERMINAL_HANDLE")
        if not verified and handle:
            # A focused terminal alone is not evidence that it is the caller's.
            terminal = orca("terminal", "show").get("terminal")
            verified = isinstance(terminal, dict) and terminal.get("handle") == handle
    except (OSError, ProjectError, ValueError, AttributeError, subprocess.TimeoutExpired) as error:
        raise ProjectError(f"Cannot verify the current Orca session: {error}") from error
    if not verified:
        raise ProjectError("No verified local Orca caller.")
    runtime = status.get("runtime")
    capabilities = runtime.get("capabilities") if isinstance(runtime, dict) else None
    if not isinstance(capabilities, list) or "orchestration.contract.v1" not in capabilities:
        raise ProjectError("Native Orca delegation has not been verified by the local runtime.")


def main():
    parser = argparse.ArgumentParser(description="Verify the local Orca Supervisor workflow without starting it.")
    parser.add_argument("--orca", action="store_true", help="Attest that this conversation originated in local Orca")
    parser.add_argument("--request", help="Exact existing Request ID, if acting on a recorded request")
    args = parser.parse_args()
    try:
        if not args.orca:
            raise ProjectError("Only conversations originating in local Orca are supported.")
        require_orca_origin()
        if args.request is not None:
            read_record(request_path(args.request), args.request)
        report = {"status": "routed", "reference": "references/orca/workflow.md"}
        code = 0
    except (OSError, ProjectError, ValueError) as error:
        report = {"status": "blocked", "detail": str(error)}
        code = 2
    print(json.dumps(report))
    return code


if __name__ == "__main__":
    sys.exit(main())
