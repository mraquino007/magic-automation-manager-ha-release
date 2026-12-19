"""Short-lived, owner-pinned DEV climate sessions. Only a local grant enables writes."""
import asyncio
from contextlib import suppress
import json
import logging
from pathlib import Path
import re
import secrets
import time

from homeassistant.core import CoreState
from homeassistant.helpers import entity_registry as er

from . import adoption_wire as wire
from .adoption import _selected, ambiguous
from .configuration import catalog, digest, document, encode
from .log import log, new_id
from .temperature import bounds, choices, climate_call, tenths
from .websocket import build_inventory

_LOGGER = logging.getLogger(__name__)
MODES = {"off": 1, "cool": 2, "heat": 3, "auto": 4, "fan_only": 5,
         "dry": 6, "heat_cool": 7}


def read_grant(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, (dict, list)) else {}
    except (OSError, ValueError):
        return {}


def permitted(grant, expected):
    """Accept a legacy single grant or two distinct grants for this trial."""
    if isinstance(grant, dict):
        return grant == expected
    if not isinstance(grant, list) or len(grant) != 2:
        return False
    if any(not isinstance(g, dict) or set(g) != set(expected) for g in grant):
        return False
    if any(g[field] != expected[field] for g in grant
           for field in ("attempt", "profile", "revision")):
        return False
    return (grant[0]["key"] != grant[1]["key"]
            and grant[0]["unique_id"] != grant[1]["unique_id"]
            and expected in grant)


def describe(state, allowed, extended=False, unit=None):
    mode = MODES.get(state.state, 0) if state else 0
    attrs = state.attributes if mode else {}
    value = attrs.get("temperature")
    temp = tenths(value)
    modes = attrs.get("hvac_modes") or []
    enabled = allowed and mode == 1 and "cool" in modes
    if extended:
        enabled = enabled or (allowed and mode > 1 and "off" in modes)
        low, high, step = bounds(attrs, mode, temp, unit) if enabled else (0, 0, 0)
        return dict(mode=mode, temp=temp, grant=int(enabled), lo=low, hi=high, step=step)
    return dict(mode=mode, temp=temp, grant=int(enabled))


def snapshot(hass, state, product, record, grant, extended=False, v3=False):
    layout = record["layout"]
    ctx = state["context"]
    if not ctx.available or ctx.closed:
        raise ValueError("Context offline")
    inventory = build_inventory(hass)
    rows = catalog(hass, inventory, ctx, product, context_rooms=True)
    if digest(document(product, layout["revision"], rows, layout["keys"])) != layout["sha256"]:
        raise ValueError("Stale profile")
    registry = er.async_get(hass)
    targets = {}
    for area in inventory["areas"]:
        for unit in area["climate"]:
            entry = registry.async_get(unit["entity_id"])
            if not entry or entry.disabled_by:
                continue
            key = digest(encode([product, area["id"], entry.id]))[:24]
            if key not in layout["keys"] or key not in rows or rows[key].get("context_only"):
                continue
            expected = dict(key=key, attempt=record["attempt"], profile=layout["sha256"],
                            revision=layout["revision"], unique_id=entry.unique_id)
            allowed = entry.platform == "smartir" and permitted(grant, expected)
            unit = hass.config.units.temperature_unit if extended else None
            current = hass.states.get(entry.entity_id)
            values = describe(current, allowed, extended, unit)
            if v3:
                values["c"] = choices(current.attributes if current else {},
                                      values["mode"], values["grant"])
            targets[key] = (entry.entity_id, values)
    if not 0 < len(targets) <= 8:
        raise ValueError("Unsupported control count")
    return targets


class Session:
    def __init__(self, hass, state, path):
        self.hass, self.state, self.path = hass, state, path
        self.last = {}
        self.ack = ""
        self.result = 0
        self.previous = ""
        self.extended = False
        self.v3 = False
        self.offered = {}
        self.peer = None
        self.errors = 0

    def close(self):
        if self.peer:
            self.peer.close()
        self.peer = None
        self.previous = ""
        self.extended = False
        self.v3 = False
        self.offered = {}

    def check(self, product, record, item):
        state = self.state
        owner = state["adoption"]
        rows = state["discovery"].snapshot()
        if (not state["ready"] or self.hass.state != CoreState.running or not owner.available
                or owner.records.get(product) is not record or record["phase"] != "adopted"
                or not item.owned or item.firmware != "0.0.5-dev" or ambiguous(rows, item)
                or _selected(rows, product) != item):
            raise PermissionError()

    async def act(self, product, record, item, msg, previous, sent, start):
        key = msg["id"]
        op = msg["op"]
        target = None
        if self.extended and re.fullmatch(r"temperature:[1-9][0-9]{0,3}", op):
            target = int(op.split(":")[1])
            op = "temperature"
        if (not previous or msg["event"] != previous or (not self.extended and op != "power_on")
                or key not in sent or not sent[key][1]["grant"]):
            return 3
        if self.extended and self.offered.get(key) != sent[key]:
            return 3
        call = climate_call(sent[key][0], op, sent[key][1], target)
        if call is None:
            return 3
        grant = await self.hass.async_add_executor_job(read_grant, self.path)
        self.check(product, record, item)
        current = snapshot(self.hass, self.state, product, record, grant, self.extended, self.v3)
        now = time.monotonic()
        # Suppress repeated intent without delaying a different explicit setpoint.
        slot = (key, op, target) if self.extended else key
        if (current.get(key) != sent[key] or now-start > 1.5
                or now-self.last.get(slot, float("-inf")) < (1 if self.extended else 10)):
            return 3
        self.last = {k: t for k, t in self.last.items() if now-t < 10}
        self.last[slot] = now
        try:
            async with asyncio.timeout(4):
                await self.hass.services.async_call("climate", *call, blocking=True)
        except Exception:
            return 3
        return 2

    async def tick(self, product, record, grant):
        state = self.state
        discovery = state["discovery"]
        item = _selected(discovery.snapshot(), product)
        self.check(product, record, item)
        scope = (item, record["attempt"], record["pin"], record["layout"]["sha256"])
        if not self.peer or self.peer.scope != scope:
            self.close()
            await discovery.validate_route(item)
            self.check(product, record, item)
            self.peer = wire.LivePeer(scope, item.address, record["pair"], record["pin"])
        targets = snapshot(self.hass, state, product, record, grant, self.extended, self.v3)
        nonce = secrets.token_hex(12)
        data = dict(revision=record["layout"]["revision"], sha256=record["layout"]["sha256"],
                    nonce=nonce, states=[dict(id=k, **v) for k, (_, v) in targets.items()],
                    ack=self.ack, result=self.result)
        start = time.monotonic()
        previous, self.previous = self.previous, ""
        msg = await self.hass.async_add_executor_job(self.peer.poll, encode(data))
        self.check(product, record, item)
        if (set(msg) != {"nonce", "event", "id", "op"} or msg["nonce"] != nonce
                or not all(isinstance(v, str) for v in msg.values())):
            raise ValueError("Unexpected climate response")
        state["adoption"].online[product] = (item.address, self.hass.loop.time())
        self.previous = nonce
        self.ack, self.result = "", 0
        if msg["op"] == "ready_v2" and not msg["event"] and not msg["id"]:
            self.extended = True
        elif (self.extended and msg["op"] == "ready_v3"
              and not msg["event"] and not msg["id"]):
            self.v3 = True
        elif msg["event"] and msg["event"] == previous:
            self.ack = previous
            self.result = await self.act(product, record, item, msg, previous, targets, start)
            log(_LOGGER, logging.INFO, new_id(), "mam.climate",
                "Climate service returned" if self.result == 2 else "Request not confirmed")
        self.offered = targets
        if self.peer.count >= 60:
            self.close()

    async def run(self):
        owner = self.state["adoption"]
        grant = {}
        try:
            while self.state["ready"]:
                delay = 0.4
                try:
                    if owner.lock.locked() or not self.state.get("discovery"):
                        self.close()
                    else:
                        async with owner.lock:
                            candidates = [(p, r) for p, r in owner.records.items()
                                          if r["phase"] == "adopted" and r.get("layout")]
                            if len(candidates) != 1:
                                self.close()
                                delay = 2
                            else:
                                if not self.peer:
                                    grant = await self.hass.async_add_executor_job(read_grant, self.path)
                                await self.tick(*candidates[0], grant)
                                self.errors = 0
                except Exception as exc:
                    self.close()
                    self.errors += 1
                    if self.errors == 4 and not isinstance(exc, (ValueError, PermissionError)):
                        log(_LOGGER, logging.WARNING, new_id(), "mam.climate",
                            f"Climate sync paused ({type(exc).__name__})")
                    delay = 2
                await asyncio.sleep(delay)
        finally:
            self.close()


async def stop(state):
    task = state.pop("live_task", None)
    if task:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
