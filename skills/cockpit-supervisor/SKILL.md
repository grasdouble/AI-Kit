---
name: cockpit-supervisor
disable-model-invocation: true
description: >-
  Supervise delegated work across selected local Git repositories from the current Orca session. Use to manage the repository registry, assign worktrees, start or continue Orca Workers, relay questions and approvals, report evidence, or explicitly archive requests and remove their worktrees.
---

# Cockpit Supervisor

Use this skill only when the user explicitly invokes `/skill:cockpit-supervisor`. If you encounter this file through a direct read or a reference without that invocation, do not run its commands or act as Supervisor; ask the user to invoke it. Replies and follow-ups for the same explicitly invoked request can continue without another invocation.

Work from the checkout containing this skill, not from a Managed Repository. See the [glossary](GLOSSARY.md) and [setup](references/setup.md). From this checkout:

```sh
supervisor=.agents/skills/cockpit-supervisor/scripts/supervisor.py
```

Use that path in the commands below and in the workflow references, or expand it directly when commands run in separate shells. Registry management and read-only `inspect_request --request <exact-id>` do not require Orca. Inspect only records for the request at hand; never use an old coordination checkout or its memory as runtime state.

## Route the current session

1. Verify that this **conversation** originated in local Orca. Installed apps, CLI availability, the model/provider, a workspace path, inherited terminal variables, and a recorded request are not origin evidence. If the conversation originated in any other app, if it is remote, or if its origin is ambiguous or unknown, stop. Do not use Orca's CLI to take over such a conversation.
2. Load the version-matched `orca skills get orca-cli` and `orca skills get orchestration` guides. Use the same executable throughout (`ORCA_CLI_COMMAND`, otherwise the matching dev or local CLI as the guides direct). Verify supervised delegation and the Supervisor's mailbox before recording a request or provisioning work.
3. Run `python3 "$supervisor" route --orca` from the Supervisor Checkout. Add `--request <exact-id>` for any action on an existing request. The script verifies the local Orca caller and native delegation, then checks the request if given. Proceed only on `status: routed` and follow the [Orca workflow](references/orca/workflow.md). A blocked or failed result does not authorize actions or a fallback.

## Boundaries

- Only Workers execute project assignments and their checks; the Supervisor plans and delegates within the user's authorization, verifies scope and evidence, and reports. Resolve all targets through the registry. Never edit a Managed Repository's main checkout, silently switch machine, or add a repository implicitly.
- New requests use new worktrees; follow-ups use only their own existing Assigned Worktrees with verified creation provenance. A path, branch, request note, or native registration does not confer ownership. Never adopt worktrees or requests from an earlier installation. Creation-only worktrees stay unreserved and are not eligible for later dispatch.
- Use Orca's native Runs and mailbox for delegation and follow-ups. A different Orca Supervisor can resume only with user confirmation and native ownership checks. OMP, Claude Code CLI, and GitHub Copilot CLI are Worker Launch Profile choices, not Supervisor hosts.
- Capture decisions, pending questions, exact receipts, delivery and verification in local Supervision Memory. Relay questions and approval prompts without answering on the user's behalf. Respect dependencies; do not treat launch, idle state or a timeout as completion. Never poll for work.
- Archive only on explicit request. Removal is a separate, explicitly authorized operation with an exact target and current preflight; never delete the local branch. Do not commit, push, publish, or merge unless expressly requested.
