"""Compile reviewed HA selections. Only the data-only document crosses the wire."""
import hmac
import re

from homeassistant.components.climate.const import DATA_COMPONENT, ClimateEntityFeature
from homeassistant.helpers import entity_registry as er

from . import dimmer, lighting, publication, timer_control, unified
from .configuration import digest, encode
from .temperature import adjacent, supports, supported_modes, tenths

# Build identity (discovery version, signed build number, ELF digest) -> qualified profile.
# The DEV 802, 803, 1001 and 1002 builds are dual-slot images only.
BUILDS = {
    ("1.0.0", 1501, "8687902b132ecfcd9b3c2d7572b98aa2ac65dd7a332a06541de813c311ea9d44"): "mini-s3-v1",
    # Production-key QA images. OTA permissions are checked separately.
    ("0.0.6-dev", 1405, "19da010fac0d0bfeff235ad83a537b5747b6562400f0575087bfb3efbc18156f"): "mini-s3-v1",
    ("0.0.6-dev", 1407, "194d969037f0609d04b9be28e9d39bdbe94e3e14d5a95ddab539f689eece496f"): "mini-s3-v1",
    ("0.0.6-dev", 1406, "e50155d9762f9d078d00d23d293108d669ab2820a693af44f296ce1da3a2874a"): "mini-s3-v1",
    ("0.0.6-dev", 1301, "eb8779ec1072718daed4ebf50a7ffcd1618bbc66ee5f70c65af113e01b5afc1a"): "mini-s3-v1",
    # Factory USB build, eligible for profile publication only.
    ("0.0.6-dev", 801, "2e58a3c172ad5bec2dd568148d8d836bf922f99cd44c206bf66052d01e925800"): "mini-s3-v1",
    ("0.0.6-dev", 802, "199feeab4cec6fca1aeb23ca00becba890a87c771eb6a075fc501ed7751146e8"): "mini-s3-v1",
    ("0.0.6-dev", 1002, "c15082127efe2965728ef018b8d1024003a03c3821bb7301800566303dacc05d"): "mini-s3-v1",
    ("0.0.6-dev", 1001, "7cd26c3e048216c9b37e3690071aa11dd743f0e548b8a5ee27e8aa7ef8734dd1"): "mini-s3-v1",
    ("0.0.6-dev", 803, "ae7c3231919a7c780f50168245c77903e360b63de2634a45f912bf93db81b80d"): "mini-s3-v1",
    ("0.0.6-dev", 704, "7c2a58237a34d97db91326f93851734c5739fb48ad025a8b1a4b68ce6561845a"): "mini-s3-v1",
    ("0.0.6-dev", 704, "f5a34d12140806b456d73a465652dc8b342cfeda2ff6536b40cf46502f42ddb7"): "mini-s3-v1",
}
PROFILES = {"mini-s3-v1": dict(rooms=16, per_room=8, total=32, profile=8192,
                               layout=4128, bundle=12032, chunk=576)}
MAX_REV = 2147483647


def require(ok):
    if not ok:
        raise ValueError("Review the configuration")


def text_ok(value):
    return isinstance(value, str) and value.isprintable() and bool(value.strip()) and len(value.encode()) <= 64


def stable_id(product, record, *parts):
    return digest(encode([product, record["attempt"], *parts]))[:24]


def current_entry(hass, pin):
    entry = er.async_get(hass).async_get(pin["entity"])
    if (entry and not entry.disabled_by and entry.platform != "group"
            and entry.id == pin["registry"] and lighting.identity(entry) == pin["identity"]
            and lighting.effective_area(hass, entry) == pin["area"]):
        return entry
    return None


def climate_entity(hass, entity_id):
    component = hass.data.get(DATA_COMPONENT)
    return component.get_entity(entity_id) if component else None


def qualify_climate(hass, entry, pin):
    """Bind a new same-unit thermostat only after checking the HA and native grids."""
    if entry.platform == "smartir" or "qualified" in pin:
        return
    state = hass.states.get(entry.entity_id)
    unit = hass.config.units.temperature_unit
    entity = climate_entity(hass, entry.entity_id)
    if (not state or state.state not in ("off", "cool") or unit not in ("°C", "°F")
            or getattr(entity, "native_temperature_unit", None) != unit
            or state.attributes.get("temperature_unit", unit) != unit):
        return
    # Validate the target grid even while off. This probe never dispatches a service.
    probe = dict(mode=2, grant=1, temp=tenths(state.attributes.get("temperature")))
    adjacent(probe, state.attributes, unit, entity)
    if probe["dn"] or probe["up"]:
        pin["auto_unit"] = unit


def actions(hass, entry, pin):
    entity = entry.entity_id
    domain = entity.split(".")[0]
    state = hass.states.get(entity)
    if not state or "entity_id" in state.attributes or state.state in ("unknown", "unavailable"):
        return 0
    service = hass.services.has_service
    if domain in ("light", "switch"):
        return 3 if state.state in ("on", "off") and all(
            service(domain, op) for op in ("turn_on", "turn_off")) else 0
    attrs = state.attributes
    if (domain != "climate" or not service(domain, "set_hvac_mode")
            or not {"cool", "off"}.issubset(supported_modes(attrs))):
        return 0
    unit = hass.config.units.temperature_unit
    native = getattr(climate_entity(hass, entity), "native_temperature_unit", None)
    if entry.platform == "smartir":
        if unit != "°C" or native not in (None, "°C"):
            return 0
    elif "auto_unit" in pin:
        if unit != native or unit != pin["auto_unit"]:
            return 0
    elif not pin.get("qualified") or native != pin["qualified"]:
        return 0
    if unit not in ("°C", "°F") or attrs.get("temperature_unit", unit) != unit:
        return 0
    mask = 3
    if supports(attrs, ClimateEntityFeature.TARGET_TEMPERATURE) and service(domain, "set_temperature"):
        mask |= 4
    if supports(attrs, ClimateEntityFeature.FAN_MODE) and service(domain, "set_fan_mode"):
        mask |= 8
    if pin.get("timer") and timer_control.read(hass, **pin["timer"]) and all(
            service("timer", op) for op in ("start", "cancel")):
        mask |= 48
    return mask


def migrate(hass, record, entry, key, files):
    """Import exact pre-existing associations only. Never copy another binding's grants."""
    from .live_climate import permitted, valid_assignments

    layout = record.get("layout", {})
    grants, timers, policy = files
    if key not in layout.get("keys", []):
        return {}
    revisions = [[layout["revision"], layout["sha256"]], layout.get("lineage", {}).get(key)]
    if not any(pair and permitted(grants, dict(key=key, attempt=record["attempt"],
               profile=pair[1], revision=pair[0], unique_id=entry.unique_id)) for pair in revisions):
        return {}
    links = {}
    if valid_assignments(grants, timers):
        for row in timers:
            if row["climate"] == entry.entity_id and row["grant"]["key"] == key:
                links["timer"] = dict(entity_id=row["timer"], registry_id=row["registry"])
    native = getattr(climate_entity(hass, entry.entity_id), "native_temperature_unit", None)
    if native in ("°C", "°F") and policy.get("climate") == dict(
            entity=entry.entity_id, registry=entry.id, platform=entry.platform,
            native=native, conversion_verified=True):
        links["qualified"] = native
    return links


def editor(hass, state, product, secret, target, inventory, files, device, *, dimming=False):
    record = state["adoption"].records[product]
    ctx = state["context"]
    require(ctx.available and not ctx.closed)
    areas = unified.draft(hass, state["adoption"], secret, target, [], inventory)
    registry = er.async_get(hass)
    old = record.get("unified", {})
    prior, tokens, private = {}, {}, {}
    for area in areas:
        aid = area["id"]
        group = stable_id(product, record, "room", aid)
        beacon = ctx.data["by_area"].get(aid)
        area.update(group=group, beacon=beacon, context=False,
                    blocked=aid in ctx.data["pending"] or not text_ok(area["name"]))
        tokens[group] = area
        prior[digest(encode([product, aid]))[:24]] = group
        for row in area["controls"]:
            entry = registry.async_get(row["entity_id"])
            legacy = digest(encode([product, aid, entry.id]))[:24]
            key = stable_id(product, record, aid, entry.id, lighting.identity(entry), entry.entity_id)
            require(key not in tokens)
            pin = dict(area=aid, registry=entry.id, identity=lighting.identity(entry),
                       entity=entry.entity_id)
            saved = old.get("pins", {}).get(key, {})
            if saved:
                pin.update({k:saved[k] for k in ("timer","qualified") if k in saved})
            elif row["domain"] == "climate" and not old:
                pin.update(migrate(hass, record, entry, legacy, files))
            if row["domain"] == "climate":
                qualify_climate(hass, entry, pin)
            mask = actions(hass, entry, pin)
            if dimming and mask == 3 and row["domain"] == "light" and dimmer.capable(hass.states.get(entry.entity_id)):
                mask = 7
            if "timer" in pin and not mask & 48:
                mask = 0
            row.update(actions=mask, enabled=bool(mask and text_ok(row["name"]) and not area["blocked"]))
            private[row["token"]] = (key, pin, row)
            tokens[key] = row["token"]
            prior[legacy] = key
    missing, order = [], []

    def seed(key, label):
        value = tokens.get(prior.get(key, key))
        if isinstance(value, dict) and value["beacon"] and not value["blocked"]:
            value["context"] = True
            order.append(value["id"])
        elif isinstance(value, str) and private[value][2]["enabled"]:
            area_id = private[value][1]["area"]
            area = next(a for a in areas if a["id"] == area_id)
            area["selection"].append(value)
            order.append(area_id)
        else:
            missing.append(label)

    if old:
        for room in old["profile"]["rooms"]:
            if not room["controls"]:
                seed(room["id"], room["label"])
            for control in room["controls"]:
                seed(control["id"], room["label"] + " · " + control["label"])
    else:
        for index, key in enumerate(record.get("layout", {}).get("keys", [])):
            seed(key, f"Legacy selection {index+1}")
        grant = record.get("lighting", {}).get("grant")
        if grant:
            seed(stable_id(product, record, grant["area"], grant["registry"], grant["identity"],
                           grant["entity"]), grant["entity"])
    ranks = {key:i for i,key in enumerate(dict.fromkeys(order))}
    areas.sort(key=lambda area: ranks.get(area["id"], len(ranks)))
    scope = [target, record["name"], record.get("layout"), device, areas, missing, private,
             publication.PACKAGES]
    stamp = hmac.digest(secret, encode(scope), "sha256").hex()
    return dict(areas=areas, missing=missing, stamp=stamp), private


def compile_selection(product, record, view, private, selection, contexts, limits, packages, revision, hardware):
    require(len(set(selection)) == len(selection) and set(selection) <= private.keys())
    require(len(contexts) == len(set(contexts)) and len(selection) <= limits["total"])
    rooms, pins, seen, links = [], {}, set(), set()
    for area in view["areas"]:
        controls = []
        for token in selection:
            key, pin, row = private[token]
            if pin["area"] != area["id"]:
                continue
            require(row["enabled"] and key not in seen)
            seen.add(key)
            pins[key] = pin
            controls.append(dict(id=key, label=row["name"], kind=row["domain"], actions=row["actions"]))
        context = area["group"] in contexts
        if context:
            require(not controls and area["beacon"])
            links.add(area["group"])
        if controls or context:
            require(not area["blocked"] and len(controls) <= limits["per_room"])
            require(area["group"] not in seen)
            seen.add(area["group"])
            rooms.append(dict(id=area["group"], label=area["name"], beacon=area["beacon"], controls=controls))
    require(len(rooms) <= limits["rooms"] and len(links) == len(contexts) and len(pins) == len(selection))
    beacons = [encode(room["beacon"]) for room in rooms if room["beacon"]]
    require(len(set(beacons)) == len(beacons))
    profile = dict(schema=3, device=product, revision=revision, rooms=rooms)
    binary = any(pin["entity"].split(".")[0] != "climate" for pin in pins.values())
    name = "lighting" if binary else "standard"
    raw, layout = encode(profile), packages[name]
    require(len(raw) <= limits["profile"] and len(layout) <= limits["layout"]
            and len(raw)+len(layout) <= limits["bundle"])
    bundle = raw + layout
    mapping = dict(hardware=hardware, profile=profile, pins=pins, sha256=digest(bundle), display=name,
                   attempt=record["attempt"])
    return mapping, bundle, len(raw)


def saved_layout(mapping):
    """Resolve an existing bundle only by its exact profile and reviewed bytes."""
    raw = encode(mapping["profile"])
    for legacy in (False, True):
        layout = publication.package(mapping["display"], legacy=legacy)
        if digest(raw + layout) == mapping["sha256"]:
            return layout
    raise ValueError("Unknown control bundle")


def validate_mapping(product, record, mapping):
    """Fail closed on a wrong binding, damaged package or widened control identity."""
    profile = mapping["profile"]
    limits = PROFILES[mapping["hardware"]]
    pins = mapping["pins"]
    require(mapping["attempt"] == record["attempt"] and record["phase"] == "adopted"
            and profile["device"] == product and profile["schema"] == 3
            and type(profile["revision"]) is int and 0 < profile["revision"] <= MAX_REV
            and len(profile["rooms"]) <= limits["rooms"] and mapping["display"] in ("standard", "lighting"))
    raw = encode(profile)
    layout = saved_layout(mapping)
    require(len(raw) <= limits["profile"] and len(layout) <= limits["layout"]
            and len(raw) + len(layout) <= limits["bundle"])
    keys = set()
    for room in profile["rooms"]:
        require(len(room["controls"]) <= limits["per_room"] and (room["controls"] or room["beacon"]))
        for row in room["controls"]:
            key = row["id"]
            pin = pins[key]
            require(key not in keys and row["kind"] in ("light","switch","climate")
                    and re.fullmatch(row["kind"] + r"\.(?!all$)[a-z0-9_]+", pin["entity"])
                    and key == stable_id(product, record, pin["area"], pin["registry"],
                                         pin["identity"], pin["entity"])
                    and room["id"] == stable_id(product, record, "room", pin["area"]))
            mask = row["actions"]
            require(type(mask) is int and mask in (3,7,11,15,51,55,59,63))
            if row["kind"] != "climate":
                require((mask == 3 or (mask == 7 and row["kind"] == "light")) and mapping["display"] == "lighting")
            require(bool(mask & 48) == ("timer" in pin))
            keys.add(key)
    require(keys == pins.keys() and len(keys) <= limits["total"])
