from __future__ import annotations

import socket
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from netcheck.classify import is_web_scheme
from netcheck.i18n import msg
from netcheck.models import CheckResult, RunContext


def probe_target(host: str, via: str, timeout: float, proxy_url: str | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {
        "target": host,
        "via": via,
        "dns_ms": None,
        "tcp_ms": None,
        "https_status": None,
        "error": "",
    }
    if via == "proxy" and not proxy_url:
        row["error"] = "no-proxy"
        return row
    started = time.perf_counter()
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        row["dns_ms"] = round((time.perf_counter() - started) * 1000, 1)
    except OSError as exc:
        row["error"] = type(exc).__name__
        return row
    address = ""
    if infos:
        address = str(infos[0][4][0])
    tcp_started = time.perf_counter()
    try:
        with socket.create_connection((address or host, 443), timeout=timeout):
            row["tcp_ms"] = round((time.perf_counter() - tcp_started) * 1000, 1)
    except OSError as exc:
        row["error"] = type(exc).__name__
    if via == "proxy":
        row["https_status"], https_error = _https_via_proxy(host, timeout, proxy_url or "")
    else:
        row["https_status"], https_error = _https_direct(host, timeout)
    if https_error and not row["error"]:
        row["error"] = https_error
    return row


def _https_direct(host: str, timeout: float) -> tuple[int | None, str]:
    try:
        import requests

        session = requests.Session()
        session.trust_env = False
        response = session.get(f"https://{host}/", timeout=timeout, allow_redirects=False, proxies={})
        return response.status_code, ""
    except Exception as exc:
        return None, type(exc).__name__


def _https_via_proxy(host: str, timeout: float, proxy_url: str) -> tuple[int | None, str]:
    if not is_web_scheme(proxy_url):
        return None, "socks-not-probed"
    try:
        import requests

        session = requests.Session()
        session.trust_env = False
        response = session.get(
            f"https://{host}/",
            timeout=timeout,
            allow_redirects=False,
            proxies={"http": proxy_url, "https": proxy_url},
        )
        return response.status_code, ""
    except Exception as exc:
        return None, type(exc).__name__


def summarize_connectivity(probes: list[dict[str, Any]], proxy_active: bool, lang: str) -> CheckResult:
    def ok_count(via: str) -> tuple[int, int]:
        rows = [item for item in probes if item["via"] == via and item.get("error") != "no-proxy"]
        good = [item for item in rows if item.get("https_status")]
        return len(good), len(rows)

    direct_ok, direct_total = ok_count("direct")
    proxy_ok, proxy_total = ok_count("proxy")
    active_ok, active_total = (proxy_ok, proxy_total) if proxy_active else (direct_ok, direct_total)
    ai_hosts = {"api.openai.com", "chatgpt.com", "claude.ai", "api.anthropic.com"}
    active_rows = [item for item in probes if item["via"] == ("proxy" if proxy_active else "direct")]
    ai_bad = [item["target"] for item in active_rows if item["target"] in ai_hosts and not item.get("https_status")]
    if active_total and active_ok == 0:
        status = "fail"
    elif ai_bad or (active_total and active_ok < active_total):
        status = "warn"
    elif active_total:
        status = "ok"
    else:
        status = "skip"
    detail = msg(
        lang,
        f"直连 HTTPS 成功 {direct_ok}/{direct_total}；经代理 HTTPS 成功 {proxy_ok}/{proxy_total}。",
        f"Direct HTTPS succeeded for {direct_ok}/{direct_total}; via proxy {proxy_ok}/{proxy_total}.",
    )
    if ai_bad:
        suggestion = msg(
            lang,
            "部分 AI 域名没有返回 HTTPS 状态。检查代理分流、DNS 和这些域名是否被当前出口放行：" + "、".join(ai_bad) + "。",
            "Some AI domains returned no HTTPS status. Check proxy rules, DNS, and whether this exit allows: " + ", ".join(ai_bad) + ".",
        )
    elif status == "fail":
        suggestion = msg(
            lang,
            "当前路径上的目标都连不上。先确认代理进程、系统时间和防火墙，再重试。",
            "None of the targets connected on the active path. Check the proxy process, clock, and firewall, then retry.",
        )
    else:
        suggestion = msg(lang, "主要目标可以完成 DNS、TCP 443 和 HTTPS 握手。", "The main targets completed DNS, TCP 443, and HTTPS.")
    return CheckResult(
        name="connectivity",
        status=status,  # type: ignore[arg-type]
        detail=detail,
        suggestion=suggestion,
        data={"probes": probes},
    )


def run(ctx: RunContext) -> CheckResult:
    jobs: list[tuple[str, str]] = [(target, "direct") for target in ctx.targets]
    if ctx.proxy_enabled and ctx.proxy_url:
        jobs.extend((target, "proxy") for target in ctx.targets)
    probes: list[dict[str, Any]] = []
    workers = min(6, max(1, len(jobs)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [
            pool.submit(probe_target, host, via, ctx.timeout, ctx.proxy_url if via == "proxy" else None)
            for host, via in jobs
        ]
        for future in as_completed(futures):
            try:
                probes.append(future.result())
            except Exception as exc:
                probes.append(
                    {
                        "target": "?",
                        "via": "?",
                        "dns_ms": None,
                        "tcp_ms": None,
                        "https_status": None,
                        "error": type(exc).__name__,
                    }
                )
    probes.sort(key=lambda item: (ctx.targets.index(item["target"]) if item["target"] in ctx.targets else 99, item["via"]))
    return summarize_connectivity(probes, ctx.proxy_enabled, ctx.lang)
