# Undo log design (#227)

Status: implemented (`history` and `undo` shipped; see the delivery list below). Every command that changes Home Assistant should write a
changeset first, so `zigporter undo` can put the instance back. The other 2.0.0
features (`replace-device`, `recreate-entity-ids`, the new `migrate`) build on it.

## What gets recorded

One changeset per command run, stored as JSON in
`~/.config/zigporter/history/<id>.json`. The id is sortable, for example
`20261226-141500-rename-entity`. A changeset has a command, a description, a
timestamp, a status (`applied`, `partly-undone`, `undone`) and an ordered list
of operations.

Each operation holds enough to reverse it:

| Operation | Records | Undo |
|---|---|---|
| `entity_id` | old and new entity ID | rename new → old |
| `device_name` | device ID, name before and after (`null` = no user name) | set the name back |
| `device_area` | device ID, area before and after | set the area back |
| `config_write` | context (automation, script, scene, dashboard, helper), item ID, full config before and after | write the old config |
| `z2m_name` | Z2M friendly name before and after | rename back over MQTT |
| `irreversible` | what happened (device removed, device paired) | nothing; reported only |

Where the "before" comes from matters. A `config_write` reads the item from HA
immediately before writing it, not from the plan's earlier snapshot, which may
be stale by the time the user confirms.

## How commands record

Commands stop calling the write methods of `HAClient` directly. They call a
small `Journal` object that has the same operations, and each one does:

1. read the current value from HA (where the operation needs one),
2. write the change,
3. append the operation to the changeset file on disk.

The file is written after every operation, so a crash or Ctrl-C part-way
through still leaves a changeset that `undo` can reverse. The call sites are
few: `execute_rename` and `execute_device_rename`, `apply_location_update`,
`fix_device`, and the area and entity-ID steps of both migrate flows.

## `history` and `undo`

- `zigporter history` lists changesets (id, time, command, number of changes,
  status). `--json` for scripts.
- `zigporter undo [id]` reverses the latest applied changeset by default. It
  shows what it will change and asks first (`--yes` skips the question).
  `--dry-run` only shows the plan.
- Operations are reversed last to first. Each is marked in the file as it
  completes, so an interrupted undo can be run again.
- **Drift check:** before reversing an operation, compare HA's current value
  with the recorded "after". If someone changed it since, skip that operation,
  say so, and continue. `--force` overwrites anyway.
- Irreversible operations are listed. Undo still reverses the rest and the
  changeset becomes `partly-undone`.

## What "identical" means

HA may normalise stored configs (key order, defaults), so byte equality of
files on disk is not the test. The test is equality of what the HA API
returns: tests run against a fake HA that holds registries, automations,
scripts, scenes, dashboards and helper options, and assert that the full state
after rename → undo equals the state before. This is the done-when in #227.

## Known limits

- Jinja templates that mention the old ID are not rewritten today, so they are
  not recorded either.
- YAML-mode dashboards and YAML-defined automations are not scanned or changed.
- Removing a device and pairing cannot be undone. They are recorded so the
  history is complete.

## Delivery in small PRs

1. Models, `Journal` and file storage, with tests. No behaviour change yet.
2. `rename-entity` through the journal, and `history`.
3. `rename-device`, `fix-device` and the migrate area and ID steps.
4. `undo`, including the drift check and the round-trip tests.
5. Docs and the `/update-demo` demo.

## Questions

- **Retention:** keep every changeset, or the last 50? Proposal: keep all (they
  are small) and add `history --prune` later if needed.
- **Location:** `~/.config/zigporter/history/` next to the other state files.
  Changesets contain full automation and dashboard configs, which may include
  names and addresses, so the directory would be created with `0700` permissions.
- **Confirmation:** should `undo` ask by default, or only with `--confirm`?
  Proposal: ask by default, as `rename` does.
