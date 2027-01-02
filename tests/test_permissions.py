"""Tests for the permission model."""

from collections.abc import Iterator

import pytest
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session
from mcp.types import TextContent

from nc_mcp_server.config import Config
from nc_mcp_server.permissions import (
    PermissionDeniedError,
    PermissionLevel,
    require_permission,
    set_permission_level,
)
from nc_mcp_server.server import create_server


class TestPermissionLevel:
    def test_read_includes_read(self) -> None:
        assert PermissionLevel.READ.includes(PermissionLevel.READ)

    def test_read_excludes_write(self) -> None:
        assert not PermissionLevel.READ.includes(PermissionLevel.WRITE)

    def test_read_excludes_destructive(self) -> None:
        assert not PermissionLevel.READ.includes(PermissionLevel.DESTRUCTIVE)

    def test_write_includes_read(self) -> None:
        assert PermissionLevel.WRITE.includes(PermissionLevel.READ)

    def test_write_includes_write(self) -> None:
        assert PermissionLevel.WRITE.includes(PermissionLevel.WRITE)

    def test_write_excludes_destructive(self) -> None:
        assert not PermissionLevel.WRITE.includes(PermissionLevel.DESTRUCTIVE)

    def test_destructive_includes_all(self) -> None:
        assert PermissionLevel.DESTRUCTIVE.includes(PermissionLevel.READ)
        assert PermissionLevel.DESTRUCTIVE.includes(PermissionLevel.WRITE)
        assert PermissionLevel.DESTRUCTIVE.includes(PermissionLevel.DESTRUCTIVE)


class TestRequirePermission:
    @pytest.fixture(autouse=True)
    def _reset_level(self) -> None:
        """Reset permission level before each test."""
        set_permission_level(PermissionLevel.READ)

    @pytest.mark.asyncio
    async def test_read_tool_with_read_permission(self) -> None:
        set_permission_level(PermissionLevel.READ)

        @require_permission(PermissionLevel.READ)
        async def read_tool() -> str:
            return "ok"

        assert await read_tool() == "ok"

    @pytest.mark.asyncio
    async def test_write_tool_with_read_permission_raises(self) -> None:
        set_permission_level(PermissionLevel.READ)

        @require_permission(PermissionLevel.WRITE)
        async def write_tool() -> str:
            return "ok"

        with pytest.raises(PermissionDeniedError) as exc_info:
            await write_tool()
        assert "write" in str(exc_info.value)
        assert "NEXTCLOUD_MCP_PERMISSIONS" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_destructive_tool_with_write_permission_raises(self) -> None:
        set_permission_level(PermissionLevel.WRITE)

        @require_permission(PermissionLevel.DESTRUCTIVE)
        async def delete_tool() -> str:
            return "ok"

        with pytest.raises(PermissionDeniedError):
            await delete_tool()

    @pytest.mark.asyncio
    async def test_destructive_tool_with_destructive_permission(self) -> None:
        set_permission_level(PermissionLevel.DESTRUCTIVE)

        @require_permission(PermissionLevel.DESTRUCTIVE)
        async def delete_tool() -> str:
            return "ok"

        assert await delete_tool() == "ok"

    @pytest.mark.asyncio
    async def test_write_tool_with_destructive_permission(self) -> None:
        set_permission_level(PermissionLevel.DESTRUCTIVE)

        @require_permission(PermissionLevel.WRITE)
        async def write_tool() -> str:
            return "ok"

        assert await write_tool() == "ok"


class TestPermissionDeniedError:
    def test_message_includes_tool_name(self) -> None:
        err = PermissionDeniedError("upload_file", PermissionLevel.WRITE, PermissionLevel.READ)
        assert "upload_file" in str(err)

    def test_message_includes_instructions(self) -> None:
        err = PermissionDeniedError("delete_file", PermissionLevel.DESTRUCTIVE, PermissionLevel.READ)
        assert "NEXTCLOUD_MCP_PERMISSIONS=destructive" in str(err)


class TestToolList:
    """What a client sees over the protocol at each permission level."""

    @pytest.fixture(autouse=True)
    def _reset_level(self) -> Iterator[None]:
        yield
        set_permission_level(PermissionLevel.READ)

    @staticmethod
    def _server(level: PermissionLevel) -> FastMCP:
        return create_server(
            Config(nextcloud_url="http://nc.test", user="alice", password="pw", permission_level=level)
        )

    @pytest.mark.parametrize(
        ("level", "listed", "hidden"),
        [
            (PermissionLevel.READ, {"list_directory"}, {"upload_file", "delete_file"}),
            (PermissionLevel.WRITE, {"list_directory", "upload_file"}, {"delete_file"}),
            (PermissionLevel.DESTRUCTIVE, {"list_directory", "upload_file", "delete_file"}, set[str]()),
        ],
    )
    @pytest.mark.asyncio
    async def test_lists_what_the_level_allows(
        self, level: PermissionLevel, listed: set[str], hidden: set[str]
    ) -> None:
        async with create_connected_server_and_client_session(self._server(level)) as client:
            names = {tool.name for tool in (await client.list_tools()).tools}
        assert listed <= names
        assert not hidden & names

    @pytest.mark.asyncio
    async def test_read_level_lists_exactly_the_read_only_tools(self) -> None:
        mcp = self._server(PermissionLevel.READ)
        read_only = {t.name for t in mcp._tool_manager.list_tools() if t.annotations and t.annotations.readOnlyHint}
        assert {tool.name for tool in await mcp.list_tools()} == read_only

    @pytest.mark.asyncio
    async def test_highest_level_lists_everything(self) -> None:
        mcp = self._server(PermissionLevel.DESTRUCTIVE)
        assert [t.name for t in await mcp.list_tools()] == [t.name for t in mcp._tool_manager.list_tools()]

    @pytest.mark.asyncio
    async def test_a_hidden_tool_still_says_what_it_needs(self) -> None:
        async with create_connected_server_and_client_session(self._server(PermissionLevel.READ)) as client:
            result = await client.call_tool("delete_file", {"path": "a.txt"})
        assert result.isError
        [content] = result.content
        assert isinstance(content, TextContent)
        assert "requires 'destructive' permission" in content.text

    @pytest.mark.asyncio
    async def test_a_tool_without_a_level_needs_the_highest(self) -> None:
        mcp = self._server(PermissionLevel.WRITE)

        @mcp.tool()
        async def forgotten() -> str:
            return "ok"

        assert "forgotten" not in {tool.name for tool in await mcp.list_tools()}

    @pytest.mark.parametrize(
        ("level", "more"),
        [(PermissionLevel.READ, "write or destructive"), (PermissionLevel.WRITE, "destructive")],
    )
    @pytest.mark.asyncio
    async def test_client_is_told_about_the_other_tools(self, level: PermissionLevel, more: str) -> None:
        async with create_connected_server_and_client_session(self._server(level)) as client:
            instructions = (await client.initialize()).instructions or ""
        assert f"'{level.value}'" in instructions
        assert instructions.endswith(f"NEXTCLOUD_MCP_PERMISSIONS={more}.")

    def test_nothing_to_tell_at_the_highest_level(self) -> None:
        assert self._server(PermissionLevel.DESTRUCTIVE).instructions is None
