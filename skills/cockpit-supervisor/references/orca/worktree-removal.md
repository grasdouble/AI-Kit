# Worktree Removal

Worktree removal is a separate, opt-in action. It removes the selected checkout from Orca and disk. It never authorizes deleting a local branch or the Supervision Memory. Follow the [archive procedure](coordination-memory.md#archive-only-on-request) when the request involves both operations.

## Check the exact target

1. Resolve the Managed Repository and exact local Orca checkout. Never use an ambient workspace, branch name alone, or a guessed path. From the Supervisor Checkout run:

   ```sh
   python3 "$supervisor" orca.worktree.preflight \
     --repo 'ROOT/REPOSITORY' --worktree 'id:<full-worktree-id>'
   ```

   `identity:<key>` is also accepted. This script uses only read operations and never deletes anything. It reports the exact target, branch and tip, locally unconfirmed commits, ignored paths, recorded requests, blockers, and terminal or session closures to confirm. `ready` and `confirmation_required` exit 0 and include an `approval` fingerprint; `blocked` exits 1 and `unavailable` or invalid arguments exit 2. A fingerprint identifies the snapshot; it is not user authorization.
2. The script checks the branch-preservation capability, linked Git checkout, tracked/staged/untracked changes and submodules, recorded requests and their Run activity, and Orca's workspace activity and terminal inventory. Commit evidence is based on local remote-tracking refs, not live remote state. Do not stash, commit, fetch, push, or delete files to change the result.
3. Address the reported confirmations and `manualChecks` before proceeding. In particular, explain that ignored files disappear with the checkout: ordinary ignored caches do not block, but known non-reproducible ignored data requires explicit consent. Git's ignored inventory can group a directory into one entry and does not check the contents of ignored files. Do not infer the contents of open terminals from their titles or assume unrecorded work is disposable.

## Authorize, remove, and verify

1. Require an explicit user request for the exact checkout or an exact selection from the archive follow-up. Do not ask again if that authorization already covers the observed effects. Ask for consent on any newly identified terminal closures, unconfirmed publication of commits, or loss of known important local data. Record the approved `approval` fingerprint with the target and effects.
2. From the Supervisor Checkout, use the execution script with that fingerprint and the same selectors:

   ```sh
   python3 "$supervisor" orca.worktree.remove \
     --repo 'ROOT/REPOSITORY' --worktree 'id:<full-worktree-id>' \
     --approval '<approved-fingerprint>'
   ```

   The script reruns the same preflight and refuses if blocked, unavailable, or if the fingerprint changed. Review the new report before proceeding and obtain consent for any new effects; never substitute the latest fingerprint automatically. The script calls local Orca once, without force or branch deletion. To run repository archive hooks, require explicit user authorization and pass `--run-hooks` to both scripts; never waive hook failure. Do not substitute Git worktree commands or raw filesystem deletion.
3. Only `status: removed` with exit 0 confirms an acknowledged removal, absence from the complete local Orca repository inventory and from disk, and the unchanged local branch tip. Report checkout removal and branch preservation separately. Exit 1 means blocked or changed approval; exit 2 means unavailable or not fully verified. A failed or uncertain attempt includes separate post-checks where possible and any Orca receipt. Reconcile what happened without blindly retrying or claiming success.
4. Record the verified outcome and date, old worktree ID and path, retained branch and tip, and any relevant Orca receipt in the Worktree Record, even when archived. Preserve the old assignments and session references. If the request is reopened, get the user's choice of a replacement worktree instead of recreating the old checkout or automatically attempting to resume a session tied to the removed path.
