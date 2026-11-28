from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

from netcheck import __version__
from netcheck.classify import watch_changes
from netcheck.i18n import msg
from netcheck.models import DEFAULT_TARGETS, RunContext
from netcheck.redact import redact_value
from netcheck.render.html import render_html
from netcheck.render.terminal import render_terminal, render_watch_changes
from netcheck.runner import run_checks, verdict_of
from netcheck.schema_report import build_product_report

_HOST = __import__("re").compile(r"^[A-Za-z0-9.-]{1,253}$")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="netcheck",
        description="Read-only network environment health check. It does not change proxy, DNS, or system settings.",
    )
    parser.add_argument("--lang", choices=("zh", "en"), default="zh")
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    parser.add_argument("--html", metavar="PATH", help="write a standalone HTML report")
    parser.add_argument("--schema-report", metavar="PATH", help="write a product-schema JSON report")
    parser.add_argument("--redact", action="store_true", help="mask IP addresses and usernames in paths")
    parser.add_argument("--watch", type=int, metavar="N", help="repeat every N seconds; N is raised to at least 5")
    parser.add_argument("--trace", action="store_true", help="append a read-only traceroute")
    parser.add_argument("--trace-target")
    parser.add_argument("--targets", default=",".join(DEFAULT_TARGETS), help="comma-separated hostnames")
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--version", action="version", version=f"netcheck {__version__}")
    return parser


def context_from_args(args: argparse.Namespace) -> RunContext:
    targets = [item.strip() for item in str(args.targets).split(",") if item.strip()]
    if not targets or any(not _HOST.match(item) for item in targets):
        raise SystemExit("targets must be plain hostnames")
    if args.trace_target and not _HOST.match(args.trace_target):
        raise SystemExit("trace target must be a plain hostname")
    if args.timeout <= 0:
        raise SystemExit("timeout must be positive")
    return RunContext(
        lang=args.lang,
        timeout=args.timeout,
        redact=bool(args.redact),
        targets=targets,
        trace=bool(args.trace),
        trace_target=args.trace_target,
    )


def snapshot(ctx: RunContext) -> dict:
    data = {
        "direct_ipv4": ctx.direct_ipv4,
        "direct_ipv6": ctx.direct_ipv6,
        "proxy_ipv4": ctx.proxy_ipv4,
        "proxy_ipv6": ctx.proxy_ipv6,
        "proxy_display": ctx.proxy_display,
        "proxy_enabled": ctx.proxy_enabled,
        "dns_servers": list(ctx.dns_servers),
        "dns_egress_ips": list(ctx.dns_egress_ips),
    }
    return redact_value(data) if ctx.redact else data


_REPORT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}")


def report_file(raw: str) -> Path:
    name = raw.strip()
    if _REPORT_NAME.fullmatch(name) is None or name in {".", ".."} or ".." in name:
        raise SystemExit("report path must be a plain file name in the current directory")
    destination = Path.cwd().joinpath(name).resolve()
    if destination.parent != Path.cwd().resolve():
        raise SystemExit("report path must stay in the current directory")
    return destination


def emit(ctx: RunContext, results: list, *, as_json: bool, html_path: str | None, schema_path: str | None) -> str:
    verdict = verdict_of(results)
    if html_path:
        report_file(html_path).write_text(render_html(results, lang=ctx.lang), encoding="utf-8")
    if schema_path:
        report_file(schema_path).write_text(
            json.dumps(build_product_report(ctx, results), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    if as_json:
        payload = {
            "tool": "netcheck",
            "version": __version__,
            "readOnly": True,
            "verdict": verdict,
            "checks": [item.to_dict() for item in results],
        }
        json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
    else:
        render_terminal(results, lang=ctx.lang)
    return verdict


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        ctx = context_from_args(args)
    except SystemExit as exc:
        print(exc, file=sys.stderr)
        return 2
    interval = None
    if args.watch is not None:
        if args.watch <= 0:
            print(msg(args.lang, "watch 间隔必须大于 0。", "watch interval must be positive."), file=sys.stderr)
            return 2
        interval = max(args.watch, 5)
        if interval != args.watch:
            print(
                msg(
                    args.lang,
                    f"为避免频繁访问公共查询接口，间隔已从 {args.watch} 秒调整为 {interval} 秒。",
                    f"Interval raised from {args.watch}s to {interval}s to avoid hammering public lookup APIs.",
                )
            )
    previous = None
    while True:
        results = run_checks(ctx)
        current = snapshot(ctx)
        try:
            if previous is None:
                verdict = emit(ctx, results, as_json=args.json, html_path=args.html, schema_path=args.schema_report)
            else:
                changes = watch_changes(previous, current)
                if args.json:
                    if changes:
                        json.dump({"changed": changes, "snapshot": current}, sys.stdout, ensure_ascii=False)
                        sys.stdout.write("\n")
                else:
                    render_watch_changes(changes, current, lang=ctx.lang)
                verdict = verdict_of(results)
        except SystemExit as exc:
            print(exc, file=sys.stderr)
            return 2
        previous = current
        if interval is None:
            return 1 if verdict == "fail" else 0
        try:
            time.sleep(interval)
        except KeyboardInterrupt:
            print(msg(ctx.lang, "已停止观察。", "Watch stopped."))
            return 0
        ctx.http = None
