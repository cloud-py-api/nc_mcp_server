"""CLI entry point for the Nextcloud MCP server."""

import argparse

import uvicorn

from .config import Config
from .http_app import create_http_app
from .server import create_server


def main() -> None:
    parser = argparse.ArgumentParser(description="Nextcloud MCP Server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default="stdio",
        help="Transport mode: stdio (default) or http (to let other machines connect, set "
        "NEXTCLOUD_MCP_HOST=0.0.0.0 and NEXTCLOUD_MCP_HTTP_TOKEN)",
    )
    args = parser.parse_args()

    config = Config.from_env()
    mcp = create_server(config)

    if args.transport == "http":
        try:
            app = create_http_app(mcp, config)
        except ValueError as e:
            parser.error(str(e))
        # Without workers, uvicorn takes their number from WEB_CONCURRENCY and refuses an app object for several
        uvicorn.run(app, host=config.host, port=config.port, log_level="info", workers=1)
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
