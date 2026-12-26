"""A small in-memory stand-in for HAClient that holds state, for journal and undo tests."""

import copy
from typing import Any


class FakeHA:
    def __init__(self) -> None:
        self.unreadable: dict[str, list[str]] = {}
        self.states: list[dict[str, Any]] = []
        self.services: set[str] = set()
        self.entities: list[str] = []
        self.devices: dict[str, dict[str, Any]] = {}
        self.configs: dict[tuple[str, str], dict[str, Any]] = {}
        self.entity_settings: dict[str, dict[str, Any]] = {}
        # fixed registry fields (device_id, unique_id, device_class, ...); not part of snapshot()
        self.entity_info: dict[str, dict[str, Any]] = {}
        self.areas: list[dict[str, Any]] = []
        self.automatic_ids: dict[str, str] = {}  # what HA would generate; default: unchanged
        self.fail_writes_for: set[tuple[str, str]] = set()

    def snapshot(self) -> dict[str, Any]:
        """Everything a command can change, for before/after equality checks."""
        return copy.deepcopy(
            {
                "entities": sorted(self.entities),
                "devices": self.devices,
                "configs": self.configs,
                "entity_settings": self.entity_settings,
            }
        )

    # --- reads -----------------------------------------------------------
    async def get_entity_registry(self) -> list[dict[str, Any]]:
        return [{"entity_id": e, **self.entity_info.get(e, {})} for e in self.entities]

    async def get_states(self) -> list[dict[str, Any]]:
        return self.states

    async def get_service_names(self) -> set[str]:
        return self.services

    async def get_device_registry(self) -> list[dict[str, Any]]:
        return [{"id": i, **d} for i, d in self.devices.items()]

    async def get_entity_entry(self, entity_id: str) -> dict[str, Any]:
        if entity_id not in self.entities:
            raise RuntimeError("Entity not found")
        return {
            "entity_id": entity_id,
            **self.entity_info.get(entity_id, {}),
            **self.entity_settings.get(entity_id, {}),
        }

    def _list(self, context: str) -> list[dict[str, Any]]:
        return [{"id": i, **c} for (ctx, i), c in self.configs.items() if ctx == context]

    async def get_automation_configs(self) -> list[dict[str, Any]]:
        return self._list("automation")

    async def get_scripts(self) -> list[dict[str, Any]]:
        return self._list("script")

    async def get_scenes(self) -> list[dict[str, Any]]:
        return self._list("scene")

    async def get_area_registry(self) -> list[dict[str, Any]]:
        return self.areas

    async def get_automatic_entity_ids(self, entity_ids: list[str]) -> dict[str, str]:
        return {e: self.automatic_ids.get(e, e) for e in entity_ids}

    async def get_panels(self) -> dict[str, Any]:
        return {}

    async def get_config_entries(self) -> list[dict[str, Any]]:
        return [
            {"entry_id": i, "options": c}
            for (ctx, i), c in self.configs.items()
            if ctx == "config_entry"
        ]

    async def get_lovelace_config(self, url_path: str | None = None) -> dict[str, Any] | None:
        return self.configs.get(("lovelace", url_path or ""))

    # --- writes ----------------------------------------------------------
    async def rename_entity_id(self, old: str, new: str) -> None:
        self.entities[self.entities.index(old)] = new

    async def rename_device_name(self, device_id: str, name: str | None) -> None:
        self.devices[device_id]["name_by_user"] = name

    async def update_device_area(self, device_id: str, area_id: str | None) -> None:
        self.devices[device_id]["area_id"] = area_id

    async def update_entity_settings(self, entity_id: str, fields: dict[str, Any]) -> None:
        self.entity_settings.setdefault(entity_id, {}).update(copy.deepcopy(fields))

    async def set_device_labels(self, device_id: str, label_ids: list[str]) -> None:
        self.devices[device_id]["labels"] = list(label_ids)

    def _put(self, context: str, item_id: str, config: dict[str, Any]) -> None:
        if (context, item_id) in self.fail_writes_for:
            raise RuntimeError("read-only")
        self.configs[(context, item_id)] = copy.deepcopy(config)

    async def update_automation(self, item_id: str, config: dict[str, Any]) -> None:
        self._put("automation", item_id, config)

    async def update_script(self, item_id: str, config: dict[str, Any]) -> None:
        self._put("script", item_id, config)

    async def update_scene(self, item_id: str, config: dict[str, Any]) -> None:
        self._put("scene", item_id, config)

    async def save_lovelace_config(
        self, config: dict[str, Any], url_path: str | None = None
    ) -> None:
        self._put("lovelace", url_path or "", config)

    async def update_config_entry_options(self, entry_id: str, options: dict[str, Any]) -> None:
        self._put("config_entry", entry_id, options)


class FakeZ2M:
    def __init__(self) -> None:
        self.names: list[str] = []

    async def get_devices(self) -> list[dict[str, Any]]:
        return [{"friendly_name": n} for n in self.names]

    async def rename_device(self, current: str, new: str) -> None:
        self.names[self.names.index(current)] = new


def add_removal_support(ha: "FakeHA") -> None:
    """Give a FakeHA the device/entity removal and Z2M reload calls the wizards use."""
    ha.removed: list[str] = []

    async def remove_device(device_id: str) -> None:
        ha.removed.append(device_id)

    async def remove_zha_device(ieee: str) -> None:
        ha.removed.append(ieee)

    async def delete_entity(entity_id: str) -> None:
        ha.entities.remove(entity_id)

    async def get_z2m_config_entry_id() -> str:
        return "z2m-entry"

    async def reload_config_entry(entry_id: str) -> None:
        ha.removed.append(f"reload:{entry_id}")

    ha.remove_device = remove_device
    ha.remove_zha_device = remove_zha_device
    ha.delete_entity = delete_entity
    ha.get_z2m_config_entry_id = get_z2m_config_entry_id
    ha.reload_config_entry = reload_config_entry
