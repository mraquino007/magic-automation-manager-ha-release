"""One confirmed room per authenticated v5 exchange."""
import asyncio
import re
import secrets
import time

from . import dimmer
from . import adoption_wire as wire, timer_control
from .configuration import encode
from .control_profile import actions, climate_entity, current_entry, require
from .diagnostics import Monitor, validate
from .temperature import adjacent, choices, climate_call, tenths

MODES = ("off", "cool", "heat", "auto", "fan_only", "dry", "heat_cool")


def frame(sig, room=-1, rows=(), ack="", result=0):
    return dict(v=5, **sig, nonce=secrets.token_hex(12), ack=ack, result=result,
                room=room, states=rows)


def check_response(message, sent, count):
    require(type(message) is dict and set(message) == {"nonce","event","id","op","diagnostics"}
            and all(isinstance(message[k], str) for k in ("nonce","event","id","op"))
            and message["nonce"] == sent["nonce"])
    data = validate(message["diagnostics"])
    require(data["wifi"] and data["room"] < count and data["revision"] == sent["revision"]
            and data["sha256"] == sent["sha256"])
    if not message["event"]:
        require(not message["id"] and not message["op"])
    return data


def probe(address, record, sig, count):
    peer = wire.LivePeer(None, address, record["pair"], record["pin"])
    try:
        sent = frame(sig)
        msg = peer.poll(encode(sent))
        check_response(msg, sent, count)
        require(not msg["event"])
    finally:
        peer.close()


def reading(hass, mapping, control):
    key = control["id"]
    pin = mapping["pins"][key]
    entry = current_entry(hass, pin)
    mask = actions(hass, entry, pin) & control["actions"] if entry else 0
    if not mask:
        return [key] + [0]*9, {}, None
    state = hass.states.get(entry.entity_id)
    if control["kind"] != "climate":
        mode = 1 if state.state == "off" else 2
        if control["kind"] == "light" and control["actions"] == 7:
            level = dimmer.level(state)
            if level is not None:
                values = {"preset": dimmer.preset(hass, entry) if mode == 1 else None,
                          "raw": state.attributes.get("brightness") if mode == 2 else None}
                return [key, mode, mode | 4, 0, level] + [0]*5, values, None
        return [key, mode, mode] + [0]*7, {}, None
    if state.state not in MODES:
        return [key] + [0]*9, {}, None
    mode = MODES.index(state.state)+1
    value = dict(mode=mode, grant=1, temp=tenths(state.attributes.get("temperature")))
    adjacent(value, state.attributes, hass.config.units.temperature_unit, climate_entity(hass, entry.entity_id))
    enabled = 1 if mode == 1 else 2
    if mask & 4 and (value["dn"] or value["up"]):
        enabled |= 4
    else:
        value.update(dn=0, up=0)
    c = choices(state.attributes, mode, True)
    if mask & 8 and c & 60:
        enabled |= 8
    else:
        c &= 3
    value["c"] = c
    timer = timer_control.read(hass, **pin["timer"]) if mask & 48 else None
    if timer:
        enabled |= 16 if timer.state == "idle" else 32
    return [key, mode, enabled, c, value["temp"], value["u"], value["dn"], value["up"],
            timer_control.status(timer) if timer else 0, timer.remaining if timer else 0], value, timer


async def dispatch(hass, control, pin, offer, op):
    row, values, timer = offer
    bits = row[2]
    if not bits:
        return False
    if timer and (op == "cancel" or re.fullmatch("start:[1-9][0-9]{1,2}", op)):
        minutes = None if op == "cancel" else int(op[6:])
        required = 32 if minutes is None else 16
        if control["kind"] != "climate" or not bits & required or pin.get("timer") != {
                "entity_id": timer.entity_id, "registry_id": timer.registry_id}:
            return False
        return await timer_control.dispatch(hass, timer, minutes)
    domain = control["kind"]
    entity = pin["entity"]
    if domain == "light" and bits & 4 and control["actions"] == 7:
        if re.fullmatch(r"brightness:(?:[1-9][0-9]?|100)", op):
            target = int(op[11:])
        elif op == "power_on" and bits & 1:
            target = values.get("preset")
        else:
            target = None
        if target is not None:
            await hass.services.async_call("light", "turn_on",
                                           {"entity_id": entity, "brightness_pct": target}, blocking=True)
            return True
    if op in ("power_on", "power_off") and bits & (1 if op == "power_on" else 2):
        if domain != "climate":
            await hass.services.async_call(domain, "turn_on" if op == "power_on" else "turn_off",
                                           {"entity_id":entity}, blocking=True)
            return True
        call = climate_call(entity, op, values)
    elif domain != "climate":
        return False
    elif bits & 4 and re.fullmatch("temperature:[1-9][0-9]{0,3}", op):
        call = climate_call(entity, "temperature", values, int(op[12:]))
    elif bits & 8 and op.startswith("fan:"):
        call = climate_call(entity, op, values)
    else:
        return False
    if not call:
        return False
    await hass.services.async_call("climate", *call, blocking=True)
    return True


async def exchange(session, product, record, item):
    hass = session.hass
    mapping = record["unified"]
    rooms = mapping["profile"]["rooms"]
    room = session.room
    controls = rooms[room]["controls"] if room >= 0 else []
    rows = {c["id"]:reading(hass, mapping, c) for c in controls}
    sig = dict(revision=mapping["profile"]["revision"], sha256=mapping["sha256"])
    sent = frame(sig, room, [r[0] for r in rows.values()], session.ack, session.result)
    now = time.monotonic()
    msg = await hass.async_add_executor_job(session.peer.poll, encode(sent))
    session.check(product, record, item)
    data = check_response(msg, sent, len(rooms))
    owner = session.state["adoption"]
    owner.monitors.setdefault(product, Monitor()).observe(item, record, hass.loop.time(), data, live=True)
    owner.online[product] = item.address, hass.loop.time()
    session.ack, session.result = "", 0
    key = msg["id"]
    if msg["event"] and msg["event"] == session.previous:
        session.ack, session.result = session.previous, 3
        session.previous = ""
        if (data["room"] == room and key in rows and key in session.offered
                and time.monotonic()-session.offer_time <= 1.6):
            control = next(c for c in controls if c["id"] == key)
            prior = session.offered[key]
            current = reading(hass, mapping, control)
            def stable(sample):
                return (sample[0][:-1] == prior[0][:-1] and sample[1] == prior[1]
                        and (prior[2] is None or prior[2].matches(sample[2])))
            if stable(rows[key]) and stable(current):
                async with asyncio.timeout(4):
                    if await dispatch(hass, control, mapping["pins"][key], current, msg["op"]):
                        session.result = 2
    session.room = data["room"]
    session.previous = sent["nonce"] if room == session.room else ""
    session.offer_time, session.offered = now, rows
    if session.peer.count >= 60:
        session.close()
