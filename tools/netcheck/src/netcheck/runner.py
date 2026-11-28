from __future__ import annotations

from netcheck.checks import connectivity, consistency, dns, egress, ipv6_leak, local_network, proxy, trace, webrtc
from netcheck.classify import overall_verdict
from netcheck.i18n import msg
from netcheck.models import CheckResult, RunContext
from netcheck.redact import redact_result

CHECK_FUNCS = [
    local_network.run,
    proxy.run,
    egress.run,
    dns.run,
    consistency.run,
    ipv6_leak.run,
    connectivity.run,
    webrtc.run,
]


def reset_observation(ctx: RunContext) -> None:
    ctx.proxy_url = None
    ctx.proxy_display = None
    ctx.proxy_enabled = False
    ctx.proxy_kind = None
    ctx.virtual_adapters = []
    ctx.direct_ipv4 = None
    ctx.direct_ipv6 = None
    ctx.proxy_ipv4 = None
    ctx.proxy_ipv6 = None
    ctx.direct_country = None
    ctx.proxy_country = None
    ctx.egress_country = None
    ctx.direct_city = None
    ctx.proxy_city = None
    ctx.direct_asn = None
    ctx.proxy_asn = None
    ctx.direct_isp = None
    ctx.proxy_isp = None
    ctx.direct_hosting = None
    ctx.proxy_hosting = None
    ctx.dns_servers = []
    ctx.dns_egress_ips = []
    ctx.dns_countries = []
    ctx.has_global_ipv6 = False


def run_checks(ctx: RunContext, funcs: list | None = None) -> list[CheckResult]:
    if funcs is None:
        reset_observation(ctx)
    results: list[CheckResult] = []
    for func in funcs or CHECK_FUNCS:
        name = getattr(func, "__module__", "check").rsplit(".", 1)[-1]
        try:
            result = func(ctx)
        except Exception as exc:
            result = CheckResult(
                name=name,
                status="fail",
                detail=msg(
                    ctx.lang,
                    f"{name} 没有完成（{type(exc).__name__}）。其他检查会继续。",
                    f"{name} did not finish ({type(exc).__name__}). The other checks continue.",
                ),
                suggestion=msg(ctx.lang, "可以单独重试。这次失败不会中断整份报告。", "Retry this check later. It does not stop the report."),
            )
        if not isinstance(result, CheckResult):
            result = CheckResult(
                name=name,
                status="fail",
                detail=msg(ctx.lang, f"{name} 返回了无法识别的结果。", f"{name} returned an unusable result."),
                suggestion=msg(ctx.lang, "请把这个错误交给维护者，其他检查结果仍然有效。", "Report this to the maintainer. The other results are still valid."),
            )
        results.append(result)
    if ctx.trace:
        try:
            results.append(trace.run(ctx))
        except Exception as exc:
            results.append(
                CheckResult(
                    name="trace",
                    status="fail",
                    detail=msg(ctx.lang, f"路由跟踪失败：{type(exc).__name__}", f"Traceroute failed: {type(exc).__name__}"),
                    suggestion=msg(ctx.lang, "确认系统有 traceroute 或 tracert。", "Confirm traceroute or tracert is installed."),
                )
            )
    if ctx.redact:
        results = [redact_result(item) for item in results]
    return results


def verdict_of(results: list[CheckResult]) -> str:
    counted = [item.status for item in results if item.name != "webrtc"]
    return overall_verdict(counted)
