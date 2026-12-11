"""Find ARM-mode PC-relative references (ldr rX,[pc,#n]; add rX,pc,rX) to strings containing given substrings.
usage: strxref.py <elf> <substring>..."""
import struct, sys, os, bisect
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from elfx import Elf
import armdis
e = Elf(sys.argv[1]); d = e.d
syms, names = armdis.full_syms(e)
starts = sorted(syms)
ra, ro, rs, _ = e.sections[".rodata"]
rod = d[ro:ro + rs]
want = {}
for w in sys.argv[2:]:
    p = rod.find(w.encode())
    while p >= 0:
        b = rod.rfind(b"\0", 0, p) + 1
        want[ra + b] = rod[b:rod.find(b"\0", b)].decode("ascii", "replace").strip()
        p = rod.find(w.encode(), p + 1)
ta, to, ts, _ = e.sections[".text"]
words = struct.unpack_from(f"<{ts // 4}I", d, to)
for i, w in enumerate(words):
    # add rd, pc, rm  (rd == rm): e08f?00? ; any cond
    if (w & 0x0FFF0FF0) == 0x008F0000 and ((w >> 12) & 0xF) == (w & 0xF) or (w & 0x0FFF0FF0) == 0x008F0000:
        rm = w & 0xF
        for j in range(i - 1, max(i - 16, -1), -1):
            x = words[j]
            if (x & 0x0F7F0000) == 0x051F0000 and ((x >> 12) & 0xF) == rm:
                disp = x & 0xFFF
                if not (x >> 23) & 1: disp = -disp
                la = ta + j * 4 + 8 + disp
                o = la - ta
                if 0 <= o < ts - 3:
                    v = (struct.unpack_from("<I", d, to + o)[0] + ta + i * 4 + 8) & 0xFFFFFFFF
                    if v in want:
                        src = ta + i * 4
                        k = bisect.bisect_right(starts, src) - 1
                        fn = syms[starts[k]]
                        print(f"{src:#x} in {armdis.demangle(fn[0])[:90]} +{src - starts[k]:#x}: {want[v][:70]!r}")
                break
