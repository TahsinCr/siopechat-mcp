"""CLI entry point for siopechat-mcp (stdio and streamable-http transports)."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from collections.abc import Sequence

from .server import create_server


def _configure_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
        force=True,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="siopechat-mcp",
        description="Standard MCP server exposing SiopeChat accounts, chats, projects, and search.",
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
        help="MCP transport protocol (default: stdio)",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Bind address for streamable-http transport (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Port for streamable-http transport (default: 8765)",
    )
    parser.add_argument(
        "--data-dir",
        default=None,
        help="Optional custom SiopeChat data directory (defaults to AppPaths.resolve())",
    )
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="Disable persistent mutations, deletions, and account changes",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable debug logging to stderr",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _configure_logging(verbose=args.verbose)
    server = create_server(data_dir=args.data_dir, read_only=args.read_only)
    if args.transport == "streamable-http":
        asyncio.run(server.run_streamable_http_async(host=args.host, port=args.port))
    else:
        server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
