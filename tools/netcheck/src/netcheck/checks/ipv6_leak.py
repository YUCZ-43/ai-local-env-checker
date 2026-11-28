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
    )
    detail = msg(
        ctx.lang,
        f"代理{'已启用' if ctx.proxy_enabled else '未启用'}；本机全局 IPv6 {'有' if ctx.has_global_ipv6 else '无'}；直连 IPv6 出口 {ctx.direct_ipv6 or '无'}；代理 IPv6 出口 {ctx.proxy_ipv6 or '无'}。",
        f"Proxy {'on' if ctx.proxy_enabled else 'off'}; global IPv6 {'present' if ctx.has_global_ipv6 else 'absent'}; direct IPv6 {ctx.direct_ipv6 or 'none'}; proxy IPv6 {ctx.proxy_ipv6 or 'none'}.",
    )
    if status == "skip":
        suggestion = msg(
            ctx.lang,
            "当前没有活动代理，IPv6 绕过检查不适用。启用代理后重新运行。",
            "No active proxy, so the IPv6 bypass check does not apply. Re-run after enabling one.",
        )
    elif status == "fail":
        suggestion = msg(
            ctx.lang,
            "代理开启时仍然能直接拿到 IPv6 出口，说明 IPv6 可能绕过代理。在代理客户端开启 IPv6 劫持，或暂时禁用本机 IPv6。",
            "A direct IPv6 exit still works while the proxy is on, so IPv6 may bypass it. Enable IPv6 hijacking in the proxy client, or disable local IPv6 for now.",
        )
    elif status == "warn":
        suggestion = msg(
            ctx.lang,
            "本机有全局 IPv6，但没能确认它是否绕过代理。建议在代理里打开 IPv6 模式后再测一次。",
            "This machine has global IPv6, but bypass could not be confirmed. Turn on the proxy IPv6 mode and test again.",
        )
    else:
        suggestion = msg(ctx.lang, "没有观察到绕过代理的 IPv6 出口。", "No IPv6 exit bypassing the proxy was observed.")
    return CheckResult(
        name="ipv6-leak",
        status=status,  # type: ignore[arg-type]
        detail=detail,
        suggestion=suggestion,
        data={
            "proxy_active": ctx.proxy_enabled,
            "has_global_ipv6": ctx.has_global_ipv6,
            "direct_ipv6": ctx.direct_ipv6,
            "proxy_ipv6": ctx.proxy_ipv6,
        },
    )
