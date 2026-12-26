# zigporter

Rename, replace and migrate Home Assistant entities and devices safely. Every reference in
automations, scripts, scenes, dashboards and helpers is updated, and every change can be undone.

When an entity ID or device changes, Home Assistant does not update what mentions it: automations
break, usually unnoticed until something fails. zigporter finds those references, shows you the
plan, rewrites them in one pass and records everything, so `zigporter undo` can reverse it.

```bash
zigporter audit                                  # broken references right now (read-only)
zigporter replace-device "Old plug" "New plug"   # move everything over to a replacement device
zigporter recreate-entity-ids --area Kitchen     # rename to the IDs HA generates today
zigporter undo                                   # reverse the latest change
```

> **Try it before you run it** — [Interactive demo →](interactive-demo.md) walks through the commands with simulated devices, right in your browser. Coming from 1.x? See [Migrating from 1.x](guide/migrating-from-1x.md).

## Features

<table>
  <thead>
    <tr><th style="white-space: nowrap">Command</th><th>Description</th></tr>
  </thead>
  <tbody>
    <tr><td style="white-space: nowrap"><a href="guide/replace-device/"><code>replace&#x2011;device</code></a></td><td>Move everything that depends on one device to another, for any integration: pairs their entities, rewrites references and copies area, labels, names and aliases; undoable</td></tr>
    <tr><td style="white-space: nowrap"><a href="guide/recreate-entity-ids/"><code>recreate&#x2011;entity&#x2011;ids</code></a></td><td>Rename entities to the IDs HA would generate today (for a device, area or everything) and rewrite every reference; skips renames that would collide; undoable</td></tr>
    <tr><td style="white-space: nowrap"><a href="guide/rename/#rename-an-entity"><code>rename&#x2011;entity</code></a></td><td>Rename a HA entity ID and cascade the change across automations, scripts, scenes, and all Lovelace dashboards</td></tr>
    <tr><td style="white-space: nowrap"><a href="guide/rename/#rename-a-device"><code>rename&#x2011;device</code></a></td><td>Rename any HA device by name and cascade the change to all its entities and references</td></tr>
    <tr><td style="white-space: nowrap"><a href="guide/audit/"><code>audit</code></a></td><td>Find references to entities and devices that no longer exist in automations, scripts, scenes, dashboards and helpers; suggests replacements and <code>--fix</code> applies them; <code>--json</code>, <code>--fail-on-broken</code> for CI; read-only by default</td></tr>
    <tr><td style="white-space: nowrap"><a href="guide/undo/"><code>undo</code></a></td><td>Undo a change zigporter made to Home Assistant (latest by default); skips anything edited since</td></tr>
    <tr><td style="white-space: nowrap"><a href="guide/undo/"><code>history</code></a></td><td>List the changes zigporter has made to Home Assistant (the undo log), newest first</td></tr>
    <tr><td style="white-space: nowrap"><a href="guide/stale/"><code>stale</code></a></td><td>Scan all integrations for offline devices and interactively remove, annotate, or ignore them</td></tr>
    <tr><td style="white-space: nowrap"><a href="guide/migration-wizard/"><code>migrate</code></a></td><td>Interactive wizard: remove from ZHA → factory reset → pair with Z2M → restore names, areas, and entity IDs</td></tr>
    <tr><td style="white-space: nowrap"><a href="guide/fix-device/"><code>fix&#x2011;device</code></a></td><td>Post-migration cleanup: remove stale ZHA device entries, delete their entities, and rename any <code>_2</code>/<code>_3</code> suffixed Z2M entities back to their original IDs</td></tr>
    <tr><td style="white-space: nowrap"><a href="guide/utilities/#list-z2m"><code>list&#x2011;z2m</code></a></td><td>List all devices currently paired with Zigbee2MQTT</td></tr>
    <tr><td style="white-space: nowrap"><a href="guide/utilities/#export"><code>export</code></a></td><td>Snapshot your ZHA device inventory to JSON</td></tr>
    <tr><td style="white-space: nowrap"><a href="guide/utilities/#inspect"><code>inspect</code></a></td><td>Show a device's current state across ZHA, Z2M, and the HA registry</td></tr>
    <tr><td style="white-space: nowrap"><a href="guide/utilities/#check"><code>check</code></a></td><td>Verify HA and Z2M connectivity before making changes</td></tr>
  </tbody>
</table>

## Claude Code skills

If you open the repo in [Claude Code](https://claude.ai/code), additional slash-command
skills are available on top of the CLI:

| Skill | Description |
|---|---|
| [`zigporter`](guide/agent-skill.md) | Drive the `--json` and headless commands safely: audit broken references, replace and rename with every reference updated, offline devices, undo |
| [`/smart-rename`](guide/smart-rename.md) | Audit all Z2M device names against a convention, get AI-suggested corrections, and apply only the ones you approve |

## Related: HACS integration

**[zigporter-ha](https://github.com/nordstad/zigporter-ha)** is the Home Assistant-native companion — a HACS custom integration that renders your Zigbee network map as a live Lovelace card, directly inside your HA dashboard. No terminal required. The `network-map` command moved there in zigporter 2.0.

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=nordstad&repository=zigporter-ha&category=integration)

---

## Installation

**uv / pip (cross-platform)**

```bash
uv tool install zigporter
# or
pip install zigporter
```

**Homebrew (macOS — completions included automatically)**

```zsh
brew tap nordstad/zigporter
brew install zigporter
```

## Quick start

### Migrate ZHA → Zigbee2MQTT

```bash
zigporter setup   # configure credentials once
zigporter check   # verify connectivity
zigporter migrate # start the interactive wizard
```

### Rename an entity

```bash
# Preview what would change
zigporter rename-entity light.old_name light.new_name

# Apply the rename
zigporter rename-entity light.old_name light.new_name --apply
```

### Rename a device

```bash
zigporter rename-device "Old Device Name" "New Device Name" --apply
```

### Find offline devices

```bash
zigporter stale
```

---

See [Installation](getting-started/installation.md) and [Configuration](getting-started/configuration.md) to get set up.
