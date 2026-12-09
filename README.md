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
