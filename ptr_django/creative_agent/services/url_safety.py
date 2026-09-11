import http.client
import ipaddress
import socket
import ssl
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit


class UnsafeUrlError(Exception):
    def __init__(self, code="UNSAFE_URL"):
        super().__init__(code)
        self.code = code


SENSITIVE_QUERY_PARTS = {"access_token", "api_key", "auth", "password", "secret", "signature", "token"}
BLOCKED_HOSTS = {"metadata.google.internal", "metadata", "instance-data"}


def sanitized_url(value):
    parts = urlsplit(value)
    query = [
        (key, item)
        for key, item in parse_qsl(parts.query, keep_blank_values=True)
        if key.lower() not in SENSITIVE_QUERY_PARTS
    ]
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", urlencode(query), ""))


def validate_parts(value, *, https_only=False):
    parts = urlsplit(value)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower().rstrip(".")
    try:
        port = parts.port
    except ValueError as exc:
        raise UnsafeUrlError() from exc
    try:
        literal_address = ipaddress.ip_address(host)
    except ValueError:
        literal_address = None
    if (
        scheme not in ({"https"} if https_only else {"http", "https"})
        or not host
        or parts.username
        or parts.password
        or port not in ({None, 443} if https_only else {None, 80, 443})
        or (https_only and literal_address is not None)
        or host in BLOCKED_HOSTS
        or host == "localhost"
        or host.endswith((".localhost", ".local", ".internal", ".test", ".invalid"))
    ):
        raise UnsafeUrlError()
    return parts, host, port or (443 if scheme == "https" else 80)


def resolve_public(value, resolver=socket.getaddrinfo, *, https_only=False):
    parts, host, port = validate_parts(value, https_only=https_only)
    try:
        records = resolver(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise UnsafeUrlError("URL_UNREACHABLE") from exc
    addresses = []
    for record in records:
        raw = record[4][0]
        try:
            address = ipaddress.ip_address(raw)
        except ValueError as exc:
            raise UnsafeUrlError() from exc
        if not address.is_global:
            raise UnsafeUrlError()
        normalized = str(address.ipv4_mapped or address) if isinstance(address, ipaddress.IPv6Address) else str(address)
        if normalized not in addresses:
            addresses.append(normalized)
    if not addresses:
        raise UnsafeUrlError("URL_UNREACHABLE")
    return parts, host, port, addresses


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, ip, port, timeout):
        super().__init__(host, port=port, timeout=timeout, context=ssl.create_default_context())
        self.connect_ip = ip

    def connect(self):
        sock = socket.create_connection((self.connect_ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


@dataclass(frozen=True)
class FetchResult:
    requested_url: str
    final_url: str
    status: int
    content_type: str
    body: bytes


def fetch_public_url(
    value, *, max_bytes=2 * 1024 * 1024, redirects=3, timeout=10, https_only=False
):
    requested = sanitized_url(value)
    current = requested
    for _ in range(redirects + 1):
        parts, host, port, addresses = resolve_public(current, https_only=https_only)
        headers = {
            "Host": host if port in {80, 443} else f"{host}:{port}",
            "User-Agent": "PorturunCreativeAgent/1.0",
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Encoding": "identity",
            "Connection": "close",
        }
        if parts.scheme == "https":
            connection = PinnedHTTPSConnection(host, addresses[0], port, timeout)
        else:
            connection = http.client.HTTPConnection(addresses[0], port=port, timeout=timeout)
        try:
            connection.request("GET", urlunsplit(("", "", parts.path or "/", parts.query, "")), headers=headers)
            response = connection.getresponse()
            if response.status in {301, 302, 303, 307, 308}:
                location = response.getheader("Location", "")
                if not location:
                    raise UnsafeUrlError("URL_UNREACHABLE")
                current = sanitized_url(urljoin(current, location))
                continue
            content_type = response.getheader("Content-Type", "").split(";", 1)[0].lower()
            if content_type not in {"text/html", "application/xhtml+xml"}:
                raise UnsafeUrlError("CONTENT_INSUFFICIENT")
            body = response.read(max_bytes + 1)
            if len(body) > max_bytes:
                raise UnsafeUrlError("CONTENT_TOO_LARGE")
            return FetchResult(requested, sanitized_url(current), response.status, content_type, body)
        except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
            raise UnsafeUrlError("URL_UNREACHABLE") from exc
        finally:
            connection.close()
    raise UnsafeUrlError("TOO_MANY_REDIRECTS")
