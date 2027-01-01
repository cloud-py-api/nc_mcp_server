"""Unit tests for access to the HTTP transport."""

import logging
from typing import Any

import pytest
import uvicorn
from mcp.server.fastmcp import FastMCP
from starlette.testclient import TestClient

from nc_mcp_server.__main__ import main
from nc_mcp_server.config import Config
from nc_mcp_server.http_app import LOOPBACK_HOSTS, create_http_app
from nc_mcp_server.server import create_server

TOKEN = "s3cret-token"
RIGHT = [f"Bearer {TOKEN}"]
PASSWORD = "nextcloud-password"
LIST_TOOLS = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}


def _config(**kwargs: Any) -> Config:
    return Config(nextcloud_url="http://nc.invalid", user="alice", password=PASSWORD, is_app_password=True, **kwargs)


def _request(app: Any, authorization: list[str], host: str = "127.0.0.1:8100", method: str = "POST") -> int:
    # A GET that accepts an event stream and is let in would never end
    accept = b"application/json, text/event-stream" if method == "POST" else b"application/json"
    headers = [(b"Accept", accept)]
    headers += [(b"Authorization", value.encode("latin-1")) for value in authorization]
    client: Any = TestClient(app, base_url=f"http://{host}")
    with client:
        return client.request(method, "/mcp", json=LIST_TOOLS, headers=headers).status_code


def _post(config: Config, authorization: list[str], host: str = "127.0.0.1:8100") -> int:
    return _request(create_http_app(create_server(config), config), authorization, host)


class TestToken:
    def test_right_token(self) -> None:
        config = _config(host="0.0.0.0", http_token=TOKEN)
        assert _post(config, RIGHT, "mcp.example.com") == 200
        assert _post(config, [f"bearer {TOKEN}"], "mcp.example.com") == 200

    @pytest.mark.parametrize(
        "authorization",
        [
            [],
            [""],
            ["Bearer"],
            ["Bearer wrong"],
            [f"Bearer {TOKEN}x"],
            [f"Basic {TOKEN}"],
            [TOKEN],
            ["Bearer t\u00f6ken"],
            [f"Bearer {TOKEN}", "Bearer wrong"],
        ],
    )
    def test_anything_else_is_refused(self, authorization: list[str]) -> None:
        assert _post(_config(host="0.0.0.0", http_token=TOKEN), authorization) == 401

    def test_token_is_required_on_loopback_too(self) -> None:
        assert _post(_config(http_token=TOKEN), []) == 401

    @pytest.mark.parametrize("method", ["GET", "HEAD", "DELETE", "OPTIONS"])
    def test_token_is_required_for_other_methods(self, method: str) -> None:
        config = _config(http_token=TOKEN)
        assert _request(create_http_app(create_server(config), config), [], method=method) == 401

    def test_proxy_on_this_machine_may_pass_on_its_host_name(self) -> None:
        assert _post(_config(http_token=TOKEN), RIGHT, "mcp.example.com") == 200

    @pytest.mark.parametrize("token", ["t\u00f6ken", "two\nlines"])
    def test_token_clients_cannot_send_is_refused(self, token: str) -> None:
        config = _config(http_token=token)
        with pytest.raises(ValueError, match="printable ASCII") as e:
            create_http_app(create_server(config), config)
        assert token not in str(e.value)

    def test_repr_hides_the_token(self) -> None:
        assert TOKEN not in repr(_config(http_token=TOKEN))


class TestWithoutToken:
    @pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1"])
    def test_loopback_works(self, host: str) -> None:
        assert _post(_config(host=host), []) == 200

    @pytest.mark.parametrize("host", LOOPBACK_HOSTS)
    def test_loopback_refuses_other_host_names(self, host: str) -> None:
        assert _post(_config(host=host), [], "evil.example") == 421

    @pytest.mark.parametrize("host", LOOPBACK_HOSTS)
    def test_start_says_who_can_connect(self, host: str, caplog: pytest.LogCaptureFixture) -> None:
        with caplog.at_level(logging.WARNING, logger="nc_mcp_server"):
            for config in (_config(host=host, http_token=TOKEN), _config(host=host)):
                create_http_app(create_server(config), config)
        [message] = caplog.messages
        assert "NEXTCLOUD_MCP_HOST=0.0.0.0 and NEXTCLOUD_MCP_HTTP_TOKEN" in message
        assert PASSWORD not in message

    @pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.0.2.10", "127.0.0.1.example.com", ""])
    def test_other_hosts_are_refused(self, host: str) -> None:
        config = _config(host=host)
        with pytest.raises(ValueError, match="NEXTCLOUD_MCP_HTTP_TOKEN"):
            create_http_app(create_server(config), config)


class TestMain:
    @pytest.fixture
    def served(self, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
        calls: list[dict[str, Any]] = []

        def run(app: Any, **kwargs: Any) -> None:
            calls.append({"app": app, **kwargs})

        monkeypatch.setattr(uvicorn, "run", run)
        monkeypatch.setattr("sys.argv", ["nc-mcp-server", "--transport", "http"])
        for name, value in {"URL": "http://nc.invalid", "USER": "alice", "PASSWORD": PASSWORD}.items():
            monkeypatch.setenv(f"NEXTCLOUD_{name}", value)
        for name in ("HOST", "PORT", "HTTP_TOKEN"):
            monkeypatch.delenv(f"NEXTCLOUD_MCP_{name}", raising=False)
        return calls

    def test_listens_on_this_machine_by_default(self, served: list[dict[str, Any]]) -> None:
        main()
        assert [(c["host"], c["port"]) for c in served] == [("127.0.0.1", 8100)]

    def test_does_not_start_open_to_the_network(
        self, served: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("NEXTCLOUD_MCP_HOST", "0.0.0.0")
        with pytest.raises(SystemExit):
            main()
        assert served == []
        error = capsys.readouterr().err
        assert "NEXTCLOUD_MCP_HTTP_TOKEN" in error
        assert "127.0.0.1" in error
        assert PASSWORD not in error

    def test_stdio_does_not_ask_for_a_token(
        self, served: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        transports: list[str] = []

        def run(self: FastMCP, transport: str) -> None:
            transports.append(transport)

        monkeypatch.setattr(FastMCP, "run", run)
        monkeypatch.setattr("sys.argv", ["nc-mcp-server"])
        monkeypatch.setenv("NEXTCLOUD_MCP_HOST", "0.0.0.0")
        main()
        assert transports == ["stdio"]
        assert served == []
        assert caplog.messages == []

    def test_starts_on_the_network_with_a_token(
        self, served: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("NEXTCLOUD_MCP_HOST", " 0.0.0.0 ")
        monkeypatch.setenv("NEXTCLOUD_MCP_PORT", "9000")
        monkeypatch.setenv("NEXTCLOUD_MCP_HTTP_TOKEN", f"{TOKEN}\n")
        main()
        assert [(c["host"], c["port"], c["workers"]) for c in served] == [("0.0.0.0", 9000, 1)]
        # The app can be started once, so the refusal is checked on the same client
        client: Any = TestClient(served[0]["app"], base_url="http://mcp.example.com")
        headers = {"Accept": "application/json, text/event-stream"}
        with client:
            assert client.post("/mcp", json=LIST_TOOLS, headers=headers).status_code == 401
            headers["Authorization"] = f"Bearer {TOKEN}"
            assert client.post("/mcp", json=LIST_TOOLS, headers=headers).status_code == 200
