# audit design (#227)

Status: proposal. `zigporter audit` finds references to things that no longer exist, in
automations, scripts, scenes, dashboards and helpers, and (later) helps fix them. It is
read-only. After a migration, a device removal or a rename done by hand, dead references only
show up when an automation fails at 3 a.m. One command should list them all. This covers #16.

## Prerequisite: reading and writing automations, scripts and scenes

Checked against a live HA (2026.12.3), read-only: `config/automation/list`, `config/script/list`
and `config/scene/list` are **unknown commands**, and so are `config/{automation,script,scene}/update`
that the client uses to write. `HAClient.get_automation_configs` (and the script and scene
versions) catch the error and return `[]`, so every command that scans for references
(`rename-entity`, `rename-device`, `replace-device`, `recreate-entity-ids`) currently sees no
automations, scripts or scenes at all, without saying so. Dashboards and helpers work.

What does work:

- `GET /api/config/automation/config/<id>`, `/api/config/script/config/<object_id>` and
  `/api/config/scene/config/<id>` return the config (the ID is the `id` attribute of the
  `automation.*` and `scene.*` states, and the object ID of `script.*`);
- the matching `POST` writes it (the HA frontend uses these). Not tried: writing needs the
  user's go-ahead.

An audit that cannot see automations is useless, so the fix comes first, as its own PR and issue:
list the items from the states, read each with REST (in parallel), write with REST, and report
**coverage**: configs that cannot be read (YAML-defined automations return 404) are counted and
named, never silently skipped. The audit prints the same coverage line.

## What counts as a reference

Walking each config once, a string is a reference when it is exactly `domain.object_id`, as a
value or a dict key, and `domain` is an entity domain that exists in this HA. Three kinds:

| Kind | Checked against |
|---|---|
| `entity_id` | entity registry and the states |
| `device_id` (device triggers, conditions, actions) | device registry |
| entity IDs quoted in template functions such as `states('x')`, `is_state('x', …)`, `state_attr('x', …)` | as `entity_id`, marked `in_template` |

Measured on one real instance, 135 configs held about 200 distinct entity IDs; 185 were in the
registry, 9 existed only as states (YAML-defined, not in the registry) and 3 were unknown. So:

- **Existing means registry *or* states.** An ID that only exists as a state is not broken.
- **Service names are not entities.** `light.turn_on` looks like an entity ID. Values under the
  keys `action` and `service` are skipped, and so is anything found in HA's service list.
- Text that merely contains an ID (a description, a message) is not a reference. Only the quoted
  first argument of the template functions above is, and those are marked so the user can tell.

## What it reports

For each reference that does not resolve:

| Class | Meaning | Severity |
|---|---|---|
| `missing` | In no registry and no state | broken |
| `disabled` | Entity exists but is disabled | warning |
| `orphaned` | State is `restored` (its integration is gone) | warning |

Unavailable entities are **not** reported: devices go offline all the time, and `zigporter stale`
covers that.

Output: one row per reference, with the item type and name, the path inside the config (for
example `triggers[1].entity_id`), the ID, the class and, once suggestions exist, a candidate.
HA's API gives no file or line numbers, so there is no `--config-dir` or line column as proposed
in #16: zigporter runs on your computer, not on the HA host, and reads what HA serves.

A coverage line says what was and was not looked at: `33 automations (30 read, 3 YAML-defined,
not audited)`, and the same for scripts, scenes and dashboards (YAML-mode dashboards are listed).

## Options and exit codes

- `--json` prints everything (the project's flag; #16 called it `--format json`).
- `--fail-on-broken` exits with **2** when a `missing` reference exists. Exit code 1 stays "the
  command failed to run", so CI can tell the two apart.
- `--include-warnings` adds `disabled` and `orphaned` to the failure condition.

## Suggested fixes

A `missing` ID often has an obvious successor: the same ID with a numeric suffix (`_2`) after a
re-pair, the same object with an area prefix, or the entity that took its place after a
replace-device. The suggestions reuse the matching rules of `entity_matching.py`, and a
suggestion is made only when **exactly one** candidate exists: nothing is guessed.

`audit --fix` walks the missing references interactively. A reference with one suggestion is a
yes/no question. A reference with similar names is a choice between the suggestion (listed first,
marked "suggested"), the similar names and "Skip" as the last option; nothing is replaced unless
you pick it. The accepted ones are applied with the mapping-based rewrite from
`recreate-entity-ids` (every config written once, through the journal, so `zigporter undo`
reverses it). It ends with a recap of the findings it did not change (template IDs, warnings,
references you skipped). Without a terminal it does nothing.

## What it will not do

- Read YAML files on disk or automations defined in YAML.
- Judge whether a reference makes sense (the right entity, the wrong state).
- Check text that is not a reference, or templates beyond the functions listed.
- Change anything, except through `--fix` after a confirmation.

## Delivery in small PRs

0. **Prerequisite (own issue):** read and write automations, scripts and scenes through REST,
   with coverage; tests with mocked HTTP. With the user's go-ahead, verify the write path with a
   no-op write of one automation.
1. Reference extraction: a pure function from a config to references (kind, ID, path,
   in-template), with the service exclusion, tested on fixtures that include service names, text
   and templates.
2. The auditor: classify references against the registries and states, produce the result and
   the coverage numbers.
3. The command: table and `--json`, `--fail-on-broken`, `--include-warnings`.
4. Suggestions and `--fix`.
5. Docs and demo.

## Questions

- **Order:** fix reading and writing first, as its own PR (proposed), then the audit? Without it
  the audit, and the four commands above, do not see automations.
- **Reference kinds:** entity IDs and device IDs, plus quoted IDs in template functions
  (proposed). Add `area_id` and `floor_id` later?
- **Warnings:** report `disabled` and `orphaned` as warnings, and leave unavailable entities
  out (proposed)?
- **Line numbers and `--config-dir`:** dropped for the reason above (proposed). OK?
- **`--fix`:** a separate, later PR, interactive only (proposed), or leave fixing to the existing
  commands?
