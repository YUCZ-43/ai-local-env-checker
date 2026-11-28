from __future__ import annotations

import ipaddress
import re
from typing import Any

from netcheck.models import CheckResult

_IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
_IPV6_CANDIDATE = re.compile(r"(?<![\w:])[0-9A-Fa-f:.]+(?![\w:.])")
_USERINFO = re.compile(r"(://)[^/\s@]+@")
_WIN_USER = re.compile(r"([A-Za-z]:\\Users\\)[^\\\s]+", re.IGNORECASE)
_UNIX_HOME = re.compile(r"(/home/)[^/\s]+")
_MAC_HOME = re.compile(r"(/Users/)[^/\s]+")
_MAC = re.compile(r"^[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}$")
_TIME = re.compile(r"^\d{1,2}:\d{2}:\d{2}$")


def mask_proxy_credentials(url: str) -> str:
    return _USERINFO.sub(r"\1***:***@", url)


def is_public_ipv6_token(token: str) -> bool:
    if _MAC.fullmatch(token) or _TIME.fullmatch(token):
        return False
    if token.count(":") < 2:
        return False
    try:
        ipaddress.IPv6Address(token)
    except ValueError:
        return False
    return True


def mask_ipv6(value: str) -> str:
    try:
        exploded = ipaddress.IPv6Address(value).exploded
    except ValueError:
        return "****"
    groups = exploded.split(":")
    return f"{groups[0]}:{groups[1]}:****"


def redact_text(text: str) -> str:
    if not text:
        return text
    text = mask_proxy_credentials(text)
    text = _WIN_USER.sub(r"\1*", text)
    text = _UNIX_HOME.sub(r"\1*", text)
    text = _MAC_HOME.sub(r"\1*", text)

    def ipv6(match: re.Match[str]) -> str:
        token = match.group(0)
        if not is_public_ipv6_token(token):
            return token
        return mask_ipv6(token)

    text = _IPV6_CANDIDATE.sub(ipv6, text)

    def ipv4(match: re.Match[str]) -> str:
        octets = match.group(0).split(".")
        if any(int(octet) > 255 for octet in octets):
            return match.group(0)
        return f"{octets[0]}.{octets[1]}.*.*"

    return _IPV4.sub(ipv4, text)


def redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    if isinstance(value, dict):
        return {key: redact_value(item) for key, item in value.items()}
    return value


def redact_result(result: CheckResult) -> CheckResult:
    return CheckResult(
        name=result.name,
        status=result.status,
        detail=redact_text(result.detail),
        suggestion=redact_text(result.suggestion),
        data=redact_value(result.data),
    )
