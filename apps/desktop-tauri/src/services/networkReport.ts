import sampleReport from "../fixtures/network-report.sample.json";

export type CheckStatus = "ok" | "warn" | "fail" | "skip";
export type DisplayLanguage = "en-US" | "zh-CN";

export interface NetworkCheckView {
  name: string;
  status: CheckStatus;
  detail: string;
  suggestion: string;
}

export interface ProbeView {
  target: string;
  via: string;
  dnsMs: string;
  tcpMs: string;
  https: string;
  error: string;
  note: string;
}

export interface NetworkPageModel {
  ok: boolean;
  error: string;
  verdict: string;
  readOnly: boolean;
  checks: NetworkCheckView[];
  probes: ProbeView[];
  consistency: NetworkCheckView | null;
  webrtcSteps: string[];
  webrtcAutomated: false;
}

const STATUSES = new Set<CheckStatus>(["ok", "warn", "fail", "skip"]);

export const SAMPLE_REPORT_TEXT = `${JSON.stringify(sampleReport, null, 2)}\n`;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function asStatus(value: unknown): CheckStatus {
  return typeof value === "string" && STATUSES.has(value as CheckStatus) ? (value as CheckStatus) : "skip";
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function manualSteps(language: DisplayLanguage): string[] {
  if (language === "en-US") {
    return [
      "Open the same browser profile you use for AI sites.",
      "Visit https://browserleaks.com/webrtc or https://ipleak.net with the proxy left as you normally use it.",
      "Compare the WebRTC public IP with the egress IP in this report.",
      "A different country means the browser may be bypassing the proxy.",
      "Turn WebRTC off in the browser, or enable the proxy client's WebRTC protection, then reload the test.",
      "The CLI and this desktop page cannot measure WebRTC. This is a manual check, not an automatic pass.",
    ];
  }
  return [
    "用你平时访问 AI 网站的同一个浏览器配置。",
    "保持代理处于日常状态，打开 https://browserleaks.com/webrtc 或 https://ipleak.net。",
    "把页面里 WebRTC 显示的公网 IP，和本报告的出口 IP 对比。",
    "如果国家不同，或露出了真实客户端地址，说明浏览器可能绕过了代理。",
    "在浏览器中关闭 WebRTC，或打开代理客户端的 WebRTC 防护，然后刷新测试页。",
    "命令行和这个桌面页都测不了 WebRTC。这里是手动步骤，不是自动通过。",
  ];
}

function checkFrom(value: unknown): NetworkCheckView | null {
  if (!isRecord(value) || typeof value.name !== "string") return null;
  return {
    name: value.name,
    status: asStatus(value.status),
    detail: text(value.detail) || text(value.details),
    suggestion: text(value.suggestion) || text(value.value),
  };
}

function probesFrom(checks: unknown[]): ProbeView[] {
  const connectivity = checks.find((item) => isRecord(item) && item.name === "connectivity");
  if (!isRecord(connectivity) || !isRecord(connectivity.data) || !Array.isArray(connectivity.data.probes)) {
    return [];
  }
  return connectivity.data.probes.filter(isRecord).map((probe) => ({
    target: text(probe.target),
    via: text(probe.via),
    dnsMs: probe.dns_ms == null || probe.dns_ms === "" ? "-" : String(probe.dns_ms),
    tcpMs: probe.tcp_ms == null || probe.tcp_ms === "" ? "-" : String(probe.tcp_ms),
    https: probe.https_status == null || probe.https_status === "" ? "-" : String(probe.https_status),
    error: text(probe.error),
    note: text(probe.note),
  }));
}

export function parseNetworkReport(raw: string, language: DisplayLanguage): NetworkPageModel {
  const fallbackSteps = manualSteps(language);
  try {
    const parsed = JSON.parse(raw) as unknown;
    if (!isRecord(parsed)) {
      return emptyModel(language, "报告必须是 JSON 对象。");
    }
    const network = isRecord(parsed.network) ? parsed.network : parsed;
    const sourceChecks = Array.isArray(network.checks)
      ? network.checks
      : Array.isArray(parsed.checks)
        ? parsed.checks
        : [];
    const checks = sourceChecks.map(checkFrom).filter((item): item is NetworkCheckView => item !== null);
    const consistencyCheck = checks.find((item) => item.name === "consistency") ?? null;
    const webrtc = isRecord(network.webrtc) ? network.webrtc : {};
    const reportedSteps = Array.isArray(webrtc.steps) ? webrtc.steps.filter((item): item is string => typeof item === "string") : [];
    return {
      ok: true,
      error: "",
      verdict: text(network.verdict) || text(isRecord(parsed.summary) ? parsed.summary.status : "") || "skip",
      readOnly: true,
      checks,
      probes: probesFrom(sourceChecks),
      consistency: consistencyCheck,
      webrtcSteps: reportedSteps.length ? reportedSteps : fallbackSteps,
      webrtcAutomated: false,
    };
  } catch {
    return emptyModel(language, language === "en-US" ? "Could not parse the report JSON." : "无法解析这份报告 JSON。");
  }
}

function emptyModel(language: DisplayLanguage, error: string): NetworkPageModel {
  return {
    ok: false,
    error,
    verdict: "skip",
    readOnly: true,
    checks: [],
    probes: [],
    consistency: null,
    webrtcSteps: manualSteps(language),
    webrtcAutomated: false,
  };
}

function escapeHtml(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function statusLabel(status: CheckStatus, language: DisplayLanguage): string {
  const labels: Record<DisplayLanguage, Record<CheckStatus, string>> = {
    "zh-CN": { ok: "正常", warn: "注意", fail: "失败", skip: "跳过" },
    "en-US": { ok: "OK", warn: "Review", fail: "Fail", skip: "Skip" },
  };
  return labels[language][status];
}

export function renderNetworkPage(model: NetworkPageModel, language: DisplayLanguage): string {
  const zh = language === "zh-CN";
  const title = zh ? "网络环境" : "Network environment";
  const safety = zh
    ? "只读页面。不会修改代理、DNS 或系统设置，也不会提权。结果来自本地报告，不会上传。"
    : "Read-only page. It does not change proxy, DNS, or system settings and does not elevate. Results come from a local report and are not uploaded.";
  const rows = model.checks
    .map(
      (check) => `
        <tr>
          <td><span class="badge ${check.status === "fail" ? "blocked" : check.status === "warn" ? "warn" : check.status === "ok" ? "ok" : "neutral"}">${escapeHtml(statusLabel(check.status, language))}</span></td>
          <td>${escapeHtml(check.name)}</td>
          <td>${escapeHtml(check.detail)}</td>
          <td>${escapeHtml(check.suggestion)}</td>
        </tr>`,
    )
    .join("");
  const probeRows = model.probes
    .map(
      (probe) =>
        `<tr><td>${escapeHtml(probe.target)}</td><td>${escapeHtml(probe.via)}</td><td>${escapeHtml(probe.dnsMs)}</td><td>${escapeHtml(probe.tcpMs)}</td><td>${escapeHtml(probe.https)}</td><td>${escapeHtml(probe.note || probe.error)}</td></tr>`,
    )
    .join("");
  const consistency = model.consistency
    ? `<p><strong>${escapeHtml(model.consistency.detail)}</strong><br>${escapeHtml(model.consistency.suggestion)}</p>`
    : `<p>${zh ? "这份报告里没有时区/语言与出口国家的一致性结果。" : "This report has no timezone, locale, and egress consistency result."}</p>`;
  return `
    <section class="panel network-panel">
      <p class="eyebrow">${zh ? "只读诊断" : "read-only diagnostic"}</p>
      <div class="panel-heading">
        <h3>${escapeHtml(title)}</h3>
        <span class="badge ${model.verdict === "fail" ? "blocked" : model.verdict === "warn" ? "warn" : model.verdict === "ok" ? "ok" : "neutral"}">${escapeHtml(model.verdict)}</span>
      </div>
      <p>${escapeHtml(safety)}</p>
      ${model.error ? `<p class="network-error">${escapeHtml(model.error)}</p>` : ""}
      <div class="network-actions">
        <button class="secondary" id="network-sample-button" type="button">${zh ? "加载脱敏示例" : "Load sanitized sample"}</button>
        <button class="secondary" id="network-parse-button" type="button">${zh ? "只解析并显示" : "Parse and display"}</button>
      </div>
      <textarea id="network-report-input" class="network-input" spellcheck="false" aria-label="${zh ? "网络报告 JSON" : "Network report JSON"}"></textarea>
      <div class="table-wrap">
        <table class="network-table">
          <thead><tr><th>${zh ? "状态" : "Status"}</th><th>${zh ? "项目" : "Check"}</th><th>${zh ? "说明" : "Detail"}</th><th>${zh ? "建议" : "Suggestion"}</th></tr></thead>
          <tbody>${rows || `<tr><td colspan="4">${zh ? "没有检查项。" : "No checks."}</td></tr>`}</tbody>
        </table>
      </div>
    </section>
    <section class="split">
      <article class="panel">
        <h3>${zh ? "时区、语言与出口" : "Timezone, locale, and egress"}</h3>
        ${consistency}
      </article>
      <article class="panel manual-card">
        <h3>WebRTC</h3>
        <p>${zh ? "这项不能由命令行或桌面程序自动完成。请按下面的步骤在浏览器里看。" : "This cannot be completed by the CLI or desktop app. Follow the browser steps below."}</p>
        <ol>${model.webrtcSteps.map((step) => `<li>${escapeHtml(step)}</li>`).join("")}</ol>
      </article>
    </section>
    ${
      probeRows
        ? `<section class="panel"><h3>${zh ? "连通性明细" : "Connectivity detail"}</h3><div class="table-wrap"><table class="network-table"><thead><tr><th>Target</th><th>Path</th><th>DNS ms</th><th>TCP ms</th><th>HTTPS</th><th>${zh ? "说明" : "Note"}</th></tr></thead><tbody>${probeRows}</tbody></table></div></section>`
        : ""
    }
  `;
}
