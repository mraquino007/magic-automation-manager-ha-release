"""Read-only Mini discovery contract. No transport or ownership decisions."""

from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
import json
import re
from uuid import UUID

SERVICE = "_magicbox._tcp.local."
# Exact release identifiers. Each group adds support for an earlier feature.
DIAGNOSTIC_FIRMWARE = frozenset({"0.0.6-dev", "1.0.0"})
LIVE_FIRMWARE = DIAGNOSTIC_FIRMWARE | frozenset({"0.0.5-dev", "0.0.5"})
CONTEXT_FIRMWARE = LIVE_FIRMWARE | {"0.0.4-dev"}
PROFILE_FIRMWARE = CONTEXT_FIRMWARE | {"0.0.3-dev"}
ADOPTION_FIRMWARE = PROFILE_FIRMWARE | {"0.0.2-dev"}
DISCOVERY_FIRMWARE = ADOPTION_FIRMWARE | {"0.0.1"}

_PRIVATE = tuple(
    IPv4Network(cidr) for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)
_INFO_FIELDS = frozenset({"uuid", "model", "firmware", "protocol", "owned"})
_MAX_BODY = 512


class Rejected(ValueError):
    """Invalid discovery input."""


class Unsupported(Rejected):
    """Unknown firmware or protocol."""


class Conflict(Rejected):
    """Ambiguous or inconsistent claims."""


class Unavailable(Rejected):
    """Temporary verification failure."""


@dataclass(frozen=True, slots=True)
class Interface:
    index: int
    address: str
    prefix: int
    enabled: bool = True


@dataclass(frozen=True, slots=True)
class Event:
    service: str
    instance: str
    host: str
    port: int
    address: str
    interface: int | None
    txt: bytes


@dataclass(frozen=True, slots=True)
class Announcement:
    name: str
    uuid: str
    address: str
    interface: int
    model: str
    firmware: str
    protocol: str
    owned: bool = False


@dataclass(frozen=True, slots=True)
class Observation:
    announcement: Announcement


def _decode_txt(raw: bytes) -> dict[str, str]:
    """Decode length-prefixed TXT before any mapping can hide duplicate keys."""
    if type(raw) is not bytes or not raw:
        raise Rejected("Invalid TXT data")
    pos = 0
    result: dict[str, str] = {}
    while pos < len(raw):
        length = raw[pos]
        pos += 1
        if not length or pos + length > len(raw):
            raise Rejected("Invalid TXT item length")
        item = raw[pos : pos + length]
        pos += length
        if any(byte < 33 or byte > 126 for byte in item):
            raise Rejected("Invalid TXT characters")
        key, _, value = item.decode("ascii").partition("=")
        key = key.lower()
        if not key or not value or key in result:
            raise Rejected("Invalid or repeated TXT field")
        result[key] = value
    return result


def _display_name(event: Event) -> str:
    if event.service != SERVICE or type(event.port) is not int or event.port != 8080:
        raise Rejected("Invalid discovery service")
    if not isinstance(event.instance, str) or not isinstance(event.host, str):
        raise Rejected("Invalid service names")
    instance = re.fullmatch(
        rf"(MB_MINI_([0-9A-F]{{4}})(?:-[0-9]+)?)\.{re.escape(SERVICE)}", event.instance
    )
    host = re.fullmatch(r"mb-mini-([0-9a-f]{4})(?:-[0-9]+)?\.local\.", event.host)
    if not instance or not host:
        raise Rejected("Invalid service names")
    if instance[2].lower() != host[1]:
        raise Conflict("Inconsistent service names")
    return instance[1]


def _interface(event: Event, interfaces: tuple[Interface, ...]) -> int:
    """Accept only an unambiguous on-link private IPv4 destination."""
    if type(event.address) is not str:
        raise Rejected("Invalid IPv4 address")
    try:
        target = IPv4Address(event.address)
    except ValueError:
        raise Rejected("Invalid IPv4 address") from None
    if not any(target in network for network in _PRIVATE):
        raise Rejected("Non-site address")
    if event.interface is not None and (type(event.interface) is not int or event.interface <= 0):
        raise Rejected("Invalid interface index")

    matches: list[int] = []
    for adapter in interfaces:
        if type(adapter.address) is not str or type(adapter.enabled) is not bool:
            raise Rejected("Invalid local interface")
        if adapter.address == event.address:
            raise Rejected("Local address")
        if not adapter.enabled:
            continue
        if type(adapter.index) is not int or adapter.index <= 0:
            raise Rejected("Invalid adapter index")
        if type(adapter.prefix) is not int or not 1 <= adapter.prefix <= 32:
            raise Rejected("Invalid adapter prefix")
        try:
            network = IPv4Interface((adapter.address, adapter.prefix)).network
        except ValueError:
            raise Rejected("Invalid adapter address") from None
        if target in (network.network_address, network.broadcast_address):
            raise Rejected("Reserved subnet address")
        if target in network:
            matches.append(adapter.index)

    if not matches:
        raise Rejected("No matching subnet")
    if len(matches) > 1:
        raise Conflict("Ambiguous subnet")
    if event.interface is not None and event.interface != matches[0]:
        raise Rejected("Interface mismatch")
    return matches[0]


def _identity(fields: dict[str, str]) -> str:
    if fields.keys() != _INFO_FIELDS | {"path"} or any(
        type(value) is not str for value in fields.values()
    ):
        raise Rejected("Invalid identity fields")
    if fields["path"] != "/info" or fields["owned"] not in ("0", "1") or (
        fields["firmware"] == "0.0.1" and fields["owned"] != "0"
    ):
        raise Rejected("Invalid discovery state")
    if (fields["model"], fields["protocol"]) != ("MINI", "1") or fields["firmware"] not in DISCOVERY_FIRMWARE:
        raise Unsupported("Unsupported Mini release")
    uuid_str = fields["uuid"]
    try:
        parsed = UUID(uuid_str)
    except ValueError:
        raise Rejected("Invalid product UUID") from None
    if parsed.version != 4 or str(parsed) != uuid_str:
        raise Rejected("Invalid product UUID")
    return uuid_str


def parse_announcement(event: Event, interfaces: tuple[Interface, ...]) -> Announcement:
    """Validate a resolved announcement before allowing a network request."""
    if not isinstance(event, Event):
        raise Rejected("Invalid event type")
    if not isinstance(interfaces, tuple) or not all(isinstance(i, Interface) for i in interfaces):
        raise Rejected("Invalid interfaces")
    display_name = _display_name(event)
    fields = _decode_txt(event.txt)
    uuid = _identity(fields)
    interface_index = _interface(event, interfaces)
    return Announcement(
        name=display_name,
        uuid=uuid,
        address=event.address,
        interface=interface_index,
        model=fields["model"],
        firmware=fields["firmware"],
        protocol=fields["protocol"],
        owned=fields["owned"] == "1",
    )


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject repeated keys before the JSON decoder can overwrite them."""
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise Rejected("Repeated JSON key")
        result[key] = value
    return result


def verify_info(announcement: Announcement, status: int, body: bytes) -> Observation:
    """Correlate the bounded /info response without establishing trust."""
    if not isinstance(announcement, Announcement) or type(status) is not int:
        raise Rejected("Invalid verification input")
    if status != 200:
        raise Unavailable("Unsuccessful HTTP response")
    if type(body) is not bytes or not 1 <= len(body) <= _MAX_BODY:
        raise Rejected("Invalid response body")
    try:
        data = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_object)
    except json.JSONDecodeError:
        raise Unavailable("Malformed JSON") from None
    except (ValueError, RecursionError):
        raise Rejected("Invalid JSON") from None
    if not isinstance(data, dict) or data.keys() != _INFO_FIELDS:
        raise Rejected("Invalid response fields")
    if data["owned"] is not announcement.owned:
        raise Rejected("Unexpected ownership state")
    for field in ("uuid", "model", "firmware", "protocol"):
        if type(data[field]) is not str:
            raise Rejected("Invalid response type")
        if data[field] != getattr(announcement, field):
            raise Conflict("Inconsistent device information")
    return Observation(announcement)
