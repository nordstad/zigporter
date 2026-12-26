# Replace a device

Move everything that depends on one device over to another device: a plug swapped for a new
one, a device re-paired under another integration, a Tuya plug replaced by a Shelly. It works
for any integration, not only Zigbee.

```bash
zigporter replace-device "Heater plug" "Heater plug (new)"
```

Both arguments are a device name (a partial name works) or a device ID. Pair the new device in
Home Assistant first: the command moves things to a device that already exists.

## What it does

1. **Pairs the entities** of the two devices. Pairing never guesses: an entity is paired only
   when it has exactly one partner, by the first rule that finds one:
    1. the same domain and a shared key (translation key, original name or the tail of the
       `unique_id`);
    2. the same domain and device class (`power`, `temperature`, `battery`);
    3. the only entity left in a domain on each side;
    4. similar entity IDs (a numeric suffix or an area prefix).
2. **Shows the plan** and asks. Nothing is written before you confirm (or pass `--apply`).
3. **Rewrites references** to each old entity, in automations, scripts, scenes, dashboards and
   helpers, so they point at the new entity. A config that mentions several old entities is
   written once.
4. **Copies settings** the old side has and the new side lacks: for the device its name, area and
   labels; for each entity its name, aliases, icon, labels and area. Values already set on the
   new side are kept. Disabled and hidden state is not copied.

The old device is **left alone**. Nothing is renamed, so the new entities keep their IDs.

## Entities with no partner

- In a terminal you are asked, for each one, which new entity replaces it (or to skip it).
- Force a pair with `--map old_entity=new_entity` (repeat it for several pairs). It overrides
  the rules.
- Without a terminal the command **stops** and lists them. Pass `--skip-unmatched` to leave them
  out.

## Options

| Option | Effect |
|---|---|
| `--apply` | Write the changes without asking |
| `--map old=new` | Force a pair (repeatable) |
| `--skip-unmatched` | Without a terminal, leave out old entities that have no partner |
| `--keep-ids` | Give the new entities the old entity IDs (see below) |
| `--remove-old` | Remove the old device at the end. This cannot be undone |
| `--json` | Print the plan as JSON (with `--apply`, the result too). Never prompts |

### Keep the old entity IDs

By default references move and the new entities keep their own IDs. With `--keep-ids` it is the
other way round: each old entity is renamed to `<id>_old` and the new entity takes the old ID, so
nothing that mentions the old ID needs to change (voice assistants, outside systems). The command
refuses when `<id>_old` already exists. Recorder history does not follow either way: Home
Assistant keeps it per entity ID.

## What it does not do

- Move recorder history or long-term statistics.
- Change dashboards or automations stored in YAML. They are listed so you can edit them by hand.
- Rewrite Jinja templates that mention an old entity. They are listed too.

## Undo

Every change is recorded. `zigporter undo` reverses it, including `--keep-ids`. Removing the old
device (`--remove-old`) is the one thing that cannot be undone. See
[History and undo](undo.md).

## For scripts and agents

```bash
zigporter replace-device "Old" "New" --json                 # the plan, read-only
zigporter replace-device "Old" "New" --json --apply         # apply, then print plan and changeset
```

The JSON lists `pairs`, `unmatched_old`, `unmatched_new`, `rewrites`, `entity_settings`,
`device_settings`, `templates_to_review` and `yaml_dashboards`. After `--apply` it also has
`applied`, `changeset` and `warnings`. On an error it prints `{"error": ...}` and exits with 1.
