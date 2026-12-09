#!/usr/bin/env python3
"""Generate spec/jieli_commands.json + spec/COMMANDS.md from the decompiled RCSP SDK.

Input: jadx output of ``jl_bluetooth_rcsp_*.aar`` (see JL_SOURCES / --sources).
Output: a machine-readable catalog of every RCSP command — opcode, command
class, parameter/response classes, declared fields (order + Java type) and any
fixed payload size visible in ``getParamData()``.

The catalog is a *map*, not a finished codec: field order/types come from the
decompiled declarations, so implementations must still be verified against the
vendor serializers (as ``commands.py`` / ``ota.py`` do). Re-run with:

    python3 spec/tools/extract_commands.py /path/to/decomp/rcsp/sources
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

DEFAULT_SOURCES = os.environ.get(
    "JL_RCSP_SOURCES", "/tmp/jl-ref/decomp/rcsp/sources")
OUT_JSON = Path(__file__).resolve().parents[1] / "jieli_commands.json"
OUT_MD = Path(__file__).resolve().parents[1] / "COMMANDS.md"

PKG = "com.jieli.bluetooth"
FIELD_RE = re.compile(
    r"^\s*(?:private|protected|public)\s+(?!static)(?!final\s+(?:int|byte|short|String)\s+\w+\s*=)"
    r"([\w.$<>\[\], ]+?)\s+(\w+)\s*(?:=[^;]*)?;", re.M)
SUPER_RE = re.compile(r"super\(\s*(\d+)\s*,")
EXTENDS_RE = re.compile(r"class\s+\w+\s+extends\s+([\w.]+)\s*<\s*([\w.]+)\s*,\s*([\w.]+)\s*>")
ALLOC_RE = re.compile(r"allocate\(\s*(\d+)\s*\)")
PUT_RE = re.compile(r"\.put(?:Int|Short|Long)?\(\s*(?:this\.)?(\w+)")
CONST_RE = re.compile(r"public\s+static\s+final\s+int\s+(CMD_\w+)\s*=\s*(\d+)\s*;")


def read(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def simple(name: str) -> str:
    return name.rsplit(".", 1)[-1].strip()


def fields_of(path: str) -> list:
    out = []
    seen = set()
    for m in FIELD_RE.finditer(read(path)):
        typ, name = m.group(1).strip(), m.group(2).strip()
        if name in seen or name in ("serialVersionUID",):
            continue
        if "(" in typ or typ.startswith(("if", "for", "while", "return")):
            continue
        seen.add(name)
        out.append({"name": name, "java_type": typ})
    return out


WIRE_RE = re.compile(
    r"(?:write|put)\(\s*(?:CHexConver\.)?"
    r"(?:int2byte2|intToBigBytes|intToByte|shortToBigBytes)?\(?\s*(?:this\.)?(\w+)")


def wire_order(path: str) -> list:
    """Field order inside getParamData(), with the encoding used for each."""
    src = read(path)
    m = re.search(r"public\s+byte\[\]\s+getParamData\s*\(\)(.*?)\n    \}", src, re.S)
    if not m:
        return []
    body = m.group(1)
    out = []
    for hit in WIRE_RE.finditer(body):
        field = hit.group(1)
        if field in ("bArr", "byteArrayOutputStream", "r0"):
            continue
        head = body[max(0, hit.start() - 40):hit.end()]
        if "int2byte2" in head:
            enc = "u16be"
        elif "intToBigBytes" in head:
            enc = "u32be"
        elif "shortToBigBytes" in head:
            enc = "i16be"
        elif "intToByte" in head:
            enc = "u8"
        else:
            enc = "raw"
        out.append({"field": field, "encoding": enc})
    return out


def payload_size(path: str) -> int | None:
    src = read(path)
    m = ALLOC_RE.search(src)
    return int(m.group(1)) if m else None


def build(sources: str) -> dict:
    bean = os.path.join(sources, PKG.replace(".", "/"))
    const_path = os.path.join(bean, "constant/Command.java")
    opcode_names = {}
    if os.path.exists(const_path):
        for name, value in CONST_RE.findall(read(const_path)):
            opcode_names.setdefault(int(value), name)

    commands = []
    mapped = set()
    cmd_dir = os.path.join(bean, "bean/command")
    for base, _dirs, files in os.walk(cmd_dir):
        rel = os.path.relpath(base, cmd_dir)
        if any(part in ("param", "response", "parameter") for part in rel.split(os.sep)):
            continue
        for fn in sorted(files):
            if not fn.endswith(".java"):
                continue
            path = os.path.join(base, fn)
            src = read(path)
            if not re.search(r"class\s+\w+\s+extends\s+[\w.\s,<>]*Command", src):
                continue
            m = SUPER_RE.search(src)
            if not m:
                continue
            opcode = int(m.group(1))
            cls = fn[:-5]
            ext = EXTENDS_RE.search(src)
            param = simple(ext.group(2)) if ext else None
            response = simple(ext.group(3)) if ext else None
            entry = {
                "opcode": opcode,
                "opcode_name": opcode_names.get(opcode),
                "command": cls,
                "param": param,
                "response": response,
                "package": (PKG + ".bean.command" + ("." + os.path.relpath(base, cmd_dir).replace(os.sep, ".") if rel not in ("", ".") else "")),
            }
            for kind, cls_name in (("param", param), ("response", response)):
                if not cls_name:
                    continue
                for sub in ("parameter", "response", "base"):
                    cand = os.path.join(bean, "bean", sub, cls_name + ".java")
                    if os.path.exists(cand):
                        entry[f"{kind}_fields"] = fields_of(cand)
                        if kind == "param":
                            wire = wire_order(cand)
                            if wire:
                                entry["param_wire"] = wire
                        size = payload_size(cand)
                        if size:
                            entry[f"{kind}_payload_size"] = size
                        break
            commands.append(entry)
            mapped.add(opcode)

    return {
        "version": 1,
        "generated_from": {
            "repo": "https://github.com/Jieli-Tech/Android-JL_Bluetooth",
            "artifact": "jl_bluetooth_rcsp_V4.2.0_40250-release.aar",
            "method": "jadx decompile + declaration scan (spec/tools/extract_commands.py)",
        },
        "opcode_names": {str(k): v for k, v in sorted(opcode_names.items())},
        "commands": sorted(commands, key=lambda c: (c["opcode"], c["command"])),
        "opcodes_without_command_class": sorted(
            name for value, name in opcode_names.items() if value not in mapped),
    }


def render_md(catalog: dict) -> str:
    lines = [
        "# RCSP command catalog",
        "",
        "Generated by `spec/tools/extract_commands.py` from the official "
        "`jl_bluetooth_rcsp` 4.2.0 AAR (jadx). Field order/types come from the "
        "decompiled declarations; verify against the vendor serializer before "
        "relying on a payload layout (see `commands.py`, `ota.py`).",
        "",
        f"Commands with an opcode: **{len(catalog['commands'])}**",
        "",
        "| Op | Vendor name | Command class | Param | Response | Param payload |",
        "|---|---|---|---|---|---|",
    ]
    for c in catalog["commands"]:
        size = c.get("param_payload_size")
        lines.append(
            f"| `0x{c['opcode']:02X}` | `{c['opcode_name'] or '?'}` | "
            f"`{c['command']}` | `{c['param'] or '-'}` | `{c['response'] or '-'}` | "
            f"{('`' + str(size) + ' B`') if size else '-'} |")
    if catalog["opcodes_without_command_class"]:
        lines += ["", "## Opcodes without a command class", ""]
        lines += [f"* `{name}`" for name in catalog["opcodes_without_command_class"]]
    return "\n".join(lines) + "\n"


def main() -> int:
    sources = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SOURCES
    if not os.path.isdir(sources):
        print(f"missing decompiled sources: {sources}", file=sys.stderr)
        return 2
    catalog = build(sources)
    OUT_JSON.write_text(json.dumps(catalog, indent=1, sort_keys=True))
    OUT_MD.write_text(render_md(catalog))
    print(f"wrote {OUT_JSON} ({OUT_JSON.stat().st_size} B)")
    print(f"wrote {OUT_MD} ({OUT_MD.stat().st_size} B)")
    print(f"commands: {len(catalog['commands'])}, "
          f"opcode names: {len(catalog['opcode_names'])}, "
          f"unsurfaced: {len(catalog['opcodes_without_command_class'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
