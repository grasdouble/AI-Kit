# Cockpit Supervisor

This context defines the roles, local repository selection, and ownership of delegated project work.

## Language

**Supervisor**: The agent accountable for the request, its delegation, decisions, and reported evidence. The Supervisor does not execute project assignments.

**Worker**: The agent that executes a project assignment in an Assigned Worktree under Orca supervision.

**Worker Session**: The native conversation that a Worker uses to carry out an assignment. A worktree or Run may host multiple Worker Sessions without sharing their conversation histories.

**Worker Launch Profile**: The selected Orca Worker CLI and its options for a new Worker Session. An existing Worker Session retains its original profile for continuation.

**Supervisor Checkout**: The local checkout where the skill, Managed Repository registry and Supervision Memory live. It is not a target worktree.

**Managed Repository**: A local Git repository explicitly selected for supervision and identified by a stable ID and its main checkout.

**Assigned Worktree**: A checkout created by the skill and exclusively reserved to a request in a Managed Repository. Only that request may continue work in it.

**Supervision Memory**: The local collection of records holding the request's scope, decisions, questions, evidence and worktree assignments, separate from Orca's native state.

**Request Record**: The record that identifies one request, its Supervisor, and its cross-repository decisions and worktrees.

**Worktree Record**: The record of an individual worktree's assignment, discoveries, and evidence within a request.

**Follow-up**: Work that extends the same request and relies on its previous decisions or results.

**Request Archive**: The retained records of a completed or closed request. Archiving does not remove a worktree or end its sessions.

**Worktree Removal**: A separately authorized operation that removes one checkout while preserving its branch and request history.
