# Supervision Memory

The Supervisor is the sole editor of these records. Workers use Orca mail for questions and results and may keep their own notes under the target repository's rules. Orca is authoritative for Runs, Tasks, Dispatches, workspace state, and mail delivery. The Supervisor Checkout is authoritative for request decisions and worktree reservations.

## Record language

Before writing new text in a Request Record or Worktree Record, resolve the checkout-wide language with `python3 "$supervisor" memory_language` from the Supervisor Checkout. The command reads the optional top-level `memory_language` in the skill's `.local/projects.local.json` and prints `en` if the setting or file is absent. If the command reports a configuration error, report it and do not write new memory text until it is corrected.

Use the configured language for authored prose, including titles and notes added to existing records. Keep template labels and headings, machine-read metadata (including `Status` values and the `Run` marker `not created`), identifiers, paths, commands, and exact quotes unchanged. Do not translate earlier entries when the language changes or when archiving. This setting does not affect conversation or Worker notes.

## Layout

Relative to `.agents/skills/cockpit-supervisor/` in the current Supervisor Checkout:

```text
.local/memory/
  active/<request-id>/
    request.md
    worktrees/<number>-<repo-slug>.md
    worker-profiles/
  archive/<YYYY-MM>/<request-id>/
    request.md
    worktrees/<number>-<repo-slug>.md
    worker-profiles/
```

Create directories on demand. Use a collision-resistant ID of the form `YYYY-MM-DD-<short-slug>-<random-suffix>`; never overwrite another request. Use a stable sequence number in each worktree filename. Store links to worktree records relative to `request.md` so they survive moving the request directory. These files are local to the checkout; do not commit, synchronize, or copy them into target worktrees. Retain the relevant evidence and references, not secrets, full transcripts, or bulk logs.

Worker launch and resume scripts write the original CLI options, any OMP preset fingerprint, and any Claude or Copilot session binding into the request's `worker-profiles/`, indexed by Dispatch. These local files travel with the request on archive and restore. Keep the saved profiles unchanged; they contain no credentials or transcript contents.

## Start and checkpoint

1. For a new worktree or delegated-work request, instantiate [the Request Record template](request-template.md) before asking for a worktree or making an Orca change. Record the goal, scope and authorization, context and discoveries shared by the worktrees, and the next action. For a continuation or a reply about in-flight work, use the existing record instead.
2. Add a [Worktree Record](worktree-template.md) to checkpoint each approved new worktree. Record the user's choice before acting. Record the exact Orca ID and path once known, and keep a link and dependencies in the Request Record. A new delegated request reserves a newly created worktree per target repository through the creation command, not by editing records by hand. Reservations are exclusive and persist after completion, archive, or checkout removal. A creation-only record notes an unreserved checkout, which is not eligible for a later request. Keep cross-repository decisions in the Request Record and link to them from worktree records instead of repeating them.
3. Checkpoint before creating a worktree or starting, sending to, or replying to a Worker. Include the intended action and known target identifiers. Record the Worker Session choice and the scope of any fresh-session instruction before dispatching. Once available, record the Orca session ID and, separately, the exact CLI session ID and absolute transcript path verified for this worktree. Save references rather than transcript contents. Retain the previous Task and Dispatch IDs and outcomes when appending work in the same record; do not overwrite history. A pending action with no receipt is not evidence that it failed or succeeded.
4. Before relaying a question, record its context, exact Orca message ID if applicable, and what decision is needed. Distinguish an unanswered question from a recorded user answer that has not been delivered; save the answer before sending it and mark it delivered only with receipt or Orca evidence. Never infer approval from a Worker suggestion, an unanswered record, or the absence of a reply.
5. Update the relevant records at discoveries, decisions, checks, and state changes, and before ending a turn with work pending. Distinguish observations from hypotheses; include where and how a fact was verified and why it matters. Record the next action and who must act. After the outcome has been reported, mark the request `completed` if finished or `closed` if explicitly ended without completing it. Waiting and blocked requests stay in progress; neither finishing nor closing archives them.

## Continue a completed request

For a clear follow-up on an unarchived completed request, use the same Request Record, Worktree Records, and Run. Append the new goal and session choice, mark it in progress before dispatch, and keep the previous results. Reopening an explicitly closed request requires the user's choice. If the matching record is archived, ask whether to reopen it or start an independent request linked to it. Reopen only on confirmation: after applying any new-supervisor confirmation gate, move the entire directory back to `active/` without overwriting an existing destination, then record the new step. If the user chooses a new request, leave the original archive intact. No archive move stops or resumes a Worker by itself.

If the recorded checkout was removed, preserve its Worktree Record and branch reference. Ask the user to approve creation of a new replacement; never recreate the old checkout or resume its Worker Session at the missing path automatically. Add a record for the replacement and keep the previous record as history.

## Resume after context loss

1. Start with directory names under the skill's `.local/memory/active/` and the candidate Request Records, not the entire history. Use the exact request ID when known; otherwise present matching IDs and titles if the request or the intended Worker question is ambiguous. `completed` and `closed` are not in-flight work; follow the completed-request procedure for a new follow-up. Read archived records only for requested history or an identified follow-up, never as live work. Read only the chosen Request Record and relevant Worktree Records.
2. In a **new supervisor session**, first show the proposed request ID, goal, worktrees and last recorded state. Ask for explicit confirmation even when there is only one match. Reading and read-only inspection do not require confirmation. Before confirmation, do not bind the Run, update the records, reply to mail, or otherwise resume work. A compaction in the **same** supervisor session does not require confirmation; if the session identity cannot be established, use the new-session rule.
3. Reconcile with Orca using the saved identifiers. Inspect the supervisor mailbox with `orchestration inbox --terminal run:<run-id>` and the corresponding Task and Worker records. Check the original supervisor's status before attempting a different-session bind. After confirmation, if the previous supervisor is no longer active and Orca allows it, bind to the **existing** Run with `orchestration run-use --id <run-id>`. Do not force takeover, infer exit from silence, or bypass a refusal. Report the blocker when the prior owner is still active, ownership cannot be checked, or binding fails. Update the session reference only after the bind succeeds. If the request did not reach Run creation, resume the recorded pre-dispatch step without binding a Run.
4. Resolve pending or uncertain actions from the recorded target, receipts and Orca state. If an action might already have taken effect, follow the version-matched recovery guide and use only a supported exact replay identifier, never a fresh mutation to see what happens. If the evidence is insufficient, report the uncertainty and leave the action pending. Continue outstanding work or answer the original message ID only once its state is confirmed. Do not create a replacement Run, worktree, or Worker Session as part of recovery. For an authorized follow-up to a settled Task after terminal closure, the [exact OMP transcript procedure](worker-sessions.md#resume-omp-after-terminal-closure) can open a new terminal without replacing the session. Checkpoint the reconciled state before yielding.

## Archive only on request

1. Identify the exact request. It must be `completed` or `closed`, with the outcome recorded and no active assignment, open question, or unresolved action. Check Orca if the request has a Run. Report what is still open instead of archiving, closing, or cancelling on the user's behalf.
2. Check the Request Record and linked Worktree Records for the recorded outcome and any open questions or unresolved actions in prose. After explicit user authorization and this review, run `python3 "$supervisor" orca.archive_request <exact-request-id> --apply` from the Supervisor Checkout. Omit `--apply` for a read-only preview. The command checks the exact request, closed status, Run Tasks, Dispatches and outstanding questions, then moves the whole directory to `archive/<YYYY-MM>/` without replacing an archive. Only `status: archived` means it moved; `blocked` (exit 1) and `unavailable` (exit 2) leave the active request in place. Report the returned `destination`.
3. Use the returned worktree inventory to report what remains. A `present` worktree is not necessarily removable: apply the Worktree Removal preflight before offering it, show blocked worktrees, and report `unverified` entries separately rather than assuming they are gone. Ask which eligible worktrees, if any, the user also wants removed. If none remain, say so. If the request already names worktrees to remove, do not repeat that question; still apply the removal procedure and ask about any newly identified impact. Record any verified removal in the retained Worktree Record without changing its prior history. The archive script never changes Orca state, stops agents, deletes worktrees or branches, or performs an automatic archive or purge.
