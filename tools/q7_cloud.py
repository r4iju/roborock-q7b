"""Owner-side Roborock cloud helper for the Q7B: read-only except `silent-off`.

Never sends a command to the robot and never starts an update.
Secrets (token, DUID, local key, signed URLs) stay in 0600 files and are not printed.

  login --email X [--code-file PATH]   request an email code, read it, save the session
  status                               device firmware, online state, automatic-update switch
  silent-off                           switch automatic (silent) firmware updates off
  fwinfo                               save the raw firmware-update answer, print its shape
  fetch                                download the package the cloud points to
  analyze [FILE]                       say whether a package is encrypted
"""
from __future__ import annotations

import argparse, asyncio, hashlib, json, math, os, re, sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

BASE = Path.home() / ".config" / "roborock-q7b"
ACCOUNT = BASE / "account.json"
FWINFO = BASE / "fwinfo-raw.json"
FWDIR = BASE / "fw"
MODELS = ("roborock.vacuum.sc01",)
KEY_SHA256 = "a02bdcf7b3afdb5b0dce179326d81839c9d04d5bfb47fd318aba777633b01f5e"  # gitleaks:allow (hash of the update key, not the key)
MAX_BYTES = 400 * 1024 * 1024


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(text)


async def _client(session):
    from roborock.data import UserData
    from roborock.web_api import RoborockApiClient
    saved = json.loads(ACCOUNT.read_text(encoding="utf-8"))
    api = RoborockApiClient(saved["username"], base_url=saved.get("base_url"), session=session)
    return api, UserData.from_dict(saved["user_data"])


DEVICE = BASE / "device.json"


async def _home(api, owner):
    """Home data. With a saved home id (session taken from the app log, login token masked) go straight to the Hawk-signed call."""
    from roborock.data import HomeData
    if DEVICE.exists():
        home_id = json.loads(DEVICE.read_text(encoding="utf-8")).get("home_id")
        if home_id:
            path = f"/v3/user/homes/{home_id}"
            answer = await api._rriot_request(owner, path).request("get", path)
            if not answer.get("success"):
                raise SystemExit(f"home data refused: {answer.get('code')} {answer.get('msg')}")
            return HomeData.from_dict(answer["result"])
    return await api.get_home_data_v3(owner)


async def _device(api, owner):
    home = await _home(api, owner)
    models = {p.id: p.model for p in home.products}
    mine = [d for d in home.devices if models.get(d.product_id) in MODELS]
    if len(mine) != 1:
        others = sorted({models.get(d.product_id, "?") for d in home.devices})
        raise SystemExit(f"expected exactly one {MODELS[0]} in the account, found {len(mine)} (models present: {others})")
    return mine[0], models[mine[0].product_id]


async def cmd_login(args):
    import aiohttp
    from roborock.web_api import RoborockApiClient
    async with aiohttp.ClientSession() as session:
        api = RoborockApiClient(args.email, session=session)
        await api.request_code_v4()
        print("code requested; waiting for it", flush=True)
        if args.code_file:
            code = Path(args.code_file).read_text(encoding="utf-8").strip()  # blocks on a FIFO
        else:
            code = input("Roborock email login code: ").strip()
        if not re.fullmatch(r"\d{4,8}", code):
            raise SystemExit("that does not look like a login code")
        owner = await api.code_login_v4(code)
        payload = {"username": args.email, "base_url": await api.base_url, "user_data": owner.as_dict()}
        _write_private(ACCOUNT, json.dumps(payload, separators=(",", ":")) + "\n")
        print("login ok; session saved (0600), region host:", urlsplit(payload["base_url"]).hostname)


async def cmd_status(args):
    import aiohttp
    async with aiohttp.ClientSession() as session:
        api, owner = await _client(session)
        dev, model = await _device(api, owner)
        print(json.dumps({
            "model": model,
            "firmware": dev.fv,
            "cloud_online": dev.online,
            "silent_ota_switch": getattr(dev, "silent_ota_switch", None),
            "duid_hash": hashlib.sha256(dev.duid.encode()).hexdigest()[:12],
            "local_key_length": len(dev.local_key or ""),
        }, indent=1))


async def cmd_silent_off(args):
    import aiohttp
    async with aiohttp.ClientSession() as session:
        api, owner = await _client(session)
        dev, _ = await _device(api, owner)
        await api.set_silent_ota(owner, dev.duid, False)
        dev, _ = await _device(api, owner)
        print("silent_ota_switch now:", getattr(dev, "silent_ota_switch", None))


def _shape(value, depth=0):
    """Describe JSON without leaking values: keys, types, lengths; URLs reduced to host and path suffix."""
    if isinstance(value, dict):
        return {k: _shape(v, depth + 1) for k, v in value.items()}
    if isinstance(value, list):
        return [_shape(v, depth + 1) for v in value[:3]]
    if isinstance(value, str):
        if re.match(r"^https?://", value):
            u = urlsplit(value)
            return f"<url host={u.hostname} file=...{u.path[-48:]} query={'yes' if u.query else 'no'}>"
        if re.fullmatch(r"[0-9.]{3,16}|\d{4}-\d\d-\d\d.*", value) or len(value) <= 12:
            return value
        return f"<str len={len(value)}>"
    return value


def _urls(value, path=""):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _urls(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _urls(v, f"{path}[{i}]")
    elif isinstance(value, str) and re.match(r"^https?://", value):
        yield path, value


async def cmd_fwinfo(args):
    import aiohttp
    async with aiohttp.ClientSession() as session:
        api, owner = await _client(session)
        dev, _ = await _device(api, owner)
        path = f"/ota/firmware/{dev.duid}/updatev2"
        params = {"lang": "en"}
        request = api._rriot_request(owner, path, params=params)
        answer = await request.request("get", path, params=params)
        _write_private(FWINFO, json.dumps(answer, indent=1) + "\n")
        print("raw answer saved (0600). shape:")
        print(json.dumps(_shape(answer), indent=1, ensure_ascii=False))


def cmd_fetch(args):
    import urllib.request
    answer = json.loads(FWINFO.read_text(encoding="utf-8"))
    urls = [(p, u) for p, u in _urls(answer)]
    if not urls:
        raise SystemExit("the saved answer contains no download URL")
    FWDIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    for where, url in urls:
        name = re.sub(r"[^A-Za-z0-9._-]", "_", urlsplit(url).path.rsplit("/", 1)[-1])[-80:] or "package.bin"
        dest = FWDIR / name
        req = urllib.request.Request(url, headers={"User-Agent": "okhttp/4.9.3"})
        digest_md5, digest_sha, total = hashlib.md5(), hashlib.sha256(), 0
        with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as out:
            os.chmod(dest, 0o600)
            while True:
                block = resp.read(1 << 20)
                if not block:
                    break
                total += len(block)
                if total > MAX_BYTES:
                    raise SystemExit("download larger than expected, stopped")
                digest_md5.update(block); digest_sha.update(block); out.write(block)
        print(json.dumps({"field": where, "file": str(dest), "bytes": total,
                          "md5": digest_md5.hexdigest(), "sha256": digest_sha.hexdigest()}, indent=1))
        analyze(dest)


def analyze(path: Path) -> None:
    data = path.read_bytes()
    head = data[:16]
    counts = Counter(data[: 4 << 20])
    n = sum(counts.values())
    entropy = -sum(c / n * math.log2(c / n) for c in counts.values()) if n else 0
    blocks = [data[i:i + 16] for i in range(0, min(len(data), 8 << 20) - 15, 16)]
    repeats = len(blocks) - len(set(blocks))
    kind = "unknown"
    if head[:2] == b"\x1f\x8b":
        kind = "gzip: NOT encrypted, can be unpacked"
    elif head[:4] in (b"aPKG", b"hsqs", b"PK\x03\x04", b"UBI#") or b"SStarOta" in data[:4096]:
        kind = f"plain container ({head[:4]!r}): NOT encrypted"
    elif entropy > 7.9 and len(data) % 16 == 0:
        kind = "high entropy, length multiple of 16: consistent with AES (encrypted)"
    elif entropy > 7.9:
        kind = "high entropy, length NOT a multiple of 16: compressed or stream-encrypted"
    print(json.dumps({"file": path.name, "size": len(data), "size_mod_16": len(data) % 16,
                      "head_hex": head.hex(), "entropy_first_4MiB": round(entropy, 4),
                      "repeated_16B_blocks_first_8MiB": repeats, "verdict": kind}, indent=1))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    login = sub.add_parser("login"); login.add_argument("--email", required=True); login.add_argument("--code-file")
    for name in ("status", "silent-off", "fwinfo", "fetch"):
        sub.add_parser(name)
    an = sub.add_parser("analyze"); an.add_argument("file", type=Path)
    args = p.parse_args()
    if args.cmd == "fetch":
        cmd_fetch(args)
    elif args.cmd == "analyze":
        analyze(args.file)
    else:
        asyncio.run({"login": cmd_login, "status": cmd_status, "silent-off": cmd_silent_off, "fwinfo": cmd_fwinfo}[args.cmd](args))


if __name__ == "__main__":
    main()
