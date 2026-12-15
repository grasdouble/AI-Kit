import json
import os
import subprocess
import sys

from .._registry import ProjectError


SETTLED_DISPATCHES = {"succeeded", "failed", "cancelled", "canceled", "abandoned"}


def orca_command(*args):
    executable = os.environ.get("ORCA_CLI_COMMAND")
    if not executable:
        if os.environ.get("ORCA_DEV_REPO_ROOT"):
            executable = "orca-dev"
        elif sys.platform == "linux" and not os.environ.get("ORCA_TERMINAL_HANDLE"):
            executable = "orca-ide"
        else:
            executable = "orca"
    return [executable, "--environment", "local", *args, "--json"]


class OrcaError(ProjectError):
    def __init__(self, command, error, receipt_id, result=None):
        self.code = error.get("code")
        self.receipt_id = receipt_id
        self.result = result if result is not None else error.get("data")
        super().__init__(f"Orca {command}: {error.get('message') or self.code or 'query failed'}")


def orca_receipt(*args, timeout=15):
    result = subprocess.run(orca_command(*args), capture_output=True, timeout=timeout)
    data = json.loads(result.stdout)
    if result.returncode or data.get("ok") is not True:
        raise OrcaError(" ".join(args[:2]), data.get("error") or {}, data.get("id"), data.get("result"))
    return data


def orca(*args):
    return orca_receipt(*args)["result"]
