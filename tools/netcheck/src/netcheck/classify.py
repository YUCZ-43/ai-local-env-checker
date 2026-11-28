from __future__ import annotations

import re
from typing import Any

VIRTUAL_PATTERNS = [
    re.compile(r"clash", re.IGNORECASE),
    re.compile(r"mihomo", re.IGNORECASE),
    re.compile(r"(^|[^a-z])meta([^a-z]|$)", re.IGNORECASE),
    re.compile(r"sing[-_]?box", re.IGNORECASE),
    re.compile(r"v2ray|xray|v2rayn", re.IGNORECASE),
    re.compile(r"wireguard|wintun", re.IGNORECASE),
    re.compile(r"\bwg\d*\b", re.IGNORECASE),
    re.compile(r"\btun\d*\b|\butun\d*\b|\btap\d*\b", re.IGNORECASE),
    re.compile(r"outline|shadowsocks|hysteria|trojan|nekoray|tun2socks", re.IGNORECASE),
    re.compile(r"tailscale|zerotier|openvpn|nordlynx|softether", re.IGNORECASE),
    re.compile(r"\bcfw\b|\bverge\b", re.IGNORECASE),
]

TIMEZONE_COUNTRY = {
    "Asia/Shanghai": "CN",
    "Asia/Chongqing": "CN",
    "Asia/Harbin": "CN",
    "Asia/Urumqi": "CN",
    "Asia/Hong_Kong": "HK",
    "Asia/Macau": "MO",
    "Asia/Taipei": "TW",
    "Asia/Tokyo": "JP",
    "Asia/Singapore": "SG",
    "America/Los_Angeles": "US",
    "America/Denver": "US",
    "America/Chicago": "US",
    "America/New_York": "US",
    "Europe/London": "GB",
    "Europe/Berlin": "DE",
    "China Standard Time": "CN",
    "Taipei Standard Time": "TW",
    "Tokyo Standard Time": "JP",
    "Pacific Standard Time": "US",
    "Eastern Standard Time": "US",
    "GMT Standard Time": "GB",
}

PREFIX_COUNTRY = (
    ("America/", "US"),
    ("US/", "US"),
    ("Europe/London", "GB"),
    ("Asia/Shanghai", "CN"),
    ("Asia/Chongqing", "CN"),
)


def is_virtual_adapter(name: str) -> bool:
    return any(pattern.search(name) for pattern in VIRTUAL_PATTERNS)


def infer_timezone_country(timezone_name: str | None) -> str | None:
    if not timezone_name:
        return None
    cleaned = timezone_name.strip()
    if cleaned in {"UTC", "Etc/UTC", "Etc/GMT", "GMT"}:
        return None
    if cleaned in TIMEZONE_COUNTRY:
        return TIMEZONE_COUNTRY[cleaned]
    for prefix, country in PREFIX_COUNTRY:
        if cleaned.startswith(prefix):
            return country
    return None


def infer_locale_country(locale_name: str | None) -> str | None:
    if not locale_name:
        return None
    token = locale_name.strip().replace("-", "_").split(".", 1)[0]
    pieces = [piece for piece in token.split("_") if piece]
    if len(pieces) >= 2 and len(pieces[-1]) == 2 and pieces[-1].isalpha():
        return pieces[-1].upper()
    return None


def classify_consistency(
    timezone_name: str | None,
    locale_name: str | None,
    egress_country: str | None,
) -> tuple[str, list[str]]:
    reasons: list[str] = []
    tz_country = infer_timezone_country(timezone_name)
    locale_country = infer_locale_country(locale_name)
    egress = egress_country.upper() if egress_country else None
    if not egress:
        return "warn", ["egress-unknown"]
    if tz_country and tz_country != egress:
        reasons.append(f"timezone:{tz_country}!=egress:{egress}")
    if locale_country and locale_country != egress:
        reasons.append(f"locale:{locale_country}!=egress:{egress}")
    if reasons:
        return "warn", reasons
    if not tz_country and not locale_country:
        return "warn", ["local-unknown"]
    return "ok", []


def classify_dns_mismatch(
    dns_countries: list[str],
    *,
    proxy_active: bool,
    proxy_country: str | None,
    direct_country: str | None,
) -> str:
    countries = sorted({item.upper() for item in dns_countries if item})
    if not countries:
        return "warn"
    if len(countries) > 1:
        return "warn"
    reference = proxy_country if proxy_active else direct_country
    if not reference:
        return "warn"
    if countries[0] != reference.upper():
        return "warn"
    return "ok"


def classify_ipv6_leak(
    *,
    proxy_active: bool,
    has_global_ipv6: bool,
    direct_ipv6: str | None,
    proxy_ipv6: str | None,
    direct_ipv4: str | None = None,
    proxy_ipv4: str | None = None,
) -> str:
    """Fail only for a TUN-style IPv4 takeover that still leaks a different IPv6 exit."""
    if not proxy_active:
        return "skip"
    tun_took_ipv4 = bool(direct_ipv4 and proxy_ipv4 and direct_ipv4 == proxy_ipv4)
    ipv6_other_exit = bool(direct_ipv6) and direct_ipv6 != proxy_ipv6
    if tun_took_ipv4 and ipv6_other_exit:
        return "fail"
    if tun_took_ipv4 and not direct_ipv6:
        return "ok"
    if direct_ipv6 and not tun_took_ipv4:
        return "warn"
    if has_global_ipv6 and not direct_ipv6:
        return "warn"
    return "ok"


def classify_egress(
    *,
    direct_ip: str | None,
    proxy_active: bool,
    proxy_ip: str | None,
    hosting: bool | None,
) -> str:
    if not direct_ip and not proxy_ip:
        return "fail"
    if proxy_active and not proxy_ip:
        return "warn"
    if hosting:
        return "warn"
    return "ok"


def overall_verdict(statuses: list[str]) -> str:
    if any(status == "fail" for status in statuses):
        return "fail"
    if any(status == "warn" for status in statuses):
        return "warn"
    if any(status == "ok" for status in statuses):
        return "ok"
    return "skip"


def split_proxy_server(value: str) -> dict[str, str]:
    text = (value or "").strip()
    if not text:
        return {}
    if "=" in text:
        mapping: dict[str, str] = {}
        for part in text.split(";"):
            if "=" not in part:
                continue
            key, raw = part.split("=", 1)
            kind = key.strip().lower()
            mapping[kind] = ensure_proxy_scheme(raw.strip(), kind)
        return {key: item for key, item in mapping.items() if item}
    return {
        "http": ensure_proxy_scheme(text, "http"),
        "https": ensure_proxy_scheme(text, "https"),
    }


def join_scheme(kind: str, hostport: str) -> str:
    """Build a proxy URL. The kind selects SOCKS versus a web proxy, not TLS to the proxy."""
    scheme = "socks5" if kind.startswith("socks") else "http"
    return scheme + "://" + hostport


def ensure_proxy_scheme(value: str, kind: str) -> str:
    text = value.strip()
    if not text:
        return ""
    if "://" in text:
        return text
    return join_scheme(kind, text)


def is_web_scheme(url: str) -> bool:
    scheme = url.split("://", 1)[0].lower() if "://" in url else ""
    return scheme in {"http", "https"}


def preferred_http_proxy(mapping: dict[str, str]) -> str | None:
    for key in ("https", "http"):
        url = mapping.get(key, "")
        if is_web_scheme(url):
            return url
    return None


def proxy_hosts(mapping: dict[str, str]) -> set[str]:
    hosts: set[str] = set()
    for url in mapping.values():
        host = proxy_host(url)
        if host:
            hosts.add(host.lower())
    return hosts


def proxy_host(url: str) -> str:
    text = url.split("://", 1)[-1]
    text = text.split("@", 1)[-1]
    text = text.split("/", 1)[0]
    if text.startswith("["):
        return text.split("]", 1)[0] + "]"
    return text.rsplit(":", 1)[0]


def watch_changes(previous: dict[str, Any], current: dict[str, Any]) -> list[str]:
    changed: list[str] = []
    for key in ("direct_ipv4", "direct_ipv6", "proxy_ipv4", "proxy_ipv6"):
        if previous.get(key) != current.get(key):
            changed.append(key)
    proxy_changed = previous.get("proxy_enabled") != current.get("proxy_enabled") or previous.get(
        "proxy_display"
    ) != current.get("proxy_display")
    if proxy_changed:
        changed.append("proxy")
    if previous.get("dns_servers") != current.get("dns_servers") or previous.get("dns_egress_ips") != current.get(
        "dns_egress_ips"
    ):
        changed.append("dns")
    return changed
