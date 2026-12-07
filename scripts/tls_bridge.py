"""宿主机 TLS 透传桥（阶段 7 本地联调过渡件）。

背景：本机 Docker 容器出站到部分云 API 的 TLS 握手被本地网络策略阻断，而宿主机直连正常。
本脚本在宿主机监听 443，按 TLS ClientHello 的 SNI 把连接透传到真实目标（不做解密、
不替换证书），容器经 extra_hosts 把目标域名解析到 host-gateway 即可恢复直连语义。

仅用于本地联调；生产（云服务器）网络正常，不启用此桥。

用法：python scripts/tls_bridge.py [--listen 0.0.0.0:443] [--allow dashscope.aliyuncs.com,...]
"""

from __future__ import annotations

import argparse
import asyncio
import socket
import ssl
import struct
import sys

DEFAULT_ALLOW = ("dashscope.aliyuncs.com", "api.deepseek.com")
TLS_HANDSHAKE = 0x16
CLIENT_HELLO = 0x01


def parse_sni(record: bytes) -> str | None:
    """从首块数据解析 SNI；非 TLS/无 SNI 返回 None。"""
    if len(record) < 5 or record[0] != TLS_HANDSHAKE:
        return None
    try:
        pos = 5  # 跳过 TLS record header
        if record[pos] != CLIENT_HELLO:
            return None
        pos += 4  # handshake type + length(3)
        pos += 2 + 32  # version + random
        sid_len = record[pos]
        pos += 1 + sid_len
        cs_len = struct.unpack(">H", record[pos : pos + 2])[0]
        pos += 2 + cs_len
        cm_len = record[pos]
        pos += 1 + cm_len
        ext_total = struct.unpack(">H", record[pos : pos + 2])[0]
        pos += 2
        end = pos + ext_total
        while pos + 4 <= end:
            ext_type, ext_len = struct.unpack(">HH", record[pos : pos + 4])
            pos += 4
            if ext_type == 0x00:  # server_name
                data = record[pos : pos + ext_len]
                list_len = struct.unpack(">H", data[:2])[0]
                name_type = data[2]
                name_len = struct.unpack(">H", data[3:5])[0]
                if name_type == 0 and list_len >= name_len:
                    return data[5 : 5 + name_len].decode("ascii", errors="ignore")
            pos += ext_len
    except (IndexError, struct.error):
        return None
    return None


async def relay(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        writer.close()


async def handle(
    client_reader: asyncio.StreamReader,
    client_writer: asyncio.StreamWriter,
    allow: frozenset[str],
) -> None:
    peer = client_writer.get_extra_info("peername")
    first = await client_reader.read(4096)
    if not first:
        client_writer.close()
        return
    sni = parse_sni(first)
    if sni is None or sni not in allow:
        print(f"[bridge] reject peer={peer} sni={sni}", flush=True)
        client_writer.close()
        return
    try:
        target = await asyncio.wait_for(
            asyncio.open_connection(sni, 443, family=socket.AF_INET), timeout=10
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[bridge] upstream fail sni={sni} {type(exc).__name__}: {exc}", flush=True)
        client_writer.close()
        return
    up_reader, up_writer = target
    print(f"[bridge] {peer} -> {sni}", flush=True)
    up_writer.write(first)
    await up_writer.drain()
    await asyncio.gather(relay(client_reader, up_writer), relay(up_reader, client_writer))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--listen", default="0.0.0.0:443")
    parser.add_argument("--allow", default=",".join(DEFAULT_ALLOW))
    args = parser.parse_args(argv[1:])
    allow = frozenset(x.strip() for x in args.allow.split(",") if x.strip())
    host, _, port = args.listen.rpartition(":")
    host = host or "127.0.0.1"

    async def run() -> None:
        server = await asyncio.start_server(
            lambda r, w: handle(r, w, allow), host, int(port), reuse_address=True
        )
        print(f"[bridge] listening {host}:{port} allow={sorted(allow)}", flush=True)
        async with server:
            await server.serve_forever()

    try:
        asyncio.run(run())
    except OSError as exc:
        print(f"[bridge] 无法绑定 {args.listen}: {exc}（可能需要管理员权限或端口被占用）")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))