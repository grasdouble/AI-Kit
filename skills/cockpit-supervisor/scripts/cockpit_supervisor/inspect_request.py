import argparse
import json
import sys

from ._registry import ProjectError
from ._request_records import inspect_record


def main():
    parser = argparse.ArgumentParser(description="Inspect a coordination request without resuming it.")
    parser.add_argument("--request", required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(inspect_record(args.request)))
    except (OSError, ProjectError, ValueError, KeyError) as error:
        print(json.dumps({"status": "blocked", "detail": str(error)}))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
