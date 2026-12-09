"""RCSP wire protocol (JieLi) — frame codec, settings channel, EQ payloads.

All layouts here were verified against the decompiled Android app:
  * writer   : defpackage/arb.java  packSendBasePacket
  * parser   : com/jieli/bluetooth/tool/handler/RcspPacketParse.java
  * builders : com/jieli/bluetooth/utils/CommandBuilder.java
  * params   : com/jieli/bluetooth/bean/parameter/{Get,Set}SysInfoParam.java,
               com/jieli/bluetooth/bean/base/AttrBean.java
  * eq parse : defpackage/io0.java (parseEqPresetInfo / parsePublicData)

Frame:
    FE DC BA | FLAGS | OPCODE | LEN_HI LEN_LO | BODY (LEN) | EF

    FLAGS  bit7 = type (1 request, 0 response), bit6 = has_response
    BODY   request : sn, [xm], payload
           response: status, sn, [xm], payload
"""

from __future__ import annotations

import dataclasses
import struct
from typing import Iterable, List, Optional, Sequence, Tuple

# --------------------------------------------------------------------------- #
# Transport constants
# --------------------------------------------------------------------------- #

UUID_SERVICE = "0000ae00-0000-1000-8000-00805f9b34fb"
UUID_WRITE = "0000ae01-0000-1000-8000-00805f9b34fb"
UUID_NOTIFY = "0000ae02-0000-1000-8000-00805f9b34fb"
UUID_CCCD = "00002902-0000-1000-8000-00805f9b34fb"
UUID_SPP_JIELI = "0000ae00-0000-1000-8000-00805f9b34fc"

JL_VID = 1494  # 0x05D6
DEFAULT_PROTOCOL_MTU = 530
COMMAND_TIMEOUT_MS = 2000

MAGIC = b"\xFE\xDC\xBA"
END_FLAG = 0xEF
FLAG_TYPE_COMMAND = 0x80
FLAG_HAS_RESPONSE = 0x40

# --------------------------------------------------------------------------- #
# Opcodes (com.jieli.bluetooth.bean.command.*)
# --------------------------------------------------------------------------- #

CMD_DATA = 0x01                 # XM custom, carries xmOpCode byte
CMD_GET_TARGET_FEATURE_MAP = 0x02
CMD_GET_TARGET_INFO = 0x03      # handshake
CMD_DISCONNECT_CLASSIC = 0x06
CMD_GET_SYS_INFO = 0x07         # read settings
CMD_SET_SYS_INFO = 0x08         # write settings
CMD_UPDATE_SYS_INFO = 0x09
CMD_PHONE_CALL_REQUEST = 0x0A
CMD_NOTIFY_COMMUNICATION_WAY = 0x0B
CMD_START_FILE_BROWSE = 0x0C
CMD_STOP_FILE_BROWSE = 0x0D
CMD_FUNCTION = 0x0E             # remote key / media / next-eq-mode
CMD_START_LRC_GET = 0x0F
CMD_STOP_LRC_GET = 0x10
CMD_START_CLASS_BT_SCAN = 0x12
CMD_UPDATE_PERIPHERALS_RESULT = 0x13
CMD_STOP_PERIPHERALS_SCAN = 0x14
CMD_START_FILE_TRANSFER = 0x16
CMD_STOP_FILE_TRANSFER = 0x17
CMD_NOTIFY_FILE_TRANSFER = 0x18
CMD_SEARCH_DEV = 0x19
CMD_EXTERNAL_FLASH_IO = 0x1A
CMD_START_LARGE_FILE_TRANSFER = 0x1B
CMD_STOP_LARGE_FILE_TRANSFER = 0x1C
CMD_LARGE_FILE_TRANSFER_OP = 0x1D
CMD_CANCEL_LARGE_FILE_TRANSFER = 0x1E
CMD_DEL_DEV_FILE = 0x1F
CMD_LARGE_FILE_GET_NAME = 0x20
CMD_NOTIFY_PREPARE_ENV = 0x21
CMD_DEVICE_FORMAT = 0x22
CMD_DELETE_FILE_BY_NAME = 0x23
CMD_READ_FILE_FROM_DEVICE = 0x24
CMD_ALARM_EXPAND = 0x25
CMD_BATCH = 0x26
CMD_DEVICE_EXTEND_PARAM = 0x27
CMD_SMALL_FILE_TRANSFER = 0x28
CMD_READ_ERROR_MSG = 0x29
CMD_DATA_TRANSFER = 0x30
CMD_PUBLIC_SETTINGS = 0x33      # SettingData (function/op/payload)
CMD_TRANSLATION_MODE = 0x34
CMD_HEALTH_PUSH = 0xA1
CMD_SET_ADV_INFO = 0xC0
CMD_GET_ADV_INFO = 0xC1
CMD_NOTIFY_ADV_INFO = 0xC2
CMD_SET_DEVICE_NOTIFY_ADV_INFO = 0xC3
CMD_REQUEST_ADV_OP = 0xC4
CMD_NOTIFY_APP_INFO = 0xD0
CMD_SETTINGS_MTU = 0xD1
CMD_CANCEL_SPEECH = 0xD2
CMD_GET_DEV_MD5 = 0xD4
CMD_GET_LOW_LATENCY_SETTINGS = 0xD5
CMD_GET_EXTERNAL_FLASH_MSG = 0xD6
CMD_GET_DEV_CONFIGURE = 0xD9
CMD_OTA_GET_FILE_OFFSET = 0xE1
CMD_OTA_INQUIRE = 0xE2
CMD_OTA_ENTER_UPDATE_MODE = 0xE3
CMD_OTA_EXIT_UPDATE_MODE = 0xE4
CMD_OTA_FW_BLOCK = 0xE5
CMD_OTA_FW_STATUS = 0xE6
CMD_REBOOT_DEVICE = 0xE7
CMD_OTA_CONTENT_SIZE = 0xE8
CMD_NOTIFY_PHONE_NUMBER_PLAY_MODE = 0xF1
CMD_CUSTOM = 0xFF                       # app/QCY tunnel (vendor: CMD_EXTRA_CUSTOM)
CMD_EXTRA_CUSTOM = 0xFF                 # vendor name for the same opcode
CMD_APP_CUSTOM = 0xF0                   # vendor CMD_CUSTOM (0xF0, distinct from 0xFF)

# Opcodes present in the official SDK (jl_bluetooth_rcsp 4.2.0) but historically
# missing here; names follow reference.OPCODES (vendor-canonical).
CMD_RECEIVE_SPEECH_START = 0x04
CMD_RECEIVE_SPEECH_STOP = 0x05
CMD_LRC_PUSH_START_TTS = 0x11
CMD_QUERY_CONNECTED_PHONE_BT_INFO = 0x31
CMD_AURACAST_ASSISTANT = 0x35
CMD_SET_DEVICE_STORAGE = 0xD8

# Vendor-canonical aliases for opcodes OpenRCSP already defined under shorter
# names (see reference.LOCAL_ALIASES).  Values are identical; the aliases exist
# so callers can use the vendor spelling without breaking older code.
CMD_DISCONNECT_CLASSIC_BLUETOOTH = 0x06
CMD_SYS_INFO_AUTO_UPDATE = 0x09
CMD_SWITCH_DEVICE_REQUEST = 0x0B
CMD_LRC_GET_START = 0x0F
CMD_LRC_GET_STOP = 0x10
CMD_START_PERIPHERALS_SCAN = 0x12
CMD_NOTIFY_FILE_TRANSFER_OP = 0x18
CMD_SEARCH_DEVICE = 0x19
CMD_EXTERNAL_FLASH_IO_CTRL = 0x1A
CMD_FILE_BROWSE_DELETE = 0x1F
CMD_LARGE_FILE_TRANSFER_GET_NAME = 0x20
CMD_FORMAT_DEVICE = 0x22
CMD_RTC_EXPAND = 0x25
CMD_DEV_PARAM_EXTEND = 0x27
CMD_PUSH_MESSAGE_TO_DEVICE = 0xA1
CMD_NOTIFY_DEVICE_APP_INFO = 0xD0
CMD_SETTINGS_COMMUNICATION_MTU = 0xD1
CMD_RECEIVE_SPEECH_CANCEL = 0xD2
CMD_GET_DEVICE_CONFIG_INFO = 0xD9
CMD_OTA_GET_DEVICE_UPDATE_FILE_INFO_OFFSET = 0xE1
CMD_OTA_INQUIRE_DEVICE_IF_CAN_UPDATE = 0xE2
CMD_OTA_SEND_FIRMWARE_UPDATE_BLOCK = 0xE5
CMD_OTA_GET_DEVICE_REFRESH_FIRMWARE_STATUS = 0xE6
CMD_OTA_NOTIFY_UPDATE_CONTENT_SIZE = 0xE8
CMD_PHONE_NUMBER_PLAY_MODE = 0xF1

OPCODE_NAMES = {
    value: name
    for name, value in list(globals().items())
    if name.startswith("CMD_") and isinstance(value, int)
}

# --------------------------------------------------------------------------- #
# Settings namespaces and attribute ids (AttrAndFunCode)
# --------------------------------------------------------------------------- #

FUNC_PUBLIC = 0xFF
FUNC_BT = 0x00
FUNC_MUSIC = 0x01
FUNC_RTC = 0x02
FUNC_AUX = 0x03
FUNC_FM = 0x04
FUNC_LIGHT = 0x05
FUNC_FMTX = 0x06
FUNC_EQ = 0x07
FUNC_SPDIF = 0x08
FUNC_PC_SLAVE = 0x09

# public-namespace attribute ids (SYS_INFO_ATTR_*)
ATTR_BATTERY = 0
ATTR_VOLUME = 1
ATTR_ERR = 3
ATTR_EQ = 4
ATTR_FILE_TYPE = 5
ATTR_CUR_MODE_TYPE = 6
ATTR_LIGHT = 7
ATTR_FM_TX = 8
ATTR_EMITTER_MODE = 9
ATTR_EMITTER_STATUS = 10
ATTR_HIGH_AND_BASS = 11
ATTR_EQ_PRESET = 12
ATTR_CURRENT_NOISE_MODE = 13
ATTR_ALL_NOISE_MODE = 14
ATTR_PHONE_STATUS = 15
ATTR_FIXED_LEN_DATA = 16
ATTR_SOUNDCARD_EQ_FREQ = 17
ATTR_SOUNDCARD_EQ_GAIN = 18
ATTR_SOUNDCARD = 19
ATTR_HEARING_ASSIST = 20
ATTR_ADAPTIVE_ANC = 21
ATTR_SMART_NO_PICK = 22
ATTR_SCENE_DENOISE = 23
ATTR_WIND_NOISE = 24
ATTR_VOCAL_BOOSTER = 25
ATTR_AI = 26
ATTR_DOUBLE_CONNECT = 27

ATTR_NAMES = {
    value: name
    for name, value in list(globals().items())
    if name.startswith("ATTR_") and isinstance(value, int)
}

VOICE_MODES = {0: "off", 1: "anc", 2: "transparency"}

SCENE_DENOISE_MODES = {0: "smart", 1: "mild", 2: "balance", 3: "depth"}

# TargetInfo LTV types (AttrAndFunCode.ATTR_TYPE_*)
LTV_PROTOCOL_VERSION = 0
LTV_SYSTEM_INFO = 1
LTV_EDR_ADDR = 2
LTV_PLATFORM = 3
LTV_FUNCTION_INFO = 4
LTV_FIRMWARE_INFO = 5
LTV_SDK_TYPE = 6
LTV_UBOOT_VERSION = 7
LTV_SUPPORT_DOUBLE_BACKUP = 8
LTV_MANDATORY_UPGRADE_FLAG = 9
LTV_VID_AND_PID = 10
LTV_AUTH_KEY = 11
LTV_PROJECT_CODE = 12
LTV_PROTOCOL_MTU = 13
LTV_ALLOW_CONNECT = 14
LTV_NAME = 16
LTV_BLE_INFO = 17
LTV_PERIPHERALS_SUPPORT = 18
LTV_DEV_SUPPORT_FUNC = 19
LTV_RECODE_FILE_TRANSFER = 20
LTV_FILE_TRANSFER = 21
LTV_CUSTOM_VER = 31


# --------------------------------------------------------------------------- #
# Frame codec
# --------------------------------------------------------------------------- #

@dataclasses.dataclass
class Frame:
    opcode: int
    is_command: bool            # True = request/notify from host, False = response
    has_response: bool
    status: int = 0             # responses only
    sn: int = 0
    xm_opcode: Optional[int] = None
    payload: bytes = b""

    def encode(self) -> bytes:
        if self.is_command:
            body = bytes([self.sn & 0xFF])
            if self.opcode == CMD_DATA and self.xm_opcode is not None:
                body += bytes([self.xm_opcode & 0xFF])
            body += self.payload
        else:
            body = bytes([self.status & 0xFF, self.sn & 0xFF])
            if self.opcode == CMD_DATA and self.xm_opcode is not None:
                body += bytes([self.xm_opcode & 0xFF])
            body += self.payload

        flags = 0
        if self.is_command:
            flags |= FLAG_TYPE_COMMAND
        if self.has_response:
            flags |= FLAG_HAS_RESPONSE

        return MAGIC + bytes([flags, self.opcode & 0xFF]) + struct.pack(
            ">H", len(body)
        ) + body + bytes([END_FLAG])


def encode_command(
    opcode: int, payload: bytes = b"", sn: int = 0, has_response: bool = True
) -> bytes:
    return Frame(
        opcode=opcode,
        is_command=True,
        has_response=has_response,
        sn=sn,
        payload=payload,
    ).encode()


def encode_response(
    opcode: int, sn: int, payload: bytes = b"", status: int = 0
) -> bytes:
    return Frame(
        opcode=opcode,
        is_command=False,
        has_response=False,
        status=status,
        sn=sn,
        payload=payload,
    ).encode()


def decode_frame(raw: bytes) -> Frame:
    """Decode exactly one frame (magic included, end flag included)."""
    if len(raw) < 8 or raw[:3] != MAGIC:
        raise ValueError("not an RCSP frame")
    flags, opcode = raw[3], raw[4]
    (length,) = struct.unpack_from(">H", raw, 5)
    if len(raw) != length + 8:
        raise ValueError(f"bad frame length: got {len(raw)}, expected {length + 8}")
    if raw[7 + length] != END_FLAG:
        raise ValueError("missing end flag 0xEF")

    body = raw[7 : 7 + length]
    is_command = bool(flags & FLAG_TYPE_COMMAND)
    has_response = bool(flags & FLAG_HAS_RESPONSE)

    frame = Frame(
        opcode=opcode, is_command=is_command, has_response=has_response
    )
    if is_command:
        if not body:
            raise ValueError("empty command body")
        frame.sn = body[0]
        rest = body[1:]
    else:
        if len(body) < 2:
            raise ValueError("empty response body")
        frame.status, frame.sn = body[0], body[1]
        rest = body[2:]

    if opcode == CMD_DATA and rest:
        frame.xm_opcode = rest[0]
        rest = rest[1:]
    frame.payload = bytes(rest)
    return frame


class FrameDecoder:
    """Incremental frame reassembler (mirrors RcspPacketParse buffering)."""

    def __init__(self, max_mtu: int = DEFAULT_PROTOCOL_MTU) -> None:
        self._buf = bytearray()
        self.max_mtu = max_mtu
        self.dropped = 0

    def reset(self) -> None:
        self._buf.clear()

    def feed(self, data: bytes) -> List[Frame]:
        self._buf.extend(data)
        frames: List[Frame] = []
        i = 0
        buf = self._buf
        while True:
            idx = buf.find(MAGIC, i)
            if idx < 0:
                # keep a possible partial magic at the tail
                keep_from = max(i, len(buf) - 2)
                del buf[:keep_from]
                return frames
            if len(buf) - idx < 7:
                del buf[:idx]
                return frames
            (length,) = struct.unpack_from(">H", buf, idx + 5)
            total = length + 8
            if length > self.max_mtu:
                self.dropped += 1
                i = idx + 1
                continue
            if len(buf) - idx < total:
                del buf[:idx]
                return frames
            raw = bytes(buf[idx : idx + total])
            if raw[-1] != END_FLAG:
                self.dropped += 1
                i = idx + 1
                continue
            frames.append(decode_frame(raw))
            i = idx + total
        return frames


# --------------------------------------------------------------------------- #
# Attribute TLVs (AttrBean) and LTV (TargetInfo)
# --------------------------------------------------------------------------- #

@dataclasses.dataclass
class Attr:
    type: int
    data: bytes = b""

    def encode(self) -> bytes:
        # length byte counts the type byte itself
        return bytes([(len(self.data) + 1) & 0xFF, self.type & 0xFF]) + self.data

    @staticmethod
    def decode_one(buf: bytes) -> Tuple["Attr", int]:
        """Decode one attribute TLV; returns (attr, bytes consumed).

        The length byte counts the type byte itself (``1 + len(data)``), so the
        total consumed size is ``1 + length``.
        """
        if len(buf) < 2:
            raise ValueError("attr truncated")
        length = buf[0]
        if length < 1 or length > len(buf):
            raise ValueError("bad attr length")
        attr = Attr(type=buf[1], data=bytes(buf[2 : length + 1]))
        return attr, length + 1


def encode_attrs(attrs: Iterable[Attr]) -> bytes:
    return b"".join(a.encode() for a in attrs)


def decode_attrs(buf: bytes) -> List[Attr]:
    out: List[Attr] = []
    i = 0
    while i < len(buf):
        attr, used = Attr.decode_one(buf[i:])
        out.append(attr)
        i += used
    return out


def parse_ltv(buf: bytes) -> List[Attr]:
    """TargetInfo / settings payloads.

    Same framing as an attribute TLV: ``[length u8][type u8][data]`` where
    ``length`` counts the type byte (``LtvData`` in the app).
    """
    out: List[Attr] = []
    i = 0
    while i + 2 <= len(buf):
        length = buf[i]
        if length < 1 or i + 1 + length > len(buf):
            break
        out.append(Attr(type=buf[i + 1], data=bytes(buf[i + 2 : i + 1 + length])))
        i += 1 + length
    return out


# --------------------------------------------------------------------------- #
# Settings channel helpers
# --------------------------------------------------------------------------- #

def get_sysinfo_payload(function: int, mask: int) -> bytes:
    """GetSysInfo (0x07) payload: function + u32 BE bitmask of attribute ids."""
    return bytes([function & 0xFF]) + struct.pack(">I", mask & 0xFFFFFFFF)


def set_sysinfo_payload(function: int, attrs: Sequence[Attr]) -> bytes:
    """SetSysInfo (0x08) payload: function + attribute TLVs."""
    return bytes([function & 0xFF]) + encode_attrs(attrs)


def mask_for(*attr_ids: int) -> int:
    mask = 0
    for a in attr_ids:
        mask |= 1 << a
    return mask


def function_payload(function: int, cmd: int, extend: bytes = b"") -> bytes:
    """FunctionCmd (0x0E) payload."""
    return bytes([function & 0xFF, cmd & 0xFF]) + extend


# --------------------------------------------------------------------------- #
# EQ payloads
# --------------------------------------------------------------------------- #

EQ_STATIC_BANDS = 10


@dataclasses.dataclass
class EqValue:
    mode: int
    dynamic: bool
    gains: List[int]  # signed dB, 1 unit = 1 dB

    def encode(self) -> bytes:
        """Value block for attribute 4 (without the attr TLV wrapper)."""
        if self.dynamic:
            body = bytes([self.mode & 0x7F | 0x80, len(self.gains) & 0xFF])
        else:
            body = bytes([self.mode & 0x7F])
        body += bytes((g & 0xFF) for g in self.gains)
        return body

    @staticmethod
    def decode(data: bytes) -> "EqValue":
        if not data:
            raise ValueError("empty EQ payload")
        head = data[0]
        dynamic = bool(head & 0x80)
        mode = head & 0x7F
        if dynamic:
            count = data[1] if len(data) > 1 else 0
            raw = data[2 : 2 + count]
        else:
            raw = data[1 : 1 + EQ_STATIC_BANDS]
        gains = [b - 256 if b > 127 else b for b in raw]
        return EqValue(mode=mode, dynamic=dynamic, gains=gains)


@dataclasses.dataclass
class EqPresetEntry:
    mode: int
    dynamic: bool
    gains: List[int]


@dataclasses.dataclass
class EqPreset:
    number: int
    freqs: List[int]
    entries: List[EqPresetEntry]

    @staticmethod
    def decode(data: bytes) -> "EqPreset":
        if not data:
            raise ValueError("empty EQ preset payload")
        n = data[0]
        off = 1
        freqs = []
        for _ in range(n):
            if off + 2 > len(data):
                break
            freqs.append(struct.unpack_from(">H", data, off)[0])
            off += 2
        entries: List[EqPresetEntry] = []
        while off < len(data) and len(entries) < 7:
            head = data[off]
            off += 1
            mode = head & 0x7F
            dynamic = bool(head & 0x80)
            count = min(n, len(data) - off)
            raw = data[off : off + count]
            off += count
            entries.append(
                EqPresetEntry(
                    mode=mode,
                    dynamic=dynamic,
                    gains=[b - 256 if b > 127 else b for b in raw],
                )
            )
        return EqPreset(number=n, freqs=freqs, entries=entries)


# --------------------------------------------------------------------------- #
# Voice mode (ANC) block, 9 bytes
# --------------------------------------------------------------------------- #

@dataclasses.dataclass
class VoiceMode:
    mode: int              # 0 off, 1 anc, 2 transparency
    left_max: int = 0
    right_max: int = 0
    left_cur: int = 0
    right_cur: int = 0

    def encode(self) -> bytes:
        return bytes([self.mode & 0xFF]) + struct.pack(
            ">HHHH", self.left_max, self.right_max, self.left_cur, self.right_cur
        )

    @staticmethod
    def decode(data: bytes) -> "VoiceMode":
        if len(data) != 9:
            raise ValueError("VoiceMode block must be 9 bytes")
        mode = data[0]
        left_max, right_max, left_cur, right_cur = struct.unpack_from(">HHHH", data, 1)
        return VoiceMode(mode, left_max, right_max, left_cur, right_cur)


def high_bass_attr(arg1: int, arg2: int) -> Attr:
    """Attribute 11 = ``buildSetHighAndBassCmd(arg1, arg2)``.

    Wire order is ``[i32 BE arg2][i32 BE arg1]`` (the app copies the second
    argument first).  Which of the two is bass vs treble is not encoded in the
    bytecode; read the value back with mask ``1<<11`` to identify them.
    """
    return Attr(ATTR_HIGH_AND_BASS, struct.pack(">ii", arg2, arg1))

# Remaining vendor-canonical opcode names (reference.OPCODES).
CMD_ADV_SETTINGS = 0xC0
CMD_ADV_GET_INFO = 0xC1
CMD_ADV_DEVICE_NOTIFY = 0xC2
CMD_ADV_NOTIFY_SETTINGS = 0xC3
CMD_ADV_DEV_REQUEST_OPERATION = 0xC4
