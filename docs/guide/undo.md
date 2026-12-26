# History and undo

zigporter records every change it makes to Home Assistant, so you can see what happened and
reverse it.

```bash
zigporter history            # what was changed, newest first
zigporter undo               # undo the latest change
```

## What is recorded

These commands record their changes:

- `rename-entity`, `rename-device`, `replace-device`, `recreate-entity-ids` and `audit --fix`
- `fix-device`
- both directions of the `migrate` wizard (one record per device)

Each record lists the registry renames, device name and area changes, edits to automations,
scripts, scenes, dashboards and helpers, and Zigbee2MQTT renames. They are stored in
`~/.config/zigporter/history/`, one file per run, readable only by you: the files hold full
automation and dashboard configs.

Removing a device or deleting an entity is recorded too, but **cannot be undone**.

## See what was changed

```bash
zigporter history
zigporter history --json     # for scripts
```

Each row has an ID such as `20261226-141500-rename-entity`, the number of changes and a status:

| Status | Meaning |
|---|---|
| `applied` | Nothing has been undone yet |
| `partly-undone` | Some steps were undone; others were skipped or failed |
| `undone` | Everything that can be undone has been |

## Undo a change

```bash
zigporter undo                       # the latest change that is not fully undone
zigporter undo 20261226-141500-rename-entity
zigporter undo --dry-run             # show the plan, change nothing
```

`undo` shows what it will do and asks first. It reverses the steps **last to first**, so a
renamed entity gets its old ID back only after the automations that mention it have been
restored. Use `--yes` to skip the question in scripts.

### Changes made since

Before reversing a step, zigporter compares what Home Assistant holds now with what the command
left behind. If you edited the automation, renamed the device or changed the entity ID again in
the meantime, that step is **skipped and listed**, and everything else is still undone. To
overwrite those steps as well, run `zigporter undo --force`.

A step that is already back to how it was is marked done without being written again.

### If it stops half way

Each finished step is saved. If HA refuses a write or the run is interrupted, the change is
`partly-undone`; run `zigporter undo` again to finish.

## Good to know

- **Zigbee2MQTT renames** are reversed over MQTT. Without a Z2M connection those steps are
  skipped and say why.
- **Dashboards in YAML mode** are not changed by zigporter, so they are neither recorded nor
  undone.
- Home Assistant may store a config slightly differently from how it was sent (key order,
  defaults). If a step is reported as "edited since" and you know it wasn't, `--force` applies it.
