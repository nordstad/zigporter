"""Pair new entities with the stale entities they replaced after a migration."""

import re
from collections.abc import Callable, Collection
from dataclasses import dataclass, field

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


@dataclass(frozen=True)
class EntityInfo:
    """What the matcher knows about one entity. ``device_class`` is the effective one."""

    entity_id: str
    unique_id: str | None = None
    translation_key: str | None = None
    original_name: str | None = None
    device_class: str | None = None

    @property
    def domain(self) -> str:
        return _split(self.entity_id)[0]

    @property
    def keys(self) -> set[str]:
        """Identifiers that survive a change of device (and often of integration)."""
        keys: set[str] = set()
        if self.translation_key:
            keys.add(f"t:{self.translation_key}")
        if self.original_name:
            keys.add("n:" + re.sub(r"[^a-z0-9]+", "_", self.original_name.lower()).strip("_"))
        parts = re.split(r"[-_]", self.unique_id or "", maxsplit=1)
        if len(parts) == 2 and parts[1]:  # the tail after the device part of the unique_id
            keys.add(f"u:{parts[1]}")
        return keys


@dataclass
class ReplaceMatch:
    pairs: list[tuple[str, str]] = field(default_factory=list)  # (old_id, new_id)
    unmatched_old: list[str] = field(default_factory=list)
    unmatched_new: list[str] = field(default_factory=list)


def _unique_partners(
    old: list[EntityInfo], new: list[EntityInfo], related: Callable[[EntityInfo, EntityInfo], bool]
) -> list[tuple[EntityInfo, EntityInfo]]:
    """Pairs where each side has exactly one related partner on the other side."""
    pairs = []
    for o in old:
        found = [n for n in new if related(o, n)]
        if len(found) == 1 and sum(1 for x in old if related(x, found[0])) == 1:
            pairs.append((o, found[0]))
    return pairs


def match_replacement_entities(old: list[EntityInfo], new: list[EntityInfo]) -> ReplaceMatch:
    """Pair the entities of an old device with those of its replacement.

    Rules, in order; a rule only pairs entities that have exactly one partner (never a guess):

    1. same domain and a shared key (translation key, original name, unique_id tail);
    2. same domain and device class;
    3. the only entities left in a domain on each side;
    4. similar entity IDs (numeric suffix, area prefix; see ``match_stale_entities``).
    """
    pairs: list[tuple[str, str]] = []
    open_old, open_new = list(old), list(new)

    def take(found: list[tuple[EntityInfo, EntityInfo]]) -> None:
        for o, n in found:
            pairs.append((o.entity_id, n.entity_id))
            open_old.remove(o)
            open_new.remove(n)

    take(
        _unique_partners(
            open_old, open_new, lambda o, n: o.domain == n.domain and bool(o.keys & n.keys)
        )
    )
    take(
        _unique_partners(
            open_old,
            open_new,
            lambda o, n: (
                o.domain == n.domain and bool(o.device_class) and o.device_class == n.device_class
            ),
        )
    )
    take(_unique_partners(open_old, open_new, lambda o, n: o.domain == n.domain))
    by_id = {e.entity_id: e for e in open_old + open_new}
    for new_id, old_id in match_stale_entities(
        [n.entity_id for n in open_new], [o.entity_id for o in open_old]
    ):
        take([(by_id[old_id], by_id[new_id])])

    return ReplaceMatch(
        pairs=pairs,
        unmatched_old=[o.entity_id for o in open_old],
        unmatched_new=[n.entity_id for n in open_new],
    )
