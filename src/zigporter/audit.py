"""Find references to entities and devices that do not exist (guides/audit.md).

Pure functions over data that was already fetched: nothing here talks to Home Assistant.
"""

import re
from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass, field, replace
from typing import Any

from zigporter.entity_matching import match_stale_entities
from zigporter.ha_client import is_yaml_mode
from zigporter.references import DEVICE_ID, extract_references
from zigporter.rename_plan import HASnapshot

_NUMERIC_SUFFIX_PAT = re.compile(r"^(.+)_\d+$")

MISSING = "missing"  # in no registry and no state: broken
DISABLED = "disabled"  # the entity exists but is disabled: warning
ORPHANED = "orphaned"  # the state is ``restored``, its integration is gone: warning

KINDS = ("automation", "script", "scene", "dashboard", "helper")


@dataclass(frozen=True)
class AuditItem:
    kind: str  # one of KINDS
    name: str
    item_id: str
    config: Any


@dataclass(frozen=True)
class Finding:
    item_kind: str
    item_name: str
    item_id: str
    path: str
    ref_kind: str  # ``entity_id`` or ``device_id``
    value: str
    status: str  # MISSING, DISABLED or ORPHANED
    in_template: bool = False
    suggestion: str | None = None  # the one entity that probably replaced a missing one
    similar: tuple[str, ...] = ()  # other entities with a similar name; hints, never applied

    @property
    def broken(self) -> bool:
        return self.status == MISSING


@dataclass
class Coverage:
    """What was and was not looked at, so a clean result is not mistaken for a full one."""

    audited: Counter[str] = field(default_factory=Counter)  # configs read, by kind
    not_audited: dict[str, list[str]] = field(default_factory=dict)  # unreadable, by kind
    yaml_dashboards: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        out = []
        for kind in KINDS:
            read = self.audited[kind]
            skipped = len(self.not_audited.get(kind, []))
            if kind == "dashboard":
                skipped = len(self.yaml_dashboards)
            if not (read or skipped):
                continue
            line = f"{read + skipped} {kind}(s)"
            if skipped:
                line += f" ({read} read, {skipped} defined in YAML, not audited)"
            out.append(line)
        return out


@dataclass
class AuditResult:
    findings: list[Finding]
    references_checked: int
    coverage: Coverage

    @property
    def suggestions(self) -> dict[str, str]:
        return {f.value: f.suggestion for f in self.findings if f.suggestion}

    @property
    def broken(self) -> list[Finding]:
        return [f for f in self.findings if f.broken]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if not f.broken]


def items_from_snapshot(snapshot: HASnapshot) -> tuple[list[AuditItem], list[str]]:
    """Everything in the snapshot that can hold a reference, and the YAML-mode dashboards."""
    items = [
        AuditItem("automation", a.get("alias") or str(a.get("id", "?")), str(a.get("id")), a)
        for a in snapshot.automations
    ]
    items += [
        AuditItem("script", s.get("alias") or str(s.get("id", "?")), str(s.get("id")), s)
        for s in snapshot.scripts
    ]
    items += [
        AuditItem("scene", s.get("name") or str(s.get("id", "?")), str(s.get("id")), s)
        for s in snapshot.scenes
    ]
    yaml_dashboards: list[str] = []
    for url_path, config in zip(snapshot.url_paths, snapshot.lovelace_configs, strict=True):
        title = snapshot.titles.get(url_path, url_path or "Overview")
        if is_yaml_mode(config):
            yaml_dashboards.append(title)
        elif config:
            items.append(AuditItem("dashboard", title, url_path or "", config))
    items += [
        AuditItem("helper", e.get("title") or e["entry_id"], e["entry_id"], e["options"])
        for e in snapshot.config_entries
        if e.get("options")
    ]
    return items, yaml_dashboards


def _restored(state: dict[str, Any] | None) -> bool:
    return bool(state and state.get("attributes", {}).get("restored"))


def suggest_replacements(missing: Collection[str], existing: Collection[str]) -> dict[str, str]:
    """Map a missing entity ID to the one existing entity that probably replaced it.

    Same rules as the stale-entity matcher (a numeric suffix added after a re-pair, an area
    prefix), plus the reverse suffix case; a suggestion is made only when exactly one candidate exists, never a guess.
    """
    alive = set(existing)
    pairs = match_stale_entities(sorted(alive), sorted(missing))
    found = {gone: new for new, gone in pairs}

    # The reverse of the numeric-suffix rule: a reference to ``x_2`` when only ``x`` exists
    bases: dict[str, list[str]] = {}
    for gone in sorted(set(missing) - set(found)):
        match = _NUMERIC_SUFFIX_PAT.match(gone)
        if match and match.group(1) in alive:
            bases.setdefault(match.group(1), []).append(gone)
    taken = set(found.values())
    for base, gone_ids in bases.items():
        if len(gone_ids) == 1 and base not in taken:
            found[gone_ids[0]] = base
    return found


def _words(entity_id: str) -> set[str]:
    return {w for w in entity_id.partition(".")[2].split("_") if w and not w.isdigit()}


def similar_entities(
    missing: Collection[str], existing: Collection[str], limit: int = 3
) -> dict[str, list[str]]:
    """Existing entities of the same domain whose name shares its words with a missing one.

    A candidate has all the words of the missing ID (``switch.lego`` and
    ``switch.lego_car_lights``), or the other way round, or at least half of them in common.
    These are hints for a person to check: ``--fix`` never applies them.
    """
    by_domain: dict[str, list[str]] = {}
    for entity_id in existing:
        by_domain.setdefault(entity_id.partition(".")[0], []).append(entity_id)

    found: dict[str, list[str]] = {}
    for gone in missing:
        gone_words = _words(gone)
        scored = []
        for candidate in by_domain.get(gone.partition(".")[0], []):
            words = _words(candidate)
            common = gone_words & words
            if not common:
                continue
            score = len(common) / len(gone_words | words)
            if gone_words <= words or words <= gone_words or score >= 0.5:
                scored.append((-score, candidate))
        if scored:
            found[gone] = [c for _, c in sorted(scored)[:limit]]
    return found


def audit_references(
    snapshot: HASnapshot,
    states: list[dict[str, Any]],
    device_registry: list[dict[str, Any]],
    service_names: Collection[str] = (),
) -> AuditResult:
    """Check every reference in the snapshot against the registries and the states.

    An entity exists when it is in the entity registry *or* has a state (YAML-defined entities
    have no registry entry). Unavailable entities are not reported: ``zigporter stale`` covers
    them.
    """
    registry = {e["entity_id"]: e for e in snapshot.entity_registry}
    by_state = {s["entity_id"]: s for s in states}
    device_ids = {d["id"] for d in device_registry}
    domains = {i.partition(".")[0] for i in (*registry, *by_state)}

    items, yaml_dashboards = items_from_snapshot(snapshot)
    raw: list[Finding] = []
    checked = 0
    for item in items:
        for ref in extract_references(item.config, domains, service_names):
            checked += 1
            if ref.kind == DEVICE_ID:
                status = None if ref.value in device_ids else MISSING
            elif ref.value in registry:
                if registry[ref.value].get("disabled_by"):
                    status = DISABLED
                else:
                    status = ORPHANED if _restored(by_state.get(ref.value)) else None
            elif ref.value in by_state:
                status = ORPHANED if _restored(by_state[ref.value]) else None
            else:
                status = MISSING
            if status:
                raw.append(
                    Finding(
                        item.kind,
                        item.name,
                        item.item_id,
                        ref.path,
                        ref.kind,
                        ref.value,
                        status,
                        ref.in_template,
                    )
                )

    alive = {
        e
        for e in (*registry, *by_state)
        if not (registry.get(e, {}).get("disabled_by") or _restored(by_state.get(e)))
    }
    suggestions = suggest_replacements(
        {f.value for f in raw if f.broken and f.ref_kind != DEVICE_ID}, alive
    )
    similar = similar_entities(
        {f.value for f in raw if f.broken and f.ref_kind != DEVICE_ID}, alive
    )
    findings = [
        replace(
            f,
            suggestion=suggestions.get(f.value),
            similar=tuple(s for s in similar.get(f.value, []) if s != suggestions.get(f.value)),
        )
        for f in raw
    ]

    coverage = Coverage(
        audited=Counter(i.kind for i in items),
        not_audited={k: v for k, v in snapshot.not_scanned.items() if v},
        yaml_dashboards=yaml_dashboards,
    )
    return AuditResult(findings, checked, coverage)
