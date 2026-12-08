"""Command line interface:  python -m openrcsp_sdk.cli --help

Offline commands (no BLE): presets, export, decode
Live commands (needs bleak): scan, info, battery, volume, anc, eq show/apply/next, raw
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from typing import List, Optional

from . import eq as eqmod
from .protocol import (
    ATTR_NAMES,
    OPCODE_NAMES,
    SCENE_DENOISE_MODES,
    VOICE_MODES,
    decode_attrs,
    decode_frame,
)

LED = logging.getLogger("openrcsp_sdk")


# --------------------------------------------------------------------------- #
# offline helpers
# --------------------------------------------------------------------------- #

def cmd_presets(args: argparse.Namespace) -> int:
    freqs = eqmod.APP_FREQS if args.app_freqs else eqmod.DEFAULT_FREQS
    print("mode  name        " + "  ".join(f"{f:>6}" for f in freqs))
    for mode, (name, gains) in sorted(eqmod.PRESETS.items()):
        print(f"{mode:>4}  {name:<11} " + "  ".join(f"{g:>+6}" for g in gains))
    return 0


def _gains_from_args(args: argparse.Namespace) -> List[int]:
    if args.preset is not None:
        return eqmod.preset_gains(args.preset)
    if args.gains:
        vals = [int(x) for x in args.gains.replace(" ", "").split(",") if x != ""]
        if len(vals) != eqmod.EQ_BANDS:
            raise SystemExit(f"--gains needs {eqmod.EQ_BANDS} comma separated dB values")
        return eqmod.clamp_gains(vals)
    raise SystemExit("give --preset N or --gains a,b,c,...")


def cmd_export(args: argparse.Namespace) -> int:
    gains = _gains_from_args(args)
    freqs = eqmod.APP_FREQS if args.app_freqs else eqmod.DEFAULT_FREQS
    if args.format == "camilladsp":
        sys.stdout.write(eqmod.export_camilladsp(gains, freqs, args.q))
    elif args.format == "pipewire":
        sys.stdout.write(eqmod.export_pipewire(gains, freqs, args.q))
    else:
        sys.stdout.write(eqmod.as_req_text(gains, freqs) + "\n")
    return 0


def cmd_decode(args: argparse.Namespace) -> int:
    data = bytes.fromhex(args.hex.replace(" ", "").replace(":", ""))
    try:
        frame = decode_frame(data)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    out = {
        "opcode": f"0x{frame.opcode:02X}",
        "opcode_name": OPCODE_NAMES.get(frame.opcode, "?"),
        "kind": "command" if frame.is_command else "response",
        "has_response": frame.has_response,
        "sn": frame.sn,
        "status": frame.status,
        "payload_hex": frame.payload.hex(),
    }
    if frame.payload:
        try:
            out["attrs"] = [
                {"type": a.type, "name": ATTR_NAMES.get(a.type, "?"), "data": a.data.hex()}
                for a in decode_attrs(frame.payload[1:])
            ]
        except ValueError:
            pass
    print(json.dumps(out, indent=2))
    return 0


def cmd_curve(args: argparse.Namespace) -> int:
    gains = _gains_from_args(args)
    freqs = eqmod.APP_FREQS if args.app_freqs else eqmod.DEFAULT_FREQS
    print(f"{'Hz':>10}  {'dB':>7}")
    for f, db in eqmod.curve_db(gains, freqs, fs=args.fs, q=args.q):
        bar = "#" * max(0, int(round(db * 2 + 24)))
        print(f"{f:>10.0f}  {db:>+7.2f}  {bar}")
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    async def run() -> int:
        try:
            from bleak import BleakScanner
        except ImportError:
            print("scan needs `pip install bleak`", file=sys.stderr)
            return 2

        found = await BleakScanner.discover(timeout=args.timeout)
        for dev in found:
            if not args.all and not args.name.lower() in (dev.name or "").lower():
                continue
            print(f"{dev.address}  rssi={dev.rssi:>4}  name={dev.name!r}")
        return 0

    return asyncio.run(run())


# --------------------------------------------------------------------------- #
# live helpers
# --------------------------------------------------------------------------- #

def _client(args: argparse.Namespace):
    from .client import RcspClient

    return RcspClient(args.address, timeout=args.timeout)


def cmd_info(args: argparse.Namespace) -> int:
    async def run() -> int:
        async with _client(args) as c:
            info = await c.get_target_info()
            print(f"name             {c.device_name}")
            print(f"protocol version {c.protocol_version}")
            print(f"protocol mtu     {c.protocol_mtu}")
            if c.function_mask is not None:
                print(f"function mask    0x{c.function_mask:08X}")
            if c.firmware:
                print(f"firmware (hex)   {c.firmware}")
            if args.raw:
                for k, v in sorted(info.items()):
                    print(f"ltv[{k:>2}]         {v.hex()}")
        return 0

    return asyncio.run(run())


def cmd_battery(args: argparse.Namespace) -> int:
    async def run() -> int:
        async with _client(args) as c:
            print(await c.battery())
        return 0

    return asyncio.run(run())


def cmd_volume(args: argparse.Namespace) -> int:
    async def run() -> int:
        async with _client(args) as c:
            if args.set is not None:
                await c.set_volume(args.set)
            print(await c.volume())
        return 0

    return asyncio.run(run())


def cmd_anc(args: argparse.Namespace) -> int:
    async def run() -> int:
        async with _client(args) as c:
            if args.set:
                mode = {v: k for k, v in VOICE_MODES.items()}[args.set]
                await c.set_anc_mode(mode)
            mode = await c.anc_mode()
            print(VOICE_MODES.get(mode, mode))
        return 0

    return asyncio.run(run())


def cmd_eq_show(args: argparse.Namespace) -> int:
    async def run() -> int:
        async with _client(args) as c:
            value = await c.read_eq()
            presets = await c.read_eq_presets()
            freqs = presets.freqs if presets and presets.freqs else eqmod.DEFAULT_FREQS
            out = {
                "mode": value.mode,
                "dynamic": value.dynamic,
                "freqs_hz": freqs,
                "gains_db": value.gains,
            }
            if presets:
                out["presets"] = [
                    {"mode": e.mode, "dynamic": e.dynamic, "gains_db": e.gains}
                    for e in presets.entries
                ]
            print(json.dumps(out, indent=2))
        return 0

    return asyncio.run(run())


def cmd_eq_apply(args: argparse.Namespace) -> int:
    gains = _gains_from_args(args)

    async def run() -> int:
        async with _client(args) as c:
            await c.write_eq(gains, preset=args.preset, dynamic=args.dynamic)
            value = await c.read_eq()
            print(json.dumps({"mode": value.mode, "gains_db": value.gains}, indent=2))
        return 0

    return asyncio.run(run())


def cmd_eq_next(args: argparse.Namespace) -> int:
    async def run() -> int:
        async with _client(args) as c:
            await c.next_eq_preset()
        return 0

    return asyncio.run(run())


def cmd_raw(args: argparse.Namespace) -> int:
    opcode = int(args.opcode, 0)
    payload = bytes.fromhex(args.payload.replace(" ", "")) if args.payload else b""

    async def run() -> int:
        async with _client(args) as c:
            frame = await c.request(opcode, payload)
            if frame is None:
                print("sent (no reply requested)")
            else:
                print(json.dumps({
                    "status": frame.status,
                    "sn": frame.sn,
                    "payload_hex": frame.payload.hex(),
                }, indent=2))
        return 0

    return asyncio.run(run())


# --------------------------------------------------------------------------- #
# parser
# --------------------------------------------------------------------------- #

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="openrcsp_sdk",
        description="JieLi RCSP earbud tool (EQ, ANC, volume, frames) — see REPORT.md",
    )
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    def live(name: str, help_: str) -> argparse.ArgumentParser:
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("address", help="BLE address, e.g. AA:BB:CC:DD:EE:FF")
        sp.add_argument("--timeout", type=float, default=3.0)
        return sp

    def offline(name: str, help_: str) -> argparse.ArgumentParser:
        return sub.add_parser(name, help=help_)

    def gains_opts(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--preset", type=int, help="bundled preset mode 0..9")
        sp.add_argument("--gains", help="10 comma separated dB values")
        sp.add_argument("--app-freqs", action="store_true", help="use app 30..16k freqs")
        sp.add_argument("--q", type=float, default=eqmod.SOS_DEFAULT_Q)

    sp = offline("presets", "list bundled EQ presets")
    sp.add_argument("--app-freqs", action="store_true")
    sp.set_defaults(func=cmd_presets)

    sp = offline("export", "export EQ to CamillaDSP / PipeWire / text")
    gains_opts(sp)
    sp.add_argument("--format", choices=["camilladsp", "pipewire", "text"], default="camilladsp")
    sp.set_defaults(func=cmd_export)

    sp = offline("curve", "plot the EQ magnitude response (ASCII)")
    gains_opts(sp)
    sp.add_argument("--fs", type=float, default=48000.0)
    sp.set_defaults(func=cmd_curve)

    sp = offline("decode", "decode a raw RCSP frame from hex")
    sp.add_argument("hex")
    sp.set_defaults(func=cmd_decode)

    sp = offline("scan", "scan for nearby earbuds")
    sp.add_argument("--name", default="")
    sp.add_argument("--timeout", type=float, default=8.0)
    sp.add_argument("--all", action="store_true")
    sp.set_defaults(func=cmd_scan)

    sp = live("info", "handshake: name, protocol version, MTU, function mask")
    sp.add_argument("--raw", action="store_true", help="dump all LTV entries")
    sp.set_defaults(func=cmd_info)

    live("battery", "read battery percent").set_defaults(func=cmd_battery)

    sp = live("volume", "read (or set) volume")
    sp.add_argument("--set", type=int)
    sp.set_defaults(func=cmd_volume)

    sp = live("anc", "read (or set) ANC mode")
    sp.add_argument("--set", choices=list(VOICE_MODES.values()))
    sp.set_defaults(func=cmd_anc)

    sp = live("eq-show", "read current EQ value and presets")
    sp.set_defaults(func=cmd_eq_show)

    sp = live("eq-apply", "write EQ (preset or explicit gains)")
    sp.add_argument("--preset", type=int)
    sp.add_argument("--gains")
    sp.add_argument("--dynamic", action="store_true")
    sp.set_defaults(func=cmd_eq_apply)

    live("eq-next", "cycle to the next EQ preset on the device").set_defaults(func=cmd_eq_next)

    sp = live("raw", "send an arbitrary opcode")
    sp.add_argument("--opcode", required=True, help="e.g. 0x07")
    sp.add_argument("--payload", default="", help="hex string")
    sp.set_defaults(func=cmd_raw)

    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        if args.verbose:
            raise
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
