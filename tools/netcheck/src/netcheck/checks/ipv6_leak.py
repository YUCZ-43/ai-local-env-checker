from __future__ import annotations

from netcheck.classify import classify_ipv6_leak
from netcheck.i18n import msg
from netcheck.models import CheckResult, RunContext


def run(ctx: RunContext) -> CheckResult:
    if ctx.virtual_adapters and not ctx.proxy_enabled:
        return CheckResult(
            name="ipv6-leak",
            status="warn",
            detail=msg(
                ctx.lang,
                f"检测到虚拟网卡 {', '.join(ctx.virtual_adapters)}，没有单独的 HTTP 代理。直连 IPv6 出口 {ctx.direct_ipv6 or '无'}。",
                f"Virtual adapters {', '.join(ctx.virtual_adapters)} are active without a separate HTTP proxy. Direct IPv6 exit: {ctx.direct_ipv6 or 'none'}.",
            ),
            suggestion=msg(
                ctx.lang,
                "不修改系统路由就无法证明 IPv6 是否绕过 TUN。请在代理客户端确认 IPv6 已交给该虚拟网卡。",
                "Without changing routes, netcheck cannot prove whether IPv6 bypasses the TUN adapter. Confirm IPv6 is handled by that adapter in the proxy client.",
            ),
            data={"proxy_active": False, "virtual_adapters": ctx.virtual_adapters, "direct_ipv6": ctx.direct_ipv6},
        )
    status = classify_ipv6_leak(
        proxy_active=ctx.proxy_enabled,
        has_global_ipv6=ctx.has_global_ipv6,
        direct_ipv6=ctx.direct_ipv6,
        proxy_ipv6=ctx.proxy_ipv6,
        direct_ipv4=ctx.direct_ipv4,
        proxy_ipv4=ctx.proxy_ipv4,
    )
    tun = bool(ctx.direct_ipv4 and ctx.proxy_ipv4 and ctx.direct_ipv4 == ctx.proxy_ipv4)
    detail = msg(
        ctx.lang,
        f"代理{'已启用' if ctx.proxy_enabled else '未启用'}；IPv4 {'已由同一出口接管' if tun else '直连与代理出口不同'}；"
        f"直连 IPv6 {ctx.direct_ipv6 or '无'}；代理 IPv6 {ctx.proxy_ipv6 or '无'}。",
        f"Proxy {'on' if ctx.proxy_enabled else 'off'}; IPv4 {'uses the same exit as the proxy' if tun else 'direct and proxy exits differ'}; "
        f"direct IPv6 {ctx.direct_ipv6 or 'none'}; proxy IPv6 {ctx.proxy_ipv6 or 'none'}.",
    )
    if status == "skip":
        suggestion = msg(
            ctx.lang,
            "当前没有活动代理。这一项只是说明，不代表 IPv6 有问题。",
            "No active proxy. This item is informational and does not mean IPv6 is a problem.",
        )
    elif status == "fail":
        suggestion = msg(
            ctx.lang,
            "IPv4 已经和代理出口相同，说明 TUN 接管了 IPv4，但 IPv6 仍从另一个出口出去。请在代理客户端接管 IPv6，或暂时关闭本机 IPv6。",
            "IPv4 matches the proxy exit, so TUN has taken over IPv4, but IPv6 leaves through a different exit. Make the proxy client handle IPv6, or disable local IPv6 for now.",
        )
    elif status == "warn":
        suggestion = msg(
            ctx.lang,
            "这是系统代理模式：直连 IPv4 和代理出口不同。系统代理只覆盖遵守代理设置的程序，IPv6 和直连流量会绕过它。",
            "This is system-proxy mode: direct IPv4 differs from the proxy exit. A system proxy only covers apps that honor it; IPv6 and other direct traffic bypass it.",
        )
    else:
        suggestion = msg(ctx.lang, "没有观察到 IPv6 从另一个出口出去。", "No separate IPv6 exit was observed.")
    return CheckResult(
        name="ipv6-leak",
        status=status,  # type: ignore[arg-type]
        detail=detail,
        suggestion=suggestion,
        data={
            "proxy_active": ctx.proxy_enabled,
            "has_global_ipv6": ctx.has_global_ipv6,
        "direct_ipv4": ctx.direct_ipv4,
        "proxy_ipv4": ctx.proxy_ipv4,
        "direct_ipv6": ctx.direct_ipv6,
        "proxy_ipv6": ctx.proxy_ipv6,
        },
    )
