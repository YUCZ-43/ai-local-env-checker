from __future__ import annotations

import shutil
import sys

from netcheck.i18n import msg
from netcheck.models import CheckResult, RunContext
from netcheck.platform_info import run_command

_SAFE_HOST = __import__("re").compile(r"^[A-Za-z0-9.-]{1,253}$")


def trace_command(target: str) -> list[str] | None:
    if sys.platform == "win32" and shutil.which("tracert"):
        return ["tracert", "-d", "-h", "12", "-w", "1000", target]
    if shutil.which("traceroute"):
        return ["traceroute", "-n", "-w", "1", "-m", "12", target]
    if shutil.which("tracepath"):
        return ["tracepath", "-n", "-m", "12", target]
    return None


def summarize_trace(target: str, output: str, command: list[str] | None, lang: str) -> CheckResult:
    if command is None:
        return CheckResult(
            name="trace",
            status="skip",
            detail=msg(lang, f"系统没有 traceroute/tracert，未跟踪 {target}。", f"traceroute/tracert is unavailable, so {target} was not traced."),
            suggestion=msg(lang, "需要时再安装 traceroute。本工具不会为了跟踪去修改系统。", "Install traceroute later if you need it. This tool will not change the system to do so."),
            data={"target": target, "hops": []},
        )
    lines = [line.rstrip() for line in output.splitlines() if line.strip()]
    hops = lines[:12]
    status = "ok" if hops else "warn"
    detail = msg(
        lang,
        f"到 {target} 的只读路由跟踪，记录了 {len(hops)} 行。",
        f"Read-only traceroute to {target}, captured {len(hops)} lines.",
    )
    suggestion = msg(
        lang,
        "若跟踪在代理网关或某个运营商节点中断，把这一段和出口国家一起交给排查的人。",
        "If the trace stops at the proxy gateway or a carrier hop, share that section with the egress country.",
    )
    return CheckResult(
        name="trace",
        status=status,  # type: ignore[arg-type]
        detail=detail,
        suggestion=suggestion,
        data={"target": target, "command": command, "hops": hops},
    )


def run(ctx: RunContext) -> CheckResult:
    target = ctx.trace_target or (ctx.targets[0] if ctx.targets else "google.com")
    if not _SAFE_HOST.match(target):
        return CheckResult(
            name="trace",
            status="fail",
            detail=msg(ctx.lang, "跟踪目标不是合法主机名。", "The trace target is not a plain hostname."),
            suggestion=msg(ctx.lang, "使用类似 github.com 这样的主机名。", "Use a hostname such as github.com."),
        )
    command = trace_command(target)
    output = run_command(command, max(ctx.timeout, 15)) if command else ""
    return summarize_trace(target, output, command, ctx.lang)
