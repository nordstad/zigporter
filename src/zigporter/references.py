"""Find the entity and device references in an automation, script, scene or dashboard config.

Pure functions: no I/O. ``zigporter audit`` (guides/audit.md) checks what they find against
the registries.
"""

import re
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from typing import Any

ENTITY_ID = "entity_id"
DEVICE_ID = "device_id"

_ENTITY_ID_PAT = re.compile(r"^[a-z_]+\.[a-z0-9_]+$")
_TEMPLATE_CALL_PAT = re.compile(
    r"\b(?:states|is_state|state_attr|is_state_attr|has_value|state_translated)"
    r"\(\s*(['\"])([a-z_]+\.[a-z0-9_]+)\1"
)
# ``action``, ``service``, ``trigger`` and ``condition`` can hold ``light.turn_on`` or
# ``sun.sunset``: a service, trigger or condition type, which looks like an entity ID
_SERVICE_KEYS = frozenset({"action", "service", "trigger", "condition"})
# ``camera.png`` in an ``image:`` value is a file name, not an entity
_FILE_EXTENSIONS = frozenset(
    {"png", "jpg", "jpeg", "gif", "svg", "webp", "mp3", "mp4", "yaml", "json", "html", "css", "js"}
)


@dataclass(frozen=True)
class Reference:
    kind: str  # ENTITY_ID or DEVICE_ID
    value: str
    path: str  # where in the config, e.g. ``triggers[1].entity_id``
    in_template: bool = False  # quoted inside a Jinja2 template function


def _is_entity_id(value: str, domains: Collection[str], services: Collection[str]) -> bool:
    if not _ENTITY_ID_PAT.match(value) or value in services:
        return False
    domain, _, object_id = value.partition(".")
    return domain in domains and object_id not in _FILE_EXTENSIONS


def _walk(node: Any, path: str, key: str | None) -> Iterator[tuple[str, str | None, str]]:
    """Yield ``(path, parent key, string)`` for every string value and every dict key."""
    if isinstance(node, str):
        yield path, key, node
    elif isinstance(node, dict):
        for k, v in node.items():
            child = f"{path}.{k}" if path else str(k)
            if isinstance(k, str):
                yield child, None, k
            yield from _walk(v, child, str(k))
    elif isinstance(node, list):
        for i, item in enumerate(node):
            yield from _walk(item, f"{path}[{i}]", key)


def extract_references(
    config: Any,
    entity_domains: Collection[str],
    service_names: Collection[str] = (),
) -> list[Reference]:
    """Return every entity and device reference in ``config``.

    A string is an entity reference when it is exactly ``domain.object_id`` and ``domain`` is
    in ``entity_domains``, as a value or a dict key. Values under ``action``, ``service``, ``trigger`` and ``condition``
    and anything in ``service_names`` are skipped. ``entity_id`` values may hold several IDs
    separated by commas. Under ``device_id`` the value is a device reference. Inside a string
    that holds a template (``{{`` or ``{%``), the quoted first argument of ``states()``,
    ``is_state()``, ``state_attr()``, ``is_state_attr()``, ``has_value()`` and
    ``state_translated()`` is an entity reference marked ``in_template``. Other text that
    merely contains an ID is not a reference.
    """
    found: list[Reference] = []
    for path, key, text in _walk(config, "", None):
        if key == DEVICE_ID:
            if text and "{{" not in text and "{%" not in text:
                found.append(Reference(DEVICE_ID, text, path))
            continue
        if key in _SERVICE_KEYS:
            continue
        candidates = [t.strip() for t in text.split(",")] if key == ENTITY_ID else [text]
        for candidate in candidates:
            if _is_entity_id(candidate, entity_domains, service_names):
                found.append(Reference(ENTITY_ID, candidate, path))
        if "{{" in text or "{%" in text:
            for match in _TEMPLATE_CALL_PAT.finditer(text):
                if _is_entity_id(match.group(2), entity_domains, service_names):
                    found.append(Reference(ENTITY_ID, match.group(2), path, in_template=True))
    return found
