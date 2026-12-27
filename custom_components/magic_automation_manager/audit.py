"""Private entry-local lifecycle journal. Never pass through device or request bodies."""
import asyncio
from datetime import datetime, UTC
from hashlib import sha256
import json

from homeassistant.core import CoreState
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .context_store import _has_history

LIMIT = 1000
GENESIS = "0" * 64


def store(hass, entry_id):
    return Store(hass, 1, f"{DOMAIN}.{entry_id}.audit", private=True, atomic_writes=True)


def _digest(previous, event):
    raw = json.dumps(event, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256((previous + raw).encode()).hexdigest()


def _chain(data, additions=()):
    """Verify the full retained suffix before extending it. Never repair on read."""
    anchor = data["anchor"]
    events = data["events"]
    last = data["last"]
    if (type(last) is not int or last < 0 or not isinstance(events, list)
            or len(events) != min(last, LIMIT) or (last <= LIMIT and anchor != GENESIS)):
        raise ValueError("Invalid history")
    head = anchor
    for index, row in enumerate(events, last - len(events) + 1):
        event = row["event"]
        head = _digest(head, event)
        if event["sequence"] != index or head != row["digest"]:
            raise ValueError("Invalid event")
    if head != data["head"]:
        raise ValueError("Invalid head")
    rows = events.copy()
    for payload in additions:
        last += 1
        event = dict(payload, sequence=last, time=datetime.now(UTC).isoformat())
        head = _digest(head, event)
        rows.append(dict(event=event, digest=head))
    if len(rows) > LIMIT:
        anchor = rows[-LIMIT-1]["digest"]
    return dict(anchor=anchor, last=last, head=head, events=rows[-LIMIT:])


class Journal:
    def __init__(self, hass, entry_id):
        self.hass = hass
        self.entry_id = entry_id
        self.lock = asyncio.Lock()
        self.closed = False
        self.head = None

    async def close(self):
        self.closed = True
        async with self.lock:
            pass

    async def access(self, *events):
        async with self.lock:
            if self.closed or self.hass.state is CoreState.stopping:
                raise RuntimeError("Journal unavailable")
            backend = store(self.hass, self.entry_id)
            existed = await self.hass.async_add_executor_job(_has_history, backend.path)
            data = await backend.async_load()
            if data is None:
                if existed or self.head not in (None, GENESIS):
                    raise ValueError("History missing")
                data = dict(anchor=GENESIS, last=0, head=GENESIS, events=[])
            if self.head is not None and data["head"] != self.head:
                raise ValueError("History changed")
            result = await self.hass.async_add_executor_job(_chain, data, events)
            if events:
                await backend.async_save(result)
                if await store(self.hass, self.entry_id).async_load() != result:
                    raise ValueError("History not persisted")
            self.head = result["head"]
            if not events:
                return [row["event"] for row in reversed(result["events"])]


class Operation:
    """One authenticated admin request, with a durable checkpoint before mutation."""
    def __init__(self, journal, user, transaction):
        self.journal = journal
        self.fields = dict(transaction=transaction, actor=user.id, name=user.name or "",
                           confirmed=False)
        self.started = False
        self.done = False

    def target(self, product, action):
        self.fields.update(device=sha256(product.encode()).hexdigest()[:16], action=action)

    async def begin(self, **details):
        self.fields.update(details, confirmed=True)
        await self.journal.access(*(dict(self.fields, outcome=step)
                                    for step in ("requested", "authorized", "attempted")))
        self.started = True

    async def record(self, outcome, **details):
        await self.journal.access(dict(self.fields, outcome=outcome, **details))
        self.done = outcome not in ("unconfirmed", "pending")

    async def __aenter__(self):
        return self

    async def __aexit__(self, kind, value, trace):
        if kind and not self.done and "device" in self.fields:
            await self.record("unverified" if self.started else "failed")
