# Set up Cockpit Supervisor

Open this checkout in local Orca and start an OMP Supervisor session there. The skill needs Git with `rev-parse --path-format` support, Python 3.9 or newer on macOS/Linux, and Orca's native orchestration CLI. It has no dependency on another checkout or a Python package install. Registry commands can run independently of Orca.

```sh
supervisor=.agents/skills/cockpit-supervisor/scripts/supervisor.py
python3 "$supervisor" registry add team/service '/absolute/path/to/service-main-checkout'
python3 "$supervisor" registry list
python3 "$supervisor" resolve_repository team/service
```

The registry is `.agents/skills/cockpit-supervisor/.local/projects.local.json`. The skill's `.gitignore` covers its whole `.local/` directory, including the registry lock and memory. Each entry stores a stable `ROOT/REPOSITORY` ID and an absolute canonical main-checkout path. The ID need not match any directory names. `registry add` verifies Git and canonicalizes the path; linked worktrees and duplicate paths or IDs are refused. `resolve_repository` resolves an exact ID or checkout path, or a uniquely matching case-insensitive ID or basename. `registry list` retains missing entries. `registry remove <exact-id>` edits only the registry; to update a moved checkout, remove and re-add the same ID with its corrected path. It does not change any worktree, app registration, or request records. Requests with a checkpointed old checkout path cannot resume against a different checkout automatically.

`registry discover <directory> [<directory> ...]` lists eligible, unmanaged main checkouts directly under explicitly named roots. In Orca, after loading its native CLI guide, `registry import-orca` previews eligible local Git registrations. Add only explicitly approved paths with `registry import-orca --apply <stable-id> <exact-previewed-path>`; repeat `--apply` for multiple entries. This reads from Orca without changing its registrations.

## Preferences

See [the example](../projects.example.json). Add optional `memory_language` (a lowercase two- or three-letter code, `en` by default) for new authored memory prose. Machine fields and existing notes do not change.

A fresh Orca Worker needs a `worker` section. Set `worker.cli` to `omp`, `claude-cli`, or `copilot-cli` and configure the matching block. Keep multiple blocks if desired; only the selected block applies to a fresh Worker Session. This profile never changes the Supervisor's OMP session or the Orca host.

- `omp`: set exactly one of `omp.preset` (configured in the target worktree) or `omp.model` (an exact `provider/model`), and explicitly set `omp.advisor` to `true` or `false`. A fresh Worker requires OMP `autoResume` off.
- `claude-cli`: install and sign in to `claude`; set `worker.claude-cli.model` to an exact model ID.
- `copilot-cli`: install and sign in to Copilot CLI 1.0.117 or newer, ensure `lsof` is available, and set `worker.copilot-cli.model` to an exact model ID. The Worker requires Manual Approval and does not change saved permissions.

Follow-ups normally retain the exact Worker Session and recorded launch profile. Changing the local registry preference selects the profile only for fresh sessions. Missing original settings or evidence block exact resumption; do not choose a replacement automatically.

## Explicit legacy registry import

To copy only the previous repository selection and preferences, supply the old `projects.local.json` file or the directory containing it. Preview, then apply only on approval:

```sh
python3 "$supervisor" registry import-legacy '/path/to/old-registry-or-checkout' --legacy-root '/path/to/legacy/Developments'
python3 "$supervisor" registry import-legacy '/path/to/old-registry-or-checkout' --legacy-root '/path/to/legacy/Developments' --apply
```

`--legacy-root` defaults to `~/Developments` for import only. The command resolves each old `ROOT/REPOSITORY` to a verified main checkout under that directory, stores its canonical absolute path, and copies the memory language and recognized Worker Launch Profile options. Missing or invalid checkouts block import rather than dropping repositories silently. To select a relocated checkout instead, add it explicitly to the new registry. The import creates a new registry only; it will not overwrite an existing one. It reads no request memory, native histories, sessions, worktree records, reservations or credentials and does not mutate the source. Normal operations do not use the legacy paths or checkout.

Start new requests in local Orca. Their records, worktree creation evidence and reservations are kept in `.local/memory/` under the skill; preexisting unassigned worktrees are not eligible for adoption or removal. See [the skill](../SKILL.md#route-the-current-session) before starting or resuming supervision.
