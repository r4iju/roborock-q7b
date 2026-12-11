"""Send one factory command with an empty payload and report what changes. usage: probe80.py <cmd-hex>"""
import socket, struct, sys, time, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import q7_recon as r
HOST = "192.168.5.1"
cmd = int(sys.argv[1], 16)
KEY = [21, 22, 23, 80, 443, 2222, 5555, 8022, 8883]
print("before:", r.scan(HOST, 1.0, KEY + [53, 6001]))
frames = []
with socket.create_connection((HOST, 6001), timeout=4) as s:
    s.sendall(r.HEADER.pack(r.TCP_MAGIC, cmd << 8, 0, 0))
    s.settimeout(3)
    buf = b""
    end = time.monotonic() + 3
    try:
        while time.monotonic() < end:
            b = s.recv(4096)
            if not b: break
            buf += b
    except OSError:
        pass
pos = 0
while pos + 16 <= len(buf):
    magic, word, length, _ = r.HEADER.unpack_from(buf, pos)
    if magic != r.TCP_MAGIC: break
    frames.append((word >> 8, length))
    pos += 16 + length
from collections import Counter
print("frames seen (cmd, len):", dict(Counter(frames)))
time.sleep(2)
print("after key ports:", r.scan(HOST, 1.0, KEY + [53, 6001]))
