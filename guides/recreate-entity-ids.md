# recreate-entity-ids design (#227)

Status: proposal. `zigporter recreate-entity-ids` renames entities to the IDs Home Assistant
would generate today, and rewrites every reference on the way. It is the reference-safe
version of HA's own "Recreate entity IDs" action, which renames the registry entry and nothing
else: automations, scripts, scenes, dashboards and helpers keep pointing at the old IDs and
break. Every change goes through the journal (`guides/undo-log.md`), so `zigporter undo`
reverses it.

## Why it is needed

Newer HA versions put the area (and more) into generated entity IDs, so most old entities
no longer match what HA would create today. Anyone who wants consistent IDs, or who reached
`_2`/`_3` suffixes after re-pairing, has to rename by hand. On one real instance about half of
all entity IDs (around 1,000 of 2,300) differed from HA's suggestion, so the tool has to be
safe at that scale, not just for one device.

## What HA offers

`config/entity_registry/get_automatic_entity_ids` takes `entity_ids` and returns a map
`current → suggested`. It was checked read-only against a live HA:

- an entity whose ID is already right maps to itself;
- there were no null values and no missing keys for a full registry;
- the suggestions are computed independently, so two entities could be given the same ID, or
  an ID that another entity still holds. The reply does not say. The plan has to check.

## Steps, in order

1. **Choose the scope** (below) and fetch the suggestions for it.
2. **Build the plan:** keep the entities whose suggestion differs, then check conflicts.
3. **Show the plan** and ask. Nothing is written before this. A dry run is the default, as with
   `rename-entity`.
4. **Rename** each entity through the journal, in an order that never needs a name that is
   taken.
5. **Rewrite references** once per config (below), through the journal.

## Scope

One of these is required; the command never defaults to everything:

- `--device <name>`: the entities of one device (repeatable).
- `--area <name>`: the entities in an area, directly or through their device.
- `--entity <id>`: single entities (repeatable).
- `--all`: every entity in the registry.

`--domain sensor` narrows any of them. `--exclude <glob>` (repeatable) removes entities by ID,
for IDs you chose on purpose: HA does not record that an ID was customised, so the tool cannot
tell, and the plan lists every change so you can see it before anything is written.

## Conflicts

The plan checks the whole set of renames together:

- **Target held by an entity that is not being renamed:** the rename is dropped and listed
  ("`sensor.x` wanted `sensor.y`, held by `sensor.y`").
- **Two entities want the same ID:** neither is renamed and both are listed.
- **Chains** (`a → b` while `b → c`): renames whose target is free go first; the rest follow
  once their target has been freed. The order is part of the plan.
- **Cycles** (`a → b`, `b → a`): skipped and listed. They are rare, and a temporary name would
  put an ID in the history that never existed.

Nothing is guessed: a dropped rename is reported, never forced.

## References at scale

`rename-entity` scans every config once per entity. For 1,000 entities that is 1,000 scans of
every automation and dashboard. This command scans each config **once** for all IDs in the map
and rewrites it **once** with every replacement, the same way `replace-device` merges per config.
A config that mentions twenty renamed entities is written once, not twenty times, so it never
ends up half-updated. Jinja templates and YAML-mode dashboards that mention a renamed ID are
listed, not patched, as in `rename-entity`.

## Undo

Each entity rename and each config write is one journal operation. `zigporter undo` reverses
them last to first, including chains (the drift check already simulates reversals, see #251).
One run with `--all` can hold about 1,000 renames plus the config writes; the journal rewrites
its file after each operation, so the delivery PR for the command measures that and batches the
writes if it is slow.

## What it will not do

- Move recorder history: HA keeps it per entity ID, so charts restart under the new ID.
- Change YAML-mode dashboards or YAML-defined automations (same limit as `rename-entity`).
- Rewrite Jinja templates that mention a renamed entity; they are listed.
- Rename entities that are not in the registry (no `unique_id`).

## Delivery in small PRs

1. `HAClient.get_automatic_entity_ids` and the scope selection (pure function, tests).
2. The planner: conflicts, ordering and the single-pass reference scan, with tests that
   include a chain, a cycle and a taken target.
3. Apply through the journal, round-trip test with `undo`, and a check of the journal's cost for
   about 1,000 operations.
4. The command: `--device/--area/--entity/--all`, `--domain`, `--exclude`, `--apply`, `--json`.
5. Docs and demo.

## Questions

- **Scope:** require an explicit scope and allow `--all` (proposed), or leave `--all` out and
  make people go area by area?
- **Customised IDs:** `--exclude <glob>` is the only protection (proposed). Is that enough, or
  should entities whose ID no longer matches their device name be skipped unless `--include-custom`
  is given? That needs a guess about what "customised" means, so it is not proposed.
- **Chains and cycles:** do chains in order and skip cycles (proposed), or use a temporary name
  for cycles?
- **Disabled entities:** include them (proposed, their IDs may still be referenced) or leave
  them out?
