"""Review and persist one owner-scoped v4 lighting permission per Mini."""
from hashlib import sha256
import hmac

from homeassistant.helpers import area_registry as ar, entity_registry as er

from . import lighting
from .discovery_contract import DIAGNOSTIC_FIRMWARE
from .adoption import _selected, ambiguous
from .configuration import encode, room_areas


def _choices(hass, state, product, record, inventory):
    owner = state["adoption"]
    monitor = owner.monitors.get(product)
    layout = record.get("layout")
    if (not layout or layout["phase"] == "failed" or not monitor or monitor.failure
            or not monitor.sample or not monitor.sample["wifi"]
            or hass.loop.time() - monitor.received >= 20
            or monitor.firmware not in DIAGNOSTIC_FIRMWARE
            or monitor.sample["revision"] != layout["revision"]
            or monitor.sample["sha256"] != layout["sha256"]
            or not state.get("discovery") or not state["context"].available
            or state["context"].closed or product in owner.updating):
        return []
    rows = state["discovery"].snapshot()
    try:
        item = _selected(rows, product)
        if (not item.owned or item.firmware != monitor.firmware or ambiguous(rows, item)
                or owner.online.get(product, (None,))[0] != item.address):
            return []
        areas = room_areas(hass, state, product, record, inventory, require_climate=True)
    except (ValueError, KeyError):
        return []
    return [row for row in lighting.inventory(hass) if areas.count(row["area_id"]) == 1]


def _review(hass, state, product, record, inventory, secret):
    access = record.get("lighting", {"revision": 0, "grant": None})
    grant = access["grant"]
    layout = record.get("layout", {})
    scope = [product, record["attempt"], record["name"], layout.get("sha256"), access]

    def token(value):
        return hmac.digest(secret, encode([scope, value]), "sha256").hex()

    result = dict(revision=access["revision"], current=None, choices=[])
    grants = {}
    if grant:
        # Revocation never depends on a working device or the current registry.
        area = ar.async_get(hass).async_get_area(grant["area"])
        result["current"] = dict(entity_id=grant["entity"], area_id=grant["area"],
                                 area=area.name if area else grant["area"], token=token("revoke"))
    else:
        for row in _choices(hass, state, product, record, inventory):
            entry = er.async_get(hass).async_get(row["entity_id"])
            candidate = dict(entity=entry.entity_id, registry=entry.id, area=row["area_id"],
                             identity=lighting.identity(entry), lighting=True,
                             attempt=record["attempt"], profile=layout["sha256"])
            key = token([candidate, row])
            grants[key] = candidate
            result["choices"].append(dict(row, token=key))
    return result, grants


async def manage(hass, state, secret, msg, authorized, inventory, audit):
    owner = state["adoption"]
    async with owner.manage(secret, msg["target"], authorized) as product:
        record = owner.records[product]
        if "transfer" in record or "unified" in record:
            raise ValueError("Unified profile requires a compatible operation")
        action = msg["action"]
        fields = set(msg) - {"id", "type", "target", "transaction_id", "action"}

        def review():
            return _review(hass, state, product, record, inventory, secret)

        if action == "review" and not fields:
            return review()[0]
        audit.target(product, "lighting_" + action)
        if msg.get("confirm") is not True or "token" not in fields:
            raise ValueError("Confirmation required")
        token = msg["token"]
        info, grants = review()
        if action == "authorize":
            selected = grants[token]
            required = {"token", "confirm"}
            if selected["entity"].startswith("switch."):
                if msg.get("designate") is not True:
                    raise ValueError("Designation required")
                required.add("designate")
            grant = selected
        elif action == "revoke" and info["current"] and token == info["current"]["token"]:
            required = {"token", "confirm"}
            selected = record["lighting"]["grant"]
            grant = None
        else:
            raise ValueError("Review expired")
        if fields != required:
            raise ValueError("Unexpected fields")
        revision = info["revision"] + 1
        component = sha256(encode([selected["area"], selected["registry"],
                                   selected["identity"]])).hexdigest()[:24]
        await audit.begin(prior=info["revision"], requested=revision, component=component,
                          profile=record["layout"]["revision"],
                          added=[component] if grant else [], removed=[] if grant else [component])

        async def still_allowed():
            return await authorized() and (grant is None or review()[1].get(token) == grant)

        updated = dict(record, lighting=dict(revision=revision, grant=grant))
        lighting.validate_access(updated)
        await owner._commit(product, updated, still_allowed)
        owner.disconnect(product)
        await audit.record("local", observed=revision)
        return dict(revision=revision, granted=bool(grant))
