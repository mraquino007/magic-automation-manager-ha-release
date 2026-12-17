"""Entry-owned beacon mapping with verified, serialized writes."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
import uuid

from homeassistant.core import CoreState, HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .context import (
    context_diagnostics, identity, normalize_uuid, plan_add, plan_remove,
    plan_replace, resolve_area,
)


def make_store(hass: HomeAssistant, entry_id: str) -> Store:
    """Use a separate atomic HA store for each entry."""
    return Store(hass, 1, f"{DOMAIN}.{entry_id}", private=True, atomic_writes=True)


def _has_history(path: str) -> bool:
    # HA may move unreadable JSON aside and report an empty store.
    target = Path(path)
    return target.exists() or any(target.parent.glob(target.name + ".corrupt.*"))


def _validate_snapshot(data: dict) -> dict:
    if not isinstance(data, dict) or set(data) != {
        "revision", "installation_uuid", "by_area", "pending"
    }:
        raise ValueError("unavailable")
    revision, links, pending = data["revision"], data["by_area"], data["pending"]
    if type(revision) is not int or revision < 0 or not isinstance(links, dict):
        raise ValueError("unavailable")
    if not isinstance(pending, list) or len(set(pending)) != len(pending) or not set(pending) <= links.keys():
        raise ValueError("unavailable")
    seen = set()
    for area, beacon in links.items():
        key = identity(beacon)
        if not isinstance(area, str) or not area or key in seen or beacon["uuid"] != key[0]:
            raise ValueError("unavailable")
        seen.add(key)
    return {**data, "installation_uuid": normalize_uuid(data["installation_uuid"])}


class Context:
    """Keep the verified snapshot and changes for one loaded entry."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.store = make_store(hass, entry_id)
        self.lock = asyncio.Lock()
        self.data: dict = {}
        self.available = False
        self.closed = False
        self.removed: set[str] = set()
        self.unsubscribe: Callable[[], None] | None = None

    async def read_back(self) -> dict | None:
        """Use a fresh Store because async_save may log a failure without raising."""
        return await make_store(self.hass, self.entry_id).async_load()

    def areas(self) -> set[str]:
        """Read fresh, real IDs excluding reservations awaiting release."""
        return {a.id for a in ar.async_get(self.hass).async_list_areas()} - set(self.data["pending"]) - self.removed

    def check(self, msg: dict, authorized: Callable[[], bool]) -> None:
        """Check again inside the entry lock before starting a write."""
        if not authorized():
            raise ValueError("unauthorized")
        if not self.available or self.closed or self.hass.state == CoreState.stopping:
            raise ValueError("unavailable")
        revision = msg.get("expected_revision")
        if type(revision) is not int or revision < 0:
            raise ValueError("invalid_request")
        if revision != self.data["revision"]:
            raise ValueError("stale_revision")

    def plan(self, op: str, area: str, beacon: object) -> dict:
        """Compute an independent snapshot without modifying HA."""
        if not isinstance(area, str) or not area:
            raise ValueError("invalid_request")
        links = {k: identity(v) for k, v in self.data["by_area"].items()}
        if op != "remove" or area not in links:
            resolve_area(self.areas(), area)
        if op == "remove":
            updated = plan_remove(links, area)
        else:
            try:
                key = identity(beacon)
            except ValueError as exc:
                raise ValueError("invalid_beacon") from exc
            updated = (plan_add if op == "add" else plan_replace)(links, area, key)
        return {
            **self.data,
            "revision": self.data["revision"] + 1,
            "pending": sorted(set(self.data["pending"]) & updated.keys()),
            "by_area": {k: {"uuid": v[0], "major": v[1], "minor": v[2]} for k, v in updated.items()},
        }

    async def reconcile(self) -> None:
        """Persist observed deletions even when an ID is immediately reused."""
        async with self.lock:
            if not self.available or self.closed:
                return
            links = self.data["by_area"]
            missing = sorted(links.keys() - self.areas())
            if missing != self.data["pending"]:
                await async_commit(self, {
                    **self.data, "pending": missing, "revision": self.data["revision"] + 1
                })
            self.removed.difference_update(set(missing))
            self.removed.intersection_update(links)

    @callback
    def area_changed(self, event) -> None:
        """Reserve the removed ID before the first asynchronous boundary."""
        if event.data.get("action") == "remove" and not self.closed:
            self.removed.add(event.data["area_id"])
            self.hass.async_create_task(self._sync_removed())

    async def _sync_removed(self) -> None:
        try:
            await self.reconcile()
        except ValueError:
            self.available = False

    async def snapshot(self, authorized: Callable[[], bool]) -> dict:
        """Return counts and the current mapping to an active administrator."""
        await self.reconcile()
        async with self.lock:
            if not authorized():
                raise ValueError("unauthorized")
            if not self.available or self.closed:
                raise ValueError("unavailable")
            counts = context_diagnostics(self.areas(), self.data["by_area"])
            return {**self.data, "diagnostics": counts}

    async def close(self) -> None:
        """Stop new requests and drain the current commit."""
        self.closed = True
        if self.unsubscribe:
            self.unsubscribe()
            self.unsubscribe = None
        async with self.lock:
            self.available = False
            self.data = {}


async def async_load_context(ctx: Context) -> dict | None:
    existed = await ctx.hass.async_add_executor_job(_has_history, ctx.store.path)
    data = await ctx.store.async_load()

    if data is None:
        if existed:
            raise ValueError("unavailable")
        return None

    return _validate_snapshot(data)


async def async_commit(ctx: Context, candidate: dict) -> None:
    try:
        await ctx.store.async_save(candidate)
        read_back = await ctx.read_back()
        if read_back != candidate:
            raise ValueError("Verification failed")
        ctx.data = candidate
    except Exception as exc:
        ctx.available = False
        raise ValueError("save_failed") from exc


async def async_apply(ctx: Context, op: str, msg: dict, authorized: Callable[[], bool]) -> int:
    async with ctx.lock:
        ctx.check(msg, authorized)
        area_id = msg['area_id']
        candidate = ctx.plan(op, area_id, msg.get('beacon'))
        ctx.check(msg, authorized)
        await async_commit(ctx, candidate)
        return candidate['revision']


async def async_initialize_context(ctx: Context) -> None:
    """Initialize a new installation only on confirmed absence."""
    async with ctx.lock:
        data = await async_load_context(ctx)
        if data is None:
            await async_commit(ctx, {
                "revision": 0, "installation_uuid": str(uuid.uuid4()),
                "by_area": {}, "pending": [],
            })
        else:
            ctx.data = data
        ctx.available = True


async def async_set_default_uuid(ctx: Context, msg: dict, authorized: Callable[[], bool]) -> int:
    async with ctx.lock:
        ctx.check(msg, authorized)
        try:
            normalized_uuid = normalize_uuid(msg['installation_uuid'])
        except ValueError as exc:
            raise ValueError('invalid_uuid') from exc

        if normalized_uuid == ctx.data['installation_uuid']:
            return ctx.data['revision']

        candidate = ctx.data.copy()
        candidate['installation_uuid'] = normalized_uuid
        candidate['revision'] += 1

        ctx.check(msg, authorized)
        await async_commit(ctx, candidate)

        return candidate['revision']
