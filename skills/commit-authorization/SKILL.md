---
name: commit-authorization
description: Require explicit, iteration-scoped user authorization before creating or rewriting Git commits. Use when deciding whether to commit or before any operation that might create or rewrite a commit, including through tools, scripts, subagents, or remote APIs.
---

# Commit authorization

Do not create or rewrite a Git commit unless the user explicitly authorizes it for the current iteration. Authorization may be a request, permission to commit at the agent's discretion, or approval in reply to a commit-specific question. This rule applies to every tool and delegated workflow, not just `git commit`.

## Decide whether to commit

- A request to implement, fix, test, review, stage, or draft a commit message does not authorize a commit. A general approval such as “looks good” does not authorize one either.
- The availability of a commit tool or repository instructions describing how to commit do not grant authorization.
- If no commit is needed to deliver the request, leave the changes uncommitted. Do not ask for permission as a routine closing step.
- If the requested workflow needs a commit but authorization is absent or ambiguous, ask before proceeding. Name the repository, the change set, and whether you are asking to make one commit or to split the work into multiple commits. Silence, refusal, or an unclear reply means no commit.

## Scope and expiry

An iteration is the current, bounded change set in the specified repository. Authorization may come in the task request or in a direct reply to the permission question about that same change set.

- Authorization to commit covers one commit unless the user explicitly requests or permits multiple commits for the same iteration. If the user permits a split without specifying a count or grouping, choose coherent commits and their order. Do not ask again for each commit within the approved scope. Respect any count or grouping the user specifies.
- Authorization expires when the approved commit or series is complete, the iteration ends, or the change set expands beyond what was approved. Never reuse it for a follow-up task, a new iteration, or another repository. A standing approval does not replace iteration-specific authorization.
- Permission to create a commit is not permission to amend, rewrite history, or push. Conversely, a request to push or open a pull request does not authorize creating a missing commit.

## After authorization

1. Inspect the relevant staged and unstaged diff. Use the repository's commit tooling, message conventions, and required checks. Preserve unrelated staged and unstaged changes; do not bypass hooks.
2. Commit only the approved changes. In a series, keep each commit focused on one coherent change. Leave unrelated changes out, even if they are already staged. Report the ID of each commit created. If no commit was made, say so.

Examples:

- “Implement the fix” does not authorize a commit.
- “Commit this fix” authorizes one commit for that fix only.
- “Commit this fix; split it into multiple commits if useful” lets the agent choose one commit or a coherent series for that fix, without further approval.
- A later “also update the documentation” starts a new iteration without commit authorization.
