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
from homeassistant.components.climate.const import DATA_COMPONENT
from homeassistant.helpers import entity_registry as er

from . import adoption_wire as wire, timer_control, lighting
from .adoption import _selected, ambiguous
from .configuration import catalog, digest, document, encode, room_areas
from .diagnostics import Monitor, validate
from .discovery_contract import DIAGNOSTIC_FIRMWARE, LIVE_FIRMWARE
from .log import log, new_id
from .temperature import adjacent, bounds, choices, climate_call, supported_modes, tenths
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


def read_timer_files(path):
    return read_grant(path), read_grant(path.with_name(".mam-timers-dev"))


def valid_assignments(grants, pins):
    if not isinstance(pins, list) or len(pins) != 2 or not isinstance(grants, list):
        return False
    for row in pins:
        if not isinstance(row, dict) or set(row) != {"grant", "timer", "climate", "registry"}:
            return False
        if any(not isinstance(row[k], str) or not row[k] for k in ("timer", "climate", "registry")):
            return False
        if not isinstance(row["grant"], dict) or not isinstance(row["grant"].get("key"), str):
            return False
    return ([row["grant"] for row in pins] == grants and
            all(pins[0][k] != pins[1][k] for k in ("timer", "climate", "registry")))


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
    modes = supported_modes(attrs)
    enabled = allowed and mode == 1 and "cool" in modes
    if extended:
        enabled = enabled or (allowed and mode > 1 and "off" in modes)
        low, high, step = bounds(attrs, mode, temp, unit) if enabled else (0, 0, 0)
        return dict(mode=mode, temp=temp, grant=int(enabled), lo=low, hi=high, step=step)
    return dict(mode=mode, temp=temp, grant=int(enabled))


def read_v4_files(path):
    path = Path(path)
    policy = read_grant(path.with_name(".mam-v4-dev"))
    return read_grant(path), policy if isinstance(policy, dict) else {}


def v4_row(values):
    return {k: values[k] for k in ("mode", "grant", "c", "temp", "u", "dn", "up")}


def snapshot(hass, state, product, record, grant, extended=False, v3=False, selection=None,
             *, policy=None):
    layout = record["layout"]
    ctx = state["context"]
    if not ctx.available or ctx.closed:
        raise ValueError("Context offline")
    inventory = build_inventory(hass)
    rows = catalog(hass, inventory, ctx, product, context_rooms=True)
    profile = document(product, layout["revision"], rows, layout["keys"])
    if selection is not None:
        for index, room in enumerate(json.loads(profile)["rooms"]):
            for control in room["controls"]:
                selection[control["id"]] = index
    if digest(profile) != layout["sha256"]:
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
            origin = layout.get("lineage", {}).get(key)
            if not allowed and origin and entry.platform == "smartir":
                allowed = permitted(grant, {**expected, "revision": origin[0], "profile": origin[1]})
            ha_unit = getattr(getattr(getattr(hass, "config", None), "units", None),
                              "temperature_unit", None)
            unit = ha_unit if extended else None
            current = hass.states.get(entry.entity_id)
            entity = None
            smartir = entry.platform == "smartir"
            if policy is not None:
                component = hass.data.get(DATA_COMPONENT)
                entity = component.get_entity(entry.entity_id) if component else None
                if not smartir:
                    # Qualification is independent of the existing per-entity grant.
                    native = getattr(entity, "native_temperature_unit", None)
                    qualified = dict(entity=entry.entity_id, registry=entry.id, platform=entry.platform,
                                     native=native, conversion_verified=True)
                    qualification = policy.get("climate")
                    allowed = (permitted(grant, expected) and native in ("°C", "°F")
                               and qualification == qualified
                               and qualification["conversion_verified"] is True)
            values = describe(current, allowed, extended, unit)
            # Legacy peers cannot show a unit or asymmetric adjacent setpoints.
            if extended and unit != "°C":
                values.update(lo=0, hi=0, step=0)
            if v3:
                values["c"] = choices(current.attributes if current else {},
                                      values["mode"], values["grant"])
            if policy is not None:
                attrs = current.attributes if current else {}
                if smartir and (unit != "°C" or getattr(entity, "native_temperature_unit", "°C") != "°C"):
                    values.update(temp=0, u=0, dn=0, up=0, lo=0, hi=0, step=0)
                else:
                    adjacent(values, attrs, unit, entity)
                values["_registry"] = (entry.id, entry.platform, entry.unique_id)
            elif smartir and ha_unit not in (None, "°C"):
                values["temp"] = 0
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
        self.room = -1
        self.extended = False
        self.v3 = False
        self.timers = False
        self.v4 = self.lighting = False
        self.lamp = None
        self.offer_time = 0
        self.timer_nonce, self.timer_prior, self.timer_stamp = "", {}, 0
        self.timer_ack, self.timer_result = "", 0
        self.offered = {}
        self.peer = None
        self.errors = 0

    def close(self):
        self.ack, self.result = "", 0
        if self.peer:
            self.peer.close()
        self.peer = None
        self.previous = ""
        self.room = -1
        self.extended = False
        self.v3 = False
        self.timers = False
        self.v4 = self.lighting = False
        self.lamp = None
        self.offer_time = 0
        self.timer_nonce, self.timer_prior, self.timer_stamp = "", {}, 0
        self.timer_ack, self.timer_result = "", 0
        self.offered = {}

    def check(self, product, record, item):
        state = self.state
        owner = state["adoption"]
        rows = state["discovery"].snapshot()
        if (not state["ready"] or self.hass.state != CoreState.running or not owner.available
                or owner.records.get(product) is not record or record["phase"] != "adopted"
                or not item.owned or item.firmware not in LIVE_FIRMWARE or ambiguous(rows, item)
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
        policy = None
        if self.v4:
            grant, policy = await self.hass.async_add_executor_job(read_v4_files, self.path)
            self.check(product, record, item)
            if time.monotonic() - self.offer_time > 1.6:
                return 3
        else:
            grant = await self.hass.async_add_executor_job(read_grant, self.path)
            self.check(product, record, item)
        current = snapshot(self.hass, self.state, product, record, grant, self.extended, self.v3,
                           policy=policy)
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


    def lamp_offer(self, product, record):
        if not self.lighting or not record.get("lighting", {}).get("grant"):
            return None
        areas = room_areas(self.hass, self.state, product, record, build_inventory)
        return lighting.managed_offer(self.hass, record, areas)

    async def lamp_action(self, product, record, item, msg, sent, diagnostics):
        prior, self.lamp = self.lamp, None
        if (not self.lighting or not prior or prior != sent or not diagnostics
                or not diagnostics["wifi"] or diagnostics["room"] != prior["room"]):
            return 3
        self.check(product, record, item)
        current = self.lamp_offer(product, record)
        call = lighting.command(prior, current, msg["id"], msg["op"])
        now = time.monotonic()
        slot = ("lamp", msg["id"])
        if (not call or now-self.offer_time > 1.6 or now-self.last.get(slot, -100) < 1):
            return 3
        self.last[slot] = now
        try:
            async with asyncio.timeout(4):
                await self.hass.services.async_call(*call, blocking=True)
        except Exception:
            return 3
        return 2

    async def timer_offers(self, product, record, item, room):
        if room < 0:
            return {}
        path = Path(self.path)
        grants, pins = await self.hass.async_add_executor_job(read_timer_files, path)
        self.check(product, record, item)
        if not valid_assignments(grants, pins):
            return {}
        selection = {}
        targets = snapshot(self.hass, self.state, product, record, grants, True, True, selection)
        offers = {}
        for pin in pins:
            key = pin["grant"]["key"]
            if (selection.get(key) != room or key not in targets
                    or targets[key][0] != pin["climate"] or not targets[key][1]["grant"]):
                continue
            value = timer_control.read(self.hass, pin["timer"], pin["registry"])
            if value:
                offers[key] = value
        return offers

    async def timer_poll(self, product, record, item, room):
        offers = await self.timer_offers(product, record, item, room)
        nonce = secrets.token_hex(12)
        layout = record["layout"]
        frame = dict(v=1, revision=layout["revision"], sha256=layout["sha256"], nonce=nonce,
                     timers=[dict(id=k, state=timer_control.status(v), seconds=v.remaining)
                             for k, v in offers.items()],
                     ack=self.timer_ack, result=self.timer_result)
        now = time.monotonic()
        previous, prior, stamp = self.timer_nonce, self.timer_prior, self.timer_stamp
        self.timer_nonce, self.timer_prior, self.timer_ack, self.timer_result = "", {}, "", 0
        reply = await self.hass.async_add_executor_job(self.peer.poll, encode(frame))
        self.check(product, record, item)
        if (not isinstance(reply, dict) or set(reply) != {"nonce", "event", "id", "op"}
                or not all(isinstance(v, str) for v in reply.values()) or reply["nonce"] != nonce):
            raise ValueError("Unexpected timer response")
        self.timer_nonce, self.timer_prior, self.timer_stamp = nonce, offers, now
        key, op = reply["id"], reply["op"]
        if not previous or reply["event"] != previous:
            return
        self.timer_ack, self.timer_result = previous, 3
        if key not in prior or not prior[key].matches(offers.get(key)):
            return
        if op == "cancel":
            minutes = None
        elif re.fullmatch("start:[1-9][0-9]{1,2}", op):
            minutes = int(op[6:])
            if not timer_control.duration_allowed(minutes):
                return
        else:
            return
        current = await self.timer_offers(product, record, item, room)
        if time.monotonic() - stamp > 1.5 or not prior[key].matches(current.get(key)):
            return
        # Consume the offer even if HA times out. Never retry an uncertain outcome.
        self.timer_prior = {}
        try:
            async with asyncio.timeout(1):
                if await timer_control.dispatch(self.hass, prior[key], minutes):
                    self.timer_result = 2
        except Exception:
            log(_LOGGER, logging.WARNING, new_id(), "mam.timer", "Timer request not confirmed")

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
        if "unified" in record:
            from .live_v5 import exchange
            return await exchange(self, product, record, item)
        policy = None
        if self.v4:
            grant, policy = await self.hass.async_add_executor_job(read_v4_files, self.path)
            self.check(product, record, item)
        targets = snapshot(self.hass, state, product, record, grant, self.extended, self.v3,
                           policy=policy)
        lamp = self.lamp_offer(product, record)
        if lamp and lamp["id"] in targets:
            raise ValueError("Conflicting control key")
        nonce = secrets.token_hex(12)
        data = dict(revision=record["layout"]["revision"], sha256=record["layout"]["sha256"],
                    nonce=nonce, states=[dict(id=k, **(v4_row(v) if self.v4 else v))
                                         for k, (_, v) in targets.items()],
                    ack=self.ack, result=self.result)
        if self.v4:
            data.update(v=4, lamp={k: lamp[k] for k in ("id", "room", "mode")} if lamp else None)
        start = time.monotonic()
        previous, self.previous = self.previous, ""
        msg = await self.hass.async_add_executor_job(self.peer.poll, encode(data))
        self.check(product, record, item)
        data = None
        if item.firmware in DIAGNOSTIC_FIRMWARE:
            data = validate(msg.pop("diagnostics", None))
            if (data["revision"], data["sha256"]) != (record["layout"]["revision"], scope[3]):
                raise ValueError("Profile mismatch")
        if (set(msg) != {"nonce", "event", "id", "op"} or msg["nonce"] != nonce
                or not all(isinstance(v, str) for v in msg.values())):
            raise ValueError("Unexpected climate response")
        owner = state["adoption"]
        owner.monitors.setdefault(product, Monitor()).observe(
            item, record, self.hass.loop.time(), data, live=True
        )
        owner.online[product] = (item.address, self.hass.loop.time())
        self.previous = nonce
        self.ack, self.result = "", 0
        if msg["op"] == "ready_v2" and not msg["event"] and not msg["id"]:
            self.extended = True
        elif (self.extended and msg["op"] == "ready_v3"
              and not msg["event"] and not msg["id"]):
            self.v3 = True
        elif (self.v3 and data is not None and msg["op"] == "ready_timer_v1"
              and not msg["event"] and not msg["id"]):
            self.timers = True
        elif (self.timers and self.v3 and not self.v4 and data is not None
              and msg["op"] in ("ready_v4", "ready_v4_light") and not msg["event"] and not msg["id"]):
            self.v4 = True
            self.lighting = msg["op"] == "ready_v4_light"
        elif msg["event"] and msg["event"] == previous:
            self.ack = previous
            if lamp and msg["id"] == lamp["id"]:
                self.result = await self.lamp_action(product, record, item, msg, lamp, data)
            else:
                self.result = await self.act(product, record, item, msg, previous, targets, start)
            log(_LOGGER, logging.INFO, new_id(), "mam.control",
                "Service returned" if self.result == 2 else "Request not confirmed")
        self.offer_time = start
        self.lamp = lamp
        self.offered = targets
        if self.timers and self.peer.count < 60:
            await self.timer_poll(product, record, item, data["room"] if data["wifi"] else -1)
        if self.peer.count >= 60:
            self.close()

    async def run(self, product, attempt, capacity):
        """Keep only this adopted peer alive. Never hold the entry-wide write lock."""
        owner = self.state["adoption"]
        grant = {}
        base = self.path
        try:
            while self.state["ready"]:
                delay = POLL_INTERVAL
                async with owner.channel(product):
                    record = owner.records.get(product)
                    if not eligible(record) or record["attempt"] != attempt:
                        return
                    if (not owner.available or product in owner.updating or 'transfer' in record
                            or not self.state.get("discovery")):
                        self.close()
                    else:
                        try:
                            # Limit concurrent work, not the number of configured products.
                            async with capacity:
                                if not self.peer and "unified" not in record:
                                    self.path = await self.hass.async_add_executor_job(
                                        policy_path, base, product)
                                    grant = await self.hass.async_add_executor_job(read_grant, self.path)
                                await self.tick(product, record, grant)
                                self.errors = 0
                        except Exception as exc:
                            self.close()
                            owner.monitors.setdefault(product, Monitor()).fail("sync")
                            owner.online.pop(product, None)
                            self.errors += 1
                            if self.errors == 4 and not isinstance(exc, (ValueError, PermissionError)):
                                log(_LOGGER, logging.WARNING, new_id(), "mam.climate",
                                    f"Device sync paused ({type(exc).__name__})")
                            delay = RETRY_INTERVAL
                await asyncio.sleep(delay)
        finally:
            self.close()


POLL_INTERVAL = 0.4
RETRY_INTERVAL = 2.0
MAX_IN_FLIGHT = 8


def eligible(record):
    return bool(record and record["phase"] == "adopted" and record.get("layout"))


def policy_path(base, product):
    """Optional individual DEV policy directory. Legacy grants still require exact scope."""
    base = Path(base)
    parent = base.parent / ".mam-devices" / product
    try:
        parent.stat()
    except FileNotFoundError:
        return base
    return parent / base.name


async def supervise(hass, state, path):
    owner = state["adoption"]
    workers = {}
    capacity = asyncio.Semaphore(MAX_IN_FLIGHT)
    try:
        while state["ready"]:
            wanted = {p: r["attempt"] for p, r in owner.records.items() if eligible(r)}
            for product, (attempt, task) in tuple(workers.items()):
                if task.done() or wanted.get(product) != attempt:
                    if not task.done():
                        task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    del workers[product]
                    owner.sessions.pop(product, None)
            for product, attempt in wanted.items():
                if product in workers:
                    continue
                session = owner.sessions[product] = Session(hass, state, path)
                task = hass.async_create_background_task(
                    session.run(product, attempt, capacity), "MAM device sync", eager_start=False)
                workers[product] = attempt, task
            await asyncio.sleep(POLL_INTERVAL)
    finally:
        tasks = [task for _, task in workers.values()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        owner.sessions.clear()


def start(hass, state, path):
    if (task := state.get("live_task")) is not None and not task.done():
        return
    state["live_task"] = hass.async_create_background_task(
        supervise(hass, state, path), "MAM device supervisor", eager_start=False)


async def stop(state):
    task = state.pop("live_task", None)
    if task:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
