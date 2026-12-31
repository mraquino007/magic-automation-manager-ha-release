"""Read-only inventory and entry-scoped WebSocket subscriptions."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import logging
from secrets import token_bytes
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

from . import control_delivery, firmware, lighting, lighting_access, unified
from .configuration import catalog, configure, digest, document
from .adoption import Adoption, ambiguous, opaque
from .audit import Operation
from .const import DOMAIN
from .context_store import async_apply, async_set_default_uuid
from .discovery_state import Row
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


_DISCOVERY_KEY = object()


@dataclass(slots=True, eq=False)
class _DiscoverySession:
    """Random connection key. No device identifiers are stored."""

    secret: bytes
    token_id: str | None


def _discovery_session(
    connection: websocket_api.ActiveConnection, state: dict[str, Any]
) -> _DiscoverySession:
    """Attach one cleanup callback per connection, regardless of polling rate."""
    sessions = state.setdefault("discovery_sessions", {})
    if connection not in sessions:
        sessions[connection] = _DiscoverySession(token_bytes(32), connection.refresh_token_id)

        def release() -> None:
            sessions.pop(connection, None)

        connection.subscriptions[_DISCOVERY_KEY] = release
    return sessions[connection]


def _live(
    hass: HomeAssistant,
    state: dict[str, Any],
    connection: websocket_api.ActiveConnection,
    session: _DiscoverySession,
) -> bool:
    """Reject results that crossed an unload, disconnect or token change."""
    return (
        hass.data.get(DOMAIN) is state
        and state.get("ready", False)
        and state.get("discovery_sessions", {}).get(connection) is session
        and session.token_id == connection.refresh_token_id
    )


def _deny_discovery(
    connection: websocket_api.ActiveConnection, request_id: int, transaction_id: str
) -> None:
    if release := connection.subscriptions.pop(_DISCOVERY_KEY, None):
        release()
    _send_error(connection, request_id, transaction_id, "unauthorized", "Access denied")


async def _discovery_admin(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection
) -> bool:
    """Require the same active administrator and a current HA session."""
    try:
        user = connection.user
        token_id = connection.refresh_token_id
        if not user or not user.is_active or not user.is_admin or not token_id:
            return False
        current = await hass.auth.async_get_user(user.id)
        return (
            current is not None
            and current.id == user.id
            and current.is_active
            and current.is_admin
            and token_id in current.refresh_tokens
            and connection.refresh_token_id == token_id
            and connection.user is user
            and user.is_active
            and user.is_admin
        )
    except Exception:
        return False


def _public_row(row: Row, secret: bytes) -> dict[str, str]:
    item = row.announcement
    return {
        "id": opaque(secret, item),
        "display_name": item.name,
        "model": item.model,
        "firmware": item.firmware,
        "status": "managed" if item.owned and row.status == "available" else row.status,
    }


def _discovery_snapshot(runtime: Any, secret: bytes, transaction_id: str,
                        adoption: Adoption | None = None, labels=None) -> dict[str, Any]:
    """Never expose storage, credentials, product IDs or network routes."""
    degraded = runtime is None
    rows = ()
    if runtime is not None:
        try:
            rows = runtime.snapshot()
        except Exception:
            degraded = True
    if adoption is not None and not adoption.available:
        return {"transaction_id": transaction_id, "status": "blocked", "rows": []}
    records = adoption.records if adoption else {}
    public = []
    for row in rows:
        if row.announcement.uuid in records:
            continue
        entry = _public_row(row, secret)
        if ambiguous(rows, row.announcement):
            entry["status"] = "conflict"
        elif adoption and row.status == "available" and adoption.is_foreign(row.announcement.uuid):
            entry["status"] = "managed"
        public.append(entry)
    result = {"transaction_id": transaction_id, "rows": public,
              "status": "degraded" if degraded else "found" if public else "empty"}
    if adoption:
        bindings = adoption.public(secret, rows, labels)
        # Keep the original five-field binding contract intact.
        readings = {b["id"]: b.pop("diagnostics") for b in bindings if "diagnostics" in b}
        result["bindings"] = bindings
        if readings:
            result["diagnostics"] = readings
    return result


@decorators.websocket_command({
    vol.Required("type"): f"{DOMAIN}/configuration",
    vol.Required("target"): str,
    vol.Optional("keys"): vol.All([str], vol.Length(max=128)),
    vol.Optional("stamp"): str,
    vol.Optional("firmware"): vol.In(("status", "install")),
    vol.Optional("display"): vol.In(("status", "standard", "amber", "lighting")),
    vol.Required("transaction_id"): str,
})
@decorators.async_response
async def _configure(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    request = {k: v for k, v in msg.items() if k not in ("target", "keys", "stamp", "display", "firmware")}
    transaction_id = _validate_request(hass, connection, request)
    if transaction_id is None:
        return
    state = hass.data[DOMAIN]
    session = _discovery_session(connection, state)

    async def authorized() -> bool:
        return await _discovery_admin(hass, connection) and _live(hass, state, connection, session)

    if not await authorized():
        _deny_discovery(connection, msg["id"], transaction_id)
        return
    try:
        async with Operation(state["adoption"].journal, connection.user, transaction_id) as audit:
            if "firmware" in msg:
                result = await firmware.update(hass, state, session.secret, msg, authorized, audit)
            else:
                result = await configure(hass, state, session.secret, msg, authorized, build_inventory, audit)
    except Exception:
        result = None
    if not await authorized():
        _deny_discovery(connection, msg["id"], transaction_id)
    elif result is None:
        _send_error(connection, msg["id"], transaction_id, "config_failed", "Refresh the device and inventory")
    else:
        connection.send_result(msg["id"], {"transaction_id": transaction_id, **result})


@decorators.websocket_command({
    vol.Required("type"): f"{DOMAIN}/adoption/action",
    vol.Required("target"): str,
    vol.Required("action"): vol.In(("adopt", "retry", "rename", "remove", "confirm_reset")),
    vol.Optional("name"): str,
    vol.Required("transaction_id"): str,
})
@decorators.async_response
async def _adoption_action(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    request = {k: v for k, v in msg.items() if k not in ("target", "action", "name")}
    transaction_id = _validate_request(hass, connection, request)
    if transaction_id is None:
        return
    state = hass.data[DOMAIN]
    session = _discovery_session(connection, state)

    async def authorized() -> bool:
        return await _discovery_admin(hass, connection) and _live(hass, state, connection, session)

    if not await authorized():
        _deny_discovery(connection, msg["id"], transaction_id)
        return
    failed = False
    try:
        if ("name" in msg) != (msg["action"] == "rename"):
            raise ValueError("Invalid fields")
        async with Operation(state["adoption"].journal, connection.user, transaction_id) as audit:
            await state["adoption"].action(state.get("discovery"), session.secret, msg["target"],
                                           msg["action"], msg.get("name"), authorized, audit)
    except Exception:
        failed = True
    if not await authorized():
        _deny_discovery(connection, msg["id"], transaction_id)
    elif failed:
        _send_error(connection, msg["id"], transaction_id, "action_failed", "Check Magic Box status")
    else:
        connection.send_result(msg["id"], {"transaction_id": transaction_id})


@decorators.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/discovery/list",
        vol.Optional("transaction_id"): object,
        str: object,
    }
)
@decorators.async_response
async def _discovery_list(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Authorize both the cache read and delivery of this response."""
    transaction_id = _validate_request(hass, connection, msg)
    if transaction_id is None:
        return
    state = hass.data[DOMAIN]
    session = _discovery_session(connection, state)
    if not await _discovery_admin(hass, connection) or not _live(
        hass, state, connection, session
    ):
        _deny_discovery(connection, msg["id"], transaction_id)
        return
    adoption = state.get("adoption")

    async def authorized() -> bool:
        return await _discovery_admin(hass, connection) and _live(hass, state, connection, session)

    if adoption and adoption.records:
        try:
            await adoption.refresh(state.get("discovery"), authorized)
        except Exception:
            # A failed probe must not invalidate healthy peers. Their samples expire independently.
            log(_LOGGER, logging.WARNING, transaction_id, _COMPONENT, "Device refresh unavailable")
    def labels(product, record):
        if "unified" in record:
            return tuple(room["label"] for room in record["unified"]["profile"]["rooms"])
        # Bind the display index to the exact document the Mini applied.
        try:
            layout = record["layout"]
            rows = catalog(hass, build_inventory(hass), state["context"], product, context_rooms=True)
            raw = document(product, layout["revision"], rows, layout["keys"])
            if digest(raw) == layout["sha256"]:
                return tuple(
                    {rows[k]["group"]: rows[k]["room"] for k in layout["keys"]}.values()
                )
        except (KeyError, ValueError, TypeError):
            pass
        return ()

    result = _discovery_snapshot(state.get("discovery"), session.secret, transaction_id, adoption, labels)
    if not await _discovery_admin(hass, connection) or not _live(
        hass, state, connection, session
    ):
        _deny_discovery(connection, msg["id"], transaction_id)
        return
    connection.send_result(msg["id"], result)


@callback
@decorators.websocket_command({
    vol.Required("type"): f"{DOMAIN}/audit/list",
    vol.Required("transaction_id"): str,
})
@decorators.async_response
async def _audit_list(hass, connection, msg):
    tx = _validate_request(hass, connection, msg)
    if tx is None:
        return
    state = hass.data[DOMAIN]
    session = _discovery_session(connection, state)

    async def allowed():
        return await _discovery_admin(hass, connection) and _live(hass, state, connection, session)

    if not await allowed():
        _deny_discovery(connection, msg["id"], tx)
        return
    try:
        events = await state["adoption"].journal.access()
    except Exception:
        events = None
    if not await allowed():
        _deny_discovery(connection, msg["id"], tx)
    elif events is None:
        _send_error(connection, msg["id"], tx, "audit_failed", "History unavailable")
    else:
        connection.send_result(msg["id"], dict(transaction_id=tx, events=events))


@decorators.websocket_command({
    vol.Required("type"): f"{DOMAIN}/lighting/presets",
    vol.Required("transaction_id"): str,
    vol.Required("entity_id"): str,
    vol.Required("stamp"): str,
    vol.Required("rows"): list,
})
@decorators.async_response
async def _save_presets(hass, connection, msg):
    tx = _validate_request(hass, connection, {k: msg[k] for k in _REQUEST_FIELDS})
    if tx is None:
        return
    state = hass.data[DOMAIN]
    session = _discovery_session(connection, state)

    async def allowed():
        return await _discovery_admin(hass, connection) and _live(hass, state, connection, session)

    try:
        result = await state["dimmers"].save(hass, msg["entity_id"], msg["stamp"], msg["rows"], allowed)
    except Exception:
        result = None
    if not await allowed():
        _deny_discovery(connection, msg["id"], tx)
    elif result is None:
        _send_error(connection, msg["id"], tx, "lighting_failed", "Reload lighting and check the schedule")
    else:
        connection.send_result(msg["id"], dict(transaction_id=tx, dimmer=result))


@decorators.websocket_command({
    vol.Required("type"): f"{DOMAIN}/lighting/list",
    vol.Required("transaction_id"): str,
})
@decorators.async_response
async def _lighting_list(hass, connection, msg):
    tx = _validate_request(hass, connection, msg)
    if tx is None:
        return
    state = hass.data[DOMAIN]
    session = _discovery_session(connection, state)

    async def allowed():
        return await _discovery_admin(hass, connection) and _live(hass, state, connection, session)

    if not await allowed():
        _deny_discovery(connection, msg["id"], tx)
        return
    try:
        rows = lighting.inventory(hass)
        if book := state.get("dimmers"):
            for row in rows:
                if view := book.describe(hass, row["entity_id"]):
                    row["dimmer"] = view
    except Exception:
        rows = None
    if not await allowed():
        _deny_discovery(connection, msg["id"], tx)
    elif rows is None:
        _send_error(connection, msg["id"], tx, "lighting_failed", "Lighting unavailable")
    else:
        connection.send_result(msg["id"], dict(transaction_id=tx, rows=rows))


@decorators.websocket_command({
    vol.Required("type"): f"{DOMAIN}/lighting/access",
    vol.Required("transaction_id"): str,
    vol.Required("target"): str,
    vol.Required("action"): vol.In(("review", "authorize", "revoke")),
    vol.Optional("token"): str,
    vol.Optional("confirm"): bool,
    vol.Optional("designate"): bool,
})
@decorators.async_response
async def _lighting_access(hass, connection, msg):
    request = {k: msg[k] for k in _REQUEST_FIELDS}
    tx = _validate_request(hass, connection, request)
    if tx is None:
        return
    state = hass.data[DOMAIN]
    session = _discovery_session(connection, state)

    async def allowed():
        return await _discovery_admin(hass, connection) and _live(hass, state, connection, session)

    if not await allowed():
        _deny_discovery(connection, msg["id"], tx)
        return
    try:
        async with Operation(state["adoption"].journal, connection.user, tx) as audit:
            result = await lighting_access.manage(
                hass, state, session.secret, msg, allowed, build_inventory, audit)
    except Exception:
        result = None
    if not await allowed():
        _deny_discovery(connection, msg["id"], tx)
    elif result is None:
        _send_error(connection, msg["id"], tx, "lighting_failed", "Review lighting access again")
    else:
        connection.send_result(msg["id"], dict(transaction_id=tx, **result))


@decorators.websocket_command({
    vol.Required("type"): f"{DOMAIN}/controls/draft",
    vol.Required("transaction_id"): str,
    vol.Required("target"): str,
    vol.Optional("selection"): [str],
})
@decorators.async_response
async def _control_draft(hass, connection, msg):
    """Preview an ordered selection without writing a profile or contacting a Mini."""
    tx = _validate_request(hass, connection, {k: msg[k] for k in _REQUEST_FIELDS})
    if tx is None:
        return
    state = hass.data[DOMAIN]
    session = _discovery_session(connection, state)

    async def allowed():
        return await _discovery_admin(hass, connection) and _live(hass, state, connection, session)

    def project():
        return unified.draft(hass, state["adoption"], session.secret, msg["target"],
                             msg.get("selection", []), build_inventory)

    if not await allowed():
        _deny_discovery(connection, msg["id"], tx)
        return
    try:
        areas = project()
        if not await allowed():
            _deny_discovery(connection, msg["id"], tx)
            return
        if areas != project():
            raise ValueError("Inventory changed")
    except (KeyError, ValueError, TypeError):
        _send_error(connection, msg["id"], tx, "draft_failed", "Refresh controls")
        return
    connection.send_result(msg["id"], dict(transaction_id=tx, areas=areas))


async def _publisher(hass, connection, msg):
    tx = _validate_request(hass, connection, {k: msg[k] for k in _REQUEST_FIELDS})
    if tx is None:
        return
    state = hass.data[DOMAIN]
    session = _discovery_session(connection, state)

    async def allowed():
        return await _discovery_admin(hass, connection) and _live(hass, state, connection, session)

    if not await allowed():
        _deny_discovery(connection, msg["id"], tx)
        return
    try:
        async with Operation(state["adoption"].journal, connection.user, tx) as audit:
            result = await control_delivery.operate(hass, state, session.secret, msg, allowed,
                                                    build_inventory, audit)
    except Exception:
        result = None
    if not await allowed():
        _deny_discovery(connection, msg["id"], tx)
    elif result is None:
        _send_error(connection, msg["id"], tx, "publication_failed", "Review device and controls")
    else:
        connection.send_result(msg["id"], dict(transaction_id=tx, **result))


_CONTROL_FIELDS = {vol.Required("target"):str, vol.Required("transaction_id"):str}


@decorators.websocket_command({**_CONTROL_FIELDS, vol.Required("type"): f"{DOMAIN}/controls/editor"})
@decorators.async_response
async def _editor(hass, connection, msg):
    await _publisher(hass, connection, msg)


@decorators.websocket_command({**_CONTROL_FIELDS, vol.Required("type"): f"{DOMAIN}/controls/check"})
@decorators.async_response
async def _check_controls(hass, connection, msg):
    await _publisher(hass, connection, msg)


@decorators.websocket_command({
    **_CONTROL_FIELDS, vol.Required("type"): f"{DOMAIN}/controls/publish",
    vol.Required("selection"): [str], vol.Required("contexts"): [str],
    vol.Required("removed"): [str], vol.Required("stamp"): str,
})
@decorators.async_response
async def _publish_controls(hass, connection, msg):
    await _publisher(hass, connection, msg)


def register_commands(hass: HomeAssistant) -> None:
    """Register process-scoped commands during domain initialization."""
    websocket_api.async_register_command(hass, _editor)
    websocket_api.async_register_command(hass, _publish_controls)
    websocket_api.async_register_command(hass, _check_controls)
    websocket_api.async_register_command(hass, _control_draft)
    websocket_api.async_register_command(hass, _lighting_access)
    websocket_api.async_register_command(hass, _lighting_list)
    websocket_api.async_register_command(hass, _save_presets)
    websocket_api.async_register_command(hass, _audit_list)
    websocket_api.async_register_command(hass, _discovery_list)
    websocket_api.async_register_command(hass, _adoption_action)
    websocket_api.async_register_command(hass, _configure)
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
    for connection in state.pop("discovery_sessions", {}):
        connection.subscriptions.pop(_DISCOVERY_KEY, None)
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
