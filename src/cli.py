"""CLI entry point for siopechat-mcp (stdio/streamable-http server, init, and policy commands)."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from siopechat_backend import AppPaths

from . import __version__
from .config import PROJECT_DIR_NAME, PolicyManager, resolve_cli_cap, write_init_files
from .server import create_server

_MODE_CHOICES = ("deny", "read-only", "ephemeral", "read-write")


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
        epilog="Subcommands: `siopechat-mcp init [--global]` | `siopechat-mcp policy`",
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
        help="Optional custom SiopeChat root directory (defaults to ~/.siopechat)",
    )
    parser.add_argument(
        "--workspace",
        default=None,
        help="Explicit project workspace root containing `.siopechat/{config,policy}.json`",
    )
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="Enforce strict read-only cap (disables prompting, auth, downloads, and mutations)",
    )
    parser.add_argument(
        "--mode",
        choices=_MODE_CHOICES,
        default=None,
        help="Global access cap (`deny`, `read-only`, `ephemeral`, or `read-write`)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable debug logging to stderr",
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def _build_init_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="siopechat-mcp init",
        description="Create `.siopechat/config.json` and `.siopechat/policy.json` (or global `~/.siopechat/config/` equivalents).",
    )
    parser.add_argument(
        "--global",
        dest="global_scope",
        action="store_true",
        help="Initialize global `mcp-config.json` and `mcp-policy.json` instead of workspace `.siopechat/`",
    )
    parser.add_argument(
        "--workspace", default=None, help="Target workspace directory (default: cwd)"
    )
    parser.add_argument("--data-dir", default=None, help="Optional custom SiopeChat root directory")
    parser.add_argument(
        "--mode",
        choices=_MODE_CHOICES,
        default=None,
        help="Initial default mode for policy.json (defaults to global policy or read-write)",
    )
    parser.add_argument(
        "--force", action="store_true", help="Overwrite existing config/policy files"
    )
    return parser


def _build_policy_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="siopechat-mcp policy",
        description="Show effective merged MCP policy and config for the active workspace.",
    )
    parser.add_argument("--workspace", default=None, help="Target workspace directory")
    parser.add_argument("--data-dir", default=None, help="Optional custom SiopeChat root directory")
    parser.add_argument("--read-only", action="store_true", help="Preview with `--read-only` cap")
    parser.add_argument(
        "--mode", choices=_MODE_CHOICES, default=None, help="Preview with `--mode` cap"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arg_list = list(sys.argv[1:] if argv is None else argv)
    if arg_list[:1] == ["init"]:
        init_args = _build_init_parser().parse_args(arg_list[1:])
        global_cfg_dir = AppPaths.resolve(init_args.data_dir).config_dir
        if init_args.global_scope:
            target_dir = global_cfg_dir
        else:
            ws = (
                Path(init_args.workspace).expanduser().resolve()
                if init_args.workspace
                else Path.cwd().resolve()
            )
            target_dir = ws / PROJECT_DIR_NAME
        res = write_init_files(
            target_dir=target_dir,
            global_scope=init_args.global_scope,
            mode=init_args.mode,
            source_config_dir=None if init_args.global_scope else global_cfg_dir,
            force=init_args.force,
        )
        print(
            json.dumps(
                {"scope": "global" if init_args.global_scope else "workspace", "files": res},
                indent=2,
            )
        )
        return 0

    if arg_list[:1] == ["policy"]:
        pol_args = _build_policy_parser().parse_args(arg_list[1:])
        cli_cap = resolve_cli_cap(read_only=pol_args.read_only, mode=pol_args.mode)
        ws = Path(pol_args.workspace).expanduser().resolve() if pol_args.workspace else None
        pm = PolicyManager(
            config_dir=AppPaths.resolve(pol_args.data_dir).config_dir,
            cli_cap=cli_cap,
            fixed_workspace=ws,
        )
        rt = pm.get(ws)
        print(
            json.dumps(
                {"policy": rt.policy.to_summary(), "config": rt.config.to_summary()}, indent=2
            )
        )
        return 0

    parser = build_parser()
    args = parser.parse_args(arg_list)
    _configure_logging(verbose=args.verbose)
    server = create_server(
        data_dir=args.data_dir,
        read_only=args.read_only,
        mode=args.mode,
        workspace=args.workspace,
    )
    if args.transport == "streamable-http":
        asyncio.run(server.run_streamable_http_async(host=args.host, port=args.port))
    else:
        server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
