from __future__ import annotations

from netcheck.i18n import msg
from netcheck.models import CheckResult, RunContext


def manual_steps(lang: str) -> list[str]:
    if lang == "en":
        return [
            "Open the same browser profile you use for AI sites.",
            "Visit https://browserleaks.com/webrtc or https://ipleak.net while the proxy is in its normal state.",
            "Compare the public IP shown by WebRTC with the egress IP in this report.",
            "A different country or a real client address means the browser may be bypassing the proxy.",
            "Disable WebRTC in the browser or enable the proxy client's WebRTC protection, then refresh the test page.",
            "A CLI cannot complete this check. This item is guidance, not a measured pass or failure.",
        ]
    return [
        "用你平时访问 AI 网站的同一个浏览器配置。",
        "保持代理处于日常状态，打开 https://browserleaks.com/webrtc 或 https://ipleak.net。",
        "把页面里 WebRTC 显示的公网 IP，和本报告的出口 IP 对比。",
        "如果国家不同，或露出了真实客户端地址，说明浏览器可能绕过了代理。",
        "在浏览器中关闭 WebRTC，或打开代理客户端的 WebRTC 防护，然后刷新测试页。",
        "命令行无法完成这项检测。这里只提供手动步骤，不会把它记成自动通过或失败。",
    ]


def run(ctx: RunContext) -> CheckResult:
    steps = manual_steps(ctx.lang)
    return CheckResult(
        name="webrtc",
        status="skip",
        detail=msg(
            ctx.lang,
            "WebRTC 泄漏只能在浏览器里看到，命令行无法代替这次检查。",
            "A WebRTC leak is only visible in a browser. The CLI cannot perform this check.",
        ),
        suggestion=steps[0],
        data={"automated": False, "steps": steps},
    )
