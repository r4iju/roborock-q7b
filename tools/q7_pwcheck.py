"""Does the credential the factory getter returned match the robot's root password hash?

Reads the newest recon file and the pulled shadow file. Prints only yes/no and
which candidate form matched, never a value. On a match, stores the password in
root_password (0600) next to this project's other private files.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

BASE = Path.home() / ".config" / "roborock-q7b"


def md5crypt(password: bytes, salt: str) -> str:
    r = subprocess.run(["openssl", "passwd", "-1", "-salt", salt, "-stdin"], input=password + b"\n",
                       capture_output=True, check=True)
    return r.stdout.decode().strip()


def main() -> None:
    shadow = sorted((BASE / "pulls").glob("etc_shadow-*.raw"))[-1].read_text(errors="replace")
    root = next(line for line in shadow.splitlines() if line.startswith("root:")).split(":")[1]
    _, scheme, salt, digest = root.split("$")
    print(f"root hash: scheme ${scheme}$, salt length {len(salt)}, digest length {len(digest)}")

    recon = json.loads(sorted(BASE.glob("recon-*.json"))[-1].read_text())
    cred = recon["getters"]["stored_credential"]
    print("stored_credential fields:", sorted(cred))
    raw = bytes.fromhex(cred["raw_hex"])
    print("raw length:", len(raw))

    cands: dict[str, bytes] = {}
    runs = re.findall(rb"[\x21-\x7e]{4,}", raw)
    print("printable runs (lengths):", [len(r) for r in runs])
    for i, run in enumerate(runs):
        cands[f"run{i}"] = run
        for n in (8, 12, 16, 24, 32):
            if len(run) > n:
                cands[f"run{i}[:{n}]"] = run[:n]
                cands[f"run{i}[-{n}:]"] = run[-n:]
    for off in range(0, min(len(raw), 12)):
        tail = raw[off:].split(b"\x00")[0]
        if tail:
            cands[f"raw[{off}:]cstr"] = tail
    for k, v in cred.items():
        if isinstance(v, str) and k != "raw_hex":
            cands[f"field:{k}"] = v.encode()
    for name, cand in list(cands.items()):
        cands[name + "+strip"] = cand.strip()
    hit = None
    for name, cand in cands.items():
        if md5crypt(cand, salt) == root:
            hit = (name, cand)
            break
    print("candidates tried:", len(cands))
    if hit:
        path = BASE / "root_password"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(hit[1])
        print(f"MATCH: {hit[0]} (length {len(hit[1])}); saved to {path.name}")
    else:
        print("no match")


if __name__ == "__main__":
    main()
