"""JieLi OTA (opcodes 0xE1–0xE8) — device-driven firmware update.

Everything here is derived from the official ``jl_bt_ota_V1.11.0`` SDK
(``com.jieli.jl_bt_ota``): command parameters, response parsers, the error
mapping in ``RcspOTA.convertCmdE2Error`` / ``convertCmdE6Error`` and the
orchestration in ``BluetoothOTAManager``.

Wire model (important — it is **device driven**)
------------------------------------------------

======================  ========  =====================================================
opcode                  dir       payload / meaning
======================  ========  =====================================================
``0xE1`` GetFileOffset  host→dev  request: empty — response: ``u32 offset`` + ``u16 len``
                                  (where the *file flag* lives inside the update file)
``0xE2`` InquireUpdate  host→dev  request: the flag bytes read from that offset —
                                  response: ``u8`` 0 = updatable, 1..7 = reason
``0xE3`` EnterUpdate    host→dev  request: empty — response: ``u8``
``0xE4`` ExitUpdate     host→dev  request: empty — response: ``u8``
``0xE5`` SendBlock      **dev→host** request: ``u32 offset`` + ``u16 len`` —
                                  the host replies with the firmware bytes
                                  (``offset == 0 and len == 0`` = "read complete")
``0xE6`` UpdateStatus   host→dev  request: empty — response: ``u8`` 0 = success
``0xE7`` Reboot         host→dev  request: ``u8`` 0 = reboot, 1 = power off
``0xE8`` ContentSize    **dev→host** ``u32 total`` [, ``u32 progress``]
======================  ========  =====================================================

So the earbuds pull the firmware block by block; the host never pushes.  That is
why a naive "host sends blocks" implementation stalls — see ``BluetoothOTAManager``
``upgradeStep04``.

The state machine below is transport-agnostic: ``next_request()`` says what the
host should send next, ``on_response()`` feeds answers back, and
``on_device_request()`` produces the reply for device-initiated ``0xE5``/``0xE8``.
"""

from __future__ import annotations

import dataclasses
import os
import struct
from enum import Enum
from typing import Callable, Optional

from . import reference as reference
from .protocol import (
    CMD_OTA_CONTENT_SIZE,
    CMD_OTA_ENTER_UPDATE_MODE,
    CMD_OTA_EXIT_UPDATE_MODE,
    CMD_OTA_FW_BLOCK,
    CMD_OTA_FW_STATUS,
    CMD_OTA_GET_FILE_OFFSET,
    CMD_OTA_INQUIRE,
    CMD_REBOOT_DEVICE,
    Frame,
)

# 0xE5 request header, 0xE8 payload sizes and the reboot modes come straight from
# the vendor parameters (FirmwareUpdateBlockParam / NotifyUpdateContentSizeParam).
BLOCK_REQUEST_LEN = 6
REBOOT_MODE_REBOOT = 0
REBOOT_MODE_POWER_OFF = 1

#: Firmware writing is **disabled by default** in this library. See
#: PROTOCOL.md §25: there is no vendor image for the HOCO EQ34 Plus ANC, the
#: vendor's reboot-into-update-mode reconnect path is not implemented, the block
#: CRC16 is native code we have not reproduced, and no recovery flow exists.
#: Only enable this for a device you are prepared to lose.
FLASHING_SUPPORTED = False

#: exact phrase a caller must pass to acknowledge the risk
FLASH_CONSENT_TOKEN = "I accept that this may brick the device"


class FirmwareWriteRefused(RuntimeError):
    """Raised when a firmware write is attempted without explicit authorisation."""


def assert_flash_allowed(*, allow_write: bool, consent: str = "",
                         image_source: str = "") -> None:
    """Gate every firmware-write path.

    Requires all of: ``allow_write=True``, the :data:`FLASH_CONSENT_TOKEN`
    phrase, and a non-empty provenance string for the image.  This is a policy
    gate, not a safety guarantee — a wrong image still bricks the device.
    """
    if not allow_write:
        raise FirmwareWriteRefused(
            "firmware writing is disabled (allow_write=False). "
            "The OpenRCSP SDK has no verified flashing support - see PROTOCOL.md §25.")
    if consent != FLASH_CONSENT_TOKEN:
        raise FirmwareWriteRefused(
            f"explicit consent required: pass consent={FLASH_CONSENT_TOKEN!r}")
    if not image_source.strip():
        raise FirmwareWriteRefused(
            "image provenance is required (where did this firmware file come from, "
            "and for which model/version?)")


#: E2 ("can I update?") response codes → vendor sub-error names
OTA_INQUIRE_ERRORS = {
    1: "SUB_ERR_DEVICE_LOW_VOLTAGE",
    2: "SUB_ERR_CHECK_UPGRADE_FILE",
    3: "SUB_ERR_UPGRADE_FILE_VERSION_SAME",
    4: "SUB_ERR_TWS_NOT_CONNECT",
    5: "SUB_ERR_HEADSET_NOT_IN_CHARGING_BIN",
    6: "SUB_ERR_OTA_IN_PROGRESS",
    7: "SUB_ERR_DEVICE_IN_DOUBLE_CONNECTION",
}

#: E6 ("did it work?") response codes → vendor sub-error names
OTA_STATUS_ERRORS = {
    1: "SUB_ERR_CHECK_RECEIVED_DATA_FAILED",
    2: "SUB_ERR_OTA_FAILED",
    3: "SUB_ERR_UPGRADE_KEY_NOT_MATCH",
    4: "SUB_ERR_CHECK_UPGRADE_FILE",
    5: "SUB_ERR_UPGRADE_TYPE_NOT_MATCH",
    6: "SUB_ERR_UPGRADE_DATA_LEN",
    7: "SUB_ERR_UPGRADE_FLASH_READ",
    8: "SUB_ERR_UPGRADE_CMD_TIMEOUT",
    9: "SUB_ERR_UPGRADE_SAME_FILE",
}


def error_code(name: str) -> Optional[int]:
    """Vendor numeric code for an OTA sub-error name."""
    for code, known in reference.OTA_ERRORS.items():
        if known == name:
            return code
    return None


def describe_ota_error(name: Optional[str], fallback: str = "unknown") -> str:
    code = error_code(name) if name else None
    if name is None:
        return fallback
    return f"{name} ({code})" if code is not None else name


# --------------------------------------------------------------------------- #
# File / flag
# --------------------------------------------------------------------------- #

@dataclasses.dataclass(frozen=True)
class FileOffset:
    """Where the update-file *flag* (a small header) lives."""

    offset: int
    length: int

    def __post_init__(self) -> None:
        if self.offset < 0 or self.length < 0:
            raise ValueError("FileOffset values must be non-negative")


class UpdateFile:
    """The firmware image, either in memory or backed by a path.

    The vendor SDK reads arbitrary ``(offset, length)`` windows (``OtaDataCache``);
    this mirrors that, with explicit bounds checks (``SUB_ERR_OFFSET_OVER``).
    """

    def __init__(self, data: Optional[bytes] = None, path: Optional[str] = None) -> None:
        if (data is None) == (path is None):
            raise ValueError("give exactly one of data= or path=")
        self._data = data
        self._path = path
        if path is not None:
            if not os.path.isfile(path):
                raise FileNotFoundError(path)
            self._size = os.path.getsize(path)
        else:
            self._size = len(data or b"")

    @property
    def size(self) -> int:
        return self._size

    def read(self, offset: int, length: int) -> bytes:
        if offset < 0 or length < 0:
            raise ValueError("offset and length must be non-negative")
        if offset + length > self._size:
            raise ValueError(
                f"read beyond end of update file (offset={offset}, len={length}, "
                f"size={self._size})")
        if self._data is not None:
            return self._data[offset:offset + length]
        with open(self._path, "rb") as fh:  # type: ignore[arg-type]
            fh.seek(offset)
            chunk = fh.read(length)
        if len(chunk) != length:
            raise ValueError("short read from update file")
        return chunk


# --------------------------------------------------------------------------- #
# Command payloads
# --------------------------------------------------------------------------- #

def encode_empty() -> bytes:
    """Payload for 0xE1/0xE3/0xE4/0xE6 (vendor parameters carry no data)."""
    return b""


def parse_file_offset(payload: bytes) -> FileOffset:
    """Parse the 0xE1 response (`u32 offset` + `u16 len`; needs >= 6 bytes)."""
    if len(payload) < BLOCK_REQUEST_LEN:
        return FileOffset(0, 0)
    offset, length = struct.unpack_from(">IH", payload, 0)
    return FileOffset(offset, length)


def encode_inquire(flag: bytes) -> bytes:
    """0xE2 request payload: the raw file-flag bytes."""
    return bytes(flag)


def parse_can_update(payload: bytes) -> int:
    """0xE2/0xE3 response: ``-1`` when empty, else the response byte."""
    return payload[0] if payload else -1


def encode_reboot(mode: int = REBOOT_MODE_REBOOT) -> bytes:
    return bytes([mode & 0xFF])


def parse_block_request(payload: bytes) -> Optional["BlockRequest"]:
    """Parse a device→host 0xE5 request (``u32 offset`` + ``u16 len``)."""
    if len(payload) < BLOCK_REQUEST_LEN:
        return None
    offset, length = struct.unpack_from(">IH", payload, 0)
    return BlockRequest(offset=offset, length=length)


def build_block_response(data: bytes) -> bytes:
    """Host reply payload for 0xE5: the firmware bytes (vendor: raw ``blockData``)."""
    return bytes(data)


def parse_content_size(payload: bytes) -> "ContentSize":
    """Parse a device→host 0xE8 notification (``u32 total`` [, ``u32 progress``])."""
    size = 0
    progress = 0
    if len(payload) >= 4:
        size = struct.unpack_from(">I", payload, 0)[0]
    if len(payload) >= 8:
        progress = struct.unpack_from(">I", payload, 4)[0]
    return ContentSize(size=size, progress=progress)


@dataclasses.dataclass(frozen=True)
class BlockRequest:
    offset: int
    length: int

    @property
    def is_complete(self) -> bool:
        """The device ends the pull with a zero-length request at offset 0."""
        return self.offset == 0 and self.length == 0


@dataclasses.dataclass(frozen=True)
class ContentSize:
    size: int
    progress: int = 0


# --------------------------------------------------------------------------- #
# Device request/response descriptions (transport-agnostic)
# --------------------------------------------------------------------------- #

@dataclasses.dataclass(frozen=True)
class OtaRequest:
    """One host→device command the state machine wants sent."""

    opcode: int
    payload: bytes = b""
    name: str = ""

    def frame(self, sn: int) -> Frame:
        return Frame(opcode=self.opcode, is_command=True, has_response=True,
                     sn=sn & 0xFF, payload=self.payload)


class OtaPhase(Enum):
    START = "start"
    READ_FLAG = "read-flag"
    INQUIRE = "inquire"
    ENTER = "enter-update-mode"
    TRANSFER = "transfer"
    QUERY = "query-status"
    REBOOT = "reboot"
    DONE = "done"
    FAILED = "failed"


@dataclasses.dataclass
class OtaProgress:
    phase: OtaPhase = OtaPhase.START
    total: int = 0
    sent: int = 0
    blocks: int = 0
    last_error: Optional[str] = None
    flag: Optional[FileOffset] = None

    @property
    def percent(self) -> int:
        if not self.total:
            return 0
        return min(100, int(self.sent * 100 / self.total))


class OtaStateMachine:
    """Drives a firmware update; the caller only moves frames.

    Typical synchronous use::

        sm = OtaStateMachine(firmware)
        while (req := sm.next_request()) is not None:
            frame = transport.request(req.opcode, req.payload)      # host → device
            sm.on_response(frame)
            for dev in transport.pending_device_frames():           # device → host
                reply = sm.on_device_request(dev)
                if reply is not None:
                    transport.send_frame(reply)

        sm.progress.phase is OtaPhase.DONE
    """

    def __init__(self, firmware: UpdateFile, *, reboot: bool = True,
                 allow_write: bool = False) -> None:
        self.firmware = firmware
        self.reboot = reboot
        #: writes stay blocked unless the caller explicitly opts in (PROTOCOL.md §25)
        self.allow_write = allow_write
        self.progress = OtaProgress(total=firmware.size)
        self._pending: Optional[OtaRequest] = None

    # -- host side ---------------------------------------------------------

    def next_request(self) -> Optional[OtaRequest]:
        """Next command to send, or ``None`` while waiting for the device."""
        if self._pending is not None:
            return self._pending

        phase = self.progress.phase
        if phase is OtaPhase.START:
            self.progress.phase = OtaPhase.READ_FLAG
            return OtaRequest(CMD_OTA_GET_FILE_OFFSET, b"", "GetFileOffset")
        if phase is OtaPhase.INQUIRE:
            flag = self.firmware.read(self.progress.flag.offset,  # type: ignore[union-attr]
                                      self.progress.flag.length)  # type: ignore[union-attr]
            return OtaRequest(CMD_OTA_INQUIRE, encode_inquire(flag), "InquireUpdate")
        if phase is OtaPhase.ENTER:
            if not self.allow_write:
                self._fail(
                    "firmware writing is disabled (allow_write=False): refused at "
                    "EnterUpdateMode, nothing was written - see PROTOCOL.md §25")
                return None
            return OtaRequest(CMD_OTA_ENTER_UPDATE_MODE, b"", "EnterUpdateMode")
        if phase is OtaPhase.QUERY:
            return OtaRequest(CMD_OTA_FW_STATUS, b"", "QueryUpdateStatus")
        if phase is OtaPhase.REBOOT:
            return OtaRequest(CMD_REBOOT_DEVICE, encode_reboot(), "RebootDevice")
        return None

    def on_response(self, frame: Frame) -> None:
        """Feed a device *response* frame back into the machine."""
        if frame.status:
            self._fail(f"command 0x{frame.opcode:02X} failed: "
                       f"{reference.describe_status(frame.status)}")
            return

        phase = self.progress.phase
        if frame.opcode == CMD_OTA_GET_FILE_OFFSET and phase is OtaPhase.READ_FLAG:
            self.progress.flag = parse_file_offset(frame.payload)
            self.progress.phase = OtaPhase.INQUIRE
            return
        if frame.opcode == CMD_OTA_INQUIRE and phase is OtaPhase.INQUIRE:
            code = parse_can_update(frame.payload)
            if code == 0:
                self.progress.phase = OtaPhase.ENTER
            else:
                self._fail_error(code, OTA_INQUIRE_ERRORS)
            return
        if frame.opcode == CMD_OTA_ENTER_UPDATE_MODE and phase is OtaPhase.ENTER:
            code = parse_can_update(frame.payload)
            if code in (0, -1, 1):        # vendor treats 0/absent as "entered"
                self.progress.phase = OtaPhase.TRANSFER
            else:
                self._fail_error(code, OTA_INQUIRE_ERRORS)
            return
        if frame.opcode == CMD_OTA_FW_STATUS and phase is OtaPhase.QUERY:
            code = parse_can_update(frame.payload)
            if code == 0:
                self.progress.phase = OtaPhase.REBOOT if self.reboot else OtaPhase.DONE
            else:
                self._fail_error(code, OTA_STATUS_ERRORS)
            return
        if frame.opcode == CMD_REBOOT_DEVICE and phase is OtaPhase.REBOOT:
            self.progress.phase = OtaPhase.DONE
            return
        # 0xE5/0xE8 acknowledgements are not required by the vendor flow
        if frame.opcode in (CMD_OTA_FW_BLOCK, CMD_OTA_CONTENT_SIZE):
            return

    # -- device side -------------------------------------------------------

    def on_device_request(self, frame: Frame) -> Optional[Frame]:
        """Handle a device-initiated request; returns the response to send."""
        if frame.opcode == CMD_OTA_CONTENT_SIZE:
            info = parse_content_size(frame.payload)
            if info.size:
                self.progress.total = info.size
            self.progress.sent = max(self.progress.sent, info.progress)
            return Frame(opcode=frame.opcode, is_command=False, has_response=False,
                         status=0, sn=frame.sn, payload=b"")

        if frame.opcode == CMD_OTA_FW_BLOCK:
            request = parse_block_request(frame.payload)
            if request is None:
                self._fail("malformed 0xE5 block request")
                return Frame(opcode=frame.opcode, is_command=False, has_response=False,
                             status=1, sn=frame.sn, payload=b"")
            if request.is_complete:
                self.progress.phase = OtaPhase.QUERY
                return Frame(opcode=frame.opcode, is_command=False, has_response=False,
                             status=0, sn=frame.sn, payload=b"")
            try:
                data = self.firmware.read(request.offset, request.length)
            except ValueError as exc:
                self._fail(str(exc))
                return Frame(opcode=frame.opcode, is_command=False, has_response=False,
                             status=1, sn=frame.sn, payload=b"")
            self.progress.sent = max(self.progress.sent, request.offset + request.length)
            self.progress.blocks += 1
            return Frame(opcode=frame.opcode, is_command=False, has_response=False,
                         status=0, sn=frame.sn, payload=build_block_response(data))
        return None

    # -- helpers -----------------------------------------------------------

    def _fail(self, reason: str) -> None:
        self.progress.phase = OtaPhase.FAILED
        self.progress.last_error = reason

    def _fail_error(self, code: int, table: dict) -> None:
        name = table.get(code)
        if name is None:
            unknown = ("SUB_ERR_UPGRADE_UNKNOWN" if table is OTA_STATUS_ERRORS
                       else "SUB_ERR_OTA_FAILED")
            self._fail(f"{describe_ota_error(unknown)} (device code {code})")
            return
        self._fail(describe_ota_error(name))

    @property
    def failed(self) -> bool:
        return self.progress.phase is OtaPhase.FAILED

    @property
    def done(self) -> bool:
        return self.progress.phase is OtaPhase.DONE
