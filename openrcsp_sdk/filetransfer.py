"""File transfer family — browse, small/large files, delete and the 0x30 channel.

Layouts verified twice: the Android RCSP 4.2.0 serializers
(``StartLargeFileTransferParam.toData``, ``DelDevFileParam.getParamData``,
``PathData.toData``, ``NotifyFileTransferParam``, ``SmallFileTransferCmd.Param``
subclasses) and the iOS Mach-O selectors, which name the fields:

    cmdBrowseModel:Number:                       (0x0C file browse)
    cmdSmallFileQueryType:                       (0x28 op 0)
    cmdSmallFileReadType:FileID:Offset:FileSize:Flag:            (op 1)
    cmdSmallFileNewType:Offset:FileSize:Crc16:FileData:          (op 2)
    cmdSmallFileUpdateType:FileID:Offset:FileSize:Crc16:FileData: (op 3)
    cmdSmallFileDeleteType:FileID:                               (op 4)
    cmdBigFileStartDataSize:WithHash:            (0x1B large file start)
    cmdBigFileData:WithFileName: / cmdBigFileSendPackageId:Data:
    cmdDeleteFile:IsLast:                        (0x1F)

`0x30 DataTransfer` is a container (``op u8`` + payload) with ops 0 = transfer
params, 1 = transfer data, 2 = cancel; the inner layout for ops 0/1 is **not**
verified, so it is exposed as opaque payload here.
"""

from __future__ import annotations

import dataclasses
import struct
from typing import Iterable, List, Optional, Sequence

from .commands import FileTransferStart, FileTransferStop  # re-exported
from .protocol import (
    CMD_DATA_TRANSFER,
    CMD_DEL_DEV_FILE,
    CMD_NOTIFY_FILE_TRANSFER,
    CMD_SMALL_FILE_TRANSFER,
    CMD_START_FILE_BROWSE,
    CMD_START_LARGE_FILE_TRANSFER,
)

# --------------------------------------------------------------------------- #
# 0x0C file browse (PathData)
# --------------------------------------------------------------------------- #

PATH_TYPE_FOLDER = 0
PATH_TYPE_FILE = 1

PATH_TYPES = {PATH_TYPE_FOLDER: "folder", PATH_TYPE_FILE: "file"}


@dataclasses.dataclass
class PathData:
    """Browse request: which device/path, optionally paged.

    Wire: ``type u8 | readNum u8 | offset u16 BE | devHandle u32 BE |
    pathLen u16 BE (4·N) | N × u32 BE cluster``.
    """

    type: int = PATH_TYPE_FOLDER
    read_num: int = 0            # 0 = no paging, else how many entries to read
    offset: int = 0              # entry offset for paging
    dev_handle: int = 0
    path: Sequence[int] = ()     # cluster chain of the parent folder

    def __post_init__(self) -> None:
        self.path = tuple(int(c) for c in self.path)   # normalise for comparisons

    def encode(self) -> bytes:
        if len(self.path) > 0xFFFF // 4:
            raise ValueError("path chain too long")
        clusters = b"".join(struct.pack(">I", int(c) & 0xFFFFFFFF) for c in self.path)
        return (
            bytes([self.type & 0xFF, self.read_num & 0xFF])
            + struct.pack(">H", self.offset & 0xFFFF)
            + struct.pack(">I", self.dev_handle & 0xFFFFFFFF)
            + struct.pack(">H", len(clusters))
            + clusters
        )

    @staticmethod
    def decode(payload: bytes) -> "PathData":
        if len(payload) < 10:
            raise ValueError("path payload must be >= 10 bytes")
        kind = payload[0]
        read_num = payload[1]
        offset = struct.unpack_from(">H", payload, 2)[0]
        dev = struct.unpack_from(">I", payload, 4)[0]
        chain_len = struct.unpack_from(">H", payload, 8)[0]
        if len(payload) < 10 + chain_len or chain_len % 4:
            raise ValueError("malformed path chain")
        clusters = [struct.unpack_from(">I", payload, 10 + i)[0]
                    for i in range(0, chain_len, 4)]
        return PathData(type=kind, read_num=read_num, offset=offset,
                        dev_handle=dev, path=tuple(clusters))

    def describe(self) -> str:
        return (f"{PATH_TYPES.get(self.type, self.type)} dev={self.dev_handle} "
                f"path={list(self.path)} read={self.read_num}@{self.offset}")


# --------------------------------------------------------------------------- #
# Small files (0x28)
# --------------------------------------------------------------------------- #

SMALL_FILE_QUERY = 0
SMALL_FILE_READ = 1
SMALL_FILE_ADD = 2
SMALL_FILE_UPDATE = 3
SMALL_FILE_DELETE = 4

SMALL_FILE_OPS = {
    SMALL_FILE_QUERY: "query",
    SMALL_FILE_READ: "read",
    SMALL_FILE_ADD: "add",
    SMALL_FILE_UPDATE: "update",
    SMALL_FILE_DELETE: "delete",
}


@dataclasses.dataclass
class SmallFileRequest:
    """`0x28` payload: ``op u8`` + operation fields (see the iOS selectors)."""

    op: int
    file_type: int = 0
    file_id: int = 0
    offset: int = 0
    size: int = 0
    flag: int = 0
    crc16: int = 0
    data: bytes = b""

    def encode(self) -> bytes:
        head = bytes([self.op & 0xFF, self.file_type & 0xFF])
        if self.op == SMALL_FILE_QUERY:
            return head
        if self.op == SMALL_FILE_DELETE:
            return head + struct.pack(">H", self.file_id & 0xFFFF)
        if self.op == SMALL_FILE_READ:
            return head + struct.pack(">HHH", self.file_id & 0xFFFF,
                                      self.offset & 0xFFFF, self.size & 0xFFFF) + \
                bytes([self.flag & 0xFF])
        if self.op == SMALL_FILE_ADD:
            return head + struct.pack(">HHH", self.offset & 0xFFFF,
                                      self.size & 0xFFFF, self.crc16 & 0xFFFF) + self.data
        if self.op == SMALL_FILE_UPDATE:
            return head + struct.pack(">HHHH", self.file_id & 0xFFFF,
                                      self.offset & 0xFFFF, self.size & 0xFFFF,
                                      self.crc16 & 0xFFFF) + self.data
        raise ValueError(f"unknown small-file op {self.op}")

    @staticmethod
    def decode(payload: bytes) -> "SmallFileRequest":
        if len(payload) < 2:
            raise ValueError("small-file payload must be >= 2 bytes")
        op, file_type = payload[0], payload[1]
        rest = payload[2:]
        if op == SMALL_FILE_QUERY:
            return SmallFileRequest(op=op, file_type=file_type)
        if op == SMALL_FILE_DELETE:
            if len(rest) < 2:
                raise ValueError("truncated delete payload")
            return SmallFileRequest(op=op, file_type=file_type,
                                    file_id=struct.unpack_from(">H", rest, 0)[0])
        if op == SMALL_FILE_READ:
            if len(rest) < 7:
                raise ValueError("truncated read payload")
            file_id, offset, size = struct.unpack_from(">HHH", rest, 0)
            return SmallFileRequest(op=op, file_type=file_type, file_id=file_id,
                                    offset=offset, size=size, flag=rest[6])
        if op == SMALL_FILE_ADD:
            if len(rest) < 6:
                raise ValueError("truncated add payload")
            offset, size, crc = struct.unpack_from(">HHH", rest, 0)
            return SmallFileRequest(op=op, file_type=file_type, offset=offset,
                                    size=size, crc16=crc, data=rest[6:])
        if op == SMALL_FILE_UPDATE:
            if len(rest) < 8:
                raise ValueError("truncated update payload")
            file_id, offset, size, crc = struct.unpack_from(">HHHH", rest, 0)
            return SmallFileRequest(op=op, file_type=file_type, file_id=file_id,
                                    offset=offset, size=size, crc16=crc, data=rest[8:])
        raise ValueError(f"unknown small-file op {op}")

    def describe(self) -> str:
        name = SMALL_FILE_OPS.get(self.op, str(self.op))
        return (f"small-file {name} type={self.file_type} id={self.file_id} "
                f"off={self.offset} size={self.size}")


def small_file_query(file_type: int) -> SmallFileRequest:
    return SmallFileRequest(op=SMALL_FILE_QUERY, file_type=file_type)


def small_file_read(file_type: int, file_id: int, offset: int, size: int,
                    flag: int = 0) -> SmallFileRequest:
    return SmallFileRequest(op=SMALL_FILE_READ, file_type=file_type, file_id=file_id,
                            offset=offset, size=size, flag=flag)


def small_file_delete(file_type: int, file_id: int) -> SmallFileRequest:
    return SmallFileRequest(op=SMALL_FILE_DELETE, file_type=file_type, file_id=file_id)


# --------------------------------------------------------------------------- #
# Large files (0x1B) and transfer control (0x18 / 0x1F)
# --------------------------------------------------------------------------- #

@dataclasses.dataclass
class LargeFileStart:
    """`0x1B` payload: ``size u32 BE | crc16 u16 BE | path`` (UTF-8, no length)."""

    path: str
    size: int
    crc16: int = 0

    def encode(self) -> bytes:
        if self.size < 0:
            raise ValueError("size must be non-negative")
        return struct.pack(">IH", self.size & 0xFFFFFFFF, self.crc16 & 0xFFFF) + \
            self.path.encode("utf-8")

    @staticmethod
    def decode(payload: bytes) -> "LargeFileStart":
        if len(payload) < 6:
            raise ValueError("large-file payload must be >= 6 bytes")
        size, crc = struct.unpack_from(">IH", payload, 0)
        return LargeFileStart(path=payload[6:].decode("utf-8", "replace"),
                              size=size, crc16=crc)


@dataclasses.dataclass
class FileTransferNotify:
    """`0x18` payload: single ``op`` byte."""

    op: int = 0

    def encode(self) -> bytes:
        return bytes([self.op & 0xFF])

    @staticmethod
    def decode(payload: bytes) -> "FileTransferNotify":
        if not payload:
            raise ValueError("notify payload is empty")
        return FileTransferNotify(op=payload[0])


@dataclasses.dataclass
class DeleteDevFile:
    """`0x1F` payload: ``last u8 | devHandle u32 BE | type u8 | cluster u32 BE``."""

    dev_handle: int = 0
    cluster: int = 0
    type: int = 0
    last: bool = False

    def encode(self) -> bytes:
        return (bytes([1 if self.last else 0])
                + struct.pack(">I", self.dev_handle & 0xFFFFFFFF)
                + bytes([self.type & 0xFF])
                + struct.pack(">I", self.cluster & 0xFFFFFFFF))

    @staticmethod
    def decode(payload: bytes) -> "DeleteDevFile":
        if len(payload) < 10:
            raise ValueError("delete-file payload must be >= 10 bytes")
        dev = struct.unpack_from(">I", payload, 1)[0]
        cluster = struct.unpack_from(">I", payload, 6)[0]
        return DeleteDevFile(dev_handle=dev, cluster=cluster,
                             type=payload[5], last=bool(payload[0]))


# --------------------------------------------------------------------------- #
# 0x30 DataTransfer container
# --------------------------------------------------------------------------- #

DATA_TRANSFER_PARAMS = 0
DATA_TRANSFER_DATA = 1
DATA_TRANSFER_CANCEL = 2

DATA_TRANSFER_OPS = {
    DATA_TRANSFER_PARAMS: "params",
    DATA_TRANSFER_DATA: "data",
    DATA_TRANSFER_CANCEL: "cancel",
}


@dataclasses.dataclass
class DataTransfer:
    """`0x30` payload: ``op u8`` + operation payload.

    Ops 0/1 carry a vendor-specific inner layout that is not verified here, so
    the payload stays opaque; :meth:`cancel` covers the fully-known case.
    """

    op: int = DATA_TRANSFER_CANCEL
    payload: bytes = b""

    def encode(self) -> bytes:
        return bytes([self.op & 0xFF]) + self.payload

    @staticmethod
    def decode(payload: bytes) -> "DataTransfer":
        if not payload:
            raise ValueError("data-transfer payload is empty")
        return DataTransfer(op=payload[0], payload=payload[1:])

    @classmethod
    def cancel(cls) -> "DataTransfer":
        return cls(op=DATA_TRANSFER_CANCEL)

    def describe(self) -> str:
        name = DATA_TRANSFER_OPS.get(self.op, str(self.op))
        return f"data-transfer {name} ({len(self.payload)} B)"


__all__ = [
    "CMD_START_FILE_BROWSE", "CMD_SMALL_FILE_TRANSFER", "CMD_START_LARGE_FILE_TRANSFER",
    "CMD_DEL_DEV_FILE", "CMD_NOTIFY_FILE_TRANSFER", "CMD_DATA_TRANSFER",
    "FileTransferStart", "FileTransferStop",
    "PATH_TYPE_FOLDER", "PATH_TYPE_FILE", "PATH_TYPES", "PathData",
    "SMALL_FILE_QUERY", "SMALL_FILE_READ", "SMALL_FILE_ADD", "SMALL_FILE_UPDATE",
    "SMALL_FILE_DELETE", "SMALL_FILE_OPS", "SmallFileRequest",
    "small_file_query", "small_file_read", "small_file_delete",
    "LargeFileStart", "FileTransferNotify", "DeleteDevFile",
    "DATA_TRANSFER_PARAMS", "DATA_TRANSFER_DATA", "DATA_TRANSFER_CANCEL",
    "DATA_TRANSFER_OPS", "DataTransfer",
]
