"""Carve the gzip member out of an aPKG file and describe the SStarOta inside."""
import re, struct, sys, zlib
src, out = sys.argv[1], sys.argv[2]
data = open(src, "rb").read()
off = data.find(b"\x1f\x8b\x08")
d = zlib.decompressobj(31)
dec = d.decompress(data[off:])
open(out, "wb").write(dec)
print("sstarota bytes", len(dec), "trailing", len(d.unused_data))
print("prefix", dec[:28].hex())
chk, a, ver, b, c, begin_len, end_len = struct.unpack_from("<7I", dec)
print("header fields", hex(chk), a, ver, b, c, begin_len, end_len)
for m in re.finditer(rb"#!/bin/sh", dec):
    print("script at", hex(m.start()))
for magic, name in ((b"hsqs", "squashfs"), (b"UBI#", "ubi"), (b"\x27\x05\x19\x56", "uImage"), (b"\x53\xef", "ext-magic?"), (b"\x5d\x00\x00", "lzma?"), (b"\xfd7zXZ\x00", "xz")):
    hits = [m.start() for m in re.finditer(re.escape(magic), dec)]
    if name in ("ext-magic?", "lzma?"): print(name, len(hits)); continue
    print(name, len(hits), [hex(h) for h in hits[:8]])
