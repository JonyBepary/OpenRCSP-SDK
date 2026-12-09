"""Pure state/push decoding for the Hoco RCSP daemon (no I/O, unit-testable).

Kept separate from `daemon.py` so the protocol logic can be tested without
BlueZ, D-Bus or hardware.
"""

from __future__ import annotations

import dataclasses
from typing import Dict, List, Optional

from .protocol import (
    ATTR_CURRENT_NOISE_MODE,
    ATTR_EQ,
    ATTR_EQ_PRESET,
    ATTR_VOLUME,
    Attr,
    EqValue,
    VoiceMode,
)

#: ADV LTV types that carry the battery byte (AttrAndFunCode.ADV_TYPE_*)
ADV_TYPE_BATTERY = 0


@dataclasses.dataclass
class DeviceState:
    connected: bool = False
    device_name: str = "HOCO EQ34 Plus ANC"
    battery: int = 0
    charging: bool = False
    left_battery: int = 0
    left_charging: bool = False
    right_battery: int = 0
    right_charging: bool = False
    case_battery: int = 0
    case_charging: bool = False
    anc_mode: int = 0
    anc_level: int = 0
    anc_max: int = 0
    eq_preset: int = 0
    eq_gains: List[int] = dataclasses.field(default_factory=list)
    eq_freqs: List[int] = dataclasses.field(default_factory=list)
    volume: int = 0
    #: attribute 11 (vendor order: arg2 then arg1)
    high_bass_arg1: int = 0
    high_bass_arg2: int = 0
    #: human-readable light state (attribute 7)
    light_state: str = ""
    #: every decoded attribute seen this session (attr id -> description)
    features: Dict[int, str] = dataclasses.field(default_factory=dict)
    features_json: str = "{}"
    #: music namespace (0x01) / ID3 namespace (0x00)
    music_playing: bool = False
    music_title: str = ""
    music_artist: str = ""
    music_album: str = ""
    music_time: int = 0
    music_total: int = 0
    play_mode: int = 0
    #: RTC namespace (0x02)
    rtc_version: int = 0
    alarm_index: int = 0
    #: PublicSettings (0x33); 255 = unknown for brightness
    brightness: int = 255
    flashlight: bool = False
    #: last decoded light state (for the on/off toggle method)
    light: Optional[object] = None

    def as_dbus(self) -> Dict[str, object]:
        return {
            "Connected": self.connected,
            "DeviceName": self.device_name,
            "Battery": self.battery,
            "Charging": self.charging,
            "LeftBattery": self.left_battery,
            "LeftCharging": self.left_charging,
            "RightBattery": self.right_battery,
            "RightCharging": self.right_charging,
            "CaseBattery": self.case_battery,
            "CaseCharging": self.case_charging,
            "AncMode": self.anc_mode,
            "AncLevel": self.anc_level,
            "AncMax": self.anc_max,
            "EqPreset": self.eq_preset,
            "EqGains": list(self.eq_gains),
            "EqFreqs": list(self.eq_freqs),
            "Volume": self.volume,
            "HighBassArg1": self.high_bass_arg1,
            "HighBassArg2": self.high_bass_arg2,
            "LightState": self.light_state,
            "FeaturesJson": self.features_json,
            "MusicTitle": self.music_title,
            "MusicArtist": self.music_artist,
            "MusicAlbum": self.music_album,
            "MusicPlaying": self.music_playing,
            "MusicTime": self.music_time,
            "MusicTotal": self.music_total,
            "PlayMode": self.play_mode,
            "RtcVersion": self.rtc_version,
            "AlarmIndex": self.alarm_index,
            "Brightness": self.brightness,
            "Flashlight": self.flashlight,
        }


def clamp_battery(byte: int) -> int:
    """Battery byte: bit7 = charging, bits 0..6 = percent (clamped to 100)."""
    return min(100, byte & 0x7F)


def is_charging(byte: int) -> bool:
    return bool(byte & 0x80)


def _battery_changes_from_triple(data: bytes) -> Dict[str, object]:
    """Decode 1..3 battery bytes ([left, right, case]) into state changes."""
    changes: Dict[str, object] = {}
    if not data:
        return changes

    l_pct = clamp_battery(data[0])
    l_chg = is_charging(data[0])
    changes["LeftBattery"] = l_pct
    changes["LeftCharging"] = l_chg

    active = [p for p in (l_pct,) if p > 0]
    chg = l_chg

    if len(data) >= 2:
        r_pct = clamp_battery(data[1])
        r_chg = is_charging(data[1])
        changes["RightBattery"] = r_pct
        changes["RightCharging"] = r_chg
        if r_pct > 0:
            active.append(r_pct)
        chg = chg or r_chg

    if len(data) >= 3:
        changes["CaseBattery"] = clamp_battery(data[2])
        changes["CaseCharging"] = is_charging(data[2])

    changes["Battery"] = min(active) if active else l_pct
    changes["Charging"] = chg
    return changes


def parse_adv_info(payload: bytes) -> Dict[str, object]:
    """Decode a `0xC1 GetADVInfo` LTV stream (`[len][type][data...]`)."""
    changes: Dict[str, object] = {}
    i = 0
    while i + 2 <= len(payload):
        length = payload[i]
        if length < 1 or i + 1 + length > len(payload):
            break
        atype = payload[i + 1]
        data = payload[i + 2 : i + 1 + length]
        if atype == ADV_TYPE_BATTERY and data:
            changes.update(_battery_changes_from_triple(data))
            break
        i += 1 + length
    return changes


def parse_adv_push(payload: bytes) -> Dict[str, object]:
    """Decode a `0xC2 NotifyAdvInfo` payload into state changes.

    Supports both the fixed JieLi VID block (`05 D6 ... [mac 6B] [ver] L R C seq`)
    and LTV (`[len][type][data...]`) frames.
    """
    if not payload:
        return {}

    if len(payload) >= 17 and payload[:2] == b"\x05\xd6":
        return _battery_changes_from_triple(payload[14:17])

    changes = parse_adv_info(payload)
    if "Battery" not in changes:
        last = payload[-1]
        changes["Battery"] = clamp_battery(last)
        changes["Charging"] = is_charging(last)
    return changes


def clamp_anc_level(level: int, anc_max: int) -> int:
    """Levels are 0..max; max == 0 means the device exposes no level control."""
    if anc_max <= 0:
        return 0
    return max(0, min(int(level), int(anc_max)))


def parse_eq_freqs(payload: bytes) -> List[int]:
    """Optional helper: band centres from an EQ preset payload (attr 12)."""
    from .protocol import EqPreset

    return EqPreset.decode(payload).freqs


def state_changes_from_attrs(attrs: List[Attr],
                             state: Optional["DeviceState"] = None) -> Dict[str, object]:
    """Map attribute TLVs (from 0x07 replies or 0x09 echoes) to state changes.

    When ``state`` is given, every decoded attribute also accumulates into
    ``state.features`` and is published as ``FeaturesJson`` (additive D-Bus
    property), so the whole verified attribute surface is observable even for
    values that have no dedicated property yet.
    """
    from . import attrs as attrlib
    import json

    changes: Dict[str, object] = {}
    for attr in attrs:
        if attr.type == ATTR_CURRENT_NOISE_MODE and len(attr.data) == 9:
            vm = VoiceMode.decode(attr.data)
            changes["AncMode"] = vm.mode
            changes["AncMax"] = max(vm.left_max, vm.right_max)
            changes["AncLevel"] = clamp_anc_level(
                max(vm.left_cur, vm.right_cur), changes["AncMax"]  # type: ignore[arg-type]
            )
        elif attr.type == ATTR_EQ and attr.data:
            try:
                value = EqValue.decode(attr.data)
                changes["EqPreset"] = value.mode
                changes["EqGains"] = list(value.gains)
            except ValueError:
                pass
        elif attr.type == ATTR_EQ_PRESET and attr.data:
            from .protocol import EqPreset

            try:
                preset = EqPreset.decode(attr.data)
                if preset.freqs:
                    changes["EqFreqs"] = list(preset.freqs)
            except ValueError:
                pass
        elif attr.type == ATTR_VOLUME and attr.data:
            changes["Volume"] = int(attr.data[0])

        # generic typed decoding (attrs.py) fills the remaining properties and
        # the FeaturesJson snapshot
        parsed = attrlib.parse_attr(attr)
        if isinstance(parsed, attrlib.HighBass):
            changes["HighBassArg1"] = parsed.arg1
            changes["HighBassArg2"] = parsed.arg2
        if attr.type == 7 and hasattr(parsed, "describe"):        # light
            changes["LightState"] = parsed.describe()
            if state is not None:
                state.light = parsed
        if state is not None and hasattr(parsed, "describe"):
            state.features[attr.type] = parsed.describe()
        if state is not None:
            changes["FeaturesJson"] = json.dumps(
                {str(k): v for k, v in sorted(state.features.items())}, sort_keys=True)
    return changes


def state_changes_for_function(function: int, attrs: List[Attr],
                               state: Optional["DeviceState"] = None) -> Dict[str, object]:
    """Decode a SysInfo reply/push for *any* namespace.

    ``function`` is the namespace byte that precedes the attribute TLVs
    (``0xFF`` public, ``0x01`` music, ``0x00`` ID3, ``0x02`` RTC, …).  Unknown
    namespaces fall back to the public decoder, which is harmless because the
    attribute ids overlap but every decoder validates its own payload length.
    """
    from . import music as musicmod
    from .protocol import FUNC_MUSIC, FUNC_RTC

    if function == FUNC_MUSIC:
        changes: Dict[str, object] = {}
        status = musicmod.parse_music_status(attrs)
        if status.total or status.playing:
            changes.update(MusicPlaying=status.playing, MusicTime=status.current,
                           MusicTotal=status.total)
        name = musicmod.parse_music_name(attrs)
        if name is not None and name.name:
            changes["MusicTitle"] = name.name
        mode = musicmod.parse_play_mode(attrs)
        if mode is not None:
            changes["PlayMode"] = mode
        return changes
    if function == FUNC_RTC:
        changes = {}
        for attr in attrs:
            if attr.type == 4 and attr.data:          # alarm version
                changes["RtcVersion"] = attr.data[0]
            elif attr.type == 2 and attr.data:        # current alarm index
                changes["AlarmIndex"] = attr.data[0]
        return changes
    if function == 0x00:                              # ID3 metadata
        info = musicmod.parse_id3(attrs)
        changes = {}
        if info.title:
            changes["MusicTitle"] = info.title
        if info.artist:
            changes["MusicArtist"] = info.artist
        if info.album:
            changes["MusicAlbum"] = info.album
        if info.total_time or info.current_time:
            changes.update(MusicTotal=info.total_time, MusicTime=info.current_time,
                           MusicPlaying=info.playing)
        return changes
    return state_changes_from_attrs(attrs, state)


def settings_changes(payload: bytes) -> Dict[str, object]:
    """Decode a `0x33 PublicSettings` payload into brightness/flashlight state."""
    from . import settings as settingsmod

    try:
        msg = settingsmod.PublicSetting.decode(payload)
    except ValueError:
        return {}
    if msg.op not in (settingsmod.OP_SET, settingsmod.OP_NOTIFY, settingsmod.OP_READ):
        return {}
    if msg.function == settingsmod.FUNC_BRIGHTNESS:
        level = settingsmod.brightness_level(msg.payload)
        if level is not None:
            return {"Brightness": level}
    elif msg.function == settingsmod.FUNC_FLASHLIGHT:
        state = settingsmod.flashlight_state(msg.payload)
        if state is not None:
            return {"Flashlight": state}
    return {}


def build_voice_mode(state: DeviceState, *, mode: Optional[int] = None,
                     level: Optional[int] = None) -> VoiceMode:
    """Compose a VoiceMode, preserving max values (PROTOCOL.md §5.6)."""
    anc_max = max(0, int(state.anc_max))
    lvl = clamp_anc_level(state.anc_level if level is None else level, anc_max)
    return VoiceMode(
        mode=int(state.anc_mode if mode is None else mode),
        left_max=anc_max,
        right_max=anc_max,
        left_cur=lvl,
        right_cur=lvl,
    )
