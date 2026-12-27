---
name: zigporter
description: >
  Safely find and fix broken references in Home Assistant, rename or replace entities and devices
  with every automation, script, scene, dashboard and helper updated, clean up offline devices,
  and undo what was changed. Use when the user asks about broken or dead entity references, an
  entity or device rename or replacement, entity IDs that no longer match HA's naming, offline
  or stale devices, or wants to undo a zigporter change. Drives the `zigporter` CLI.
---

# zigporter

`zigporter` is a CLI for a running Home Assistant (HA). Its rename and replace commands rewrite
every reference in automations, scripts, scenes, dashboards and helpers, which HA does not do
itself, and every change is recorded so it can be undone. This skill tells an agent how to use
it without surprises.

## Ground rules

1. **Read first, write second.** Run the command without `--apply` (or with `--json`) and show
   the user the plan. Apply only after the user agrees to that plan.
2. **Never write without the user's go-ahead**, and never use `--remove-old` or
   `stale --action remove` without an explicit request: removals cannot be undone.
3. **Never print, log or commit the HA token.** Configuration lives in
   `~/.config/zigporter/.env` (`HA_URL`, `HA_TOKEN`, ...). Do not read that file out loud. If
   zigporter is not configured, tell the user to run `zigporter setup`.
4. **Remember the undo.** After any write, tell the user the changeset ID and that
   `zigporter undo` reverses it.
5. Do not run the interactive wizards (`migrate`, `fix-device`, `setup`): they need a human at
   a terminal.

Check the installation with `zigporter --version` (or `uv run zigporter --help` in the repo) and
connectivity with `zigporter check`.

## Commands an agent can drive

| Task | Command | Output |
|---|---|---|
| Find broken references | `zigporter audit --json` | JSON |
| Fail a CI job on broken references | `zigporter audit --fail-on-broken` | exit code 2 |
| Replace a device with another | `zigporter replace-device <old> <new> --json` | JSON plan |
| Rename entities to HA's current IDs | `zigporter recreate-entity-ids --device <name> --json` | JSON plan |
| Rename one entity | `zigporter rename-entity <old_id> <new_id>` | text plan; needs `--apply` |
| List offline devices | `zigporter stale --json` | JSON |
| Act on an offline device | `zigporter stale <device> --action <a>` | text |
| What depends on a device | `zigporter inspect <device> --json` | JSON |
| All devices | `zigporter list-devices --json` | JSON |
| What zigporter changed | `zigporter history --json` | JSON |
| Reverse a change | `zigporter undo [id] --dry-run`, then `--yes` | text |

Without a terminal, a command that would write refuses unless it is given `--apply` (or
`--yes` for `undo`, `--action` for `stale`). That is the safety net: do not add the flag until
the user has approved.

## Workflows

### Find and fix broken references

```bash
zigporter audit --json
```

Fields: `references_checked`, `broken`, `warnings`, `coverage` and `findings`. A finding has
`status` (`missing` is broken; `disabled` and `orphaned` are warnings), `type` (automation,
script, scene, dashboard, helper), `name`, `path` inside the config, `reference`,
`in_template`, `suggestion` and `similar`.

- Summarise the findings by item, not as a raw list. Mention `coverage`: YAML-defined
  automations and YAML-mode dashboards cannot be read through HA's API and were **not**
  audited, so a clean result covers only what was read.
- A `suggestion` exists only when exactly one existing entity could have replaced a missing
  one. Offer it, never apply it silently. `similar` lists other entities with a similar name:
  hints for the user to check, never to apply without asking.
- `zigporter audit --fix` needs a terminal. For each missing entity it asks: yes or no for a
  single suggestion, or a choice between the suggestion, the similar names and "Skip". It
  changes nothing without an answer and ends with a recap of what it could not change. For an
  agent, the equivalent is `rename-entity` or `replace-device`, or asking the user to run `--fix`.
- IDs quoted inside Jinja templates (`in_template`) are reported but never patched: tell the
  user to edit those by hand.

### Replace a device

```bash
zigporter replace-device "Old plug" "New plug" --json          # plan, read-only
zigporter replace-device "Old plug" "New plug" --json --apply  # after approval
```

The plan has `pairs`, `unmatched_old`, `unmatched_new`, `rewrites`, `entity_settings`,
`device_settings`, `templates_to_review`, `yaml_dashboards` and `not_scanned`. Entities without
a partner stop the run: pair them with `--map old_entity=new_entity` (repeatable) or leave them
with `--skip-unmatched`. `--keep-ids` gives the new entities the old IDs. The old device is left
alone unless `--remove-old` is given (not undoable). After `--apply` the output has `changeset`.

### Rename entities to HA's current naming

```bash
zigporter recreate-entity-ids --area Kitchen --json
zigporter recreate-entity-ids --device "Heater plug" --json --apply
```

A scope is required: `--device`, `--area`, `--entity` or `--all` (repeatable, narrow with
`--domain`, protect IDs with `--exclude <glob>`). About half of all IDs on a typical install
differ from what HA would generate today, and HA does not record IDs the user chose
themselves: **never run `--all` without showing the plan and agreeing an `--exclude` list.**
Skipped renames (a taken ID, a clash, a cycle) are listed with the reason in `skipped`.

### Rename one entity

```bash
zigporter rename-entity light.old light.new          # prints the plan, refuses without a terminal
zigporter rename-entity light.old light.new --apply  # after approval
```

There is no `--json` for this command; read the printed plan. `rename-device` prompts for
entities that do not follow the device name, so leave it to the user at a terminal.

### Offline devices

```bash
zigporter stale --json                      # lists offline devices, durations, dependents
zigporter stale --json --offline-for 14d    # only those offline at least 14 days
zigporter stale "Device name" --action ignore
```

`--action` is one of `ignore`, `suppress`, `mark-stale` (with `--note "..."`), `clear` and
`remove`. Decisions are stored in HA as device labels (`zigporter:*`). `remove` deletes the
device and cannot be undone: show its `dependents` first and ask.

### Undo

```bash
zigporter history --json              # newest first: id, command, status, changes, irreversible
zigporter undo --dry-run              # what would be reversed, changes nothing
zigporter undo <id> --yes             # reverse a specific change, last step first
```

Anything edited in HA since zigporter changed it is skipped unless `--force` is given: report
the skips instead of forcing. Removed devices and deleted entities are recorded as
`irreversible`.

## Limits to tell the user about

- Only what HA's API serves is covered: dashboards in YAML mode and automations, scripts or
  scenes defined in YAML are listed as not scanned, not changed.
- Recorder history is kept per entity ID, so charts start again after a rename.
- Jinja templates that merely mention an ID are listed, not patched.
- There is no Zigbee network map: it moved to the zigporter-ha Home Assistant integration.

## Exit codes

`0` success, `1` the command failed to run or was refused, `2` `audit --fail-on-broken` found
a broken reference.
