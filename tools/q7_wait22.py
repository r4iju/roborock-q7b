"""Wait until the robot answers on port 22 after a restart.

  q7_wait22.py [HOST] [SECONDS]

HOST defaults to Q7_HOST (environment, else ~/.config/roborock-q7b/q7.env). With Q7_JUMP set,
the jump host also watches the robot, for networks this machine cannot reach directly.
Exit codes: 0 port 22 answers directly, 2 no host, 3 it answers only through the jump host,
4 the robot is back on the network but port 22 stays closed, 5 timeout.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path


def setting(name: str) -> str:
    if name in os.environ:
        return os.environ[name]
    env_file = Path.home() / ".config" / "roborock-q7b" / "q7.env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() == name:
                return value.strip()
    return ""


HOST = sys.argv[1] if len(sys.argv) > 1 else setting("Q7_HOST")
LIMIT = float(sys.argv[2]) if len(sys.argv) > 2 else 1500
JUMP = setting("Q7_JUMP")
if not HOST:
    print("set Q7_HOST or pass the robot's address", file=sys.stderr)
    sys.exit(2)


def direct_banner() -> str | None:
    try:
        with socket.create_connection((HOST, 22), timeout=2) as s:
            s.settimeout(3)
            return s.recv(40).decode(errors="replace").strip() or None
    except OSError:
        return None


def on_jump(command: str) -> list[str]:
    r = subprocess.run(["ssh", "-o", "ConnectTimeout=6", JUMP, command],
                       capture_output=True, text=True, timeout=30)
    return r.stdout.strip().splitlines()


start = time.monotonic()
went_down = False
while time.monotonic() - start < LIMIT:
    if banner := direct_banner():
        print(f"direct: {banner} after {time.monotonic() - start:.0f}s")
        sys.exit(0)
    if JUMP:
        lines = on_jump(f"ping -c1 -W1 {HOST} >/dev/null 2>&1 && echo up || echo down; "
                        f"nc -w 2 {HOST} 22 </dev/null 2>/dev/null | head -c 40")
        state = lines[0] if lines else "?"
        if state == "down" and not went_down:
            went_down = True
            print(f"robot went off the network after {time.monotonic() - start:.0f}s", flush=True)
        if len(lines) > 1 and lines[1].startswith("SSH-"):
            print(f"via jump host only: {lines[1]} after {time.monotonic() - start:.0f}s")
            sys.exit(3)
        if went_down and state == "up":
            # back on the network; give sshd a little time, then report if still closed
            back = time.monotonic()
            while time.monotonic() - back < 60:
                if banner := direct_banner():
                    print("direct:", banner)
                    sys.exit(0)
                seen = on_jump(f"nc -w 2 {HOST} 22 </dev/null 2>/dev/null | head -c 40")
                if seen and seen[0].startswith("SSH-"):
                    print("via jump host only:", seen[0])
                    sys.exit(3)
                time.sleep(5)
            print("robot is back on the network but port 22 stays closed")
            sys.exit(4)
    time.sleep(6)
print("timed out waiting")
sys.exit(5)
