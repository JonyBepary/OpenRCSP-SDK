# openrcsp

Python implementation of the **JieLi (RCSP) earbud protocol** recovered from the
Hoco Music Android app (`com.hyst.hoco` 1.3.27-gp). See [`../REPORT.md`](../REPORT.md)
for the full reverse-engineering write-up (frame layouts, opcodes, attribute ids,
EQ encodings, preset tables, evidence paths).

Scope:

* RCSP frame codec (encode/decode/incremental reassembly) — no dependencies
* settings channel (`GetSysInfo` 0x07 / `SetSysInfo` 0x08) with attribute TLVs
* EQ: read/write value + presets, 10 bands, −12…+12 dB, dynamic presets
* ANC / voice mode, volume, battery, media keys, MTU, reboot
* Linux audio exporters: **CamillaDSP**, **PipeWire filter-chain**, plain filter list
* CLI for live control and offline use

Live BLE needs [`bleak`](https://pypi.org/project/bleak/) (`pip install bleak`).
Everything else (codec, EQ data, exporters, decode) is pure standard library, so
the protocol layer ports cleanly to C/Rust/Go.

---

## Install / run

```bash
cd /home/jony/earbud
python3 -m unittest discover -s openrcsp/tests -t .   # 18 self-tests, no hardware
python3 -m openrcsp_sdk.cli --help
```

Optional shortcut:

```bash
pip install -e .        # provides the `hoco-rcsp` entry point (pyproject.toml)
```

---

## CLI

```bash
# offline
hoco-rcsp presets                                  # the bundled EQ tuning table
hoco-rcsp export --preset 3 --format camilladsp    # CamillaDSP YAML
hoco-rcsp export --preset 3 --format pipewire      # PipeWire filter-chain sink
hoco-rcsp export --gains 6,5,0,-5,-4,0,6,8,8,7 --format text
hoco-rcsp curve --preset 8                         # ASCII magnitude response
hoco-rcsp decode FEDCBAC00700062AFF00000010EF      # pretty-print a frame

# live (needs bleak, adapter on, earbuds connected/paired)
hoco-rcsp scan --name hoco
hoco-rcsp info AA:BB:CC:DD:EE:FF --raw             # handshake: name, ver, MTU, function mask
hoco-rcsp battery AA:BB:CC:DD:EE:FF
hoco-rcsp volume AA:BB:CC:DD:EE:FF --set 12
hoco-rcsp anc AA:BB:CC:DD:EE:FF --set anc          # off | anc | transparency
hoco-rcsp eq-show AA:BB:CC:DD:EE:FF                # current value + device presets
hoco-rcsp eq-apply AA:BB:CC:DD:EE:FF --preset 1    # write a bundled preset
hoco-rcsp eq-apply AA:BB:CC:DD:EE:FF --gains 4,2,0,-2,-2,0,3,5,6,6
hoco-rcsp eq-next AA:BB:CC:DD:EE:FF                # device-side preset cycle
hoco-rcsp raw AA:BB:CC:DD:EE:FF --opcode 0x07 --payload ff00000010
```

## Library

```python
import asyncio
from openrcsp_sdk.client import RcspClient
from openrcsp_sdk import eq

async def main():
    async with RcspClient("AA:BB:CC:DD:EE:FF") as c:
        await c.get_target_info()            # 0x03 handshake
        print(c.device_name, c.protocol_version, c.protocol_mtu)
        print("battery", await c.battery())
        print("anc", await c.anc_mode())

        v = await c.read_eq()                # EqValue(mode, dynamic, gains)
        print(v.mode, v.gains)

        await c.write_eq(preset=1)           # Classic (0,8,8,4,0,0,0,0,2,2)
        await c.write_eq([0]*10)             # flat custom
        await c.set_anc_mode(1)              # ANC on
        await c.set_volume(15)

asyncio.run(main())
```

### Offline use (no device)

```python
from openrcsp_sdk import eq

gains = eq.PRESETS[3][1]                     # Rock
print(eq.export_pipewire(gains))             # PipeWire filter-chain
print(eq.export_camilladsp(gains, eq.DEFAULT_FREQS, q=1.5))
for f, db in eq.curve_db(gains):             # magnitude response
    ...
```

---

## Protocol in one screen

```
BLE: service 0000ae00-…-00805f9b34fb
     write   0000ae01-…      (cccd 2902 = 0100 to enable 0000ae02 notify)
     notify  0000ae02-…

frame: FE DC BA | FLAGS | OPCODE | LEN(be16) | BODY | EF
       FLAGS bit7=type(1=cmd) bit6=has_response
       BODY  cmd: sn[,xm] payload     resp: status,sn[,xm] payload
       total size = LEN + 8     (no CRC)

read settings : 0x07  payload = function u8 + mask u32be   (bit N = attr N)
write settings: 0x08  payload = function u8 + TLVs:
                         [len u8 (=1+data)][type u8][data…]
public function = 0xFF

EQ read  : mask 1<<4  (attr 4)          -> [mode|dyn<<7][gains…]
EQ preset: mask 1<<12 (attr 12)         -> n, n×u16 freq, then ≤7 ×
                                            [mode|dyn<<7][n gains]
EQ write : attr 4  -> [mode][10 gains]  (dynamic: [mode|0x80][len][gains])
           gains = signed u8, 1 unit = 1 dB, range -12..+12
bands    : 10  (fw default 31,63,125,250,500,1k,2k,4k,8k,16k Hz)
next EQ  : 0x0E function 1 cmd 5
ANC      : attr 13, 9 bytes = mode, leftMax, rightMax, leftCur, rightCur (be16)
battery  : attr 0  u8 0..100     volume: attr 1  u8
mtu      : 0xD1  u16 be          reboot: 0xE7 [0=reboot, 1=shutdown]
handshake: 0x03 mask=-1, platform=0 -> TLV list (version, mtu, functions, name…)
```

Bundled EQ presets (dB per band):

```
0 Default     0  0  0  0  0  0  0  0  0  0
1 Classic     0  8  8  4  0  0  0  0  2  2
2 Pop         3  1  0 -2 -4 -4 -2  0  1  2
3 Rock       -2  0  2  4 -2 -2  0  0  4  4
4 Jazz        0  0  0  4  4  4  0  2  3  4
5 Country    -2  0  0  2  2  0  0  0  4  4
6 Nandiao    -3  6 -3  3 -2  0  4  7  9 10
7 Gudian      0  0  0  0  0  0 -6 -6 -6 -8
8 Dianziyue   6  5  0 -5 -4  0  6  8  8  7
9 Custom      0  0  0  0  0  0  0  0  0  0
```

---

## Porting notes

* `protocol.py` has zero imports beyond the stdlib — reimplement `Frame.decode`,
  `Attr` TLV, `get/set_sysinfo_payload`, `EqValue`/`EqPreset` codecs 1:1.
* Transport abstraction is just: write a full frame to `ae01`, feed notifications
  from `ae02` into `FrameDecoder`, match responses by `sn`.
* No CRC, no encryption on these frames; keep frames atomic per GATT write (chunk
  only with write-without-response and rely on the device's own frame reassembly).
* MTU: prefer the value from the handshake (`LTV type 13`), else 530 over SPP /
  ATT-MTU−3 over BLE.
* Auth: some firmware requires `RcspAuth` (native `jl_ota_auth`, challenge/response)
  before accepting commands. Not implemented — see REPORT.md §8. If writes are
  silently ignored, test `eq-show` right after `info` and check `status` codes.
* EQ gains are *device* state; presets above are what the phone app sends, not
  something read from the earbuds. Read `eq-show` to see what the device holds.
