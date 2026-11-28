from __future__ import annotations

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from netcheck.i18n import msg, verdict_text
from netcheck.models import CheckResult
from netcheck.runner import verdict_of

ICONS = {"ok": "✅", "warn": "⚠️", "fail": "❌", "skip": "⏭️"}
STYLES = {"ok": "green", "warn": "yellow", "fail": "red", "skip": "cyan"}


def render_terminal(results: list[CheckResult], *, lang: str, console: Console | None = None) -> str:
    out = console or Console()
    verdict = verdict_of(results)
    failed = sum(item.status == "fail" for item in results)
    warnings = sum(item.status == "warn" for item in results)
    table = Table(title=msg(lang, "netcheck 网络环境", "netcheck network environment"), show_lines=False)
    table.add_column(msg(lang, "状态", "Status"), no_wrap=True)
    table.add_column(msg(lang, "项目", "Check"), no_wrap=True)
    table.add_column(msg(lang, "说明", "Detail"))
    table.add_column(msg(lang, "建议", "Suggestion"))
    for item in results:
        table.add_row(
            f"{ICONS.get(item.status, '•')} {item.status}",
            item.name,
            item.detail,
            item.suggestion,
            style=STYLES.get(item.status, "white"),
        )
    out.print(table)
    for item in results:
        probes = item.data.get("probes") if item.name == "connectivity" else None
        if isinstance(probes, list) and probes:
            probe_table = Table(title=msg(lang, "连通性明细", "Connectivity detail"))
            probe_table.add_column(msg(lang, "目标", "Target"))
            probe_table.add_column(msg(lang, "路径", "Path"))
            probe_table.add_column("DNS ms")
            probe_table.add_column("TCP ms")
            probe_table.add_column("HTTPS")
            probe_table.add_column(msg(lang, "结论", "Outcome"))
            probe_table.add_column(msg(lang, "说明", "Note"))
            probe_table.add_column(msg(lang, "错误", "Error"))
            for probe in probes:
                probe_table.add_row(
                    str(probe.get("target", "")),
                    str(probe.get("via", "")),
                    _cell(probe.get("dns_ms")),
                    _cell(probe.get("tcp_ms")),
                    _cell(probe.get("https_status")),
                    _cell(probe.get("outcome")),
                    _cell(probe.get("note")),
                    str(probe.get("error") or ""),
                )
            out.print(probe_table)
        steps = item.data.get("steps") if item.name == "webrtc" else None
        if isinstance(steps, list) and steps:
            out.print(Panel("\n".join(f"{index}. {step}" for index, step in enumerate(steps, 1)), title="WebRTC"))
    summary = verdict_text(lang, verdict, failed, warnings)
    out.print(Panel(summary, title=msg(lang, f"总结：{verdict}", f"Verdict: {verdict}"), style=STYLES.get(verdict, "white")))
    out.print(msg(lang, "只读检查：没有修改代理、DNS 或系统设置。", "Read-only: proxy, DNS, and system settings were not changed."))
    return verdict


def render_watch_changes(changes: list[str], current: dict, *, lang: str, console: Console | None = None) -> None:
    out = console or Console()
    if not changes:
        out.print(msg(lang, "出口 IP、DNS 和代理状态没有变化。", "Egress IP, DNS, and proxy state are unchanged."))
        return
    out.print(msg(lang, "检测到变化：" + "、".join(changes), "Changes: " + ", ".join(changes)))
    out.print(
        msg(
            lang,
            f"直连 IPv4 {current.get('direct_ipv4') or '无'}，代理 IPv4 {current.get('proxy_ipv4') or '无'}，DNS {current.get('dns_servers') or []}，代理 {current.get('proxy_display') or '无'}。",
            f"Direct IPv4 {current.get('direct_ipv4') or 'none'}, proxy IPv4 {current.get('proxy_ipv4') or 'none'}, DNS {current.get('dns_servers') or []}, proxy {current.get('proxy_display') or 'none'}.",
        )
    )


def _cell(value: object) -> str:
    return "-" if value in (None, "") else str(value)
