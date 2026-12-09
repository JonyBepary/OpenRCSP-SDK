"""Read-file-content (`0x24`) and device-extend (`0x27`) payloads.

Verified against the vendor RCSP 4.2.0 serializers
(``ReadFileFromDeviceCmd$*Param.getParamData`` and
``DeviceExtendParamCmd$*Param.toData``); the iOS selectors name the fields:

    cmdFileReadContentWithFileClus:            (0x24 op 1)
    cmdFileReadContentWithName:                (0x24 op 0)
    cmdExpandFileGetInfoTpParams:DevHandle:    (0x27)
    cmdExpandFileSetNameTpParams:DevHandle:ParentCluster:dirName:  (0x27)

Name encoding is the vendor's: GBK for ``unicode=False``, otherwise the ASCII
marker ``\\U`` followed by UTF-16LE bytes (``ReadFileFromDeviceCmd$Param.getNameData``).
"""

from __future__ import annotations

import dataclasses
import struct
from typing import Optional

from .protocol import CMD_DEVICE_EXTEND_PARAM, CMD_READ_FILE_FROM_DEVICE

UNICODE_PREFIX = b"\\U"


def encode_name(name: str, *, unicode: bool = False) -> bytes:
    """Vendor name encoding: GBK, or ``\\U`` + UTF-16LE when ``unicode``."""
    if unicode:
        return UNICODE_PREFIX + (name or "").encode("utf-16le")
    return (name or "").encode("gbk", "replace")


def decode_name(payload: bytes) -> str:
    """Inverse of :func:`encode_name` (auto-detects the ``\\U`` marker)."""
    if payload.startswith(UNICODE_PREFIX):
        return payload[len(UNICODE_PREFIX):].decode("utf-16le", "replace").rstrip("\x00")
    try:
        return payload.decode("gbk")
    except UnicodeDecodeError:
        return payload.decode("utf-8", "replace")


# --------------------------------------------------------------------------- #
# 0x24 ReadFileFromDevice — read a file's content
# --------------------------------------------------------------------------- #

READ_FILE_WITH_NAME = 0
READ_FILE_WITH_CLUSTER = 1
READ_FILE_WITH_DEV_AND_NAME = 2
READ_FILE_STOP = 0x80
READ_FILE_CANCEL = 0x81

READ_FILE_OPS = {
    READ_FILE_WITH_NAME: "start-with-name",
    READ_FILE_WITH_CLUSTER: "start-with-cluster",
    READ_FILE_WITH_DEV_AND_NAME: "start-with-dev-and-name",
    READ_FILE_STOP: "stop",
    READ_FILE_CANCEL: "cancel",
}


@dataclasses.dataclass
class ReadFileRequest:
    """`0x24` payload (``op u8`` + per-op fields)."""

    op: int
    name: str = ""
    unicode: bool = False          # True = \\U + UTF-16LE, False = GBK
    offset: int = 0
    dev_handle: int = 0
    cluster: int = 0
    reason: int = 0                # cancel only

    def encode(self) -> bytes:
        if self.op == READ_FILE_WITH_NAME:
            return bytes([self.op]) + struct.pack(">I", self.offset & 0xFFFFFFFF) + \
                encode_name(self.name, unicode=self.unicode)
        if self.op == READ_FILE_WITH_CLUSTER:
            return bytes([self.op]) + struct.pack(
                ">III", self.dev_handle & 0xFFFFFFFF, self.offset & 0xFFFFFFFF,
                self.cluster & 0xFFFFFFFF)
        if self.op == READ_FILE_WITH_DEV_AND_NAME:
            name = encode_name(self.name, unicode=self.unicode)
            if len(name) > 0xFF:
                raise ValueError("encoded file name exceeds 255 bytes")
            return bytes([self.op]) + struct.pack(
                ">II", self.dev_handle & 0xFFFFFFFF, self.offset & 0xFFFFFFFF) + \
                bytes([len(name)]) + name
        if self.op == READ_FILE_STOP:
            return bytes([self.op])
        if self.op == READ_FILE_CANCEL:
            return bytes([self.op, self.reason & 0xFF])
        raise ValueError(f"unknown read-file op 0x{self.op:02X}")

    @staticmethod
    def decode(payload: bytes) -> "ReadFileRequest":
        if not payload:
            raise ValueError("read-file payload is empty")
        op = payload[0]
        rest = payload[1:]
        if op == READ_FILE_STOP:
            return ReadFileRequest(op=op)
        if op == READ_FILE_CANCEL:
            if not rest:
                raise ValueError("cancel payload lacks the reason byte")
            return ReadFileRequest(op=op, reason=rest[0])
        if op == READ_FILE_WITH_NAME:
            if len(rest) < 4:
                raise ValueError("truncated start-with-name payload")
            name_raw = rest[4:]
            return ReadFileRequest(op=op, offset=struct.unpack_from(">I", rest, 0)[0],
                                   name=decode_name(name_raw),
                                   unicode=name_raw.startswith(UNICODE_PREFIX))
        if op == READ_FILE_WITH_CLUSTER:
            if len(rest) < 12:
                raise ValueError("truncated start-with-cluster payload")
            dev, offset, cluster = struct.unpack_from(">III", rest, 0)
            return ReadFileRequest(op=op, dev_handle=dev, offset=offset, cluster=cluster)
        if op == READ_FILE_WITH_DEV_AND_NAME:
            if len(rest) < 9:
                raise ValueError("truncated start-with-dev-and-name payload")
            dev, offset = struct.unpack_from(">II", rest, 0)
            name_len = rest[8]
            name_raw = rest[9:9 + name_len]
            return ReadFileRequest(op=op, dev_handle=dev, offset=offset,
                                   name=decode_name(name_raw),
                                   unicode=name_raw.startswith(UNICODE_PREFIX))
        raise ValueError(f"unknown read-file op 0x{op:02X}")

    def describe(self) -> str:
        op = READ_FILE_OPS.get(self.op, f"0x{self.op:02X}")
        if self.op == READ_FILE_WITH_NAME:
            return f"read-file {op} offset={self.offset} name={self.name!r}"
        if self.op == READ_FILE_WITH_CLUSTER:
            return (f"read-file {op} dev={self.dev_handle} offset={self.offset} "
                    f"cluster={self.cluster}")
        if self.op == READ_FILE_WITH_DEV_AND_NAME:
            return f"read-file {op} dev={self.dev_handle} offset={self.offset} name={self.name!r}"
        return f"read-file {op}"


def read_file_cancel(reason: int = 0) -> ReadFileRequest:
    return ReadFileRequest(op=READ_FILE_CANCEL, reason=reason)


# --------------------------------------------------------------------------- #
# 0x27 DeviceExtendParam
# --------------------------------------------------------------------------- #

EXTEND_FILE_TRANSFER = 0
EXTEND_DELETE_FILE = 1
EXTEND_READ_FILE = 2

EXTEND_OPS = {
    EXTEND_FILE_TRANSFER: "file-transfer",
    EXTEND_DELETE_FILE: "delete-file",
    EXTEND_READ_FILE: "read-file",
}


@dataclasses.dataclass
class DeviceExtend:
    """`0x27` payload: ``op u8 | devHandle u32 BE`` + per-op extras (opaque here)."""

    op: int
    dev_handle: int = 0
    has_crc16: bool = False        # file-transfer op only
    extra: bytes = b""             # op-specific fields (not verified)

    def encode(self) -> bytes:
        out = bytes([self.op & 0xFF]) + struct.pack(">I", self.dev_handle & 0xFFFFFFFF)
        if self.op == EXTEND_FILE_TRANSFER:
            out += bytes([1 if self.has_crc16 else 0])
        return out + self.extra

    @staticmethod
    def decode(payload: bytes) -> "DeviceExtend":
        if len(payload) < 5:
            raise ValueError("device-extend payload must be >= 5 bytes")
        op = payload[0]
        dev = struct.unpack_from(">I", payload, 1)[0]
        rest = payload[5:]
        has_crc = False
        if op == EXTEND_FILE_TRANSFER and rest:
            has_crc = bool(rest[0])
            rest = rest[1:]
        return DeviceExtend(op=op, dev_handle=dev, has_crc16=has_crc, extra=rest)

    def describe(self) -> str:
        op = EXTEND_OPS.get(self.op, f"0x{self.op:02X}")
        return f"device-extend {op} dev={self.dev_handle} extra={len(self.extra)}B"


__all__ = [
    "CMD_READ_FILE_FROM_DEVICE", "CMD_DEVICE_EXTEND_PARAM", "UNICODE_PREFIX",
    "encode_name", "decode_name",
    "READ_FILE_WITH_NAME", "READ_FILE_WITH_CLUSTER", "READ_FILE_WITH_DEV_AND_NAME",
    "READ_FILE_STOP", "READ_FILE_CANCEL", "READ_FILE_OPS", "ReadFileRequest",
    "read_file_cancel",
    "EXTEND_FILE_TRANSFER", "EXTEND_DELETE_FILE", "EXTEND_READ_FILE", "EXTEND_OPS",
    "DeviceExtend",
]
