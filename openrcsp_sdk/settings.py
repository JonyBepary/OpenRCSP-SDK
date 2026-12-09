"""PublicSettings (0x33) — the generic settings channel.

Wire layout verified against the vendor SDK:

* ``SettingData.toData()``       → ``u8 version`` + data
* ``SettingFunction.convertData(function, funcVersion, op, payload)``
                                 → ``u16 BE function`` + ``u8 funcVersion`` + ``u8 op`` + payload
* ``SettingFunction`` is wrapped in ``SettingData(version=0, …)``

so a `0x33` request payload is::

    version u8 | function u16 BE | funcVersion u8 | op u8 | payload…

Operations and function ids come from
``com.jieli.bluetooth.bean.settings.v0.SettingFunction`` (``OP_*``, ``FUNC_*``).
"""

from __future__ import annotations

import dataclasses
import struct
from typing import Dict, Optional

from .protocol import CMD_PUBLIC_SETTINGS

#: operation codes (SettingFunction.OP_*)
OP_READ = 0
OP_SET = 1
OP_NOTIFY = 2

OPS: Dict[int, str] = {OP_READ: "read", OP_SET: "set", OP_NOTIFY: "notify"}

#: function ids (SettingFunction.FUNC_*)
FUNC_BRIGHTNESS = 1
FUNC_FLASHLIGHT = 2
FUNC_BOUND_DEVICE_STATE = 3
FUNC_USING_RESOURCE = 4
FUNC_4G_NETWORK_FUNCTION = 5
FUNC_REPLACE_TONE_FILE = 6
FUNC_SCREEN_INFO = 7
FUNC_SDK_MESSAGE = 8

FUNCTIONS: Dict[int, str] = {
    FUNC_BRIGHTNESS: "brightness",
    FUNC_FLASHLIGHT: "flashlight",
    FUNC_BOUND_DEVICE_STATE: "bound-device-state",
    FUNC_USING_RESOURCE: "using-resource",
    FUNC_4G_NETWORK_FUNCTION: "4g-network",
    FUNC_REPLACE_TONE_FILE: "replace-tone-file",
    FUNC_SCREEN_INFO: "screen-info",
    FUNC_SDK_MESSAGE: "sdk-message",
}

SETTING_HEADER_LEN = 5      # u8 version + u16 function + u8 funcVersion + u8 op


@dataclasses.dataclass
class PublicSetting:
    """One `0x33 PublicSettings` message."""

    function: int
    op: int = OP_READ
    payload: bytes = b""
    func_version: int = 0
    version: int = 0

    def encode(self) -> bytes:
        if self.function < 0 or self.function > 0xFFFF:
            raise ValueError("function id must fit in u16")
        return (
            bytes([self.version & 0xFF])
            + struct.pack(">H", self.function)
            + bytes([self.func_version & 0xFF, self.op & 0xFF])
            + self.payload
        )

    @staticmethod
    def decode(payload: bytes) -> "PublicSetting":
        if len(payload) < SETTING_HEADER_LEN:
            raise ValueError(
                f"0x33 payload must be >= {SETTING_HEADER_LEN} bytes, got {len(payload)}")
        version = payload[0]
        function = struct.unpack_from(">H", payload, 1)[0]
        func_version = payload[3]
        op = payload[4]
        return PublicSetting(function=function, op=op, payload=payload[5:],
                             func_version=func_version, version=version)

    # -- convenience -------------------------------------------------------

    @property
    def opcode(self) -> int:
        return CMD_PUBLIC_SETTINGS

    def describe(self) -> str:
        return (f"{FUNCTIONS.get(self.function, f'function{self.function}')}"
                f"/{OPS.get(self.op, self.op)} ({len(self.payload)} B payload)")

    @classmethod
    def read(cls, function: int, func_version: int = 0) -> "PublicSetting":
        return cls(function=function, op=OP_READ, func_version=func_version)

    @classmethod
    def write(cls, function: int, payload: bytes, func_version: int = 0) -> "PublicSetting":
        return cls(function=function, op=OP_SET, payload=payload,
                   func_version=func_version)


def brightness_level(payload: bytes) -> Optional[int]:
    """Decode the brightness function payload (first byte = 0..100)."""
    return payload[0] if payload else None


def flashlight_state(payload: bytes) -> Optional[bool]:
    return bool(payload[0]) if payload else None


__all__ = [
    "CMD_PUBLIC_SETTINGS", "OP_READ", "OP_SET", "OP_NOTIFY", "OPS", "FUNCTIONS",
    "FUNC_BRIGHTNESS", "FUNC_FLASHLIGHT", "FUNC_BOUND_DEVICE_STATE",
    "FUNC_USING_RESOURCE", "FUNC_4G_NETWORK_FUNCTION", "FUNC_REPLACE_TONE_FILE",
    "FUNC_SCREEN_INFO", "FUNC_SDK_MESSAGE",
    "PublicSetting", "brightness_level", "flashlight_state",
]
