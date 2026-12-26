# Migrating from 1.x

zigporter 2.0 changes what the tool is for: safe rename and replace for Home Assistant (HA), with
every reference updated and every change undoable. The Zigbee migration wizards are still here.
This page lists what changed and what to check after upgrading.

## What is gone

- **`network-map`** (the command, the SVG output, the `--warn-lqi` and `--critical-lqi` options).
  The network map now lives in the
  [Zigporter Home Assistant integration](https://github.com/nordstad/zigporter-ha), which shows it
  as a live Lovelace card. Scripts that call `zigporter network-map` fail with "No such command".
- The `Z2M_NETWORK_MAP_TIMEOUT` environment variable, which only `network-map` used.

Nothing else was removed: `migrate`, `fix-device`, `export`, `export-z2m`, `list-z2m`, `inspect`,
`rename-entity`, `rename-device`, `stale` and `check` work as before.

## What is new

| Command | What it does |
|---|---|
| [`audit`](audit.md) | Finds references to entities and devices that do not exist; `--fix` applies suggestions |
| [`replace-device`](replace-device.md) | Moves everything that depends on one device to another, for any integration |
| [`recreate-entity-ids`](recreate-entity-ids.md) | Renames entities to the IDs HA would generate today, with every reference |
| [`history` and `undo`](undo.md) | List and reverse what zigporter changed |
| [Agent skill](agent-skill.md) | Lets an AI agent drive the `--json` and headless commands safely |

## Check your instance after upgrading

**Run `zigporter audit`.** Before 2.0, on Home Assistant 2026.12, the rename commands never saw
automations, scripts or scenes: HA no longer offers the WebSocket commands zigporter used for
them, and the error was swallowed. Dashboards and helpers were updated, but automations, scripts
and scenes that mentioned a renamed entity were **not**. This affected `rename-entity`,
`rename-device`, `stale` (the list of dependents), `inspect`, `export` and the migrate report.
2.0 reads and writes them over the REST API and says how many items it could not read.

If you renamed entities or devices with 1.x, `audit` lists the references that point to IDs that
no longer exist. Where exactly one existing entity could have replaced a missing one it suggests
it, and `zigporter audit --fix` applies the suggestions you accept.

Items defined in YAML cannot be read through HA's API. They were never covered, and 2.0 now
lists them as "not scanned" in the plans and in `audit` instead of skipping them silently.

## Behaviour changes

- **Everything is recorded.** `rename-entity`, `rename-device`, `replace-device`,
  `recreate-entity-ids`, `audit --fix`, `fix-device` and both migrate wizards write a record to
  `~/.config/zigporter/history/`. The files hold full copies of the configs that were changed, so
  they are readable only by you. See [History and undo](undo.md).
- **`stale` stores decisions in HA.** Ignore, suppress and mark-stale decisions are saved as device
  labels (`zigporter:ignored`, `zigporter:suppressed`, `zigporter:stale`), so they show in the HA UI
  and follow you across machines. Decisions saved in `~/.config/zigporter/stale.json` are written to
  HA once, on the first interactive run; notes and first-seen times stay in that file.
- **The plans can say "not scanned".** `rename-entity`, `replace-device` and `recreate-entity-ids`
  print a note when some automations, scripts or scenes could not be read, and `--json` has a
  `not_scanned` field.

## Coming later

The migration wizards still re-pair every device. A version that keeps your Zigbee network (you
restore the coordinator with existing tools, and zigporter then matches the devices by IEEE
address and runs `replace-device` for each) is planned for a later release; see
[#227](https://github.com/nordstad/zigporter/issues/227).
