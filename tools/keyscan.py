"""Test every 16-byte window (and every 32-hex-char string) in files against the pinned OTA key hash."""
import hashlib, os, re, sys
TARGET = bytes.fromhex("a02bdcf7b3afdb5b0dce179326d81839c9d04d5bfb47fd318aba777633b01f5e")
sha = hashlib.sha256
total = 0
for root in sys.argv[1:]:
    paths = [root] if os.path.isfile(root) else [os.path.join(d, f) for d, _, fs in os.walk(root) for f in fs]
    for path in paths:
        if os.path.islink(path) or not os.path.isfile(path):
            continue
        data = open(path, "rb").read()
        total += len(data)
        for i in range(len(data) - 15):
            w = data[i:i + 16]
            if sha(w).digest() == TARGET:
                print("KEY FOUND raw", path, hex(i)); sys.exit(0)
        for m in re.finditer(rb"(?=([0-9a-fA-F]{32}))", data):
            if sha(bytes.fromhex(m.group(1).decode())).digest() == TARGET:
                print("KEY FOUND hex", path, hex(m.start())); sys.exit(0)
print("no match in", total, "bytes")
