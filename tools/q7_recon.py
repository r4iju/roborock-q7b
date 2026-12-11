#!/usr/bin/env python3
"""Read-only recon of a Roborock Q7-family robot in factory AP mode.

Sends only: one UDP 8899 discovery probe, TCP connects, and the six port-6001
getter commands. It never sends a wrapper (0x70) or MCU command, so nothing
moves. Full results go to a private 0600 JSON file; stdout is redacted.
"""

import argparse
import concurrent.futures
import json
import os
import socket
import struct
import time
from pathlib import Path

TCP_MAGIC = 0x51589158
HEADER = struct.Struct("<IIII")  # magic, command << 8, length, reserved
DISCOVERY_MAGIC = 0x00ABCDEF
GETTERS = {
    "model": 0xEB,
    "sku": 0xF8,
    "language": 0xF4,
    "audio_meta": 0xF3,
    "cert_meta": 0xEC,
    "stored_credential": 0xF7,
}
CERT_NAMES = ("device.json", "device.key", "device.crt", "rriot_ca.crt", "device_cfg.json")


def text(data: bytes):
    raw = data.split(b"\0", 1)[0]
    return raw.decode("ascii") if raw and all(32 <= b < 127 for b in raw) else None


def discovery(host: str, timeout: float = 3.0) -> dict:
    request = struct.pack("<I", DISCOVERY_MAGIC) + os.urandom(4)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            sock.connect((host, 8899))
            sock.send(request)
            data = sock.recv(2048)
    except OSError as exc:
        return {"status": "no reply", "error": str(exc)}
    result = {"status": "reply", "length": len(data), "raw_hex": data.hex()}
    if len(data) == 304 and data[:8] == request:
        body = data[8:]
        result.update(
            software=text(body[4:36]),
            hardware=text(body[36:68]),
            mcu=text(body[100:132]),
            robot_release=text(body[164:196]),
            serial=text(body[228:260]),
            mac=text(body[272:292]),
        )
    return result


def probe(host: str, port: int, timeout: float) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def scan(host: str, timeout: float, ports) -> list:
    with concurrent.futures.ThreadPoolExecutor(max_workers=200) as pool:
        hits = pool.map(lambda p: (p, probe(host, p, timeout)), ports)
        return [port for port, is_open in hits if is_open]


def banner(host: str, port: int) -> str:
    """Listen without sending anything; services such as SSH announce themselves."""
    try:
        with socket.create_connection((host, port), timeout=3) as sock:
            sock.settimeout(3)
            return sock.recv(256).hex()
    except OSError:
        return ""


def getter(host: str, command: int, timeout: float = 4.0) -> dict:
    deadline = time.monotonic() + timeout

    def read(sock, count):
        out = bytearray()
        while len(out) < count:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("timed out")
            sock.settimeout(remaining)
            block = sock.recv(count - len(out))
            if not block:
                raise ConnectionError("closed")
            out.extend(block)
        return bytes(out)

    try:
        with socket.create_connection((host, 6001), timeout=timeout) as sock:
            sock.sendall(HEADER.pack(TCP_MAGIC, command << 8, 0, 0))
            # The port also streams telemetry frames; skip until our reply.
            for _ in range(64):
                magic, word, length, _ = HEADER.unpack(read(sock, HEADER.size))
                if magic != TCP_MAGIC or length > 65536:
                    return {"status": "bad frame"}
                payload = read(sock, length)
                if word >> 8 == command:
                    return {"status": "reply", "raw_hex": payload.hex()}
    except (OSError, TimeoutError) as exc:
        return {"status": "no reply", "error": str(exc)}
    return {"status": "no reply"}


def mask(value, keep: int = 4):
    return None if not value else value[:keep] + "…" + f"({len(value)} chars)"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="192.168.5.1")
    parser.add_argument("--out", type=Path, default=Path.home() / ".config/roborock-q7b")
    parser.add_argument("--scan-timeout", type=float, default=0.6)
    parser.add_argument("--ports", help="comma-separated TCP ports; default scans all 65535")
    args = parser.parse_args()

    report = {"host": args.host, "started": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    report["discovery"] = discovery(args.host)
    ports = [int(p) for p in args.ports.split(",")] if args.ports else range(1, 65536)
    report["open_tcp_ports"] = scan(args.host, args.scan_timeout, ports)
    report["banners"] = {
        str(port): banner(args.host, port) for port in report["open_tcp_ports"] if port != 6001
    }
    report["getters"] = {name: getter(args.host, cmd) for name, cmd in GETTERS.items()}

    args.out.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = args.out / f"recon-{time.strftime('%Y%m%d-%H%M%S')}.json"
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as handle:
        json.dump(report, handle, indent=2)

    disc, getters = report["discovery"], report["getters"]

    def payload(name):
        raw = getters[name].get("raw_hex")
        return bytes.fromhex(raw) if raw else b""

    cert = payload("cert_meta")
    credential = payload("stored_credential").rstrip(b"\0")
    summary = {
        "discovery": {
            key: disc.get(key) for key in ("status", "software", "hardware", "mcu", "robot_release")
        }
        | {"serial": mask(disc.get("serial")), "mac": mask(disc.get("mac"), 8)},
        "open_tcp_ports": report["open_tcp_ports"],
        "banners": {
            port: bytes.fromhex(raw)[:40].decode("ascii", "replace") if raw else "(silent)"
            for port, raw in report["banners"].items()
        },
        "model": text(payload("model")),
        "sku": text(payload("sku")),
        "language": text(payload("language")),
        "audio_meta": [text(payload("audio_meta")[a:b]) for a, b in ((0, 10), (10, 30), (30, 50), (50, 90))],
        "cert_files_present": {
            name: bool(text(cert[i * 50 : (i + 1) * 50])) for i, name in enumerate(CERT_NAMES)
        },
        "cert_config_prefix": text(cert[250:]) if len(cert) > 250 else None,
        "stored_credential": f"{len(credential)} bytes (value only in the private file)"
        if credential
        else getters["stored_credential"]["status"],
        "getter_status": {name: result["status"] for name, result in getters.items()},
        "full_report": str(path),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
