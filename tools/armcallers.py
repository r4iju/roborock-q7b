"""Find ARM-mode BL/B call sites to symbols matching substrings. usage: armcallers.py <elf> <substr>..."""
import struct, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from elfx import Elf
import armdis
e = Elf(sys.argv[1])
syms, names = armdis.full_syms(e)
plt = armdis.plt_map(e, names)
targets = {}
for a, (n, sz, t) in syms.items():
    if any(w in n for w in sys.argv[2:]): targets[a] = n
for a, n in plt.items():
    if any(w == n for w in sys.argv[2:]): targets[a] = n + "@plt"
ta, to, ts, _ = e.sections[".text"]
d = e.d
starts = sorted(syms)
import bisect
for i in range(0, ts - 3, 4):
    w, = struct.unpack_from("<I", d, to + i)
    if (w >> 24) & 0xE == 0xA and (w >> 28) != 0xF:
        off = w & 0xFFFFFF
        if off & 0x800000: off -= 0x1000000
        dest = (ta + i + 8 + off * 4) & 0xFFFFFFFF
        if dest in targets:
            src = ta + i
            j = bisect.bisect_right(starts, src) - 1
            fn = syms[starts[j]]
            inside = src < starts[j] + fn[1]
            print(f"{src:#x} {'bl' if (w>>24)&1 else 'b '} {targets[dest][:50]:50s} in {armdis.demangle(fn[0])[:100] if inside else '?'} +{src-starts[j]:#x}")
