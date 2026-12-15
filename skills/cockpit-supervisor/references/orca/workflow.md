Before proceeding, require a successful local Orca route from the [routing procedure](../../SKILL.md#route-the-current-session). Do not use this workflow from another app or an unknown origin, even if Orca is installed or the checkout lives in an Orca worktree.

Read the current `orca-cli` guide before using Orca. For delegated work, also read the current `orchestration` guide and its `placement-and-remote` and `low-level-topology` references. Use the resolved Orca executable throughout. Repository selection here is local; address the local runtime explicitly for repository, worktree, and worker placement commands. Use the supervisor's own mailbox for `check` and replies as the orchestration guide describes.

Before acting on a known Request ID, route with `--request <id>` to verify that it is an Orca request in this checkout's Supervision Memory. Do not copy or recreate an unrecognized request as a substitute for resuming it.

For a removal request, use the [Worktree Removal procedure](worktree-removal.md) instead of the work dispatch flow. If the user asks to archive and remove, archive first, then apply removal checks and authorization separately.

## Keep Supervision Memory

Follow the [Supervision Memory procedure](coordination-memory.md). Locate the existing record for a follow-up, continuation, reply, or archive request; otherwise start a Request Record before choosing or creating a worktree. Follow the confirmation gate before resuming in a different supervisor session. Keep the records current throughout the steps below.

## Resolve targets and worktrees

1. Run `python3 "$supervisor" resolve_repository '<target>'` from the Supervisor Checkout. Use the exact returned ID and checkout. If ambiguous, ask the user to choose from the reported candidates. Report unmanaged or missing targets; do not add or replace them implicitly.
2. For a follow-up with an existing checkout, run `python3 "$supervisor" orca.worktree.list --repo 'ROOT/REPOSITORY' --request '<request-id>'`. Use only the worktree already assigned to that request; unassigned worktrees are not eligible. Verify its exact address with `worktree show`. Show the display name, branch, and path. Disclose local changes and active Workers before use; do not start overlapping edits or stop an existing agent.
3. For a new request, create a new worktree in each target repository. If a follow-up's assigned checkout was removed, ask the user to approve a new replacement. Collect any missing worktree names before creating them.
4. Create with `python3 "$supervisor" orca.worktree.create '<ROOT/REPOSITORY>' '<name>' --request '<request-id>'`. Orca applies the repository's base and setup policy without launching a Worker. Checkpoint the exact Orca ID and path from the receipt, and require `result.reservation` for the exact request before dispatch. If Orca created a checkout but the reservation failed, keep the receipt, block dispatch, and do not retry creation. For a creation-only request, omit `--request`; record the unreserved checkout, report the outcome, and mark the request completed without creating a Run.

## Choose the Worker Session

For delegated work, apply the [Worker Session policy](worker-sessions.md) before creating a Run, starting a Worker, or acting on a previous Dispatch. A follow-up normally keeps its Run and the original Worker Session. An explicit fresh-session instruction changes only the affected Worker Sessions, not the Run or worktrees. Replies to pending questions always go to their original messages.

## Start a fresh supervised Worker

- Use an Orca-owned supervisor session with a working inbox; do not launch anything if the session cannot receive the Worker questions and results. Write a self-contained task spec with the goal, selected target, editing limits, verification and reporting expectations, and the placement line from the orchestration guide. For each new delegated request, create one Run, record its ID before dispatch, and pass that exact `--run` for its Tasks and Workers. On a continuation, use the existing Run instead.
- Require an explicit Worker Launch Profile in the skill's `.local/projects.local.json` for a new session. Honor the worktree setup gate, then checkpoint the fresh-session decision and intended effect. Run `python3 "$supervisor" orca.start_worker --request <request-id> --worktree 'id:<full-worktree-id>' --run <run-id> --setup-ready --spec-file <path>` (or use `--task <ready-task-id>`). The command checks the assigned worktree, caller's bound Run, mailbox and selected CLI options. OMP uses the requested model or preset and Advisor setting and requires `autoResume` off. Claude and Copilot use an explicit model, manual permissions, and a fresh UUID. Copilot must show Manual Approval before attachment. The terminal stays unfocused; the script waits for bounded readiness, attaches without a worktree override, and saves the Dispatch profile. Checkpoint the returned receipts and exact Orca and CLI session identities and transcript path. A blocked or unverified receipt is not a reason to run the command again or try a different session; follow the version-matched recovery guide.
- For several repositories, assign one Worker and one selected worktree per repository. Start independent tasks together within the orchestration guide's limits. Start dependent work only after the needed result is verified; when a check must pass, do not treat a settled Task alone as proof. Do not silently publish a branch to unblock work.
- The spec instructs Workers to follow target-repository guidance, keep the main checkout untouched, and ask through Orca when a decision is needed. A resumed in-flight assignment keeps its existing Dispatch; use its mailbox, not a second Worker in the same workspace.

## Coordinate and report

- Checkpoint the worktree and Dispatch mapping and the next action before yielding. Follow receipt instructions; end the turn when there is nothing to act on so Orca can wake the supervisor. Do not poll, read a dispatched Worker's terminal, or send messages via terminal input.
- Record each Worker question and its Orca message ID before relaying it to the user with the repository or task and decision context. Save the user's answer before forwarding it with `orchestration reply --id`, then record the receipt. Keep working on independent tasks while an answer is pending. Do not answer a user decision by inference or narrow the request silently.
- On `worker_done`, check the report against the assignment, including what was changed, the commands actually run and their outcomes, and any unfinished work. Request missing evidence through the original in-flight Dispatch, follow the Worker Session policy for a settled Dispatch, or verify it in the selected worktree. Do not report a launch receipt, a timeout, or a failed check as completed work.
- Give one consolidated result, per repository: worktree name and path, outcome, verification, and blockers. Do not commit, push, open a pull request, merge, or remove a worktree unless explicitly requested. Never delete its branch.
- Leave settled Workers to Orca's normal release behavior. Follow the [retirement rules](worker-sessions.md#retire-unused-sessions) for an explicit request to keep a Worker open or release its terminal.
- Record the final outcome and leave the request in `active/` as completed or closed. Follow the archive procedure only on an explicit user request.
