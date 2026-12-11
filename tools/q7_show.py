"""Show a pulled file safely.

  passwd FILE     account lines with the password field reduced to its kind
  text FILE       print a text file, with long hex/base64-looking runs masked
  info FILE...    size, hash prefix, kind (text / ELF / other) for each file
"""
from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path


def kind(data: bytes) -> str:
    if data[:4] == b"\x7fELF":
        return "ELF"
    if not data:
        return "empty"
    printable = sum(1 for b in data if 32 <= b < 127 or b in (9, 10, 13))
    return "text" if printable / len(data) > 0.95 else "binary"


def mask(line: str) -> str:
    line = re.sub(r"RCE[A-Z0-9]{11}", "<robot-ap>", line)
    line = re.sub(r"(?i)\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b", "<mac>", line)
    return re.sub(r"[A-Za-z0-9+/=_\-]{24,}", lambda m: f"<{len(m.group(0))} chars>", line)


def main() -> None:
    cmd, files = sys.argv[1], [Path(p) for p in sys.argv[2:]]
    if cmd == "info":
        for f in files:
            d = f.read_bytes()
            print(f"{f.name}: {len(d)} bytes, {kind(d)}, sha256 {hashlib.sha256(d).hexdigest()[:16]}")
    elif cmd == "passwd":
        for line in files[0].read_text(errors="replace").splitlines():
            parts = line.split(":")
            if len(parts) > 1:
                p = parts[1]
                parts[1] = {"": "<empty>", "x": "x", "*": "*", "!": "!"}.get(p, f"<hash len={len(p)} prefix={p[:3]}>")
            print(":".join(parts))
    elif cmd == "text":
        d = files[0].read_bytes()
        if kind(d) not in ("text", "empty"):
            raise SystemExit(f"not text: {kind(d)}")
        limit = int(sys.argv[3]) if len(sys.argv) > 3 else 200
        for i, line in enumerate(d.decode(errors="replace").splitlines()[:limit], 1):
            print(f"{i:4} {mask(line)}")


if __name__ == "__main__":
    main()
