from __future__ import annotations

from datetime import datetime, timezone

from netcheck import __version__
from netcheck.checks.webrtc import manual_steps
from netcheck.i18n import verdict_text
from netcheck.models import CheckResult, RunContext
from netcheck.platform_info import platform_id
from netcheck.redact import redact_value
from netcheck.runner import verdict_of


def build_product_report(ctx: RunContext, results: list[CheckResult]) -> dict:
    verdict = verdict_of(results)
    counts = {
        "passed": sum(item.status == "ok" for item in results),
        "failed": sum(item.status == "fail" for item in results),
        "warnings": sum(item.status == "warn" for item in results),
        "skipped": sum(item.status == "skip" for item in results),
    }
    language = "en" if ctx.lang == "en" else "zh-CN"
    webrtc = next((item for item in results if item.name == "webrtc"), None)
    steps = list(webrtc.data.get("steps") or []) if webrtc else manual_steps(ctx.lang)
    report = {
        "meta": {
            "version": f"netcheck-{__version__}",
            "platform": platform_id(),
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "checkOnly": True,
            "tool": "netcheck",
            "language": language,
            "redacted": ctx.redact,
        },
        "checks": [
            {
                "name": item.name,
                "status": item.status,
                "details": item.detail,
                "value": item.suggestion,
            }
            for item in results
        ],
        "summary": {
            "status": verdict,
            "passed": counts["passed"],
            "failed": counts["failed"],
            "warnings": counts["warnings"],
            "skipped": counts["skipped"],
            "verdictText": verdict_text(ctx.lang, verdict, counts["failed"], counts["warnings"]),
        },
        "network": {
            "category": "network",
            "readOnly": True,
            "verdict": verdict,
            "checks": [item.to_dict() for item in results],
            "egress": {
                "direct": {"ipv4": ctx.direct_ipv4, "ipv6": ctx.direct_ipv6, "country": ctx.direct_country, "city": ctx.direct_city, "asn": ctx.direct_asn, "hosting": ctx.direct_hosting},
                "proxy": {"ipv4": ctx.proxy_ipv4, "ipv6": ctx.proxy_ipv6, "country": ctx.proxy_country, "city": ctx.proxy_city, "asn": ctx.proxy_asn, "hosting": ctx.proxy_hosting},
                "country": ctx.egress_country,
            },
            "dns": {"servers": ctx.dns_servers, "egressIps": ctx.dns_egress_ips, "countries": ctx.dns_countries},
            "proxy": {"enabled": ctx.proxy_enabled, "display": ctx.proxy_display, "source": ctx.proxy_kind},
            "consistency": {
                "timezone": ctx.timezone_name,
                "locale": ctx.locale_name,
                "egressCountry": ctx.egress_country,
            },
            "webrtc": {"automated": False, "status": "skip", "steps": steps},
        },
    }
    if ctx.redact:
        redacted = redact_value(report)
        redacted["network"]["readOnly"] = True
        redacted["network"]["webrtc"]["automated"] = False
        redacted["meta"]["checkOnly"] = True
        return redacted
    return report
