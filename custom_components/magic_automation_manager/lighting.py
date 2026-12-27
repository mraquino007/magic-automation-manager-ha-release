"""Resolve a single explicitly authorized lighting target. No name inference."""
from hashlib import sha256
import re

from homeassistant.helpers import area_registry as ar, entity_registry as er, device_registry as dr


def effective_area(hass, entry):
    area = entry.area_id
    if area is None and entry.device_id:
        device = dr.async_get(hass).async_get(entry.device_id)
        area = device.area_id if device else None
    return area


def inventory(hass):
    """Return individual candidates only. No switch is designated by this read."""
    areas = {a.id: a.name or a.id for a in ar.async_get(hass).async_list_areas()}
    rows = []
    for entry in er.async_get(hass).entities.values():
        entity = entry.entity_id
        domain, _, name = entity.partition(".")
        if (domain not in ("light", "switch") or name == "all"
                or not re.fullmatch("[a-z0-9_]+", name) or entry.disabled_by
                or entry.platform == "group"):
            continue
        area = effective_area(hass, entry)
        if area not in areas:
            continue
        state = hass.states.get(entity)
        if (not state or state.state not in ("on", "off") or "entity_id" in state.attributes
                or not all(hass.services.has_service(domain, s) for s in ("turn_on", "turn_off"))):
            continue
        label = next((value.strip() for value in (
            entry.name, state.attributes.get("friendly_name"), entry.original_name, entity
        ) if isinstance(value, str) and value.strip()), entity)
        rows.append(dict(area_id=area, area=areas[area], entity_id=entity, name=label,
                         domain=domain, requires_designation=domain == "switch"))
    return sorted(rows, key=lambda r: (r["area"].casefold(), r["area_id"],
                                       r["name"].casefold(), r["entity_id"]))


def offer(hass, record, areas, grant):
    if (record.get("phase") != "adopted" or not isinstance(grant, dict)
            or set(grant) != {"entity", "registry", "area", "attempt", "profile", "lighting"}
            or grant["lighting"] is not True
            or grant["attempt"] != record["attempt"]
            or grant["profile"] != record["layout"]["sha256"]
            or not all(isinstance(grant[k], str) and grant[k] for k in grant if k != "lighting")):
        return None
    entity = grant["entity"]
    domain, _, name = entity.partition(".")
    if domain not in ("light", "switch") or not re.fullmatch("[a-z0-9_]+", name) or name == "all":
        return None
    entry = er.async_get(hass).async_get(entity)
    if (not entry or entry.disabled_by or entry.entity_id != entity
            or entry.id != grant["registry"] or entry.platform == "group"):
        return None
    area = effective_area(hass, entry)
    if area != grant["area"] or areas.count(area) != 1:
        return None
    state = hass.states.get(entity)
    if (not state or state.state not in ("on", "off") or "entity_id" in state.attributes
            or not all(hass.services.has_service(domain, s) for s in ("turn_on", "turn_off"))):
        return None
    scope = (grant["attempt"], grant["profile"], area, entry.id, entity, entry.unique_id)
    key = sha256(repr(scope).encode()).hexdigest()[:24]
    return dict(id=key, room=areas.index(area), mode=1 if state.state == "off" else 2,
                _entity=entity, _domain=domain)


def command(prior, current, key, operation):
    if not current or current != prior or current["id"] != key:
        return None
    expected = "power_on" if current["mode"] == 1 else "power_off"
    if operation != expected:
        return None
    return (current["_domain"], "turn_on" if operation == "power_on" else "turn_off",
            {"entity_id": current["_entity"]})


def identity(entry):
    """Pin even an in-place change of device, integration or unique ID."""
    return sha256(repr((entry.platform, entry.device_id, entry.unique_id)).encode()).hexdigest()


def validate_access(record):
    access = record["lighting"]
    if (record["phase"] != "adopted" or type(access) is not dict
            or set(access) != {"revision", "grant"} or type(access["revision"]) is not int
            or access["revision"] < 1):
        raise ValueError("Invalid lighting access")
    grant = access["grant"]
    if grant is None:
        return
    if (type(grant) is not dict or set(grant) != {
            "entity", "registry", "area", "attempt", "profile", "identity", "lighting"}
            or grant["lighting"] is not True
            or not all(type(v) is str and v for k, v in grant.items() if k != "lighting")
            or grant["attempt"] != record["attempt"]
            or grant["profile"] != record.get("layout", {}).get("sha256")
            or not re.fullmatch("[a-f0-9]{64}", grant["identity"])
            or not re.fullmatch(r"(light|switch)\.(?!all$)[a-z0-9_]+", grant["entity"])):
        raise ValueError("Invalid lighting scope")


def managed_offer(hass, record, areas):
    grant = record.get("lighting", {}).get("grant")
    if not grant:
        return None
    validate_access(record)
    entry = er.async_get(hass).async_get(grant["entity"])
    if not entry or identity(entry) != grant["identity"]:
        return None
    return offer(hass, record, areas, {k: v for k, v in grant.items() if k != "identity"})
