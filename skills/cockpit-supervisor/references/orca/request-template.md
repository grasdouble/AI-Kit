# Request: <title>

- Request ID: <request-id>
- Status: <in-progress | waiting | blocked | completed | closed>
- Backend: orca
- Supervisor session: <exact Orca session identity, or not yet known>
- Run: <exact Orca Run ID, or not created>
- Updated: <date and time>

## Goal and scope

<User request, expected result, affected repositories, authorized actions, and exclusions.>

## Worktrees and dependencies

| Repository ID | Worktree record | Depends on |
| --- | --- | --- |
| `<root/repository>` | [Worktree](worktrees/<number>-<repo-slug>.md) | <dependency and evidence needed> |

## Shared findings and decisions

<Relevant observed facts with evidence, open hypotheses, and user decisions that apply across the request.>

<Scope and reason for any explicit fresh-session instruction; record whether it applies to all Workers in this request or named repositories only. Preserve previous results when reopening the request.>

## Open questions and pending actions

<Shared questions, answers, and decisions; worktree-specific questions live in their linked records. For each shared or pre-worktree action, record the target, intent, any Orca receipt or recovery ID, and the observed outcome or uncertainty.>

## Next action and outcome

<Next action, who must act, and prerequisites. When finished or explicitly closed, record the outcome delivered to the user and any remaining limitations.>
