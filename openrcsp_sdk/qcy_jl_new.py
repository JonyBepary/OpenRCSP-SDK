"""QCY JL_NEW (0xFF CMD_CUSTOM tunnel) protocol codec for JieLi 0x05D6 earbuds.

Verified against a live QCY MeloBuds N20 Pro (HT20S, VID 0x521C, PID 0x8079,
Bluetooth 6.0 / LMP 0x0E, firmware 2.2.11) over Classic Bluetooth kernel
BTPROTO_RFCOMM channel 1 alongside A2DP audio (zero RcspAuth gate).

On QCY JieLi models whose PID satisfies ``(pid & 0x80F0) == 0x8070``, standard
``0x07``/``0x08`` SysInfo ANC (attr 13) and EQ (attr 4) attributes are ignored
and instead tunneled through RCSP ``CMD_CUSTOM`` (``0xFF``) frames carrying
QCY item TLV records ``[item_id, param_len, params...]``.
"""

from __future__ import annotations

import dataclasses
import struct
from typing import Dict, Tuple

from .protocol import CMD_CUSTOM, encode_command

QCY_VID = 0x521C

QCY_CMD_RESET_DEFAULT = 0x01
QCY_CMD_CLEAR_PAIRING = 0x02
QCY_CMD_FACTORY_RESET = 0x03
QCY_CMD_GAME_MODE = 0x09
QCY_CMD_SLEEP_MODE = 0x10
QCY_CMD_AUTO_OFF = 0x14
QCY_CMD_BALANCE = 0x16
QCY_CMD_ANC = 0x17
QCY_CMD_RENAME = 0x18
QCY_CMD_LANGUAGE = 0x19
QCY_CMD_TONE_VOLUME = 0x1D
QCY_CMD_STANDBY = 0x1F
QCY_CMD_EQ_V2 = 0x22
QCY_CMD_LDAC = 0x23
QCY_CMD_MULTIPOINT = 0x24
QCY_CMD_KEYS = 0x2B
QCY_CMD_BATTERY = 0x2F
QCY_CMD_FIRMWARE = 0x30
QCY_CMD_ENV_ADAPT = 0x32
QCY_CMD_GAME_CONFIG = 0x4A
QCY_CMD_READ_REQ = 0xFE

FORBIDDEN_WRITE_CMDS = frozenset({
    QCY_CMD_RESET_DEFAULT,
    QCY_CMD_CLEAR_PAIRING,
    QCY_CMD_FACTORY_RESET,
    QCY_CMD_RENAME,
})

ANC_MODE_ANC = 0x01
ANC_MODE_OFF = 0x02
ANC_MODE_TRANSPARENCY = 0x03

ANC_MODE_NAMES: Dict[int, str] = {
    ANC_MODE_ANC: "anc",
    ANC_MODE_OFF: "off",
    ANC_MODE_TRANSPARENCY: "transparency",
}

ANC_SCENES: Dict[str, int] = {
    "noisy": 0x01,
    "commuting": 0x02,
    "indoor": 0x03,
    "anti_wind": 0x04,
    "adaptive": 0x05,
}
ANC_SCENE_NAMES: Dict[int, str] = {v: k for k, v in ANC_SCENES.items()}
ANC_SCENES_WITH_STRENGTH = frozenset({"noisy", "commuting", "indoor"})

EQ_CUSTOM_ID = 0xFF
EQ_CUSTOM_FREQS: Tuple[int, ...] = (31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)


def parse_vid_pid(ltv_data: bytes) -> Tuple[int, int]:
    """Parse 4-byte TargetInfo LTV_VID_AND_PID (type 10) into (vid_le, pid_be)."""
    if len(ltv_data) < 4:
        raise ValueError(f"LTV_VID_AND_PID requires at least 4 bytes, got {len(ltv_data)}")
    vid = struct.unpack("<H", ltv_data[:2])[0]
    pid = struct.unpack(">H", ltv_data[2:4])[0]
    return vid, pid


def is_qcy_jl_new_pid(pid: int) -> bool:
    """Return True when a QCY product ID uses the JL_NEW 0xFF tunnel dialect."""
    return (pid & 0x80F0) == 0x8070


def encode_read_payload(cmd_id: int) -> bytes:
    """Build CMD_CUSTOM (0xFF) payload to read a QCY item via 0xFE 0x01 <cmd_id>."""
    if not (0 <= cmd_id <= 0xFF):
        raise ValueError(f"QCY command id out of range: {cmd_id}")
    return bytes([QCY_CMD_READ_REQ, 0x01, cmd_id])


def encode_write_payload(cmd_id: int, params: bytes) -> bytes:
    """Build CMD_CUSTOM (0xFF) payload to write a QCY item [cmd_id, len, params...]."""
    if cmd_id in FORBIDDEN_WRITE_CMDS:
        raise ValueError(f"Refusing forbidden QCY write command 0x{cmd_id:02X}")
    if not (0 <= cmd_id <= 0xFF):
        raise ValueError(f"QCY command id out of range: {cmd_id}")
    if len(params) > 255:
        raise ValueError("QCY item parameter length exceeds 255 bytes")
    return bytes([cmd_id, len(params)]) + params


def encode_read_frame(cmd_id: int, sn: int = 0) -> bytes:
    """Encode a full RCSP CMD_CUSTOM read frame (FE DC BA C0 FF ... EF)."""
    return encode_command(CMD_CUSTOM, encode_read_payload(cmd_id), sn=sn, has_response=True)


def encode_write_frame(cmd_id: int, params: bytes, sn: int = 0) -> bytes:
    """Encode a full RCSP CMD_CUSTOM write frame (FE DC BA C0 FF ... EF)."""
    return encode_command(CMD_CUSTOM, encode_write_payload(cmd_id, params), sn=sn, has_response=True)


def decode_item(payload: bytes) -> Tuple[int, bytes]:
    """Decode [cmd_id, param_len, params...] from a CMD_CUSTOM response or push payload."""
    if len(payload) < 2:
        raise ValueError(f"QCY item payload too short ({len(payload)} bytes)")
    cmd_id = payload[0]
    param_len = payload[1]
    if len(payload) < 2 + param_len:
        raise ValueError(
            f"Truncated QCY item 0x{cmd_id:02X}: expected {param_len}B, got {len(payload) - 2}B"
        )
    return cmd_id, payload[2 : 2 + param_len]


@dataclasses.dataclass(frozen=True)
class QcyAncSetting:
    """QCY item 0x17 [mode, scene, strength] ANC/Transparency setting."""

    mode: int
    scene: int = 0
    strength: int = 0

    @property
    def mode_name(self) -> str:
        return ANC_MODE_NAMES.get(self.mode, f"unknown_{self.mode}")

    @property
    def scene_name(self) -> str:
        if self.mode != ANC_MODE_ANC:
            return ""
        return ANC_SCENE_NAMES.get(self.scene, f"scene_{self.scene}")

    def encode(self) -> bytes:
        return bytes([self.mode & 0xFF, self.scene & 0xFF, self.strength & 0xFF])

    @classmethod
    def decode(cls, data: bytes) -> QcyAncSetting:
        if len(data) < 3:
            raise ValueError(f"QcyAncSetting requires 3 bytes, got {len(data)}")
        return cls(mode=data[0], scene=data[1], strength=data[2])

    @classmethod
    def from_name(cls, mode_or_scene: str, strength: int = 2) -> QcyAncSetting:
        key = mode_or_scene.strip().lower().replace("-", "_")
        if key == "off":
            return cls(mode=ANC_MODE_OFF, scene=0x00, strength=0x00)
        if key == "transparency":
            return cls(mode=ANC_MODE_TRANSPARENCY, scene=0x01, strength=0x04)
        if key == "anc":
            key = "indoor"
        if key not in ANC_SCENES:
            raise ValueError(f"Unknown QCY ANC mode or scene: {mode_or_scene!r}")
        scene_id = ANC_SCENES[key]
        level = max(0, min(2, int(strength))) if key in ANC_SCENES_WITH_STRENGTH else 0
        return cls(mode=ANC_MODE_ANC, scene=scene_id, strength=level)

    def to_state_changes(self) -> Dict[str, object]:
        """Map QCY 0x17 mode/strength onto DeviceState-compatible AncMode/AncLevel fields."""
        if self.mode == ANC_MODE_ANC:
            anc_mode = 1
            anc_level = self.strength if self.scene_name in ANC_SCENES_WITH_STRENGTH else 0
            anc_max = 2 if self.scene_name in ANC_SCENES_WITH_STRENGTH else 0
        elif self.mode == ANC_MODE_TRANSPARENCY:
            anc_mode = 2
            anc_level = self.strength
            anc_max = 7
        else:
            anc_mode = 0
            anc_level = 0
            anc_max = 0
        return {"AncMode": anc_mode, "AncLevel": anc_level, "AncMax": anc_max}


@dataclasses.dataclass(frozen=True)
class QcyEqBand:
    freq: int
    gain_db: float
    q: float
    band_type: int = 2


@dataclasses.dataclass(frozen=True)
class QcyEqV2:
    """QCY item 0x22 parametric EQ v2 payload."""

    eq_id: int
    master_db: float
    bands: Tuple[QcyEqBand, ...]

    def encode(self) -> bytes:
        buf = bytearray([self.eq_id & 0xFF])
        buf.extend(struct.pack("<h", int(self.master_db * 100.0)))
        for band in self.bands:
            buf.extend(
                struct.pack(
                    "<HhHB",
                    int(band.freq),
                    int(round(band.gain_db * 100.0)),
                    int(round(band.q * 100.0)),
                    int(band.band_type) & 0xFF,
                )
            )
        return bytes(buf)

    @classmethod
    def decode(cls, data: bytes) -> QcyEqV2:
        if len(data) < 3:
            raise ValueError(f"QcyEqV2 requires at least 3 bytes, got {len(data)}")
        eq_id = data[0]
        master_raw = struct.unpack("<h", data[1:3])[0]
        body = data[3:]
        bands = []
        for off in range(0, len(body) - (len(body) % 7), 7):
            freq, gain_raw, q_raw, btype = struct.unpack("<HhHB", body[off : off + 7])
            if freq == 0 and btype == 0xFF:
                continue
            bands.append(
                QcyEqBand(
                    freq=freq,
                    gain_db=round(gain_raw / 100.0, 2),
                    q=round(q_raw / 100.0, 2),
                    band_type=btype,
                )
            )
        return cls(eq_id=eq_id, master_db=round(master_raw / 100.0, 2), bands=tuple(bands))

    @classmethod
    def custom(cls, gains_db: Tuple[float, ...] | list[float]) -> QcyEqV2:
        if len(gains_db) != len(EQ_CUSTOM_FREQS):
            raise ValueError(f"Expected {len(EQ_CUSTOM_FREQS)} EQ gains, got {len(gains_db)}")
        clamped = [max(-8.0, min(8.0, float(g))) for g in gains_db]
        master_db = -max(0.0, max(clamped))
        bands = tuple(
            QcyEqBand(freq=f, gain_db=g, q=0.7, band_type=2)
            for f, g in zip(EQ_CUSTOM_FREQS, clamped)
        )
        return cls(eq_id=EQ_CUSTOM_ID, master_db=master_db, bands=bands)


QCY_N20_PRO_PRESETS: Dict[str, QcyEqV2] = {
    "default": QcyEqV2(
        1,
        -8.5,
        (
            QcyEqBand(24, -6.6, 1.5, 4),
            QcyEqBand(43, 2.0, 0.72, 2),
            QcyEqBand(150, -10.8, 0.79, 2),
            QcyEqBand(455, 1.5, 0.8, 2),
            QcyEqBand(3000, 5.0, 1.0, 2),
            QcyEqBand(5600, -3.0, 1.5, 2),
            QcyEqBand(8800, 6.0, 1.5, 2),
            QcyEqBand(13500, 4.0, 1.1, 3),
        ),
    ),
    "pop": QcyEqV2(
        2,
        -8.5,
        (
            QcyEqBand(24, -9.5, 1.2, 4),
            QcyEqBand(43, -1.5, 0.6, 2),
            QcyEqBand(150, -10.8, 0.79, 2),
            QcyEqBand(385, 1.0, 0.8, 2),
            QcyEqBand(3000, 4.0, 1.0, 2),
            QcyEqBand(5600, -5.0, 1.5, 2),
            QcyEqBand(8800, 6.0, 1.5, 2),
            QcyEqBand(13500, 5.0, 1.5, 3),
            QcyEqBand(1700, -1.6, 1.1, 2),
        ),
    ),
    "heavy_bass": QcyEqV2(
        3,
        -8.5,
        (
            QcyEqBand(24, -2.5, 1.5, 4),
            QcyEqBand(43, 9.0, 0.5, 2),
            QcyEqBand(150, -11.5, 0.77, 2),
            QcyEqBand(455, 1.5, 0.8, 2),
            QcyEqBand(3000, 5.0, 1.0, 2),
            QcyEqBand(5600, -3.0, 1.5, 2),
            QcyEqBand(8800, 6.0, 1.5, 2),
            QcyEqBand(13500, 4.0, 1.1, 3),
        ),
    ),
    "rock": QcyEqV2(
        4,
        -8.5,
        (
            QcyEqBand(24, -3.6, 1.5, 4),
            QcyEqBand(43, 5.0, 0.5, 2),
            QcyEqBand(150, -10.8, 0.79, 2),
            QcyEqBand(455, 1.5, 0.8, 2),
            QcyEqBand(3000, 2.0, 1.0, 2),
            QcyEqBand(5600, -3.0, 1.5, 2),
            QcyEqBand(8800, 5.0, 1.5, 2),
            QcyEqBand(1450, 4.0, 1.0, 3),
            QcyEqBand(1600, -2.0, 1.3, 2),
        ),
    ),
    "soft": QcyEqV2(
        5,
        -7.0,
        (
            QcyEqBand(24, -10.5, 1.3, 4),
            QcyEqBand(43, -3.0, 0.6, 2),
            QcyEqBand(150, -9.5, 0.72, 2),
            QcyEqBand(350, -6.0, 0.6, 2),
            QcyEqBand(3000, 2.0, 1.0, 2),
            QcyEqBand(5600, -6.0, 1.5, 2),
            QcyEqBand(8700, 5.5, 2.0, 2),
            QcyEqBand(1600, -1.5, 1.5, 2),
        ),
    ),
    "classic": QcyEqV2(
        6,
        -8.5,
        (
            QcyEqBand(24, -4.8, 1.5, 4),
            QcyEqBand(43, 4.0, 0.5, 2),
            QcyEqBand(150, -10.8, 0.79, 2),
            QcyEqBand(335, -1.0, 0.8, 2),
            QcyEqBand(3000, 4.5, 1.3, 2),
            QcyEqBand(5600, 2.0, 1.5, 2),
            QcyEqBand(8800, 8.0, 1.5, 2),
            QcyEqBand(10600, -6.0, 1.0, 2),
        ),
    ),
    "spatial": QcyEqV2(
        10,
        -8.5,
        (
            QcyEqBand(24, -6.6, 1.5, 4),
            QcyEqBand(43, 2.0, 0.72, 2),
            QcyEqBand(150, -10.8, 0.79, 2),
            QcyEqBand(455, 1.5, 0.8, 2),
            QcyEqBand(3000, 5.0, 1.0, 2),
            QcyEqBand(5600, -3.0, 1.5, 2),
            QcyEqBand(8800, 6.0, 1.5, 2),
            QcyEqBand(13500, 4.0, 1.1, 3),
        ),
    ),
    "game": QcyEqV2(
        13,
        -8.5,
        (
            QcyEqBand(22, -6.8, 1.5, 4),
            QcyEqBand(43, 3.5, 0.52, 2),
            QcyEqBand(150, -10.7, 0.79, 2),
            QcyEqBand(265, -1.0, 0.8, 2),
            QcyEqBand(3000, 4.0, 1.0, 2),
            QcyEqBand(5600, -2.0, 1.7, 2),
            QcyEqBand(8800, 8.0, 1.0, 2),
            QcyEqBand(13500, 5.0, 1.1, 3),
            QcyEqBand(1750, -0.8, 1.3, 2),
        ),
    ),
}


def decode_battery(data: bytes) -> Dict[str, object]:
    """Decode QCY item 0x2F [L, R, Case] into DeviceState-compatible battery fields."""
    from .state import _battery_changes_from_triple

    if len(data) < 3:
        raise ValueError(f"QCY battery requires 3 bytes, got {len(data)}")
    return _battery_changes_from_triple(data[:3])


def decode_firmware(data: bytes) -> str:
    """Decode QCY item 0x30 (3 or 6 bytes) into dotted version string."""
    if len(data) >= 6:
        left = f"{data[0]}.{data[1]}.{data[2]}"
        right = f"{data[3]}.{data[4]}.{data[5]}"
        return left if left == right else f"{left} / {right}"
    if len(data) >= 3:
        return f"{data[0]}.{data[1]}.{data[2]}"
    raise ValueError(f"QCY firmware requires 3 or 6 bytes, got {len(data)}")


def encode_zero_off(enabled: bool) -> bytes:
    """Encode 0x01=ON / 0x00=OFF (used by 0x23 LDAC and 0x24 Multipoint)."""
    return b"\x01" if enabled else b"\x00"


def decode_zero_off(data: bytes) -> bool:
    if not data:
        raise ValueError("Empty zero_off payload")
    return data[0] == 0x01


def encode_two_off(enabled: bool) -> bytes:
    """Encode 0x01=ON / 0x02=OFF (used by 0x10 Sleep Mode and 0x09 Game Mode)."""
    return b"\x01" if enabled else b"\x02"


def decode_two_off(data: bytes) -> bool:
    if not data:
        raise ValueError("Empty two_off payload")
    return data[0] == 0x01


def encode_balance(value: int) -> bytes:
    v = int(value)
    if not (0 <= v <= 100):
        raise ValueError(f"Sound balance must be 0..100, got {v}")
    return bytes([v])


def decode_balance(data: bytes) -> int:
    if not data:
        raise ValueError("Empty balance payload")
    return data[0]


def decode_tone_volume(data: bytes) -> Tuple[int, int]:
    if not data:
        raise ValueError("Empty tone volume payload")
    vol = data[0]
    max_vol = data[1] if len(data) >= 2 and data[1] > 0 else 8
    return vol, max_vol


def encode_auto_off(minutes: int) -> bytes:
    m = int(minutes)
    if m < 0:
        raise ValueError("Auto-off minutes cannot be negative")
    raw = 0xFFFF if m == 0 else min(0xFFFE, m)
    return struct.pack("<HH", raw, 0)


def decode_auto_off(data: bytes) -> int:
    if len(data) < 2:
        raise ValueError(f"Auto-off requires 2+ bytes, got {len(data)}")
    mins = struct.unpack("<H", data[:2])[0]
    return 0 if mins == 0xFFFF else mins
