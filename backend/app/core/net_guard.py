"""统一出站地址安全校验（SSRF 防护）。

作为入库 validator（仅字面量静态校验）之外的第二道防线，供四条出站路径在**建立连接前**
对最终 URL 与解析主机再次断言，防 DNS 解析内网与重定向绕过：

- 协议白名单：仅 http/https；
- 地址拦截：回环 / 私网 / 链路本地 / 保留 / 多播 / 未指定地址，以及元数据地址
  （169.254.169.254、fd00:ec2::254）；
- 主机名拦截：localhost、*.localhost、*.local、*.internal、*.docker、*.cluster.local 等
  容器/本地主机名（host.docker.internal、metadata.google.internal 等）；
- DNS 解析后对**全部**解析结果逐一校验（fail-closed），防解析到内网 / DNS 重绑定。

测试/私有开发基础设施可经环境变量 ``NET_GUARD_ALLOW_HOSTS``（逗号分隔）显式放行特定主机，
仅在 ``ENV != prod`` 时生效；生产环境忽略该变量，保证回环/私网一律阻断。
"""

import ipaddress
import os
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

import httpx

from app.core.config import settings

_ALLOWED_SCHEMES = frozenset({"http", "https"})
_METADATA_IPS = frozenset({"169.254.169.254", "fd00:ec2::254"})
# NAT64 映射段：64:ff9b::/96 直接把内嵌 IPv4 暴露给 IPv6 客户端，
# 部分运行环境的 is_global 判定不会拦截，需显式阻断以免绕过 SSRF 防护。
_NAT64_PREFIX = ipaddress.ip_network("64:ff9b::/96")
_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "metadata",
        "metadata.google.internal",
        "metadata.goog",
        "host.docker.internal",
        "gateway.docker.internal",
        "docker.for.mac.host.internal",
        "docker.for.win.localhost",
        "kubernetes.default",
        "kubernetes.default.svc",
    }
)
_BLOCKED_HOST_SUFFIXES = (
    ".localhost",
    ".local",
    ".internal",
    ".docker",
    ".cluster.local",
    ".svc",
)


class UnsafeUrlError(ValueError):
    """出站地址不符合统一出站策略。"""


def _normalize_host(host: str) -> str:
    return host.strip().strip("[]").rstrip(".").lower()


def _allowlisted_hosts() -> set[str]:
    # 仅测试/私有开发基础设施使用的显式放行名单；生产环境一律忽略，保证回环/私网阻断
    raw = os.environ.get("NET_GUARD_ALLOW_HOSTS", "")
    if not raw or (settings.ENV or "").lower() == "prod":
        return set()
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def _is_safe_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if ip.version == 6 and ip in _NAT64_PREFIX:
        return False
    # IPv4-mapped IPv6（::ffff:a.b.c.d）的 is_global 判定不可靠，先归一化为 IPv4 再校验
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    if str(ip) in _METADATA_IPS:
        return False
    # 以 is_global 兜底：非全局地址（含 CGNAT 100.64.0.0/10、保留段、私网等）一律拒绝，
    # 避免仅靠显式网段枚举遗漏 CGNAT 等特殊段造成 SSRF 纵深缺口
    if not ip.is_global:
        return False
    return not (
        ip.is_loopback
        or ip.is_private
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _validate_host_literal(host: str) -> None:
    if not host:
        raise UnsafeUrlError("URL 缺少主机名")
    if host in _BLOCKED_HOSTNAMES:
        raise UnsafeUrlError(f"禁止访问的主机：{host}")
    if host.endswith(_BLOCKED_HOST_SUFFIXES):
        raise UnsafeUrlError(f"禁止访问的容器/本地主机名：{host}")
    # 主机名字面量即为 IP 时直接校验，避免依赖 DNS 解析结果
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return
    if not _is_safe_ip(host):
        raise UnsafeUrlError(f"禁止访问的地址：{host}")


def _parse(url: str) -> tuple[str, str, int]:
    if not isinstance(url, str) or not url.strip():
        raise UnsafeUrlError("URL 不能为空")
    split = urlsplit(url.strip())
    scheme = split.scheme.lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise UnsafeUrlError(f"仅允许 http/https 协议，实际为：{scheme or '空'}")
    host = _normalize_host(split.hostname or "")
    if not host:
        raise UnsafeUrlError("URL 缺少主机名")
    try:
        port = split.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise UnsafeUrlError("URL 端口非法") from exc
    return scheme, host, port


def _assert_resolved(host: str, ips) -> None:
    for ip_str in ips:
        if not _is_safe_ip(ip_str):
            raise UnsafeUrlError(f"主机 {host} 解析到不允许的地址：{ip_str}")


def validate_base_url_literal(url: str) -> None:
    """入库 validator 用：仅静态校验（协议 / 主机名 / 字面量 IP），不做 DNS 解析。"""
    _scheme, host, _port = _parse(url)
    if host in _allowlisted_hosts():
        return
    _validate_host_literal(host)


def assert_safe_base_url(url: str) -> None:
    """连接前同步校验（含 DNS 解析）；解析失败或任一地址不安全即拒绝。"""
    _scheme, host, port = _parse(url)
    if host in _allowlisted_hosts():
        return
    _validate_host_literal(host)
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise UnsafeUrlError(f"无法解析主机：{host}") from exc
    ips = {info[4][0] for info in infos}
    if not ips:
        raise UnsafeUrlError(f"无法解析主机：{host}")
    _assert_resolved(host, ips)


async def async_assert_safe_base_url(url: str) -> None:
    """连接前异步校验（DNS 经事件循环解析，避免阻塞）；语义同 assert_safe_base_url。"""
    import asyncio

    _scheme, host, port = _parse(url)
    if host in _allowlisted_hosts():
        return
    _validate_host_literal(host)
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise UnsafeUrlError(f"无法解析主机：{host}") from exc
    ips = {info[4][0] for info in infos}
    if not ips:
        raise UnsafeUrlError(f"无法解析主机：{host}")
    _assert_resolved(host, ips)

# ---------------------------------------------------------------------------
# 受控出站传输（M03-P1-01）：将连接目标绑定到校验过的 IP，同时保留原主机名
# 的 Host 头 / TLS SNI 与证书主机名校验，消除 DNS 重绑定窗口。
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SafeTarget:
    """受控出站目标：safe_url 的连接主机已被替换为 connect_ip，其余保持原样。"""

    scheme: str
    host: str            # 原始主机名（用于 Host 头与 SNI/证书校验）
    port: int
    connect_ip: str      # 校验通过的连接 IP
    safe_url: str        # 主机替换为 connect_ip 后的最终 URL
    host_header: str     # 原始主机名（非默认端口时带 :port）
    sni_hostname: str    # TLS SNI / 证书主机名校验使用原始主机名


def make_safe_target(url: str, connect_ip: str) -> SafeTarget:
    """基于原始 URL 与校验过的连接 IP 构造受控目标（不做 DNS 解析）。"""
    scheme, host, port = _parse(url)
    default_port = 443 if scheme == "https" else 80
    ip_netloc = f"[{connect_ip}]" if ":" in connect_ip else connect_ip
    netloc = ip_netloc if port == default_port else f"{ip_netloc}:{port}"
    split = urlsplit(url.strip())
    safe_url = urlunsplit((scheme, netloc, split.path, split.query, ""))
    host_header = host if port == default_port else f"{host}:{port}"
    return SafeTarget(
        scheme=scheme,
        host=host,
        port=port,
        connect_ip=connect_ip,
        safe_url=safe_url,
        host_header=host_header,
        sni_hostname=host,
    )


async def _resolve_host_async(host: str, port: int) -> list[str]:
    import asyncio

    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(
            host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
        )
    except socket.gaierror as exc:
        raise UnsafeUrlError(f"无法解析主机：{host}") from exc
    # 去重且优先 IPv4（部分环境默认 IPv6 不可达），提升连接成功率
    ips: list[str] = []
    for info in infos:
        ip = info[4][0]
        if ip not in ips:
            ips.append(ip)
    ips.sort(key=lambda value: 0 if ":" not in value else 1)
    return ips


async def resolve_safe_target(url: str) -> SafeTarget:
    """解析并校验 URL，返回绑定到校验通过 IP 的受控目标。

    校验语义与 async_assert_safe_base_url 一致（协议/主机名/全部解析结果 fail-closed）；
    额外返回可实际连接的目标 IP，供受控客户端绑定。
    """
    _scheme, host, port = _parse(url)
    if host in _allowlisted_hosts():
        ips = await _resolve_host_async(host, port)
        if not ips:
            raise UnsafeUrlError(f"无法解析主机：{host}")
        return make_safe_target(url, ips[0])
    _validate_host_literal(host)
    ips = await _resolve_host_async(host, port)
    if not ips:
        raise UnsafeUrlError(f"无法解析主机：{host}")
    _assert_resolved(host, ips)
    return make_safe_target(url, ips[0])


def build_safe_client(*, transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    """受控 httpx 客户端：禁止跟随重定向；可注入传输替身用于离线测试。"""
    # 受控出站：trust_env=False 禁用环境变量代理（HTTP(S)_PROXY/ALL_PROXY），否则代理会接管实际连接，
    # 使“连接目标绑定校验 IP”失效（代理/DNS 绕过 SSRF 防护）。
    return httpx.AsyncClient(follow_redirects=False, transport=transport, trust_env=False)


async def prepare_safe_request(
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    json: dict | None = None,
    timeout: httpx.Timeout,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[httpx.AsyncClient, httpx.Request]:
    """构造受控请求：连接目标绑定校验 IP，Host 头与 SNI 保留原主机名。

    返回 (client, request)，调用方负责关闭 client。
    """
    target = await resolve_safe_target(url)
    client = build_safe_client(transport=transport)
    try:
        request = client.build_request(
            method,
            target.safe_url,
            json=json,
            headers={**headers, "Host": target.host_header},
            timeout=timeout,
            extensions={"sni_hostname": target.sni_hostname},
        )
    except Exception:
        await client.aclose()
        raise
    return client, request