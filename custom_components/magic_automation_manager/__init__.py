"""Lifecycle management for Magic Automation Manager."""

import logging
from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .audit import store as audit_store
from .adoption import Adoption, binding_store
from .const import DOMAIN
from . import dimmer
from .context_store import Context, async_initialize_context, make_store
from .discovery import Discovery
from .log import log, new_id
from .websocket import register_commands, shutdown
from . import live_climate

_LOGGER = logging.getLogger(__name__)
_COMPONENT = "mam.lifecycle"
_PANEL_PATH = "magic-home"
_MODULE_PATH = "/magic_automation_manager/panel.js"
_ICON_PATH = "/magic_automation_manager/icon.js"


def _release_icon(hass: HomeAssistant, state: dict) -> None:
    """Release the local icon module when its panel leaves the sidebar."""
    if url := state.get("icon_url"):
        frontend.remove_extra_js_url(hass, url)
        state["icon_url"] = None


def _exception_class(error: Exception) -> str:
    """Return a bounded exception class name without exception details."""
    name = type(error).__name__
    if name.isascii() and name.isidentifier() and len(name) <= 80:
        return name
    return "Exception"


def _current_panel(hass: HomeAssistant) -> object | None:
    """Read the current panel without modifying the frontend registry."""
    panels_key = getattr(frontend, "DATA_PANELS", None)
    if panels_key is None:
        return None
    panels = hass.data.get(panels_key)
    if panels is None:
        return None
    return panels.get(_PANEL_PATH)


def _matches_registration(panel: object | None, config: dict[str, str]) -> bool:
    """Core copies the dict shallowly, keeping the original string objects."""
    current = getattr(panel, "config", None)
    return isinstance(current, dict) and all(
        current.get(key) is value for key, value in config.items()
    )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Initialize process-scoped state and registrations once."""
    transaction_id = new_id()
    state = hass.data.get(DOMAIN)

    if state is None:
        state = hass.data[DOMAIN] = {
            "ready": False,
            "owned": False,
            "panel": None,
            "subscribers": {},
            "listeners": [],
            "pending": None,
            "version": None,
            "initializing": False,
            "static_registration": "unregistered",
            "command_registration": "unregistered",
            "entry_busy": False,
            "cleanup_pending": False,
        }

    if state.get("initializing", False):
        log(
            _LOGGER, logging.WARNING, transaction_id, _COMPONENT,
            "Domain setup in progress",
        )
        return False

    static_registration = state.get("static_registration")
    command_registration = state.get("command_registration")
    if (
        static_registration == "registered"
        and command_registration == "registered"
        and state.get("version") is not None
    ):
        log(
            _LOGGER, logging.DEBUG, transaction_id, _COMPONENT,
            "Domain already initialized",
        )
        return True

    state["ready"] = False
    if (
        static_registration not in ("unregistered", "registered")
        or command_registration not in ("unregistered", "registered")
        or state.get("owned", False)
        or state.get("entry_busy", False)
        or state.get("cleanup_pending", False)
    ):
        log(
            _LOGGER,
            logging.CRITICAL,
            transaction_id,
            _COMPONENT,
            "Unconfirmed process registration requires restart",
        )
        return False

    state["initializing"] = True
    failure = "Integration loading failed"
    try:
        if state.get("version") is None:
            integration = await async_get_integration(hass, DOMAIN)
            version = integration.version
            if not isinstance(version, str) or not version:
                raise ValueError("Missing integration version")
            state["version"] = version

        if state["static_registration"] == "unregistered":
            failure = "Static path preparation failed"
            static_path = StaticPathConfig(
                url_path=_MODULE_PATH,
                path=str(Path(__file__).parent / "frontend" / "panel.js"),
                cache_headers=False,
            )
            failure = "Static path registration unconfirmed; restart required"
            state["static_registration"] = "uncertain"
            icon_path = StaticPathConfig(
                url_path=_ICON_PATH,
                path=str(Path(__file__).parent / "frontend" / "icon.js"),
                cache_headers=False,
            )
            await hass.http.async_register_static_paths([static_path, icon_path])
            state["static_registration"] = "registered"

        if state["command_registration"] == "unregistered":
            failure = "Command registration unconfirmed; restart required"
            state["command_registration"] = "uncertain"
            register_commands(hass)
            state["command_registration"] = "registered"
    except Exception as error:
        state["ready"] = False
        level = (
            logging.CRITICAL
            if state["static_registration"] == "uncertain"
            or state["command_registration"] == "uncertain"
            else logging.ERROR
        )
        log(
            _LOGGER,
            level,
            transaction_id,
            _COMPONENT,
            f"{failure} ({_exception_class(error)})",
        )
        return False
    finally:
        state["initializing"] = False

    log(_LOGGER, logging.INFO, transaction_id, _COMPONENT, "Domain initialized")
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Register the entry-owned sidebar panel."""
    transaction_id = new_id()
    state = hass.data.get(DOMAIN)
    if (
        state is None
        or state.get("version") is None
        or state.get("initializing", False)
        or state.get("static_registration") != "registered"
        or state.get("command_registration") != "registered"
    ):
        if state is not None:
            state["ready"] = False
        log(_LOGGER, logging.ERROR, transaction_id, _COMPONENT, "Domain unavailable")
        return False

    if (
        state.get("entry_busy", False)
        or state.get("cleanup_pending", False)
        or state.get("owned", False)
        or state.get("ready", False)
    ):
        log(_LOGGER, logging.WARNING, transaction_id, _COMPONENT, "Entry setup refused")
        return False

    state["ready"] = False
    state["owned"] = False
    state["panel"] = None
    state["entry_busy"] = True
    panel_config = None
    failure = "Panel collision check failed"
    try:
        if frontend.async_panel_exists(hass, _PANEL_PATH):
            log(_LOGGER, logging.ERROR, transaction_id, _COMPONENT, "Panel path occupied")
            return False

        failure = "Panel registration failed"
        version = hass.data[DOMAIN]["version"]
        # Retain a distinct immutable label for this registration only.
        panel_config = {"name": " ".join(("Magic", "Automation", "Manager")), "version": version}
        # Register before the sidebar renders, even on a different dashboard.
        state["icon_url"] = f"{_ICON_PATH}?v={version}"
        frontend.add_extra_js_url(hass, state["icon_url"])
        await panel_custom.async_register_panel(
            hass,
            frontend_url_path=_PANEL_PATH,
            webcomponent_name="mam-magic-home",
            sidebar_title="Magic Home",
            sidebar_icon="magic-automation-manager:hat",
            module_url=_MODULE_PATH + "?v=" + version,
            embed_iframe=False,
            require_admin=True,
            config=panel_config,
        )
        failure = "Panel ownership verification failed"
        panel = _current_panel(hass)
        if not _matches_registration(panel, panel_config):
            raise RuntimeError("Panel ownership unconfirmed")

        state["panel"] = panel
        state["owned"] = True
        ctx = Context(hass, entry.entry_id)
        state["context"] = ctx
        try:
            await async_initialize_context(ctx)
            ctx.unsubscribe = hass.bus.async_listen(ar.EVENT_AREA_REGISTRY_UPDATED, ctx.area_changed)
            await ctx.reconcile()
        except Exception as error:
            ctx.available = False
            log(_LOGGER, logging.ERROR, transaction_id, _COMPONENT,
                f"Context unavailable ({_exception_class(error)})")
        book = state["dimmers"] = dimmer.Presets(hass, entry.entry_id)
        try:
            await book.load()
        except Exception:
            _LOGGER.warning("Brightness schedules unavailable")
        adoption = state["adoption"] = Adoption(hass, entry.entry_id)
        try:
            await adoption.load()
        except Exception:
            log(_LOGGER, logging.ERROR, transaction_id, _COMPONENT, "Binding store unavailable")
        discovery = Discovery(hass)
        state["discovery"] = None
        try:
            await discovery.start()
        except Exception as error:
            try:
                await discovery.close()
            except Exception as cleanup_error:
                log(
                    _LOGGER, logging.WARNING, transaction_id, _COMPONENT,
                    f"Discovery cleanup failed ({_exception_class(cleanup_error)})",
                )
            log(
                _LOGGER, logging.WARNING, transaction_id, _COMPONENT,
                f"Discovery unavailable ({_exception_class(error)})",
            )
        else:
            state["discovery"] = discovery
        state["ready"] = True
        if state["discovery"] is not None:
            live_climate.start(hass, state, hass.config.path(".mam-climate-dev"))
    except Exception as error:
        state["ready"] = False
        state["owned"] = False
        state["panel"] = None
        try:
            _release_icon(hass, state)
        except Exception as icon_error:
            state["cleanup_pending"] = True
            log(
                _LOGGER, logging.ERROR, transaction_id, _COMPONENT,
                f"Icon cleanup failed ({_exception_class(icon_error)})",
            )
        # Roll back only our own registration if notification raised.
        if panel_config is not None:
            try:
                current = _current_panel(hass)
                if _matches_registration(current, panel_config):
                    state["panel"] = current
                    state["owned"] = True
                    frontend.async_remove_panel(hass, _PANEL_PATH)
                    state["panel"] = None
                    state["owned"] = False
            except Exception as cleanup_error:
                state["cleanup_pending"] = True
                log(
                    _LOGGER, logging.ERROR, transaction_id, _COMPONENT,
                    f"Panel rollback failed ({_exception_class(cleanup_error)})",
                )
        log(
            _LOGGER,
            logging.ERROR,
            transaction_id,
            _COMPONENT,
            f"{failure} ({_exception_class(error)})",
        )
        return False
    finally:
        state["entry_busy"] = False

    log(_LOGGER, logging.INFO, transaction_id, _COMPONENT, "Entry initialized")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Release entry resources while preserving process registrations."""
    transaction_id = new_id()
    state = hass.data.get(DOMAIN)
    if state is None:
        log(_LOGGER, logging.DEBUG, transaction_id, _COMPONENT, "Entry already absent")
        return True

    state["ready"] = False
    if state.get("entry_busy", False):
        log(
            _LOGGER, logging.WARNING, transaction_id, _COMPONENT,
            "Entry operation in progress",
        )
        return False

    state["entry_busy"] = True
    state["cleanup_pending"] = True
    failure = "Discovery shutdown failed"
    try:
        if book := state.pop("dimmers", None):
            async with book.lock:
                book.ready = False
        await live_climate.stop(state)
        if (adoption := state.pop("adoption", None)) is not None:
            await adoption.close()
        if (discovery := state.pop("discovery", None)) is not None:
            await discovery.close()
        failure = "Context shutdown failed"
        if (ctx := state.pop("context", None)) is not None:
            await ctx.close()
        failure = "WebSocket shutdown failed"
        shutdown(hass, transaction_id)
        if state.get("owned", False):
            failure = "Panel ownership verification failed"
            owned_panel = state.get("panel")
            current_panel = _current_panel(hass)
            if owned_panel is not None and current_panel is owned_panel:
                failure = "Panel removal failed"
                frontend.async_remove_panel(hass, _PANEL_PATH)
            elif current_panel is None and frontend.async_panel_exists(hass, _PANEL_PATH):
                log(_LOGGER, logging.ERROR, transaction_id, _COMPONENT, failure)
                return False
            elif owned_panel is None and current_panel is not None:
                log(_LOGGER, logging.ERROR, transaction_id, _COMPONENT, failure)
                return False
            elif current_panel is not None:
                log(
                    _LOGGER,
                    logging.WARNING,
                    transaction_id,
                    _COMPONENT,
                    "Panel replaced; replacement preserved",
                )
            state["owned"] = False

        failure = "Icon removal failed"
        _release_icon(hass, state)
        failure = "Entry resource cleanup failed"
        state["panel"] = None
        state.setdefault("subscribers", {}).clear()
        state.setdefault("listeners", []).clear()
        state["pending"] = None
        state["cleanup_pending"] = False
    except Exception as error:
        state["ready"] = False
        log(
            _LOGGER,
            logging.ERROR,
            transaction_id,
            _COMPONENT,
            f"{failure} ({_exception_class(error)})",
        )
        return False
    finally:
        state["entry_busy"] = False

    log(_LOGGER, logging.INFO, transaction_id, _COMPONENT, "Entry released")
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove only this installation's context after permanent removal."""
    await dimmer.storage(hass, entry.entry_id).async_remove()
    await audit_store(hass, entry.entry_id).async_remove()
    await binding_store(hass, entry.entry_id).async_remove()
    await make_store(hass, entry.entry_id).async_remove()
