from __future__ import annotations

import locale
import os
import platform
import subprocess
import sys
from pathlib import Path


def is_wsl() -> bool:
    if sys.platform != "linux":
        return False
    for candidate in (Path("/proc/sys/fs/binfmt_misc/WSLInterop"),):
        if candidate.exists():
            return True
    try:
        version = Path("/proc/version").read_text(encoding="utf-8", errors="replace").lower()
    except OSError:
        return False
    return "microsoft" in version or "wsl" in version


def platform_id() -> str:
    if is_wsl():
        return "wsl"
    return {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")


def read_text(path: str | Path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def run_command(args: list[str], timeout: float) -> str:
    try:
        completed = subprocess.run(
            args,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            shell=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return (completed.stdout or "") + ("\n" + completed.stderr if completed.stderr else "")


def system_timezone() -> str:
    if sys.platform == "win32":
        output = run_command(["tzutil", "/g"], 5)
        if output.strip():
            return output.strip().splitlines()[0].strip()
    timezone = os.environ.get("TZ", "").strip()
    if timezone:
        return timezone
    try:
        target = os.path.realpath("/etc/localtime")
    except OSError:
        target = ""
    marker = f"{os.sep}zoneinfo{os.sep}"
    if marker in target:
        return target.split(marker, 1)[1]
    etc = read_text("/etc/timezone").strip()
    if etc:
        return etc.splitlines()[0].strip()
    return "UTC"


def system_locale() -> str:
    if sys.platform == "win32":
        try:
            import ctypes

            buffer = ctypes.create_unicode_buffer(85)
            if ctypes.windll.kernel32.GetUserDefaultLocaleName(buffer, len(buffer)):
                return buffer.value
        except (AttributeError, OSError):
            pass
    for key in ("LC_ALL", "LC_CTYPE", "LANG"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    try:
        current = locale.getlocale()
    except ValueError:
        current = None
    if current and current[0]:
        return current[0]
    return ""


def read_windows_internet_settings() -> dict[str, object]:
    if sys.platform != "win32":
        return {}
    import winreg

    path = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
    values: dict[str, object] = {}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_READ) as key:
            index = 0
            while True:
                try:
                    name, value, _ = winreg.EnumValue(key, index)
                except OSError:
                    break
                if name in {"ProxyEnable", "ProxyServer", "AutoConfigURL", "ProxyOverride"}:
                    values[name] = value
                index += 1
    except OSError:
        return {}
    return values


def read_windows_dns_interfaces() -> dict[str, dict[str, str]]:
    if sys.platform != "win32":
        return {}
    import winreg

    root = r"SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces"
    found: dict[str, dict[str, str]] = {}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root, 0, winreg.KEY_READ) as key:
            index = 0
            while True:
                try:
                    name = winreg.EnumKey(key, index)
                except OSError:
                    break
                index += 1
                try:
                    with winreg.OpenKey(key, name, 0, winreg.KEY_READ) as sub:
                        item: dict[str, str] = {}
                        for field in ("NameServer", "DhcpNameServer"):
                            try:
                                value, _ = winreg.QueryValueEx(sub, field)
                            except OSError:
                                continue
                            if isinstance(value, str):
                                item[field] = value
                        if item:
                            found[name] = item
                except OSError:
                    continue
    except OSError:
        return {}
    return found
