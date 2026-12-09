#!/usr/bin/env python3
"""Generate sdk/spec/jieli_reference.json and sdk/openrcsp_sdk/reference.py.

Source: the decompiled official JieLi SDK AARs (see VENDOR_SOURCES).
Run from the repo root:  python3 /tmp/jl-ref/gen_reference.py
"""
from __future__ import annotations

import json
import os
import re
from collections import OrderedDict

SRC = os.environ.get("JL_REFERENCE", "/tmp/jl-ref/extracted/jieli_reference.json")
REPO = "/home/jony/earbud"
SPEC = os.path.join(REPO, "sdk/spec/jieli_reference.json")
MOD = os.path.join(REPO, "sdk/openrcsp_sdk/reference.py")

VENDOR_SOURCES = {
    "rcsp": {
        "repo": "https://github.com/Jieli-Tech/Android-JL_Bluetooth",
        "artifact": "libs/jl_bluetooth_rcsp_V4.2.0_40250-release.aar",
        "ios_repo": "https://github.com/Jieli-Tech/ios-JL_Bluetooth",
        "note": "com/jieli/bluetooth/constant/*.java + bean/command/**",
    },
    "ota": {
        "repo": "https://github.com/Jieli-Tech/Android-JL_OTA",
        "artifact": "libs/jl_bt_ota_V1.11.0_11015-release.aar",
        "ios_repo": "https://github.com/Jieli-Tech/iOS-JL_OTA",
        "note": "com/jieli/jl_bt_ota/constant/*.java",
    },
    "file_transfer": {
        "repo": "https://github.com/Jieli-Tech/Android-JL_OTA",
        "artifact": "code/JL_OTA_Android_V1.9.0_SDK_V1.11.0/otasdk/libs/jl_file_transfer_V1.0.0-release.aar",
        "ios_repo": "https://github.com/Jieli-Tech/iOS-JL_OTA",
    },
}

#: local (OpenRCSP) name -> vendor name, where the two differ but mean the same
LOCAL_ALIASES = {
    # 0xF0/0xFF split: both directions documented in NAME_COLLISIONS
    "CMD_CUSTOM": "CMD_EXTRA_CUSTOM",
    "CMD_APP_CUSTOM": "CMD_CUSTOM",
    "CMD_DISCONNECT_CLASSIC": "CMD_DISCONNECT_CLASSIC_BLUETOOTH",
    "CMD_UPDATE_SYS_INFO": "CMD_SYS_INFO_AUTO_UPDATE",
    "CMD_NOTIFY_COMMUNICATION_WAY": "CMD_SWITCH_DEVICE_REQUEST",
    "CMD_START_LRC_GET": "CMD_LRC_GET_START",
    "CMD_STOP_LRC_GET": "CMD_LRC_GET_STOP",
    "CMD_START_CLASS_BT_SCAN": "CMD_START_PERIPHERALS_SCAN",
    "CMD_NOTIFY_FILE_TRANSFER": "CMD_NOTIFY_FILE_TRANSFER_OP",
    "CMD_SEARCH_DEV": "CMD_SEARCH_DEVICE",
    "CMD_EXTERNAL_FLASH_IO": "CMD_EXTERNAL_FLASH_IO_CTRL",
    "CMD_DEL_DEV_FILE": "CMD_FILE_BROWSE_DELETE",
    "CMD_LARGE_FILE_GET_NAME": "CMD_LARGE_FILE_TRANSFER_GET_NAME",
    "CMD_DEVICE_FORMAT": "CMD_FORMAT_DEVICE",
    "CMD_ALARM_EXPAND": "CMD_RTC_EXPAND",
    "CMD_DEVICE_EXTEND_PARAM": "CMD_DEV_PARAM_EXTEND",
    "CMD_HEALTH_PUSH": "CMD_PUSH_MESSAGE_TO_DEVICE",
    "CMD_SET_ADV_INFO": "CMD_ADV_SETTINGS",
    "CMD_GET_ADV_INFO": "CMD_ADV_GET_INFO",
    "CMD_NOTIFY_ADV_INFO": "CMD_ADV_DEVICE_NOTIFY",
    "CMD_SET_DEVICE_NOTIFY_ADV_INFO": "CMD_ADV_NOTIFY_SETTINGS",
    "CMD_REQUEST_ADV_OP": "CMD_ADV_DEV_REQUEST_OPERATION",
    "CMD_NOTIFY_APP_INFO": "CMD_NOTIFY_DEVICE_APP_INFO",
    "CMD_SETTINGS_MTU": "CMD_SETTINGS_COMMUNICATION_MTU",
    "CMD_CANCEL_SPEECH": "CMD_RECEIVE_SPEECH_CANCEL",
    "CMD_GET_DEV_CONFIGURE": "CMD_GET_DEVICE_CONFIG_INFO",
    "CMD_OTA_GET_FILE_OFFSET": "CMD_OTA_GET_DEVICE_UPDATE_FILE_INFO_OFFSET",
    "CMD_OTA_INQUIRE": "CMD_OTA_INQUIRE_DEVICE_IF_CAN_UPDATE",
    "CMD_OTA_FW_BLOCK": "CMD_OTA_SEND_FIRMWARE_UPDATE_BLOCK",
    "CMD_OTA_FW_STATUS": "CMD_OTA_GET_DEVICE_REFRESH_FIRMWARE_STATUS",
    "CMD_OTA_CONTENT_SIZE": "CMD_OTA_NOTIFY_UPDATE_CONTENT_SIZE",
    "CMD_NOTIFY_PHONE_NUMBER_PLAY_MODE": "CMD_PHONE_NUMBER_PLAY_MODE",
}

NAME_COLLISIONS = {
    "0xFF": (
        "vendor CMD_EXTRA_CUSTOM (app/QCY tunnel). OpenRCSP keeps CMD_CUSTOM = 0xFF "
        "for backward compatibility and also exposes CMD_EXTRA_CUSTOM"
    ),
    "0xF0": "vendor CMD_CUSTOM; OpenRCSP exposes it as CMD_APP_CUSTOM (CMD_CUSTOM stays 0xFF)",
}

GROUPS = [
    ("ATTR_TYPES", "ATTR_TYPE_"),
    ("SYS_INFO_ATTRS", "SYS_INFO_ATTR_"),
    ("SYS_INFO_FUNCTIONS", "SYS_INFO_FUNCTION_"),
    ("ADV_TYPES", "ADV_TYPE_"),
    ("FUNCTION_CMDS", "FUNCTION_"),
    ("FIXED_LEN_TYPES", "FIXED_LEN_DATA_TYPE_"),
    ("HOST_ATTR_TYPES", "HOST_ATTR_TYPE_"),
    ("KEY_FUNC_IDS", "KEY_FUNC_ID_"),
]


def split_groups(consts: dict) -> dict:
    groups = OrderedDict((name, {}) for name, _ in GROUPS)
    groups["MISC"] = {}
    for key, value in sorted(consts.items(), key=lambda kv: (kv[1], kv[0])):
        for name, prefix in GROUPS:
            if key.startswith(prefix):
                groups[name][key] = value
                break
        else:
            groups["MISC"][key] = value
    return {k: v for k, v in groups.items() if v}


def dict_literal(name: str, data: dict, indent: int = 0) -> str:
    pad = " " * indent
    lines = [f"{pad}{name}: Dict[{_ann(data)}] = {{"]
    for key, value in data.items():
        k = f'"{key}"' if isinstance(key, str) else key
        lines.append(f"{pad}    {k}: {value!r},")
    lines.append(f"{pad}}}")
    return "\n".join(lines)


def _ann(data: dict) -> str:
    if not data:
        return "Any, Any"
    k = next(iter(data))
    return ("str, int" if isinstance(k, str) else "int, str")


def main() -> int:
    raw = json.load(open(SRC))
    rcsp, ota = raw["rcsp"], raw["ota"]

    # value -> vendor name (first alphabetical wins if duplicated)
    opcodes: dict[int, str] = {}
    for name, val in sorted(rcsp["command"].items()):
        opcodes.setdefault(val, name)
    ota_opcodes: dict[int, str] = {}
    for name, val in sorted(ota.get("constants", {}).items()):
        ota_opcodes.setdefault(val, name)

    errors = {v: k for k, v in sorted(rcsp["error_code"].items())}
    ota_errors = {v: k for k, v in sorted(ota.get("error_code", {}).items())}
    states = {v: k for k, v in sorted(rcsp["state_code"].items())}
    ota_states = {v: k for k, v in sorted(ota.get("all_constant_files", {})
                                         .get("StateCode.java", {}).items())}

    snapshot = {
        "version": 1,
        "generated_from": VENDOR_SOURCES,
        "local_aliases": LOCAL_ALIASES,
        "name_collisions": NAME_COLLISIONS,
        "rcsp": {
            "opcodes": opcodes,
            "opcode_classes": rcsp["command_classes"],
            "attr_groups": split_groups(rcsp["attr_and_fun"]),
            "errors": errors,
            "state_codes": states,
            "chip_flags": rcsp["chip_flag"],
            "device_types": rcsp["device_type"],
            "constants": rcsp["constants"],
        },
        "ota": {
            "opcodes": ota_opcodes,
            "errors": ota_errors,
            "state_codes": ota_states,
            "constants": ota.get("all_constant_files", {}).get("JL_Constant.java", {}),
        },
    }
    os.makedirs(os.path.dirname(SPEC), exist_ok=True)
    with open(SPEC, "w", encoding="utf-8") as fh:
        json.dump(snapshot, fh, indent=1, sort_keys=True)

    # ---------------- reference.py ----------------
    parts: list[str] = []
    parts.append('''"""Protocol reference tables extracted from the official JieLi SDKs.

Generated by `spec/tools/gen_reference.py`; do not edit by hand.  Regenerate with::

    python3 spec/tools/gen_reference.py /path/to/decompiled/sources

Sources (decompiled with jadx, see ``spec/jieli_reference.json`` for the full
snapshot and ``VENDOR_SOURCES`` below for provenance)::

    Android-JL_Bluetooth   jl_bluetooth_rcsp_V4.2.0_40250   (RCSP opcodes/attrs)
    Android-JL_OTA         jl_bt_ota_V1.11.0_11015          (OTA opcodes/errors)
    ios-JL_Bluetooth / iOS-JL_OTA                           (same protocol, Swift mirror)

The tables are data only (pure stdlib).  ``protocol.py`` keeps OpenRCSP's
historical constant names as aliases; this module is the vendor-canonical view.
"""

from __future__ import annotations

from typing import Dict, Optional

''')
    parts.append(dict_literal("VENDOR_SOURCES", {
        "rcsp_repo": VENDOR_SOURCES["rcsp"]["repo"],
        "rcsp_artifact": VENDOR_SOURCES["rcsp"]["artifact"],
        "rcsp_ios_repo": VENDOR_SOURCES["rcsp"]["ios_repo"],
        "ota_repo": VENDOR_SOURCES["ota"]["repo"],
        "ota_artifact": VENDOR_SOURCES["ota"]["artifact"],
        "ota_ios_repo": VENDOR_SOURCES["ota"]["ios_repo"],
    }))
    parts.append("\n\n" + dict_literal("LOCAL_ALIASES", LOCAL_ALIASES))
    parts.append("\n\n" + dict_literal("NAME_COLLISIONS", NAME_COLLISIONS))
    parts.append("\n\n" + dict_literal("OPCODES", opcodes) + '  #: value -> vendor name')
    parts.append("\n\n" + dict_literal("OPCODE_VALUES", {v: k for k, v in opcodes.items()})
                 + '  #: vendor name -> value')
    parts.append("\n\n" + dict_literal("OTA_OPCODES", ota_opcodes))
    parts.append("\n\n" + dict_literal("ERRORS", errors) + '  #: status/sub-error code -> name')
    parts.append("\n\n" + dict_literal(
        "ERRORS_BY_NAME", {v: k for k, v in errors.items()}) + '  #: name -> code')
    parts.append("\n\n" + dict_literal("OTA_ERRORS", ota_errors))
    parts.append("\n\n" + dict_literal(
        "OTA_ERRORS_BY_NAME", {v: k for k, v in ota_errors.items()}) + '  #: name -> code')
    parts.append("\n\n" + dict_literal("STATE_CODES", states))
    parts.append("\n\n" + dict_literal("OTA_STATE_CODES", ota_states))
    parts.append("\n\n" + dict_literal("CHIP_FLAGS", rcsp["chip_flag"]) + "  #: name -> value")
    parts.append("\n\n" + dict_literal(
        "CHIP_FLAG_NAMES", {v: k for k, v in rcsp["chip_flag"].items()}) + "  #: value -> name")
    parts.append("\n\n" + dict_literal("DEVICE_TYPES", rcsp["device_type"]) + "  #: name -> value")
    parts.append("\n\n" + dict_literal(
        "DEVICE_TYPE_NAMES", {v: k for k, v in rcsp["device_type"].items()}) + "  #: value -> name")

    groups = split_groups(rcsp["attr_and_fun"])
    for name, data in groups.items():
        parts.append("\n\n" + dict_literal(name, data))

    parts.append('''

#: projectCode fragments found in ``GetTargetInfo`` LTV 12 -> chip flag
CHIP_FLAG_PROJECT_CODES: Dict[str, int] = {
    "ac692": CHIP_FLAGS["JL_CHIP_FLAG_692X_ST_SOUNDBOX"],
    "ac693": CHIP_FLAGS["JL_CHIP_FLAG_693X_TWS_HEADSET"],
    "ac695": CHIP_FLAGS["JL_CHIP_FLAG_695X_SOUND_CARD"],
    "ac696": CHIP_FLAGS["JL_CHIP_FLAG_696X_SOUNDBOX"],
    "ac697": CHIP_FLAGS["JL_CHIP_FLAG_697X_TWS_HEADSET"],
    "ac701": CHIP_FLAGS["JL_CHIP_FLAG_701X_WATCH"],
    "ac707": CHIP_FLAGS["JL_CHIP_FLAG_707N_WATCH"],
}


def vendor_opcode_name(value: int) -> Optional[str]:
    """Vendor-canonical name for an RCSP opcode, or ``None`` when unknown."""
    return OPCODES.get(value)


def opcode_name(value: int) -> Optional[str]:
    """Best-effort opcode name (vendor table first, then OTA-only codes)."""
    return OPCODES.get(value) or OTA_OPCODES.get(value)


def error_name(code: int) -> Optional[str]:
    """Name for an RCSP status / sub-error code from ``ERRORS``."""
    return ERRORS.get(code)


def describe_status(code: int) -> str:
    """Human/log readable status: ``status=0x1001 SUB_ERR_PARAMETER``."""
    name = error_name(code)
    return f"status=0x{code:02X}" + (f" {name}" if name else "")


def is_sub_error(code: int) -> bool:
    """Sub-errors live in the 4096+ range (``SUB_ERR_*``)."""
    return int(code) >= 4096


def chip_name(flag: int) -> Optional[str]:
    return CHIP_FLAG_NAMES.get(flag)


def chip_flag_from_project_code(code: str) -> Optional[int]:
    """Map a ``projectCode`` string (LTV 12) to its vendor chip flag."""
    lowered = (code or "").lower()
    for fragment, flag in CHIP_FLAG_PROJECT_CODES.items():
        if fragment in lowered:
            return flag
    return None


def device_type_name(value: int) -> Optional[str]:
    return DEVICE_TYPE_NAMES.get(value)


def local_alias(name: str) -> Optional[str]:
    """OpenRCSP constant name -> vendor constant name (when they differ)."""
    return LOCAL_ALIASES.get(name)
''')
    with open(MOD, "w", encoding="utf-8") as fh:
        fh.write("".join(parts))
    print(f"wrote {SPEC} ({os.path.getsize(SPEC)} B)")
    print(f"wrote {MOD} ({os.path.getsize(MOD)} B)")
    print(f"opcodes={len(opcodes)} ota_opcodes={len(ota_opcodes)} errors={len(errors)} "
          f"chips={len(rcsp['chip_flag'])} groups={ {k: len(v) for k, v in groups.items()} }")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
