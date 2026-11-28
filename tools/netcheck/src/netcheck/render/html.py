from __future__ import annotations

import html

from netcheck.i18n import msg, verdict_text
from netcheck.models import CheckResult
from netcheck.runner import verdict_of

ICONS = {"ok": "✅", "warn": "⚠️", "fail": "❌", "skip": "⏭️"}


def render_html(results: list[CheckResult], *, lang: str) -> str:
    verdict = verdict_of(results)
    failed = sum(item.status == "fail" for item in results)
    warnings = sum(item.status == "warn" for item in results)
    rows = "\n".join(_row(item) for item in results)
    probes = _probe_section(results, lang)
    webrtc = _webrtc_section(results, lang)
    title = msg(lang, "netcheck 网络环境报告", "netcheck network report")
    footer = msg(
        lang,
        "本页由本机生成，不引用外部脚本。检查是只读的，没有修改代理、DNS 或系统设置。WebRTC 需要你在浏览器里手动确认。",
        "This page was generated locally and loads no external scripts. Checks are read-only and did not change proxy, DNS, or system settings. WebRTC still needs a manual browser check.",
    )
    return f"""<!DOCTYPE html>
<html lang="{'en' if lang == 'en' else 'zh-CN'}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>
:root {{ color-scheme: light dark; --ok:#137a45; --warn:#9a6700; --fail:#b42318; --skip:#0f5f99; --line:#d0d7de; --bg:#f6f8fa; }}
body {{ margin:0; font-family:"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif; background:var(--bg); color:#1f2328; }}
main {{ max-width:1100px; margin:0 auto; padding:32px 20px 64px; }}
h1 {{ margin-bottom:8px; }}
.verdict {{ padding:16px 18px; border-radius:12px; background:#fff; border:1px solid var(--line); }}
.verdict.ok {{ border-color:var(--ok); }} .verdict.warn {{ border-color:var(--warn); }} .verdict.fail {{ border-color:var(--fail); }}
table {{ width:100%; border-collapse:collapse; background:#fff; margin-top:18px; }}
th,td {{ text-align:left; vertical-align:top; padding:10px 12px; border-bottom:1px solid var(--line); }}
th {{ background:#eef2f6; }}
tr.ok td:first-child {{ color:var(--ok); }} tr.warn td:first-child {{ color:var(--warn); }}
tr.fail td:first-child {{ color:var(--fail); }} tr.skip td:first-child {{ color:var(--skip); }}
.card {{ margin-top:18px; padding:16px 18px; background:#fff; border:1px dashed var(--warn); border-radius:12px; }}
ol {{ margin:8px 0 0; padding-left:20px; }}
footer {{ margin-top:24px; color:#57606a; }}
</style>
</head>
<body>
<main>
<h1>{html.escape(title)}</h1>
<section class="verdict {html.escape(verdict)}">
<strong>{html.escape(verdict)}</strong>
<p>{html.escape(verdict_text(lang, verdict, failed, warnings))}</p>
</section>
<table>
<thead><tr><th>{html.escape(msg(lang, "状态", "Status"))}</th><th>{html.escape(msg(lang, "项目", "Check"))}</th><th>{html.escape(msg(lang, "说明", "Detail"))}</th><th>{html.escape(msg(lang, "建议", "Suggestion"))}</th></tr></thead>
<tbody>
{rows}
</tbody>
</table>
{probes}
{webrtc}
<footer>{html.escape(footer)}</footer>
</main>
</body>
</html>
"""


def _row(item: CheckResult) -> str:
    icon = ICONS.get(item.status, "•")
    return (
        f'<tr class="{html.escape(item.status)}"><td>{icon} {html.escape(item.status)}</td>'
        f"<td>{html.escape(item.name)}</td><td>{html.escape(item.detail)}</td>"
        f"<td>{html.escape(item.suggestion)}</td></tr>"
    )


def _probe_section(results: list[CheckResult], lang: str) -> str:
    probes: list[dict] = []
    for item in results:
        if item.name == "connectivity" and isinstance(item.data.get("probes"), list):
            probes = item.data["probes"]
    if not probes:
        return ""
    body = "\n".join(
        "<tr>"
        + "".join(
            f"<td>{html.escape(str(probe.get(key) if probe.get(key) not in (None, '') else '-'))}</td>"
            for key in ("target", "via", "dns_ms", "tcp_ms", "https_status", "outcome", "note", "error")
        )
        + "</tr>"
        for probe in probes
    )
    title = msg(lang, "连通性明细", "Connectivity detail")
    return (
        f"<h2>{html.escape(title)}</h2><table><thead><tr>"
        "<th>Target</th><th>Path</th><th>DNS ms</th><th>TCP ms</th><th>HTTPS</th><th>Outcome</th><th>Note</th><th>Error</th>"
        f"</tr></thead><tbody>{body}</tbody></table>"
    )


def _webrtc_section(results: list[CheckResult], lang: str) -> str:
    steps: list[str] = []
    for item in results:
        if item.name == "webrtc" and isinstance(item.data.get("steps"), list):
            steps = [str(step) for step in item.data["steps"]]
    if not steps:
        return ""
    items = "\n".join(f"<li>{html.escape(step)}</li>" for step in steps)
    title = msg(lang, "WebRTC 需要手动检查", "WebRTC needs a manual check")
    return f'<section class="card"><h2>{html.escape(title)}</h2><ol>{items}</ol></section>'
