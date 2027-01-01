"""HTTP transport — decides who may use the server's Nextcloud account over the network."""

import hmac
import logging

from mcp.server.fastmcp import FastMCP
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .config import Config

log = logging.getLogger(__name__)

# The hosts for which FastMCP refuses requests addressed to another name (DNS rebinding)
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


class RequireToken:
    """Answers 401 to every HTTP request without the right ``Authorization: Bearer`` token."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self._app = app
        self._token = token.encode()

    def _allowed(self, scope: Scope) -> bool:
        values = Headers(scope=scope).getlist("authorization")
        if len(values) != 1:
            return False
        scheme, _, token = values[0].partition(" ")
        return scheme.lower() == "bearer" and hmac.compare_digest(token.strip().encode(), self._token)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and not self._allowed(scope):
            response = JSONResponse(
                {"error": "Send the server's token as 'Authorization: Bearer <NEXTCLOUD_MCP_HTTP_TOKEN>'."},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return
        await self._app(scope, receive, send)


def create_http_app(mcp: FastMCP, config: Config) -> ASGIApp:
    """Build the Streamable HTTP app; without a token it may only listen on this machine."""
    if config.http_token:
        if not (config.http_token.isascii() and config.http_token.isprintable()):
            raise ValueError("NEXTCLOUD_MCP_HTTP_TOKEN may only contain printable ASCII characters.")
        # A web page does not know the token, and a reverse proxy may pass on its own host name
        mcp.settings.transport_security = None
        return RequireToken(mcp.streamable_http_app(), config.http_token)
    if config.host not in LOOPBACK_HOSTS:
        raise ValueError(
            f"NEXTCLOUD_MCP_HOST={config.host} needs NEXTCLOUD_MCP_HTTP_TOKEN, because everyone who can reach the "
            f"server uses it as '{config.user}'. Set the token to a long random value and have the clients send it "
            "as 'Authorization: Bearer <token>'. Without a token the server only starts on 127.0.0.1, localhost or "
            "::1, where nothing outside this machine or container can connect."
        )
    log.warning(
        "Only clients on this machine can connect or, if the server runs in a container, only clients in the same "
        "container. To let others connect, set NEXTCLOUD_MCP_HOST=0.0.0.0 and NEXTCLOUD_MCP_HTTP_TOKEN. Behind a "
        "reverse proxy always set the token, or its visitors may get in without a login."
    )
    return mcp.streamable_http_app()
