"""Owner MQTT channel to the Q7B (B01 protocol), using the session in account.json.

  props                 read-only: query all known properties (prop.get) and print them
  call METHOD [JSON]    send one owner command with a JSON params object; prints the reply
  pull METHOD [JSON]    send one map-channel command (the robot answers with a data blob) and
                        save the blob under pulls/ (0600); prints sizes only, never content

`call` refuses anything that is not on the allow-list below unless --force is given.
Never sends an update command.
"""
from __future__ import annotations

import argparse, asyncio, json, sys
from pathlib import Path

BASE = Path.home() / ".config" / "roborock-q7b"
READ_ONLY = {"prop.get", "service.get_voice_download", "service.get_map_list", "service.get_preference",
             "service.get_record_list", "service.get_room_order", "service.get_order"}
FORBIDDEN_PREFIXES = ("ota.",)


async def _device():
    import aiohttp
    from roborock.data import UserData
    from roborock.devices.device_manager import UserParams, create_device_manager
    from roborock.web_api import RoborockApiClient
    saved = json.loads((BASE / "account.json").read_text(encoding="utf-8"))
    device_file = BASE / "device.json"
    if device_file.exists():  # a session taken from the app log has no usable login token, only the home id
        home_id = json.loads(device_file.read_text(encoding="utf-8"))["home_id"]

        async def _saved_home_id(self, user_data):
            return int(home_id)

        RoborockApiClient._get_home_id = _saved_home_id
    session = aiohttp.ClientSession()
    manager = await create_device_manager(
        UserParams(username=saved["username"], user_data=UserData.from_dict(saved["user_data"]),
                   base_url=saved["base_url"]),
        session=session, prefer_cache=False)
    devices = await manager.get_devices()
    mine = [d for d in devices if d.product.model == "roborock.vacuum.sc01"]
    if len(mine) != 1:
        raise SystemExit(f"expected one Q7B, found {len(mine)}")
    return manager, session, mine[0]


def _clean(value):
    if isinstance(value, dict):
        return {k: ("<masked>" if k in ("serial_number", "sn", "mac", "ssid", "bssid", "ip") else _clean(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v) for v in value[:40]]
    if isinstance(value, str) and (value.startswith("http") or len(value) > 80):
        return f"<str len={len(value)}>"
    return value


async def cmd_props(args):
    from roborock.roborock_message import RoborockB01Props
    manager, session, dev = await _device()
    try:
        api = dev.b01_q7_properties
        reply = await asyncio.wait_for(api.send("prop.get", {"property": [p.value for p in RoborockB01Props]}), 30)
        print(json.dumps(_clean(reply), indent=1, ensure_ascii=False, default=str))
    finally:
        await manager.close(); await session.close()


async def cmd_call(args):
    params = json.loads(args.params) if args.params else {}
    if args.method.startswith(FORBIDDEN_PREFIXES):
        raise SystemExit("update commands are never sent from this tool")
    if args.method not in READ_ONLY and not args.force:
        raise SystemExit(f"{args.method} is not on the read-only list; pass --force after it was agreed")
    manager, session, dev = await _device()
    try:
        reply = await asyncio.wait_for(dev.b01_q7_properties.send(args.method, params), args.timeout)
        text = json.dumps(reply if args.raw else _clean(reply), indent=1, ensure_ascii=False, default=str)
        print(text)
    finally:
        await manager.close(); await session.close()


PULL_METHODS = {"service.upload_record_by_url", "service.upload_by_mapid", "service.upload_by_maptype"}


def _stages(raw: bytes, key: bytes) -> list[tuple[str, bytes]]:
    """Undo the map-channel wrapping as far as it goes: base64, AES-ECB, hex, zlib."""
    import base64, binascii, zlib
    from Crypto.Cipher import AES
    out = [("raw", raw)]
    try:
        blob = raw.strip()
        enc = base64.b64decode(blob + b"=" * (-len(blob) % 4), validate=True)
    except binascii.Error:
        return out
    out.append(("b64", enc))
    if not enc or len(enc) % 16:
        return out
    dec = AES.new(key, AES.MODE_ECB).decrypt(enc)
    pad = dec[-1]
    if 1 <= pad <= 16 and dec.endswith(bytes([pad]) * pad):
        dec = dec[:-pad]
    out.append(("aes", dec))
    try:
        unhex = bytes.fromhex(dec.decode("ascii"))
    except (ValueError, UnicodeDecodeError):
        return out
    out.append(("hex", unhex))
    try:
        out.append(("zlib", zlib.decompress(unhex)))
    except zlib.error:
        pass
    return out


def _describe(data: bytes) -> str:
    import hashlib
    printable = sum(1 for b in data if 32 <= b < 127 or b in (9, 10, 13))
    ratio = printable / len(data) if data else 0
    return (f"{len(data)} bytes, sha256 {hashlib.sha256(data).hexdigest()[:16]}, "
            f"magic {data[:4].hex()}, text {ratio:.0%}")


async def cmd_pull(args):
    """Send one map-channel command and save whatever comes back, without printing it."""
    import os, time
    from roborock.protocols.b01_q7_protocol import (B01_Q7_DPS, Q7RequestMessage, decode_rpc_response,
                                                   encode_mqtt_payload)
    from roborock.roborock_message import RoborockMessageProtocol as P
    if args.method not in PULL_METHODS:
        raise SystemExit(f"pull only sends {sorted(PULL_METHODS)}")
    params = json.loads(args.params) if args.params else {}
    out_dir = BASE / "pulls"
    out_dir.mkdir(mode=0o700, exist_ok=True)
    manager, session, dev = await _device()
    try:
        channel = dev.b01_q7_properties._map_rpc_channel
        mqtt, key = channel._mqtt_channel, channel._map_key.key
        request = Q7RequestMessage(dps=B01_Q7_DPS, command=args.method, params=params)
        # Files come back raw: one 301 message, or 300 parts numbered by seq and closed by a 301.
        # (The library's assembler expects AES-sized map frames, so parts are joined here.)
        seen, frames, rpc = [], [], []
        groups: dict[tuple, dict[int, tuple[bool, bytes]]] = {}
        last_message = [time.monotonic()]

        def on_message(message):
            name = getattr(message.protocol, "name", str(message.protocol))
            seen.append((name, len(message.payload or b"")))
            last_message[0] = time.monotonic()
            if message.protocol in (P.MAP_RESPONSE, P.MAP_RESPONSE_PART) and message.payload:
                group = groups.setdefault((message.random, message.timestamp), {})
                group[message.seq] = (message.protocol == P.MAP_RESPONSE, message.payload)
                return
            try:
                for value in decode_rpc_response(message).values():
                    inner = json.loads(value) if isinstance(value, str) else None
                    if isinstance(inner, dict) and inner.get("msgId") == str(request.msg_id):
                        rpc.append({"code": inner.get("code"), "data": inner.get("data")})
            except Exception:  # noqa: BLE001
                pass

        unsub = await mqtt.subscribe(on_message)
        try:
            await mqtt.publish(encode_mqtt_payload(request))
            deadline = time.monotonic() + args.timeout
            while time.monotonic() < deadline:
                await asyncio.sleep(0.25)
                quiet = time.monotonic() - last_message[0]
                if (rpc or groups) and quiet > args.settle:
                    break
        finally:
            unsub()
        for group in groups.values():
            seqs = sorted(group)
            closed = any(last for last, _ in group.values())
            whole = closed and (len(seqs) == 1 or seqs == list(range(seqs[0], seqs[0] + len(seqs))))
            if not whole:
                print(f"INCOMPLETE group: {len(seqs)} parts, seq {seqs[0]}..{seqs[-1]}, closed={closed}")
            frames.append(b"".join(group[s][1] for s in seqs))
        kinds: dict[str, list[int]] = {}
        for name, size in seen:
            kinds.setdefault(name, []).append(size)
        print("messages:", {k: (len(v), sum(v)) for k, v in kinds.items()})
        for r in rpc:
            print("rpc reply:", json.dumps(_clean(r), ensure_ascii=False, default=str)[:300])
        stamp = time.strftime("%H%M%S")
        for i, raw in enumerate(frames):
            stages = _stages(raw, key)
            last_name, last = stages[-1]
            path = out_dir / f"{args.name}-{stamp}-{i}.{last_name}"
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(last)
            print(f"frame {i}: stages {[n for n, _ in stages]} -> {path.name}: {_describe(last)}")
        if not frames:
            print("no map-channel frame came back")
    finally:
        await manager.close(); await session.close()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("props")
    g = sub.add_parser("pull"); g.add_argument("method"); g.add_argument("params", nargs="?")
    g.add_argument("--name", default="pull"); g.add_argument("--timeout", type=float, default=25)
    g.add_argument("--settle", type=float, default=3)
    c = sub.add_parser("call"); c.add_argument("method"); c.add_argument("params", nargs="?")
    c.add_argument("--force", action="store_true"); c.add_argument("--raw", action="store_true")
    c.add_argument("--timeout", type=float, default=30)
    args = p.parse_args()
    asyncio.run({"props": cmd_props, "call": cmd_call, "pull": cmd_pull}[args.cmd](args))


if __name__ == "__main__":
    main()
