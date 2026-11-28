from __future__ import annotations

import os
import sys
from pathlib import Path

from netcheck.classify import is_web_scheme, join_scheme, preferred_http_proxy, proxy_host, proxy_hosts
from netcheck.i18n import msg
from netcheck.models import CheckResult, RunContext
from netcheck.parsers import (
    collect_env_proxies,
    parse_gitconfig,
    parse_gsettings_proxy,
    parse_networksetup_proxy,
    parse_npmrc,
    parse_pip_conf,
    parse_reg_query,
    parse_resolv_conf,
    parse_wsl_conf,
    proxy_from_internet_settings,
)
from netcheck.platform_info import (
    is_wsl,
    read_text,
    read_windows_internet_settings,
    run_command,
)
from netcheck.redact import mask_proxy_credentials


def _read_optional(path: Path) -> str:
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def gather_proxy_facts(environ: dict[str, str] | None = None) -> dict[str, object]:
    env = dict(os.environ if environ is None else environ)
    facts: dict[str, object] = {
        "env": collect_env_proxies(env),
        "git": {},
        "npm": {},
        "pip": {},
        "os": {},
        "wsl": {},
    }
    home = Path(env.get("HOME") or env.get("USERPROFILE") or str(Path.home()))
    facts["git"] = parse_gitconfig(_read_optional(home / ".gitconfig"))
    facts["npm"] = parse_npmrc(_read_optional(home / ".npmrc"))
    pip_paths = [
        home / ".config" / "pip" / "pip.conf",
        home / "pip" / "pip.ini",
        home / "AppData" / "Roaming" / "pip" / "pip.ini",
    ]
    pip_found: dict[str, str] = {}
    for path in pip_paths:
        pip_found.update(parse_pip_conf(_read_optional(path)))
    facts["pip"] = pip_found
    if sys.platform == "win32":
        facts["os"] = {"windows": proxy_from_internet_settings(read_windows_internet_settings())}
    elif sys.platform == "darwin":
        services = run_command(["networksetup", "-listallnetworkservices"], 5)
        os_proxy: dict[str, object] = {}
        for raw in services.splitlines()[1:]:
            service = raw.strip()
            if not service or service.startswith("*") or service.lower().startswith("an asterisk"):
                continue
            for kind, flag in (("http", "-getwebproxy"), ("https", "-getsecurewebproxy"), ("socks", "-getsocksfirewallproxy")):
                parsed = parse_networksetup_proxy(run_command(["networksetup", flag, service], 5))
                if parsed.get("enabled") and parsed.get("server"):
                    os_proxy[kind] = parsed
        facts["os"] = {"macos": os_proxy}
    else:
        if _command_exists("gsettings"):
            values = {
                "mode": run_command(["gsettings", "get", "org.gnome.system.proxy", "mode"], 5),
                "http_host": run_command(["gsettings", "get", "org.gnome.system.proxy.http", "host"], 5),
                "http_port": run_command(["gsettings", "get", "org.gnome.system.proxy.http", "port"], 5),
                "https_host": run_command(["gsettings", "get", "org.gnome.system.proxy.https", "host"], 5),
                "https_port": run_command(["gsettings", "get", "org.gnome.system.proxy.https", "port"], 5),
                "socks_host": run_command(["gsettings", "get", "org.gnome.system.proxy.socks", "host"], 5),
                "socks_port": run_command(["gsettings", "get", "org.gnome.system.proxy.socks", "port"], 5),
            }
            if any(values.values()):
                facts["os"] = {"gnome": parse_gsettings_proxy(values)}
    if is_wsl():
        facts["wsl"] = _wsl_facts()
    return facts


def _command_exists(name: str) -> bool:
    from shutil import which

    return which(name) is not None


def _wsl_facts() -> dict[str, object]:
    resolv = parse_resolv_conf(read_text("/etc/resolv.conf"))
    wsl_conf = parse_wsl_conf(read_text("/etc/wsl.conf"))
    reg_text = run_command(
        [
            "reg.exe",
            "query",
            r"HKCU\Software\Microsoft\Windows\CurrentVersion\Internet Settings",
        ],
        5,
    )
    windows = proxy_from_internet_settings(parse_reg_query(reg_text)) if reg_text else {}
    return {
        "resolv_conf": resolv,
        "wsl_conf": wsl_conf,
        "windows_proxy": windows,
        "networking_mode": wsl_conf.get("network.networkingmode", ""),
    }


def _http_url(value: str) -> str | None:
    text = value.strip()
    if not text or text.lower().startswith("socks"):
        return None
    url = text if "://" in text else join_scheme("http", text)
    if is_web_scheme(url):
        return url
    return None


def select_proxy(facts: dict[str, object]) -> tuple[str | None, str, str]:
    env = facts.get("env") if isinstance(facts.get("env"), dict) else {}
    assert isinstance(env, dict)
    lowered = {str(key).lower(): str(value) for key, value in env.items()}
    for key in ("https_proxy", "http_proxy", "all_proxy"):
        chosen = _http_url(lowered.get(key, ""))
        if chosen:
            return chosen, "env", key
    for source, key in (("git", "https"), ("git", "http"), ("npm", "https-proxy"), ("npm", "proxy"), ("pip", "global")):
        mapping = facts.get(source)
        if isinstance(mapping, dict) and mapping.get(key):
            url = str(mapping[key])
            if "://" not in url:
                url = join_scheme("http", url)
            if is_web_scheme(url):
                return url, source, key
    os_facts = facts.get("os") if isinstance(facts.get("os"), dict) else {}
    assert isinstance(os_facts, dict)
    windows = os_facts.get("windows")
    if isinstance(windows, dict):
        mapping = windows.get("mapping") if isinstance(windows.get("mapping"), dict) else {}
        chosen = preferred_http_proxy({str(k): str(v) for k, v in mapping.items()})
        if chosen:
            return chosen, "windows", "Internet Settings"
    gnome = os_facts.get("gnome")
    if isinstance(gnome, dict):
        mapping = gnome.get("mapping") if isinstance(gnome.get("mapping"), dict) else {}
        chosen = preferred_http_proxy({str(k): str(v) for k, v in mapping.items()})
        if chosen:
            return chosen, "gnome", "gsettings"
    macos = os_facts.get("macos")
    if isinstance(macos, dict):
        for kind in ("https", "http"):
            item = macos.get(kind)
            if isinstance(item, dict) and item.get("enabled") and item.get("server"):
                port = item.get("port") or "80"
                return join_scheme("http", f"{item['server']}:{port}"), "macos", kind
    return None, "", ""


def summarize_proxy(facts: dict[str, object], virtual_adapters: list[str], lang: str) -> CheckResult:
    url, source, kind = select_proxy(facts)
    display = mask_proxy_credentials(url) if url else ""
    env = facts.get("env") if isinstance(facts.get("env"), dict) else {}
    sources: list[str] = []
    if env:
        sources.append("env")
    for name in ("git", "npm", "pip"):
        mapping = facts.get(name)
        if isinstance(mapping, dict) and mapping:
            sources.append(name)
    os_facts = facts.get("os") if isinstance(facts.get("os"), dict) else {}
    if _os_proxy_configured(os_facts):
        sources.append("os")
    wsl = facts.get("wsl") if isinstance(facts.get("wsl"), dict) else {}
    hosts: set[str] = set()
    if isinstance(env, dict):
        hosts |= proxy_hosts({str(k): str(v) for k, v in env.items() if "proxy" in str(k).lower() and "no_proxy" not in str(k).lower()})
    for source_name in ("git", "npm", "pip"):
        mapping = facts.get(source_name)
        if isinstance(mapping, dict):
            hosts |= proxy_hosts({str(key): str(value) for key, value in mapping.items()})
    if isinstance(os_facts, dict):
        for item in os_facts.values():
            if isinstance(item, dict) and isinstance(item.get("mapping"), dict):
                hosts |= proxy_hosts({str(key): str(value) for key, value in item["mapping"].items()})
    if url:
        hosts.add(proxy_host(url).lower())
    conflict = len({item for item in hosts if item}) > 1
    windows_proxy = wsl.get("windows_proxy") if isinstance(wsl, dict) else None
    windows_enabled = isinstance(windows_proxy, dict) and bool(windows_proxy.get("enabled"))
    if url and conflict:
        status = "warn"
        suggestion = msg(
            lang,
            "环境变量、系统和工具配置里的代理地址不一致。让 Git、npm、pip 和系统使用同一个 HTTP 代理。",
            "Proxy addresses disagree. Point Git, npm, pip, and the system at the same HTTP proxy.",
        )
    elif url:
        status = "ok"
        suggestion = msg(
            lang,
            "已发现代理配置。netcheck 只读取，不会修改它。",
            "A proxy configuration was found. netcheck only reads it.",
        )
    elif virtual_adapters:
        status = "ok"
        suggestion = msg(
            lang,
            "没有显式 HTTP 代理，流量可能由 TUN 接管。若命令行仍失败，检查分流规则。",
            "No explicit HTTP proxy. Traffic may follow the TUN adapter; check routing rules if CLI tools still fail.",
        )
    else:
        status = "warn"
        suggestion = msg(
            lang,
            "没有发现可用代理。若你在中国大陆访问 ChatGPT 或 Claude，请先在代理客户端打开系统代理，或设置 HTTP_PROXY / HTTPS_PROXY。",
            "No usable proxy was found. For ChatGPT or Claude from mainland China, enable the system proxy or set HTTP_PROXY / HTTPS_PROXY.",
        )
    wsl_note = ""
    if isinstance(wsl, dict) and wsl:
        mode = wsl.get("networking_mode") or msg(lang, "未写明", "unspecified")
        nameservers = ", ".join(wsl.get("resolv_conf") or []) or "-"
        inherited = "HTTP_PROXY" in {key.upper() for key in (env or {})} or "HTTPS_PROXY" in {key.upper() for key in (env or {})}
        wsl_note = msg(
            lang,
            f" WSL DNS：{nameservers}；networkingMode：{mode}；Windows 代理{'已启用' if windows_enabled else '未读到或未启用'}；环境变量{'已继承代理' if inherited else '未继承代理'}。",
            f" WSL DNS: {nameservers}; networkingMode: {mode}; Windows proxy {'enabled' if windows_enabled else 'not read or disabled'}; env proxy {'inherited' if inherited else 'not inherited'}.",
        )
    if not url:
        detail = msg(lang, "未配置代理。", "No proxy configured.")
    else:
        detail = msg(
            lang,
            f"代理来源：{source} {kind} {display}；配置位置：{', '.join(sources) or '无'}。",
            f"Proxy source: {source} {kind} {display}; locations: {', '.join(sources) or 'none'}.",
        )
    safe_facts = _public_facts(facts)
    return CheckResult(
        name="proxy",
        status=status,  # type: ignore[arg-type]
        detail=detail + wsl_note,
        suggestion=suggestion,
        data={
            "enabled": bool(url) or bool(virtual_adapters),
            "explicit": bool(url),
            "display": display or msg(lang, "未配置代理", "No proxy configured"),
            "source": source,
            "kind": kind,
            "facts": safe_facts,
            "windows_proxy_enabled": windows_enabled,
        },
    )


def _os_proxy_configured(os_facts: dict[str, object]) -> bool:
    windows = os_facts.get("windows")
    if isinstance(windows, dict) and (windows.get("enabled") or windows.get("auto_config_url")):
        return True
    gnome = os_facts.get("gnome")
    if isinstance(gnome, dict) and gnome.get("enabled"):
        return True
    macos = os_facts.get("macos")
    return isinstance(macos, dict) and bool(macos)


def _public_facts(facts: dict[str, object]) -> dict[str, object]:
    def clean(value: object) -> object:
        if isinstance(value, str):
            return mask_proxy_credentials(value)
        if isinstance(value, dict):
            return {str(key): clean(item) for key, item in value.items()}
        if isinstance(value, list):
            return [clean(item) for item in value]
        return value

    return {key: clean(value) for key, value in facts.items()}


def run(ctx: RunContext) -> CheckResult:
    facts = gather_proxy_facts()
    result = summarize_proxy(facts, ctx.virtual_adapters, ctx.lang)
    url, _, _ = select_proxy(facts)
    ctx.proxy_url = url
    ctx.proxy_display = str(result.data.get("display") or "")
    ctx.proxy_enabled = bool(result.data.get("explicit"))
    ctx.proxy_kind = str(result.data.get("source") or "") or None
    if is_wsl():
        note, reachable = _probe_windows_proxy(facts, ctx.timeout)
        if note:
            result.detail += note
            result.data["windows_proxy_reachable"] = reachable
            ctx.wsl_proxy_note = note  # type: ignore[attr-defined]
            ctx.wsl_proxy_reachable = reachable  # type: ignore[attr-defined]
    return result


def _probe_windows_proxy(facts: dict[str, object], timeout: float) -> tuple[str, bool | None]:
    import socket

    wsl = facts.get("wsl")
    if not isinstance(wsl, dict):
        return "", None
    windows = wsl.get("windows_proxy")
    if not isinstance(windows, dict) or not windows.get("enabled"):
        return "", None
    mapping = windows.get("mapping") if isinstance(windows.get("mapping"), dict) else {}
    chosen = preferred_http_proxy({str(key): str(value) for key, value in mapping.items()})
    if not chosen:
        return "", None
    host = proxy_host(chosen)
    port_text = chosen.rsplit(":", 1)[-1]
    try:
        port = int(port_text)
    except ValueError:
        return "", None
    reachable = False
    targets = [host]
    nameservers = wsl.get("resolv_conf") if isinstance(wsl.get("resolv_conf"), list) else []
    if host in {"127.0.0.1", "localhost"} and nameservers:
        targets.append(str(nameservers[0]))
    for target in targets:
        try:
            with socket.create_connection((target, port), timeout=min(timeout, 5)):
                reachable = True
                break
        except OSError:
            continue
    note = (
        f" Windows 主机代理端口{'可以' if reachable else '不能'}从 WSL 连上。"
        f" / Windows host proxy port is {'reachable' if reachable else 'not reachable'} from WSL."
    )
    return note, reachable
