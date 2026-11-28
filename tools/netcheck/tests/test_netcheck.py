from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from netcheck.checks.connectivity import classify_https_status, probe_headers, probe_url, summarize_connectivity
from netcheck.checks.ipv6_leak import run as run_ipv6
from netcheck.checks.local_network import summarize_interfaces
from netcheck.checks.proxy import select_proxy, summarize_proxy
from netcheck.checks.webrtc import run as run_webrtc
from netcheck.classify import (
    classify_consistency,
    classify_dns_mismatch,
    classify_egress,
    classify_ipv6_leak,
    is_virtual_adapter,
    overall_verdict,
    split_proxy_server,
    watch_changes,
)
from netcheck.dnsproto import QTYPE_A, QTYPE_TXT, build_query, parse_records
from netcheck.geo import parse_ip_api, parse_ip_sb, parse_ipinfo
from netcheck.models import CheckResult, RunContext
from netcheck.parsers import (
    collect_env_proxies,
    dns_servers_from_windows_interfaces,
    parse_gitconfig,
    parse_gsettings_proxy,
    parse_ip_route,
    parse_macos_route,
    parse_networksetup_proxy,
    parse_npmrc,
    parse_pip_conf,
    parse_proc_net_route,
    parse_reg_query,
    parse_resolv_conf,
    parse_windows_route_print,
    parse_wsl_conf,
    proxy_from_internet_settings,
)
from netcheck.platform_info import read_windows_dns_interfaces, read_windows_internet_settings
from netcheck.redact import mask_proxy_credentials, redact_text
from netcheck.render.html import render_html
from netcheck.runner import run_checks
from netcheck.schema_report import build_product_report

ROOT = Path(__file__).resolve().parents[3]


def test_virtual_adapter_names():
    assert is_virtual_adapter("Meta")
    assert is_virtual_adapter("mihomo")
    assert is_virtual_adapter("tun0")
    assert is_virtual_adapter("utun3")
    assert is_virtual_adapter("WireGuard")
    assert is_virtual_adapter("v2rayN")
    assert is_virtual_adapter("sing-box")
    assert not is_virtual_adapter("eth0")
    assert not is_virtual_adapter("Ethernet")
    assert not is_virtual_adapter("Wi-Fi")
    assert not is_virtual_adapter("tunnel-adapter")


def test_local_network_summary_flags_tun():
    result = summarize_interfaces(
        [
            {"name": "Ethernet", "up": True, "mtu": 1500, "ipv4": ["192.0.2.20"], "ipv6": [], "virtual": False},
            {"name": "Meta", "up": True, "mtu": 1500, "ipv4": ["198.18.0.1"], "ipv6": [], "virtual": True},
        ],
        ["192.0.2.1"],
        "zh",
    )
    assert result.status == "warn"
    assert "Meta" in result.detail
    assert result.data["gateways"] == ["192.0.2.1"]


def test_route_and_dns_parsers():
    routes = parse_proc_net_route("Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT\neth0 00000000 010011AC 0003 0 0 100 00000000 0 0 0\n")
    assert routes[0]["gateway"] == "172.17.0.1"
    assert parse_ip_route("default via 192.0.2.1 dev eth0")[0]["gateway"] == "192.0.2.1"
    windows = parse_windows_route_print("0.0.0.0 0.0.0.0 192.0.2.1 192.0.2.20 25\n")
    assert windows[0]["gateway"] == "192.0.2.1"
    macos = parse_macos_route("gateway: 192.0.2.1\ninterface: en0\n")
    assert macos["interface"] == "en0"
    assert parse_resolv_conf("nameserver 192.0.2.53\n# nameserver 8.8.8.8\n") == ["192.0.2.53"]


def test_windows_proxy_and_dns_samples():
    parsed = proxy_from_internet_settings(
        {
            "ProxyEnable": "0x1",
            "ProxyServer": "http=192.0.2.1:7890;https=192.0.2.1:7890;socks=192.0.2.1:7891",
            "AutoConfigURL": "http://192.0.2.1/proxy.pac",
            "ProxyOverride": "<local>",
        }
    )
    assert parsed["enabled"] is True
    assert parsed["mapping"]["https"] == "http://192.0.2.1:7890"
    assert parsed["mapping"]["socks"].startswith("socks5://")
    disabled = proxy_from_internet_settings({"ProxyEnable": 0, "ProxyServer": "192.0.2.1:7890"})
    assert disabled["enabled"] is False
    assert disabled["mapping"] == {}
    servers = dns_servers_from_windows_interfaces(
        {"{guid}": {"NameServer": "", "DhcpNameServer": "192.0.2.53 192.0.2.54"}}
    )
    assert servers == ["192.0.2.53", "192.0.2.54"]
    assert parse_reg_query("ProxyEnable    REG_DWORD    0x1\nProxyServer    REG_SZ    192.0.2.1:7890\n")["ProxyServer"] == "192.0.2.1:7890"


def test_windows_readers_are_guarded(monkeypatch):
    monkeypatch.setattr("netcheck.platform_info.sys.platform", "linux")
    assert read_windows_internet_settings() == {}
    assert read_windows_dns_interfaces() == {}


def test_tool_proxy_parsers_and_selection():
    assert parse_gitconfig("[http]\n\tproxy = http://127.0.0.1:7890\n[https]\n\tproxy = http://192.0.2.1:7890\n")["https"].endswith(":7890")
    assert parse_npmrc("proxy=http://192.0.2.1:7890\nhttps-proxy=http://192.0.2.8:7890\n")["https-proxy"].endswith(":7890")
    assert parse_pip_conf("[global]\nproxy = http://192.0.2.1:7890\n")["global"].startswith("http://")
    env = collect_env_proxies({"https_proxy": "http://user:secret@192.0.2.1:7890", "NO_PROXY": "localhost", "PATH": "/bin"})
    assert "PATH" not in env
    facts = {
        "env": {"https_proxy": "http://user:secret@192.0.2.1:7890"},
        "git": {"http": "http://192.0.2.9:7890"},
        "npm": {},
        "pip": {},
        "os": {},
    }
    url, source, _ = select_proxy(facts)
    assert source == "env"
    assert url is not None and "secret" in url
    result = summarize_proxy(facts, [], "zh")
    assert "secret" not in result.detail
    assert "***:***" in result.detail
    assert result.status == "warn"
    wsl = summarize_proxy(
        {
            "env": {},
            "git": {},
            "npm": {},
            "pip": {},
            "os": {},
            "wsl": {
                "resolv_conf": ["192.0.2.1"],
                "networking_mode": "mirrored",
                "windows_proxy": {"enabled": True},
            },
        },
        [],
        "en",
    )
    assert "mirrored" in wsl.detail
    assert "inherited" in wsl.detail
    gnome = parse_gsettings_proxy({"mode": "'none'", "http_host": "''", "http_port": "0"})
    assert gnome["enabled"] is False
    inactive = summarize_proxy({"env": {}, "git": {}, "npm": {}, "pip": {}, "os": {"gnome": gnome}}, [], "zh")
    assert inactive.detail == "未配置代理。"
    assert inactive.data["display"] == "未配置代理"
    assert "无  未配置" not in inactive.detail
    rendered = inactive.to_dict()
    assert rendered["detail"] == "未配置代理。"
    assert rendered["data"]["display"] == "未配置代理"
    manual = parse_gsettings_proxy({"mode": "'manual'", "http_host": "'192.0.2.1'", "http_port": "7890"})
    assert manual["mapping"]["http"] == "http://192.0.2.1:7890"
    macos = parse_networksetup_proxy("Enabled: Yes\nServer: 192.0.2.1\nPort: 7890\n")
    assert macos["enabled"] is True
    wsl_conf = parse_wsl_conf("[network]\nnetworkingMode=mirrored\ngenerateResolvConf=false\n")
    assert wsl_conf["network.networkingmode"] == "mirrored"


def test_dns_packet_and_country_mismatch():
    query = build_query("whoami.akamai.net", QTYPE_A, tid=7)
    header = struct.pack("!HHHHHH", 7, 0x8180, 1, 1, 0, 0)
    packet = header + query[12:] + b"\xc0\x0c" + struct.pack("!HHIH", QTYPE_A, 1, 30, 4) + bytes([203, 0, 113, 10])
    records = parse_records(packet)
    assert records[0]["value"] == "203.0.113.10"
    txt_query = build_query("o-o.myaddr.l.google.com", QTYPE_TXT, tid=8)
    rdata = bytes([11]) + b"203.0.113.8"
    txt_packet = struct.pack("!HHHHHH", 8, 0x8180, 1, 1, 0, 0) + txt_query[12:]
    txt_packet += b"\xc0\x0c" + struct.pack("!HHIH", QTYPE_TXT, 1, 30, len(rdata)) + rdata
    assert parse_records(txt_packet)[0]["value"] == "203.0.113.8"
    assert classify_dns_mismatch(["CN"], proxy_active=True, proxy_country="US", direct_country="CN") == "warn"
    assert classify_dns_mismatch(["US"], proxy_active=True, proxy_country="US", direct_country="CN") == "ok"
    assert classify_dns_mismatch([], proxy_active=False, proxy_country=None, direct_country="CN") == "warn"


def test_consistency_and_ipv6_and_egress_classification():
    status, reasons = classify_consistency("Asia/Shanghai", "zh_CN.UTF-8", "US")
    assert status == "warn"
    assert any(reason.startswith("timezone:") for reason in reasons)
    assert classify_consistency("China Standard Time", "zh-CN", "CN")[0] == "ok"
    assert classify_consistency("UTC", "en", "US")[0] == "warn"
    assert classify_ipv6_leak(
        proxy_active=False,
        has_global_ipv6=True,
        direct_ipv6="2001:db8::1",
        proxy_ipv6=None,
    ) == "skip"
    assert classify_ipv6_leak(
        proxy_active=True,
        has_global_ipv6=True,
        direct_ipv4="198.51.100.23",
        proxy_ipv4="198.51.100.23",
        direct_ipv6="2001:db8::1",
        proxy_ipv6="2001:db8::2",
    ) == "fail"
    assert classify_ipv6_leak(
        proxy_active=True,
        has_global_ipv6=False,
        direct_ipv4="198.51.100.23",
        proxy_ipv4="198.51.100.23",
        direct_ipv6=None,
        proxy_ipv6=None,
    ) == "ok"
    assert classify_ipv6_leak(
        proxy_active=True,
        has_global_ipv6=True,
        direct_ipv4="203.0.113.10",
        proxy_ipv4="198.51.100.23",
        direct_ipv6="2001:db8::1",
        proxy_ipv6=None,
    ) == "warn"
    assert classify_ipv6_leak(proxy_active=True, has_global_ipv6=False, direct_ipv6=None, proxy_ipv6=None) == "ok"
    assert classify_egress(direct_ip=None, proxy_active=True, proxy_ip=None, hosting=None) == "fail"
    assert classify_egress(direct_ip="203.0.113.10", proxy_active=True, proxy_ip="198.51.100.23", hosting=True) == "warn"
    tun = run_ipv6(RunContext(lang="zh", virtual_adapters=["Meta"], proxy_enabled=False))
    assert tun.status == "warn"
    assert "TUN" in tun.suggestion or "虚拟网卡" in tun.detail


def test_geo_parsers_do_not_call_network():
    info = parse_ipinfo({"ip": "198.51.100.23", "city": "Los Angeles", "country": "US", "org": "AS15169 Example ISP"})
    assert info["country_code"] == "US"
    assert info["asn"] == "AS15169"
    api = parse_ip_api({"status": "success", "query": "198.51.100.23", "countryCode": "US", "city": "Los Angeles", "as": "AS15169 Example", "hosting": True})
    assert api["hosting"] is True
    sb = parse_ip_sb({"ip": "198.51.100.23", "country_code": "US", "isp": "Example", "city": "Los Angeles"})
    assert sb["source"] == "ip.sb"


def test_api_probe_uses_models_path_and_matching_host():
    openai_url = probe_url("api.openai.com")
    anthropic_url = probe_url("api.anthropic.com")
    assert openai_url == "https://api.openai.com/v1/models"
    assert anthropic_url == "https://api.anthropic.com/v1/models"
    assert probe_url("github.com") == "https://github.com/"
    openai_headers = probe_headers("api.openai.com")
    anthropic_headers = probe_headers("api.anthropic.com")
    assert openai_headers["Host"] == "api.openai.com"
    assert anthropic_headers["Host"] == "api.anthropic.com"
    assert openai_headers["Host"] != anthropic_headers["Host"]
    assert openai_headers["Connection"] == "close"
    assert anthropic_headers["Connection"] == "close"
    assert classify_https_status("github.com", 200) == "ok"
    assert classify_https_status("google.com", 302) == "ok"
    assert classify_https_status("api.openai.com", 401) == "ok"
    assert classify_https_status("api.anthropic.com", 401) == "ok"
    assert classify_https_status("github.com", 401) == "warn"
    assert classify_https_status("claude.ai", 403) == "warn"
    assert classify_https_status("claude.ai", 451) == "warn"
    assert classify_https_status("api.openai.com", 421) == "warn"
    assert classify_https_status("chatgpt.com", 500) == "warn"
    assert classify_https_status("chatgpt.com", None, "TimeoutError") == "fail"


def test_connectivity_summary_and_watch_diff():
    probes = [
        {"target": "github.com", "via": "direct", "https_status": 200, "error": ""},
        {"target": "chatgpt.com", "via": "direct", "https_status": None, "error": "TimeoutError"},
        {"target": "chatgpt.com", "via": "proxy", "https_status": 200, "error": ""},
        {"target": "github.com", "via": "proxy", "https_status": 200, "error": ""},
    ]
    result = summarize_connectivity(probes, True, "zh")
    assert result.status == "ok"
    empty = summarize_connectivity(
        [{"target": "chatgpt.com", "via": "proxy", "https_status": None, "error": "TimeoutError"}],
        True,
        "en",
    )
    assert empty.status == "fail"
    blocked = summarize_connectivity(
        [
            {"target": "github.com", "via": "direct", "https_status": 200, "error": ""},
            {"target": "claude.ai", "via": "direct", "https_status": 403, "error": ""},
            {"target": "api.openai.com", "via": "direct", "https_status": 421, "error": ""},
            {"target": "chatgpt.com", "via": "direct", "https_status": 451, "error": ""},
        ],
        False,
        "zh",
    )
    assert blocked.status == "warn"
    assert "可达，但可能被地区限制（HTTP 403）" in blocked.detail
    assert "可达，但可能被地区限制（HTTP 451）" in blocked.detail
    assert "意外的 HTTP 421" in blocked.detail
    assert blocked.data["probes"][1]["outcome"] == "warn"
    english = summarize_connectivity(
        [{"target": "claude.ai", "via": "direct", "https_status": 403, "error": ""}],
        False,
        "en",
    )
    assert "reachable but possibly region-blocked (HTTP 403)" in english.detail
    authed = summarize_connectivity(
        [{"target": "api.openai.com", "via": "direct", "https_status": 401, "error": ""}],
        False,
        "en",
    )
    assert authed.status == "ok"
    mixed = summarize_connectivity(
        [
            {"target": "github.com", "via": "direct", "https_status": 200, "error": ""},
            {"target": "chatgpt.com", "via": "direct", "https_status": None, "error": "TimeoutError"},
        ],
        False,
        "en",
    )
    assert mixed.status == "fail"
    assert watch_changes(
        {"direct_ipv4": "203.0.113.10", "proxy_enabled": False, "dns_servers": ["192.0.2.53"], "dns_egress_ips": []},
        {"direct_ipv4": "198.51.100.23", "proxy_enabled": True, "proxy_display": "http://192.0.2.1:7890", "dns_servers": ["192.0.2.53"], "dns_egress_ips": ["203.0.113.8"]},
    ) == ["direct_ipv4", "proxy", "dns"]


def test_redact_and_isolated_failure():
    masked = mask_proxy_credentials("http://alice:secret@192.0.2.1:7890")
    assert "alice" not in masked and "secret" not in masked
    text = redact_text(r"see 203.0.113.10 and C:\Users\alice\AppData and /home/alice/a 2001:db8::10")
    assert "203.0.113.10" not in text
    assert "alice" not in text
    assert "2001:db8::10" not in text
    preserved = redact_text("clock 12:34:56 mac aa:bb:cc:dd:ee:ff")
    assert "12:34:56" in preserved
    assert "aa:bb:cc:dd:ee:ff" in preserved
    full = "2001:0db8:0000:0000:0000:0000:0000:0010"
    compressed = "2001:db8::10"
    mapped = "::ffff:192.0.2.1"
    redacted_ips = redact_text(f"{full} {compressed} {mapped} ::1")
    for original in (full, compressed, mapped, "::1"):
        assert original not in redacted_ips
    assert "2001:0db8:****" in redacted_ips

    def boom(_ctx):
        raise RuntimeError("http://alice:secret@203.0.113.10")

    def fine(_ctx):
        return CheckResult(name="fine", status="ok", detail="203.0.113.10", suggestion="keep", data={"ip": "203.0.113.10"})

    results = run_checks(RunContext(redact=True, lang="zh"), [boom, fine])
    assert results[0].status == "fail"
    assert results[1].status == "ok"
    assert "secret" not in results[0].detail
    assert "203.0.113.10" not in results[1].detail
    assert overall_verdict([item.status for item in results if item.name != "webrtc"]) == "fail"


def test_schema_report_and_example_shape():
    ctx = RunContext(lang="zh", redact=False)
    ctx.timezone_name = "Asia/Shanghai"
    ctx.locale_name = "zh_CN"
    ctx.egress_country = "US"
    ctx.proxy_enabled = True
    ctx.proxy_display = "http://***:***@192.0.2.1:7890"
    results = [
        CheckResult(name="consistency", status="warn", detail="时区不一致", suggestion="核对出口", data={}),
        run_webrtc(ctx),
    ]
    report = build_product_report(ctx, results)
    assert report["meta"]["checkOnly"] is True
    assert report["network"]["category"] == "network"
    assert report["network"]["readOnly"] is True
    assert report["network"]["webrtc"]["automated"] is False
    html = render_html(results, lang="zh")
    assert "<script" not in html
    assert "WebRTC" in html
    assert "https://browserleaks.com/webrtc" in html
    example_path = ROOT / "examples" / "reports" / "network-report.example.json"
    fixture_path = ROOT / "apps" / "desktop-tauri" / "src" / "fixtures" / "network-report.sample.json"
    example = json.loads(example_path.read_text(encoding="utf-8"))
    assert example["meta"]["checkOnly"] is True
    assert example["network"]["readOnly"] is True
    assert example["network"]["webrtc"]["automated"] is False
    assert example["network"]["category"] == "network"
    assert fixture_path.read_text(encoding="utf-8") == example_path.read_text(encoding="utf-8")


def test_cli_json_and_html(monkeypatch, tmp_path, capsys):
    from netcheck.cli import main

    def fake_run(ctx):
        ctx.direct_ipv4 = "203.0.113.10"
        ctx.dns_servers = ["192.0.2.53"]
        return [
            CheckResult(name="egress", status="ok", detail="203.0.113.10", suggestion="ok", data={}),
            run_webrtc(ctx),
        ]

    monkeypatch.setattr("netcheck.cli.run_checks", fake_run)
    monkeypatch.chdir(tmp_path)
    code = main(["--json", "--lang", "en", "--redact", "--html", "report.html", "--schema-report", "schema.json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["readOnly"] is True
    assert payload["checks"][1]["name"] == "webrtc"
    assert "WebRTC" in (tmp_path / "report.html").read_text(encoding="utf-8")
    schema = json.loads((tmp_path / "schema.json").read_text(encoding="utf-8"))
    assert schema["network"]["webrtc"]["automated"] is False
    assert main(["--targets", "bad host"]) == 2
    assert main(["--html", "../secret.html"]) == 2


def test_split_proxy_without_scheme():
    mapping = split_proxy_server("192.0.2.1:7890")
    assert mapping["http"] == "http://192.0.2.1:7890"
    assert mapping["https"] == "http://192.0.2.1:7890"
