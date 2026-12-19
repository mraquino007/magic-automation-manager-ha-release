"""Ordered, binding-specific room profiles. No HA credentials or executable actions."""
import base64
import hashlib
import json

from homeassistant.helpers import entity_registry as er

from . import adoption_wire
from .adoption import _selected, ambiguous, binding_id

FIRMWARE = "0.0.3-dev"


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def label(value):
    return (isinstance(value, str) and value.isprintable() and value.strip()
            and len(value.encode()) <= 64 and not any(c in value for c in '"\\'))


def catalog(hass, inventory, context, product, *, context_rooms=False):
    """Resolve every selection against the current entity registry, never a name."""
    registry = er.async_get(hass)
    links = context.data["by_area"]
    rows = {}
    for area in inventory["areas"]:
        key = area["id"]
        if key in context.data["pending"] or not label(area["name"]):
            continue
        if context_rooms and not area["climate"] and links.get(key):
            group = digest(encode([product, key]))[:24]
            rows[group] = dict(id=group, label="Não existem controles cadastrados",
                               room=area["name"], group=group, beacon=links[key],
                               context_only=True)
        for unit in area["climate"]:
            entry = registry.async_get(unit["entity_id"])
            if not entry or entry.disabled_by or not label(unit["name"]):
                continue
            token = digest(encode([product, key, entry.id]))[:24]
            rows[token] = dict(id=token, label=unit["name"], room=area["name"],
                               group=digest(encode([product, key]))[:24], beacon=links.get(key))
    return rows


def document(product, revision, rows, selection):
    if (type(revision) is not int or not 1 <= revision <= 2147483647
            or len(selection) != len(set(selection))):
        raise ValueError("Invalid selection")
    rooms = {}
    schema = 1
    for key in selection:
        row = rows[key]
        room = rooms.setdefault(row["group"], dict(id=row["group"], label=row["room"],
                                                   beacon=row["beacon"], controls=[]))
        if row.get("context_only"):
            if not room["beacon"] or key != room["id"]:
                raise ValueError("Missing room beacon")
            schema = 2
        else:
            room["controls"].append(dict(id=key, label=row["label"], operations=["power_on"]))
        if len(rooms) > 16 or len(room["controls"]) > 8:
            raise ValueError("Room limit")
    raw = encode(dict(schema=schema, device=product, revision=revision, rooms=list(rooms.values())))
    if len(raw) > 8192:
        raise ValueError("Size limit")
    return raw


async def configure(hass, state, secret, msg, authorized, inventory):
    owner = state["adoption"]
    async with owner.lock:
        await owner._check(authorized)
        product, = [p for p, r in owner.records.items()
                    if r["phase"] == "adopted" and binding_id(secret, p, r) == msg["target"]]
        record = owner.records[product]
        previous = record.get("layout", {})
        discovery = state["discovery"]
        snapshot = discovery.snapshot()
        item = _selected(snapshot, product)
        if item.firmware not in (FIRMWARE, "0.0.4-dev", "0.0.5-dev") or not item.owned or ambiguous(snapshot, item):
            raise ValueError("Unsupported device")
        await discovery.validate_route(item)

        def current():
            return catalog(hass, inventory(hass), state["context"], product,
                           context_rooms=context_rooms)

        async def call(path, body):
            await owner._check(authorized)
            if _selected(discovery.snapshot(), product) != item:
                raise ValueError("Device changed")
            code, reply, seen = await hass.async_add_executor_job(
                adoption_wire.request, item.address, record["pair"], "config/" + path,
                body, record["pin"])
            if code != 200 or seen != record["pin"]:
                raise ValueError("Configuration refused")
            return reply

        status = await call("status", {})
        active = status["active"]
        if type(active) is not int or active < 0 or status.get("schema") != 1:
            raise ValueError("Invalid status")
        context_rooms = item.firmware in ("0.0.4-dev", "0.0.5-dev") and status.get("max_schema") == 2
        rows = current()
        stamp = digest(encode([rows, previous, status]))
        selected = previous.get("keys", [])
        phase = previous.get("phase", "empty")
        if previous:
            if (previous["revision"], previous["sha256"]) == (active, status["sha256"]):
                phase = "applied"
            elif phase == "applied" or status.get("failed") == previous["revision"]:
                phase = "failed"
            if any(k not in rows for k in selected) or digest(document(
                    product, previous["revision"], rows, selected)) != previous["sha256"]:
                phase = "changed"
        if "keys" not in msg:
            return dict(rows=list(rows.values()), keys=[k for k in selected if k in rows],
                        active=active, revision=previous.get("revision", 0), phase=phase, stamp=stamp)
        if msg.get("stamp") != stamp:
            raise ValueError("Stale catalog")
        revision = max(active, previous.get("revision", 0)) + 1
        keys = msg["keys"]
        raw = document(product, revision, rows, keys)
        sig = dict(revision=revision, sha256=digest(raw))
        layout = dict(**sig, keys=keys, phase="pending")
        await owner._commit(product, {**record, "layout": layout}, authorized)
        committing = False
        try:
            resume = await call("begin", {**sig, "size": len(raw)})
            offset = resume["offset"]
            if type(offset) is not int or not 0 <= offset <= len(raw):
                raise ValueError("Offset")
            while offset < len(raw):
                part = raw[offset:offset + 576]
                result = await call("chunk", {**sig, "offset": offset,
                                               "data": base64.b64encode(part).decode()})
                offset += len(part)
                if result["offset"] != offset:
                    raise ValueError("Incomplete")
            if current() != rows:
                raise ValueError("Inventory changed")
            committing = True
            if (await call("commit", sig)).get("ready") is not True:
                raise ValueError("Commit refused")
        except Exception:
            if not committing:
                try:
                    await call("abort", sig)
                except Exception:
                    pass
            await owner._commit(product, {**record, "layout": {**layout, "phase": "failed"}}, authorized)
            raise
        return dict(phase="pending", revision=revision)
