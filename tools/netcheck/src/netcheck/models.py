from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

Status = Literal["ok", "warn", "fail", "skip"]

DEFAULT_TARGETS = [
    "google.com",
    "github.com",
    "api.openai.com",
    "chatgpt.com",
    "claude.ai",
    "api.anthropic.com",
]


class HttpGetter(Protocol):
    def get(
        self,
        url: str,
        *,
        proxies: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> tuple[int, str]:
        """Return HTTP status and response text."""


@dataclass
class CheckResult:
    name: str
    status: Status
    detail: str
    suggestion: str
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "detail": self.detail,
            "suggestion": self.suggestion,
            "data": self.data,
        }


@dataclass
class RunContext:
    lang: str = "zh"
    timeout: float = 5.0
    redact: bool = False
    targets: list[str] = field(default_factory=lambda: list(DEFAULT_TARGETS))
    trace: bool = False
    trace_target: str | None = None
    http: HttpGetter | None = None
    proxy_url: str | None = None
    proxy_display: str | None = None
    proxy_enabled: bool = False
    proxy_kind: str | None = None
    virtual_adapters: list[str] = field(default_factory=list)
    direct_ipv4: str | None = None
    direct_ipv6: str | None = None
    proxy_ipv4: str | None = None
    proxy_ipv6: str | None = None
    direct_country: str | None = None
    proxy_country: str | None = None
    egress_country: str | None = None
    direct_city: str | None = None
    proxy_city: str | None = None
    direct_asn: str | None = None
    proxy_asn: str | None = None
    direct_isp: str | None = None
    proxy_isp: str | None = None
    direct_hosting: bool | None = None
    proxy_hosting: bool | None = None
    dns_servers: list[str] = field(default_factory=list)
    dns_egress_ips: list[str] = field(default_factory=list)
    dns_countries: list[str] = field(default_factory=list)
    timezone_name: str | None = None
    locale_name: str | None = None
    has_global_ipv6: bool = False

    def client(self) -> HttpGetter:
        if self.http is None:
            from netcheck.http import HttpClient

            self.http = HttpClient(timeout=self.timeout)
        return self.http
