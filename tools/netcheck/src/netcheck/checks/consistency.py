from __future__ import annotations

from netcheck.classify import classify_consistency, infer_locale_country, infer_timezone_country
from netcheck.i18n import msg
from netcheck.models import CheckResult, RunContext
from netcheck.platform_info import system_locale, system_timezone


def run(ctx: RunContext) -> CheckResult:
    ctx.timezone_name = system_timezone()
    ctx.locale_name = system_locale()
    status, reasons = classify_consistency(ctx.timezone_name, ctx.locale_name, ctx.egress_country)
    tz_country = infer_timezone_country(ctx.timezone_name) or "?"
    locale_country = infer_locale_country(ctx.locale_name) or "?"
    detail = msg(
        ctx.lang,
        f"时区 {ctx.timezone_name or '未知'}（{tz_country}），区域 {ctx.locale_name or '未知'}（{locale_country}），出口国家 {ctx.egress_country or '未知'}。",
        f"Timezone {ctx.timezone_name or 'unknown'} ({tz_country}), locale {ctx.locale_name or 'unknown'} ({locale_country}), egress country {ctx.egress_country or 'unknown'}.",
    )
    if status == "warn":
        suggestion = msg(
            ctx.lang,
            "时区、系统语言区域和出口国家不一致。网站可能据此做风控。若你使用代理，确认这是预期出口；需要时再把系统时区或语言调成和账号常用地区一致。",
            "Timezone, locale region, and egress country disagree. Sites may use that for risk checks. If you use a proxy, confirm the exit is intentional before changing the system timezone or language.",
        )
    else:
        suggestion = msg(ctx.lang, "时区、区域和出口国家没有发现冲突。", "Timezone, locale, and egress country do not conflict.")
    return CheckResult(
        name="consistency",
        status=status,  # type: ignore[arg-type]
        detail=detail,
        suggestion=suggestion,
        data={
            "timezone": ctx.timezone_name,
            "locale": ctx.locale_name,
            "egress_country": ctx.egress_country,
            "reasons": reasons,
        },
    )
