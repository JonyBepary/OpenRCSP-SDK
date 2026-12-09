<p align="center">
  <img src="docs/assets/banner.svg" alt="OpenRCSP-SDK Banner" width="100%" />
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT" /></a>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB.svg" alt="Python 3.10+" />
  <a href="https://github.com/JonyBepary/OpenRCSP-SDK/actions/workflows/ci.yml"><img src="https://github.com/JonyBepary/OpenRCSP-SDK/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
</p>

Pure-Python SDK, protocol codec, `RcspAuth` (E1 / SAFER+) authenticator, 10-band biquad EQ math, and CLI for **JieLi RCSP** Bluetooth earbuds — zero required third-party dependencies for core RFCOMM/protocol use.

> Looking for the Linux desktop app, session D-Bus daemon, and GNOME Shell Quick Settings extension? See **[OpenRCSP](https://github.com/JonyBepary/OpenRCSP)** (which consumes this repository as a submodule).

---

## Installation

```bash
pip install git+https://github.com/JonyBepary/OpenRCSP-SDK.git
# Optional BLE transport (bleak):
pip install "openrcsp-sdk[ble] @ git+https://github.com/JonyBepary/OpenRCSP-SDK.git"
```

---

## Python SDK Quickstart

```python
from openrcsp_sdk import eq
from openrcsp_sdk.protocol import VoiceMode, encode_command, set_sysinfo_payload, Attr, FUNC_PUBLIC, ATTR_CURRENT_NOISE_MODE
from openrcsp_sdk.transport_spp import SppTransport

# 1. Connect over kernel BTPROTO_RFCOMM ch 1 (runs RcspAuth E1 automatically)
with SppTransport("00:11:22:33:44:55") as dev:
    # Enable ANC at max level
    vm = VoiceMode(mode=1, left=6, right=6, left_max=6, right_max=6).encode()
    dev.command(0x07, set_sysinfo_payload(FUNC_PUBLIC, [Attr(ATTR_CURRENT_NOISE_MODE, vm)]))

# 2. Export a 10-band preset to CamillaDSP or PipeWire
print(eq.to_pipewire(eq.preset_gains(4), name="Jazz"))
```

---

## CLI Usage (`openrcsp-cli`)

```bash
openrcsp-cli presets                              # list bundled 10-band EQ presets
openrcsp-cli curve --preset 4                     # ASCII biquad magnitude response
openrcsp-cli export --preset 4 --format pipewire  # PipeWire filter-chain config
openrcsp-cli decode FEDCBAC00700062AFF00000010EF  # decode raw RCSP frame

# Live device commands (kernel RFCOMM ch 1)
openrcsp-cli info 00:11:22:33:44:55 --raw
openrcsp-cli battery 00:11:22:33:44:55
openrcsp-cli anc 00:11:22:33:44:55 --set anc
openrcsp-cli eq-show 00:11:22:33:44:55
openrcsp-cli eq-apply 00:11:22:33:44:55 --preset 4
```

---

## Modules

| Module | Responsibility | Dependencies |
| :--- | :--- | :--- |
| `openrcsp_sdk.protocol` | `FE DC BA ... EF` frame codec, TLVs, LTVs, `VoiceMode`, `EqValue`, `EqPreset` | stdlib |
| `openrcsp_sdk.jieli_auth` | `RcspAuth` E1 (modified SAFER+ 16-byte link authentication) | stdlib |
| `openrcsp_sdk.eq` | Factory preset tables, RBJ peaking biquad math, CamillaDSP / PipeWire exporters | stdlib |
| `openrcsp_sdk.state` | Pure `DeviceState` model, `ADV` push parser, ANC clamping helpers | stdlib |
| `openrcsp_sdk.transport_spp` | Kernel `BTPROTO_RFCOMM` ch 1 client (coexists with A2DP/HFP) | stdlib (Linux) |
| `openrcsp_sdk.rfcomm_l2cap` | Userspace L2CAP PSM 3 + RFCOMM mux fallback | stdlib (Linux) |
| `openrcsp_sdk.client` | Async BLE GATT client (`AE01`/`AE02`) | optional `bleak` |
| `openrcsp_sdk.cli` | `openrcsp-cli` command-line tool | stdlib |

---

## Protocol Specification & Golden Test Vectors

- **[PROTOCOL.md](PROTOCOL.md)** — Wire-level specification (frame layout, opcodes, `0x07`/`0x08` settings TLVs, `VoiceMode` ANC/Transparency encoding, `RcspAuth` E1 derivation, and verified HCI captures).
- **[spec/test_vectors.json](spec/test_vectors.json)** — Language-agnostic hex test vectors for frame codecs, `FrameDecoder` reassembly, `RcspAuth` E1, `VoiceMode`, `EqValue`/`EqPreset`, `0xC2` ADV pushes, and RFCOMM/L2CAP framing.
- **[skills/openrcsp-sdk/SKILL.md](skills/openrcsp-sdk/SKILL.md)** — Agent skill documenting hardware invariants and the Rust porting playbook.

---

## Disclaimer

OpenRCSP-SDK is an independent, clean-room interoperability project and is **not affiliated with, endorsed by, or associated with** Zhuhai JieLi Technology, HOCO, or any earbud manufacturer.

## Vendor reference tables

`openrcsp_sdk/reference.py` carries the protocol tables extracted from the
**official** JieLi SDKs (Android/iOS `JL_Bluetooth` and `JL_OTA`), with the full
snapshot committed at `spec/jieli_reference.json`:

* `OPCODES` / `OPCODE_VALUES` — all 70 RCSP opcodes, vendor-canonical names
* `ATTR_TYPES`, `SYS_INFO_ATTRS` (55), `SYS_INFO_FUNCTIONS`, `ADV_TYPES`,
  `FUNCTION_CMDS` (35), `FIXED_LEN_TYPES`, `HOST_ATTR_TYPES`, `KEY_FUNC_IDS`
* `ERRORS` (72) + `describe_status()` for human-readable status codes
* `CHIP_FLAGS` (16), `DEVICE_TYPES`, `chip_flag_from_project_code()`
* `OTA_OPCODES` (20), `OTA_ERRORS`, `OTA_STATE_CODES`
* `LOCAL_ALIASES` / `NAME_COLLISIONS` — how OpenRCSP's historical names map to
  the vendor spellings (`0xFF` = vendor `CMD_EXTRA_CUSTOM`, but `CMD_CUSTOM`
  stays `0xFF` for compatibility; `0xF0` is `CMD_APP_CUSTOM`)

```python
from openrcsp_sdk import reference as R
R.opcode_name(0x07)                       # 'CMD_GET_SYS_INFO'
R.describe_status(4097)                   # 'status=0x1001 SUB_ERR_PARAMETER'
R.chip_flag_from_project_code('jl_sdk_ac697_publish')   # 4 (AC697x)
```

Regenerate from decompiled vendor sources with `spec/tools/gen_reference.py`
(provenance and artifact versions are recorded in `VENDOR_SOURCES`).

### Firmware update (OTA) — protocol model, **writing blocked by default**

`openrcsp_sdk/ota.py` implements the device-driven `0xE1–0xE8` flow (pulled
blocks, file-flag inquire, status polling, reboot) with vendor error mapping,
plus `OtaStateMachine`. **Firmware writing is disabled**: the machine performs
only the read-only inquiries (`0xE1`/`0xE2`) and refuses at `EnterUpdateMode`
unless a caller passes `allow_write=True` *and* the consent token *and* an image
provenance — see PROTOCOL.md §25 for the four missing pieces (no vendor image,
no reconnect state machine, native CRC16, no recovery flow).

```python
from openrcsp_sdk import ota
sm = ota.OtaStateMachine(ota.UpdateFile(path="/path/firmware.bin"))  # read-only
```

Golden vectors (`spec/test_vectors.json → ota`) cover every payload format and a
full scripted update; `tests/test_ota.py` runs an end-to-end fake device.

### Feature codecs (Android + iOS verified)

`openrcsp_sdk/commands.py`: light control (attribute 7, 11-byte layout with
scene/twinkle enums), key-setting triples, and file-transfer start/stop payloads.
Layouts are cross-checked against the iOS Mach-O selectors
(`spec/ios_reference.json`, produced by `spec/tools/macho_extract.py`).

```python
from openrcsp_sdk import commands as C
C.LightState.scene(11).to_attr()                 # Attr for 0x08 SetSysInfo
C.parse_key_settings(bytes.fromhex("010105"))    # [KeySetting(key=1, action=1, function=5)]
C.FileTransferStart(path="/a.mp3", size=1024).encode()
```

### Settings, music and the command catalog

* `openrcsp_sdk/settings.py` — `0x33 PublicSettings` (`version|function u16|
  funcVersion|op|payload`), op/function tables, brightness/flashlight helpers.
* `openrcsp_sdk/music.py` — now-playing status, file name (GBK/UTF-16LE),
  play mode and ID3 metadata parsing.
* `spec/jieli_commands.json` + `spec/COMMANDS.md` — generated catalog of all 46
  command classes / 70 opcodes with fields and inferred wire order
  (`spec/tools/extract_commands.py`).

* `openrcsp_sdk/alarm.py` — RTC alarms: alarm-list payloads (legacy + bell
  version), delete/stop, audition, and the `0x25` bell-argument records.
* `openrcsp_sdk/filetransfer.py` — browse (`PathData`), small-file read/add/
  update/delete, large-file start, transfer notify, delete-by-cluster and the
  `0x30` container (cancel pinned, params/data opaque).
* `openrcsp_sdk/fileops.py` — read-file content (`0x24`: by name / cluster /
  dev+name, stop, cancel) and device-extend (`0x27`), including the vendor's
  GBK vs `\\U`+UTF-16LE name encoding.
* `openrcsp_sdk/attrs.py` — every public attribute named; 16 typed decoders
  (high&bass, voice toggles, scene denoise, smart-no-pick, adaptive ANC,
  sound-card, fixed-len data…) with a named `RawAttr` fallback, plus builders.
* `openrcsp_sdk/families.py` — Auracast assistant (`0x35`), translation mode
  (`0x34`) and health push (`0xA1`) opcode containers (payloads opaque;
  not exercised by this headset).
