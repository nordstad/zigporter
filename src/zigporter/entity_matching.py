"""Pair new entities with the stale entities they replaced after a migration."""

import re
from collections.abc import Collection

_NUMERIC_SUFFIX_PAT = re.compile(r"^(.+)_\d+$")


def _split(entity_id: str) -> tuple[str, str]:
    domain, _, object_id = entity_id.partition(".")
    return domain, object_id


def _is_area_variant(a: str, b: str) -> bool:
    """True if one object ID is the other with extra leading words (e.g. an area prefix)."""
    return a != b and (a.endswith(f"_{b}") or b.endswith(f"_{a}"))


def match_stale_entities(
    new_ids: Collection[str],
    stale_ids: Collection[str],
    occupied_ids: Collection[str] | None = None,
) -> list[tuple[str, str]]:
    """Return ``(new_id, stale_id)`` pairs where the new entity should take the stale ID.

    ``stale_ids`` are the entities of the old device. ``occupied_ids`` optionally widens the
    set of IDs that count as an occupied base for the numeric-suffix rule.

    Two rules, applied in order, ambiguous matches are skipped:

    1. Numeric suffix: ``sensor.x_2`` pairs with ``sensor.x`` when HA appended ``_2`` because
       the old entity still held ``sensor.x``.
    2. Area prefix: HA now puts the area in new entity IDs by default, so
       ``sensor.attic_temperature`` and ``sensor.vind_attic_temperature`` never collide and no
       suffix appears. They pair when they share a domain and one object ID ends with the other.
    """
    stale = set(stale_ids)
    occupied = stale | set(occupied_ids or ())
    pairs: list[tuple[str, str]] = []
    claimed_new: set[str] = set()
    claimed_stale: set[str] = set()

    for new_id in new_ids:
        m = _NUMERIC_SUFFIX_PAT.match(new_id)
        if m and m.group(1) in occupied and m.group(1) not in claimed_stale:
            pairs.append((new_id, m.group(1)))
            claimed_new.add(new_id)
            claimed_stale.add(m.group(1))

    open_new = [n for n in new_ids if n not in claimed_new and n not in stale]
    open_stale = [s for s in stale if s not in claimed_stale]

    def candidates(entity_id: str, pool: list[str]) -> list[str]:
        domain, object_id = _split(entity_id)
        return [
            other
            for other in pool
            if _split(other)[0] == domain and _is_area_variant(object_id, _split(other)[1])
        ]

    for new_id in open_new:
        found = candidates(new_id, open_stale)
        if len(found) == 1 and len(candidates(found[0], open_new)) == 1:
            pairs.append((new_id, found[0]))

    return pairs
