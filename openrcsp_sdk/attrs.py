"""Typed attribute decoders/builders — parity with the vendor's public attrs.

`hoco/OpenRCSP` previously decoded a handful of attributes; this module gives
every public-namespace attribute a name and, where the vendor layout is verified,
a typed value. Unknown or unverified layouts fall back to :class:`RawAttr` with
their vendor name instead of guessing.

Verification notes per decoder are inline; layouts come from
``RcspEventHandler.parsePublicData`` / ``CmdHandler`` code and the
``CommandBuilder.buildSet*Cmd`` serializers of ``jl_bluetooth_rcsp`` 4.2.0.
"""

from __future__ import annotations

import dataclasses
import struct
from typing import Any, Callable, Dict, List, Optional, Sequence

from . import alarm as alarmmod
from . import commands as cmdmod
from . import music as musicmod
from .protocol import (
    ATTR_ALL_NOISE_MODE,
    ATTR_BATTERY,
    ATTR_CURRENT_NOISE_MODE,
    ATTR_EQ,
    ATTR_EQ_PRESET,
    ATTR_HIGH_AND_BASS,
    ATTR_LIGHT,
    ATTR_VOLUME,
    Attr,
    EqPreset,
    EqValue,
    VoiceMode,
)

# --------------------------------------------------------------------------- #
# Attribute registry
# --------------------------------------------------------------------------- #

#: public-namespace attribute id -> vendor constant name
from .reference import SYS_INFO_ATTRS  # noqa: E402  (grouped with the registry)

#: vendor name -> id (the vendor table is namespaced and therefore ambiguous for
#: a reverse lookup: id 0 is battery in the public namespace, SPDIF status in the
#: soundbox namespace, ID3 title in the music namespace, …)
ATTR_IDS: Dict[str, int] = dict(SYS_INFO_ATTRS)

#: id -> name **for the public namespace** (PROTOCOL.md §5.5)
PUBLIC_ATTR_NAMES: Dict[int, str] = {
    0: "battery", 1: "volume", 2: "device-info", 3: "err", 4: "eq",
    5: "file-type", 6: "cur-mode-type", 7: "light", 8: "fm-tx",
    9: "emitter-mode", 10: "emitter-connect-status", 11: "high-and-bass",
    12: "eq-preset", 13: "current-noise-mode", 14: "all-noise-mode",
    15: "phone-status", 16: "fixed-len-data", 17: "soundcard-eq-freq",
    18: "soundcard-eq-gain", 19: "soundcard", 20: "hearing-assist",
    21: "adaptive-anc", 22: "smart-no-pick", 23: "scene-denoise",
    24: "wind-noise-detection", 25: "vocal-booster", 26: "ai",
    27: "double-connect",
}

ATTR_NAMES: Dict[int, str] = dict(PUBLIC_ATTR_NAMES)

#: ids that carry a single unsigned byte (verified: builder writes one byte and
#: the handler reads ``attrData[0]``)
U8_ATTRS: Dict[int, str] = {
    5: "file-type",
    6: "cur-mode-type",
    9: "emitter-mode",
    10: "emitter-connect-status",
    15: "phone-status",
    26: "ai",
    27: "double-connect",
}
# --------------------------------------------------------------------------- #
# Value types
# --------------------------------------------------------------------------- #

@dataclasses.dataclass
class RawAttr:
    """Attribute whose payload layout is not verified (bytes kept verbatim)."""

    type: int
    name: Optional[str]
    data: bytes

    def describe(self) -> str:
        return f"{self.name or f'attr{self.type}'}: {self.data.hex() or '-'}"


@dataclasses.dataclass
class U8Value:
    """Single-byte attribute (file type, phone status, emitter mode, …)."""

    type: int
    name: Optional[str]
    value: int

    def describe(self) -> str:
        return f"{self.name or f'attr{self.type}'}={self.value}"


@dataclasses.dataclass
class HighBass:
    """Attribute 11: ``i32 BE arg2`` then ``i32 BE arg1`` (vendor order)."""

    arg2: int
    arg1: int

    def encode(self) -> bytes:
        return struct.pack(">ii", self.arg2, self.arg1)

    def describe(self) -> str:
        return f"high&bass arg2={self.arg2} arg1={self.arg1}"


@dataclasses.dataclass
class VoiceToggle:
    """Voice-feature switch: ``u8 version`` + ``u8 on`` when version is 0."""

    feature: str
    version: int = 0
    on: Optional[bool] = None

    def encode(self) -> bytes:
        out = bytes([self.version & 0xFF])
        if self.version == 0 and self.on is not None:
            out += bytes([1 if self.on else 0])
        return out

    def describe(self) -> str:
        state = "?" if self.on is None else ("on" if self.on else "off")
        return f"{self.feature} v{self.version} {state}"


@dataclasses.dataclass
class SceneDenoise:
    """Attribute 23: ``u8 version`` + ``u8 mode`` (0 smart, 1 mild, 2 balance, 3 depth)."""

    version: int = 0
    mode: int = 0

    MODES = {0: "smart", 1: "mild", 2: "balance", 3: "depth"}

    def encode(self) -> bytes:
        return bytes([self.version & 0xFF, self.mode & 0xFF])

    def describe(self) -> str:
        return f"scene-denoise v{self.version} {self.MODES.get(self.mode, self.mode)}"


@dataclasses.dataclass
class SmartNoPick:
    """Attribute 22: ``u8 version``, ``u8 op`` [, ``u8 on`` for op 0]."""

    version: int = 0
    op: int = 0
    on: Optional[bool] = None

    def encode(self) -> bytes:
        out = bytes([self.version & 0xFF, self.op & 0xFF])
        if self.version == 0 and self.op == 0 and self.on is not None:
            out += bytes([1 if self.on else 0])
        return out

    def describe(self) -> str:
        state = "" if self.on is None else f" on={self.on}"
        return f"smart-no-pick v{self.version} op={self.op}{state}"


@dataclasses.dataclass
class AdaptiveData:
    """Attribute 21: ``u8 on``, ``u8 state``, ``u8 code`` (no version byte)."""

    on: bool = False
    state: int = 0
    code: int = 0

    def encode(self) -> bytes:
        return bytes([1 if self.on else 0, self.state & 0xFF, self.code & 0xFF])

    def describe(self) -> str:
        return f"adaptive-anc on={self.on} state={self.state} code={self.code}"


@dataclasses.dataclass
class SoundCardInfo:
    """Attribute 19: ``u8 kind`` + ``u16 BE value``."""

    kind: int = 0
    value: int = 0

    def encode(self) -> bytes:
        return bytes([self.kind & 0xFF]) + struct.pack(">H", self.value & 0xFFFF)

    def describe(self) -> str:
        return f"sound-card kind={self.kind} value={self.value}"


@dataclasses.dataclass
class SoundCardEqGain:
    """Attribute 18: ``u8 len`` + gains (the length byte counts the gains)."""

    gains: List[int] = dataclasses.field(default_factory=list)

    def encode(self) -> bytes:
        return bytes([len(self.gains) & 0xFF]) + bytes(g & 0xFF for g in self.gains)

    def describe(self) -> str:
        return f"sound-card eq gains={self.gains}"


@dataclasses.dataclass
class FixedLenData:
    """Attribute 16: ``u8 kind`` + data (0 reverb, 1 dyn limiter, 2 sc effect, 3 atmosphere, 4 mic arg)."""

    kind: int = 0
    data: bytes = b""

    KINDS = {0: "reverberation", 1: "dynamic-limiter", 2: "sound-card-effect",
             3: "atmosphere", 4: "mic-arg"}

    def encode(self) -> bytes:
        return bytes([self.kind & 0xFF]) + self.data

    def describe(self) -> str:
        return f"{self.KINDS.get(self.kind, self.kind)} ({len(self.data)} B)"


# --------------------------------------------------------------------------- #
# Decoders
# --------------------------------------------------------------------------- #

def current_noise_mode(data: bytes) -> VoiceMode:
    return VoiceMode.decode(data)


def all_noise_modes(data: bytes) -> List[VoiceMode]:
    if len(data) % 9:
        raise ValueError("noise-mode list must be a multiple of 9 bytes")
    return [VoiceMode.decode(data[i:i + 9]) for i in range(0, len(data), 9)]


def voice_toggle(feature: str) -> Callable[[bytes], VoiceToggle]:
    def decode(data: bytes) -> VoiceToggle:
        if not data:
            raise ValueError(f"{feature}: empty payload")
        version = data[0]
        on = bool(data[1]) if version == 0 and len(data) > 1 else None
        return VoiceToggle(feature=feature, version=version, on=on)
    return decode


def scene_denoise(data: bytes) -> SceneDenoise:
    if not data:
        raise ValueError("scene-denoise: empty payload")
    return SceneDenoise(version=data[0], mode=data[1] if len(data) > 1 else 0)


def smart_no_pick(data: bytes) -> SmartNoPick:
    if not data:
        raise ValueError("smart-no-pick: empty payload")
    version = data[0]
    op = data[1] if len(data) > 1 else 0
    on = bool(data[2]) if version == 0 and op == 0 and len(data) > 2 else None
    return SmartNoPick(version=version, op=op, on=on)


def adaptive_data(data: bytes) -> AdaptiveData:
    if len(data) < 3:
        raise ValueError("adaptive-anc needs 3 bytes")
    return AdaptiveData(on=bool(data[0]), state=data[1], code=data[2])


def high_bass(data: bytes) -> HighBass:
    if len(data) < 8:
        raise ValueError("high&bass needs 8 bytes")
    arg2, arg1 = struct.unpack_from(">ii", data, 0)
    return HighBass(arg2=arg2, arg1=arg1)


def eq_value(data: bytes) -> EqValue:
    return EqValue.decode(data)


def eq_preset(data: bytes) -> EqPreset:
    return EqPreset.decode(data)


def light(data: bytes) -> cmdmod.LightState:
    return cmdmod.LightState.decode(data)


def sound_card_info(data: bytes) -> SoundCardInfo:
    if len(data) < 3:
        raise ValueError("sound-card info needs 3 bytes")
    return SoundCardInfo(kind=data[0], value=struct.unpack_from(">H", data, 1)[0])


def sound_card_eq_gain(data: bytes) -> SoundCardEqGain:
    if not data:
        raise ValueError("sound-card eq: empty payload")
    count = data[0]
    return SoundCardEqGain(gains=list(data[1:1 + count]))


def fixed_len_data(data: bytes) -> FixedLenData:
    if not data:
        raise ValueError("fixed-len data: empty payload")
    return FixedLenData(kind=data[0], data=data[1:])


#: attr id -> decoder (public namespace)
DECODERS: Dict[int, Callable[[bytes], Any]] = {
    ATTR_BATTERY: lambda d: U8Value(ATTR_BATTERY, ATTR_NAMES.get(ATTR_BATTERY), d[0]),
    ATTR_VOLUME: lambda d: U8Value(ATTR_VOLUME, ATTR_NAMES.get(ATTR_VOLUME), d[0]),
    ATTR_EQ: eq_value,
    ATTR_EQ_PRESET: eq_preset,
    ATTR_CURRENT_NOISE_MODE: current_noise_mode,
    ATTR_ALL_NOISE_MODE: all_noise_modes,
    ATTR_HIGH_AND_BASS: high_bass,
    ATTR_LIGHT: light,
    16: fixed_len_data,
    18: sound_card_eq_gain,
    19: sound_card_info,
    21: adaptive_data,
    22: smart_no_pick,
    23: scene_denoise,
    24: voice_toggle("wind-noise-detection"),
    25: voice_toggle("vocal-booster"),
}


def parse_attr(attr: Attr) -> Any:
    """Decode one attribute into a typed value, or :class:`RawAttr` when unknown."""
    data = attr.data or b""
    decoder = DECODERS.get(attr.type)
    if decoder is not None:
        try:
            return decoder(data)
        except (ValueError, IndexError, struct.error):
            pass
    if attr.type in U8_ATTRS and data:
        return U8Value(attr.type, U8_ATTRS[attr.type], data[0])
    # RTC and music namespaces share the Attr type but live in other modules
    if attr.type in (0, 1, 2, 3) and len(data) == 9:
        try:
            return current_noise_mode(data)
        except ValueError:
            pass
    return RawAttr(attr.type, ATTR_NAMES.get(attr.type), data)


def parse_attrs(attrs: Sequence[Attr]) -> Dict[int, Any]:
    """Decode a list of attributes into ``{attr id: typed value}``."""
    out: Dict[int, Any] = {}
    for attr in attrs:
        out[attr.type] = parse_attr(attr)
    return out


def describe_attr(parsed: Any) -> str:
    """One-line description for logs/UI."""
    if hasattr(parsed, "describe"):
        return parsed.describe()
    return repr(parsed)


# --------------------------------------------------------------------------- #
# Builders (verified serializers)
# --------------------------------------------------------------------------- #

def light_attr(state: "cmdmod.LightState") -> Attr:
    return Attr(ATTR_LIGHT, state.encode())


def default_light(on: bool = True) -> "cmdmod.LightState":
    """Neutral light state used when the device has not reported one yet."""
    return cmdmod.LightState(switch_state=1 if on else 0, light_mode=0,
                             red=0xFF, green=0xFF, blue=0xFF, luminance=0xFF)


def high_bass_attr(arg1: int, arg2: int) -> Attr:
    """Attr 11 builder (vendor copies the second argument first, see PROTOCOL §5.5)."""
    return Attr(ATTR_HIGH_AND_BASS, HighBass(arg2=arg2, arg1=arg1).encode())


def voice_toggle_attr(attr_id: int, on: bool, version: int = 0) -> Attr:
    feature = ATTR_NAMES.get(attr_id, f"attr{attr_id}")
    return Attr(attr_id, VoiceToggle(feature=feature, version=version, on=on).encode())


def scene_denoise_attr(mode: int, version: int = 0) -> Attr:
    return Attr(23, SceneDenoise(version=version, mode=mode).encode())


def smart_no_pick_attr(on: bool, version: int = 0) -> Attr:
    return Attr(22, SmartNoPick(version=version, op=0, on=on).encode())


def adaptive_anc_attr(on: bool, state: int = 0, code: int = 0) -> Attr:
    return Attr(21, AdaptiveData(on=on, state=state, code=code).encode())


__all__ = [
    "ATTR_NAMES", "ATTR_IDS", "U8_ATTRS", "DECODERS",
    "RawAttr", "U8Value", "HighBass", "VoiceToggle", "SceneDenoise", "SmartNoPick",
    "AdaptiveData", "SoundCardInfo", "SoundCardEqGain", "FixedLenData",
    "parse_attr", "parse_attrs", "describe_attr",
    "light_attr", "default_light", "high_bass_attr", "voice_toggle_attr", "scene_denoise_attr",
    "smart_no_pick_attr", "adaptive_anc_attr",
]
