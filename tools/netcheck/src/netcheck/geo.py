from __future__ import annotations

import ipaddress
import json
import re
from typing import Any
from urllib.parse import quote

from netcheck.models import HttpGetter

_ASN = re.compile(r"(AS\d+)\s*(.*)", re.IGNORECASE)


def is_public_ip(value: str | None) -> bool:
    if not value:
        return False
    try:
        address = ipaddress.ip_address(value.strip())
    except ValueError:
        return False
    return not (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_reserved
        or address.is_multicast
        or address.is_unspecified
    )


def split_asn(value: str | None) -> tuple[str | None, str | None]:
    if not value:
        return None, None
    match = _ASN.match(value.strip())
    if not match:
        return None, value.strip() or None
    isp = match.group(2).strip() or None
    return match.group(1).upper(), isp


def empty_geo() -> dict[str, Any]:
    return {
        "ip": None,
        "country_code": None,
        "country": None,
        "city": None,
        "asn": None,
        "isp": None,
        "hosting": None,
        "source": None,
    }


def parse_ipinfo(payload: dict[str, Any]) -> dict[str, Any]:
    org = str(payload.get("org") or "")
    asn, isp = split_asn(org)
    country = payload.get("country")
    return {
        "ip": payload.get("ip"),
        "country_code": str(country).upper() if country else None,
        "country": str(country).upper() if country else None,
        "city": payload.get("city"),
        "asn": asn,
        "isp": isp or payload.get("org"),
        "hosting": None,
        "source": "ipinfo.io",
    }


def parse_ip_sb(payload: dict[str, Any]) -> dict[str, Any]:
    code = payload.get("country_code") or payload.get("country")
    organization = payload.get("organization") or payload.get("isp")
    asn, isp = split_asn(str(payload.get("asn") or organization or ""))
    if payload.get("asn_organization"):
        isp = str(payload["asn_organization"])
    return {
        "ip": payload.get("ip"),
        "country_code": str(code).upper() if code and len(str(code)) == 2 else None,
        "country": payload.get("country"),
        "city": payload.get("city"),
        "asn": asn,
        "isp": isp or payload.get("isp"),
        "hosting": None,
        "source": "ip.sb",
    }


def parse_ip_api(payload: dict[str, Any]) -> dict[str, Any]:
    if payload.get("status") not in (None, "success"):
        return empty_geo()
    code = payload.get("countryCode")
    asn, isp = split_asn(str(payload.get("as") or ""))
    hosting = payload.get("hosting")
    return {
        "ip": payload.get("query") or payload.get("ip"),
        "country_code": str(code).upper() if code else None,
        "country": payload.get("country"),
        "city": payload.get("city"),
        "asn": asn,
        "isp": isp or payload.get("isp") or payload.get("org"),
        "hosting": bool(hosting) if isinstance(hosting, bool) else None,
        "source": "ip-api.com",
    }


def parse_ipify(payload: dict[str, Any]) -> dict[str, Any]:
    result = empty_geo()
    result["ip"] = payload.get("ip")
    result["source"] = "ipify"
    return result


def _loads(text: str) -> dict[str, Any]:
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _fill_hosting(client: HttpGetter, geo: dict[str, Any], proxies: dict[str, str] | None) -> dict[str, Any]:
    ip = geo.get("ip")
    if not ip or geo.get("hosting") is not None or not is_public_ip(str(ip)):
        return geo
    url = (
        "http://ip-api.com/json/"
        + quote(str(ip))
        + "?fields=status,country,countryCode,city,isp,org,as,query,hosting"
    )
    try:
        status, text = client.get(url, proxies=proxies)
    except Exception:
        return geo
    if status != 200:
        return geo
    extra = parse_ip_api(_loads(text))
    if extra.get("hosting") is not None:
        geo["hosting"] = extra["hosting"]
    for key in ("country_code", "country", "city", "asn", "isp"):
        if not geo.get(key) and extra.get(key):
            geo[key] = extra[key]
    return geo


def lookup_ip(
    client: HttpGetter,
    ip: str | None = None,
    *,
    proxies: dict[str, str] | None = None,
    ipv6: bool = False,
) -> dict[str, Any]:
    if ip and not is_public_ip(ip):
        result = empty_geo()
        result["ip"] = ip
        result["source"] = "local"
        return result
    encoded = quote(ip) if ip else ""
    candidates: list[tuple[str, Any]] = []
    if ip:
        candidates.extend(
            [
                (f"https://ipinfo.io/{encoded}/json", parse_ipinfo),
                (f"https://api.ip.sb/geoip/{encoded}", parse_ip_sb),
                (
                    "http://ip-api.com/json/"
                    + encoded
                    + "?fields=status,country,countryCode,city,isp,org,as,query,hosting",
                    parse_ip_api,
                ),
            ]
        )
    elif ipv6:
        candidates.extend(
            [
                ("https://api6.ipify.org?format=json", parse_ipify),
                ("https://ipv6.icanhazip.com", None),
            ]
        )
    else:
        candidates.extend(
            [
                ("https://ipinfo.io/json", parse_ipinfo),
                ("https://api.ip.sb/geoip", parse_ip_sb),
                ("https://api.ipify.org?format=json", parse_ipify),
                (
                    "http://ip-api.com/json/?fields=status,country,countryCode,city,isp,org,as,query,hosting",
                    parse_ip_api,
                ),
            ]
        )
    found = empty_geo()
    for url, parser in candidates:
        try:
            status, text = client.get(url, proxies=proxies)
        except Exception:
            continue
        if status != 200 or not text.strip():
            continue
        if parser is None:
            maybe_ip = text.strip().split()[0]
            if is_public_ip(maybe_ip):
                return lookup_ip(client, maybe_ip, proxies=proxies, ipv6=ipv6)
            continue
        parsed = parser(_loads(text))
        if not parsed.get("ip"):
            continue
        found = parsed
        if parsed.get("country_code") or parsed.get("source") == "ipify":
            break
    if found.get("source") == "ipify" and found.get("ip"):
        detailed = lookup_ip(client, str(found["ip"]), proxies=proxies, ipv6=False)
        if detailed.get("country_code") or detailed.get("asn"):
            found = detailed
    if found.get("ip"):
        return _fill_hosting(client, found, proxies)
    return found
