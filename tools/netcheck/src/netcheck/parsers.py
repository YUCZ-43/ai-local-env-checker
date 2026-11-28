from __future__ import annotations

import re

from netcheck.classify import join_scheme, split_proxy_server


def hex_le_ipv4(value: str) -> str:
    raw = bytes.fromhex(value.strip())
    if len(raw) != 4:
        raise ValueError(f"bad ipv4 hex: {value}")
    return ".".join(str(byte) for byte in raw[::-1])


def parse_proc_net_route(text: str) -> list[dict[str, str]]:
    routes: list[dict[str, str]] = []
    for raw in text.splitlines()[1:]:
        parts = raw.split()
        if len(parts) < 8:
            continue
        iface, destination, gateway = parts[0], parts[1], parts[2]
        if destination != "00000000":
            continue
        if gateway == "00000000":
            continue
        routes.append(
            {
                "interface": iface,
                "gateway": hex_le_ipv4(gateway),
                "metric": parts[6],
            }
        )
    return routes


def parse_ip_route(text: str) -> list[dict[str, str]]:
    routes: list[dict[str, str]] = []
    for raw in text.splitlines():
        match = re.search(r"default via (\S+) dev (\S+)", raw)
        if match:
            routes.append({"gateway": match.group(1), "interface": match.group(2)})
    return routes


def parse_windows_route_print(text: str) -> list[dict[str, str]]:
    routes: list[dict[str, str]] = []
    for raw in text.splitlines():
        parts = raw.split()
        if len(parts) < 4:
            continue
        if parts[0] != "0.0.0.0" or parts[1] != "0.0.0.0":
            continue
        routes.append({"gateway": parts[2], "interface": parts[3]})
    return routes


def parse_macos_route(text: str) -> dict[str, str]:
    data: dict[str, str] = {}
    for raw in text.splitlines():
        if ":" not in raw:
            continue
        key, value = raw.split(":", 1)
        data[key.strip().lower()] = value.strip()
    return {
        "gateway": data.get("gateway", ""),
        "interface": data.get("interface", ""),
    }


def parse_resolv_conf(text: str) -> list[str]:
    servers: list[str] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line.lower().startswith("nameserver"):
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[1] not in servers:
            servers.append(parts[1])
    return servers


def parse_wsl_conf(text: str) -> dict[str, str]:
    section = ""
    result: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        full = f"{section}.{key.strip().lower()}" if section else key.strip().lower()
        result[full] = value.strip().strip('"').strip("'")
    return result


def parse_reg_query(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        name, separator, rest = line.partition(" ")
        if not separator or not name:
            continue
        rest = rest.strip()
        kind, value_separator, value = rest.partition(" ")
        if value_separator and kind.startswith("REG_"):
            result[name] = value.strip()
    return result


def dns_servers_from_windows_interfaces(interfaces: dict[str, dict[str, str]]) -> list[str]:
    servers: list[str] = []
    for values in interfaces.values():
        for key in ("NameServer", "DhcpNameServer"):
            raw = str(values.get(key, "") or "")
            for part in re.split(r"[\s,;]+", raw):
                if part and part not in servers:
                    servers.append(part)
    return servers


def proxy_from_internet_settings(values: dict[str, object]) -> dict[str, object]:
    enable_raw = values.get("ProxyEnable", 0)
    if isinstance(enable_raw, str):
        text = enable_raw.strip().lower()
        enable = int(text, 16) if text.startswith("0x") else int(text or "0")
    else:
        enable = int(enable_raw or 0)
    server = str(values.get("ProxyServer") or "")
    enabled = enable != 0
    mapping = split_proxy_server(server) if enabled and server else {}
    return {
        "enabled": enabled,
        "server": server,
        "auto_config_url": str(values.get("AutoConfigURL") or ""),
        "override": str(values.get("ProxyOverride") or ""),
        "mapping": mapping,
    }


def collect_env_proxies(environ: dict[str, str]) -> dict[str, str]:
    interesting = {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"}
    found: dict[str, str] = {}
    for key, value in environ.items():
        if key.upper() in interesting and value:
            found[key] = value
    return found


def parse_gitconfig(text: str) -> dict[str, str]:
    section = ""
    result: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower().split()[0]
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        if section in {"http", "https"} and key.strip().lower() == "proxy":
            result[section] = value.strip().strip('"')
    return result


def parse_npmrc(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.split(";", 1)[0].strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        normalized = key.strip().lower()
        if normalized in {"proxy", "https-proxy", "http-proxy", "noproxy", "no-proxy"}:
            result[normalized] = value.strip().strip('"')
    return result


def parse_pip_conf(text: str) -> dict[str, str]:
    section = ""
    result: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip().lower() == "proxy":
            result[section or "global"] = value.strip().strip('"')
    return result


def parse_networksetup_proxy(text: str) -> dict[str, object]:
    data: dict[str, str] = {}
    for raw in text.splitlines():
        if ":" not in raw:
            continue
        key, value = raw.split(":", 1)
        data[key.strip().lower()] = value.strip()
    return {
        "enabled": data.get("enabled", "").lower() == "yes",
        "server": data.get("server", ""),
        "port": data.get("port", ""),
    }


def parse_gsettings_proxy(values: dict[str, str]) -> dict[str, object]:
    def clean(value: str) -> str:
        return value.strip().strip("'\"")

    mode = clean(values.get("mode", "none")).lower()
    http_host = clean(values.get("http_host", ""))
    https_host = clean(values.get("https_host", ""))
    socks_host = clean(values.get("socks_host", ""))
    http_port = clean(values.get("http_port", ""))
    https_port = clean(values.get("https_port", ""))
    socks_port = clean(values.get("socks_port", ""))
    mapping: dict[str, str] = {}
    if http_host:
        mapping["http"] = join_scheme("http", f"{http_host}:{http_port or '80'}")
    if https_host:
        mapping["https"] = join_scheme("http", f"{https_host}:{https_port or '80'}")
    if socks_host:
        mapping["socks"] = join_scheme("socks", f"{socks_host}:{socks_port or '1080'}")
    return {"mode": mode, "enabled": mode == "manual" and bool(mapping), "mapping": mapping}
