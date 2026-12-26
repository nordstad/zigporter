<div align="center">
  <img src="https://raw.githubusercontent.com/nordstad/zigporter/main/docs/assets/mesh_house_pulse_256.gif" alt="zigporter" width="128">
  <h1>Zigporter CLI</h1>
  <a href="https://github.com/nordstad/zigporter/actions/workflows/ci.yml"><img src="https://github.com/nordstad/zigporter/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://codecov.io/gh/nordstad/zigporter"><img src="https://codecov.io/gh/nordstad/zigporter/branch/main/graph/badge.svg" alt="codecov"></a>
  <a href="https://nordstad.github.io/zigporter"><img src="https://img.shields.io/badge/docs-zensical-blue" alt="Documentation"></a>
  <a href="https://pypi.org/project/zigporter/"><img src="https://img.shields.io/pypi/v/zigporter?label=PyPI" alt="PyPI - Version"></a>
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/python-3.12+-blue.svg" alt="Python 3.12+"></a>
  <a href="https://opensource.org/licenses/MIT"><img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="License: MIT"></a>
  <a href="https://pepy.tech/projects/zigporter"><img src="https://static.pepy.tech/personalized-badge/zigporter?period=total&units=INTERNATIONAL_SYSTEM&left_color=BLACK&right_color=GREEN&left_text=downloads" alt="PyPI Downloads"></a>
  <a href="https://github.com/nordstad/homebrew-zigporter"><img src="https://img.shields.io/badge/homebrew-tap-orange?logo=homebrew" alt="Homebrew"></a>
  <p>Manage your Home Assistant Zigbee network from the terminal.<br>Migrate ZHA ↔ Z2M (both directions), cascade-rename entities and devices, and map your mesh.</p>
</div>

## Features

**[Interactive Demo →](https://nordstad.github.io/zigporter/interactive-demo/)** — see every command in action before installing.

**[Network map example →](https://nordstad.github.io/zigporter/guide/network-map/#svg-export-example)** — radial SVG diagram of your Zigbee mesh with LQI-coloured edges and per-device signal badges.

<table>
  <thead>
    <tr><th>Command</th><th>Description</th></tr>
  </thead>
  <tbody>
    <tr><td nowrap><code>migrate</code></td><td>Interactive wizard (ZHA → Z2M): remove from ZHA → factory reset → pair with Z2M → restore names, areas, and entity IDs</td></tr>
    <tr><td nowrap><code>migrate&nbsp;--direction&nbsp;z2m-to-zha</code></td><td>Interactive wizard (Z2M → ZHA): remove from Z2M → factory reset → pair with ZHA → restore names, areas, and entity IDs</td></tr>
    <tr><td nowrap><code>rename&#x2011;entity</code></td><td>Rename a HA entity ID and cascade the change across automations, scripts, scenes, and all Lovelace dashboards</td></tr>
    <tr><td nowrap><code>rename&#x2011;device</code></td><td>Rename any HA device by name and cascade the change to all its entities and references</td></tr>
    <tr><td nowrap><code>replace&#x2011;device</code></td><td>Move everything that depends on one device to another, for any integration: pairs their entities, rewrites references in automations, scripts, scenes, dashboards and helpers, and copies area, labels, names and aliases; <code>--keep-ids</code>, <code>--map</code>, <code>--json</code>; undoable</td></tr>
    <tr><td nowrap><code>recreate&#x2011;entity&#x2011;ids</code></td><td>Rename entities to the IDs HA would generate today (for a device, area or everything) and rewrite every reference, which HA's own action does not; skips renames that would collide; <code>--exclude</code>, <code>--json</code>; undoable</td></tr>
    <tr><td nowrap><code>audit</code></td><td>Find references to entities and devices that no longer exist in automations, scripts, scenes, dashboards and helpers; suggests replacements and <code>--fix</code> applies them; <code>--json</code>, <code>--fail-on-broken</code> for CI; read-only by default</td></tr>
    <tr><td nowrap><code>check</code></td><td>Verify HA and Z2M connectivity before making changes</td></tr>
    <tr><td nowrap><code>inspect</code></td><td>Show a device's current state across ZHA, Z2M, and the HA registry</td></tr>
    <tr><td nowrap><code>export</code></td><td>Snapshot your ZHA device inventory to JSON</td></tr>
    <tr><td nowrap><code>list&#x2011;z2m</code></td><td>List all devices currently paired with Zigbee2MQTT</td></tr>
    <tr><td nowrap><code>fix&#x2011;device</code></td><td>Post-migration cleanup: remove stale ZHA device entries, delete their entities, and rename any <code>_2</code>/<code>_3</code> suffixed Z2M entities back to their original IDs</td></tr>
    <tr><td nowrap><code>history</code></td><td>List the changes zigporter has made to Home Assistant (the undo log), newest first; <code>--json</code> for scripts</td></tr>
    <tr><td nowrap><code>undo</code></td><td>Undo a change zigporter made to Home Assistant (latest by default): renames, automation, script, scene, dashboard and helper edits. Skips anything edited since; <code>--dry-run</code>, <code>--force</code></td></tr>
    <tr><td nowrap><code>stale</code></td><td>Scan all integrations for offline devices and interactively remove, annotate, ignore, or permanently suppress them</td></tr>
    <tr><td nowrap><code>network&#x2011;map</code></td><td>Generate a radial SVG diagram of your Zigbee mesh with LQI-coloured edges, hop rings, and per-device signal badges — or print a routing tree and signal table to the terminal</td></tr>
  </tbody>
</table>

## Installation

### uv

```bash
uv tool install zigporter
```
### pip

```bash
pip install zigporter
```

### Homebrew

```zsh
brew tap nordstad/zigporter
brew install zigporter
```

## Configuration

Run the setup wizard to get started:

```bash
zigporter setup
```

This prompts for HA credentials (required) and Zigbee2MQTT settings (optional — only needed for `migrate` and `list-z2m`).

You can also set environment variables directly or create the file manually:

| Variable | Required | Description |
|---|---|---|
| `HA_URL` | Yes | Home Assistant base URL |
| `HA_TOKEN` | Yes | [Long-Lived Access Token](https://www.home-assistant.io/docs/authentication/#your-account-profile) |
| `HA_VERIFY_SSL` | No | `true` (default) or `false` for self-signed certificates |
| `Z2M_URL` | Only for `migrate` and `list-z2m` | Zigbee2MQTT ingress URL |
| `Z2M_MQTT_TOPIC` | Only for `migrate` and `list-z2m` | Z2M base MQTT topic (default: `zigbee2mqtt`) |

See [Configuration](https://nordstad.github.io/zigporter/getting-started/configuration/) for full details.

## Migrate ZHA → Zigbee2MQTT

> **Legacy flow:** both migration directions re-pair every device. Zigporter 2.0 is planned to keep your Zigbee network instead ([#227](https://github.com/nordstad/zigporter/issues/227)).

---
> [!WARNING]
> **Back up first** — The migration wizard removes devices from ZHA and makes changes to
> entity IDs, automations, and dashboards that are difficult to reverse. Before running,
> [back up your Home Assistant configuration](https://www.home-assistant.io/common-tasks/os/#backups).
> This tool is provided **as-is** with no warranty. Use at your own risk.
---

```bash
# Verify connectivity first
zigporter check

# Run the migration wizard
zigporter migrate
```

The wizard guides you through each device one at a time:

1. Remove from ZHA — polls the HA registry until the device is gone
2. Factory reset — prompts to clear the old pairing on the physical device
3. Pair with Z2M — opens a 300 s permit-join window and polls by IEEE address
4. Rename — restores the original ZHA name and area in Z2M and HA
5. Restore entity IDs — renames IEEE-hex entity IDs back to friendly names; detects `_2`/`_3` suffix conflicts caused by stale ZHA entries and offers to delete them and rename the Z2M entities back to their original IDs
6. Review — shows all Lovelace cards referencing the device
7. Validate — polls HA entity states until all entities come online; offers a "Reload Z2M integration" option to force-refresh sensor state without leaving the CLI

Progress is saved after every step. Press `Ctrl-C` to pause; rerun to resume.

```bash
# Check progress without entering the wizard
zigporter migrate --status
```

## Migrate Z2M → ZHA

```bash
# Export your Z2M device list (used as the migration input)
zigporter export-z2m

# Verify connectivity first
zigporter check

# Run the reverse migration wizard
zigporter migrate --direction z2m-to-zha <export-file>
```

The wizard guides you through each device one at a time:

1. Remove from Z2M — sends an MQTT removal command and unpairs the device
2. Factory reset — prompts to clear the old pairing on the physical device
3. Pair with ZHA — opens a 300 s permit-join window and polls ZHA by IEEE address
4. Rename & area — restores the original Z2M name and area in HA
5. Restore entity IDs — detects `_2`/`_3` suffix conflicts caused by stale MQTT entries and offers to delete them and rename the ZHA entities back to their original IDs
6. Review — shows all entities registered for the device
7. Validate — polls HA entity states until all entities come online
8. Rename (optional) — rename the device to a different name with full HA cascade

Progress is saved after every step. Press `Ctrl-C` to pause; rerun to resume.

```bash
# Check progress without entering the wizard
zigporter migrate --direction z2m-to-zha <export-file> --status
```

## Fix a Previously Migrated Device

If you migrated a device before the suffix-conflict fix was added, or if stale ZHA entries
were left behind, use `fix-device` to clean them up:

```bash
zigporter fix-device
```

The command scans HA for devices that have both a stale ZHA entry and an active Z2M entry,
lets you pick one, deletes the stale ZHA entities, removes the ZHA device from the registry,
and renames any `_2`/`_3` suffixed Z2M entities back to their original IDs so dashboard
cards work again.

## Find and Clean Up Offline Devices

Scan HA for devices whose entities are all `unavailable` or `unknown`:

```bash
zigporter stale
```

The command lists every offline device grouped as **New / Stale / Ignored**. For each
device you can:

- **Remove** — delete the entry from the HA registry (after listing the automations, scripts, scenes and dashboard cards that still reference it)
- **Mark as stale** — add a note and come back later
- **Ignore** — mark devices you know are intentionally offline
- **Suppress** — permanently hide a ghost entry or false positive from all future runs
- **Clear status** — reset to New (also un-suppresses a suppressed device)

Each device shows how long it has been offline, taken from Home Assistant's recorder history.
A value such as `9d+` means *at least* that long: HA only keeps about 10 days of history by default,
so a device that was already offline when history begins can't be dated more precisely. Use
`--offline-for` to list only devices known to have been offline that long:

```bash
zigporter stale --offline-for 14d   # also accepts 12h or 2w
```

For scripts and agents, `zigporter stale --json` prints the offline devices as a JSON array
(status, `offline_since`, `offline_exact`, entity IDs and the automations, scripts, scenes and
dashboards that reference each device) and exits without prompting. It accepts `--offline-for`
but not a device or `--action`.

Resolved entries (devices that came back online since your last run) are pruned from the
state file automatically. Hub and gateway devices with active children (e.g. a Plejd
GWY-01 whose lights are responsive) are automatically excluded to avoid false positives.

## Rename an Entity

Rename a Home Assistant entity ID and automatically update every reference — automations,
scripts, scenes, and Lovelace dashboards.

Both arguments are optional. Run with no arguments for a guided wizard:

```bash
# Interactive wizard — pick entity from a list, edit the new ID in-place
zigporter rename-entity

# Provide the old ID only — prompts for the new ID (pre-filled for editing)
zigporter rename-entity sensor.old_device_energy

# Preview changes (dry run)
zigporter rename-entity light.living_room_1 light.living_room_ceiling

# Apply the rename
zigporter rename-entity light.living_room_1 light.living_room_ceiling --apply
```

Without `--apply` the command shows a full diff and prompts for confirmation before writing.
New entity IDs are validated against the `domain.entity_name` format before any changes are made.

> **Note:** Jinja2 template expressions (`{{ states('old.id') }}`) are not patched automatically — review them after renaming.

## Rename a Device

Rename any Home Assistant device by name and cascade the change to all its entities and
references in HA. Supports partial name matching.

Both arguments are optional. Run with no arguments for a guided wizard:

```bash
# Interactive wizard — pick device from an area-grouped list, type the new name
zigporter rename-device

# Restrict the picker to Zigbee devices only (ZHA + Zigbee2MQTT)
zigporter rename-device --filter=zigbee

# Provide the old name only — prompts for the new name
zigporter rename-device "Living Room 1"

# Preview changes (dry run)
zigporter rename-device "Living Room 1" "Living Room Ceiling"

# Apply the rename
zigporter rename-device "Living Room 1" "Living Room Ceiling" --apply
```

If `Z2M_URL` is configured and the device is managed by Zigbee2MQTT, the command also
offers to rename the Z2M friendly name in a separate prompt — so you stay in control of
whether HA and Z2M names are kept in sync.

## Visualise the Zigbee Mesh

> **Deprecated:** `network-map` now lives in the [Zigporter Home Assistant integration](https://github.com/nordstad/zigporter-ha) and will be removed from the CLI in zigporter 2.0.

Generate a radial SVG map of your network with LQI-coloured edges and per-device
path-quality badges.  Works with **Zigbee2MQTT** and **ZHA** — zigporter auto-detects
which backend is available, or you can select one explicitly:

```bash
# Auto-detect backend (prompts if both Z2M and ZHA are available)
zigporter network-map --output network.svg

# Explicit backend selection
zigporter network-map --backend z2m --output z2m_network.svg
zigporter network-map --backend zha --output zha_network.svg

# Table view (sortable columns) instead of tree
zigporter network-map --format table

# Adjust LQI thresholds (edges and glows change colour accordingly)
zigporter network-map --output network.svg --warn-lqi 100 --critical-lqi 50
```

Open the `.svg` in any browser — hover over truncated device names to see the full name.

[View a full SVG example →](https://nordstad.github.io/zigporter/guide/network-map/#svg-export-example)

## Related: HACS Integration

**[zigporter-ha](https://github.com/nordstad/zigporter-ha)** is the Home Assistant-native companion to this CLI — a HACS custom integration that renders the same radial network map as a live Lovelace card, directly inside your HA dashboard.

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=nordstad&repository=zigporter-ha&category=integration)

| | CLI (`zigporter`) | HACS integration |
|---|---|---|
| Network map | SVG file, terminal tree, table | Live Lovelace card |
| Backends | Zigbee2MQTT, ZHA | Zigbee2MQTT, ZHA |
| Migrate ZHA ↔ Z2M | Yes | — |
| Rename with cascade | Yes | — |
| Stale device cleanup | Yes | — |
| Requires terminal | Yes | No — works from HA UI |

## Confirmed Working

**Platform**

| | |
|---|---|
| OS | Linux, macOS, Windows 11 |

**Software**

| | Version |
|---|---|
| Home Assistant OS | 2026.2.3 |
| Home Assistant Core | 2026.12.3 (list, inspect, rename dry run; full migration not re-tested) |
| HA Supervisor | 2026.02.2 |
| HA install type | HA OS |
| Zigbee2MQTT | 2.8.0-1 |
| Python | 3.12, 3.13, 3.14 |

Running a different version? [Submit a compatibility report](https://github.com/nordstad/zigporter/issues/new?template=compatibility_report.md) to let us know.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md) for setup instructions, code style, and how to submit a pull request.

```bash
uv sync --dev
uv run pytest
uv run ruff check .
uv run ruff format .
```

See [Development](https://nordstad.github.io/zigporter/development/) for architecture details and contribution guidelines.

## License

MIT — see [LICENSE](LICENSE).
