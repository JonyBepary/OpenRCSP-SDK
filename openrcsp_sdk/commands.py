"""Feature payload codecs verified against the vendor SDKs (Android + iOS).

Everything here is byte-layout evidence, not guesswork:

* **Light** — Android `RcspEventHandler` (attr 7 parse) and
  `LightControlInfo.toByteArray()` agree on an 11-byte layout; the iOS selector
  `cmdSetState:Mode:Red:Green:Blue:FlashInex:FlashFreq:SceneIndex:Hue:
  Saturation:Lightness:` shows the same field order (see §17 in PROTOCOL.md).
* **Key settings** — `ParseHelper.b(byte[])` parses ADV/key data as 3-byte
  `{keyNum, action, function}` triples; the iOS selector is
  `cmdHeadsetKeySettingKey:Action:Function:`.
* **File transfer** — `StartFileTransferParam.getParamData()` = `flag u8` +
  `size u32 BE` + UTF-8 path; `StopFileTransferParam` = `reason u8`.

Constants (light modes/scenes, key actions/functions) come from the vendor
enums (`com.jieli.bluetooth.bean.device.light.LightControlInfo`) and the app's
chip capability JSON (`assets/ac697x_headset_json.txt`).
"""

from __future__ import annotations

import dataclasses
import struct
from typing import Dict, Iterable, List, Optional, Tuple

from .protocol import ATTR_LIGHT, Attr

# --------------------------------------------------------------------------- #
# Light control (attribute 7, 11 bytes)
# --------------------------------------------------------------------------- #

LIGHT_STATES: Dict[int, str] = {0: "off", 1: "on", 2: "setting"}

LIGHT_MODES: Dict[int, str] = {0: "colourful", 1: "twinkle", 2: "scene"}

TWINKLE_MODES: Dict[int, str] = {
    0: "colourful", 1: "red", 2: "orange", 3: "yellow",
    4: "green", 5: "cyan", 6: "blue", 7: "purple",
}

TWINKLE_FREQS: Dict[int, str] = {0: "fast", 1: "slow", 2: "breathe", 3: "music"}

SCENE_MODES: Dict[int, str] = {
    0: "rainbow", 1: "heartbeat", 2: "candlelight", 3: "night-light",
    4: "stage", 5: "colorful-breathing", 6: "red-breathing", 7: "green-breathing",
    8: "blue-breathing", 9: "green-mood", 10: "beautiful-sunset",
    11: "music-rhythm",
}

LIGHT_PAYLOAD_LEN = 11


def _name(table: Dict[int, str], value: int) -> str:
    return table.get(int(value), f"unknown({value})")


@dataclasses.dataclass
class LightState:
    """`LightControlInfo` on the wire: ``switchState | lightMode << 2`` + 10 bytes."""

    switch_state: int = 0          # 0 off, 1 on, 2 "setting" (live preview)
    light_mode: int = 0            # 0 colourful, 1 twinkle, 2 scene
    red: int = 0
    green: int = 0
    blue: int = 0
    twinkle_mode: int = 0          # iOS: flashIndex
    twinkle_freq: int = 0          # iOS: flashFreq
    scene_mode: int = 0            # iOS: sceneIndex
    hue: int = 0                   # u16 BE
    saturation: int = 0
    luminance: int = 0

    # -- codec ------------------------------------------------------------

    def encode(self) -> bytes:
        head = (int(self.switch_state) & 0x03) | ((int(self.light_mode) & 0x03) << 2)
        return bytes([
            head,
            self.red & 0xFF, self.green & 0xFF, self.blue & 0xFF,
            self.twinkle_mode & 0xFF, self.twinkle_freq & 0xFF, self.scene_mode & 0xFF,
        ]) + struct.pack(">H", max(0, min(0xFFFF, int(self.hue)))) + bytes([
            self.saturation & 0xFF, self.luminance & 0xFF,
        ])

    @staticmethod
    def decode(payload: bytes) -> "LightState":
        if len(payload) < LIGHT_PAYLOAD_LEN:
            raise ValueError(
                f"light payload must be {LIGHT_PAYLOAD_LEN} bytes, got {len(payload)}")
        head = payload[0]
        hue = struct.unpack_from(">H", payload, 7)[0]
        return LightState(
            switch_state=head & 0x03,
            light_mode=(head >> 2) & 0x03,
            red=payload[1], green=payload[2], blue=payload[3],
            twinkle_mode=payload[4], twinkle_freq=payload[5], scene_mode=payload[6],
            hue=hue, saturation=payload[9], luminance=payload[10],
        )

    def to_attr(self) -> Attr:
        """Ready-to-send ``Attr`` for ``SetSysInfo`` (attribute 7)."""
        return Attr(ATTR_LIGHT, self.encode())

    # -- helpers ----------------------------------------------------------

    @property
    def is_on(self) -> bool:
        return self.switch_state in (1, 2)

    def describe(self) -> str:
        parts = [f"state={_name(LIGHT_STATES, self.switch_state)}",
                 f"mode={_name(LIGHT_MODES, self.light_mode)}"]
        if self.light_mode == 0:
            parts.append(f"rgb=#{self.red:02x}{self.green:02x}{self.blue:02x}")
        elif self.light_mode == 1:
            parts.append(_name(TWINKLE_MODES, self.twinkle_mode))
            parts.append(_name(TWINKLE_FREQS, self.twinkle_freq))
        else:
            parts.append(_name(SCENE_MODES, self.scene_mode))
            parts.append(f"hsl={self.hue},{self.saturation},{self.luminance}")
        return " ".join(parts)

    @classmethod
    def off(cls) -> "LightState":
        return cls(switch_state=0)

    @classmethod
    def colourful(cls, red: int, green: int, blue: int,
                  brightness: int = 0xFF) -> "LightState":
        return cls(switch_state=1, light_mode=0,
                   red=red, green=green, blue=blue, luminance=brightness)

    @classmethod
    def twinkle(cls, mode: int, freq: int = 0) -> "LightState":
        return cls(switch_state=1, light_mode=1, twinkle_mode=mode, twinkle_freq=freq)

    @classmethod
    def scene(cls, index: int, hue: int = 0, saturation: int = 0xFF,
              luminance: int = 0xFF) -> "LightState":
        return cls(switch_state=1, light_mode=2, scene_mode=index,
                   hue=hue, saturation=saturation, luminance=luminance)


# --------------------------------------------------------------------------- #
# Key settings (3-byte triples)
# --------------------------------------------------------------------------- #

KEY_ACTIONS: Dict[int, str] = {1: "single-click", 2: "double-click",
                               3: "triple-click", 4: "long-press"}

#: from the app's chip capability JSON (assets/ac697x_headset_json.txt)
KEY_FUNCTIONS: Dict[int, str] = {
    0: "none", 2: "voice-assistant", 3: "previous-track", 4: "next-track",
    5: "play-pause", 9: "volume-up", 10: "volume-down",
}

KEY_TRIPLE_LEN = 3


@dataclasses.dataclass(frozen=True)
class KeySetting:
    """One earbud button binding: which bud, which gesture, which action."""

    key: int          # 1 left, 2 right
    action: int       # KEY_ACTIONS
    function: int     # KEY_FUNCTIONS

    def encode(self) -> bytes:
        return bytes([self.key & 0xFF, self.action & 0xFF, self.function & 0xFF])

    def describe(self) -> str:
        side = {1: "left", 2: "right"}.get(self.key, f"key{self.key}")
        return (f"{side}/{_name(KEY_ACTIONS, self.action)}"
                f"/{_name(KEY_FUNCTIONS, self.function)}")


def parse_key_settings(payload: bytes) -> List[KeySetting]:
    """Decode `{key, action, function}` triples (ADV key settings / 0x02)."""
    out: List[KeySetting] = []
    for i in range(0, len(payload) - KEY_TRIPLE_LEN + 1, KEY_TRIPLE_LEN):
        out.append(KeySetting(payload[i], payload[i + 1], payload[i + 2]))
    return out


def encode_key_settings(items: Iterable[KeySetting]) -> bytes:
    return b"".join(item.encode() for item in items)


# --------------------------------------------------------------------------- #
# File transfer (0x16 start / 0x17 stop)
# --------------------------------------------------------------------------- #

FILE_TRANSFER_FLAG_OVERWRITE = 1  #: vendor default for "start transfer"

#: the vendor's start-file-transfer parameter: flag, size, path (no length prefix)
FILE_TRANSFER_HEADER_LEN = 5


@dataclasses.dataclass(frozen=True)
class FileTransferStart:
    """`StartFileTransferParam`: ``flag u8 | size u32 BE | path`` (UTF-8)."""

    path: str
    size: int
    flag: int = FILE_TRANSFER_FLAG_OVERWRITE

    def encode(self) -> bytes:
        if self.size < 0:
            raise ValueError("size must be non-negative")
        return bytes([self.flag & 0xFF]) + struct.pack(">I", self.size) + \
            self.path.encode("utf-8")

    @staticmethod
    def decode(payload: bytes) -> "FileTransferStart":
        if len(payload) < FILE_TRANSFER_HEADER_LEN:
            raise ValueError(
                f"file-transfer payload must be >= {FILE_TRANSFER_HEADER_LEN} bytes")
        return FileTransferStart(
            path=payload[5:].decode("utf-8", "replace"),
            size=struct.unpack_from(">I", payload, 1)[0],
            flag=payload[0],
        )


@dataclasses.dataclass(frozen=True)
class FileTransferStop:
    """`StopFileTransferParam`: one reason byte."""

    reason: int = 0

    def encode(self) -> bytes:
        return bytes([self.reason & 0xFF])

    @staticmethod
    def decode(payload: bytes) -> "FileTransferStop":
        if not payload:
            raise ValueError("file-transfer stop payload is empty")
        return FileTransferStop(reason=payload[0])


# --------------------------------------------------------------------------- #
# Attribute helpers
# --------------------------------------------------------------------------- #

def light_attr(state: LightState) -> Attr:
    """Attribute for ``0x08 SetSysInfo`` (public namespace, type 7)."""
    return state.to_attr()


def describe_light_attr(attr: Attr) -> Optional[str]:
    """Human form of a light attribute, or ``None`` for other attributes."""
    if attr.type != ATTR_LIGHT:
        return None
    return LightState.decode(attr.data).describe()


__all__ = [
    "LIGHT_STATES", "LIGHT_MODES", "TWINKLE_MODES", "TWINKLE_FREQS", "SCENE_MODES",
    "LightState", "KEY_ACTIONS", "KEY_FUNCTIONS", "KeySetting",
    "parse_key_settings", "encode_key_settings",
    "FileTransferStart", "FileTransferStop", "FILE_TRANSFER_FLAG_OVERWRITE",
    "light_attr", "describe_light_attr",
]
