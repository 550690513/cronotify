"""Command-line interface for cronotify."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .channels import ChannelError
from .config import AppConfig, ConfigError, load_config
from .http_server import run_server
from .scheduler import run_scheduler, send_job


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cronotify",
        description="定时通知服务：按 cron 计划将消息推送到配置的通知渠道",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="配置文件路径 (默认读取当前目录 config.yaml)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="输出调试日志",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="启动常驻调度器，按 cron 计划发送任务")
    run_p.add_argument(
        "--job",
        action="append",
        help="只调度指定任务 (可多次传入，默认全部任务)",
    )

    send_p = sub.add_parser("send", help="立即发送一次通知")
    send_p.add_argument("--job", default=None, help="任务名 (仅配置一条任务时可省略)")
    send_p.add_argument("--message", default=None, help="覆盖任务配置的消息")

    serve_p = sub.add_parser("serve", help="启动 HTTP 服务，通过接口手动触发通知")
    serve_p.add_argument("--host", default="0.0.0.0", help="监听地址 (默认 0.0.0.0)")
    serve_p.add_argument("--port", type=int, default=8000, help="监听端口 (默认 8000)")

    sub.add_parser("jobs", help="列出配置文件中的任务")

    return parser


def _print_jobs(app_config: AppConfig) -> None:
    for job in app_config.jobs:
        print(f"{job.name}\tcron={job.cron!r}\ttimezone={job.timezone}\tchannel={job.channel.type}")


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    try:
        app_config = load_config(args.config)
    except ConfigError as exc:
        print(f"配置错误: {exc}", file=sys.stderr)
        return 2

    if args.command == "jobs":
        _print_jobs(app_config)
        return 0

    if args.command == "run":
        try:
            run_scheduler(app_config, job_names=args.job)
        except ConfigError as exc:
            print(f"配置错误: {exc}", file=sys.stderr)
            return 2
        return 0

    if args.command == "send":
        try:
            job = app_config.resolve_job(args.job)
            send_job(app_config, job.name, message=args.message)
        except ConfigError as exc:
            print(f"配置错误: {exc}", file=sys.stderr)
            return 2
        except ChannelError as exc:
            print(f"发送失败: {exc}", file=sys.stderr)
            return 1
        print("通知发送成功")
        return 0

    if args.command == "serve":
        try:
            run_server(app_config, host=args.host, port=args.port)
        except ConfigError as exc:
            print(f"配置错误: {exc}", file=sys.stderr)
            return 2
        return 0

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
