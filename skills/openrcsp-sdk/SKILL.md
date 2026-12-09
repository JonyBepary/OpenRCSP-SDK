---
name: openrcsp-sdk
description: Use when building, debugging, extending, or porting the OpenRCSP-SDK JieLi RCSP Bluetooth protocol codec, RcspAuth E1 authenticator, 10-band biquad EQ, or RFCOMM transports (including porting to Rust).
---

# OpenRCSP-SDK

Pure-Python SDK for **JieLi RCSP** Bluetooth earbuds (`FE DC BA ... EF` framing, `RcspAuth` E1/SAFER+, 10-band peaking EQ, ANC `VoiceMode`, and Linux RFCOMM/L2CAP).

## Module Map & Zero-Dependency Boundary

All core modules use **Python stdlib only** (no third-party dependencies):

| Module | Role |
| :--- | :--- |
| `openrcsp_sdk.protocol` | `Frame`, `FrameDecoder`, `Attr`, `LTV`, `VoiceMode`, `EqValue`, `EqPreset` |
| `openrcsp_sdk.dialect` | `RcspDialect` ABC, `DefaultRcspDialect`, `register_dialect()`, `select_dialect()` |
| `openrcsp_sdk.jieli_auth` | `RcspAuth` (Bluetooth Core E1 / SAFER+ 16-byte challenge/response) |
| `openrcsp_sdk.eq` | Factory presets, RBJ peaking biquad math, PipeWire & CamillaDSP exporters |
| `openrcsp_sdk.state` | Pure `DeviceState`, `parse_adv_push` (`0xC2`), `state_changes_from_attrs`, clamping |
| `openrcsp_sdk.transport_spp` | Kernel `AF_BLUETOOTH` / `BTPROTO_RFCOMM` ch 1 client (Linux) |
| `openrcsp_sdk.rfcomm_l2cap` | Userspace L2CAP PSM 3 + RFCOMM mux fallback (Linux) |
| `openrcsp_sdk.cli` | `openrcsp-cli` entry point |
| `openrcsp_sdk.client` | Optional async BLE GATT client (requires `bleak`) |

## Non-Negotiable Hardware Invariants

1. **Kernel `BTPROTO_RFCOMM` ch 1 is the primary Linux transport:** It shares L2CAP PSM 3 with BlueZ HFP/A2DP so music playback stays uninterrupted. Userspace L2CAP PSM 3 collides with HFP and is fallback-only.
2. **Never send `0x06 01` (`RESET_AUTH`) after `RcspAuth` succeeds:** It resets the authenticated RCSP session and causes subsequent frames to be dropped.
3. **Userspace L2CAP ordering & length rule:** `PN` (`DLCI=2`) **must** precede `SABM(DLCI=2)` (devices ignore `PN` after `SABM`), and the UIH credit octet (`ctrl & 0x10`) is **not** counted in the RFCOMM length field.
4. **Never gate features on `FunctionInfo.functionMask`:** Real devices (e.g. HOCO EQ34 Plus ANC) report `0x00000000` even when ANC and 10-band EQ are active.
5. **Custom 10-band EQ persistence:** Use **static mode `9`** (`dynamic=False`, `mode=9`) to persist custom 10-band gains; modes `0..7` echo zeros.
6. **Never hardcode `AncMax`:** Always read `left_max` / `right_max` from the device's `VoiceMode` (e.g. `16384` = `0x4000`).

## Rust Porting Playbook

1. **`openrcsp-core` (`no_std`-compatible pure Rust):**
   - Port `protocol.py` → frame encoder/decoder + streaming `FrameDecoder` + `VoiceMode`/`EqValue`/`EqPreset`/`Attr`.
   - Port `jieli_auth.py` → E1 / SAFER+ (`jieli_auth([u8; 16]) -> [u8; 16]`).
   - Port `eq.py` + `state.py` → RBJ peaking biquad, exporters, `DeviceState`, `parse_adv_push`.
   - **Gate:** Pass 100% of `spec/test_vectors.json` (`frames`, `stream_reassembly`, `rcsp_auth`, `voice_modes`, `eq_values`, `eq_preset`, `adv_pushes`, `rfcomm_l2cap`).
2. **`openrcsp-daemon` (Linux binary):**
   - Use `libc` (`AF_BLUETOOTH`, `BTPROTO_RFCOMM`, channel 1) + `zbus` for `io.github.jonybepary.OpenRCSP` D-Bus parity.
   - Coalesce rapid `SetAnc` / `SetEqGains` requests behind a single-flight lock so the earbuds' RFCOMM buffer is never flooded.
