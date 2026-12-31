"""Ordered, binding-specific room profiles. No HA credentials or executable actions."""
import base64
import hashlib
import json

from homeassistant.helpers import entity_registry as er

from . import adoption_wire, lighting, publication
from .adoption import _selected, ambiguous
from .discovery_contract import CONTEXT_FIRMWARE, DIAGNOSTIC_FIRMWARE, PROFILE_FIRMWARE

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


def room_areas(hass, state, product, record, build_inventory, *, require_climate=False):
    inventory = build_inventory(hass)
    rows = catalog(hass, inventory, state["context"], product, context_rooms=True)
    layout = record["layout"]
    raw = document(product, layout["revision"], rows, layout["keys"])
    if digest(raw) != layout["sha256"]:
        raise ValueError("Area changed")
    rooms = json.loads(raw)["rooms"]
    if require_climate and not 1 <= sum(len(r["controls"]) for r in rooms) <= 8:
        raise ValueError("Unsupported Climate profile")
    areas = {digest(encode([product, a["id"]]))[:24]: a["id"] for a in inventory["areas"]}
    return [areas[room["id"]] for room in rooms]


def retain(previous, keys, rows):
    lineage = previous.get("lineage", {})
    return {
        key: lineage.get(key, [previous["revision"], previous["sha256"]])
        for key in keys if key in previous["keys"] and not rows[key].get("context_only")
    }


async def configure(hass, state, secret, msg, authorized, inventory, audit=None):
    owner = state["adoption"]
    async with owner.manage(secret, msg["target"], authorized) as product:
        if audit:
            audit.target(product, "layout" if "display" in msg else "profile")
        record = owner.records[product]
        if "transfer" in record or "unified" in record:
            raise ValueError("Unified profile requires a compatible operation")
        if product in getattr(owner, "updating", ()):
            raise ValueError("Firmware update in progress")
        previous = record.get("layout", {})
        discovery = state["discovery"]
        snapshot = discovery.snapshot()
        item = _selected(snapshot, product)
        if item.firmware not in PROFILE_FIRMWARE or not item.owned or ambiguous(snapshot, item):
            raise ValueError("Unsupported device")
        await discovery.validate_route(item)

        def current():
            return catalog(hass, inventory(hass), state["context"], product,
                           context_rooms=context_rooms)

        def lamp_target():
            access = record.get("lighting", {})
            grant = access.get("grant")
            if not grant or not state["context"].available or state["context"].closed:
                return None
            try:
                snapshot = inventory(hass)
                areas = room_areas(hass, state, product, record, lambda _: snapshot, require_climate=True)
                lamp = lighting.managed_offer(hass, record, areas)
            except (KeyError, ValueError):
                return None
            if not lamp:
                return None
            room = next(a["name"] for a in snapshot["areas"] if a["id"] == grant["area"])
            return dict(area=room, entity_id=lamp["_entity"], revision=access["revision"])

        async def call(path, body):
            await owner._check(authorized)
            snapshot = discovery.snapshot()
            if _selected(snapshot, product) != item or ambiguous(snapshot, item):
                raise ValueError("Device changed")
            if (msg.get("display") == "lighting" and path in ("ui-begin", "ui-chunk", "ui-commit")
                    and (not expected_lamp or lamp_target() != expected_lamp)):
                raise ValueError("Lighting permission changed")
            code, reply, seen = await hass.async_add_executor_job(
                adoption_wire.request, item.address, record["pair"], "config/" + path,
                body, record["pin"])
            if code != 200 or seen != record["pin"]:
                raise ValueError("Configuration refused")
            return reply

        expected_lamp = None
        owner.disconnect(product)
        status = await call("status", {})
        active = status["active"]
        if type(active) is not int or active < 0 or status.get("schema") != 1:
            raise ValueError("Invalid status")
        context_rooms = item.firmware in CONTEXT_FIRMWARE and status.get("max_schema") == 2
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
        if "display" in msg:
            if ("keys" in msg or phase != "applied" or item.firmware not in DIAGNOSTIC_FIRMWARE
                    or not any(not rows[k].get("context_only") for k in selected)):
                raise ValueError("An applied Climate profile is required")

            def unchanged():
                return owner.records.get(product) is record and current() == rows

            expected_lamp = lamp_target()
            display_stamp = digest(encode([stamp, msg["target"], record["name"], record.get("lighting")]))
            return await publication.publish(hass, call, msg, display_stamp, unchanged, audit,
                                             target=lamp_target)
        if "keys" not in msg:
            if audit:
                await audit.record(phase, observed=active, requested=previous.get("revision", 0))
            return dict(rows=list(rows.values()), keys=[k for k in selected if k in rows],
                        active=active, revision=previous.get("revision", 0), phase=phase, stamp=stamp)
        if msg.get("stamp") != stamp:
            raise ValueError("Stale catalog")
        revision = max(active, previous.get("revision", 0)) + 1
        keys = msg["keys"]
        if phase == "applied" and keys == selected:
            if audit:
                await audit.record("unchanged", observed=active)
            return dict(phase="applied", revision=active, unchanged=True)
        raw = document(product, revision, rows, keys)
        sig = dict(revision=revision, sha256=digest(raw))
        layout = dict(**sig, keys=keys, phase="pending")
        if phase == "applied":
            # Preserve only continuous membership. The original external grant and
            # registry identity must still match on every command.
            layout["lineage"] = retain(previous, keys, rows)
        # Keep the confirmed profile available until the device accepts commit.
        # The lock excludes live dispatch throughout the transfer.
        if audit:
            await audit.begin(prior=active, requested=revision,
                              added=sorted(set(keys) - set(selected)),
                              removed=sorted(set(selected) - set(keys)) + (
                                  ["lighting"] if record.get("lighting", {}).get("grant") else []),
                              reordered=keys != selected and set(keys) == set(selected))
        # A different profile must never inherit a lamp, even if its room survives.
        replacement = {k: v for k, v in record.items() if k != "lighting"}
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
            await owner._commit(product, {**replacement, "layout": layout}, authorized)
            committing = True
            if (await call("commit", sig)).get("ready") is not True:
                raise ValueError("Commit refused")
        except Exception:
            if not committing:
                try:
                    await call("abort", sig)
                except Exception:
                    pass
            if audit and not committing:
                await audit.record("failed")
            if committing:
                await owner._commit(product, {**replacement, "layout": {**layout, "phase": "failed"}}, authorized)
            raise
        if audit:
            await audit.record("pending")
        return dict(phase="pending", revision=revision)
