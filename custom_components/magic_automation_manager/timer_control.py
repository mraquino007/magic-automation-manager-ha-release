"""HA-only timer operations for explicitly assigned controls."""
from dataclasses import dataclass
from datetime import datetime, timezone
from math import ceil
import re

from homeassistant.helpers import entity_registry as er


@dataclass(frozen=True)
class Reading:
    entity_id: str
    registry_id: str
    state: str
    changed: datetime
    remaining: int
    transition: str

    def matches(self, other):
        return other is not None and (
            self.entity_id, self.registry_id, self.state, self.changed
        ) == (other.entity_id, other.registry_id, other.state, other.changed)


def read(hass, entity_id, registry_id):
    """Require the same registered helper even when an entity name is reused."""
    if not isinstance(entity_id, str) or not re.fullmatch(r"timer\.[a-z0-9_]+", entity_id):
        return None
    entry = er.async_get(hass).async_get(entity_id)
    if (not entry or entry.disabled_by or entry.platform != "timer"
            or not registry_id or entry.id != registry_id):
        return None
    current = hass.states.get(entity_id)
    if not current or current.state not in ("active", "idle", "paused"):
        return None
    attrs = current.attributes
    remaining = 0
    if current.state == "active":
        try:
            end = datetime.fromisoformat(attrs["finishes_at"])
            remaining = ceil((end - datetime.now(timezone.utc)).total_seconds())
        except (KeyError, ValueError, TypeError, OverflowError):
            return None
    elif current.state == "paused":
        value = attrs.get("remaining")
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,2}:[0-5][0-9]:[0-5][0-9]", value):
            return None
        hours, minutes, seconds = map(int, value.split(":"))
        remaining = 3600 * hours + 60 * minutes + seconds
    if current.state != "idle" and not 0 < remaining <= 43200:
        return None
    transition = attrs.get("last_transition")
    return Reading(entity_id, registry_id, current.state, current.last_updated, remaining,
                   transition if transition in ("finished", "cancelled") else "")


def duration_allowed(minutes):
    return type(minutes) is int and 30 <= minutes <= 720 and minutes % 30 == 0


async def dispatch(hass, offered, minutes):
    """None means explicit cancellation. Never use a zero duration to cancel."""
    if not offered or not offered.matches(read(hass, offered.entity_id, offered.registry_id)):
        return False
    data = {"entity_id": offered.entity_id}
    if minutes is None and offered.state in ("active", "paused"):
        service = "cancel"
    elif offered.state == "idle" and duration_allowed(minutes):
        service = "start"
        data["duration"] = minutes * 60
    else:
        return False
    await hass.services.async_call("timer", service, data, blocking=True)
    result = read(hass, offered.entity_id, offered.registry_id)
    return bool(result and result.state == ("idle" if minutes is None else "active"))


def status(value):
    if value.state == "idle":
        return {"finished": 4, "cancelled": 5}.get(value.transition, 1)
    return {"active": 2, "paused": 3}[value.state]
