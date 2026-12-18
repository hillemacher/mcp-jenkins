"""Host and Origin checks for the Streamable HTTP boundary."""

import ipaddress
import re
from urllib.parse import urlsplit

from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send


def authority(value: str) -> tuple[str, int | None]:
    if not value or any(c.isspace() for c in value) or any(c in value for c in '/?#@,\\'):
        msg = 'Invalid host'
        raise ValueError(msg)
    try:
        parsed = urlsplit('//' + value)
        host, port = parsed.hostname, parsed.port
        if not host or parsed.netloc.endswith(':'):
            msg = 'Invalid host'
            raise ValueError(msg)
        if ':' in host:
            ipaddress.IPv6Address(host)
            if not re.fullmatch(r'\[[0-9a-fA-F:.]+\](?::[0-9]+)?', value):
                msg = 'Invalid host'
                raise ValueError(msg)
        elif not re.fullmatch(r'[a-zA-Z0-9.-]+', host):
            msg = 'Invalid host'
            raise ValueError(msg)
    except ValueError as exc:
        msg = 'Invalid host'
        raise ValueError(msg) from exc
    return host.lower(), port


def origin(value: str) -> tuple[str, str, int]:
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in ('http', 'https')
            or not parsed.netloc
            or parsed.path
            or '?' in value
            or '#' in value
            or any(c.isspace() or ord(c) < 32 for c in value)
        ):
            msg = 'Invalid origin'
            raise ValueError(msg)
        host, port = authority(parsed.netloc)
        return parsed.scheme, host, port if port is not None else (443 if parsed.scheme == 'https' else 80)
    except ValueError as exc:
        msg = 'Invalid origin'
        raise ValueError(msg) from exc


class TransportSecurityMiddleware:
    def __init__(
        self, app: ASGIApp, *, allowed_hosts: tuple[str, ...] | None = None, allowed_origins: tuple[str, ...] = ()
    ) -> None:
        self.app = app
        self.hosts = None if allowed_hosts is None else {authority(value) for value in allowed_hosts}
        self.origins = {origin(value) for value in allowed_origins}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        headers = scope.get('headers', [])
        hosts = [v.decode('latin-1') for k, v in headers if k.lower() == b'host']
        origins = [v.decode('latin-1') for k, v in headers if k.lower() == b'origin']
        try:
            if len(hosts) != 1:
                msg = 'Invalid host'
                raise ValueError(msg)
            host = authority(hosts[0])
            if self.hosts is None:
                if host[0] not in ('localhost', '127.0.0.1', '::1'):
                    msg = 'Invalid host'
                    raise ValueError(msg)
            elif host not in self.hosts:
                msg = 'Invalid host'
                raise ValueError(msg)
            if len(origins) > 1 or (origins and origin(origins[0]) not in self.origins):
                msg = 'Invalid origin'
                raise ValueError(msg)
        except ValueError:
            await PlainTextResponse('Forbidden', status_code=403)(scope, receive, send)
            return
        await self.app(scope, receive, send)
