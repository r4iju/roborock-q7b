"""Read-only backup of the robot's flash to ~/.config/roborock-q7b/backup/<stamp>/ (0700/0600).

Every mtd partition is read with dd over SSH and checked against an md5 the robot
computes of the same partition. Then /userdata is saved as a tar archive.
Prints names, sizes and match results only.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

BASE = Path.home() / ".config" / "roborock-q7b"
SSH = str(BASE / "tools" / "q7_ssh.sh")
ENV = dict(os.environ)


def remote(cmd: str, timeout: int = 900) -> bytes:
    return subprocess.run([SSH, cmd], env=ENV, capture_output=True, timeout=timeout, check=True).stdout


def fetch(cmd: str, path: Path, timeout: int = 1800) -> tuple[int, str]:
    digest, size = hashlib.md5(), 0
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as out, subprocess.Popen([SSH, cmd], env=ENV, stdout=subprocess.PIPE,
                                                      stderr=subprocess.DEVNULL) as proc:
        while chunk := proc.stdout.read(1 << 16):
            out.write(chunk); digest.update(chunk); size += len(chunk)
        proc.wait(timeout=timeout)
    return size, digest.hexdigest()


def main() -> None:
    out_dir = BASE / "backup" / time.strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(mode=0o700, parents=True)
    table = remote("cat /proc/mtd").decode()
    (out_dir / "proc_mtd.txt").write_text(table)
    os.chmod(out_dir / "proc_mtd.txt", 0o600)
    bad = 0
    for line in table.splitlines()[1:]:
        dev, size_hex, _erase, name = line.split(maxsplit=3)
        dev, want, name = dev.rstrip(":"), int(size_hex, 16), name.strip('"')
        path = out_dir / f"{dev}_{name}.bin"
        start = time.monotonic()
        size, local = fetch(f"dd if=/dev/{dev} bs=131072 2>/dev/null", path)
        there = remote(f"md5sum /dev/{dev}").decode().split()[0]
        ok = size == want and local == there
        bad += not ok
        print(f"{dev:6} {name:16} {size:>9} of {want:>9}  md5 {'match' if local == there else 'DIFFERENT'}"
              f"  {'ok' if ok else 'PROBLEM'}  {time.monotonic() - start:.0f}s", flush=True)
    start = time.monotonic()
    size, local = fetch("tar czf - -C / userdata 2>/dev/null", out_dir / "userdata.tgz")
    print(f"userdata.tgz {size} bytes, md5 {local[:12]}, {time.monotonic() - start:.0f}s")
    listing = remote("ls -laR /oem /etc/init.d /userdata 2>/dev/null")
    (out_dir / "listing.txt").write_bytes(listing)
    os.chmod(out_dir / "listing.txt", 0o600)
    print("saved to", out_dir, "| problems:", bad)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
