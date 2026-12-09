"""Remaining opcode families: Auracast assistant (0x35), translation (0x34), health (0xA1).

These carry a one-byte ``op`` (or are fully opaque) followed by an
operation payload. Op code tables are taken from the vendor classes:

* ``AuracastAssistantCmd`` — ``OP_SCAN_AURACAST_BROADCAST = 1`` … ``OP_REBOOT_DEVICE = 35``
  plus ``ACTION_READ/SET/NOTIFY`` and ``ACTION_ADD_SOURCE/REMOVE_SOURCE``.
* ``TranslationModeCmd$*Param`` — ``ReadModeParam`` 0, ``SetModeParam`` 1,
  ``NotifyModeParam`` 2, ``PushAudioDataParam`` 3, ``CheckCacheInfoParam`` 4,
  ``NotifyCacheInfoParam`` 5.
* ``PushMessageCmd.Param`` — the payload is a ``BaseInfo.toData()`` blob whose
  layout is **not** verified, so it stays opaque.

None of these are exercised by the HOCO EQ34 Plus ANC (it reports
``functionMask 0x00000000`` and is a headset); the codecs exist so the library
covers the vendor surface for devices that do implement them.
"""

from __future__ import annotations

import dataclasses
from typing import Dict, Optional

from .protocol import CMD_AURACAST_ASSISTANT, CMD_HEALTH_PUSH, CMD_TRANSLATION_MODE

# --------------------------------------------------------------------------- #
# Auracast assistant (0x35)
# --------------------------------------------------------------------------- #

AURACAST_SCAN_BROADCAST = 1
AURACAST_NOTIFY_BROADCAST_INFO = 2
AURACAST_DEVICE_STATE = 3
AURACAST_BROADCAST_CTRL = 4
AURACAST_NOTIFY_BROADCAST_STATE = 5
AURACAST_DEVICE_LOGIN = 32
AURACAST_MODIFY_LOGIN_PASSWORD = 33
AURACAST_BROADCAST_SETTINGS = 34
AURACAST_REBOOT_DEVICE = 35

AURACAST_OPS: Dict[int, str] = {
    AURACAST_SCAN_BROADCAST: "scan-broadcast",
    AURACAST_NOTIFY_BROADCAST_INFO: "notify-broadcast-info",
    AURACAST_DEVICE_STATE: "device-state",
    AURACAST_BROADCAST_CTRL: "broadcast-control",
    AURACAST_NOTIFY_BROADCAST_STATE: "notify-broadcast-state",
    AURACAST_DEVICE_LOGIN: "device-login",
    AURACAST_MODIFY_LOGIN_PASSWORD: "modify-login-password",
    AURACAST_BROADCAST_SETTINGS: "broadcast-settings",
    AURACAST_REBOOT_DEVICE: "reboot-device",
}

ACTION_READ = 0
ACTION_SET = 1
ACTION_NOTIFY = 2
ACTION_ADD_SOURCE = 1
ACTION_REMOVE_SOURCE = 2

AURACAST_ACTIONS: Dict[int, str] = {ACTION_READ: "read", ACTION_SET: "set",
                                    ACTION_NOTIFY: "notify"}


@dataclasses.dataclass
class AuracastAssistant:
    """`0x35` payload: ``op u8`` + operation payload (kept opaque)."""

    op: int = AURACAST_SCAN_BROADCAST
    payload: bytes = b""

    def encode(self) -> bytes:
        if not 0 <= self.op <= 0xFF:
            raise ValueError("auracast op must fit in a byte")
        return bytes([self.op]) + self.payload

    @staticmethod
    def decode(payload: bytes) -> "AuracastAssistant":
        if not payload:
            raise ValueError("auracast payload is empty")
        return AuracastAssistant(op=payload[0], payload=payload[1:])

    def describe(self) -> str:
        return (f"auracast {AURACAST_OPS.get(self.op, self.op)} "
                f"({len(self.payload)} B)")


# --------------------------------------------------------------------------- #
# Translation mode (0x34)
# --------------------------------------------------------------------------- #

TRANSLATION_READ_MODE = 0
TRANSLATION_SET_MODE = 1
TRANSLATION_NOTIFY_MODE = 2
TRANSLATION_PUSH_AUDIO = 3
TRANSLATION_CHECK_CACHE = 4
TRANSLATION_NOTIFY_CACHE = 5

TRANSLATION_OPS: Dict[int, str] = {
    TRANSLATION_READ_MODE: "read-mode",
    TRANSLATION_SET_MODE: "set-mode",
    TRANSLATION_NOTIFY_MODE: "notify-mode",
    TRANSLATION_PUSH_AUDIO: "push-audio",
    TRANSLATION_CHECK_CACHE: "check-cache",
    TRANSLATION_NOTIFY_CACHE: "notify-cache",
}


@dataclasses.dataclass
class TranslationMode:
    """`0x34` payload: ``op u8`` + operation payload (kept opaque)."""

    op: int = TRANSLATION_READ_MODE
    payload: bytes = b""

    def encode(self) -> bytes:
        if not 0 <= self.op <= 0xFF:
            raise ValueError("translation op must fit in a byte")
        return bytes([self.op]) + self.payload

    @staticmethod
    def decode(payload: bytes) -> "TranslationMode":
        if not payload:
            raise ValueError("translation payload is empty")
        return TranslationMode(op=payload[0], payload=payload[1:])

    def describe(self) -> str:
        return (f"translation {TRANSLATION_OPS.get(self.op, self.op)} "
                f"({len(self.payload)} B)")


# --------------------------------------------------------------------------- #
# Health push (0xA1)
# --------------------------------------------------------------------------- #

@dataclasses.dataclass
class HealthPush:
    """`0xA1` payload: a ``BaseInfo`` blob (layout unverified → opaque)."""

    payload: bytes = b""

    def encode(self) -> bytes:
        return bytes(self.payload)

    @staticmethod
    def decode(payload: bytes) -> "HealthPush":
        return HealthPush(payload=bytes(payload))

    def describe(self) -> str:
        return f"health-push ({len(self.payload)} B)"


__all__ = [
    "CMD_AURACAST_ASSISTANT", "CMD_TRANSLATION_MODE", "CMD_HEALTH_PUSH",
    "AURACAST_OPS", "AURACAST_ACTIONS", "ACTION_READ", "ACTION_SET", "ACTION_NOTIFY",
    "ACTION_ADD_SOURCE", "ACTION_REMOVE_SOURCE",
    "AURACAST_SCAN_BROADCAST", "AURACAST_DEVICE_LOGIN", "AURACAST_REBOOT_DEVICE",
    "AuracastAssistant",
    "TRANSLATION_OPS", "TRANSLATION_READ_MODE", "TRANSLATION_SET_MODE",
    "TRANSLATION_NOTIFY_MODE", "TRANSLATION_PUSH_AUDIO", "TRANSLATION_CHECK_CACHE",
    "TRANSLATION_NOTIFY_CACHE", "TranslationMode",
    "HealthPush",
]
