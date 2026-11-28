from __future__ import annotations

import sys

from netcheck.classify import classify_dns_mismatch
from netcheck.dnsproto import QTYPE_A, QTYPE_TXT, query_dns
from netcheck.geo import is_public_ip, lookup_ip
from netcheck.i18n import msg
from netcheck.models import CheckResult, RunContext
from netcheck.parsers import dns_servers_from_windows_interfaces, parse_resolv_conf
from netcheck.platform_info import read_text, read_windows_dns_interfaces


def system_dns_servers() -> list[str]:
    if sys.platform == "win32":
        return dns_servers_from_windows_interfaces(read_windows_dns_interfaces())
    servers = parse_resolv_conf(read_text("/etc/resolv.conf"))
    if sys.platform == "darwin" and not servers:
        from netcheck.platform_info import run_command

        text = run_command(["scutil", "--dns"], 5)
        for line in text.splitlines():
            if "nameserver" in line.lower():
                parts = line.split()
                if parts and parts[-1] not in servers:
                    servers.append(parts[-1])
    return servers


def resolver_identities(servers: list[str], timeout: float) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    for server in servers[:3]:
        if server.startswith("fe80:") or server == "127.0.0.1":
            # 127.0.0.1 is often a local stub and is still worth querying.
            pass
        item: dict[str, object] = {"server": server, "google": None, "akamai": None}
        try:
            google = query_dns(server, "o-o.myaddr.l.google.com", QTYPE_TXT, timeout)
            item["google"] = next((str(record["value"]) for record in google if record.get("type") == QTYPE_TXT), None)
        except Exception:
            item["google"] = None
        try:
            akamai = query_dns(server, "whoami.akamai.net", QTYPE_A, timeout)
            item["akamai"] = next((str(record["value"]) for record in akamai if record.get("type") == QTYPE_A), None)
        except Exception:
            item["akamai"] = None
        found.append(item)
    return found


def run(ctx: RunContext) -> CheckResult:
    servers = system_dns_servers()
    ctx.dns_servers = servers
    identities = resolver_identities(servers, min(ctx.timeout, 5))
    egress_ips: list[str] = []
    for item in identities:
        for key in ("google", "akamai"):
            value = item.get(key)
            if isinstance(value, str) and is_public_ip(value) and value not in egress_ips:
                egress_ips.append(value)
    countries: list[str] = []
    asns: list[str] = []
    enriched: list[dict[str, object]] = []
    for ip in egress_ips[:4]:
        geo = lookup_ip(ctx.client(), ip)
        code = str(geo.get("country_code") or "")
        if code and code not in countries:
            countries.append(code)
        asn = str(geo.get("asn") or "")
        if asn and asn not in asns:
            asns.append(asn)
        enriched.append({"ip": ip, "country": code or None, "asn": asn or None, "isp": geo.get("isp"), "source": geo.get("source")})
    ctx.dns_egress_ips = egress_ips
    ctx.dns_countries = countries
    reference = ctx.proxy_country if ctx.proxy_enabled else ctx.direct_country
    status = classify_dns_mismatch(
        countries,
        proxy_active=ctx.proxy_enabled,
        proxy_country=ctx.proxy_country,
        direct_country=ctx.direct_country,
    )
    endpoint_note = msg(
        ctx.lang,
        "已向 Google TXT（o-o.myaddr.l.google.com）和 Akamai A（whoami.akamai.net）查询解析器出口。",
        "Queried Google TXT (o-o.myaddr.l.google.com) and Akamai A (whoami.akamai.net) for resolver egress.",
    )
    detail = msg(
        ctx.lang,
        f"系统 DNS：{', '.join(servers) or '无'}。解析器出口：{', '.join(egress_ips) or '未获得'}（{', '.join(countries) or '?'} {', '.join(asns)}）。对照国家：{reference or '未知'}。{endpoint_note}",
        f"System DNS: {', '.join(servers) or 'none'}. Resolver egress: {', '.join(egress_ips) or 'unknown'} ({', '.join(countries) or '?'} {', '.join(asns)}). Compared with: {reference or 'unknown'}. {endpoint_note}",
    )
    if status == "warn" and countries and reference and any(code != reference for code in countries):
        suggestion = msg(
            ctx.lang,
            "DNS 出口国家和代理/实际出口国家不一致，可能存在 DNS 泄漏。让代理客户端接管 DNS，或把系统 DNS 改成与代理同一出口的解析器。",
            "DNS egress country differs from the proxy or traffic egress country. This can be a DNS leak. Let the proxy client handle DNS, or align the system resolver with that exit.",
        )
    elif not egress_ips:
        suggestion = msg(
            ctx.lang,
            "没能完成 DNS 出口探测。确认 UDP 53 没有被拦截，或系统解析器允许查询上述两个检测域名。",
            "DNS egress could not be measured. Check that UDP/53 is allowed and the resolver can query the two probe names.",
        )
    else:
        suggestion = msg(ctx.lang, "DNS 出口国家与当前流量出口一致。", "DNS egress country matches the current traffic exit.")
    return CheckResult(
        name="dns",
        status=status,  # type: ignore[arg-type]
        detail=" ".join(detail.split()),
        suggestion=suggestion,
        data={"servers": servers, "identities": identities, "egress": enriched, "egress_ips": egress_ips, "countries": countries},
    )
