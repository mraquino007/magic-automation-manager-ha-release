"""Entry-local Mini discovery state. All times are monotonic seconds."""

from dataclasses import dataclass
from math import inf
from typing import Literal

from .discovery_contract import Announcement, Conflict, Observation, Rejected, Unavailable

type Key = tuple[str, int, str]
type Status = Literal["available", "unavailable", "conflict"]
_RETRY = (2, 5, 15, 30)
_REFRESH = 30
_FRESH = 60
_PRIORITY = {"conflict": 0, "available": 1, "unavailable": 2}


@dataclass(frozen=True, slots=True)
class Row:
    announcement: Announcement
    status: Status


@dataclass(slots=True)
class _Slot:
    item: Announcement
    pending: object | None = None
    expires_at: float = inf
    verified_until: float = inf
    due: float = -inf
    failures: int = 0
    status: Status | None = None


def key_for(item: Announcement) -> Key:
    return (item.name, item.interface, item.address)


class DiscoveryState:
    """Single event-loop owner, one instance per loaded entry."""

    def __init__(self) -> None:
        self._slots: dict[Key, _Slot] = {}
        self._closed = False

    def begin(
        self, item: Announcement, now: float, *, expires_at: float | None = None
    ) -> object | None:
        """Start a check or coalesce it. Only a service event supplies a new expiry."""
        if self._closed:
            return None
        self.expire(now)
        key = key_for(item)
        if expires_at is not None and expires_at <= now:
            self.withdraw(key)
            return None
        slot = self._slots.get(key)
        if slot is None or slot.item != item:
            slot = _Slot(item)
            self._slots[key] = slot
        if expires_at is not None:
            slot.expires_at = expires_at
        if slot.pending is not None or now < slot.due:
            return None
        token = object()
        slot.pending = token
        return token

    def is_current(self, key: Key, generation: object, now: float) -> bool:
        """Check queued work after an await, before permitting a request."""
        self.expire(now)
        slot = self._slots.get(key)
        return slot is not None and generation is not None and slot.pending is generation

    def finish(
        self, key: Key, generation: object, result: Observation | Rejected, now: float
    ) -> bool:
        """Consume one live token. Return False for a superseded completion."""
        if not self.is_current(key, generation, now):
            return False
        slot = self._slots[key]
        slot.pending = None

        if isinstance(result, Observation) and result.announcement == slot.item:
            slot.status = "available"
            slot.verified_until = now + _FRESH
            slot.due = now + _REFRESH
            slot.failures = 0
            self._conflicts(slot.item.uuid)
        elif isinstance(result, Unavailable):
            slot.status = "unavailable"
            slot.due = now + _RETRY[min(slot.failures, len(_RETRY) - 1)]
            slot.failures += 1
        else:
            slot.status = "conflict" if isinstance(result, (Conflict, Observation)) else "unavailable"
            slot.due = inf
        return True

    def _conflicts(self, uuid: str) -> None:
        """Keep competing claims blocked until a surviving endpoint verifies again."""
        claims = [
            slot for slot in self._slots.values()
            if slot.item.uuid == uuid and slot.status in ("available", "conflict")
        ]
        if len({(slot.item.interface, slot.item.address) for slot in claims}) > 1:
            for slot in claims:
                slot.status = "conflict"

    def withdraw(self, key: Key) -> None:
        """Invalidate all work for a removed or rejected advertisement."""
        self._slots.pop(key, None)

    def expire(self, now: float) -> None:
        """Drop lost services. Expired verification never shortens retry delays."""
        for key, slot in tuple(self._slots.items()):
            if now >= slot.expires_at:
                self.withdraw(key)
            elif now >= slot.verified_until:
                slot.pending = None
                slot.status = None
                slot.verified_until = inf

    def due(self, now: float) -> tuple[Announcement, ...]:
        """Return eligible work without starting requests."""
        self.expire(now)
        due_items = [
            slot.item
            for slot in self._slots.values()
            if slot.pending is None and now >= slot.due
        ]
        return tuple(sorted(due_items, key=key_for))

    def snapshot(self, now: float) -> tuple[Row, ...]:
        """Return one immutable row per UUID, giving conflicts priority."""
        self.expire(now)
        best: dict[str, Row] = {}
        for key in sorted(self._slots):
            slot = self._slots[key]
            if slot.status is None:
                continue
            current = best.get(slot.item.uuid)
            if current is None or _PRIORITY[slot.status] < _PRIORITY[current.status]:
                best[slot.item.uuid] = Row(slot.item, slot.status)
        return tuple(best[uuid] for uuid in sorted(best))

    def close(self) -> None:
        """Invalidate all outstanding work permanently on entry unload."""
        self._closed = True
        self._slots.clear()
