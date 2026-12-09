"""Music / ID3 status (SysInfo function ``0x01``) and the ID3 namespace (``0x00``).

Layouts verified in ``RcspEventHandler`` (``parseMusicData`` / ID3 branch):

* **music status** (namespace 0x01, attr 0): ``bit0`` playing, then
  ``u32 BE current`` **seconds**, ``u32 BE total`` **seconds**, ``u8`` device index
* **music name** (attr 1): ``u32 BE index``, ``u8`` encoding (1 = GBK,
  otherwise UTF-16LE), then the text
* **play mode** (attr 2): ``u8`` mode
* **ID3** (namespace 0x00): attr 0 title / 1 artist / 2 album are UTF-8 strings;
  attr 6 total time is ``u16 BE`` (seconds), attr 7 play status is ``bit0``,
  attr 8 current time is ``u32 BE`` **milliseconds**
"""

from __future__ import annotations

import dataclasses
import struct
from typing import Dict, List, Optional

from .protocol import FUNC_MUSIC

MUSIC_STATUS_ATTR = 0
MUSIC_NAME_ATTR = 1
MUSIC_PLAY_MODE_ATTR = 2

ID3_TITLE = 0
ID3_ARTIST = 1
ID3_ALBUM = 2
ID3_TOTAL_TIME = 6
ID3_PLAY_STATUS = 7
ID3_CURRENT_TIME = 8

#: attr id -> field name for the ID3 namespace (AttrAndFunCode.SYS_INFO_ATTR_ID3_*)
ID3_FIELDS: Dict[int, str] = {
    ID3_TITLE: "title",
    ID3_ARTIST: "artist",
    ID3_ALBUM: "album",
    3: "number",
    4: "total",
    5: "genre",
    ID3_TOTAL_TIME: "total_time",
    ID3_PLAY_STATUS: "playing",
    ID3_CURRENT_TIME: "current_time",
}

PLAY_MODES: Dict[int, str] = {
    0: "loop-all", 1: "loop-single", 2: "sequential", 3: "random", 4: "loop-folder",
}


def _text(raw: bytes, encoding: Optional[str] = None) -> str:
    """Text field: strip the terminator, decode with the field's codec.

    UTF-16 fields end with a 2-byte NUL (and may be padded), so they are trimmed
    in pairs; single-byte encodings are trimmed per byte.
    """
    if encoding and encoding.lower().startswith("utf-16"):
        while raw.endswith(b"\x00\x00") and len(raw) >= 2:
            raw = raw[:-2]
        if len(raw) % 2:
            raw += b"\x00"
    else:
        raw = raw.rstrip(b"\x00")
    if not raw:
        return ""
    if encoding:
        try:
            return raw.decode(encoding).rstrip("\x00")
        except (LookupError, UnicodeDecodeError):
            pass
    return raw.decode("utf-8", "replace").rstrip("\x00")


@dataclasses.dataclass
class MusicStatus:
    """Now-playing status (music namespace, attr 0)."""

    playing: bool = False
    current: int = 0          # seconds
    total: int = 0            # seconds
    device: int = 0

    @staticmethod
    def decode(payload: bytes) -> "MusicStatus":
        if len(payload) < 1:
            raise ValueError("music status payload is empty")
        current = struct.unpack_from(">I", payload, 1)[0] if len(payload) >= 5 else 0
        total = struct.unpack_from(">I", payload, 5)[0] if len(payload) >= 9 else 0
        device = payload[9] if len(payload) >= 10 else 0
        return MusicStatus(playing=bool(payload[0] & 1), current=current,
                           total=total, device=device)

    def encode(self) -> bytes:
        return (bytes([1 if self.playing else 0])
                + struct.pack(">II", self.current, self.total)
                + bytes([self.device & 0xFF]))

    @property
    def progress(self) -> float:
        return (self.current / self.total) if self.total else 0.0

    def describe(self) -> str:
        state = "playing" if self.playing else "paused"
        return f"{state} {self.current}s/{self.total}s dev{self.device}"


@dataclasses.dataclass
class MusicName:
    """Currently playing file name (music namespace, attr 1)."""

    index: int = 0
    encoding: int = 0
    name: str = ""

    @staticmethod
    def decode(payload: bytes) -> "MusicName":
        if len(payload) < 4:
            raise ValueError("music name payload must be >= 4 bytes")
        index = struct.unpack_from(">I", payload, 0)[0]
        encoding = payload[4] if len(payload) > 4 else 0
        codec = "gbk" if encoding == 1 else "utf-16le"
        return MusicName(index=index, encoding=encoding,
                         name=_text(payload[5:], codec))

    def encode(self) -> bytes:
        codec = "gbk" if self.encoding == 1 else "utf-16le"
        return (struct.pack(">I", self.index)
                + bytes([self.encoding & 0xFF])
                + self.name.encode(codec, "replace"))


@dataclasses.dataclass
class Id3Info:
    """ID3 metadata (function 0x00), fields observed in the vendor parser."""

    title: Optional[str] = None
    artist: Optional[str] = None
    album: Optional[str] = None
    total_time: int = 0        # seconds
    playing: bool = False
    current_time: int = 0      # seconds (payload is milliseconds)
    extra: Optional[Dict[int, bytes]] = None   # attrs not covered above

    def describe(self) -> str:
        parts = [p for p in (self.artist, self.title, self.album) if p]
        head = " – ".join(parts) if parts else "(no metadata)"
        state = "playing" if self.playing else "paused"
        return f"{head} [{state} {self.current_time}s/{self.total_time}s]"


def parse_music_status(attrs) -> MusicStatus:
    for attr in attrs:
        if attr.type == MUSIC_STATUS_ATTR and attr.data:
            return MusicStatus.decode(attr.data)
    return MusicStatus()


def parse_music_name(attrs) -> Optional[MusicName]:
    for attr in attrs:
        if attr.type == MUSIC_NAME_ATTR and attr.data:
            return MusicName.decode(attr.data)
    return None


def parse_play_mode(attrs) -> Optional[int]:
    for attr in attrs:
        if attr.type == MUSIC_PLAY_MODE_ATTR and attr.data:
            return attr.data[0]
    return None


def parse_id3(attrs) -> Id3Info:
    """Decode an ID3 attribute list (function 0x00) into :class:`Id3Info`."""
    info = Id3Info(extra={})
    for attr in attrs:
        data = attr.data or b""
        if attr.type in (ID3_TITLE, ID3_ARTIST, ID3_ALBUM):
            value = _text(data)
            if attr.type == ID3_TITLE:
                info.title = value or None
            elif attr.type == ID3_ARTIST:
                info.artist = value or None
            else:
                info.album = value or None
        elif attr.type == ID3_TOTAL_TIME and len(data) >= 2:
            info.total_time = struct.unpack_from(">H", data, 0)[0]
        elif attr.type == ID3_PLAY_STATUS and data:
            info.playing = bool(data[0] & 1)
        elif attr.type == ID3_CURRENT_TIME and len(data) >= 4:
            info.current_time = struct.unpack_from(">I", data, 0)[0] // 1000
        else:
            info.extra[attr.type] = data      # type: ignore[index]
    if not info.extra:
        info.extra = None
    return info


def music_sysinfo_opcode() -> int:
    """Opcode used to read/write the music namespace (0x07 / 0x08)."""
    return 0x07


__all__ = [
    "FUNC_MUSIC", "MUSIC_STATUS_ATTR", "MUSIC_NAME_ATTR", "MUSIC_PLAY_MODE_ATTR",
    "ID3_TITLE", "ID3_ARTIST", "ID3_ALBUM", "ID3_TOTAL_TIME", "ID3_PLAY_STATUS",
    "ID3_CURRENT_TIME", "ID3_FIELDS", "PLAY_MODES",
    "MusicStatus", "MusicName", "Id3Info",
    "parse_music_status", "parse_music_name", "parse_play_mode", "parse_id3",
]
