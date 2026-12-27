"""Map a single deliberate step to an absolute HA setpoint in the configured HA unit."""
from math import inf, nextafter

from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.helpers.temperature import display_temp
from homeassistant.util.unit_conversion import TemperatureConverter


def tenths(number):
    """Reject unknown values and precision that cannot be represented."""
    if type(number) not in (int, float) or not 0 < number <= 100:
        return 0
    scaled = round(number * 10)
    return scaled if abs(scaled - number * 10) < 1e-6 else 0


def supported_modes(attrs):
    modes = attrs.get("hvac_modes")
    if not isinstance(modes, (list, tuple)) or not all(isinstance(m, str) for m in modes):
        return ()
    return modes


def supports(attrs, feature):
    flags = attrs.get("supported_features")
    return (isinstance(flags, int) and not isinstance(flags, bool)
            and flags >= 0 and bool(flags & feature))


def bounds(attrs, mode, temp, unit):
    """Expose controls only when the current value is on the advertised grid."""
    if ((unit != "°C" and not (unit == "°F" and attrs.get("temperature_unit") == unit)) or mode != 2
            or attrs.get("temperature_unit", unit) != unit
            or not supports(attrs, ClimateEntityFeature.TARGET_TEMPERATURE)):
        return (0, 0, 0)
    low, high, step = (tenths(attrs.get(k)) for k in ("min_temp", "max_temp", "target_temp_step"))
    if not (low and step and low <= temp <= high and high > low
            and (temp - low) % step == 0 and (high - low) % step == 0):
        return (0, 0, 0)
    return low, high, step



def adjacent(row, attrs, unit, entity):
    """Resolve exact HA service values separately from rounded display values."""
    valid = unit in ("°C", "°F") and attrs.get("temperature_unit", unit) == unit
    row.update(u=(1 if unit == "°C" else 2) if valid else 0, dn=0, up=0,
               lo=0, hi=0, step=0)
    if not valid:
        row["temp"] = 0
        return
    if (entity is None or row["mode"] != 2 or not row["grant"]
            or not supports(attrs, ClimateEntityFeature.TARGET_TEMPERATURE)):
        return
    native = getattr(entity, "native_temperature_unit", None)
    precision = getattr(entity, "precision", None)
    if native not in ("°C", "°F") or type(precision) not in (int, float) or precision not in (.1, .5, 1):
        return
    low, high, step, value = (tenths(getattr(entity, key, None)) for key in (
        "min_temp", "max_temp", "target_temperature_step", "native_target_temperature"))
    if (not low or not step or low >= high or not low <= value <= high
            or (high-low) % step or (value-low) % step
            or step != tenths(attrs.get("target_temp_step"))):
        return

    def display(n):
        return tenths(display_temp(entity.hass, n / 10, native, precision))

    if (entity.hass.config.units.temperature_unit != unit
            or display(low) != tenths(attrs.get("min_temp"))
            or display(high) != tenths(attrs.get("max_temp"))
            or display(value) != row["temp"] or not row["temp"]
            or row["temp"] != tenths(attrs.get("temperature"))):
        return
    # A grid finer than the display can collapse two different choices.
    delta = (step / 10) * (1 if native == unit else 1.8 if unit == "°F" else 5 / 9)
    if delta + 1e-8 < precision:
        return
    service = {}
    for key, direction in (("dn", -1), ("up", 1)):
        n = value + direction * step
        if low <= n <= high:
            shown = display(n)
            if shown and (shown - row["temp"]) * direction > 0:
                row[key] = shown
                exact = TemperatureConverter.convert(n / 10, native, unit)
                # Avoid a one-ULP excursion beyond HA's native endpoint (e.g. 60.8 °F).
                back = TemperatureConverter.convert(exact, unit, native)
                if n == low and back < low/10:
                    exact = nextafter(exact, inf)
                elif n == high and back > high/10:
                    exact = nextafter(exact, -inf)
                service[shown] = exact
    # Private snapshot metadata participates in both pre-dispatch comparisons.
    row["_grid"] = (native, low, high, step, value, precision)
    row["_service"] = service


def valid_step(temp, target, low, high, step):
    return (type(target) is int and 0 < low <= target <= high and step > 0
            and abs(target - temp) == step and (target - low) % step == 0)


FANS = ("low", "mid", "high", "auto")


def choices(attrs, mode, enabled):
    """Allow cooling and off only. Never infer fan support from a speed label."""
    if not enabled:
        return 0
    modes = supported_modes(attrs)
    mask = int("cool" in modes) | (int("off" in modes) << 1)
    fans = attrs.get("fan_modes")
    if (mode == 2 and supports(attrs, ClimateEntityFeature.FAN_MODE)
            and isinstance(fans, (list, tuple)) and all(isinstance(f, str) for f in fans)):
        for i, fan in enumerate(FANS):
            if fan in fans:
                mask |= 4 << i
                if attrs.get("fan_mode") == fan:
                    mask |= (i + 1) << 6
    return mask


def climate_call(entity_id, operation, state, target=None):
    """Produce an explicit service call for a verified, authorized state."""
    if not state.get("grant"):
        return None
    mode = state["mode"]
    mask = state.get("c", 0)
    if operation == "mode:cool" and mode > 2 and mask & 1:
        return "set_hvac_mode", {"entity_id": entity_id, "hvac_mode": "cool"}
    if operation.startswith("fan:") and mode == 2:
        fan = operation[4:]
        if fan in FANS:
            i = FANS.index(fan)
            if mask & (4 << i) and (mask >> 6) != i + 1:
                return "set_fan_mode", {"entity_id": entity_id, "fan_mode": fan}
        return None
    if operation == "power_on" and mode == 1 and target is None:
        return "set_hvac_mode", {"entity_id": entity_id, "hvac_mode": "cool"}
    if operation == "power_off" and mode > 1 and target is None:
        return "set_hvac_mode", {"entity_id": entity_id, "hvac_mode": "off"}
    if operation == "temperature" and "u" in state:
        if (mode != 2 or type(target) is not int or not target or not state["u"]
                or target not in (state["dn"], state["up"]) or target not in state.get("_service", {})):
            return None
        return "set_temperature", {"entity_id": entity_id, "temperature": state["_service"][target]}
    if operation == "temperature" and mode == 2 and valid_step(
        state["temp"], target, state.get("lo", 0), state.get("hi", 0), state.get("step", 0)
    ):
        return "set_temperature", {"entity_id": entity_id, "temperature": target / 10}
    return None
