"""Read-only selection of registered controls for one adopted Magic Box."""
import hmac

from homeassistant.helpers import entity_registry as er

from . import lighting
from .adoption import binding_id
from .configuration import encode


def draft(hass, owner, secret, target, selection, inventory):
    """Resolve a draft from current HA data. Tokens are never operational grants."""
    if not owner.available or len(selection) != len(set(selection)):
        raise ValueError("Invalid selection")
    record, = [r for product, r in owner.records.items()
               if r["phase"] == "adopted" and binding_id(secret, product, r) == target]
    layout = record.get("layout", {})
    scope = ["controls/draft", target, layout.get("revision"), layout.get("sha256"),
             record.get("lighting", {}).get("revision", 0)]
    source = inventory(hass)["areas"]
    areas = {area["id"]: dict(id=area["id"], name=area["name"], controls=[], selection=[])
             for area in source}
    registry = er.async_get(hass)
    index = {}

    def add(area_id, row):
        entity = row["entity_id"]
        entry = registry.async_get(entity)
        if not entry or entry.disabled_by or entry.platform == "group":
            return
        if row["domain"] == "climate":
            state = hass.states.get(entity)
            if not state or state.state in ("unavailable", "unknown") or "entity_id" in state.attributes:
                return
        identity = [scope, area_id, entry.id, entity, lighting.identity(entry), row["name"]]
        token = hmac.digest(secret, encode(identity), "sha256").hex()
        area = areas[area_id]
        area["controls"].append(dict(name=row["name"], domain=row["domain"],
                                     entity_id=entity, token=token))
        index[token] = area

    for area in source:
        for row in area["climate"]:
            add(area["id"], row)
    for row in lighting.inventory(hass):
        add(row["area_id"], row)
    for area in areas.values():
        area["controls"].sort(key=lambda row: (row["name"].casefold(), row["entity_id"]))
    for token in selection:
        if token not in index:
            raise ValueError("Stale selection")
        index[token]["selection"].append(token)
    return list(areas.values())
