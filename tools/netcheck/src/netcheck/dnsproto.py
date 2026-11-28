from __future__ import annotations

import random
import socket
import struct

QTYPE_A = 1
QTYPE_TXT = 16


def encode_name(name: str) -> bytes:
    labels = [part for part in name.strip(".").split(".") if part]
    payload = b"".join(bytes([len(part)]) + part.encode("ascii") for part in labels)
    return payload + b"\x00"


def build_query(name: str, qtype: int, tid: int | None = None) -> bytes:
    query_id = random.randint(0, 65535) if tid is None else tid
    header = struct.pack("!HHHHHH", query_id, 0x0100, 1, 0, 0, 0)
    return header + encode_name(name) + struct.pack("!HH", qtype, 1)


def decode_name(packet: bytes, offset: int) -> tuple[str, int]:
    labels: list[str] = []
    next_offset: int | None = None
    hops = 0
    while offset < len(packet) and hops < 16:
        length = packet[offset]
        if length == 0:
            offset += 1
            break
        if length & 0xC0 == 0xC0:
            if offset + 1 >= len(packet):
                break
            pointer = ((length & 0x3F) << 8) | packet[offset + 1]
            if next_offset is None:
                next_offset = offset + 2
            offset = pointer
            hops += 1
            continue
        offset += 1
        labels.append(packet[offset : offset + length].decode("ascii", "replace"))
        offset += length
    if next_offset is None:
        next_offset = offset
    return ".".join(labels), next_offset


def parse_records(packet: bytes) -> list[dict[str, object]]:
    if len(packet) < 12:
        return []
    _, _, qdcount, ancount, _, _ = struct.unpack("!HHHHHH", packet[:12])
    offset = 12
    for _ in range(qdcount):
        _, offset = decode_name(packet, offset)
        offset += 4
    records: list[dict[str, object]] = []
    for _ in range(ancount):
        if offset >= len(packet):
            break
        name, offset = decode_name(packet, offset)
        if offset + 10 > len(packet):
            break
        rtype, _, _, rdlen = struct.unpack("!HHIH", packet[offset : offset + 10])
        offset += 10
        rdata = packet[offset : offset + rdlen]
        offset += rdlen
        value: str | None = None
        if rtype == QTYPE_A and len(rdata) == 4:
            value = ".".join(str(byte) for byte in rdata)
        elif rtype == QTYPE_TXT:
            texts: list[str] = []
            cursor = 0
            while cursor < len(rdata):
                size = rdata[cursor]
                cursor += 1
                texts.append(rdata[cursor : cursor + size].decode("utf-8", "replace"))
                cursor += size
            value = "".join(texts)
        if value:
            records.append({"name": name, "type": rtype, "value": value})
    return records


def query_dns(server: str, name: str, qtype: int, timeout: float) -> list[dict[str, object]]:
    payload = build_query(name, qtype)
    family = socket.AF_INET6 if ":" in server else socket.AF_INET
    address = (server, 53)
    with socket.socket(family, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.sendto(payload, address)
        data, _ = sock.recvfrom(2048)
    return parse_records(data)
