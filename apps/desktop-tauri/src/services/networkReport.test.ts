import { describe, expect, it } from "vitest";
import { parseNetworkReport, renderNetworkPage, SAMPLE_REPORT_TEXT } from "./networkReport";

describe("networkReport", () => {
  it("reads the sanitized sample without treating WebRTC as measured", () => {
    const model = parseNetworkReport(SAMPLE_REPORT_TEXT, "zh-CN");

    expect(model.ok).toBe(true);
    expect(model.readOnly).toBe(true);
    expect(model.webrtcAutomated).toBe(false);
    expect(model.verdict).toBe("fail");
    expect(model.consistency?.status).toBe("warn");
    expect(model.consistency?.detail).toContain("US");
    expect(model.webrtcSteps.some((step) => step.includes("browserleaks.com/webrtc"))).toBe(true);
    expect(model.probes.some((probe) => probe.target === "chatgpt.com")).toBe(true);
    expect(model.probes.find((probe) => probe.target === "claude.ai")?.note).toContain("HTTP 403");
  });

  it("keeps manual guidance when the report claims an automated WebRTC result", () => {
    const model = parseNetworkReport(
      JSON.stringify({
        meta: { platform: "linux", timestamp: "2026-01-01T00:00:00Z", checkOnly: true },
        summary: { status: "ok" },
        network: {
          category: "network",
          readOnly: true,
          verdict: "ok",
          checks: [],
          webrtc: { automated: true, status: "ok", steps: [] },
        },
      }),
      "en-US",
    );

    expect(model.webrtcAutomated).toBe(false);
    expect(model.webrtcSteps.length).toBeGreaterThan(0);
    expect(model.readOnly).toBe(true);
  });

  it("renders a read-only page and rejects invalid JSON without throwing", () => {
    const invalid = parseNetworkReport("{", "zh-CN");
    const html = renderNetworkPage(invalid, "zh-CN");

    expect(invalid.ok).toBe(false);
    expect(html).toContain("只读");
    expect(html).toContain("WebRTC");
    expect(html).not.toContain("proxy-enable");
    expect(html).not.toContain("reg add");
  });
});
