"""Plan for recreate-entity-ids: which entities, and (later) which renames.

See ``guides/recreate-entity-ids.md``.
"""

from fnmatch import fnmatchcase
from typing import Any


def select_entities(
    entity_registry: list[dict[str, Any]],
    device_registry: list[dict[str, Any]],
    *,
    device_ids: list[str] | None = None,
    area_ids: list[str] | None = None,
    entity_ids: list[str] | None = None,
    everything: bool = False,
    domains: list[str] | None = None,
    excludes: list[str] | None = None,
) -> list[str]:
    """Entity IDs in scope, in registry order.

    A scope is required: devices, areas and entities add up, or ``everything``. An entity is in
    an area when it has that area itself, or has none and its device does. Disabled entities are
    included (their IDs may still be referenced). ``domains`` keeps only those domains and
    ``excludes`` (glob patterns on the entity ID) removes entities after that.
    """
    if not (everything or device_ids or area_ids or entity_ids):
        raise ValueError("Choose a scope: a device, an area, an entity or everything.")

    known = {e["entity_id"] for e in entity_registry}
    for entity_id in entity_ids or []:
        if entity_id not in known:
            raise ValueError(f"Entity '{entity_id}' not found in the HA entity registry.")

    device_area = {d["id"]: d.get("area_id") for d in device_registry}
    wanted_devices, wanted_areas = set(device_ids or []), set(area_ids or [])
    wanted_entities = set(entity_ids or [])

    selected = []
    for entry in entity_registry:
        entity_id = entry["entity_id"]
        area = entry.get("area_id") or device_area.get(entry.get("device_id"))
        in_scope = (
            everything
            or entity_id in wanted_entities
            or entry.get("device_id") in wanted_devices
            or (area is not None and area in wanted_areas)
        )
        if not in_scope:
            continue
        if domains and entity_id.partition(".")[0] not in domains:
            continue
        if any(fnmatchcase(entity_id, pattern) for pattern in excludes or []):
            continue
        selected.append(entity_id)
    return selected
