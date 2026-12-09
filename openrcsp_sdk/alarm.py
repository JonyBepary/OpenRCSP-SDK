"""RTC alarms — the `0x25` expand channel and the `SysInfo` RTC namespace.

Verified against the vendor RCSP SDK (``jl_bluetooth_rcsp`` 4.2.0):

* **namespace** — ``SYS_INFO_FUNCTION_RTC = 2``; attributes
  ``0`` time, ``1`` alarm list, ``2`` current index, ``3`` stop, ``4`` version,
  ``5`` default bell list, ``6`` audition, ``7`` expand flag
* **alarm write** — `0x08` fn `2`, attr `1`, payload from
  ``AlarmBean.toAttrbean(list, delete)``::

      op u8        0 = add/modify, 1 = delete by index, 2 = stop (single byte)
      count u8
      op 0, per alarm:  index, open, repeatMode, hour, min, nameLen, name…
                        (version 1 only) bellType, devIndex, bellCluster u32BE,
                                         bellNameLen, bellName…
      op 1, per alarm:  index

* **read** — `0x07` fn `2`, mask ``0x92`` (alarm list + version + expand flag)
  or ``0x20`` (default bell list)
* **audition** — attr `6` = ``[0x01, bellType, bellIndex, u32 BE cluster]``
* **bell args (0x25)** — payload ``op u8`` + data; op ``0`` reads
  ``{index}``, op ``1`` writes a length-prefixed ``BellArg`` record
  (``[4][index][count][interval][duration]``, each value byte carries the
  "can set" flag in bit 7 and the value in bits 0-3).  The op-0 response is a
  sequence of such records (``AlarmExpandCmd$ReadRtcBellArgsResponse.fromBytes``).

Repeat-mode *values* are not enumerated by the vendor SDK (the app only has UI
strings), so `repeat_mode` stays a raw byte — see :data:`REPEAT_MODE_HINTS`.
"""

from __future__ import annotations

import dataclasses
import struct
from typing import Iterable, List, Optional, Sequence, Tuple

from .protocol import ATTR_BATTERY, Attr  # noqa: F401  (Attr re-exported for callers)
from .protocol import CMD_GET_SYS_INFO, CMD_RTC_EXPAND, CMD_SET_SYS_INFO, FUNC_RTC
from .reference import SYS_INFO_ATTRS

#: attribute ids inside the RTC namespace (reference.SYS_INFO_ATTRS)
ATTR_RTC_TIME = SYS_INFO_ATTRS["SYS_INFO_ATTR_RTC_TIME"]                     # 0
ATTR_RTC_ALARM = SYS_INFO_ATTRS["SYS_INFO_ATTR_RTC_ALARM"]                   # 1
ATTR_RTC_CURRENT_INDEX = SYS_INFO_ATTRS["SYS_INFO_ATTR_RTC_CURRENT_ALARM_INDEX"]   # 2
ATTR_RTC_STOP = SYS_INFO_ATTRS["SYS_INFO_ATTR_RTC_STOP_ALARM"]               # 3
ATTR_RTC_VERSION = SYS_INFO_ATTRS["SYS_INFO_ATTR_RTC_ALARM_VER"]             # 4
ATTR_RTC_DEFAULT_BELLS = SYS_INFO_ATTRS["SYS_INFO_ATTR_RTC_ALARM_DEFAULT_BELL_LIST"]  # 5
ATTR_RTC_AUDITION = SYS_INFO_ATTRS["SYS_INFO_ATTR_RTC_ALARM_AUDITION"]       # 6
ATTR_RTC_EXPAND_FLAG = SYS_INFO_ATTRS["SYS_INFO_ATTR_RTC_ALARM_EXPAND_FLAG"]  # 7

#: read masks used by the vendor builders (buildGetAlarmCmd / buildGetDefaultBellList)
ALARM_LIST_MASK = 146       # 0x92 = alarm list | version | expand flag
DEFAULT_BELL_LIST_MASK = 32  # 0x20

OP_ADD_OR_MODIFY = 0
OP_DELETE = 1
OP_STOP = 2

#: UI repeat concepts shipped by the vendor app (wire values unverified)
REPEAT_MODE_HINTS = {0: "none", 1: "day", 2: "week", 3: "month", 4: "hour"}

ALARM_VERSION_LEGACY = 0
ALARM_VERSION_BELL = 1

BELL_ARG_RECORD_LEN = 4       # announced length of one BellArg record (5 bytes total)
BELL_ARG_VALUE_MASK = 0x0F
BELL_ARG_CAN_SET_BIT = 0x80
MAX_BELL_ARG_VALUE = 15


def _clamp_byte(value: int) -> int:
    return max(0, min(0xFF, int(value)))


def _str_bytes(text: str) -> bytes:
    raw = (text or "").encode("utf-8")
    if len(raw) > 0xFF:
        raise ValueError("alarm text exceeds 255 bytes")
    return raw


# --------------------------------------------------------------------------- #
# Alarm entries
# --------------------------------------------------------------------------- #

@dataclasses.dataclass
class AlarmEntry:
    """One alarm clock entry (``AlarmBean``)."""

    index: int = 0
    open: bool = True
    repeat_mode: int = 0
    hour: int = 7
    minute: int = 0
    name: str = "Alarm"
    version: int = ALARM_VERSION_LEGACY
    bell_type: int = 0
    dev_index: int = 0
    bell_cluster: int = 0
    bell_name: str = ""

    # -- codec -------------------------------------------------------------

    def encode(self) -> bytes:
        if not 0 <= self.index <= 0xFF:
            raise ValueError("alarm index must fit in a byte")
        if not 0 <= self.hour <= 23:
            raise ValueError("hour must be 0..23")
        if not 0 <= self.minute <= 59:
            raise ValueError("minute must be 0..59")
        name = _str_bytes(self.name)
        out = bytearray([
            self.index, 1 if self.open else 0, self.repeat_mode & 0xFF,
            self.hour, self.minute, len(name),
        ])
        out += name
        if self.version == ALARM_VERSION_BELL:
            bell_name = _str_bytes(self.bell_name)
            out += bytes([self.bell_type & 0xFF, self.dev_index & 0xFF])
            out += struct.pack(">I", self.bell_cluster & 0xFFFFFFFF)
            out += bytes([len(bell_name)]) + bell_name
        return bytes(out)

    @staticmethod
    def decode(payload: bytes, offset: int = 0,
               version: int = ALARM_VERSION_LEGACY) -> Tuple["AlarmEntry", int]:
        """Decode one entry; returns (entry, next offset)."""
        need = 6
        if len(payload) < offset + need:
            raise ValueError("truncated alarm entry header")
        index = payload[offset]
        open_ = bool(payload[offset + 1])
        repeat = payload[offset + 2]
        hour = payload[offset + 3]
        minute = payload[offset + 4]
        name_len = payload[offset + 5]
        cursor = offset + need
        if len(payload) < cursor + name_len:
            raise ValueError("truncated alarm name")
        name = payload[cursor:cursor + name_len].decode("utf-8", "replace")
        cursor += name_len

        entry = AlarmEntry(index=index, open=open_, repeat_mode=repeat, hour=hour,
                           minute=minute, name=name, version=version)
        if version == ALARM_VERSION_BELL:
            if len(payload) < cursor + 6:
                raise ValueError("truncated alarm bell header")
            entry.bell_type = payload[cursor]
            entry.dev_index = payload[cursor + 1]
            entry.bell_cluster = struct.unpack_from(">I", payload, cursor + 2)[0]
            bell_len = payload[cursor + 6]
            cursor += 7
            if len(payload) < cursor + bell_len:
                raise ValueError("truncated bell name")
            entry.bell_name = payload[cursor:cursor + bell_len].decode("utf-8", "replace")
            cursor += bell_len
        return entry, cursor

    def describe(self) -> str:
        state = "on" if self.open else "off"
        return (f"#{self.index} {self.hour:02d}:{self.minute:02d} {state} "
                f"repeat={self.repeat_mode} {self.name!r}")


def encode_alarm_list(entries: Sequence[AlarmEntry], *,
                      version: int = ALARM_VERSION_LEGACY) -> bytes:
    """`attr 1` payload for adding/modifying alarms (op 0)."""
    body = b"".join(entry.encode() for entry in entries)
    if len(entries) > 0xFF:
        raise ValueError("at most 255 alarms fit in one payload")
    return bytes([OP_ADD_OR_MODIFY, len(entries)]) + body


def decode_alarm_list(payload: bytes, *,
                      version: int = ALARM_VERSION_LEGACY) -> List[AlarmEntry]:
    """Decode an `attr 1` payload (op 0 add/modify or op 1 delete)."""
    if len(payload) < 2:
        raise ValueError("alarm payload must be at least 2 bytes")
    op = payload[0]
    count = payload[1]
    if op == OP_DELETE:
        return [AlarmEntry(index=payload[2 + i])
                for i in range(min(count, max(0, len(payload) - 2)))]
    if op != OP_ADD_OR_MODIFY:
        return []
    entries: List[AlarmEntry] = []
    cursor = 2
    for _ in range(count):
        entry, cursor = AlarmEntry.decode(payload, cursor, version=version)
        entries.append(entry)
    return entries


def encode_delete(indices: Iterable[int]) -> bytes:
    """`attr 1` payload for deleting alarms by index (op 1)."""
    idx = [int(i) & 0xFF for i in indices]
    if len(idx) > 0xFF:
        raise ValueError("at most 255 alarms can be deleted at once")
    return bytes([OP_DELETE, len(idx)]) + bytes(idx)


def stop_payload() -> bytes:
    """`attr 1` payload that stops the ringing alarm (vendor: single ``0x02``)."""
    return bytes([OP_STOP])


def alarm_list_attr(entries: Sequence[AlarmEntry], *,
                    version: int = ALARM_VERSION_LEGACY) -> Attr:
    return Attr(ATTR_RTC_ALARM, encode_alarm_list(entries, version=version))


def delete_alarm_attr(indices: Iterable[int]) -> Attr:
    return Attr(ATTR_RTC_ALARM, encode_delete(indices))


def stop_alarm_attr() -> Attr:
    return Attr(ATTR_RTC_ALARM, stop_payload())


def audition_attr(bell_type: int, bell_index: int, cluster: int = 0) -> Attr:
    """`attr 6` payload that plays a bell: ``01 bellType bellIndex u32BE cluster``."""
    data = bytes([0x01, bell_type & 0xFF, bell_index & 0xFF]) + \
        struct.pack(">I", cluster & 0xFFFFFFFF)
    return Attr(ATTR_RTC_AUDITION, data)


def parse_audition(payload: bytes) -> Optional[Tuple[int, int, int]]:
    """Decode an `attr 6` payload into ``(bell_type, bell_index, cluster)``."""
    if len(payload) < 7:
        return None
    return payload[1], payload[2], struct.unpack_from(">I", payload, 3)[0]


# --------------------------------------------------------------------------- #
# Bell arguments (0x25 RTC expand)
# --------------------------------------------------------------------------- #

@dataclasses.dataclass
class BellArg:
    """Alarm-bell parameter record (count / interval / duration)."""

    index: int = 0
    count: int = 0
    interval: int = 0
    duration: int = 0
    can_set_count: bool = True
    can_set_interval: bool = True
    can_set_duration: bool = True

    def _pack_value(self, value: int, can_set: bool) -> int:
        value = max(0, min(MAX_BELL_ARG_VALUE, int(value)))
        return (value & BELL_ARG_VALUE_MASK) | (BELL_ARG_CAN_SET_BIT if can_set else 0)

    def encode(self) -> bytes:
        """Length-prefixed record: ``[4][index][count][interval][duration]``."""
        return bytes([
            BELL_ARG_RECORD_LEN,
            self.index & 0xFF,
            self._pack_value(self.count, self.can_set_count),
            self._pack_value(self.interval, self.can_set_interval),
            self._pack_value(self.duration, self.can_set_duration),
        ])

    @staticmethod
    def decode(record: bytes) -> "BellArg":
        if len(record) < 5:
            raise ValueError("bell-arg record must be 5 bytes")
        def unpack(byte: int) -> Tuple[int, bool]:
            return byte & BELL_ARG_VALUE_MASK, bool(byte & BELL_ARG_CAN_SET_BIT)
        count, cc = unpack(record[2])
        interval, ci = unpack(record[3])
        duration, cd = unpack(record[4])
        return BellArg(index=record[1], count=count, interval=interval,
                       duration=duration, can_set_count=cc,
                       can_set_interval=ci, can_set_duration=cd)

    def describe(self) -> str:
        return (f"bell#{self.index} count={self.count} interval={self.interval} "
                f"duration={self.duration}")


def encode_bell_args(args: Sequence[BellArg]) -> bytes:
    """`0x25` op-1 payload data: concatenated length-prefixed records."""
    return b"".join(arg.encode() for arg in args)


def decode_bell_args(payload: bytes) -> List[BellArg]:
    """Decode the `0x25` op-0 response (length-prefixed BellArg records)."""
    out: List[BellArg] = []
    cursor = 0
    while cursor < len(payload):
        declared = payload[cursor]
        total = declared + 1
        if total <= 1 or cursor + total > len(payload):
            break
        out.append(BellArg.decode(payload[cursor:cursor + total]))
        cursor += total
    return out


def read_bell_args_payload(index: int) -> bytes:
    """`0x25` payload for reading one alarm's bell args (op 0)."""
    return bytes([0x00, index & 0xFF])


def set_bell_args_payload(arg: BellArg) -> bytes:
    """`0x25` payload for writing one alarm's bell args (op 1)."""
    return bytes([0x01]) + arg.encode()


__all__ = [
    "CMD_RTC_EXPAND", "CMD_GET_SYS_INFO", "CMD_SET_SYS_INFO", "FUNC_RTC",
    "ATTR_RTC_TIME", "ATTR_RTC_ALARM", "ATTR_RTC_CURRENT_INDEX", "ATTR_RTC_STOP",
    "ATTR_RTC_VERSION", "ATTR_RTC_DEFAULT_BELLS", "ATTR_RTC_AUDITION",
    "ATTR_RTC_EXPAND_FLAG", "ALARM_LIST_MASK", "DEFAULT_BELL_LIST_MASK",
    "OP_ADD_OR_MODIFY", "OP_DELETE", "OP_STOP", "REPEAT_MODE_HINTS",
    "ALARM_VERSION_LEGACY", "ALARM_VERSION_BELL",
    "AlarmEntry", "encode_alarm_list", "decode_alarm_list", "encode_delete",
    "stop_payload", "alarm_list_attr", "delete_alarm_attr", "stop_alarm_attr",
    "audition_attr", "parse_audition",
    "BellArg", "encode_bell_args", "decode_bell_args",
    "read_bell_args_payload", "set_bell_args_payload",
]
