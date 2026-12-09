#!/usr/bin/env python3
"""Extract protocol metadata from an iOS Mach-O framework (pure stdlib).

JieLi ships the iOS SDK as `.xcframework` binaries.  This pulls the Objective-C
class/selector tables, C strings and mangled Swift symbols out of the Mach-O so
the iOS protocol surface can be cross-checked against the Android AAR.

    python3 spec/tools/macho_extract.py <binary> [--json out.json]
"""
from __future__ import annotations

import json
import re
import struct
import sys
from typing import Dict, List, Optional

FAT_MAGIC = 0xCAFEBABE
FAT_MAGIC_64 = 0xCAFEBABF
MH_MAGIC_64 = 0xFEEDFACF

LC_SEGMENT_64 = 0x19
LC_SYMTAB = 0x2


class MachO:
    def __init__(self, blob: bytes, offset: int = 0) -> None:
        self.blob = blob
        self.base = offset
        magic = struct.unpack_from("<I", blob, offset)[0]
        magic_be = struct.unpack_from(">I", blob, offset)[0]
        if magic == MH_MAGIC_64:
            endian = "<"
        elif magic_be == MH_MAGIC_64:
            endian = ">"
        else:
            raise ValueError(f"not a 64-bit Mach-O (magic 0x{magic:08x})")
        self.endian = endian
        (_, self.cputype, self.cpusubtype, self.filetype, ncmds,
         sizeofcmds, self.flags, _reserved) = struct.unpack_from(
            endian + "IiiIIIII", blob, offset)
        self.ncmds = ncmds
        self.sections: Dict[str, tuple] = {}
        self.symtab: Optional[tuple] = None
        self._parse_load_commands(offset + 32)

    def _parse_load_commands(self, off: int) -> None:
        e = self.endian
        for _ in range(self.ncmds):
            cmd, cmdsize = struct.unpack_from(e + "II", self.blob, off)
            if cmd == LC_SEGMENT_64:
                segname = self.blob[off + 8:off + 24].rstrip(b"\x00").decode("ascii", "replace")
                nsects = struct.unpack_from(e + "I", self.blob, off + 64)[0]
                sect_off = off + 72
                for _i in range(nsects):
                    sect = self.blob[sect_off:sect_off + 16].rstrip(b"\x00").decode("ascii", "replace")
                    (addr, size, offset, align, reloff, nreloc, flags,
                     _r1, _r2, _r3) = struct.unpack_from(e + "QQIIIIIIII", self.blob, sect_off + 32)
                    self.sections[f"{segname},{sect}"] = (offset, size)
                    sect_off += 80
            elif cmd == LC_SYMTAB:
                symoff, nsyms, stroff, strsize = struct.unpack_from(e + "IIII", self.blob, off + 8)
                self.symtab = (symoff, nsyms, stroff, strsize)
            off += cmdsize

    def section(self, name: str) -> bytes:
        info = self.sections.get(name)
        if not info:
            return b""
        offset, size = info
        return self.blob[offset:offset + size]

    def cstrings(self, section: str = "__TEXT,__cstring") -> List[str]:
        data = self.section(section)
        return [s.decode("utf-8", "replace") for s in data.split(b"\x00") if len(s) >= 2]

    def symtab_names(self) -> List[str]:
        if not self.symtab:
            return []
        symoff, nsyms, stroff, strsize = self.symtab
        e = self.endian
        strings = self.blob[stroff:stroff + strsize]
        out = []
        for i in range(nsyms):
            n_strx = struct.unpack_from(e + "I", self.blob, symoff + i * 16)[0]
            if not n_strx or n_strx >= len(strings):
                continue
            end = strings.find(b"\x00", n_strx)
            if end < 0:
                continue
            out.append(strings[n_strx:end].decode("utf-8", "replace"))
        return out


def slices(blob: bytes) -> List[tuple]:
    """(offset, size) for each architecture in a FAT binary, or one for thin."""
    magic_be = struct.unpack_from(">I", blob, 0)[0]
    if magic_be in (FAT_MAGIC, FAT_MAGIC_64):
        nfat = struct.unpack_from(">I", blob, 4)[0]
        out = []
        for i in range(nfat):
            if magic_be == FAT_MAGIC:
                _cpu, _sub, off, size, _align = struct.unpack_from(">iiIII", blob, 8 + i * 20)
            else:
                _cpu, _sub, off, size, _align, _res = struct.unpack_from(">iiQQII", blob, 8 + i * 32)
            out.append((off, size))
        return out
    return [(0, len(blob))]


SWIFT_RE = re.compile(r"^_[A-Za-z0-9_$]*\$s[A-Za-z0-9_$]+$|^\$s[A-Za-z0-9_$]+$")
PROTOCOL_HINTS = (
    "ota", "update", "firmware", "flag", "block", "offset", "auth", "rcsp",
    "eq", "anc", "battery", "adv", "settings", "sysinfo", "cmd", "opcode",
)


def main() -> int:
    path = sys.argv[1]
    out_path = None
    if "--json" in sys.argv:
        out_path = sys.argv[sys.argv.index("--json") + 1]
    blob = open(path, "rb").read()

    result = {"binary": path, "slices": []}
    for off, size in slices(blob):
        macho = MachO(blob, off)
        classes = [s.decode("utf-8", "replace")
                   for s in macho.section("__TEXT,__objc_classname").split(b"\x00") if s]
        methods = [s.decode("utf-8", "replace")
                   for s in macho.section("__TEXT,__objc_methname").split(b"\x00") if s]
        types = [s.decode("utf-8", "replace")
                 for s in macho.section("__TEXT,__objc_methtype").split(b"\x00") if s]
        strings = macho.cstrings()
        interesting = sorted({s for s in strings if any(h in s.lower() for h in PROTOCOL_HINTS)})
        swift = sorted({n for n in macho.symtab_names() if SWIFT_RE.match(n)})

        entry = {
            "offset": off,
            "size": size,
            "cputype": macho.cputype,
            "sections": {k: v[1] for k, v in macho.sections.items()},
            "objc_classes": sorted(set(classes)),
            "objc_methods": sorted(set(methods)),
            "objc_method_types": sorted(set(types)),
            "protocol_strings": interesting,
            "swift_symbols": swift,
        }
        result["slices"].append(entry)

        print(f"== slice @0x{off:x} ({size} B, cputype {macho.cputype})")
        print(f"   sections: {len(macho.sections)}  objc_classes: {len(entry['objc_classes'])} "
              f"objc_methods: {len(entry['objc_methods'])}  swift: {len(swift)}")
        for name in entry["objc_classes"][:12]:
            print(f"     class {name}")
        for name in entry["objc_methods"][:10]:
            print(f"     sel   {name}")
        for s in interesting[:10]:
            print(f"     str   {s[:90]}")

    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=1, sort_keys=True)
        print(f"wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
