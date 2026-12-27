# Audit broken references

Find references to entities and devices that no longer exist, in automations, scripts, scenes,
dashboards and helpers. After a migration, a removed device or a rename done by hand, a dead
reference only shows when an automation fails at 3 a.m. `zigporter audit` lists them all, and
suggests the likely replacement. It is read-only, unless you ask for `--fix`.

```bash
zigporter audit
```

## What it reports

| Status | Meaning | Counts as |
|---|---|---|
| `missing` | The entity is in no registry and has no state, or the device is not in the device registry | broken |
| `disabled` | The entity exists but is disabled | warning |
| `orphaned` | The entity's state is `restored`: its integration is gone | warning |

Each finding shows the reference, the type and name of the automation, script, scene, dashboard
or helper, and the path inside its config (for example `triggers[1].entity_id`). Home Assistant's
API gives no file or line numbers, so there are none.

An entity that only has a state counts as existing: YAML-defined entities have no registry
entry. Unavailable entities are not reported, because devices go offline all the time (see
[Offline devices](stale.md)).

What counts as a reference:

- an entity ID, as a value or a key; `entity_id` values may list several, separated by commas;
- a `device_id` in a device trigger, condition or action;
- an entity ID quoted in a template function: `states()`, `is_state()`, `state_attr()`,
  `is_state_attr()`, `has_value()`, `state_translated()`. These are marked `(template)`.

Service names such as `light.turn_on`, trigger and condition types, file names and plain text
that merely contains an ID are not references.

## What it did not look at

The last lines say how much was covered:

```text
410 reference(s) checked · 4 broken · 2 warning(s)
33 automation(s)
7 dashboard(s) (5 read, 2 defined in YAML, not audited)
```

Automations, scripts and scenes defined in YAML cannot be read through Home Assistant's API, nor
can dashboards in YAML mode. They are counted and named, never skipped silently. A clean result
covers only what was read.

## Suggested fixes

When **exactly one** existing entity could have replaced a missing one, it is suggested:

- the same ID with a numeric suffix (`light.a` is missing, `light.a_2` exists), or the other way
  round (`device_tracker.phone_2` is missing, `device_tracker.phone` exists);
- the same ID with an area prefix (`sensor.temperature` and `sensor.attic_temperature`).

Disabled and orphaned entities are never suggested. With two candidates there is no suggestion:
nothing is guessed.

When a missing entity has no suggestion, or other entities have a similar name, they are listed
as `similar:` (up to three, best match first): entities of the same domain that share the words
of the missing ID, such as `switch.lego` and `switch.lego_car_lights`. These are hints for you to
check. `--fix` never applies them; edit the reference by hand.

## Fixing by hand

The output ends with what each status means and how to fix it:

- `missing`: nothing with that ID exists. Point the reference at the entity that replaced it, or
  remove it.
- `orphaned`: the integration that created the entity is gone. Re-add it, or remove the reference.
- `disabled`: enable the entity under Settings > Devices & services > Entities, or remove the
  reference.

Automations, scripts and scenes: open the item and use **Edit in YAML**. Dashboards: **Edit**, the
three dots, **Raw configuration editor**. The path in each finding (for example
`views[4].sections[0].cards[2].custom_humidity`) says where in the config to look.

```bash
zigporter audit --fix
```

asks about each suggestion (how many items it changes), then once more before writing. Every
config is written once, and the change is recorded, so `zigporter undo` reverses it
(see [History and undo](undo.md)). `--fix` needs a terminal and cannot be combined with
`--json`. IDs that are only quoted inside a template are listed, not patched: edit those by hand.

## For scripts and CI

```bash
zigporter audit --json
zigporter audit --fail-on-broken     # exit code 2 when a reference is missing
zigporter audit --fail-on-broken --include-warnings
```

The JSON has `references_checked`, `broken`, `warnings`, `coverage` and `findings`; each finding
has `status`, `type`, `name`, `id`, `path`, `reference_kind`, `reference`, `in_template`,
`suggestion` and `similar`. Exit code 1 means the command failed to run; 2 means `--fail-on-broken` found
something. `--include-warnings` adds disabled and orphaned references to what fails.
