# netcheck

`netcheck` 是一个只读的网络环境健康检查命令。它面向在中国大陆帮客户配置 ChatGPT、Claude 等 AI 工具的人，用来看当前电脑的网络是否自洽。

它不会修改代理、DNS、注册表或系统设置，也不会把本地报告上传到任何服务器。唯一的出站请求，是向公开的 IP / DNS 身份查询接口询问“这个地址属于哪里”。

默认报告是简体中文。技术名词保留英文。`--lang en` 可以切换说明文字。

## 安装

需要 Python 3.10 或更高版本。

```bash
cd tools/netcheck
python -m pip install -e .
netcheck
```

开发依赖（只在跑测试时需要）：

```bash
python -m pip install -e ".[dev]"
python -m pytest -q
```

测试不访问互联网。网络调用都在测试里被替身掉。

## 用法

```bash
netcheck
netcheck --lang en
netcheck --json
netcheck --html report.html
netcheck --schema-report report.product.json
netcheck --redact --html report.html
netcheck --watch 30
netcheck --trace --trace-target github.com
netcheck --targets google.com,github.com,chatgpt.com
netcheck --timeout 5
```

| 参数 | 作用 |
| --- | --- |
| `--json` | 把本次结果打成机器可读 JSON |
| `--html NAME` | 在当前目录写一份不依赖外链的单文件 HTML。只接受文件名，不接受目录 |
| `--schema-report NAME` | 在当前目录写成仓库 `core/schema/report.schema.json` 能容纳的产品报告，带 `network` 段 |
| `--redact` | 隐藏完整 IP，以及路径里的用户名。代理密码始终会打码 |
| `--watch N` | 每 N 秒复检；N 小于 5 时会提高到 5，避免频繁打公共查询接口。只有出口 IP、DNS 或代理状态变化时才报告 |
| `--trace` | 对目标做一次只读 traceroute / tracert |
| `--targets` | 逗号分隔的主机名，默认包含 Google、GitHub、OpenAI 和 Anthropic |

退出码：`0` 表示没有失败项，`1` 表示有失败项，`2` 表示参数不合法。

## 每一项在看什么

1. **local-network**：网卡、本机 IPv4/IPv6、默认网关、MTU，以及 Clash / mihomo、sing-box、v2rayN、WireGuard 一类虚拟网卡。
2. **dns**：系统配置的 DNS。再用至少两个公开的 DNS 泄漏检测思路看解析器实际出口：Google 的 `o-o.myaddr.l.google.com` TXT，和 Akamai 的 `whoami.akamai.net` A。然后用 IP 地理接口补国家 / ASN。DNS 出口国家和代理出口国家不一致时会标出。
3. **proxy**：Windows Internet Settings（`ProxyEnable` / `ProxyServer` / `AutoConfigURL`）、macOS `networksetup`、Linux GNOME `gsettings`、`HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY` / `NO_PROXY`（大小写都看）、Git `http.proxy` / `https.proxy`、npm 和 pip 的代理配置。在 WSL 里还会看 `/etc/resolv.conf`、`/etc/wsl.conf` 的 networking mode，以及 Windows 主机代理能不能从 WSL 连上、环境变量有没有继承。
4. **egress**：直连和经由已发现 HTTP 代理的公网 IPv4/IPv6，带国家、城市、ASN/ISP。免费接口如果提供托管/数据中心标记，会一并写出。查询走 HTTPS，来源包括 ipinfo.io、ip.sb、ipwho.is 和 ipify，单次超时 5 秒。免费接口如果没有托管/数据中心字段，报告里就写“没有返回托管标记”，不再访问只提供明文 HTTP 的查询接口。
5. **consistency**：系统时区、系统语言区域和出口国家是否一致。不一致只警告，不改系统。
6. **ipv6-leak**：代理工作时，IPv6 是否还能不经过该 HTTP 代理直接出去。只有 TUN、没有单独 HTTP 代理时，不会假装已经证明泄漏，只会提示你到客户端里确认 IPv6。
7. **connectivity**：到可配置目标的 DNS 解析时间、TCP 443 连接时间、HTTPS 状态码。有 HTTP 代理时同时测直连和代理。`api.openai.com` 和 `api.anthropic.com` 探测 `/v1/models`（不带密钥时期望 401，算正常）；其他目标探测 `/`。每次请求单独建连，Host 和 SNI 都用该 URL 的主机名，并带 `Connection: close`，避免 HTTP/2 连接复用把上一个主机的 Host 带到下一个请求（根路径上的 421 就是这种误投）。2xx/3xx 算正常；这两个 API 的 401 也算正常。403/451 标为警告（可达，但可能被地区限制）。421 以及其他意外的 4xx/5xx 标为警告并写上状态码。超时和网络错误仍是失败，并且会让这一项的总结变成失败。
8. **trace**：只有带 `--trace` 才运行。
9. **webrtc**：命令行测不了 WebRTC 泄漏。报告里给出浏览器手动步骤，状态是 `skip`，不会把它写成自动通过或失败。

桌面应用的「网络环境」页只展示这种报告，同样不会改系统。

## Windows 单文件 exe

在 Windows 上，于 `tools/netcheck` 目录执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\build-windows-exe.ps1
```

脚本只调用 PyInstaller，生成的 `dist\netcheck.exe` 是本地产物，不要提交。仓库已经忽略 `*.exe`。

## 还没有在真实 Windows 上验证的部分

Windows 注册表、`route print`、`tracert` 和 WSL `reg.exe` 这些读取路径已经按平台守住，并用样例文本做了单元测试。本次开发环境是 Linux，所以这些命令没有在 Windows 10/11 或真实 WSL 上跑过。Linux 上的端到端运行、pytest，以及桌面前端的类型检查和测试，是实际执行过的。
