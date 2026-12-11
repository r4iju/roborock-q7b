"""Disassemble named functions of an ARM/Thumb ELF with string, call and PLT annotations.

usage: dis.py <elf> <symbol-substring-or-0xaddr[:size]> [...]
"""
import struct, subprocess, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from elfx import Elf
import capstone

def full_syms(e):
    """dynsym with the Thumb bit kept: addr -> (name, size, thumb)."""
    out = {}
    _, off, size, _ = e.sections[".dynsym"]
    _, soff, _, _ = e.sections[".dynstr"]
    d = e.d
    names = []
    for i in range(size // 16):
        name, value, sz, info, other, shndx = struct.unpack_from("<IIIBBH", d, off + i * 16)
        n = d[soff + name:d.index(b"\0", soff + name)].decode()
        names.append(n)
        if value and n and (info & 0xF) == 2:
            out[value & ~1] = (n, sz, value & 1)
    return out, names

def plt_map(e, names):
    """PLT stub address -> imported symbol name, by decoding each ARM stub's GOT slot."""
    d = e.d
    _, roff, rsize, _ = e.sections[".rel.plt"]
    got2name = {}
    for i in range(rsize // 8):
        r_off, r_info = struct.unpack_from("<II", d, roff + i * 8)
        got2name[r_off] = names[r_info >> 8]
    paddr, poff, psize, _ = e.sections[".plt"]
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_ARM)
    md.detail = True
    out = {}
    pos = paddr + 20
    end = paddr + psize
    while pos < end:
        w, = struct.unpack_from("<I", d, poff + pos - paddr)
        start = pos
        if (w & 0xFFFF) == 0x4778:  # thumb "bx pc; nop" prefix
            pos += 4
        ins = list(md.disasm(d[poff + pos - paddr:poff + pos - paddr + 12], pos))
        if len(ins) < 3:
            pos += 4
            continue
        try:
            a = pos + 8 + ins[0].operands[2].imm
            a += ins[1].operands[2].imm
            a += ins[2].operands[1].mem.disp
        except Exception:
            pos += 4
            continue
        name = got2name.get(a)
        if name:
            out[start] = name
            out[pos] = name
        pos += 12
    return out

def cstr(e, addr, limit=160):
    ra, ro, rs, _ = e.sections[".rodata"]
    if not (ra <= addr < ra + rs):
        return None
    o = ro + addr - ra
    end = e.d.find(b"\0", o, o + limit)
    if end < 0:
        end = o + limit
    s = e.d[o:end]
    if len(s) < 2 or any(c < 9 or c > 126 for c in s):
        return None
    return s.decode("ascii", "replace")

def demangle(n):
    try:
        return subprocess.run(["c++filt", n], capture_output=True, text=True).stdout.strip()
    except Exception:
        return n

def dis(e, syms, plt, addr, size, thumb=True, out=sys.stdout):
    ta, to, ts, _ = e.sections[".text"]
    code = e.d[to + addr - ta:to + addr - ta + size]
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB if thumb else capstone.CS_MODE_ARM)
    md.detail = True
    md.skipdata = True
    regs = {}
    dcache = {}
    A = capstone.arm
    pcoff = 4 if thumb else 8
    def describe(v):
        s = cstr(e, v)
        if s is not None:
            return f'= {v:#x} "{s}"'
        n = syms.get(v & ~1)
        if n:
            if n[0] not in dcache: dcache[n[0]] = demangle(n[0])
            return f"= {v:#x} &{dcache[n[0]][:90]}"
        return f"= {v:#x}"
    for ins in md.disasm(code, addr):
        note = ""
        m = ins.mnemonic
        ops = ins.op_str
        try:
            o = ins.operands
            if m[0] == "b" and o and o[0].type == A.ARM_OP_IMM and not m.startswith("bic"):
                t = o[0].imm & 0xFFFFFFFF
                n = plt.get(t) or (syms.get(t & ~1) or (None,))[0]
                if n:
                    if n not in dcache: dcache[n] = demangle(n)
                    note = "-> " + dcache[n][:110]
                if m.startswith("bl"):
                    for r in (A.ARM_REG_R0, A.ARM_REG_R1, A.ARM_REG_R2, A.ARM_REG_R3, A.ARM_REG_IP, A.ARM_REG_LR):
                        regs.pop(r, None)
            elif m.startswith("ldr") and len(o) == 2 and o[1].type == A.ARM_OP_MEM and o[1].mem.base == A.ARM_REG_PC and o[1].mem.index == 0:
                pc = ins.address + pcoff
                if thumb: pc &= ~3
                raw = e.read(pc + o[1].mem.disp, 4)
                if raw:
                    v, = struct.unpack("<I", raw)
                    regs[o[0].reg] = v
                    note = describe(v) if thumb else f"lit {v:#x}"
            elif m.startswith("ldr") and len(o) == 2 and o[1].type == A.ARM_OP_MEM and o[1].mem.base in regs and (o[1].mem.index in regs or o[1].mem.index == 0):
                a = (regs[o[1].mem.base] + (regs[o[1].mem.index] if o[1].mem.index else o[1].mem.disp)) & 0xFFFFFFFF
                raw = e.read(a, 4)
                regs.pop(o[0].reg, None)
                if raw:
                    v, = struct.unpack("<I", raw)
                    ga, go, gs, _ = e.sections[".got"]
                    if ga <= a < ga + gs:
                        regs[o[0].reg] = v
                        note = "got " + describe(v)
            elif m == "add" and len(o) == 3 and o[1].type == A.ARM_OP_REG and o[1].reg == A.ARM_REG_PC and o[2].type == A.ARM_OP_REG and o[2].reg in regs:
                v = (regs[o[2].reg] + ins.address + pcoff) & 0xFFFFFFFF
                regs[o[0].reg] = v
                note = describe(v)
            elif m in ("movw", "mov") and len(o) == 2 and o[1].type == A.ARM_OP_IMM:
                regs[o[0].reg] = o[1].imm & 0xFFFFFFFF
            elif m == "mov" and len(o) == 2 and o[1].type == A.ARM_OP_REG and o[1].reg in regs:
                regs[o[0].reg] = regs[o[1].reg]
            elif m == "movt" and len(o) == 2:
                r = o[0].reg
                v = (regs.get(r, 0) & 0xFFFF) | ((o[1].imm & 0xFFFF) << 16)
                regs[r] = v
                note = describe(v)
            elif o and o[0].type == A.ARM_OP_REG and not m.startswith(("cmp", "tst", "str", "push", "b", "cmn", "teq")):
                regs.pop(o[0].reg, None)
        except Exception as ex:
            note = f"?{ex}"
        out.write(f"{ins.address:08x}  {m:8s} {ops:40s} {note}\n")

def main():
    e = Elf(sys.argv[1])
    syms, names = full_syms(e)
    plt = plt_map(e, names)
    for want in sys.argv[2:]:
        if want.startswith("0x"):
            a, _, s = want.partition(":")
            a = int(a, 16)
            print(f"\n==== {a:#x}")
            dis(e, syms, plt, a & ~1, int(s, 0) if s else 256)
            continue
        for addr, (n, sz, t) in sorted(syms.items()):
            if want in n:
                print(f"\n==== {demangle(n)}  @ {addr:#x} size {sz} {'thumb' if t else 'arm'}")
                dis(e, syms, plt, addr, sz, bool(t))

if __name__ == "__main__":
    main()
