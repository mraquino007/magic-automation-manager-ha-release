"""MB-002 P1 client. Only call from a Home Assistant executor worker."""

from datetime import UTC, datetime, timedelta
import hashlib
import hmac
from ipaddress import IPv4Address
import json
import select
import socket
import time
from collections.abc import Callable

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization as ser
from cryptography.hazmat.primitives.asymmetric import ec
import h11
from OpenSSL import SSL, crypto

from .discovery_contract import _unique_object

PORT = 8443
LIMIT = 1024


def identity() -> list[str]:
    """Generate one key per attempt. No site or HA identifiers in the leaf."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Manager")])
    now = datetime.now(UTC)
    cert = (x509.CertificateBuilder().issuer_name(name).subject_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=3650)).sign(key, hashes.SHA256()))
    return [key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8,
                              ser.NoEncryption()).decode(),
            cert.public_bytes(ser.Encoding.PEM).decode()]


def _fingerprint(leaf: x509.Certificate) -> str:
    key = leaf.public_key()
    if not (isinstance(key, ec.EllipticCurvePublicKey)
            and isinstance(key.curve, ec.SECP256R1)
            and isinstance(leaf.signature_hash_algorithm, hashes.SHA256)
            and leaf.not_valid_before_utc <= datetime.now(UTC) <= leaf.not_valid_after_utc):
        raise ValueError("Invalid leaf")
    leaf.verify_directly_issued_by(leaf)
    return hashlib.sha256(key.public_bytes(
        ser.Encoding.DER, ser.PublicFormat.SubjectPublicKeyInfo
    )).hexdigest()


def validate_pair(pair: list[str]) -> None:
    leaf = x509.load_pem_x509_certificate(pair[1].encode())
    _fingerprint(leaf)
    key = ser.load_pem_private_key(pair[0].encode(), None)
    if key.public_key() != leaf.public_key():
        raise ValueError("Invalid identity")


def _context(pair: list[str], pin: str | None) -> SSL.Context:
    def verify(conn: SSL.Connection, cert: crypto.X509, error: int, depth: int, valid: bool) -> bool:
        # Only a self-signed leaf is allowed. Verify its signature explicitly.
        if depth or error not in (0, 18) or cert is None:
            return False
        try:
            seen = _fingerprint(cert.to_cryptography())
            return pin is None or hmac.compare_digest(seen, pin)
        except Exception:
            return False

    ctx = SSL.Context(SSL.TLS_METHOD)
    ctx.set_min_proto_version(SSL.TLS1_3_VERSION)
    ctx.set_max_proto_version(SSL.TLS1_3_VERSION)
    ctx.set_options(SSL.OP_NO_TICKET)
    ctx.set_session_cache_mode(SSL.SESS_CACHE_OFF)
    ctx.set_verify(SSL.VERIFY_PEER, verify)
    ctx.use_certificate(x509.load_pem_x509_certificate(pair[1].encode()))
    ctx.use_privatekey(ser.load_pem_private_key(pair[0].encode(), None))
    ctx.check_privatekey()
    return ctx


def _exchange(sock: socket.socket, conn: SSL.Connection, address: str, route: str,
              payload: bytes, pin: str | None, reuse=False, transfer=None) -> tuple[int, dict, str]:
    deadline = time.monotonic() + 3

    def io(fn: Callable, *args):
        while time.monotonic() < deadline:
            try:
                return fn(*args)
            except SSL.WantReadError:
                readers, writers = [sock], []
            except SSL.WantWriteError:
                readers, writers = [], [sock]
            select.select(readers, writers, [], max(0, deadline - time.monotonic()))
        raise TimeoutError()

    if not reuse:
        io(conn.do_handshake)
    chain = conn.get_peer_cert_chain()
    if not chain or len(chain) != 1:
        raise ValueError("Unexpected certificate chain")
    seen = _fingerprint(chain[0].to_cryptography())
    if pin is not None and not hmac.compare_digest(seen, pin):
        raise PermissionError()
    http = h11.Connection(h11.CLIENT, max_incomplete_event_size=2048)
    headers = [(b"Content-Length", str(len(payload)).encode()), (b"Connection", b"keep-alive" if route == "sync" or transfer else b"close"),
               (b"Content-Type", b"application/json"), (b"Host", f"{address}:{PORT}".encode())]
    first = h11.Request(method="POST" if payload else "GET", target="/v1/" + route, headers=headers)
    for event in (first, h11.Data(data=payload), h11.EndOfMessage()):
        data = http.send(event)
        while data:
            data = data[io(conn.send, data):]
    response = bytearray()
    status = None
    while True:
        event = http.next_event()
        if event is h11.NEED_DATA:
            chunk = io(conn.recv, 1024)
            if not chunk:
                raise EOFError()
            http.receive_data(chunk)
        elif isinstance(event, h11.Response):
            fields = dict(event.headers)
            if (b"transfer-encoding" in fields or b"content-encoding" in fields
                    or fields.get(b"content-type") != b"application/json"
                    or int(fields.get(b"content-length", -1)) not in range(LIMIT + 1)
                    or len(fields) != len(event.headers)):
                raise ValueError("Invalid framing")
            status = event.status_code
        elif isinstance(event, h11.Data):
            response.extend(event.data)
            if len(response) > LIMIT:
                raise ValueError("Body too large")
        elif isinstance(event, h11.EndOfMessage) and status is not None:
            result = json.loads(response.decode(), object_pairs_hook=_unique_object)
            if not isinstance(result, dict):
                raise ValueError("Invalid response")
            if transfer and status == 200 and result == {"ready": True}:
                image, authorize = transfer
                authorize()
                deadline = time.monotonic() + 210
                for offset in range(0, len(image), 16384):
                    part = image[offset:offset+16384]
                    if (offset and offset % 262144 == 0) or offset+len(part) == len(image):
                        authorize()
                    while part:
                        sent = io(conn.send, part)
                        if sent <= 0:
                            raise EOFError()
                        part = part[sent:]
                return status, result, seen
            return status, result, seen
        else:
            raise ValueError("Unexpected response")


def request(address: str, pair: list[str], route: str, body: dict | None,
            pin: str | None) -> tuple[int, dict, str]:
    """One request on a new socket. The address comes from validated discovery."""
    config = route in ("config/fw-status", "config/status", "config/begin", "config/chunk", "config/commit", "config/abort",
                       "config/ui-status", "config/ui-begin", "config/ui-chunk",
                       "config/ui-commit", "config/ui-abort", "config/pub-status", "config/pub-begin",
                       "config/pub-chunk", "config/pub-abort", "config/pub-commit",
                       "config/pub-confirm", "config/pub-revert")
    if not config and route not in ("capabilities", "status", "claim", "release", "diagnostics"):
        raise ValueError("Unknown route")
    if route != "capabilities" and not pin:
        raise PermissionError()
    payload = b"" if body is None else json.dumps(body).encode()
    if (config or route in ("claim", "release")) != bool(payload) or len(payload) > LIMIT:
        raise ValueError("Invalid payload")
    ctx = _context(pair, pin)
    with socket.create_connection((str(IPv4Address(address)), PORT), timeout=3) as sock:
        sock.setblocking(False)
        conn = SSL.Connection(ctx, sock)
        conn.set_connect_state()
        return _exchange(sock, conn, address, route, payload, pin)


def push_firmware(address, pair, pin, manifest, image, authorize):
    if not pin or not 256 <= len(image) <= 4194304:
        raise ValueError("Invalid transfer")
    payload = json.dumps({"manifest": manifest}, separators=(",", ":")).encode()
    if len(payload) > LIMIT:
        raise ValueError("Invalid firmware manifest")
    ctx = _context(pair, pin)
    with socket.create_connection((str(IPv4Address(address)), PORT), timeout=4) as sock:
        sock.setblocking(False)
        conn = SSL.Connection(ctx, sock)
        conn.set_connect_state()
        status, result, _ = _exchange(sock, conn, address, "config/fw-begin", payload,
                                      pin, transfer=(image, authorize))
        if status != 200 or result != {"ready": True}:
            raise ValueError("Firmware refused")
        # Allow the device to finish the flash operation before closing TLS.
        deadline = time.monotonic()+65
        while time.monotonic() < deadline:
            try:
                if not conn.recv(1024):
                    break
            except SSL.WantReadError:
                select.select([sock], [], [], 1)
            except SSL.ZeroReturnError:
                break


class LivePeer:
    """One sequential, pinned TLS channel. Only polled in an executor."""

    def __init__(self, scope, address, pair, pin):
        self.scope, self.address, self.pair, self.pin = scope, address, pair, pin
        self.sock = None
        self.count = 0
        self.closed = False

    def poll(self, payload):
        if self.closed or not self.pin or not 0 < len(payload) <= LIMIT:
            raise ValueError("Invalid live exchange")
        if not self.sock:
            ctx = _context(self.pair, self.pin)
            self.sock = socket.create_connection((str(IPv4Address(self.address)), PORT), timeout=3)
            if self.closed:
                self.sock.close()
                raise ConnectionError()
            self.sock.setblocking(False)
            self.conn = SSL.Connection(ctx, self.sock)
            self.conn.set_connect_state()
        code, msg, seen = _exchange(self.sock, self.conn, self.address, "sync", payload,
                                    self.pin, reuse=self.count > 0)
        if code != 200 or seen != self.pin:
            raise PermissionError()
        self.count += 1
        return msg

    def close(self):
        self.closed = True
        if self.sock:
            self.sock.close()
