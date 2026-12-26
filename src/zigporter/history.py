"""Changesets for the undo log: what a command changed in Home Assistant, and how to reverse it.

One changeset per command run is stored as JSON in ``~/.config/zigporter/history/<id>.json``.
See ``guides/undo-log.md`` for the design.
"""

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field


class EntityIdOp(BaseModel):
    kind: Literal["entity_id"] = "entity_id"
    old: str
    new: str
    undone: bool = False


class DeviceNameOp(BaseModel):
    kind: Literal["device_name"] = "device_name"
    device_id: str
    before: str | None  # None = the device had no user-set name
    after: str
    undone: bool = False


class DeviceAreaOp(BaseModel):
    kind: Literal["device_area"] = "device_area"
    device_id: str
    before: str | None
    after: str
    undone: bool = False


class DeviceLabelsOp(BaseModel):
    kind: Literal["device_labels"] = "device_labels"
    device_id: str
    before: list[str]
    after: list[str]
    undone: bool = False


class EntitySettingsOp(BaseModel):
    """User settings of one entity (name, icon, aliases, labels, area). Only changed keys."""

    kind: Literal["entity_settings"] = "entity_settings"
    entity_id: str
    before: dict[str, Any]
    after: dict[str, Any]
    undone: bool = False


class ConfigWriteOp(BaseModel):
    kind: Literal["config_write"] = "config_write"
    context: str  # automation, script, scene, lovelace, config_entry
    item_id: str
    before: dict[str, Any]
    after: dict[str, Any]
    undone: bool = False


class Z2MNameOp(BaseModel):
    kind: Literal["z2m_name"] = "z2m_name"
    before: str
    after: str
    undone: bool = False


class IrreversibleOp(BaseModel):
    """Something that happened but cannot be undone (device removed, device paired)."""

    kind: Literal["irreversible"] = "irreversible"
    description: str


Op = Annotated[
    EntityIdOp
    | DeviceNameOp
    | DeviceAreaOp
    | DeviceLabelsOp
    | EntitySettingsOp
    | ConfigWriteOp
    | Z2MNameOp
    | IrreversibleOp,
    Field(discriminator="kind"),
]


class Changeset(BaseModel):
    id: str
    command: str
    description: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(tz=UTC))
    ops: list[Op] = Field(default_factory=list)

    @property
    def status(self) -> Literal["applied", "partly-undone", "undone"]:
        """``undone`` once every reversible operation has been reversed."""
        reversible = [op for op in self.ops if not isinstance(op, IrreversibleOp)]
        done = sum(1 for op in reversible if op.undone)
        if reversible and done == len(reversible):
            return "undone"
        if done:
            return "partly-undone"
        if not reversible and self.ops:
            return "undone"  # nothing here can be reversed
        return "applied"


def new_changeset_id(command: str, now: datetime | None = None) -> str:
    """A sortable id such as ``20261226-141500-rename-entity``."""
    stamp = (now or datetime.now(tz=UTC)).strftime("%Y%m%d-%H%M%S")
    return f"{stamp}-{command}"


def save_changeset(changeset: Changeset, history_dir: Path) -> Path:
    """Write the changeset file. The directory is private to the user: it holds full configs."""
    history_dir.mkdir(parents=True, exist_ok=True)
    history_dir.chmod(0o700)
    path = history_dir / f"{changeset.id}.json"
    tmp = path.with_suffix(".json.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(changeset.model_dump_json(indent=2))
    tmp.replace(path)  # atomic, so a crash never leaves a half-written changeset
    return path


def load_changeset(history_dir: Path, changeset_id: str) -> Changeset:
    return Changeset.model_validate_json((history_dir / f"{changeset_id}.json").read_text())


def list_changesets(history_dir: Path) -> list[Changeset]:
    """All changesets, newest first. Files that cannot be read are skipped."""
    if not history_dir.exists():
        return []
    result: list[Changeset] = []
    for path in sorted(history_dir.glob("*.json"), reverse=True):
        try:
            result.append(Changeset.model_validate_json(path.read_text()))
        except ValueError:
            continue
    return result
