"""MCP server — registers all tools and manages the Nextcloud client lifecycle."""

from mcp.server.fastmcp import FastMCP
from mcp.types import Tool

from .client import NextcloudClient
from .config import Config
from .permissions import (
    PermissionLevel,
    get_permission_level,
    required_permission,
    set_permission_level,
)
from .state import get_client, get_config, set_state
from .tools import (
    activity,
    announcements,
    app_management,
    calendar,
    circles,
    collectives,
    comments,
    contacts,
    cospend,
    files,
    flows,
    forms,
    groups,
    mail,
    notifications,
    reminders,
    search,
    shares,
    system_tags,
    talk,
    tasks,
    trashbin,
    user_status,
    users,
    versions,
)

__all__ = ["create_server", "get_client", "get_config"]


class _Server(FastMCP):
    async def list_tools(self) -> list[Tool]:
        """List the tools that the permission level allows.

        The others stay registered, so a client that calls one is told which level it needs.
        """
        level = get_permission_level()
        allowed = {t.name for t in self._tool_manager.list_tools() if level.includes(required_permission(t.fn))}
        return [tool for tool in await super().list_tools() if tool.name in allowed]


def _instructions(level: PermissionLevel) -> str | None:
    """Tell the client that there are more tools, or it would report them as impossible."""
    higher = [other.value for other in PermissionLevel if not level.includes(other)]
    if not higher:
        return None
    return (
        f"Only the tools for permission level '{level.value}' are listed. The person who runs this server can enable "
        f"more with NEXTCLOUD_MCP_PERMISSIONS={' or '.join(higher)}."
    )


def create_server(config: Config | None = None) -> FastMCP:
    """Create and configure the MCP server with all tools registered.

    Args:
        config: Optional config override. If None, loads from environment.

    Returns:
        Configured FastMCP instance ready to run.
    """
    if config is None:
        config = Config.from_env()
    config.validate()

    set_state(NextcloudClient(config), config)
    set_permission_level(config.permission_level)

    mcp = _Server(
        "nc-mcp-server",
        instructions=_instructions(config.permission_level),
        stateless_http=True,
        host=config.host,
        port=config.port,
    )

    activity.register(mcp)
    announcements.register(mcp)
    app_management.register(mcp)
    calendar.register(mcp)
    circles.register(mcp)
    collectives.register(mcp)
    comments.register(mcp)
    contacts.register(mcp)
    cospend.register(mcp)
    files.register(mcp)
    flows.register(mcp)
    forms.register(mcp)
    groups.register(mcp)
    mail.register(mcp)
    notifications.register(mcp)
    reminders.register(mcp)
    search.register(mcp)
    shares.register(mcp)
    system_tags.register(mcp)
    talk.register(mcp)
    tasks.register(mcp)
    trashbin.register(mcp)
    user_status.register(mcp)
    versions.register(mcp)
    users.register(mcp)

    return mcp
