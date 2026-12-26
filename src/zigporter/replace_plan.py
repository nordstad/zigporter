"""Plan and apply replace-device: point everything at the new device's entities.

See ``guides/replace-device.md``. Nothing is renamed: references to each old entity are
rewritten to its partner, and settings the old side has and the new side lacks are copied.
Every write goes through the journal, so ``zigporter undo`` reverses it.
"""

from dataclasses import dataclass, field
from typing import Any

from zigporter.ha_client import HAClient, is_yaml_mode
from zigporter.journal import Journal
from zigporter.rename_plan import (
    HASnapshot,
    apply_location_update,
    build_rename_plan_from_snapshot,
)

ENTITY_FIELDS = ("name", "aliases", "icon", "labels", "area_id")


@dataclass
class ConfigRewrite:
    """One automation, script, scene, dashboard or helper, with every pair it mentions."""

    context: str
    name: str
    item_id: str
    raw_config: dict[str, Any] = field(repr=False)
    pairs: list[tuple[str, str]] = field(default_factory=list)
    occurrences: int = 0


@dataclass
class ReplacePlan:
    old_device_id: str
    new_device_id: str
    pairs: list[tuple[str, str]]  # (old entity_id, new entity_id)
    rewrites: list[ConfigRewrite]
    entity_settings: dict[str, dict[str, Any]]  # new entity_id -> fields to set
    device_settings: dict[str, Any]  # fields to set on the new device
    jinja_template_names: list[tuple[str, str]] = field(default_factory=list)
    yaml_mode_dashboard_names: list[str] = field(default_factory=list)
    old_name: str = ""
    new_name: str = ""
    keep_ids: bool = False  # the new entities take the old IDs instead of references moving
    remove_old: bool = False
    not_scanned: dict[str, list[str]] = field(default_factory=dict)

    @property
    def total_occurrences(self) -> int:
        return sum(r.occurrences for r in self.rewrites)


def _missing_on_new(old: dict[str, Any], new: dict[str, Any], keys: tuple[str, ...]) -> dict:
    """Values the old side has and the new side lacks. Existing values on the new side win."""
    return {k: old[k] for k in keys if old.get(k) and not new.get(k)}


def _device_name(device: dict[str, Any]) -> str:
    return device.get("name_by_user") or device.get("name") or device["id"]


def build_replace_plan(
    snapshot: HASnapshot,
    pairs: list[tuple[str, str]],
    old_device: dict[str, Any],
    new_device: dict[str, Any],
    entries: dict[str, dict[str, Any]],
    keep_ids: bool = False,
    remove_old: bool = False,
) -> ReplacePlan:
    """``entries`` maps every entity in ``pairs`` to its full registry entry (with aliases).

    With ``keep_ids`` nothing is rewritten: the new entities will take the old IDs, so the
    references stay as they are. The old IDs must then not be taken by anyone else.
    """
    existing = {e["entity_id"] for e in snapshot.entity_registry}
    for _, new_id in pairs:
        if new_id not in existing:
            raise ValueError(f"Entity '{new_id}' not found in the HA entity registry.")

    if keep_ids:
        for old_id, _ in pairs:
            if f"{old_id}_old" in existing:
                raise ValueError(f"Entity '{old_id}_old' already exists; --keep-ids needs it free.")

    merged: dict[tuple[str, str], ConfigRewrite] = {}
    jinja: list[tuple[str, str]] = []
    for old_id, new_id in pairs:
        plan = build_rename_plan_from_snapshot(snapshot, old_id, new_id, allow_existing_new=True)
        if keep_ids:
            continue
        for loc in plan.locations:
            rewrite = merged.setdefault(
                (loc.context, loc.item_id),
                ConfigRewrite(loc.context, loc.name, loc.item_id, loc.raw_config),
            )
            rewrite.pairs.append((old_id, new_id))
            rewrite.occurrences += loc.occurrences
        jinja.extend(n for n in plan.jinja_template_names if n not in jinja)

    entity_settings = {}
    for old_id, new_id in pairs:
        fields = _missing_on_new(entries[old_id], entries[new_id], ENTITY_FIELDS)
        if fields:
            entity_settings[new_id] = fields

    return ReplacePlan(
        old_device_id=old_device["id"],
        new_device_id=new_device["id"],
        pairs=pairs,
        rewrites=list(merged.values()),
        entity_settings=entity_settings,
        device_settings=_missing_on_new(
            old_device, new_device, ("name_by_user", "area_id", "labels")
        ),
        jinja_template_names=jinja,
        yaml_mode_dashboard_names=[
            snapshot.titles.get(p, p or "Overview")
            for p, c in zip(snapshot.url_paths, snapshot.lovelace_configs, strict=True)
            if is_yaml_mode(c)
        ],
        old_name=_device_name(old_device),
        new_name=_device_name(new_device),
        keep_ids=keep_ids,
        not_scanned=snapshot.not_scanned,
        remove_old=remove_old,
    )


async def execute_replace(
    ha_client: HAClient, plan: ReplacePlan, journal: Journal | None = None
) -> tuple[Journal, list[str]]:
    """Apply the plan. Returns the journal and warnings for configs that could not be written."""
    if journal is None:
        journal = Journal(ha_client, "replace-device", f"{plan.old_name} → {plan.new_name}")
    warnings: list[str] = []

    # Settings first: they are keyed by the new entity IDs, which --keep-ids changes below.
    for entity_id, fields in plan.entity_settings.items():
        await journal.update_entity_settings(entity_id, fields)
    device = plan.device_settings
    if "name_by_user" in device:
        await journal.rename_device_name(plan.new_device_id, device["name_by_user"])
    if "area_id" in device:
        await journal.update_device_area(plan.new_device_id, device["area_id"])
    if "labels" in device:
        await journal.set_device_labels(plan.new_device_id, list(device["labels"]))

    if plan.keep_ids:
        for old_id, new_id in plan.pairs:
            await journal.rename_entity_id(old_id, f"{old_id}_old")
            await journal.rename_entity_id(new_id, old_id)
    for rewrite in plan.rewrites:
        warning = await apply_location_update(
            ha_client,
            rewrite.context,
            rewrite.item_id,
            rewrite.raw_config,
            rewrite.pairs,
            journal,
        )
        if warning:
            warnings.append(f"{rewrite.context} {rewrite.name!r}: {warning}")

    if plan.remove_old:
        await ha_client.remove_device(plan.old_device_id)
        journal.record_irreversible(f"removed device {plan.old_name!r} ({plan.old_device_id})")
    return journal, warnings
