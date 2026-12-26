"""Records every change a command makes to Home Assistant so it can be undone.

Commands call the journal instead of the write methods of ``HAClient``. Each operation reads
the current value (when it has one to remember), writes the change, and then appends it to the
changeset file, so a crash part-way through still leaves something ``undo`` can reverse.
See ``guides/undo-log.md``.
"""

from pathlib import Path
from typing import Any

from zigporter.config import default_history_dir
from zigporter.ha_client import HAClient
from zigporter.history import (
    Changeset,
    ConfigWriteOp,
    DeviceAreaOp,
    DeviceLabelsOp,
    DeviceNameOp,
    EntityIdOp,
    EntitySettingsOp,
    IrreversibleOp,
    Op,
    Z2MNameOp,
    new_changeset_id,
    save_changeset,
)


async def read_config(ha_client: HAClient, context: str, item_id: str) -> dict[str, Any] | None:
    """Current config of an automation, script, scene, dashboard or helper (None if missing)."""
    if context == "automation":
        items = await ha_client.get_automation_configs()
    elif context == "script":
        items = await ha_client.get_scripts()
    elif context == "scene":
        items = await ha_client.get_scenes()
    elif context == "lovelace":
        return await ha_client.get_lovelace_config(item_id or None)
    elif context == "config_entry":
        entries = await ha_client.get_config_entries()
        entry = next((e for e in entries if e.get("entry_id") == item_id), None)
        return None if entry is None else (entry.get("options") or {})
    else:
        raise ValueError(f"Unknown config context: {context!r}")
    return next((i for i in items if str(i.get("id", "")) == item_id), None)


async def write_config(
    ha_client: HAClient, context: str, item_id: str, config: dict[str, Any]
) -> None:
    """Write a config to the HA API that owns it. Raises ``RuntimeError`` if HA refuses."""
    if context == "automation":
        await ha_client.update_automation(item_id, config)
    elif context == "script":
        await ha_client.update_script(item_id, config)
    elif context == "scene":
        await ha_client.update_scene(item_id, config)
    elif context == "lovelace":
        await ha_client.save_lovelace_config(config, item_id or None)
    elif context == "config_entry":
        await ha_client.update_config_entry_options(item_id, config)
    else:
        raise ValueError(f"Unknown config context: {context!r}")


class Journal:
    """One changeset: the operations a single command run made."""

    def __init__(
        self,
        ha_client: HAClient,
        command: str,
        description: str,
        history_dir: Path | None = None,
        z2m_client: Any = None,
    ) -> None:
        # A recording client wraps the real one; write through the real one so nothing is
        # recorded twice when a step builds its own journal (e.g. the post-migrate rename).
        self._ha = ha_client.inner if isinstance(ha_client, RecordingHAClient) else ha_client
        self._z2m = z2m_client.inner if isinstance(z2m_client, RecordingZ2MClient) else z2m_client
        self._dir = history_dir or default_history_dir()
        self.changeset = Changeset(
            id=new_changeset_id(command), command=command, description=description
        )

    def _record(self, op: Op) -> None:
        self.changeset.ops.append(op)
        save_changeset(self.changeset, self._dir)

    async def rename_entity_id(self, old: str, new: str) -> None:
        await self._ha.rename_entity_id(old, new)
        self._record(EntityIdOp(old=old, new=new))

    async def rename_device_name(self, device_id: str, name: str) -> None:
        registry = await self._ha.get_device_registry()
        device = next((d for d in registry if d["id"] == device_id), {})
        before = device.get("name_by_user")
        await self._ha.rename_device_name(device_id, name)
        self._record(DeviceNameOp(device_id=device_id, before=before, after=name))

    async def update_device_area(self, device_id: str, area_id: str) -> None:
        registry = await self._ha.get_device_registry()
        device = next((d for d in registry if d["id"] == device_id), {})
        before = device.get("area_id")
        await self._ha.update_device_area(device_id, area_id)
        self._record(DeviceAreaOp(device_id=device_id, before=before, after=area_id))

    async def set_device_labels(self, device_id: str, label_ids: list[str]) -> None:
        registry = await self._ha.get_device_registry()
        device = next((d for d in registry if d["id"] == device_id), {})
        before = list(device.get("labels") or [])
        await self._ha.set_device_labels(device_id, label_ids)
        self._record(DeviceLabelsOp(device_id=device_id, before=before, after=label_ids))

    async def update_entity_settings(self, entity_id: str, fields: dict[str, Any]) -> None:
        """Change some user settings of an entity; only the given keys are recorded."""
        entry = await self._ha.get_entity_entry(entity_id)
        before = {key: entry.get(key) for key in fields}
        await self._ha.update_entity_settings(entity_id, fields)
        self._record(EntitySettingsOp(entity_id=entity_id, before=before, after=dict(fields)))

    async def write_config(self, context: str, item_id: str, config: dict[str, Any]) -> None:
        """Replace one config. The "before" is read from HA now, not taken from an old plan."""
        before = await read_config(self._ha, context, item_id)
        if before is None:
            raise RuntimeError(f"{context} {item_id!r} not found in Home Assistant")
        await write_config(self._ha, context, item_id, config)
        self._record(ConfigWriteOp(context=context, item_id=item_id, before=before, after=config))

    async def rename_z2m_device(self, current_name: str, new_name: str) -> None:
        if self._z2m is None:
            raise RuntimeError("This journal has no Z2M client")
        await self._z2m.rename_device(current_name, new_name)
        self._record(Z2MNameOp(before=current_name, after=new_name))

    def record_irreversible(self, description: str) -> None:
        """Note something that happened and cannot be undone (device removed, device paired)."""
        self._record(IrreversibleOp(description=description))


class RecordingHAClient:
    """An ``HAClient`` stand-in that records writes in a journal.

    Multi-step commands (the migrate wizards, ``fix-device``) hand this to their existing
    steps in place of the real client, so every rename and area change is recorded without
    changing the steps. Removing a device or deleting an entity is recorded as irreversible.
    Everything else is passed through to the real client.
    """

    def __init__(self, ha_client: HAClient, journal: Journal) -> None:
        self.inner = ha_client
        self._journal = journal

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    async def rename_entity_id(self, old: str, new: str) -> None:
        await self._journal.rename_entity_id(old, new)

    async def rename_device_name(self, device_id: str, name: str) -> None:
        await self._journal.rename_device_name(device_id, name)

    async def update_device_area(self, device_id: str, area_id: str) -> None:
        await self._journal.update_device_area(device_id, area_id)

    async def remove_device(self, device_id: str) -> None:
        await self.inner.remove_device(device_id)
        self._journal.record_irreversible(f"Removed device {device_id} from the registry")

    async def remove_zha_device(self, ieee: str) -> None:
        await self.inner.remove_zha_device(ieee)
        self._journal.record_irreversible(f"Removed ZHA device {ieee}")

    async def delete_entity(self, entity_id: str) -> None:
        await self.inner.delete_entity(entity_id)
        self._journal.record_irreversible(f"Deleted entity {entity_id}")


class RecordingZ2MClient:
    """A ``Z2MClient`` stand-in that records renames and removals in a journal."""

    def __init__(self, z2m_client: Any, journal: Journal) -> None:
        self.inner = z2m_client
        self._journal = journal

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    async def rename_device(self, current_name: str, new_name: str) -> None:
        await self._journal.rename_z2m_device(current_name, new_name)

    async def remove_device(self, friendly_name: str, force: bool = True) -> None:
        await self.inner.remove_device(friendly_name, force)
        self._journal.record_irreversible(f"Removed {friendly_name} from Zigbee2MQTT")
