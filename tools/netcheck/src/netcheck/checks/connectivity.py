from __future__ import annotations

import socket
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from netcheck.classify import is_web_scheme
from netcheck.i18n import msg
from netcheck.models import CheckResult, RunContext

AUTH_API_HOSTS = {"api.openai.com", "api.anthropic.com"}
API_PROBE_PATHS = {
    "api.openai.com": "/v1/models",
    "api.anthropic.com": "/v1/models",
}
REGION_BLOCK_STATUSES = {403, 451}


def probe_url(host: str) -> str:
    path = API_PROBE_PATHS.get(host, "/")
    return f"https://{host}{path}"


def probe_headers(host: str) -> dict[str, str]:
    """Host and Connection are per request so SNI and Host cannot leak across targets."""
    return {"Host": host, "Connection": "close", "Accept": "application/json"}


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
    return _https_get(probe_url(host), host, timeout, None)


def _https_via_proxy(host: str, timeout: float, proxy_url: str) -> tuple[int | None, str]:
    if not is_web_scheme(proxy_url):
        return None, "socks-not-probed"
    return _https_get(probe_url(host), host, timeout, proxy_url)


def _https_get(url: str, host: str, timeout: float, proxy_url: str | None) -> tuple[int | None, str]:
    try:
        import requests
        from requests.adapters import HTTPAdapter

        session = requests.Session()
        session.trust_env = False
        adapter = HTTPAdapter(pool_connections=1, pool_maxsize=1, max_retries=0)
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        proxies = {"http": proxy_url, "https": proxy_url} if proxy_url else {}
        try:
            response = session.get(
                url,
                timeout=timeout,
                allow_redirects=False,
                proxies=proxies,
                headers=probe_headers(host),
            )
            return response.status_code, ""
        finally:
            session.close()
    except Exception as exc:
        return None, type(exc).__name__


def classify_https_status(target: str, status: int | None, error: str = "") -> str:
    """Classify one HTTPS probe. Network errors stay fail; HTTP responses never do."""
    if error in {"no-proxy", "socks-not-probed"}:
        return "skip"
    if error or status is None:
        return "fail"
    if 200 <= status < 400:
        return "ok"
    if status == 401 and target in AUTH_API_HOSTS:
        return "ok"
    return "warn"


def probe_note(target: str, status: int | None, error: str, lang: str) -> str:
    outcome = classify_https_status(target, status, error)
    if outcome == "fail":
        return error or msg(lang, "没有 HTTPS 响应", "no HTTPS response")
    if outcome != "warn" or status is None:
        return ""
    if status in REGION_BLOCK_STATUSES:
        return msg(
            lang,
            f"可达，但可能被地区限制（HTTP {status}）",
            f"reachable but possibly region-blocked (HTTP {status})",
        )
    return msg(lang, f"意外的 HTTP {status}", f"unexpected HTTP {status}")


def annotate_probe(probe: dict[str, Any], lang: str) -> dict[str, Any]:
    status = probe.get("https_status")
    status_code = status if isinstance(status, int) else None
    error = str(probe.get("error") or "")
    target = str(probe.get("target") or "")
    noted = dict(probe)
    noted["outcome"] = classify_https_status(target, status_code, error)
    noted["note"] = probe_note(target, status_code, error, lang)
    return noted


def summarize_connectivity(probes: list[dict[str, Any]], proxy_active: bool, lang: str) -> CheckResult:
    annotated = [annotate_probe(probe, lang) for probe in probes]

    def rows_for(via: str) -> list[dict[str, Any]]:
        return [item for item in annotated if item.get("via") == via and item.get("outcome") != "skip"]

    direct_rows = rows_for("direct")
    proxy_rows = rows_for("proxy")
    active_rows = proxy_rows if proxy_active else direct_rows
    direct_ok = sum(item["outcome"] == "ok" for item in direct_rows)
    proxy_ok = sum(item["outcome"] == "ok" for item in proxy_rows)
    if any(item["outcome"] == "fail" for item in active_rows):
        status = "fail"
    elif any(item["outcome"] == "warn" for item in active_rows):
        status = "warn"
    elif any(item["outcome"] == "ok" for item in active_rows):
        status = "ok"
    else:
        status = "skip"
    notes = [f"{item['target']}：{item['note']}" for item in active_rows if item.get("note") and item["outcome"] != "fail"]
    fail_notes = [f"{item['target']}：{item['note']}" for item in active_rows if item["outcome"] == "fail"]
    detail = msg(
        lang,
        f"直连 HTTPS 正常 {direct_ok}/{len(direct_rows)}；经代理 HTTPS 正常 {proxy_ok}/{len(proxy_rows)}。",
        f"Direct HTTPS ok {direct_ok}/{len(direct_rows)}; via proxy {proxy_ok}/{len(proxy_rows)}.",
    )
    if notes or fail_notes:
        detail = detail + " " + " ".join(notes + fail_notes)
    region_blocked = [item for item in active_rows if item.get("https_status") in REGION_BLOCK_STATUSES]
    unexpected = [
        item
        for item in active_rows
        if item["outcome"] == "warn" and item.get("https_status") not in REGION_BLOCK_STATUSES
    ]
    if status == "fail":
        suggestion = msg(
            lang,
            "有目标出现网络错误或超时。先确认代理进程、DNS 和防火墙，再重试。",
            "A target timed out or failed in the network. Check the proxy process, DNS, and firewall, then retry.",
        )
    elif region_blocked and unexpected:
        suggestion = msg(
            lang,
            "有地址能连上但返回了地区限制或意外状态码。对照出口国家看 403/451，并核对其他 4xx/5xx。",
            "Some hosts are reachable but returned a region block or another unexpected status. Compare 403/451 with the egress country, and check the other 4xx/5xx codes.",
        )
    elif region_blocked:
        suggestion = msg(
            lang,
            "这些地址能连上，但 HTTP 403/451 常常表示地区限制。确认当前出口国家是否被目标站点接受。",
            "These hosts are reachable, but HTTP 403/451 often means a region block. Check whether the egress country is accepted.",
        )
    elif unexpected:
        suggestion = msg(
            lang,
            "这些地址返回了意外的 HTTP 状态。详情里带有状态码，请和出口国家一起看。",
            "These hosts returned unexpected HTTP statuses. The detail includes the status code; compare it with the egress country.",
        )
    else:
        suggestion = msg(lang, "主要目标可以完成 DNS、TCP 443 和 HTTPS 握手。", "The main targets completed DNS, TCP 443, and HTTPS.")
    return CheckResult(
        name="connectivity",
        status=status,  # type: ignore[arg-type]
        detail=detail,
        suggestion=suggestion,
        data={"probes": annotated},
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
