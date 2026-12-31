"""Daily ON presets for one registry identity, evaluated in Home Assistant time."""
import asyncio
import hashlib
import json
import re

from homeassistant.components.light import brightness_supported
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.util import dt

from . import lighting
from .const import DOMAIN


def capable(state):
    if not state or state.state not in ("on", "off"):
        return False
    modes = state.attributes.get("supported_color_modes")
    return (isinstance(modes, (tuple, list, set, frozenset))
            and all(isinstance(mode, str) for mode in modes)
            and not {"unknown", "onoff"}.intersection(modes)
            and brightness_supported(modes))


def level(state):
    if not capable(state):
        return None
    if state.state == "off":
        return 0
    raw = state.attributes.get("brightness")
    if (type(raw) is not int or not 1 <= raw <= 255
            or state.attributes.get("color_mode") in ("unknown", "onoff")):
        return None
    return max(1, (raw * 100 + 127) // 255)


def minute(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise ValueError("Expected HH:MM")
    return int(value[:2]) * 60 + int(value[3:])


def normalize(rows):
    """Daily half-open ranges. Equal endpoints represent a full day."""
    if type(rows) is not list or len(rows) > 1440:
        raise ValueError
    occupied = 0
    for row in rows:
        if type(row) is not dict or row.keys() != {"start", "end", "percent"}:
            raise ValueError
        if type(row["percent"]) is not int or not 1 <= row["percent"] <= 100:
            raise ValueError
        start, end = minute(row["start"]), minute(row["end"])
        if start < end:
            span = (1 << end) - (1 << start)
        else:
            span = (1 << 1440) - (1 << start) + (1 << end) - 1
        if occupied & span:
            raise ValueError("Overlapping ranges")
        occupied |= span
    return sorted(rows, key=lambda row: row["start"])


def migrate(rows):
    """Convert only a complete legacy list. Edits must always provide both endpoints."""
    if isinstance(rows, list) and rows and all(
        isinstance(r, dict) and r.keys() == {"start", "percent"} for r in rows
    ):
        ordered = sorted(rows, key=lambda r: minute(r["start"]))
        rows = [dict(row, end=ordered[(i + 1) % len(ordered)]["start"])
                for i, row in enumerate(ordered)]
    return normalize(rows)


def resolve(rows, now):
    clock = now.strftime("%H:%M")
    for row in rows or ():
        start, end = row["start"], row["end"]
        if start <= clock < end or (end <= start and (clock >= start or clock < end)):
            return row["percent"]
    return None


def key(entry):
    return entry.id + ":" + lighting.identity(entry)


def preset(hass, entry):
    book = hass.data.get(DOMAIN, {}).get("dimmers")
    return resolve(book.rows.get(key(entry)), dt.now()) if book else None


def storage(hass, entry_id):
    return Store(hass, 1, f"{DOMAIN}.dimmers.{entry_id}", private=True, atomic_writes=True)


class Presets:
    def __init__(self, hass, entry_id):
        self.store = storage(hass, entry_id)
        self.lock = asyncio.Lock()
        self.rows = {}
        self.ready = False

    async def load(self):
        data = await self.store.async_load()
        if data is not None:
            updated = {k: migrate(v) for k, v in data.items()}
            if updated != data:
                await self.store.async_save(updated)
            self.rows = updated
        self.ready = True

    def describe(self, hass, entity):
        entry = er.async_get(hass).async_get(entity)
        if not self.ready or not entry or not entity.startswith("light.") or not capable(hass.states.get(entity)):
            return None
        values = self.rows.get(key(entry), [])
        scope = [entity, key(entry), lighting.effective_area(hass, entry), values]
        stamp = hashlib.sha256(json.dumps(scope).encode()).hexdigest()
        return dict(stamp=stamp, rows=values)

    async def save(self, hass, entity, stamp, values, allowed):
        rows = normalize(values)
        async with self.lock:
            if not await allowed():
                raise PermissionError
            current = self.describe(hass, entity)
            if (not current or current["stamp"] != stamp or
                    not any(r["entity_id"] == entity for r in lighting.inventory(hass))):
                raise ValueError
            token = key(er.async_get(hass).async_get(entity))
            updated = self.rows.copy()
            if rows:
                updated[token] = rows
            else:
                updated.pop(token, None)
            await self.store.async_save(updated)
            self.rows = updated
            return self.describe(hass, entity)
