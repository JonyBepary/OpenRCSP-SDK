# Changelog

All notable changes to **OpenRCSP-SDK** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.1.0] - 2026-12-09

Vendor-derived protocol coverage, a device-driven OTA model, and namespace parity.
All layouts are taken from the official JieLi SDKs (Android AARs decompiled with
jadx; iOS frameworks via Mach-O section/symbol extraction) and cross-checked
between the two where possible.

### Added

- **Reference tables** (`reference.py`, `spec/jieli_reference.json`): 70 RCSP
  opcodes, 55 `SYS_INFO_ATTR_*`, 35 `FUNCTION_*` sub-commands, 22 `ATTR_TYPE_*`,
  11 `ADV_TYPE_*`, 72 error codes, 65 state codes, 16 chip flags, 7 device types,
  20 OTA opcodes, with helpers (`opcode_name`, `error_name`, `describe_status`,
  `is_sub_error`, `chip_name`, `chip_flag_from_project_code`, `device_type_name`).
- **Command catalog** (`spec/jieli_commands.json`, `COMMANDS.md`): 46 command
  classes / 70 opcodes with parameter/response fields and inferred wire order.
- **iOS surface** (`spec/ios_reference.json`, `spec/tools/macho_extract.py`):
  ObjC class/selector/property extraction from the vendor frameworks.
- **OTA** (`ota.py`): device-driven `0xE1`–`0xE8` payload codecs, `UpdateFile`,
  `OtaStateMachine`, vendor E2/E6 error mapping.
- **RTC alarms** (`alarm.py`): alarm-list payloads (legacy + bell version),
  delete/stop, audition, `0x25` bell-argument records.
- **Settings** (`settings.py`): `0x33 PublicSettings` with op/function tables.
- **Music** (`music.py`): now-playing status, file name (GBK/UTF-16LE), play
  mode, ID3 metadata.
- **File transfer** (`filetransfer.py`): browse (`PathData`), small-file ops,
  large-file start, notify, delete-by-cluster, `0x30` container.
- **File ops** (`fileops.py`): read-file content (`0x24`), device extend
  (`0x27`), vendor name encoding (GBK vs `\U` + UTF-16LE).
- **Feature codecs** (`commands.py`): light control (11-byte layout + enums),
  key-setting triples, transfer start/stop.
- **Attribute parity** (`attrs.py`): every public attribute named, 16 typed
  decoders with a named `RawAttr` fallback, plus builders.
- **Misc families** (`families.py`): Auracast assistant `0x35`, translation
  `0x34`, health push `0xA1` containers.
- **Namespace-aware state** (`state.py`): public/music/ID3/RTC dispatch,
  `FeaturesJson` snapshot, brightness/flashlight from `0x33`.
- Golden vectors (`spec/test_vectors.json` + `spec/test_vectors.py`, zero
  dependencies) and 213 unit tests.

### Changed

- Opcode names are vendor-canonical; historical OpenRCSP names stay as aliases.
  `CMD_CUSTOM` remains `0xFF` (app/QCY tunnel, vendor `CMD_EXTRA_CUSTOM`);
  the vendor `0xF0` is exposed as `CMD_APP_CUSTOM`.
- `dialect.py`: chip-flag aware `select_dialect(..., chip_flag=)`; refresh reads
  the music namespace.

### Security

- **Firmware writing is disabled by default** (`FLASHING_SUPPORTED = False`):
  `assert_flash_allowed()` requires `allow_write=True`, the consent phrase and
  image provenance, and `OtaStateMachine` refuses at `EnterUpdateMode` without
  them. Rationale and the missing pieces are documented in PROTOCOL.md §25.

### Documentation

- PROTOCOL.md §15–§28: vendor tables, OTA flow, feature payloads, iOS surface,
  flashing policy, attribute parity, remaining families.

## [1.0.0] - 2026-12-09

### Added

- Initial release: RCSP frame codec, EQ presets/exporters, `RcspAuth`
  (E1/SAFER+), kernel RFCOMM and userspace RFCOMM-over-L2CAP transports, QCY
  `JL_NEW` dialect, dialect registry and guardrails.
