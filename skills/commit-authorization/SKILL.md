---
name: commit-authorization
description: Require explicit, iteration-scoped user authorization before creating or rewriting Git commits. Use when deciding whether to commit or before any operation that might create or rewrite a commit, including through tools, scripts, subagents, or remote APIs.
---

# Commit authorization

Do not create or rewrite a Git commit unless the user explicitly requests it for the current iteration or explicitly approves a commit-specific question. This rule applies to every tool and delegated workflow, not just `git commit`.

## Decide whether to commit

- A request to implement, fix, test, review, stage, or draft a commit message does not authorize a commit. A general approval such as “looks good” does not authorize one either.
- The availability of a commit tool or repository instructions describing how to commit do not grant authorization.
- If no commit is needed to deliver the request, leave the changes uncommitted. Do not ask for permission as a routine closing step.
- If the requested workflow needs a commit but authorization is absent or ambiguous, ask before proceeding: “May I commit only these changes in this repository for this iteration?” Name the repository and change set. Silence, refusal, or an unclear reply means no commit.

## Scope and expiry

An iteration is the current, bounded change set in the specified repository. Authorization may come in the task request or in a direct reply to the permission question about that same change set.

- Authorization covers one commit unless the user explicitly requests multiple commits for the same iteration. Do not include unrelated changes, even if they are already staged.
- Authorization expires once the approved commit or commits are made, the iteration ends, or the change set expands beyond what was approved. Never reuse it for a follow-up task, a new iteration, or another repository. A standing approval does not replace iteration-specific authorization.
- Permission to create a commit is not permission to amend, rewrite history, or push. Conversely, a request to push or open a pull request does not authorize creating a missing commit.

## After authorization

1. Inspect the relevant staged and unstaged diff. Use the repository's commit tooling, message conventions, and required checks. Preserve unrelated staged and unstaged changes; do not bypass hooks.
2. Commit only the approved changes. Report the commit ID on success. If no commit was made, say so.

Example: “Implement the fix” does not authorize a commit. “Commit this fix” authorizes a commit for that fix only. A later “also update the documentation” starts a new iteration without commit authorization.
