# OpenRCSP-SDK Agent & Contributor Guide

This repository contains the pure-Python JieLi RCSP protocol SDK, `RcspAuth` (E1/SAFER+) authenticator, 10-band biquad EQ math, state reducers, and RFCOMM/L2CAP/BLE transports.

## 1. Where Should a PR Go?

- **PR to `OpenRCSP-SDK` first** for: RCSP opcodes/TLVs, `RcspAuth` variants, chipset quirks (`AC697x`, `AC695x`, `AC700x`, `AC701x`), transport framing (`RFCOMM` / `L2CAP` / `BLE`), EQ math/exporters, `PROTOCOL.md`, and `spec/test_vectors.json`.
  - After merging here, open a follow-up PR in **[OpenRCSP](https://github.com/JonyBepary/OpenRCSP)** bumping the `sdk/` submodule.
- **PR to `OpenRCSP`** for: Session D-Bus daemon (`io.github.jonybepary.OpenRCSP`), BlueZ auto-discovery, GTK4/Libadwaita GUI, GNOME Quick Settings extension, new desktop frontends (KDE Plasma, Waybar/Hyprland, Cinnamon), `install.sh` distro support, Flatpak/packaging, and `SUPPORTED_DEVICES.md`.

## 2. Non-Negotiable Guardrails

1. **Clean-room IP & privacy:** Never commit `.apk`, `.apks`, `.so` binaries, decompiled vendor Java, or raw `.btsnoop` captures containing personal MAC addresses. Anonymize MACs (`00:11:22:33:44:55`) in tests, issues, and docs.
2. **Golden vector contract (Rust migration safety):** Every new opcode, attribute parser, chipset quirk, or framing fix MUST add deterministic hex test vector(s) to `spec/test_vectors.json` and pass `test_vectors.py` with zero external dependencies.
3. **Hardware invariants:**
   - Do not break simultaneous A2DP audio + kernel `BTPROTO_RFCOMM` ch 1 on verified devices.
   - Never send `0x06 01` (`RESET_AUTH`) after `RcspAuth` completes.
   - Never hard-code `AncMax` or gate features on `FunctionInfo.functionMask` (real devices can report `0x00000000`).
   - Keep core (`protocol.py`, `jieli_auth.py`, `eq.py`, `state.py`) pure Python stdlib.
4. **D-Bus & EGO contract awareness:** Changes to `DeviceState` / `state.py` must be additive so `io.github.jonybepary.OpenRCSP` remains backward-compatible.
5. **Unified Chipset / Device Dialect Interface (`openrcsp_sdk/dialect.py`):**
   - New chipsets or vendor-tunneled protocols (e.g. `0xFF CMD_CUSTOM`, `AC700x`, `AC701x`, BLE-only) **must** implement `RcspDialect` (`matches()`, `capabilities`, `build_refresh_requests()`, `decode_response()`, `decode_push()`, `build_set_anc()`, `build_set_eq_preset()`, `build_set_eq_gains()`, `build_set_volume()`) and register via `register_dialect()`.
   - Never add vendor `if/else` branches to `OpenRCSP` (`daemon.py` / `gui.py`); all dialect differences must emit normalized `DeviceState` keys (`LeftBattery`, `RightBattery`, `CaseBattery`, `AncMode`, `AncLevel`, `AncMax`, `EqGains`, `EqFreqs`, etc.).
   - Never break `DefaultRcspDialect` (`HOCO EQ34 Plus ANC`) behavior or existing golden vectors.
   - Custom tunnel dialects must block destructive writes (factory reset, clear pairing, BT rename) by default.

## 3. Mandatory Pre-PR Verification

```bash
python3 -m unittest discover -s openrcsp_sdk/tests -t . -v
python3 -m openrcsp_sdk.cli --help
```
