"""Async BLE client for RCSP earbuds.

Live use needs `bleak`  (pip install bleak).  The protocol layer under it is
dependency-free, so it can be ported to another transport (SPP/RFCOMM, or a
BlueZ D-Bus implementation) by reusing `FrameDecoder` / `encode_command`.

Usage
-----
    async with RcspClient("AA:BB:CC:DD:EE:FF") as c:
        print(await c.battery())
        eq = await c.read_eq()
        await c.write_eq(preset=3)
"""

from __future__ import annotations

import asyncio
import logging
from typing import Dict, List, Optional, Sequence

from . import eq as eqmod
from .reference import describe_status
from .protocol import (
    ATTR_BATTERY,
    ATTR_CURRENT_NOISE_MODE,
    ATTR_EQ,
    ATTR_EQ_PRESET,
    ATTR_VOLUME,
    CMD_FUNCTION,
    CMD_GET_SYS_INFO,
    CMD_GET_TARGET_INFO,
    CMD_REBOOT_DEVICE,
    CMD_SET_SYS_INFO,
    CMD_SETTINGS_MTU,
    DEFAULT_PROTOCOL_MTU,
    FUNC_MUSIC,
    FUNC_PUBLIC,
    Frame,
    FrameDecoder,
    UUID_CCCD,
    UUID_NOTIFY,
    UUID_SERVICE,
    UUID_WRITE,
    Attr,
    EqPreset,
    EqValue,
    VoiceMode,
    decode_attrs,
    function_payload,
    get_sysinfo_payload,
    mask_for,
    parse_ltv,
    set_sysinfo_payload,
)

log = logging.getLogger("openrcsp_sdk")

MUSIC_PLAY_PAUSE = 1
MUSIC_PREV = 2
MUSIC_NEXT = 3
MUSIC_NEXT_PLAYMODE = 4
MUSIC_NEXT_EQ_MODE = 5


class RcspError(RuntimeError):
    pass


class RcspClient:
    """One connected device.  Use as an async context manager."""

    def __init__(
        self,
        address: Optional[str] = None,
        *,
        timeout: float = 3.0,
        connect_timeout: float = 20.0,
        mtu: int = DEFAULT_PROTOCOL_MTU,
    ) -> None:
        self.address = address
        self.timeout = timeout
        self.connect_timeout = connect_timeout
        self.protocol_mtu = mtu
        self.decoder = FrameDecoder(max_mtu=mtu)
        self._client = None
        self._pending: Dict[int, asyncio.Future] = {}
        self._sn = 0
        self._notify_events: "asyncio.Queue[Frame]" = asyncio.Queue()
        self.target_info: Dict[int, bytes] = {}
        self.max_volume: Optional[int] = None
        self.function_mask: Optional[int] = None
        self.device_name: Optional[str] = None
        self.firmware: Optional[str] = None
        self.protocol_version: Optional[str] = None

    # ------------------------------------------------------------------ #
    # connection
    # ------------------------------------------------------------------ #

    async def __aenter__(self) -> "RcspClient":
        await self.connect()
        return self

    async def __aexit__(self, *exc) -> None:
        await self.disconnect()

    async def connect(self, scan_timeout: float = 10.0) -> None:
        try:
            from bleak import BleakClient, BleakScanner
        except ImportError as exc:  # pragma: no cover - depends on env
            raise RcspError(
                "live BLE needs `pip install bleak` (protocol/CLI offline work fine)"
            ) from exc

        if not self.address:
            raise RcspError("no device address given")
        dev = await BleakScanner.find_device_by_address(self.address, timeout=scan_timeout)
        if dev is None:
            raise RcspError(f"{self.address} not found in {scan_timeout}s scan")

        self._client = BleakClient(dev, timeout=self.connect_timeout)
        await self._client.connect()
        await self._client.start_notify(UUID_NOTIFY, self._on_notify)
        log.info("connected to %s", self.address)

    async def disconnect(self) -> None:
        if self._client is not None:
            try:
                await self._client.stop_notify(UUID_NOTIFY)
            except Exception:  # pragma: no cover - best effort
                pass
            try:
                await self._client.disconnect()
            except Exception:  # pragma: no cover
                pass
            self._client = None

    # ------------------------------------------------------------------ #
    # frame plumbing
    # ------------------------------------------------------------------ #

    def _next_sn(self) -> int:
        self._sn = (self._sn + 1) & 0xFF
        return self._sn

    def _on_notify(self, _handle: int, data: bytearray) -> None:
        for frame in self.decoder.feed(bytes(data)):
            log.debug("rx %s", frame)
            if frame.is_command:
                self._notify_events.put_nowait(frame)
                continue
            fut = self._pending.pop(frame.sn, None)
            if fut is not None and not fut.done():
                fut.set_result(frame)

    async def _write(self, raw: bytes) -> None:
        if self._client is None:
            raise RcspError("not connected")
        await self._client.write_gatt_char(UUID_WRITE, raw, response=False)

    async def request(
        self,
        opcode: int,
        payload: bytes = b"",
        *,
        has_response: bool = True,
    ) -> "Optional[Frame]":
        """Send one command and wait for the response with the matching sn.

        With ``has_response=False`` the frame is written and ``None`` is returned.
        """
        sn = self._next_sn()
        raw = encode_request(opcode, payload, sn, has_response=has_response)
        if not has_response:
            log.debug("tx sn=%d op=0x%02X (no reply)", sn, opcode)
            await self._write(raw)
            return None
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[sn] = fut
        try:
            log.debug("tx sn=%d op=0x%02X payload=%s", sn, opcode, payload.hex())
            await self._write(raw)
            frame = await asyncio.wait_for(fut, timeout=self.timeout)
        finally:
            self._pending.pop(sn, None)
        if frame.status not in (0, None):
            raise RcspError(
                f"opcode 0x{opcode:02X} failed, {describe_status(frame.status)}"
            )
        return frame

    # ------------------------------------------------------------------ #
    # handshake / info
    # ------------------------------------------------------------------ #

    async def get_target_info(self) -> Dict[int, bytes]:
        """0x03 GetTargetInfo with mask -1 and platform 0; parses the LTV reply."""
        frame = await self.request(CMD_GET_TARGET_INFO, b"\xFF\xFF\xFF\xFF\x00")
        self.target_info = {a.type: a.data for a in parse_ltv(frame.payload)}
        self._apply_target_info()
        return self.target_info

    def _apply_target_info(self) -> None:
        from .protocol import (
            LTV_FIRMWARE_INFO,
            LTV_FUNCTION_INFO,
            LTV_NAME,
            LTV_PROTOCOL_MTU,
            LTV_PROTOCOL_VERSION,
            LTV_SYSTEM_INFO,
        )

        info = self.target_info
        if LTV_PROTOCOL_VERSION in info and info[LTV_PROTOCOL_VERSION]:
            b = info[LTV_PROTOCOL_VERSION][0]
            self.protocol_version = f"{(b >> 4) & 0x0F}.{b & 0x0F}"
        if LTV_FUNCTION_INFO in info and len(info[LTV_FUNCTION_INFO]) >= 4:
            self.function_mask = int.from_bytes(info[LTV_FUNCTION_INFO][:4], "big")
        if LTV_PROTOCOL_MTU in info:
            mtu_data = info[LTV_PROTOCOL_MTU]
            if len(mtu_data) >= 2:
                self.protocol_mtu = int.from_bytes(mtu_data[:2], "big") or self.protocol_mtu
        if LTV_NAME in info:
            self.device_name = info[LTV_NAME].decode("utf-8", "replace").strip("\x00")
        if LTV_FIRMWARE_INFO in info:
            self.firmware = info[LTV_FIRMWARE_INFO].hex()
        if LTV_SYSTEM_INFO in info:
            # SystemInfo layout is not fully reversed; keep the raw bytes.
            log.debug("system info: %s", info[LTV_SYSTEM_INFO].hex())

    async def set_mtu(self, mtu: Optional[int] = None) -> None:
        value = mtu or self.protocol_mtu or DEFAULT_PROTOCOL_MTU
        await self.request(CMD_SETTINGS_MTU, value.to_bytes(2, "big"))

    # ------------------------------------------------------------------ #
    # settings channel
    # ------------------------------------------------------------------ #

    async def read_settings(self, *attr_ids: int, function: int = FUNC_PUBLIC) -> List[Attr]:
        mask = mask_for(*attr_ids)
        frame = await self.request(
            CMD_GET_SYS_INFO, get_sysinfo_payload(function, mask)
        )
        payload = frame.payload
        if not payload:
            return []
        return decode_attrs(payload[1:])  # first byte = function

    async def write_settings(self, attrs: Sequence[Attr], function: int = FUNC_PUBLIC) -> None:
        await self.request(CMD_SET_SYS_INFO, set_sysinfo_payload(function, attrs))

    # ------------------------------------------------------------------ #
    # concrete features
    # ------------------------------------------------------------------ #

    async def battery(self) -> Optional[int]:
        for attr in await self.read_settings(ATTR_BATTERY):
            if attr.type == ATTR_BATTERY and attr.data:
                return attr.data[0] & 0x7F
        return None

    async def volume(self) -> Optional[int]:
        for attr in await self.read_settings(ATTR_VOLUME):
            if attr.type == ATTR_VOLUME and attr.data:
                return int(attr.data[0])
        return None

    async def set_volume(self, value: int) -> None:
        await self.write_settings([Attr(ATTR_VOLUME, bytes([value & 0xFF]))])

    async def anc_mode(self) -> Optional[int]:
        for attr in await self.read_settings(ATTR_CURRENT_NOISE_MODE):
            if attr.type == ATTR_CURRENT_NOISE_MODE and len(attr.data) == 9:
                return VoiceMode.decode(attr.data).mode
        return None

    async def set_anc_mode(self, mode: int) -> None:
        current = VoiceMode(mode=mode)
        for attr in await self.read_settings(ATTR_CURRENT_NOISE_MODE):
            if attr.type == ATTR_CURRENT_NOISE_MODE and len(attr.data) == 9:
                current = VoiceMode.decode(attr.data)
                current.mode = mode
                break
        await self.write_settings([Attr(ATTR_CURRENT_NOISE_MODE, current.encode())])

    async def read_eq(self) -> EqValue:
        for attr in await self.read_settings(ATTR_EQ):
            if attr.type == ATTR_EQ:
                return EqValue.decode(attr.data)
        raise RcspError("device did not report an EQ value attribute")

    async def read_eq_presets(self) -> Optional[EqPreset]:
        for attr in await self.read_settings(ATTR_EQ_PRESET):
            if attr.type == ATTR_EQ_PRESET:
                return EqPreset.decode(attr.data)
        return None

    async def write_eq(
        self,
        gains: Optional[Sequence[int]] = None,
        *,
        preset: Optional[int] = None,
        dynamic: bool = False,
    ) -> None:
        """Write the EQ.  `preset` picks a bundled preset (mode 0..9)."""
        if gains is None:
            if preset is None:
                raise ValueError("need gains= or preset=")
            gains = eqmod.preset_gains(preset)
        mode = preset if preset is not None else 0
        value = EqValue(mode=mode, dynamic=dynamic, gains=eqmod.clamp_gains(gains))
        await self.write_settings([Attr(ATTR_EQ, value.encode())])

    async def next_eq_preset(self) -> None:
        await self.function(FUNC_MUSIC, MUSIC_NEXT_EQ_MODE)

    # ------------------------------------------------ transport controls

    async def function(self, function: int, cmd: int, extend: bytes = b"") -> None:
        await self.request(CMD_FUNCTION, function_payload(function, cmd, extend))

    async def play_pause(self) -> None:
        await self.function(FUNC_MUSIC, MUSIC_PLAY_PAUSE)

    async def next_track(self) -> None:
        await self.function(FUNC_MUSIC, MUSIC_NEXT)

    async def prev_track(self) -> None:
        await self.function(FUNC_MUSIC, MUSIC_PREV)

    async def reboot(self) -> None:
        await self.request(CMD_REBOOT_DEVICE, b"\x00", has_response=False)

    async def shutdown(self) -> None:
        await self.request(CMD_REBOOT_DEVICE, b"\x01", has_response=False)


def encode_request(opcode: int, payload: bytes, sn: int, has_response: bool = True) -> bytes:
    from .protocol import encode_command

    return encode_command(opcode, payload, sn=sn, has_response=has_response)
