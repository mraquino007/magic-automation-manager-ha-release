"""Read-only inventory and entry-scoped WebSocket subscriptions."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import logging
from typing import Any
from uuid import UUID

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.components.websocket_api import decorators
from homeassistant.const import ATTR_FRIENDLY_NAME, EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import floor_registry as fr

from .const import DOMAIN
from .context_store import async_apply, async_set_default_uuid
from .log import log, new_id

_LOGGER = logging.getLogger(__name__)
_COMPONENT = "mam.websocket"
_INVENTORY_COMPONENT = "mam.inventory"
_CLIMATE = "climate"
_CLIMATE_PREFIX = "climate."
_REQUEST_FIELDS = frozenset(("id", "type", "transaction_id"))
_SAFE_EXCEPTIONS = frozenset(
    (
        AttributeError,
        ConnectionError,
        KeyError,
        LookupError,
        OSError,
        RuntimeError,
        TimeoutError,
        TypeError,
        ValueError,
    )
)


@dataclass(slots=True, eq=False)
class _Subscription:
    """Hold one connection's entry-owned subscription resources."""

    connection: websocket_api.ActiveConnection
    request_id: int
    unsubscribe: Callable[[], None]


def _failure(message: str, error: Exception) -> str:
    """Include only recognized exception classes in diagnostic messages."""
    error_type = type(error)
    category = error_type.__name__ if error_type in _SAFE_EXCEPTIONS else "Exception"
    return f"{message} ({category})"


def _text(value: Any) -> str | None:
    """Accept nonempty strings without changing registry identifiers or labels."""
    return value if isinstance(value, str) and value.strip() else None


def _is_climate(entity_id: Any) -> bool:
    """Match the climate domain without accepting an empty object ID."""
    return (
        isinstance(entity_id, str)
        and entity_id.startswith(_CLIMATE_PREFIX)
        and len(entity_id) > len(_CLIMATE_PREFIX)
    )


def _friendly_name(state: Any) -> str | None:
    """Read optional display metadata without exposing equipment state."""
    attributes = getattr(state, "attributes", None)
    if isinstance(attributes, Mapping):
        return _text(attributes.get(ATTR_FRIENDLY_NAME))
    return None


def _row_key(row: dict[str, str]) -> tuple[str, str]:
    """Sort climate labels deterministically across snapshots."""
    return row["name"].casefold(), row["entity_id"]


@callback
def build_inventory(hass: HomeAssistant) -> dict[str, list[dict[str, Any]]]:
    """Project a fresh inventory from in-memory registries and live states."""
    area_registry = ar.async_get(hass)
    floor_registry = fr.async_get(hass)
    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)

    floors: dict[str, str] = {}
    for floor in floor_registry.async_list_floors():
        if (floor_id := _text(floor.floor_id)) is not None:
            floors[floor_id] = _text(getattr(floor, "name", None)) or floor_id

    areas: dict[str, dict[str, Any]] = {}
    for area in area_registry.async_list_areas():
        if (area_id := _text(area.id)) is None:
            continue
        floor_id = _text(getattr(area, "floor_id", None))
        if floor_id not in floors:
            floor_id = None
        areas[area_id] = {
            "id": area_id,
            "name": _text(getattr(area, "name", None)) or area_id,
            "floor_id": floor_id,
            "floor_name": floors.get(floor_id) if floor_id is not None else None,
            "climate": [],
        }

    entries = {
        entry.entity_id: entry
        for entry in entity_registry.entities.values()
        if _is_climate(entry.entity_id)
    }
    states = {
        state.entity_id: state
        for state in hass.states.async_all(_CLIMATE)
        if _is_climate(state.entity_id)
    }
    unassigned: list[dict[str, str]] = []
    device_areas: dict[str, str | None] = {}

    for entity_id in entries.keys() | states.keys():
        entry = entries.get(entity_id)
        if entry is not None and entry.disabled_by is not None:
            continue

        area_id = None
        if entry is not None:
            explicit_area = getattr(entry, "area_id", None)
            if explicit_area is not None:
                # An unresolved explicit assignment must not fall back to a device.
                area_id = _text(explicit_area)
            elif (device_id := _text(getattr(entry, "device_id", None))) is not None:
                if device_id not in device_areas:
                    device = device_registry.async_get(device_id)
                    device_areas[device_id] = _text(getattr(device, "area_id", None))
                area_id = device_areas[device_id]

        name = (
            _text(getattr(entry, "name", None))
            or _friendly_name(states.get(entity_id))
            or _text(getattr(entry, "original_name", None))
            or entity_id
        )
        row = {"entity_id": entity_id, "domain": _CLIMATE, "name": name}
        if area_id is not None and area_id in areas:
            areas[area_id]["climate"].append(row)
        else:
            unassigned.append(row)

    for area in areas.values():
        area["climate"].sort(key=_row_key)
    unassigned.sort(key=_row_key)
    return {
        "areas": sorted(
            areas.values(), key=lambda area: (area["name"].casefold(), area["id"])
        ),
        "unassigned": unassigned,
    }


def _valid_transaction_id(value: Any) -> bool:
    """Require the canonical lowercase representation of a version 4 UUID."""
    if not isinstance(value, str) or len(value) != 36:
        return False
    try:
        parsed = UUID(value)
    except ValueError:
        return False
    return parsed.version == 4 and str(parsed) == value


@callback
def _send_error(
    connection: websocket_api.ActiveConnection,
    request_id: int,
    transaction_id: str,
    code: str,
    message: str,
) -> None:
    """Return a safe support ID through HA's native error envelope."""
    try:
        connection.send_error(request_id, code, f"{message} ({transaction_id})")
    except Exception as error:
        log(
            _LOGGER,
            logging.WARNING,
            transaction_id,
            _COMPONENT,
            _failure("Error delivery failed", error),
        )


@callback
def _validate_request(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> str | None:
    """Validate correlation and entry readiness before accessing resources."""
    transaction_id = msg.get("transaction_id")
    if not _valid_transaction_id(transaction_id):
        transaction_id = new_id()
        log(
            _LOGGER,
            logging.WARNING,
            transaction_id,
            _COMPONENT,
            "Invalid transaction ID",
        )
        _send_error(
            connection,
            msg["id"],
            transaction_id,
            "invalid_transaction_id",
            "Invalid transaction ID",
        )
        return None

    if msg.keys() != _REQUEST_FIELDS:
        log(_LOGGER, logging.WARNING, transaction_id, _COMPONENT, "Invalid request")
        _send_error(
            connection, msg["id"], transaction_id, "invalid_request", "Invalid request"
        )
        return None

    state = hass.data.get(DOMAIN)
    if state is None or not state.get("ready", False):
        log(
            _LOGGER,
            logging.WARNING,
            transaction_id,
            _COMPONENT,
            "Request rejected while entry is inactive",
        )
        _send_error(
            connection,
            msg["id"],
            transaction_id,
            "not_loaded",
            "Integration unavailable",
        )
        return None
    return transaction_id


@callback
def _is_admin(connection: websocket_api.ActiveConnection) -> bool:
    """Fail closed if the connection no longer has administrator access."""
    user = getattr(connection, "user", None)
    return bool(getattr(user, "is_admin", False)) and bool(
        getattr(user, "is_active", True)
    )


@callback
def _release_listeners(state: dict[str, Any], transaction_id: str) -> bool:
    """Cancel pending work and retain failed cleanup handles for another attempt."""
    success = True
    pending = state["pending"]
    if pending is not None:
        try:
            pending.cancel()
        except Exception as error:
            success = False
            log(
                _LOGGER,
                logging.ERROR,
                transaction_id,
                _COMPONENT,
                _failure("Pending notification cancellation failed", error),
            )
        else:
            if state["pending"] is pending:
                state["pending"] = None

    listeners = state["listeners"]
    for remove_listener in reversed(tuple(listeners)):
        try:
            remove_listener()
        except Exception as error:
            success = False
            log(
                _LOGGER,
                logging.ERROR,
                transaction_id,
                _COMPONENT,
                _failure("Listener release failed", error),
            )
        else:
            listeners.remove(remove_listener)
    return success


@callback
def _remove_subscription(
    state: dict[str, Any],
    key: tuple[int, int],
    subscription: _Subscription,
    transaction_id: str,
    *,
    remove_handle: bool,
) -> bool:
    """Release an owned subscription without disturbing a replacement handle."""
    subscribers = state["subscribers"]
    if subscribers.get(key) is not subscription:
        return True

    if remove_handle:
        handles = subscription.connection.subscriptions
        if handles.get(subscription.request_id) is subscription.unsubscribe:
            handles.pop(subscription.request_id)

    del subscribers[key]
    if not subscribers:
        return _release_listeners(state, transaction_id)
    return True


@callback
def _notify(
    subscription: _Subscription, event_type: str, transaction_id: str
) -> bool:
    """Deliver an invalidation or terminal event without inventory data."""
    try:
        subscription.connection.send_message(
            websocket_api.event_message(
                subscription.request_id,
                {"type": event_type, "transaction_id": transaction_id},
            )
        )
    except Exception as error:
        log(
            _LOGGER,
            logging.WARNING,
            transaction_id,
            _COMPONENT,
            _failure("Subscription notification failed", error),
        )
        return False
    return True


@callback
def _dispatch_changes(state: dict[str, Any], transaction_id: str) -> None:
    """Deliver one coalesced change to each remaining authorized subscriber."""
    subscribers = state["subscribers"]
    for key, subscription in tuple(subscribers.items()):
        if not state["ready"]:
            break
        if subscribers.get(key) is not subscription:
            continue
        if not _is_admin(subscription.connection):
            log(
                _LOGGER,
                logging.WARNING,
                transaction_id,
                _COMPONENT,
                "Subscription authorization revoked",
            )
            _notify(subscription, "denied", transaction_id)
        elif _notify(subscription, "changed", transaction_id):
            continue
        _remove_subscription(
            state, key, subscription, transaction_id, remove_handle=True
        )


@callback
def _schedule_change(hass: HomeAssistant, state: dict[str, Any]) -> None:
    """Coalesce a burst of relevant events into one next-loop notification."""
    if not state["ready"] or not state["subscribers"] or state["pending"] is not None:
        return
    transaction_id = new_id()

    @callback
    def deliver() -> None:
        if state["pending"] is not handle:
            return
        state["pending"] = None
        if state["ready"] and hass.data.get(DOMAIN) is state:
            _dispatch_changes(state, transaction_id)

    try:
        handle = hass.loop.call_soon(deliver)
    except Exception as error:
        log(
            _LOGGER,
            logging.ERROR,
            transaction_id,
            _COMPONENT,
            _failure("Change scheduling failed", error),
        )
        return
    state["pending"] = handle


@callback
def _install_listeners(hass: HomeAssistant, state: dict[str, Any]) -> None:
    """Acquire one shared set of registry and climate state listeners."""
    listeners = state["listeners"]

    @callback
    def registry_changed(event: Event) -> None:
        _schedule_change(hass, state)

    @callback
    def entity_changed(event: Event) -> None:
        data = event.data
        changes = data.get("changes")
        if (
            _is_climate(data.get("entity_id"))
            or _is_climate(data.get("old_entity_id"))
            or _is_climate(data.get("new_entity_id"))
            or (isinstance(changes, Mapping) and _is_climate(changes.get("entity_id")))
        ):
            _schedule_change(hass, state)

    @callback
    def state_changed(event: Event) -> None:
        data = event.data
        old_state = data.get("old_state")
        new_state = data.get("new_state")
        old_id = getattr(old_state, "entity_id", None)
        new_entity_id = getattr(new_state, "entity_id", None)
        if not (
            _is_climate(data.get("entity_id"))
            or _is_climate(old_id)
            or _is_climate(new_entity_id)
        ):
            return
        if (
            old_state is None
            or new_state is None
            or old_id != new_entity_id
            or _friendly_name(old_state) != _friendly_name(new_state)
        ):
            _schedule_change(hass, state)

    for event_type, listener in (
        (ar.EVENT_AREA_REGISTRY_UPDATED, registry_changed),
        (fr.EVENT_FLOOR_REGISTRY_UPDATED, registry_changed),
        (dr.EVENT_DEVICE_REGISTRY_UPDATED, registry_changed),
        (er.EVENT_ENTITY_REGISTRY_UPDATED, entity_changed),
        (EVENT_STATE_CHANGED, state_changed),
    ):
        listeners.append(hass.bus.async_listen(event_type, listener))


@decorators.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/inventory",
        vol.Required("transaction_id"): object,
    }
)
@decorators.require_admin
@callback
def _inventory(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return one administrator-authorized inventory snapshot."""
    transaction_id = _validate_request(hass, connection, msg)
    if transaction_id is None:
        return
    if not _is_admin(connection):
        log(_LOGGER, logging.WARNING, transaction_id, _COMPONENT, "Inventory access denied")
        _send_error(connection, msg["id"], transaction_id, "unauthorized", "Access denied")
        return

    try:
        inventory = build_inventory(hass)
    except Exception as error:
        log(
            _LOGGER,
            logging.ERROR,
            transaction_id,
            _INVENTORY_COMPONENT,
            _failure("Inventory read failed", error),
        )
        _send_error(
            connection,
            msg["id"],
            transaction_id,
            "inventory_unavailable",
            "Inventory unavailable",
        )
        return

    if not _is_admin(connection):
        log(_LOGGER, logging.WARNING, transaction_id, _COMPONENT, "Inventory access revoked")
        _send_error(connection, msg["id"], transaction_id, "unauthorized", "Access denied")
        return
    if not hass.data.get(DOMAIN, {}).get("ready", False):
        _send_error(
            connection, msg["id"], transaction_id, "not_loaded", "Integration unavailable"
        )
        return

    try:
        connection.send_result(msg["id"], {"transaction_id": transaction_id, **inventory})
    except Exception as error:
        log(
            _LOGGER,
            logging.WARNING,
            transaction_id,
            _COMPONENT,
            _failure("Inventory delivery failed", error),
        )
        _send_error(
            connection,
            msg["id"],
            transaction_id,
            "inventory_unavailable",
            "Inventory unavailable",
        )
        return

    if _LOGGER.isEnabledFor(logging.DEBUG):
        area_count = len(inventory["areas"])
        climate_count = len(inventory["unassigned"]) + sum(
            len(area["climate"]) for area in inventory["areas"]
        )
        log(
            _LOGGER,
            logging.DEBUG,
            transaction_id,
            _INVENTORY_COMPONENT,
            f"Inventory delivered ({area_count} areas, {climate_count} climate entities)",
        )


@decorators.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/subscribe",
        vol.Required("transaction_id"): object,
    }
)
@decorators.require_admin
@callback
def _subscribe(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Install subscription cleanup before acknowledging registration."""
    transaction_id = _validate_request(hass, connection, msg)
    if transaction_id is None:
        return
    if not _is_admin(connection):
        log(_LOGGER, logging.WARNING, transaction_id, _COMPONENT, "Subscription denied")
        _send_error(connection, msg["id"], transaction_id, "unauthorized", "Access denied")
        return

    state = hass.data[DOMAIN]
    subscribers = state["subscribers"]
    request_id = msg["id"]
    key = (id(connection), request_id)
    if key in subscribers or request_id in connection.subscriptions:
        log(
            _LOGGER,
            logging.WARNING,
            transaction_id,
            _COMPONENT,
            "Subscription ID already in use",
        )
        _send_error(
            connection,
            request_id,
            transaction_id,
            "subscription_failed",
            "Subscription unavailable",
        )
        return

    @callback
    def unsubscribe() -> None:
        # HA owns removal from its subscription table during unsubscribe and close.
        _remove_subscription(
            state, key, subscription, transaction_id, remove_handle=False
        )

    subscription = _Subscription(connection, request_id, unsubscribe)
    try:
        if not subscribers:
            if (state["listeners"] or state["pending"] is not None) and not _release_listeners(
                state, transaction_id
            ):
                raise RuntimeError("Previous listener cleanup incomplete")
            _install_listeners(hass, state)

        subscribers[key] = subscription
        connection.subscriptions[request_id] = unsubscribe
        if not state["ready"] or not _is_admin(connection):
            _remove_subscription(
                state, key, subscription, transaction_id, remove_handle=True
            )
            if not state["ready"]:
                _send_error(
                    connection,
                    request_id,
                    transaction_id,
                    "not_loaded",
                    "Integration unavailable",
                )
            else:
                _send_error(
                    connection, request_id, transaction_id, "unauthorized", "Access denied"
                )
            return
        connection.send_result(request_id, {"transaction_id": transaction_id})
    except Exception as error:
        if subscribers.get(key) is subscription:
            _remove_subscription(
                state, key, subscription, transaction_id, remove_handle=True
            )
        elif not subscribers:
            _release_listeners(state, transaction_id)
        log(
            _LOGGER,
            logging.ERROR,
            transaction_id,
            _COMPONENT,
            _failure("Subscription registration failed", error),
        )
        _send_error(
            connection,
            request_id,
            transaction_id,
            "subscription_failed",
            "Subscription unavailable",
        )
        return

    log(_LOGGER, logging.DEBUG, transaction_id, _COMPONENT, "Subscription registered")


_CONTEXT_ERRORS = {
    "unauthorized", "unavailable", "stale_revision", "invalid_request",
    "invalid_uuid", "area_not_found", "invalid_beacon", "already_assigned",
    "area_occupied", "not_assigned", "beacon_in_use", "save_failed",
}


async def _context_request(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any], op: str
) -> None:
    """Handle the context envelope separately from the inventory protocol."""
    request_id = msg["id"]
    transaction = msg.get("transaction_id")
    valid = _valid_transaction_id(transaction)
    if not valid:
        transaction = new_id()

    def fail(code: str) -> None:
        _send_error(connection, request_id, transaction, code, "Context request failed")

    def authorized() -> bool:
        return _is_admin(connection)

    if not authorized():
        fail("unauthorized")
        return
    if not valid:
        fail("invalid_transaction_id")
        return
    fields = set(_REQUEST_FIELDS)
    if op != "list":
        fields.update(("expected_revision", "installation_uuid" if op == "set_default_uuid" else "area_id"))
    if op in ("add", "replace"):
        fields.add("beacon")
    if set(msg) != fields:
        fail("invalid_request")
        return
    state = hass.data.get(DOMAIN, {})
    ctx = state.get("context")
    if ctx is None or not state.get("ready"):
        fail("unavailable")
        return
    try:
        if op == "list":
            result = await ctx.snapshot(authorized)
        elif op == "set_default_uuid":
            result = {"revision": await async_set_default_uuid(ctx, msg, authorized)}
        else:
            result = {"revision": await async_apply(ctx, op, msg, authorized)}
    except ValueError as exc:
        code = str(exc)
        fail(code if code in _CONTEXT_ERRORS else "unavailable")
        return
    except Exception as exc:
        log(_LOGGER, logging.ERROR, transaction, _COMPONENT, _failure("Context request failed", exc))
        fail("unavailable")
        return
    if not authorized():
        fail("unauthorized")
    elif ctx.closed or not state.get("ready"):
        fail("unavailable")
    else:
        connection.send_result(request_id, result)


@decorators.websocket_command({vol.Required("type"): f"{DOMAIN}/context/list", vol.Optional("transaction_id"): object, str: object})
@decorators.require_admin
@decorators.async_response
async def _context_list(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    await _context_request(hass, connection, msg, "list")


@decorators.websocket_command({vol.Required("type"): f"{DOMAIN}/context/add", vol.Optional("transaction_id"): object, str: object})
@decorators.require_admin
@decorators.async_response
async def _context_add(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    await _context_request(hass, connection, msg, "add")


@decorators.websocket_command({vol.Required("type"): f"{DOMAIN}/context/replace", vol.Optional("transaction_id"): object, str: object})
@decorators.require_admin
@decorators.async_response
async def _context_replace(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    await _context_request(hass, connection, msg, "replace")


@decorators.websocket_command({vol.Required("type"): f"{DOMAIN}/context/remove", vol.Optional("transaction_id"): object, str: object})
@decorators.require_admin
@decorators.async_response
async def _context_remove(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    await _context_request(hass, connection, msg, "remove")


@decorators.websocket_command({vol.Required("type"): f"{DOMAIN}/context/set_default_uuid", vol.Optional("transaction_id"): object, str: object})
@decorators.require_admin
@decorators.async_response
async def _context_set_default_uuid(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    await _context_request(hass, connection, msg, "set_default_uuid")


@callback
def register_commands(hass: HomeAssistant) -> None:
    """Register process-scoped commands during domain initialization."""
    websocket_api.async_register_command(hass, _inventory)
    websocket_api.async_register_command(hass, _subscribe)
    websocket_api.async_register_command(hass, _context_list)
    websocket_api.async_register_command(hass, _context_add)
    websocket_api.async_register_command(hass, _context_replace)
    websocket_api.async_register_command(hass, _context_remove)
    websocket_api.async_register_command(hass, _context_set_default_uuid)


@callback
def shutdown(hass: HomeAssistant, transaction_id: str | None = None) -> None:
    """Invalidate subscribers and release entry resources while keeping commands."""
    state = hass.data.get(DOMAIN)
    if state is None:
        return
    state["ready"] = False
    subscribers = state["subscribers"]
    if not subscribers and not state["listeners"] and state["pending"] is None:
        return

    transaction_id = transaction_id or new_id()
    success = True
    for key, subscription in tuple(subscribers.items()):
        if subscribers.get(key) is not subscription:
            continue
        event_type = "unloaded" if _is_admin(subscription.connection) else "denied"
        _notify(subscription, event_type, transaction_id)
        try:
            if not _remove_subscription(
                state, key, subscription, transaction_id, remove_handle=True
            ):
                success = False
        except Exception as error:
            success = False
            log(
                _LOGGER,
                logging.ERROR,
                transaction_id,
                _COMPONENT,
                _failure("Subscription release failed", error),
            )

    if state["listeners"] or state["pending"] is not None:
        if not _release_listeners(state, transaction_id):
            success = False
    if not success or subscribers:
        raise RuntimeError("WebSocket cleanup incomplete")
    log(_LOGGER, logging.DEBUG, transaction_id, _COMPONENT, "Subscriptions released")
