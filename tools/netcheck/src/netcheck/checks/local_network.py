from __future__ import annotations

import socket
import sys

from netcheck.classify import is_virtual_adapter
from netcheck.i18n import msg
from netcheck.models import CheckResult, RunContext
from netcheck.parsers import parse_ip_route, parse_macos_route, parse_proc_net_route, parse_windows_route_print
from netcheck.platform_info import run_command


def summarize_interfaces(records: list[dict[str, object]], gateways: list[str], lang: str) -> CheckResult:
    virtual = [str(item["name"]) for item in records if item.get("virtual") and item.get("up")]
    active = [item for item in records if item.get("up")]
    mtu_values = sorted({int(item["mtu"]) for item in active if isinstance(item.get("mtu"), int) and item.get("mtu")})
    gateway = gateways[0] if gateways else ""
    mtu_text = "/".join(str(value) for value in mtu_values) if mtu_values else "-"
    if virtual:
        status = "warn"
        suggestion = msg(
            lang,
            "确认这些虚拟网卡来自你正在使用的代理客户端，并检查分流是否覆盖 AI 域名。",
            "Confirm these virtual adapters belong to your proxy client and cover the AI domains.",
        )
    elif not active:
        status = "fail"
        suggestion = msg(
            lang,
            "先确认网线、Wi-Fi 或虚拟机网卡已经连接。",
            "Check that Ethernet, Wi-Fi, or the VM NIC is connected.",
        )
    else:
        status = "ok"
        suggestion = msg(lang, "本机网卡和默认网关看起来可用。", "Local interfaces and the default gateway look usable.")
    virtual_text = ", ".join(virtual) if virtual else msg(lang, "无", "none")
    detail = msg(
        lang,
        f"活动网卡 {len(active)} 个，默认网关 {gateway or '无'}，MTU {mtu_text}；虚拟网卡：{virtual_text}。",
        f"{len(active)} active interfaces, gateway {gateway or 'none'}, MTU {mtu_text}; virtual adapters: {virtual_text}.",
    )
    return CheckResult(
        name="local-network",
        status=status,  # type: ignore[arg-type]
        detail=detail,
        suggestion=suggestion,
        data={"interfaces": records, "gateways": gateways, "virtual_adapters": virtual},
    )


def _addresses() -> list[dict[str, object]]:
    import psutil

    stats = psutil.net_if_stats()
    records: list[dict[str, object]] = []
    for name, addresses in psutil.net_if_addrs().items():
        info = stats.get(name)
        ipv4: list[str] = []
        ipv6: list[str] = []
        for address in addresses:
            family = address.family
            if family == socket.AF_INET:
                ipv4.append(address.address)
            elif family == socket.AF_INET6:
                ipv6.append(address.address.split("%", 1)[0])
        records.append(
            {
                "name": name,
                "up": bool(info.isup) if info else False,
                "mtu": int(info.mtu) if info else None,
                "ipv4": ipv4,
                "ipv6": ipv6,
                "virtual": is_virtual_adapter(name),
            }
        )
    return records


def _gateways(timeout: float) -> list[str]:
    if sys.platform == "win32":
        routes = parse_windows_route_print(run_command(["route", "print", "-4"], timeout))
    elif sys.platform == "darwin":
        parsed = parse_macos_route(run_command(["route", "-n", "get", "default"], timeout))
        routes = [parsed] if parsed.get("gateway") else []
    else:
        routes = parse_proc_net_route(_read("/proc/net/route"))
        if not routes:
            routes = parse_ip_route(run_command(["ip", "route"], timeout))
    gateways: list[str] = []
    for route in routes:
        gateway = str(route.get("gateway") or "")
        if gateway and gateway not in gateways:
            gateways.append(gateway)
    return gateways


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def run(ctx: RunContext) -> CheckResult:
    try:
        records = _addresses()
    except Exception as exc:
        return CheckResult(
            name="local-network",
            status="fail",
            detail=msg(ctx.lang, f"读取网卡失败：{type(exc).__name__}", f"Could not read interfaces: {type(exc).__name__}"),
            suggestion=msg(ctx.lang, "确认运行用户可以读取本机网卡信息。", "Confirm the user can read local interface info."),
        )
    result = summarize_interfaces(records, _gateways(ctx.timeout), ctx.lang)
    ctx.virtual_adapters = list(result.data.get("virtual_adapters") or [])
    ctx.has_global_ipv6 = _has_global_ipv6(records)
    return result


def _has_global_ipv6(records: list[dict[str, object]]) -> bool:
    import ipaddress

    for record in records:
        if not record.get("up"):
            continue
        for address in record.get("ipv6") or []:
            try:
                parsed = ipaddress.ip_address(str(address))
            except ValueError:
                continue
            if not (parsed.is_link_local or parsed.is_loopback or parsed.is_unspecified):
                return True
    return False
