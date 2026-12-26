"""Plan for recreate-entity-ids: which entities, and (later) which renames.

See ``guides/recreate-entity-ids.md``.
"""

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from typing import Any

from zigporter.ha_client import HAClient, is_yaml_mode
from zigporter.journal import Journal
from zigporter.rename_plan import HASnapshot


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


# ---------------------------------------------------------------------------
# Renames: conflicts and order
# ---------------------------------------------------------------------------


@dataclass
class SkippedRename:
    entity_id: str
    wanted: str
    reason: str


def order_renames(
    candidates: dict[str, str], existing: set[str]
) -> tuple[list[tuple[str, str]], list[SkippedRename]]:
    """Drop renames that cannot be done and put the rest in an order that always works.

    ``candidates`` maps current → wanted ID; ``existing`` is every entity ID in the registry.
    Dropped: two entities wanting the same ID, a wanted ID held by an entity that is not being
    renamed away, and cycles (``a → b`` with ``b → a``, or a chain that ends in one).
    A chain (``a → b`` with ``b → c``) is fine: ``b → c`` goes first.
    """
    active = dict(candidates)
    skipped: list[SkippedRename] = []

    def drop(entity_id: str, reason: str) -> None:
        skipped.append(SkippedRename(entity_id, active.pop(entity_id), reason))

    changed = True
    while changed:  # dropping one rename can make another one's target "held"
        changed = False
        wanted_by: dict[str, list[str]] = {}
        for src, dst in active.items():
            wanted_by.setdefault(dst, []).append(src)
        for src, dst in list(active.items()):
            if len(wanted_by[dst]) > 1:
                others = ", ".join(s for s in wanted_by[dst] if s != src)
                drop(src, f"{others} wants the same new ID")
                changed = True
            elif dst in existing and dst not in active:
                drop(src, f"{dst} is held by an entity that is not renamed")
                changed = True

    taken = set(existing)
    ordered: list[tuple[str, str]] = []
    pending = dict(active)
    while True:
        ready = [(s, d) for s, d in pending.items() if d not in taken]
        if not ready:
            break
        for src, dst in ready:
            ordered.append((src, dst))
            taken.discard(src)
            taken.add(dst)
            del pending[src]
    for src, dst in pending.items():
        skipped.append(SkippedRename(src, dst, "part of a rename cycle"))
    return ordered, skipped


# ---------------------------------------------------------------------------
# References: one scan and one write per config
# ---------------------------------------------------------------------------

_ENTITY_ID_PAT = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")


def deep_replace_map(node: Any, mapping: dict[str, str]) -> Any:
    """Replace exact entity IDs (keys and values) by ``mapping`` all at once.

    Replacing pair by pair would turn ``a`` into ``c`` when ``a → b`` and ``b → c`` are both
    in the map; here every ID is looked up once in the original.
    """
    if isinstance(node, str):
        return mapping.get(node, node)
    if isinstance(node, dict):
        return {mapping.get(k, k): deep_replace_map(v, mapping) for k, v in node.items()}
    if isinstance(node, list):
        return [deep_replace_map(item, mapping) for item in node]
    return node


def scan_ids(node: Any, wanted: set[str]) -> tuple[Counter[str], set[str]]:
    """One walk: exact matches per wanted ID, and wanted IDs seen inside longer strings.

    The second set are references in text (Jinja templates) that ``deep_replace_map`` leaves
    alone. An ID counts only as a whole token, so ``light.a`` does not match ``light.a_2``.
    """
    exact: Counter[str] = Counter()
    embedded: set[str] = set()

    def walk(n: Any) -> None:
        if isinstance(n, str):
            if n in wanted:
                exact[n] += 1
            elif "." in n:
                embedded.update(t for t in _ENTITY_ID_PAT.findall(n) if t in wanted)
        elif isinstance(n, dict):
            for key, value in n.items():
                if key in wanted:
                    exact[key] += 1
                walk(value)
        elif isinstance(n, list):
            for item in n:
                walk(item)

    walk(node)
    return exact, embedded


@dataclass
class RecreateRewrite:
    """One config and every rename it needs, written once."""

    context: str
    name: str
    item_id: str
    raw_config: dict[str, Any] = field(repr=False)
    mapping: dict[str, str]
    occurrences: int


@dataclass
class RecreatePlan:
    renames: list[tuple[str, str]]  # in an order that never needs a taken ID
    skipped: list[SkippedRename]
    unchanged: int
    rewrites: list[RecreateRewrite]
    templates: list[tuple[str, str, list[str]]]  # (context, name, entity IDs mentioned in text)
    yaml_mode_dashboard_names: list[str] = field(default_factory=list)
    not_scanned: dict[str, list[str]] = field(default_factory=dict)

    @property
    def total_occurrences(self) -> int:
        return sum(r.occurrences for r in self.rewrites)


def _configs(snapshot: HASnapshot) -> Iterator[tuple[str, str, str, dict[str, Any]]]:
    """(context, name, item_id, config) for everything that can mention an entity."""
    for auto in snapshot.automations:
        yield "automation", auto.get("alias") or auto.get("id", "?"), str(auto.get("id", "")), auto
    for script in snapshot.scripts:
        yield (
            "script",
            script.get("alias") or script.get("id", "?"),
            str(script.get("id", "")),
            script,
        )
    for scene in snapshot.scenes:
        yield "scene", scene.get("name") or scene.get("id", "?"), str(scene.get("id", "")), scene
    for url_path, config in zip(snapshot.url_paths, snapshot.lovelace_configs, strict=True):
        if config is not None and not is_yaml_mode(config):
            title = snapshot.titles.get(url_path, url_path or "Overview")
            yield "lovelace", title, url_path or "", config
    for entry in snapshot.config_entries:
        options = entry.get("options") or {}
        name = entry.get("title") or entry.get("entry_id", "?")
        yield "config_entry", name, entry["entry_id"], options


def _plan_rewrites(
    snapshot: HASnapshot, mapping: dict[str, str]
) -> tuple[list[RecreateRewrite], list[tuple[str, str, list[str]]]]:
    """The configs that mention a key of ``mapping``, and those that only quote it in text."""
    wanted = set(mapping)
    rewrites: list[RecreateRewrite] = []
    templates: list[tuple[str, str, list[str]]] = []
    for context, name, item_id, config in _configs(snapshot):
        exact, embedded = scan_ids(config, wanted)
        if exact:
            rewrites.append(
                RecreateRewrite(
                    context,
                    name,
                    item_id,
                    config,
                    {k: mapping[k] for k in exact},
                    sum(exact.values()),
                )
            )
        if embedded:
            templates.append((context, name, sorted(embedded)))
    return rewrites, templates


def build_reference_fix_plan(snapshot: HASnapshot, mapping: dict[str, str]) -> RecreatePlan:
    """Rewrite references from ``mapping`` keys to values without renaming any entity."""
    rewrites, templates = _plan_rewrites(snapshot, mapping)
    return RecreatePlan(
        renames=[],
        skipped=[],
        unchanged=0,
        rewrites=rewrites,
        templates=templates,
        not_scanned=snapshot.not_scanned,
    )


def build_recreate_plan(
    snapshot: HASnapshot, suggestions: dict[str, str], selected: list[str]
) -> RecreatePlan:
    """``suggestions`` is HA's ``current → automatic`` map; ``selected`` the entities in scope."""
    candidates = {e: suggestions[e] for e in selected if suggestions.get(e) and suggestions[e] != e}
    existing = {e["entity_id"] for e in snapshot.entity_registry}
    renames, skipped = order_renames(candidates, existing)
    mapping = dict(renames)

    rewrites, templates = _plan_rewrites(snapshot, mapping)

    return RecreatePlan(
        renames=renames,
        skipped=skipped,
        unchanged=len(selected) - len(candidates),
        rewrites=rewrites,
        templates=templates,
        yaml_mode_dashboard_names=[
            snapshot.titles.get(p, p or "Overview")
            for p, c in zip(snapshot.url_paths, snapshot.lovelace_configs, strict=True)
            if is_yaml_mode(c)
        ],
        not_scanned=snapshot.not_scanned,
    )


# ---------------------------------------------------------------------------
# Apply
# ---------------------------------------------------------------------------


async def execute_recreate(
    ha_client: HAClient, plan: RecreatePlan, journal: Journal | None = None
) -> tuple[Journal, list[str]]:
    """Rename the entities, then rewrite each config once. Every step is journaled.

    If a step fails the exception propagates; what was done is already in the changeset, so
    ``zigporter undo`` can reverse it. Returns the journal and warnings for configs that could
    not be written (a read-only dashboard).
    """
    if journal is None:
        journal = Journal(
            ha_client, "recreate-entity-ids", f"{len(plan.renames)} entity ID(s) recreated"
        )
    warnings: list[str] = []

    for old_id, new_id in plan.renames:
        await journal.rename_entity_id(old_id, new_id)

    for rewrite in plan.rewrites:
        patched = deep_replace_map(rewrite.raw_config, rewrite.mapping)
        try:
            await journal.write_config(rewrite.context, rewrite.item_id, patched)
        except RuntimeError:
            if rewrite.context != "lovelace":
                raise
            warnings.append(
                f"dashboard {rewrite.name!r}: skipped (dashboard is read-only, update manually)"
            )
    return journal, warnings
