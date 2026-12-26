"""Reverse a recorded changeset (see ``guides/undo-log.md``).

Planning and executing are separate so ``--dry-run`` can show exactly what would happen.
Operations are reversed last to first. Before reversing one, the current value in HA is compared
with what the command left behind (the "drift check"): if someone changed it since, the
operation is skipped unless the caller forces it. An operation whose current value already
equals its "before" is marked done without writing anything, so an interrupted undo can simply
be run again.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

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
    save_changeset,
)
from zigporter.journal import read_config, write_config

Action = Literal["undo", "already", "drift", "irreversible", "done"]


@dataclass
class UndoStep:
    op: Op
    action: Action
    description: str
    reason: str = ""


def describe(op: Op) -> str:
    """One line saying what the operation did (the undo reverses it)."""
    if isinstance(op, EntityIdOp):
        return f"entity {op.old} → {op.new}"
    if isinstance(op, DeviceNameOp):
        return f"device {op.device_id}: name {op.before!r} → {op.after!r}"
    if isinstance(op, DeviceAreaOp):
        return f"device {op.device_id}: area {op.before!r} → {op.after!r}"
    if isinstance(op, DeviceLabelsOp):
        return f"device {op.device_id}: labels {op.before} → {op.after}"
    if isinstance(op, EntitySettingsOp):
        return f"entity {op.entity_id}: {', '.join(op.after)} changed"
    if isinstance(op, ConfigWriteOp):
        return f"{op.context} {op.item_id or '(default)'} edited"
    if isinstance(op, Z2MNameOp):
        return f"Z2M name {op.before!r} → {op.after!r}"
    return op.description


def _norm(value: Any) -> Any:
    """HA keeps aliases and labels as sets and an unset name as None or empty."""
    if isinstance(value, (list, set)):
        return sorted(value)
    return value or None


async def _current_state(
    op: Op, ha: HAClient, z2m: Any, cache: dict[str, Any]
) -> tuple[bool, bool, str]:
    """Return ``(is_after, is_before, why_not)`` for the live value of one operation."""
    if isinstance(op, EntityIdOp):
        if "entities" not in cache:
            cache["entities"] = {e["entity_id"] for e in await ha.get_entity_registry()}
        has_old, has_new = op.old in cache["entities"], op.new in cache["entities"]
        return has_new and not has_old, has_old and not has_new, "the entity no longer matches"
    if isinstance(op, (DeviceNameOp, DeviceAreaOp)):
        if "devices" not in cache:
            cache["devices"] = {d["id"]: d for d in await ha.get_device_registry()}
        device = cache["devices"].get(op.device_id)
        if device is None:
            return False, False, "the device no longer exists"
        key = "name_by_user" if isinstance(op, DeviceNameOp) else "area_id"
        current = device.get(key) or None
        return current == (op.after or None), current == (op.before or None), f"{key} was changed"
    if isinstance(op, DeviceLabelsOp):
        if "devices" not in cache:
            cache["devices"] = {d["id"]: d for d in await ha.get_device_registry()}
        device = cache["devices"].get(op.device_id)
        if device is None:
            return False, False, "the device no longer exists"
        current = sorted(device.get("labels") or [])
        return current == sorted(op.after), current == sorted(op.before), "labels were changed"
    if isinstance(op, EntitySettingsOp):
        try:
            entry = await ha.get_entity_entry(op.entity_id)
        except RuntimeError:
            return False, False, "the entity no longer exists"
        current = {key: _norm(entry.get(key)) for key in op.after}
        return (
            current == {k: _norm(v) for k, v in op.after.items()},
            current == {k: _norm(v) for k, v in op.before.items()},
            "its settings were changed",
        )
    if isinstance(op, ConfigWriteOp):
        current = await read_config(ha, op.context, op.item_id)
        if current is None:
            return False, False, "the item no longer exists"
        return current == op.after, current == op.before, "it was edited since"
    if isinstance(op, Z2MNameOp):
        if z2m is None:
            return False, False, "no Zigbee2MQTT connection"
        if "z2m" not in cache:
            cache["z2m"] = {d.get("friendly_name") for d in await z2m.get_devices()}
        names = cache["z2m"]
        return op.after in names, op.before in names and op.after not in names, "name changed"
    return False, False, ""


async def plan_undo(ha: HAClient, changeset: Changeset, z2m: Any = None) -> list[UndoStep]:
    """Work out, without changing anything, what undoing the changeset would do."""
    cache: dict[str, Any] = {}
    steps: list[UndoStep] = []
    for op in reversed(changeset.ops):
        if isinstance(op, IrreversibleOp):
            steps.append(UndoStep(op, "irreversible", describe(op)))
        elif op.undone:
            steps.append(UndoStep(op, "done", describe(op)))
        else:
            is_after, is_before, why = await _current_state(op, ha, z2m, cache)
            if is_before:
                steps.append(UndoStep(op, "already", describe(op)))
            elif is_after:
                steps.append(UndoStep(op, "undo", describe(op)))
                if isinstance(op, EntityIdOp):
                    # Later (earlier-made) steps are checked as if this one were already
                    # reversed: a chain such as a → a_old, then b → a depends on it.
                    cache["entities"] = (cache["entities"] - {op.new}) | {op.old}
            else:
                steps.append(UndoStep(op, "drift", describe(op), why))
    return steps


async def _reverse(op: Op, ha: HAClient, z2m: Any) -> None:
    if isinstance(op, EntityIdOp):
        await ha.rename_entity_id(op.new, op.old)
    elif isinstance(op, DeviceNameOp):
        await ha.rename_device_name(op.device_id, op.before)
    elif isinstance(op, DeviceAreaOp):
        await ha.update_device_area(op.device_id, op.before)
    elif isinstance(op, DeviceLabelsOp):
        await ha.set_device_labels(op.device_id, op.before)
    elif isinstance(op, EntitySettingsOp):
        await ha.update_entity_settings(op.entity_id, op.before)
    elif isinstance(op, ConfigWriteOp):
        await write_config(ha, op.context, op.item_id, op.before)
    elif isinstance(op, Z2MNameOp):
        await z2m.rename_device(op.after, op.before)


@dataclass
class UndoResult:
    undone: int = 0
    skipped: int = 0
    failed: int = 0


async def execute_undo(
    ha: HAClient,
    changeset: Changeset,
    steps: list[UndoStep],
    history_dir: Path,
    z2m: Any = None,
    force: bool = False,
    on_step: Any = None,
) -> UndoResult:
    """Reverse the planned steps. Each finished operation is saved, so a crash is resumable."""
    result = UndoResult()
    for step in steps:
        if step.action == "already":
            step.op.undone = True
            save_changeset(changeset, history_dir)
            outcome = "already"
        elif step.action == "undo" or (step.action == "drift" and force):
            try:
                await _reverse(step.op, ha, z2m)
            except (RuntimeError, OSError) as exc:
                step.reason = str(exc)
                result.failed += 1
                outcome = "failed"
            else:
                step.op.undone = True
                save_changeset(changeset, history_dir)
                result.undone += 1
                outcome = "undone"
        elif step.action == "done":
            outcome = "done"
        else:  # drift without --force, or irreversible
            result.skipped += 1
            outcome = "skipped"
        if on_step is not None:
            on_step(step, outcome)
    return result
