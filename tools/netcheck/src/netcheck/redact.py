from __future__ import annotations

import re
from typing import Any

from netcheck.models import CheckResult

_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_IPV6 = re.compile(r"\b(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4}\b")
_USERINFO = re.compile(r"(://)[^/\s@]+@")
_WIN_USER = re.compile(r"([A-Za-z]:\\Users\\)[^\\\s]+", re.IGNORECASE)
_UNIX_HOME = re.compile(r"(/home/)[^/\s]+")
_MAC_HOME = re.compile(r"(/Users/)[^/\s]+")


def mask_proxy_credentials(url: str) -> str:
    return _USERINFO.sub(r"\1***:***@", url)


def mask_ipv6(value: str) -> str:
    parts = value.split(":")
    if len(parts) <= 2:
        return "****"
    keep = parts[:2]
    return ":".join(keep) + ":****"


def redact_text(text: str) -> str:
    if not text:
        return text
    text = mask_proxy_credentials(text)
    text = _WIN_USER.sub(r"\1*", text)
    text = _UNIX_HOME.sub(r"\1*", text)
    text = _MAC_HOME.sub(r"\1*", text)

    def ipv4(match: re.Match[str]) -> str:
        octets = match.group(0).split(".")
        return f"{octets[0]}.{octets[1]}.*.*"

    text = _IPV4.sub(ipv4, text)
    text = _IPV6.sub(lambda match: mask_ipv6(match.group(0)), text)
    return text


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
