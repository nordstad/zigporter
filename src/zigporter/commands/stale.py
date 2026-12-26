"""Interactive command for identifying and managing offline/stale HA devices."""

import asyncio
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import questionary
import typer
from rich.console import Console

from zigporter.commands.inspect import build_deps, describe_dependents, fetch_all_data
from zigporter.config import default_stale_path
from zigporter.ha_client import HAClient
from zigporter.stale_state import (
    StaleDeviceStatus,
    StaleState,
    load_stale_state,
    mark_ignored,
    mark_stale,
    mark_suppressed,
    record_first_seen,
    save_stale_state,
    unmark,
)
from zigporter.ui import QUESTIONARY_STYLE

console = Console()
_STYLE = QUESTIONARY_STYLE

_OFFLINE_STATES = {"unavailable", "unknown"}
# Entities in these categories (signal strength, firmware, "last seen"...) often keep
# reporting after the device itself is gone, so they must not mark the device as online.
_SECONDARY_CATEGORIES = {"diagnostic", "config"}


# ---------------------------------------------------------------------------
# Detection logic
# ---------------------------------------------------------------------------


def _is_ha_core_device(device: dict[str, Any]) -> bool:
    """Return True if this is the special Home Assistant core device."""
    for identifier in device.get("identifiers", []):
        if (
            isinstance(identifier, list)
            and len(identifier) >= 1
            and identifier[0] == "homeassistant"
        ):
            return True
    return False


def _integration(device: dict[str, Any]) -> str:
    """Infer the integration name from the first device identifier."""
    identifiers = device.get("identifiers", [])
    if identifiers:
        first = identifiers[0]
        if isinstance(first, list) and len(first) >= 1:
            return str(first[0])
    return "unknown"


def _device_is_offline(
    device: dict[str, Any],
    entity_registry: list[dict[str, Any]],
    state_map: dict[str, str],
) -> bool:
    """Return True if the device qualifies as offline."""
    device_id = device["id"]
    entities = [e for e in entity_registry if e.get("device_id") == device_id]

    if not entities:
        # Ghost device — no entities at all
        return True

    enabled_entities = [e for e in entities if e.get("disabled_by") is None]
    if not enabled_entities:
        # All entities disabled — not reliably detectable
        return False

    primary = [e for e in enabled_entities if e.get("entity_category") not in _SECONDARY_CATEGORIES]
    return all(
        state_map.get(e["entity_id"], "unknown") in _OFFLINE_STATES
        for e in primary or enabled_entities
    )


def detect_offline_devices(
    device_registry: list[dict[str, Any]],
    entity_registry: list[dict[str, Any]],
    area_registry: list[dict[str, Any]],
    states: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return devices that appear offline, enriched with area and integration info."""
    state_map = {s["entity_id"]: s["state"] for s in states}
    area_map = {a["area_id"]: a["name"] for a in area_registry}

    # Build a set of device IDs that are acting as hubs with at least one non-offline child.
    # Physical gateways (e.g. Plejd GWY-01, UniFi controller) register their leaf devices
    # with via_device_id pointing back to themselves. If any child device is online, the hub
    # is clearly working — don't flag it as stale regardless of its own entity states.
    hubs_with_active_children: set[str] = set()
    for device in device_registry:
        via = device.get("via_device_id")
        if via and not _device_is_offline(device, entity_registry, state_map):
            hubs_with_active_children.add(via)

    offline: list[dict[str, Any]] = []
    for device in device_registry:
        if _is_ha_core_device(device):
            continue
        # Skip integration-level service entries (hubs, coordinators, gateway virtual devices).
        # Their entities (e.g. firmware update sensors) can report unavailable even when the
        # actual physical devices they manage are working fine.
        if device.get("entry_type") == "service":
            continue
        # Skip hub/gateway devices that have non-offline child devices. The hub's own
        # entities (identify button, firmware sensor) may be unavailable even when the
        # devices it manages are all responsive.
        if device["id"] in hubs_with_active_children:
            continue
        if not _device_is_offline(device, entity_registry, state_map):
            continue

        device_id = device["id"]
        name = device.get("name_by_user") or device.get("name") or device_id
        area_id = device.get("area_id")
        area_name = area_map.get(area_id, "") if area_id else ""
        entities = [e for e in entity_registry if e.get("device_id") == device_id]
        enabled_entity_ids = [e["entity_id"] for e in entities if e.get("disabled_by") is None]

        offline.append(
            {
                "device_id": device_id,
                "name": name,
                "area_name": area_name,
                "integration": _integration(device),
                "identifiers": device.get("identifiers", []),
                "labels": device.get("labels", []),
                "entity_ids": enabled_entity_ids,
                "state_map": {eid: state_map.get(eid, "unknown") for eid in enabled_entity_ids},
            }
        )

    return offline


# ---------------------------------------------------------------------------
# Offline duration
# ---------------------------------------------------------------------------

# HA's recorder keeps 10 days by default, so asking for more only costs nothing when it is
# configured to keep longer.
_HISTORY_WINDOW = timedelta(days=60)
_DURATION_PAT = re.compile(r"^(\d+)([hdw])$")
_DURATION_UNITS = {"h": timedelta(hours=1), "d": timedelta(days=1), "w": timedelta(weeks=1)}


def parse_offline_for(text: str) -> timedelta:
    """Parse ``12h``, ``14d`` or ``2w`` into a timedelta."""
    m = _DURATION_PAT.match(text.strip().lower())
    if not m:
        raise ValueError(f"Invalid duration {text!r} (use e.g. 12h, 14d or 2w)")
    return int(m.group(1)) * _DURATION_UNITS[m.group(2)]


def compute_offline_since(
    history: dict[str, list[tuple[datetime, str]]], entity_ids: list[str]
) -> tuple[datetime | None, bool]:
    """Work out when a device went offline from recorder history.

    Returns ``(since, exact)``. ``exact`` is True when history shows the device changing from
    online to offline. If every entity was already offline at the start of the recorded history,
    ``since`` is only a lower bound (the device may have been offline for much longer).
    """
    starts: list[tuple[datetime, bool]] = []
    for entity_id in entity_ids:
        rows = history.get(entity_id) or []
        run_start = len(rows)
        while run_start > 0 and rows[run_start - 1][1] in _OFFLINE_STATES:
            run_start -= 1
        if run_start == len(rows):
            continue
        starts.append((rows[run_start][0], run_start > 0))

    if not starts:
        return None, False
    exact = [ts for ts, is_exact in starts if is_exact]
    if exact:
        return max(exact), True
    return max(ts for ts, _ in starts), False


def resolve_offline_since(
    since: datetime | None, exact: bool, first_seen: datetime | None
) -> tuple[datetime | None, bool]:
    """Prefer an exact time; otherwise take the earliest evidence, including zigporter's own."""
    if exact or first_seen is None:
        return since, exact
    if since is None or first_seen < since:
        return first_seen, False
    return since, False


def format_offline_duration(
    since: datetime | None, exact: bool, now: datetime | None = None
) -> str:
    """Short duration such as ``3d`` or ``9d+`` (``+`` means at least this long, ``?`` unknown)."""
    if since is None:
        return ""
    delta = (now or datetime.now(UTC)) - since
    if delta.days >= 1:
        text = f"{delta.days}d"
    elif delta.total_seconds() >= 3600:
        text = f"{int(delta.total_seconds() // 3600)}h"
    else:
        return "<1h" if exact else "?"
    return text if exact else f"{text}+"


def filter_offline_for(
    offline: list[dict[str, Any]], threshold: timedelta, now: datetime | None = None
) -> tuple[list[dict[str, Any]], int]:
    """Keep devices known to have been offline for at least ``threshold``.

    Returns ``(kept, skipped)``. A device whose duration is only a lower bound is kept when that
    bound already reaches the threshold; devices with no known duration are skipped.
    """
    now = now or datetime.now(UTC)
    kept = [d for d in offline if d.get("offline_since") and now - d["offline_since"] >= threshold]
    return kept, len(offline) - len(kept)


# ---------------------------------------------------------------------------
# Decisions stored as HA labels
# ---------------------------------------------------------------------------

_LABEL_PREFIX = "zigporter:"
# (colour, icon) used when a label is created. Colours are HA label colour names.
_LABEL_STYLE = {
    StaleDeviceStatus.STALE: ("orange", "mdi:alert-circle-outline"),
    StaleDeviceStatus.IGNORED: ("grey", "mdi:eye-off-outline"),
    StaleDeviceStatus.SUPPRESSED: ("blue-grey", "mdi:bell-off-outline"),
}


def label_name(status: StaleDeviceStatus) -> str:
    """HA label name for a decision, e.g. ``zigporter:ignored``."""
    return f"{_LABEL_PREFIX}{status.value}"


def label_status(label_ids: list[str], labels: list[dict[str, Any]]) -> StaleDeviceStatus | None:
    """The decision encoded by a device's labels, or None if it has no zigporter label."""
    names = {lbl["label_id"]: lbl.get("name", "") for lbl in labels}
    for status in _LABEL_STYLE:
        if label_name(status) in {names.get(i) for i in label_ids}:
            return status
    return None


def apply_label_status(offline: list[dict[str, Any]], state: StaleState) -> None:
    """Make HA labels the source of truth for each device's decision.

    A label sets the status. Once decisions have been migrated to labels, a device with no
    label is undecided again (for example the label was removed in the HA UI).
    """
    for dev in offline:
        entry = state.devices[dev["device_id"]]
        status = dev.get("label_status")
        if status is not None:
            entry.status = status
        elif state.labels_migrated and entry.status != StaleDeviceStatus.NEW:
            entry.status = StaleDeviceStatus.NEW
            entry.note = None


async def _set_label_status(
    ha_url: str,
    token: str,
    verify_ssl: bool,
    updates: dict[str, StaleDeviceStatus | None],
) -> None:
    """Write decisions to HA: ``{device_id: status}``, where None removes the zigporter label."""
    client = HAClient(ha_url, token, verify_ssl)
    labels = await client.get_labels()
    ids_by_name = {lbl["name"]: lbl["label_id"] for lbl in labels}
    zigporter_ids = {i for n, i in ids_by_name.items() if n.startswith(_LABEL_PREFIX)}
    devices = {d["id"]: d for d in await client.get_device_registry()}

    for device_id, status in updates.items():
        device = devices.get(device_id)
        if device is None:
            continue
        current = list(device.get("labels", []))
        wanted = [i for i in current if i not in zigporter_ids]
        if status is not None:
            name = label_name(status)
            if name not in ids_by_name:
                colour, icon = _LABEL_STYLE[status]
                created = await client.create_label(name, color=colour, icon=icon)
                ids_by_name[name] = created["label_id"]
            wanted.append(ids_by_name[name])
        if wanted != current:
            await client.set_device_labels(device_id, wanted)


def _sync_label(
    device: dict[str, Any],
    state: StaleState,
    ha_url: str,
    token: str,
    verify_ssl: bool,
) -> None:
    """Write the device's current decision to HA. Failure leaves the local state in place."""
    entry = state.devices.get(device["device_id"])
    try:
        asyncio.run(
            _set_label_status(
                ha_url, token, verify_ssl, {device["device_id"]: entry.status if entry else None}
            )
        )
    except (RuntimeError, OSError) as exc:
        console.print(f"[yellow]Could not update the HA label:[/yellow] {exc}")


def _migrate_to_labels(
    offline: list[dict[str, Any]], state: StaleState, ha_url: str, token: str, verify_ssl: bool
) -> bool:
    """Once: write decisions saved in stale.json to HA as labels. Returns True if changed."""
    if state.labels_migrated:
        return False
    updates = {
        d["device_id"]: state.devices[d["device_id"]].status
        for d in offline
        if d.get("label_status") is None
        and state.devices[d["device_id"]].status != StaleDeviceStatus.NEW
    }
    try:
        if updates:
            asyncio.run(_set_label_status(ha_url, token, verify_ssl, updates))
    except (RuntimeError, OSError) as exc:
        console.print(f"[yellow]Could not write your saved decisions to HA labels:[/yellow] {exc}")
        return False
    for dev in offline:
        if dev["device_id"] in updates:
            dev["label_status"] = updates[dev["device_id"]]
    state.labels_migrated = True
    if updates:
        n = len(updates)
        console.print(f"[dim](Moved {n} saved decision(s) to HA labels named zigporter:*)[/dim]")
    return True


# ---------------------------------------------------------------------------
# Async helpers
# ---------------------------------------------------------------------------


async def _fetch_offline_devices(ha_url: str, token: str, verify_ssl: bool) -> list[dict[str, Any]]:
    client = HAClient(ha_url, token, verify_ssl)
    ws_data = await client.get_stale_check_data()
    states = await client.get_states()
    offline = detect_offline_devices(
        device_registry=ws_data["device_registry"],
        entity_registry=ws_data["entity_registry"],
        area_registry=ws_data["area_registry"],
        states=states,
    )

    try:
        labels = await client.get_labels()
    except (RuntimeError, OSError):
        labels = []
    for device in offline:
        device["label_status"] = label_status(device["labels"], labels)

    history: dict[str, list[tuple[datetime, str]]] = {}
    entity_ids = [eid for d in offline for eid in d["entity_ids"]]
    if entity_ids:
        now = datetime.now(UTC)
        try:
            history = await client.get_entity_history(entity_ids, now - _HISTORY_WINDOW, now)
        except (RuntimeError, OSError):
            history = {}  # recorder disabled or command unavailable — durations stay unknown
    for device in offline:
        device["offline_since"], device["offline_exact"] = compute_offline_since(
            history, device["entity_ids"]
        )
    return offline


def _zha_ieee_from_identifiers(identifiers: list) -> str | None:
    """Return the ZHA IEEE address from a device's identifiers list, or None."""
    for identifier in identifiers:
        if isinstance(identifier, list) and len(identifier) >= 2 and identifier[0] == "zha":
            return str(identifier[1])
    return None


async def _do_remove_device(
    ha_url: str, token: str, verify_ssl: bool, device: dict[str, Any]
) -> bool:
    """Remove the device and verify it is gone from the registry.

    Mirrors the fallback logic in fix_device: tries the device registry WS command first,
    then falls back to ``zha.remove`` for ZHA devices if the command is unsupported.
    Returns True when the device is confirmed gone.
    """
    client = HAClient(ha_url, token, verify_ssl)
    device_id = device["device_id"]
    removed = False

    try:
        await client.remove_device(device_id)
        removed = True
    except RuntimeError as exc:
        if "unknown_command" not in str(exc):
            raise
        # config/device_registry/remove is unsupported on this HA version.
        # Fall back to the ZHA service for ZHA devices.
        ieee = _zha_ieee_from_identifiers(device.get("identifiers", []))
        if ieee:
            await client.remove_zha_device(ieee)
            removed = True

    if not removed:
        return False

    # Wait briefly so HA can process the removal before we verify.
    await asyncio.sleep(1)

    ws_data = await client.get_stale_check_data()
    registry_ids = {d["id"] for d in ws_data["device_registry"]}
    return device_id not in registry_ids


# ---------------------------------------------------------------------------
# Picker helpers
# ---------------------------------------------------------------------------

_GROUP_ORDER = {
    None: 0,
    StaleDeviceStatus.NEW: 0,
    StaleDeviceStatus.STALE: 1,
    StaleDeviceStatus.IGNORED: 2,
    StaleDeviceStatus.SUPPRESSED: 3,
}
_GROUP_LABEL = {
    None: "New",
    StaleDeviceStatus.NEW: "New",
    StaleDeviceStatus.STALE: "Stale",
    StaleDeviceStatus.IGNORED: "Ignored",
    StaleDeviceStatus.SUPPRESSED: "Suppressed",
}

# Sentinel for the "Done" picker choice.  questionary.Choice treats value=None as
# "no value set" and falls back to returning the title string, so we use a distinct
# sentinel to reliably detect when the user selects Done.
_DONE = object()


def _build_picker_choices(offline: list[dict[str, Any]], state: StaleState) -> list:
    """Build questionary choices sorted by group (New → Stale → Ignored), then area and name."""

    def _sort_key(d: dict[str, Any]) -> tuple:
        entry = state.devices.get(d["device_id"])
        grp = _GROUP_ORDER[entry.status if entry else None]
        return (grp, d["area_name"], d["name"])

    sorted_offline = sorted(offline, key=_sort_key)

    choices: list = []
    current_group: int | None = None

    for device in sorted_offline:
        entry = state.devices.get(device["device_id"])
        grp = _GROUP_ORDER[entry.status if entry else None]
        if grp != current_group:
            current_group = grp
            label = _GROUP_LABEL[entry.status if entry else None]
            choices.append(
                questionary.Separator(f" ── {label} {'─' * max(0, 50 - len(label) - 4)}")
            )

        area = f"{device['area_name']:<18}" if device["area_name"] else " " * 18
        duration = format_offline_duration(
            device.get("offline_since"), device.get("offline_exact", False)
        )
        note = f"· {entry.note[:35]}" if entry and entry.note else ""
        row = f"  {device['name']:<40}  {area}  {duration:<6}  {note}"
        choices.append(questionary.Choice(title=row, value=device))

    choices.append(questionary.Separator("─" * 56))
    choices.append(questionary.Choice(title="  Done", value=_DONE))
    return choices


# ---------------------------------------------------------------------------
# Action handlers
# ---------------------------------------------------------------------------


async def _fetch_dependents(ha_url: str, token: str, verify_ssl: bool, device_id: str) -> list[str]:
    all_data = await fetch_all_data(HAClient(ha_url, token, verify_ssl))
    deps = build_deps(device_id, all_data)
    return describe_dependents(deps) if deps else []


def _show_dependents(device: dict[str, Any], ha_url: str, token: str, verify_ssl: bool) -> int:
    """Print what still references the device and return how many references were found."""
    try:
        lines = asyncio.run(_fetch_dependents(ha_url, token, verify_ssl, device["device_id"]))
    except (RuntimeError, OSError) as exc:
        console.print(f"[yellow]Could not check references:[/yellow] {exc}")
        return 0

    if not lines:
        console.print(
            "[dim]No automations, scripts, scenes or dashboards reference this device.[/dim]"
        )
    else:
        console.print(f"\n[bold yellow]{len(lines)} reference(s) will break:[/bold yellow]")
        for line in lines:
            console.print(f"  [cyan]□[/cyan]  {line}")
    console.print("[dim]YAML-mode dashboards and YAML-defined automations are not scanned.[/dim]")
    return len(lines)


async def _fetch_all_dependents(
    ha_url: str, token: str, verify_ssl: bool, device_ids: list[str]
) -> dict[str, list[str]]:
    """Look up dependents for many devices with a single fetch of HA's configuration."""
    all_data = await fetch_all_data(HAClient(ha_url, token, verify_ssl))
    result: dict[str, list[str]] = {}
    for device_id in device_ids:
        deps = build_deps(device_id, all_data)
        result[device_id] = describe_dependents(deps) if deps else []
    return result


def _emit_json(
    offline: list[dict[str, Any]],
    state: StaleState,
    dependents: dict[str, list[str]] | None,
) -> None:
    """Print the offline devices as a JSON array on stdout."""
    rows = []
    for d in offline:
        entry = state.devices.get(d["device_id"])
        since = d.get("offline_since")
        rows.append(
            {
                "device_id": d["device_id"],
                "name": d["name"],
                "area": d["area_name"],
                "integration": d["integration"],
                "status": entry.status.value if entry else StaleDeviceStatus.NEW.value,
                "note": entry.note if entry else None,
                "offline_since": since.isoformat() if since else None,
                "offline_exact": bool(d.get("offline_exact", False)),
                "entity_ids": d["entity_ids"],
                "dependents": None if dependents is None else dependents.get(d["device_id"], []),
            }
        )
    typer.echo(json.dumps(rows, indent=2))


def _handle_remove(
    device: dict[str, Any],
    state: StaleState,
    state_path: Path,
    removed_ids: set[str],
    ha_url: str,
    token: str,
    verify_ssl: bool,
) -> None:
    """Prompt and execute device removal, updating removed_ids on success."""
    n_refs = _show_dependents(device, ha_url, token, verify_ssl)
    broken = f" {n_refs} reference(s) will break." if n_refs else ""
    confirmed = questionary.confirm(
        f'Remove "{device["name"]}" from Home Assistant?{broken} This cannot be undone.',
        default=False,
        style=_STYLE,
    ).ask()
    if not confirmed:
        return

    console.print(f"\nRemoving [bold]{device['name']}[/bold]...", end=" ")
    try:
        success = asyncio.run(_do_remove_device(ha_url, token, verify_ssl, device))
    except (RuntimeError, OSError) as exc:
        console.print(f"[red]Error:[/red] {exc}")
        return

    if success:
        console.print("[green]✓ Removed[/green]")
        unmark(state, device["device_id"])
        save_stale_state(state, state_path)
        removed_ids.add(device["device_id"])
    else:
        console.print(
            "[yellow]⚠ Device still present in registry.[/yellow]\n"
            "[dim]It may be actively managed by an integration that re-registered it. "
            "To remove it permanently, delete the device from within that integration's settings "
            "or disable the integration entry.[/dim]"
        )


def _handle_mark_stale(device: dict[str, Any], state: StaleState, state_path: Path) -> None:
    note = questionary.text("Add a note (optional, Enter to skip):").ask()
    mark_stale(state, device["device_id"], device["name"], note=note or None)
    save_stale_state(state, state_path)
    console.print("[green]✓ Marked as stale[/green]")


def _handle_ignore(device: dict[str, Any], state: StaleState, state_path: Path) -> None:
    mark_ignored(state, device["device_id"], device["name"])
    save_stale_state(state, state_path)
    console.print("[green]✓ Marked as ignored[/green]")


def _handle_clear(device: dict[str, Any], state: StaleState, state_path: Path) -> None:
    unmark(state, device["device_id"])
    save_stale_state(state, state_path)
    console.print("[green]✓ Status cleared[/green]")


def _handle_suppress(
    device: dict[str, Any],
    state: StaleState,
    state_path: Path,
    removed_ids: set[str],
) -> None:
    """Permanently hide this device from the picker in all future runs."""
    mark_suppressed(state, device["device_id"], device["name"])
    save_stale_state(state, state_path)
    console.print("[green]✓ Suppressed — will not appear again[/green]")
    removed_ids.add(device["device_id"])


# ---------------------------------------------------------------------------
# Device detail view
# ---------------------------------------------------------------------------


def _show_device_detail(
    device: dict[str, Any],
    state: StaleState,
    state_path: Path,
    removed_ids: set[str],
    ha_url: str,
    token: str,
    verify_ssl: bool,
) -> None:
    """Show device detail and action menu."""
    entry = state.devices.get(device["device_id"])

    area_str = f"  ·  Area: {device['area_name']}" if device["area_name"] else ""
    entity_summary = ", ".join(
        f"{eid} ({device['state_map'].get(eid, 'unknown')})" for eid in device["entity_ids"][:5]
    )
    if len(device["entity_ids"]) > 5:
        entity_summary += f" … (+{len(device['entity_ids']) - 5} more)"
    if not entity_summary:
        entity_summary = "(no entities)"

    console.print(
        f"\n[bold]{device['name']}[/bold]{area_str}\n"
        f"Integration: {device['integration']}  ·  Entities: {entity_summary}"
    )
    since = device.get("offline_since")
    exact = device.get("offline_exact", False)
    duration = format_offline_duration(since, exact)
    if duration and duration != "?":
        if exact:
            console.print(f"Offline for {duration}  [dim](since {since:%Y-%m-%d %H:%M})[/dim]")
        else:
            console.print(
                f"Offline for {duration}  "
                f"[dim](at least since {since:%Y-%m-%d}; earlier history is not available)[/dim]"
            )
    if entry and entry.note:
        console.print(f"[dim]Note: {entry.note}[/dim]")

    action_choices = [
        questionary.Choice("Remove from Home Assistant", value="remove"),
        questionary.Choice("Mark as stale (note for later)", value="stale"),
        questionary.Choice("Ignore (known offline, no action needed)", value="ignore"),
        questionary.Choice("Suppress (never show again)", value="suppress"),
    ]
    if entry is not None:
        action_choices.append(questionary.Choice("Clear status", value="clear"))
    action_choices.append(questionary.Choice("Back", value="back"))

    action = questionary.select(
        "What would you like to do?",
        choices=action_choices,
        style=_STYLE,
    ).ask()

    if action == "remove":
        _handle_remove(device, state, state_path, removed_ids, ha_url, token, verify_ssl)
    elif action == "stale":
        _handle_mark_stale(device, state, state_path)
        _sync_label(device, state, ha_url, token, verify_ssl)
    elif action == "ignore":
        _handle_ignore(device, state, state_path)
        _sync_label(device, state, ha_url, token, verify_ssl)
    elif action == "suppress":
        _handle_suppress(device, state, state_path, removed_ids)
        _sync_label(device, state, ha_url, token, verify_ssl)
    elif action == "clear":
        _handle_clear(device, state, state_path)
        _sync_label(device, state, ha_url, token, verify_ssl)
    # "back" or None → return to picker


_VALID_ACTIONS = frozenset({"remove", "ignore", "mark-stale", "suppress", "clear"})


def _match_offline(device_str: str, offline: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Find offline devices matching device_str by name (substring) or exact device_id."""
    lower = device_str.lower()
    return [d for d in offline if lower in d["name"].lower() or device_str == d["device_id"]]


# ---------------------------------------------------------------------------
# Command entry point
# ---------------------------------------------------------------------------


def _stale_json(
    ha_url: str,
    token: str,
    verify_ssl: bool,
    state_path: Path | None,
    offline_for: str | None,
) -> None:
    """Non-interactive listing for scripts and agents: a JSON array on stdout."""
    state_path = state_path or default_stale_path()
    threshold: timedelta | None = None
    if offline_for is not None:
        try:
            threshold = parse_offline_for(offline_for)
        except ValueError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(1) from exc

    try:
        offline = asyncio.run(_fetch_offline_devices(ha_url, token, verify_ssl))
    except (RuntimeError, OSError) as exc:
        typer.echo(f"Error connecting to Home Assistant: {exc}", err=True)
        raise typer.Exit(1) from exc

    state = load_stale_state(state_path)
    for dev in offline:
        record_first_seen(state, dev["device_id"], dev["name"])
    apply_label_status(offline, state)
    current_ids = {d["device_id"] for d in offline}
    for did in [did for did in state.devices if did not in current_ids]:
        state.devices.pop(did)
    save_stale_state(state, state_path)
    for dev in offline:
        dev["offline_since"], dev["offline_exact"] = resolve_offline_since(
            dev.get("offline_since"),
            dev.get("offline_exact", False),
            state.devices[dev["device_id"]].first_seen_offline_at,
        )
    if threshold is not None:
        offline, _ = filter_offline_for(offline, threshold)

    dependents: dict[str, list[str]] | None = None
    if offline:
        try:
            dependents = asyncio.run(
                _fetch_all_dependents(ha_url, token, verify_ssl, [d["device_id"] for d in offline])
            )
        except (RuntimeError, OSError):
            dependents = None  # reported as null: unknown, not "no references"
    _emit_json(offline, state, dependents)


def stale_command(
    ha_url: str,
    token: str,
    verify_ssl: bool,
    state_path: Path | None = None,
    device: str | None = None,
    action: str | None = None,
    note: str | None = None,
    offline_for: str | None = None,
    json_output: bool = False,
) -> None:
    """Identify and interactively manage offline/stale HA devices."""
    if json_output:
        if action is not None or device is not None:
            typer.echo("--json cannot be combined with a device or --action.", err=True)
            raise typer.Exit(1)
        console.quiet = True
        try:
            _stale_json(ha_url, token, verify_ssl, state_path, offline_for)
        finally:
            console.quiet = False
        return

    if state_path is None:
        state_path = default_stale_path()

    threshold: timedelta | None = None
    if offline_for is not None:
        try:
            threshold = parse_offline_for(offline_for)
        except ValueError as exc:
            console.print(f"[red]{exc}[/red]")
            return

    if action is not None and device is None:
        console.print("[red]--action requires a device argument.[/red]")
        return

    if action is not None and action not in _VALID_ACTIONS:
        console.print(
            f"[red]Unknown action:[/red] {action!r}  (valid: {', '.join(sorted(_VALID_ACTIONS))})"
        )
        return

    console.print("\nFetching device data from Home Assistant...")
    try:
        offline = asyncio.run(_fetch_offline_devices(ha_url, token, verify_ssl))
    except (RuntimeError, OSError) as exc:
        console.print(f"[red]Error connecting to Home Assistant:[/red] {exc}")
        return

    if not offline:
        console.print("[green]No offline devices found.[/green]")
        return

    state = load_stale_state(state_path)

    # Record first-seen for all offline devices, then persist
    for dev in offline:
        record_first_seen(state, dev["device_id"], dev["name"])
    _migrate_to_labels(offline, state, ha_url, token, verify_ssl)
    apply_label_status(offline, state)

    # Prune state entries for devices that are no longer offline (resolved or removed from HA)
    current_ids = {d["device_id"] for d in offline}
    pruned = [did for did in list(state.devices) if did not in current_ids]
    for did in pruned:
        state.devices.pop(did)
    if pruned:
        n = len(pruned)
        console.print(
            f"[dim](Pruned {n} resolved entr{'y' if n == 1 else 'ies'} from stale.json)[/dim]"
        )

    save_stale_state(state, state_path)

    for dev in offline:
        dev["offline_since"], dev["offline_exact"] = resolve_offline_since(
            dev.get("offline_since"),
            dev.get("offline_exact", False),
            state.devices[dev["device_id"]].first_seen_offline_at,
        )

    if threshold is not None:
        offline, skipped = filter_offline_for(offline, threshold)
        if skipped:
            console.print(
                f"[dim]({skipped} device(s) skipped: not known to have been offline for "
                f"{offline_for}; HA history and zigporter's own records only reach back so far)[/dim]"
            )
        if not offline:
            console.print(f"[green]No devices known to be offline for {offline_for}.[/green]")
            return

    # --- Headless / semi-headless path ---
    if device is not None:
        matches = _match_offline(device, offline)
        if not matches:
            console.print(f"[red]Device not found in offline list:[/red] {device!r}")
            return
        if len(matches) > 1:
            console.print(f"[red]Ambiguous — {len(matches)} devices match {device!r}:[/red]")
            for d in matches:
                console.print(f"  {d['name']}  ({d['device_id']})")
            return
        matched = matches[0]

        if action is None:
            # Semi-headless: skip the picker, go straight to the action menu
            removed_ids: set[str] = set()
            _show_device_detail(matched, state, state_path, removed_ids, ha_url, token, verify_ssl)
            return

        # Fully headless: execute the action without prompts
        removed_ids = set()
        if action == "remove":
            _show_dependents(matched, ha_url, token, verify_ssl)
            console.print(f"Removing [bold]{matched['name']}[/bold]...", end=" ")
            try:
                success = asyncio.run(_do_remove_device(ha_url, token, verify_ssl, matched))
            except (RuntimeError, OSError) as exc:
                console.print(f"[red]Error:[/red] {exc}")
                return
            if success:
                console.print("[green]✓ Removed[/green]")
                unmark(state, matched["device_id"])
                save_stale_state(state, state_path)
            else:
                console.print("[yellow]⚠ Device still present in registry.[/yellow]")
        elif action == "ignore":
            _handle_ignore(matched, state, state_path)
            _sync_label(matched, state, ha_url, token, verify_ssl)
        elif action == "mark-stale":
            mark_stale(state, matched["device_id"], matched["name"], note=note)
            save_stale_state(state, state_path)
            console.print("[green]✓ Marked as stale[/green]")
            _sync_label(matched, state, ha_url, token, verify_ssl)
        elif action == "suppress":
            _handle_suppress(matched, state, state_path, removed_ids)
            _sync_label(matched, state, ha_url, token, verify_ssl)
        elif action == "clear":
            _handle_clear(matched, state, state_path)
            _sync_label(matched, state, ha_url, token, verify_ssl)
        return

    # --- Interactive path (original behaviour) ---
    n_stale = sum(
        1
        for d in offline
        if d["device_id"] in state.devices
        and state.devices[d["device_id"]].status == StaleDeviceStatus.STALE
    )
    n_ignored = sum(
        1
        for d in offline
        if d["device_id"] in state.devices
        and state.devices[d["device_id"]].status == StaleDeviceStatus.IGNORED
    )
    console.print(
        f"\n[bold]{len(offline)} offline device(s) found[/bold]  "
        f"([dim]{n_stale} stale · {n_ignored} ignored[/dim])"
    )

    removed_ids = set()

    while True:
        current_offline = [d for d in offline if d["device_id"] not in removed_ids]
        if not current_offline:
            console.print("[green]All offline devices have been handled.[/green]")
            break

        # Split suppressed devices out of the visible picker
        suppressed_offline = [
            d
            for d in current_offline
            if state.devices.get(d["device_id"]) is not None
            and state.devices[d["device_id"]].status == StaleDeviceStatus.SUPPRESSED
        ]
        visible_offline = [d for d in current_offline if d not in suppressed_offline]

        if suppressed_offline:
            n = len(suppressed_offline)
            console.print(
                f"[dim]({n} suppressed – use 'Clear status' on a device to un-suppress)[/dim]"
            )

        if not visible_offline:
            console.print("[green]All offline devices have been handled.[/green]")
            break

        choices = _build_picker_choices(visible_offline, state)
        selected = questionary.select(
            "Select a device to review:",
            choices=choices,
            use_indicator=True,
            style=_STYLE,
        ).ask()

        if selected is None or selected is _DONE:
            break

        _show_device_detail(selected, state, state_path, removed_ids, ha_url, token, verify_ssl)
