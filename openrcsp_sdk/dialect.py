"""Unified chipset/device dialect interface and registry for OpenRCSP-SDK.

New JieLi chip variants and vendor dialects (e.g. QCY JL_NEW, AC700x, BLE-only)
must implement ``RcspDialect`` and register via ``register_dialect()`` so
daemons and UIs work without vendor-specific ``if/else`` branches.

Core-only pure Python stdlib; zero I/O or D-Bus dependencies.
"""

from __future__ import annotations

import dataclasses
from abc import ABC, abstractmethod
from typing import Dict, List, Mapping, Optional, Sequence, Tuple, Type

from . import eq as eqmod
from . import state as statemod
from .protocol import (
    ATTR_CURRENT_NOISE_MODE,
    ATTR_EQ,
    ATTR_EQ_PRESET,
    ATTR_VOLUME,
    CMD_GET_ADV_INFO,
    CMD_GET_SYS_INFO,
    CMD_NOTIFY_ADV_INFO,
    CMD_PUBLIC_SETTINGS,
    CMD_SET_SYS_INFO,
    CMD_UPDATE_SYS_INFO,
    FUNC_MUSIC,
    FUNC_PUBLIC,
    Attr,
    EqValue,
    Frame,
    decode_attrs,
    get_sysinfo_payload,
    mask_for,
    set_sysinfo_payload,
)


@dataclasses.dataclass(frozen=True)
class DialectCapabilities:
    requires_rcsp_auth: bool = True
    rfcomm_channel: int = 1
    eq_bands: int = eqmod.EQ_BANDS
    anc_scenes: Tuple[str, ...] = ()
    has_ldac: bool = False
    has_multipoint: bool = False
    #: vendor chip flags this dialect is limited to (empty = any chip).
    #: Values come from ``reference.CHIP_FLAGS`` (e.g. AC697x = 4).
    chip_flags: Tuple[int, ...] = ()


@dataclasses.dataclass(frozen=True)
class RcspRequest:
    opcode: int
    payload: bytes = b""
    has_response: bool = True
    timeout: float = 2.0


class RcspDialect(ABC):
    """Abstract protocol dialect mapping RCSP frames to normalized DeviceState."""

    name: str = "base"
    capabilities: DialectCapabilities = DialectCapabilities()

    @classmethod
    @abstractmethod
    def matches(cls, target_info: Mapping[int, bytes], modalias: str = "") -> bool:
        """Return True if this dialect handles the connected device."""

    @abstractmethod
    def build_refresh_requests(self, state: statemod.DeviceState) -> List[RcspRequest]:
        """Requests sent on attach / Refresh() to populate initial DeviceState."""

    @abstractmethod
    def build_ensure_anc_requests(self, state: statemod.DeviceState) -> List[RcspRequest]:
        """Requests sent before writing ANC if AncMax/state is not yet populated."""

    @abstractmethod
    def decode_response(
        self, opcode: int, payload: bytes, state: statemod.DeviceState
    ) -> Dict[str, object]:
        """Decode a command response payload into normalized DeviceState changes."""

    @abstractmethod
    def decode_push(
        self, frame: Frame, state: statemod.DeviceState
    ) -> Dict[str, object]:
        """Decode an unsolicited device push frame into DeviceState changes."""

    @abstractmethod
    def build_set_anc(
        self, mode: int, level: Optional[int], state: statemod.DeviceState
    ) -> List[RcspRequest]:
        """Build request(s) to set ANC mode (0=off, 1=anc, 2=transparency) and level."""

    @abstractmethod
    def build_set_eq_preset(
        self, preset: int, state: statemod.DeviceState
    ) -> List[RcspRequest]:
        """Build request(s) to select a factory EQ preset."""

    @abstractmethod
    def build_set_eq_gains(
        self, gains: Sequence[int], state: statemod.DeviceState
    ) -> List[RcspRequest]:
        """Build request(s) to apply custom 10-band EQ gains."""

    @abstractmethod
    def build_set_volume(
        self, volume: int, state: statemod.DeviceState
    ) -> List[RcspRequest]:
        """Build request(s) to set device volume."""


class DefaultRcspDialect(RcspDialect):
    """Standard JieLi RCSP dialect (0x07/0x08 SysInfo + 0xC1/0xC2 ADV)."""

    name = "jieli-standard"
    capabilities = DialectCapabilities(requires_rcsp_auth=True, rfcomm_channel=1)

    @classmethod
    def matches(cls, target_info: Mapping[int, bytes], modalias: str = "") -> bool:
        return True

    def build_refresh_requests(self, state: statemod.DeviceState) -> List[RcspRequest]:
        reqs = [
            RcspRequest(
                CMD_GET_SYS_INFO,
                get_sysinfo_payload(
                    FUNC_PUBLIC,
                    mask_for(ATTR_CURRENT_NOISE_MODE, ATTR_EQ, ATTR_VOLUME),
                ),
            ),
            RcspRequest(CMD_GET_ADV_INFO, b"\xff\xff\xff\xff", timeout=2.0),
            # music namespace: status | file name (read-only, best effort)
            RcspRequest(
                CMD_GET_SYS_INFO,
                get_sysinfo_payload(FUNC_MUSIC, mask_for(0, 1)),
                timeout=2.0,
            ),
        ]
        if not state.eq_freqs:
            reqs.append(
                RcspRequest(
                    CMD_GET_SYS_INFO,
                    get_sysinfo_payload(FUNC_PUBLIC, mask_for(ATTR_EQ_PRESET)),
                    timeout=3.0,
                )
            )
        return reqs

    def build_ensure_anc_requests(self, state: statemod.DeviceState) -> List[RcspRequest]:
        if state.anc_max > 0:
            return []
        return [
            RcspRequest(
                CMD_GET_SYS_INFO,
                get_sysinfo_payload(FUNC_PUBLIC, mask_for(ATTR_CURRENT_NOISE_MODE)),
            )
        ]

    def decode_response(
        self, opcode: int, payload: bytes, state: statemod.DeviceState
    ) -> Dict[str, object]:
        if opcode == CMD_GET_SYS_INFO and len(payload) > 1:
            return statemod.state_changes_for_function(
                payload[0], decode_attrs(payload[1:]), state)
        if opcode == CMD_PUBLIC_SETTINGS and payload:
            return statemod.settings_changes(payload)
        if opcode == CMD_GET_ADV_INFO and payload:
            return statemod.parse_adv_info(payload)
        return {}

    def decode_push(
        self, frame: Frame, state: statemod.DeviceState
    ) -> Dict[str, object]:
        if frame.opcode == CMD_NOTIFY_ADV_INFO:
            return statemod.parse_adv_push(frame.payload)
        if frame.opcode == CMD_UPDATE_SYS_INFO and len(frame.payload) > 1:
            return statemod.state_changes_for_function(
                frame.payload[0], decode_attrs(frame.payload[1:]), state)
        if frame.opcode == CMD_PUBLIC_SETTINGS and frame.payload:
            return statemod.settings_changes(frame.payload)
        return {}

    def build_set_anc(
        self, mode: int, level: Optional[int], state: statemod.DeviceState
    ) -> List[RcspRequest]:
        vm = statemod.build_voice_mode(state, mode=mode, level=level)
        return [
            RcspRequest(
                CMD_SET_SYS_INFO,
                set_sysinfo_payload(
                    FUNC_PUBLIC, [Attr(ATTR_CURRENT_NOISE_MODE, vm.encode())]
                ),
            )
        ]

    def build_set_eq_preset(
        self, preset: int, state: statemod.DeviceState
    ) -> List[RcspRequest]:
        gains = eqmod.preset_gains(int(preset))
        value = EqValue(mode=int(preset), dynamic=False, gains=gains)
        return [
            RcspRequest(
                CMD_SET_SYS_INFO,
                set_sysinfo_payload(FUNC_PUBLIC, [Attr(ATTR_EQ, value.encode())]),
            )
        ]

    def build_set_eq_gains(
        self, gains: Sequence[int], state: statemod.DeviceState
    ) -> List[RcspRequest]:
        clamped = eqmod.clamp_gains([int(g) for g in gains])
        value = EqValue(mode=9, dynamic=False, gains=clamped)
        return [
            RcspRequest(
                CMD_SET_SYS_INFO,
                set_sysinfo_payload(FUNC_PUBLIC, [Attr(ATTR_EQ, value.encode())]),
            )
        ]

    def build_set_volume(
        self, volume: int, state: statemod.DeviceState
    ) -> List[RcspRequest]:
        return [
            RcspRequest(
                CMD_SET_SYS_INFO,
                set_sysinfo_payload(
                    FUNC_PUBLIC, [Attr(ATTR_VOLUME, bytes([int(volume) & 0xFF]))]
                ),
            )
        ]


_DIALECTS: List[Type[RcspDialect]] = []


def register_dialect(cls: Type[RcspDialect]) -> Type[RcspDialect]:
    """Register a chipset/device dialect ahead of DefaultRcspDialect."""
    if cls is not DefaultRcspDialect and cls not in _DIALECTS:
        _DIALECTS.insert(0, cls)
    return cls


def registered_dialects() -> Tuple[Type[RcspDialect], ...]:
    """Return registered dialects in matching priority order."""
    return tuple(_DIALECTS) + (DefaultRcspDialect,)


def select_dialect(
    target_info: Optional[Mapping[int, bytes]] = None,
    modalias: str = "",
    chip_flag: Optional[int] = None,
) -> RcspDialect:
    """Instantiate the highest-priority dialect matching target_info/modalias.

    ``chip_flag`` (see ``reference.chip_flag_from_project_code``) additionally
    filters dialects that declare ``capabilities.chip_flags``.  Dialects that
    declare no flags stay eligible, so existing behaviour is unchanged.
    """
    info = target_info or {}
    for cls in registered_dialects():
        caps = getattr(cls, "capabilities", None)
        declared = getattr(caps, "chip_flags", ()) if caps is not None else ()
        if declared and chip_flag is not None and chip_flag not in declared:
            continue
        if cls.matches(info, modalias=modalias):
            return cls()
    return DefaultRcspDialect()
