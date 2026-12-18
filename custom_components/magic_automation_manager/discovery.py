"""Entry-owned, read-only Magic Box discovery on the local network."""

import asyncio
import logging
from collections.abc import Callable, Coroutine
from typing import TYPE_CHECKING

import aiohttp
from homeassistant.components import network
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event as HAEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .discovery_contract import (
    SERVICE,
    Announcement,
    Event,
    Interface,
    Observation,
    Rejected,
    Unavailable,
    parse_announcement,
    verify_info,
)
from .discovery_state import DiscoveryState, Key, Row, key_for
from .log import log, new_id

if TYPE_CHECKING:
    from zeroconf import ServiceStateChange, Zeroconf
    from zeroconf.asyncio import AsyncServiceBrowser

_LOGGER = logging.getLogger(__name__)
_BACKOFF = (2, 5, 15, 30)


async def _fetch(session: aiohttp.ClientSession, item: Announcement) -> Observation:
    """Read at most one byte beyond the protocol limit, even for chunked bodies."""
    async with session.get(
        f"http://{item.address}:8080/info",
        allow_redirects=False,
        timeout=aiohttp.ClientTimeout(total=3),
    ) as response:
        if response.status != 200:
            raise Unavailable("Discovery endpoint unavailable")
        if "Content-Encoding" in response.headers or (
            response.content_length is not None and response.content_length > 512
        ):
            raise Rejected("Invalid discovery response")
        try:
            await response.content.readexactly(513)
        except asyncio.IncompleteReadError as exc:
            return verify_info(item, response.status, exc.partial)
        raise Rejected("Oversized discovery response")


async def _interfaces(hass: HomeAssistant) -> tuple[Interface, ...]:
    adapters = await network.async_get_adapters(hass)
    return tuple(
        Interface(adapter["index"], address["address"], address["network_prefix"], adapter["enabled"])
        for adapter in adapters
        for address in adapter["ipv4"]
    )


class Discovery:
    """Own the browser and checks, never the Home Assistant resolver."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.state = DiscoveryState()
        self._now = hass.loop.time
        self._closed = False
        self._resolver: Zeroconf
        self._session: aiohttp.ClientSession | None = None
        self._browser: AsyncServiceBrowser | None = None
        self._unsubscribe: Callable[[], None] | None = None
        self._timer: asyncio.TimerHandle | None = None
        self._limit = asyncio.Semaphore(4)
        self._events: dict[Key, Event] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self._checks: dict[Key, asyncio.Task[None]] = {}
        self._resolutions: dict[str, asyncio.Task[None]] = {}
        self._revisions: dict[str, object] = {}
        self._retry_at: dict[str, tuple[float, int]] = {}

    async def start(self) -> None:
        """Attach only to a running HA discovery service."""
        if "zeroconf" not in self.hass.config.components:
            raise RuntimeError("Discovery unavailable")

        # Zeroconf is optional. Areas must work without its Python package.
        from homeassistant.components import zeroconf
        from zeroconf.asyncio import AsyncServiceBrowser

        self._resolver = (await zeroconf.async_get_async_instance(self.hass)).zeroconf
        self._session = async_create_clientsession(
            self.hass,
            auto_cleanup=False,
            cookie_jar=aiohttp.DummyCookieJar(),
            trust_env=False,
            auto_decompress=False,
        )
        self._browser = AsyncServiceBrowser(
            self._resolver,
            [SERVICE],
            handlers=[self._changed],
        )
        self._unsubscribe = self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, self._stop)
        self._tick()

    async def _stop(self, event: HAEvent) -> None:
        self._unsubscribe = None
        await self.close()

    def snapshot(self) -> tuple[Row, ...]:
        """Internal rows only. The panel must never receive raw observations."""
        return self.state.snapshot(self._now())

    async def validate_route(self, item: Announcement) -> None:
        """Validate a live, unambiguous selection on a still attached interface."""
        event = self._events.get(key_for(item))
        if self._closed or event is None or self._session is None:
            raise Unavailable()
        current = parse_announcement(event, await _interfaces(self.hass))
        if current != item or Row(item, "available") not in self.snapshot():
            raise Unavailable()

    async def recheck(self, item: Announcement) -> None:
        await self.validate_route(item)
        if self._session is None:
            raise Unavailable()
        await _fetch(self._session, item)
        if self._closed or Row(item, "available") not in self.snapshot():
            raise Unavailable()

    def _spawn(self, work: Coroutine[object, object, None]) -> asyncio.Task[None]:
        task = self.hass.async_create_background_task(work, "MAM discovery", eager_start=False)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _changed(
        self, zeroconf: Zeroconf, service_type: str, name: str, state_change: ServiceStateChange
    ) -> None:
        """Browser callbacks run on the HA event loop."""
        if self._closed or service_type != SERVICE:
            return
        from zeroconf import ServiceStateChange

        if state_change is ServiceStateChange.Removed:
            self._revisions.pop(name, None)
            self._retry_at.pop(name, None)
            if task := self._resolutions.pop(name, None):
                task.cancel()
            self._withdraw(name)
        elif state_change in (ServiceStateChange.Added, ServiceStateChange.Updated):
            previous = self._resolutions.get(name)
            if previous and not previous.done():
                if state_change is ServiceStateChange.Added:
                    return
                previous.cancel()
            if state_change is ServiceStateChange.Updated:
                # A response to an older revision cannot certify changed input.
                for key in tuple(self._checks):
                    if self._events[key].instance == name:
                        self._drop(key)
            self._retry_at.pop(name, None)
            self._schedule(name)

    def _schedule(self, name: str) -> None:
        revision = self._revisions[name] = object()
        self._resolutions[name] = self._spawn(self._lookup(name, revision))

    async def _lookup(self, name: str, revision: object) -> None:
        try:
            await self._resolve(name, revision)
        except (TimeoutError, OSError):
            self._retry(name, revision)
        except Exception:
            # Isolate resolver failures from the entry and never log device data.
            if self._revisions.get(name) is revision:
                self._retry(name, revision)
                log(_LOGGER, logging.WARNING, new_id(), "mam.discovery", "Discovery lookup failed")
        finally:
            if self._revisions.get(name) is revision:
                self._resolutions.pop(name, None)

    def _retry(self, name: str, revision: object) -> None:
        if self._revisions.get(name) is not revision:
            return
        self._withdraw(name)
        _, attempt = self._retry_at.get(name, (0, 0))
        self._retry_at[name] = (self._now() + _BACKOFF[attempt], min(attempt + 1, len(_BACKOFF) - 1))

    async def _resolve(self, name: str, revision: object) -> None:
        from zeroconf import IPVersion
        from zeroconf.asyncio import AsyncServiceInfo

        info = AsyncServiceInfo(SERVICE, name)
        ok = await info.async_request(self._resolver, 3000)
        if self._revisions.get(name) is not revision:
            return
        if not ok:
            self._retry(name, revision)
            return
        interfaces = await _interfaces(self.hass)
        if self._revisions.get(name) is not revision:
            return
        if not interfaces:
            self._retry(name, revision)
            return
        pairs = []
        for address in info.parsed_addresses(IPVersion.V4Only):
            event = Event(
                SERVICE, name, info.server, info.port, address, info.interface_index, info.text
            )
            try:
                item = parse_announcement(event, interfaces)
            except Rejected:
                continue
            pairs.append((event, item))
        self._apply(name, pairs)

    def _apply(self, name: str, pairs: list[tuple[Event, Announcement]]) -> None:
        self._retry_at.pop(name, None)
        keep = {key_for(item) for _, item in pairs}
        for key, event in tuple(self._events.items()):
            if event.instance == name and key not in keep:
                self._drop(key)
        for event, item in pairs:
            key = key_for(item)
            self._events[key] = event
            self._begin(event, item)

    def _drop(self, key: Key) -> None:
        self.state.withdraw(key)
        self._events.pop(key, None)
        if task := self._checks.pop(key, None):
            task.cancel()

    def _withdraw(self, name: str) -> None:
        for key, event in tuple(self._events.items()):
            if event.instance == name:
                self._drop(key)

    def _begin(self, event: Event, item: Announcement) -> None:
        key = key_for(item)
        token = self.state.begin(item, self._now())
        if token is not None:
            if old := self._checks.get(key):
                old.cancel()
            self._checks[key] = self._spawn(self._check(event, item, token))

    async def _check(self, event: Event, item: Announcement, token: object) -> None:
        key = key_for(item)
        try:
            await self._verify(event, item, token)
        except Exception:
            # Finish the pending token even if the HA adapter unexpectedly fails.
            self.state.finish(key, token, Unavailable(), self._now())
            log(_LOGGER, logging.WARNING, new_id(), "mam.discovery", "Discovery check failed")
        finally:
            if self._checks.get(key) is asyncio.current_task():
                self._checks.pop(key, None)

    async def _verify(self, event: Event, item: Announcement, token: object) -> None:
        key = key_for(item)
        async with self._limit:
            if not self.state.is_current(key, token, self._now()):
                return
            result: Observation | Rejected
            try:
                interfaces = await _interfaces(self.hass)
                if not self.state.is_current(key, token, self._now()):
                    return
                # A previously valid route may disappear temporarily.
                try:
                    current = parse_announcement(event, interfaces)
                except Rejected:
                    raise Unavailable("Local route unavailable") from None
                if current != item or self._session is None:
                    raise Unavailable("Local route changed")
                result = await _fetch(self._session, item)
            except Rejected as exc:
                result = exc
            except (aiohttp.ClientError, TimeoutError, OSError):
                result = Unavailable()
            self.state.finish(key, token, result, self._now())

    def _tick(self) -> None:
        if self._closed:
            return
        now = self._now()
        for name, (deadline, _) in tuple(self._retry_at.items()):
            if now >= deadline and name not in self._resolutions:
                self._schedule(name)
        for item in self.state.due(now):
            event = self._events[key_for(item)]
            if event.instance not in self._resolutions:
                self._begin(event, item)
        self._timer = self.hass.loop.call_later(1, self._tick)

    async def close(self) -> None:
        """Invalidate callbacks first. Preserve the shared resolver and connector."""
        if self._closed:
            return
        self._closed = True
        self.state.close()
        self._revisions.clear()
        self._retry_at.clear()
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        try:
            if self._unsubscribe is not None:
                self._unsubscribe()
                self._unsubscribe = None
            if self._browser is not None:
                await self._browser.async_cancel()
        finally:
            self._browser = None
            tasks = tuple(self._tasks)
            for task in tasks:
                task.cancel()
            try:
                await asyncio.gather(*tasks, return_exceptions=True)
            finally:
                self._tasks.clear()
                self._events.clear()
                self._checks.clear()
                self._resolutions.clear()
                if self._session is not None:
                    self._session.detach()
                    self._session = None
