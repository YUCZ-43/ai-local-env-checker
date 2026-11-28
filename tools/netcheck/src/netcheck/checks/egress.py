from __future__ import annotations

from netcheck.classify import classify_egress
from netcheck.geo import lookup_ip
from netcheck.i18n import msg
from netcheck.models import CheckResult, RunContext


def _proxy_map(url: str | None) -> dict[str, str] | None:
    if not url or not url.lower().startswith(("http://", "https://")):
        return None
    return {"http": url, "https": url}


def _apply(ctx: RunContext, prefix: str, geo: dict[str, object]) -> None:
    ip = geo.get("ip")
    ip_text = str(ip) if ip else None
    country = str(geo["country_code"]) if geo.get("country_code") else None
    city = str(geo["city"]) if geo.get("city") else None
    asn = str(geo["asn"]) if geo.get("asn") else None
    isp = str(geo["isp"]) if geo.get("isp") else None
    hosting = geo.get("hosting") if isinstance(geo.get("hosting"), bool) else None
    if prefix == "direct":
        if ip_text and ":" in ip_text:
            ctx.direct_ipv6 = ip_text
        elif ip_text:
            ctx.direct_ipv4 = ip_text
        ctx.direct_country = country or ctx.direct_country
        ctx.direct_city = city or ctx.direct_city
        ctx.direct_asn = asn or ctx.direct_asn
        ctx.direct_isp = isp or ctx.direct_isp
        if hosting is not None:
            ctx.direct_hosting = hosting
    else:
        if ip_text and ":" in ip_text:
            ctx.proxy_ipv6 = ip_text
        elif ip_text:
            ctx.proxy_ipv4 = ip_text
        ctx.proxy_country = country or ctx.proxy_country
        ctx.proxy_city = city or ctx.proxy_city
        ctx.proxy_asn = asn or ctx.proxy_asn
        ctx.proxy_isp = isp or ctx.proxy_isp
        if hosting is not None:
            ctx.proxy_hosting = hosting


def run(ctx: RunContext) -> CheckResult:
    client = ctx.client()
    direct_v4 = lookup_ip(client, ipv6=False)
    direct_v6 = lookup_ip(client, ipv6=True)
    _apply(ctx, "direct", direct_v4)
    if direct_v6.get("ip"):
        _apply(ctx, "direct", direct_v6)
    proxies = _proxy_map(ctx.proxy_url)
    proxy_v4: dict[str, object] = {}
    proxy_v6: dict[str, object] = {}
    if proxies:
        proxy_v4 = lookup_ip(client, proxies=proxies, ipv6=False)
        proxy_v6 = lookup_ip(client, proxies=proxies, ipv6=True)
        _apply(ctx, "proxy", proxy_v4)
        if proxy_v6.get("ip"):
            _apply(ctx, "proxy", proxy_v6)
    ctx.egress_country = ctx.proxy_country if ctx.proxy_enabled and ctx.proxy_country else ctx.direct_country
    hosting = ctx.proxy_hosting if ctx.proxy_enabled else ctx.direct_hosting
    status = classify_egress(
        direct_ip=ctx.direct_ipv4 or ctx.direct_ipv6,
        proxy_active=ctx.proxy_enabled,
        proxy_ip=ctx.proxy_ipv4 or ctx.proxy_ipv6,
        hosting=hosting,
    )
    detail = msg(
        ctx.lang,
        f"直连 IPv4 {ctx.direct_ipv4 or '无'} / IPv6 {ctx.direct_ipv6 or '无'}（{ctx.direct_country or '?'} {ctx.direct_city or ''} {ctx.direct_asn or ''}）。"
        f"代理出口 IPv4 {ctx.proxy_ipv4 or '无'} / IPv6 {ctx.proxy_ipv6 or '无'}（{ctx.proxy_country or '?'} {ctx.proxy_city or ''} {ctx.proxy_asn or ''}）。"
        f"{_hosting_phrase(ctx.lang, hosting)}",
        f"Direct IPv4 {ctx.direct_ipv4 or 'none'} / IPv6 {ctx.direct_ipv6 or 'none'} ({ctx.direct_country or '?'} {ctx.direct_city or ''} {ctx.direct_asn or ''}). "
        f"Proxy IPv4 {ctx.proxy_ipv4 or 'none'} / IPv6 {ctx.proxy_ipv6 or 'none'} ({ctx.proxy_country or '?'} {ctx.proxy_city or ''} {ctx.proxy_asn or ''}). "
        f"{_hosting_phrase(ctx.lang, hosting)}",
    )
    if status == "fail":
        suggestion = msg(
            ctx.lang,
            "公共 IP 查询都失败了。检查到 ipinfo.io、ip.sb 或 ip-api.com 的网络，然后重试。",
            "Public IP lookups failed. Check access to ipinfo.io, ip.sb, or ip-api.com and retry.",
        )
    elif ctx.proxy_enabled and not (ctx.proxy_ipv4 or ctx.proxy_ipv6):
        suggestion = msg(
            ctx.lang,
            "代理已配置，但通过代理查询出口 IP 失败。确认代理端口支持 HTTP，并且本机可以连上它。",
            "A proxy is configured, but the proxied IP lookup failed. Confirm the port speaks HTTP and is reachable.",
        )
    elif hosting:
        suggestion = msg(
            ctx.lang,
            "出口落在托管或数据中心网段。这通常表示流量已经进入代理或云服务器；若你期望家庭宽带出口，请检查分流。",
            "The egress address is in a hosting or datacenter range. That usually means a proxy or cloud exit; check routing if you expected a residential address.",
        )
    else:
        suggestion = msg(ctx.lang, "已获得出口 IP 和国家信息。", "Egress IP and country were identified.")
    return CheckResult(
        name="egress",
        status=status,  # type: ignore[arg-type]
        detail=" ".join(detail.split()),
        suggestion=suggestion,
        data={
            "direct": {"ipv4": ctx.direct_ipv4, "ipv6": ctx.direct_ipv6, "country": ctx.direct_country, "city": ctx.direct_city, "asn": ctx.direct_asn, "isp": ctx.direct_isp, "hosting": ctx.direct_hosting, "source": direct_v4.get("source")},
            "proxy": {"ipv4": ctx.proxy_ipv4, "ipv6": ctx.proxy_ipv6, "country": ctx.proxy_country, "city": ctx.proxy_city, "asn": ctx.proxy_asn, "isp": ctx.proxy_isp, "hosting": ctx.proxy_hosting, "source": proxy_v4.get("source")},
        },
    )


def _hosting_phrase(lang: str, hosting: bool | None) -> str:
    if hosting is True:
        return msg(lang, "免费接口标记该出口为托管/数据中心。", "A free API marked this egress as hosting/datacenter.")
    if hosting is False:
        return msg(lang, "免费接口未把它标成托管网段。", "A free API did not mark it as hosting.")
    return msg(lang, "当前免费接口没有返回托管标记。", "The free API did not return a hosting flag.")
