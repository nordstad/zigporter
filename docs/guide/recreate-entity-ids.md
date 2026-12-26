# Recreate entity IDs

Rename entities to the IDs Home Assistant would generate for them today, and update every
reference. Newer Home Assistant versions put the area into generated IDs, so many older entities
no longer match. HA has its own "Recreate entity IDs" action, but it renames only the registry
entry: automations, scripts, scenes and dashboards keep the old IDs and break. This command
rewrites them too.

```bash
zigporter recreate-entity-ids --device "Heater plug"
```

## Choose what to rename

A scope is required; the command never defaults to everything.

| Option | Selects |
|---|---|
| `--device <name>` | The entities of a device (name, partial name or ID; repeatable) |
| `--area <name>` | The entities in an area, through the entity or its device (repeatable) |
| `--entity <id>` | A single entity (repeatable) |
| `--all` | Every entity in the registry |
| `--domain <domain>` | Narrow the scope to a domain such as `sensor` (repeatable) |
| `--exclude <glob>` | Leave out entity IDs matching the pattern, e.g. `sensor.*_energy` (repeatable) |

Scopes add up. Disabled entities are included, because their IDs may still be referenced.

!!! warning "IDs you chose yourself"
    HA does not record that an entity ID was customised, so this command replaces those too.
    Read the plan before applying and use `--exclude` for IDs you want to keep. On a typical
    installation about half of all entity IDs differ from what HA would generate today.

## What it does

1. Asks HA for the ID it would generate for each entity in scope.
2. Shows the plan and asks. Nothing is written before you confirm or pass `--apply`.
3. Renames the entities.
4. Rewrites the references in automations, scripts, scenes, dashboards and helpers. Each
   config is read and written **once**, with every replacement, so a config that mentions twenty
   renamed entities is never left half-updated.

The screen shows the first 25 renames; `--json` has all of them.

## Renames that are skipped

The plan checks all renames together. These are skipped and listed with the reason, never
forced:

- an entity whose new ID is held by an entity that is not being renamed;
- two entities that would get the same new ID;
- cycles (`a → b` with `b → a`).

A chain (`a → b` with `b → c`) is fine: `b` is renamed first.

## Not changed

- Recorder history: HA keeps it per entity ID, so charts start again under the new ID.
- Dashboards and automations stored in YAML. They are listed so you can edit them by hand.
- Jinja templates that mention a renamed entity. They are listed too.

## Undo

Every rename and every config change is recorded. `zigporter undo` reverses them last to first.
See [History and undo](undo.md).

## For scripts and agents

```bash
zigporter recreate-entity-ids --area Kitchen --json            # the plan, read-only
zigporter recreate-entity-ids --area Kitchen --json --apply    # apply, then print plan and changeset
```

The JSON lists `renames`, `skipped`, `unchanged`, `rewrites`, `templates_to_review` and
`yaml_dashboards`. After `--apply` it also has `applied`, `changeset` and `warnings`. An error
prints `{"error": ...}` and exits with 1. Without a terminal the command refuses to write unless
`--apply` is given.
