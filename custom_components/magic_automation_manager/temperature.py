"""Map a single deliberate step to an absolute HA setpoint in Celsius."""
from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.const import UnitOfTemperature


def tenths(number):
    """Reject unknown values and precision that cannot be represented."""
    if type(number) not in (int, float) or not 0 < number <= 100:
        return 0
    scaled = round(number * 10)
    return scaled if abs(scaled - number * 10) < 1e-6 else 0


def bounds(attrs, mode, temp, unit):
    """Expose controls only when the current value is on the advertised grid."""
    features = attrs.get("supported_features")
    if (unit != UnitOfTemperature.CELSIUS or mode != 2
            or not isinstance(features, int) or isinstance(features, bool) or not features & ClimateEntityFeature.TARGET_TEMPERATURE):
        return (0, 0, 0)
    low, high, step = (tenths(attrs.get(k)) for k in ("min_temp", "max_temp", "target_temp_step"))
    if not (low and step and low <= temp <= high and high > low
            and (temp - low) % step == 0 and (high - low) % step == 0):
        return (0, 0, 0)
    return low, high, step


def valid_step(temp, target, low, high, step):
    return (type(target) is int and 0 < low <= target <= high and step > 0
            and abs(target - temp) == step and (target - low) % step == 0)


FANS = ("low", "mid", "high", "auto")


def choices(attrs, mode, enabled):
    """Allow cooling and off only. Never infer fan support from a speed label."""
    if not enabled:
        return 0
    modes = attrs.get("hvac_modes") or []
    mask = int("cool" in modes) | (int("off" in modes) << 1)
    features = attrs.get("supported_features")
    fans = attrs.get("fan_modes")
    if (mode == 2 and isinstance(features, int) and not isinstance(features, bool)
            and features & ClimateEntityFeature.FAN_MODE and isinstance(fans, (list, tuple))):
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
    if operation == "temperature" and mode == 2 and valid_step(
        state["temp"], target, state.get("lo", 0), state.get("hi", 0), state.get("step", 0)
    ):
        return "set_temperature", {"entity_id": entity_id, "temperature": target / 10}
    return None
