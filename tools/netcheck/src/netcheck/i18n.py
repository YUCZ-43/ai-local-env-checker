from __future__ import annotations


def msg(lang: str, zh: str, en: str) -> str:
    return en if lang == "en" else zh


def verdict_text(lang: str, verdict: str, failed: int, warnings: int) -> str:
    if verdict == "fail":
        return msg(
            lang,
            f"网络环境存在 {failed} 项失败，访问 AI 服务前需要先处理。",
            f"{failed} check(s) failed. Fix them before relying on AI services.",
        )
    if verdict == "warn":
        return msg(
            lang,
            f"网络环境可用，但有 {warnings} 项需要留意。",
            f"The network is usable, with {warnings} item(s) to review.",
        )
    if verdict == "ok":
        return msg(lang, "网络环境整体正常。", "Network environment looks healthy.")
    return msg(lang, "没有足够的检查结果。", "Not enough check results.")
