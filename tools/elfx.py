"""Minimal ELF32 helpers: sections, dynamic symbols, vaddr reads, Thumb call-site search."""
import bisect, struct, subprocess

class Elf:
    def __init__(self, path):
        self.d = open(path, "rb").read()
        d = self.d
        shoff, = struct.unpack_from("<I", d, 0x20)
        shentsize, shnum, shstrndx = struct.unpack_from("<HHH", d, 0x2E)
        raw = [struct.unpack_from("<10I", d, shoff + i * shentsize) for i in range(shnum)]
        stro = raw[shstrndx][4]
        self.sections = {}
        for name, typ, flags, addr, off, size, link, info, align, entsize in raw:
            n = d[stro + name:d.index(b"\0", stro + name)].decode()
            self.sections[n] = (addr, off, size, typ)
        self.syms = []
        if ".dynsym" in self.sections:
            _, off, size, _ = self.sections[".dynsym"]
            _, soff, _, _ = self.sections[".dynstr"]
            for i in range(size // 16):
                name, value, sz, info, other, shndx = struct.unpack_from("<IIIBBH", d, off + i * 16)
                n = d[soff + name:d.index(b"\0", soff + name)].decode()
                if value and n:
                    self.syms.append((value & ~1, sz, n))
        self.syms.sort()
        self.addrs = [s[0] for s in self.syms]

    def off(self, vaddr):
        for addr, off, size, typ in self.sections.values():
            if addr and addr <= vaddr < addr + size and typ != 8:
                return off + vaddr - addr
        return None

    def read(self, vaddr, n):
        o = self.off(vaddr)
        return None if o is None else self.d[o:o + n]

    def sym_at(self, vaddr):
        i = bisect.bisect_right(self.addrs, vaddr) - 1
        if i >= 0:
            a, sz, n = self.syms[i]
            if vaddr < a + max(sz, 1):
                return n, vaddr - a
        return None, 0

    def find(self, name):
        return [(a, sz) for a, sz, n in self.syms if n == name]

    def plt(self):
        """Map PLT stub address -> imported name using llvm objdump's labels."""
        return {}

def demangle(names):
    out = subprocess.run(["c++filt"], input="\n".join(names), capture_output=True, text=True).stdout.split("\n")
    return dict(zip(names, out))

def thumb_calls(elf, targets):
    """Find Thumb BL/BLX instructions whose destination is in targets."""
    addr, off, size, _ = elf.sections[".text"]
    d = elf.d
    hits = []
    for i in range(0, size - 3, 2):
        h1, h2 = struct.unpack_from("<HH", d, off + i)
        if h1 & 0xF800 != 0xF000 or h2 & 0xC000 != 0xC000:
            continue
        s = (h1 >> 10) & 1
        j1, j2 = (h2 >> 13) & 1, (h2 >> 11) & 1
        i1, i2 = 1 - (j1 ^ s), 1 - (j2 ^ s)
        imm = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
        if s:
            imm -= 1 << 25
        pc = addr + i + 4
        if h2 & 0x1000:
            dest = pc + imm
        else:
            dest = (pc & ~3) + (imm & ~3)
        if dest in targets:
            hits.append((addr + i, dest))
    return hits
