# replace-device design (#227)

Status: proposal. `zigporter replace-device <old> <new>` moves everything that depends on one
device over to another device, for any integration. Typical uses: a Zigbee plug swapped for a
new one, a ZHA device re-paired in Zigbee2MQTT, a Tuya plug replaced by a Shelly. Every change
goes through the journal (`guides/undo-log.md`), so `zigporter undo` reverses it.

## The problem

The new device has its own entities with their own IDs. Everything that mentioned the old
entities (automations, scripts, scenes, dashboards, helpers) must now mention the new ones, and
the new device should inherit the old one's area, labels and names.

## Steps, in order

1. **Match entities** (below). The result is a list of `old entity → new entity` pairs, plus
   whatever is left over on either side.
2. **Show the plan** and ask. Nothing is written before this.
3. **Rewrite references.** For every pair, the existing cascade engine rewrites the old ID to
   the new one in automations, scripts, scenes, dashboards and helper options. Unlike
   `rename-entity` no entity is renamed, so the plan builder gets a mode that allows the new ID
   to exist already and leaves out the registry step.
4. **Move settings** from the old device and its entities to the new ones:
   - device: area, labels, the name you gave it;
   - entity: the name you gave it, aliases, icon, labels, area.
   Existing values on the new side are kept unless the old side has one and the new has none.
5. **Old device.** Left alone by default, and the output says so. `--remove-old` deletes it at
   the end; that is recorded as irreversible.

## Matching entities

Pure function, no HA calls, so it is easy to test. For each old entity, find at most one new
entity, using the first rule that gives exactly one candidate:

1. **Same domain and the same key.** The key is the tail of the `unique_id` after the device
   part (`…-temperature`, `…_battery`), or the `translation_key`, or the original name.
2. **Same domain and device class** (`temperature`, `battery`, `power`).
3. **Same domain and only one left** on each side.
4. **Entity ID similarity**: the numeric-suffix and area-prefix rules from
   `entity_matching.py`.

A pair is never guessed: when a rule gives two candidates, both entities go to "left over".
Left-over entities are handled interactively (pick a partner or skip) or with
`--map old_entity=new_entity`. Without a terminal, left-over entities make the command stop
and list them, unless `--skip-unmatched` is given.

## Keeping the old entity IDs (`--keep-ids`)

Some people want the **new** entities to carry the **old** IDs, so nothing needs rewriting
(history charts, voice assistants, outside systems). With `--keep-ids` step 3 is replaced by:
the old entities are renamed out of the way (`light.kitchen` → `light.kitchen_old`), then the
new entities take the old IDs. All of it is journaled. Recorder history does not follow either
way: Home Assistant keeps it per entity ID.

## What it will not do

- Move recorder history or long-term statistics.
- Change YAML-mode dashboards or YAML-defined automations (same limit as `rename-entity`).
- Rewrite Jinja templates that mention an old entity; they are listed, as with `rename-entity`.

## Delivery in small PRs

1. HA client methods for entity settings and device labels, matching journal operations and
   their undo (so that step 4 is reversible).
2. The matching function with tests: a Zigbee fixture (ZHA ↔ Z2M) and one that is not Zigbee.
3. Plan and apply: rewrite references through the cascade without the registry step, move
   settings, round-trip test with `undo`.
4. The command: interactive fixes, `--apply`, `--map`, `--skip-unmatched`, `--keep-ids`,
   `--remove-old`, JSON output of the plan.
5. Docs and demo.

## Questions

- **Default for entity IDs:** rewrite references and keep the new IDs (proposed), or make the
  new entities take the old IDs? The second needs `--keep-ids` in the proposal because it renames
  entities twice and is harder to read in the history.
- **Old device:** leave it alone by default (proposed) or remove it?
- **Settings that move:** is the list in step 4 right? Disabled/hidden state is not copied,
  because the new entities' defaults are usually what you want.
- **Unmatched entities without a terminal:** stop (proposed) or skip with a warning?
