"""Wiring for running `podcast-library` outside our agents.

    python -m mcp_server                 # stdio, for local MCP clients
    MCP_TOKEN=... python -m mcp_server --http --port 3100

Over HTTP every request needs `Authorization: Bearer $MCP_TOKEN`; there is no anonymous mode.
"""

from __future__ import annotations

import hmac
import os

from dotenv import load_dotenv
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from db.session import get_sessionmaker
from mcp_server.server import build_server
from tools.library import Library
from tools.search_index import PineconeSearchIndex


def default_library() -> Library:
    return Library(get_sessionmaker(), PineconeSearchIndex())


class BearerTokenMiddleware:
    def __init__(self, app: ASGIApp, token: str) -> None:
        if not token:
            raise ValueError("MCP_TOKEN must be set to serve MCP over HTTP")
        self.app = app
        self.expected = f"Bearer {token}".encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            supplied = dict(scope.get("headers") or []).get(b"authorization", b"")
            if not hmac.compare_digest(supplied, self.expected):
                await JSONResponse({"error": "unauthorized"}, status_code=401)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def http_app(library: Library | None = None, token: str | None = None) -> ASGIApp:
    server = build_server(library or default_library())
    return BearerTokenMiddleware(server.http_app(path="/mcp"), token or os.getenv("MCP_TOKEN", ""))


def main() -> None:
    import argparse

    import uvicorn

    parser = argparse.ArgumentParser(description="Serve the podcast-library MCP server")
    parser.add_argument("--http", action="store_true", help="streamable HTTP instead of stdio")
    parser.add_argument("--port", type=int, default=3100)
    args = parser.parse_args()
    load_dotenv()
    if args.http:
        uvicorn.run(http_app(), host="127.0.0.1", port=args.port)
    else:
        build_server(default_library()).run()
