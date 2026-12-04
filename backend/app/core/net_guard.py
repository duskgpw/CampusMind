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
from urllib.parse import urlsplit

from app.core.config import settings

_ALLOWED_SCHEMES = frozenset({"http", "https"})
_METADATA_IPS = frozenset({"169.254.169.254", "fd00:ec2::254"})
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
    if not raw or settings.ENV == "prod":
        return set()
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def _is_safe_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if str(ip) in _METADATA_IPS:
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