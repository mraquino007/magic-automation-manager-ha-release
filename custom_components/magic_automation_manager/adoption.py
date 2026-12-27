"""Entry-local ownership. Only persisted, mutually verified records are adopted."""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from weakref import WeakValueDictionary
import hmac
import re
from uuid import UUID, uuid4

from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers.storage import Store

from . import adoption_wire as wire
from .audit import Journal
from .lighting import validate_access
from .const import DOMAIN
from .context_store import _has_history
from .discovery import Discovery
from .diagnostics import Monitor
from .discovery_contract import ADOPTION_FIRMWARE, DIAGNOSTIC_FIRMWARE, Announcement
from .discovery_state import Row

FIRMWARE = "0.0.2-dev"
REMOVED = ("released", "revoked")
type Authorize = Callable[[], Awaitable[bool]]


def binding_store(hass: HomeAssistant, entry_id: str) -> Store:
    return Store(hass, 1, f"{DOMAIN}.{entry_id}.bindings", private=True, atomic_writes=True)


def opaque(secret: bytes, item: Announcement) -> str:
    return hmac.digest(secret, repr(item).encode(), "sha256").hex()


def binding_id(secret: bytes, product: str, record: dict) -> str:
    scope = (product, record["phase"], record["attempt"])
    return hmac.digest(secret, repr(scope).encode(), "sha256").hex()


class AlreadyManaged(Exception):
    """A pinned peer explicitly refused this claim."""


def _name(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise ValueError("Invalid name")
    return value.strip()


def _uuid(value: str) -> bool:
    return str(UUID(value, version=4)) == value


def _validate(records: dict) -> None:
    if type(records) is not dict:
        raise ValueError("Invalid store")
    keys = set()
    for product, record in records.items():
        if not _uuid(product) or _name(record["name"]) != record["name"]:
            raise ValueError("Invalid record")
        if record["phase"] in REMOVED:
            if set(record) != {"name", "phase", "attempt"} or not _uuid(record["attempt"]):
                raise ValueError("Invalid tombstone")
            continue
        if "layout" in record:
            layout = record["layout"]
            if (record["phase"] != "adopted" or not isinstance(layout, dict)
                    or set(layout) - {"lineage"} != {"revision", "sha256", "phase", "keys"}
                    or type(layout["revision"]) is not int or not 1 <= layout["revision"] <= 2147483647
                    or not re.fullmatch("[0-9a-f]{64}", layout["sha256"])
                    or layout["phase"] not in ("pending", "failed", "applied")
                    or not isinstance(layout["keys"], list) or len(layout["keys"]) > 128
                    or len(set(layout["keys"])) != len(layout["keys"])
                    or any(not re.fullmatch("[0-9a-f]{24}", k) for k in layout["keys"])):
                raise ValueError("Invalid layout")
            lineage = layout.get("lineage", {})
            if not isinstance(lineage, dict):
                raise ValueError("Invalid lineage")
            for key, origin in lineage.items():
                if (key not in layout["keys"] or type(origin) is not list or len(origin) != 2
                        or type(origin[0]) is not int or not 0 < origin[0] < layout["revision"]
                        or not re.fullmatch("[0-9a-f]{64}", origin[1])):
                    raise ValueError("Invalid origin")
        if "lighting" in record:
            validate_access(record)
        if "transfer" in record or "unified" in record:
            from .control_profile import validate_mapping
            if "transfer" in record:
                validate_mapping(product, record, record["transfer"]["mapping"])
            if "unified" in record:
                mapping = record["unified"]
                validate_mapping(product, record, mapping)
                if ("lighting" in record or record["layout"] != dict(phase="applied",
                        keys=list(mapping["pins"]), revision=mapping["profile"]["revision"],
                        sha256=mapping["sha256"])):
                    raise ValueError("Invalid unified profile")
        if (set(record) - {"layout", "lighting", "transfer", "unified", "receipt"} != {"name", "phase", "pin", "pair", "attempt"}
                or record["phase"] not in ("pending", "adopted")
                or not _uuid(record["attempt"])
                or not re.fullmatch("[0-9a-f]{64}", record["pin"])
                or type(record["pair"]) is not list or len(record["pair"]) != 2
                or record["pair"][0] in keys):
            raise ValueError("Invalid binding")
        wire.validate_pair(record["pair"])
        keys.add(record["pair"][0])


def ambiguous(rows: tuple[Row, ...], item: Announcement) -> bool:
    """Two indistinguishable labels cannot identify the intended physical unit."""
    return any(row.announcement.uuid != item.uuid
               and row.announcement.name.casefold() == item.name.casefold()
               for row in rows)


def _selected(rows: tuple[Row, ...], product: str) -> Announcement:
    row, = (r for r in rows if r.announcement.uuid == product)
    item = row.announcement
    if (row.status != "available" or item.firmware not in ADOPTION_FIRMWARE
            or item.model != "MINI" or item.protocol != "1"):
        raise ValueError("Unavailable")
    return item


class Adoption:
    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.journal = Journal(hass, entry_id)
        self.lock = asyncio.Lock()
        self.channels = WeakValueDictionary()
        self.sessions = {}
        self.updating: set[str] = set()
        self.records: dict[str, dict] = {}
        self.monitors: dict[str, Monitor] = {}
        self.probed: dict[str, float] = {}
        self.foreign: dict[str, float] = {}
        self.online: dict[str, tuple[str, float]] = {}
        self.available = False

    def channel(self, product: str) -> asyncio.Lock:
        """Only active holders and waiters retain a device lock."""
        lock = self.channels.get(product)
        if lock is None:
            lock = self.channels[product] = asyncio.Lock()
        return lock

    def disconnect(self, product: str) -> None:
        if (session := self.sessions.get(product)) is not None:
            session.close()

    @asynccontextmanager
    async def manage(self, secret, target, authorized):
        """Administrative operations take the store lock before the device lock."""
        async with self.lock:
            await self._check(authorized)
            product, = [p for p, r in self.records.items() if r["phase"] == "adopted"
                        and binding_id(secret, p, r) == target]
            async with self.channel(product):
                await self._check(authorized)
                yield product

    async def load(self) -> None:
        store = binding_store(self.hass, self.entry_id)
        history = await self.hass.async_add_executor_job(_has_history, store.path)
        data = await store.async_load()
        if data is None and not history:
            data = {}
        await self.hass.async_add_executor_job(_validate, data)
        self.monitors.clear()
        self.online.clear()
        self.records = data
        self.available = True

    async def close(self) -> None:
        await self.journal.close()
        self.available = False
        async with self.lock:
            self.records = {}
            self.online.clear()
            self.monitors.clear()

    async def _check(self, authorized: Authorize) -> None:
        if not await authorized() or not self.available or self.hass.state == CoreState.stopping:
            raise PermissionError()

    async def _commit(self, product: str, record: dict | None, authorized: Authorize) -> None:
        await self._check(authorized)
        updated = self.records.copy()
        if record is None:
            del updated[product]
        else:
            updated[product] = record
        try:
            await binding_store(self.hass, self.entry_id).async_save(updated)
            if await binding_store(self.hass, self.entry_id).async_load() != updated:
                raise ValueError("Write failed")
        except (Exception, asyncio.CancelledError):
            self.available = False
            raise
        old = self.records.get(product, {})
        if not record or record["phase"] != "adopted" or record["attempt"] != old.get("attempt"):
            self.monitors.pop(product, None)
            self.online.pop(product, None)
        self.records = updated

    async def _call(self, item: Announcement, record: dict, route: str,
                    authorized: Authorize) -> dict:
        msg = {"uuid": item.uuid, "attempt": record["attempt"]}
        body = msg if route in ("claim", "release") else None
        await self._check(authorized)
        code, data, seen = await self.hass.async_add_executor_job(
            wire.request, item.address, record["pair"], route, body, record["pin"]
        )
        if seen != record["pin"]:
            raise ValueError("Identity changed")
        if route == "claim" and code == 409:
            raise AlreadyManaged()
        if route == "release":
            if code != 202 or data != {"accepted": True} or data["accepted"] is not True:
                raise ValueError("Release unconfirmed")
        elif code != 200 or data != {**msg, "owned": True} or data["owned"] is not True:
            raise ValueError("Ownership unconfirmed")
        return data

    async def _prepare(self, item: Announcement, discovery: Discovery,
                       authorized: Authorize) -> dict:
        if item.owned or self.is_foreign(item.uuid):
            raise ValueError("Already owned")
        pair = await self.hass.async_add_executor_job(wire.identity)
        await self._check(authorized)
        code, data, pin = await self.hass.async_add_executor_job(
            wire.request, item.address, pair, "capabilities", None, None
        )
        expected = dict(uuid=item.uuid, model="MINI", firmware=item.firmware, owned=False, versions=[1])
        if (code != 200 or data != expected or data["owned"] is not False
                or type(data["versions"][0]) is not int or not re.fullmatch("[0-9a-f]{64}", pin)):
            raise ValueError("Incompatible peer")
        rows = discovery.snapshot()
        if _selected(rows, item.uuid) != item or ambiguous(rows, item):
            raise ValueError("Selection changed")
        record = dict(name=item.name, phase="pending", pair=pair, pin=pin, attempt=str(uuid4()))
        await self._commit(item.uuid, record, authorized)
        return record

    def is_foreign(self, product: str) -> bool:
        return self.foreign.get(product, 0) > self.hass.loop.time()

    async def _bind(self, product: str, discovery: Discovery, authorized: Authorize) -> None:
        rows = discovery.snapshot()
        item = _selected(rows, product)
        if ambiguous(rows, item):
            raise ValueError("Ambiguous selection")
        await discovery.recheck(item)
        record = self.records.get(product)
        if record is None:
            record = await self._prepare(item, discovery, authorized)
        rows = discovery.snapshot()
        if _selected(rows, product) != item or ambiguous(rows, item):
            raise ValueError("Selection changed")
        if not item.owned:
            try:
                await self._call(item, record, "claim", authorized)
            except AlreadyManaged:
                self.foreign[product] = self.hass.loop.time() + 60
                await self._commit(product, None, authorized)
                raise
        await self._call(item, record, "status", authorized)
        await self._commit(product, {**record, "phase": "adopted"}, authorized)
        self.online[product] = (item.address, self.hass.loop.time())
        self.monitors.setdefault(product, Monitor()).observe(item, record, self.hass.loop.time())

    async def _remove(self, product: str, record: dict, discovery: Discovery | None,
                      authorized: Authorize) -> None:
        tombstone = dict(name=record["name"], phase="revoked", attempt=record["attempt"])
        self.online.pop(product, None)
        await self._commit(product, tombstone, authorized)
        if discovery is None:
            return
        try:
            item = _selected(discovery.snapshot(), product)
            # TXT can lag behind /info immediately after claim. The pin is authoritative.
            await discovery.validate_route(item)
            await self._call(item, record, "release", authorized)
        except Exception:
            # Local access is already revoked. The owner must check the Mini.
            return
        await self._commit(product, {**tombstone, "phase": "released"}, authorized)

    async def action(self, discovery: Discovery | None, secret: bytes, target: str,
                     action: str, name: str | None, authorized: Authorize, audit=None) -> None:
        async with self.lock:
            await self._check(authorized)
            candidates = {binding_id(secret, p, r): p for p, r in self.records.items()}
            if action == "adopt" and discovery is not None:
                candidates.update((opaque(secret, row.announcement), row.announcement.uuid)
                                  for row in discovery.snapshot() if row.status == "available")
            product = candidates[target]
            async with self.channel(product):
                await self._check(authorized)
                if audit:
                    audit.target(product, action)
                if product in self.updating:
                    raise ValueError("Firmware update in progress")
                record = self.records.get(product)
                phase = record["phase"] if record else None
                if audit:
                    await audit.begin(prior=phase or "unbound", requested=action)
                    await self._check(authorized)
                if (action, phase) in (("adopt", None), ("retry", "pending")) and discovery:
                    await self._bind(product, discovery, authorized)
                elif action == "rename" and phase == "adopted":
                    await self._commit(product, {**record, "name": _name(name)}, authorized)
                elif action == "remove" and phase in ("adopted", "pending"):
                    self.disconnect(product)
                    await self._remove(product, record, discovery, authorized)
                elif action == "confirm_reset" and phase in REMOVED:
                    await self._commit(product, None, authorized)
                else:
                    raise ValueError("Invalid transition")
                if audit:
                    observed = self.records.get(product, {}).get("phase", "unbound")
                    await audit.record("local" if action in ("confirm_reset", "rename", "remove")
                                       else "applied", observed=observed)

    async def refresh(self, discovery: Discovery | None, authorized: Authorize) -> None:
        """Probe at most one due relationship per visible poll. No background sessions."""
        if discovery is None or self.lock.locked() or not self.available:
            return
        async with self.lock:
            due = []
            rows = discovery.snapshot()
            for product, record in self.records.items():
                if product in self.updating or record["phase"] != "adopted" or self.channel(product).locked():
                    continue
                try:
                    item = _selected(rows, product)
                except ValueError:
                    if product in self.monitors:
                        self.monitors[product].fail("discovery")
                    self.online.pop(product, None)
                    continue
                address, last = self.online.get(product, ("", float("-inf")))
                if address != item.address or self.hass.loop.time() - last >= 10:
                    due.append((self.probed.get(product, float("-inf")), product, item))
            if not due:
                return
            _, product, item = min(due)
            async with self.channel(product):
                self.disconnect(product)
                self.probed[product] = self.hass.loop.time()
                monitor = self.monitors.setdefault(product, Monitor())
                record = self.records[product]
                try:
                    await discovery.validate_route(item)
                    await self._call(item, record, "status", authorized)
                    data = None
                    if item.firmware in DIAGNOSTIC_FIRMWARE:
                        await self._check(authorized)
                        code, data, pin = await self.hass.async_add_executor_job(
                            wire.request, item.address, record["pair"], "diagnostics", None, record["pin"]
                        )
                        if code != 200 or pin != record["pin"] or not isinstance(data, dict):
                            raise ValueError("Diagnostics unavailable")
                    await self._check(authorized)
                    current = discovery.snapshot()
                    if _selected(current, product) != item:
                        raise ValueError("Selection changed")
                    monitor.observe(item, record, self.hass.loop.time(), data)
                except Exception:
                    monitor.fail("verification")
                    self.online.pop(product, None)
                    return
                self.online[product] = (item.address, self.hass.loop.time())

    def public(self, secret: bytes, rows: tuple[Row, ...], labels=None) -> list[dict]:
        result = []
        for product, record in self.records.items():
            status = record["phase"]
            if status == "adopted":
                address, last = self.online.get(product, ("", float("-inf")))
                try:
                    if (_selected(rows, product).address != address
                            or (product in self.monitors and self.monitors[product].firmware != _selected(rows, product).firmware)
                            or self.hass.loop.time() - last >= 20):
                        status = "disconnected"
                except ValueError:
                    conflict = any(r.announcement.uuid == product and r.status == "conflict" for r in rows)
                    status = "identity_conflict" if conflict else "disconnected"
            monitor = self.monitors.get(product)
            version = monitor.firmware if monitor else None
            if status == "adopted":
                version = _selected(rows, product).firmware
            entry = dict(id=binding_id(secret, product, record), display_name=record["name"],
                         firmware=version or "unknown", model="MINI", status=status)
            if record["phase"] == "adopted":
                entry["diagnostics"] = (monitor or Monitor()).public(
                    record, self.hass.loop.time(), status == "adopted",
                    (lambda: labels(product, record)) if labels else None,
                )
            result.append(entry)
        return result
