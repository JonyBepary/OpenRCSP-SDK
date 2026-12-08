"""EQ data: factory preset tables, dB helpers, biquad maths and Linux exporters.

Preset tables are copied verbatim from ``com.wq.com.utils.EqCacheUtil`` in the
Hoco Music app (signed dB per band, 1 unit = 1 dB, range -12..+12).

Centre frequencies come from ``BluetoothConstant.DEFAULT_EQ_FREQS`` (firmware
default) and ``BleEqNewBean.DEFAULT_EQ_FREQS`` (app/UI default).  The device's
real list is reported in the EQ-preset response; prefer that one when available.
"""

from __future__ import annotations

import cmath
import math
from typing import Dict, List, Sequence, Tuple

# --------------------------------------------------------------------------- #
# Bands
# --------------------------------------------------------------------------- #

EQ_BANDS = 10
GAIN_MIN_DB = -12
GAIN_MAX_DB = 12

#: Firmware default centre frequencies (Hz) — BluetoothConstant.DEFAULT_EQ_FREQS
DEFAULT_FREQS: List[int] = [31, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]

#: App / UI default centre frequencies (Hz) — BleEqNewBean.DEFAULT_EQ_FREQS
APP_FREQS: List[int] = [30, 60, 120, 250, 500, 1000, 2000, 4000, 8000, 16000]

#: Preset gains in dB, index = mode 0..9 (EqCacheUtil.EQ_VALUES)
PRESETS: Dict[int, Tuple[str, List[int]]] = {
    0: ("Default", [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]),
    1: ("Classic", [0, 8, 8, 4, 0, 0, 0, 0, 2, 2]),
    2: ("Pop", [3, 1, 0, -2, -4, -4, -2, 0, 1, 2]),
    3: ("Rock", [-2, 0, 2, 4, -2, -2, 0, 0, 4, 4]),
    4: ("Jazz", [0, 0, 0, 4, 4, 4, 0, 2, 3, 4]),
    5: ("Country", [-2, 0, 0, 2, 2, 0, 0, 0, 4, 4]),
    6: ("Nandiao", [-3, 6, -3, 3, -2, 0, 4, 7, 9, 10]),
    7: ("Gudian", [0, 0, 0, 0, 0, 0, -6, -6, -6, -8]),
    8: ("Dianziyue", [6, 5, 0, -5, -4, 0, 6, 8, 8, 7]),
    9: ("Custom", [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]),
}

#: Glasses variant default (BleEqNewBean.EQ_GAINS_DEFAULT_GLASSES)
GLASSES_DEFAULT = [12] * 10

#: Local DSP defaults from com.jieli.eq.SOSPara / EQPlotCore
SOS_FILTER_TYPE_PEAKING = 2
SOS_DEFAULT_Q = 1.5


def clamp_gain(value: float) -> int:
    """Clamp a dB value into the device's -12..+12 range, rounded."""
    return int(max(GAIN_MIN_DB, min(GAIN_MAX_DB, round(value))))


def clamp_gains(gains: Sequence[float]) -> List[int]:
    return [clamp_gain(g) for g in gains]


def preset_gains(mode: int) -> List[int]:
    if mode not in PRESETS:
        raise KeyError(f"unknown preset mode {mode}; known: {sorted(PRESETS)}")
    return list(PRESETS[mode][1])


def preset_name(mode: int) -> str:
    return PRESETS.get(mode, (f"mode-{mode}",))[0]


# --------------------------------------------------------------------------- #
# Biquad (RBJ cookbook) — matches the app's peaking SOS cascade
# --------------------------------------------------------------------------- #

def peaking_biquad(
    freq_hz: float, gain_db: float, q: float, fs: float
) -> Tuple[float, float, float, float, float]:
    """Return (b0, b1, b2, a1, a2) normalised by a0 for a peaking EQ."""
    if fs <= 0:
        raise ValueError("samplerate must be positive")
    A = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * math.pi * max(1.0, min(freq_hz, fs * 0.49)) / fs
    alpha = math.sin(w0) / (2.0 * q)
    cos_w0 = math.cos(w0)

    b0 = 1.0 + alpha * A
    b1 = -2.0 * cos_w0
    b2 = 1.0 - alpha * A
    a0 = 1.0 + alpha / A
    a1 = -2.0 * cos_w0
    a2 = 1.0 - alpha / A
    return (b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0)


def peaking_response_db(
    freq_hz: float, target_hz: float, gain_db: float, q: float, fs: float
) -> float:
    """Evaluate the biquad magnitude response at freq_hz (dB)."""
    b0, b1, b2, a1, a2 = peaking_biquad(target_hz, gain_db, q, fs)
    z = cmath.exp(-1j * 2.0 * math.pi * freq_hz / fs)
    h = (b0 + b1 * z + b2 * z * z) / (1.0 + a1 * z + a2 * z * z)
    return 20.0 * math.log10(max(abs(h), 1e-12))


def curve_db(
    gains: Sequence[int],
    freqs: Sequence[float] | None = None,
    fs: float = 48000.0,
    q: float = SOS_DEFAULT_Q,
    points: Sequence[float] | None = None,
) -> List[Tuple[float, float]]:
    """Sum all band responses over a log frequency sweep (gain, in dB)."""
    freqs = list(freqs or DEFAULT_FREQS)
    if points is None:
        points = [20.0 * (22000.0 / 20.0) ** (i / 63.0) for i in range(64)]
    out: List[Tuple[float, float]] = []
    for f in points:
        total = 0.0
        for centre, gain in zip(freqs, gains):
            if gain:
                total += peaking_response_db(f, centre, gain, q, fs)
        out.append((f, total))
    return out


# --------------------------------------------------------------------------- #
# Exporters for Linux audio stacks
# --------------------------------------------------------------------------- #

def export_camilladsp(
    gains: Sequence[int],
    freqs: Sequence[float] | None = None,
    q: float = SOS_DEFAULT_Q,
    name: str = "hoco-eq",
) -> str:
    """CamillaDSP YAML: one Peaking filter per band + a Pipeline."""
    freqs = list(freqs or DEFAULT_FREQS)
    lines = [
        f"# CamillaDSP config generated by openrcsp ({name})",
        f"# bands: {', '.join(str(int(f)) + 'Hz' for f in freqs)}",
        f"# gains(dB): {', '.join(str(g) for g in gains)}  Q={q}",
        "filters:",
    ]
    for i, (f, g) in enumerate(zip(freqs, gains)):
        lines += [
            f"  eq_{i}:",
            "    type: Biquad",
            "    parameters:",
            "      type: Peaking",
            f"      freq: {int(f)}",
            f"      gain: {float(g)}",
            f"      q: {q}",
        ]
    lines += [
        "  gain_0:",
        "    type: Gain",
        "    parameters:",
        "      gain: 0.0",
        "      inverted: false",
        "      mute: false",
        "      scale: dB",
        "pipeline:",
    ]
    for i in range(len(freqs)):
        lines += [f"  - type: Filter", f"    parameters:", f"      id: eq_{i}"]
    return "\n".join(lines) + "\n"


def export_pipewire(
    gains: Sequence[int],
    freqs: Sequence[float] | None = None,
    q: float = SOS_DEFAULT_Q,
    label: str = "hoco-eq",
) -> str:
    """PipeWire filter-chain sink (bq_peaking) snippet."""
    freqs = list(freqs or DEFAULT_FREQS)
    parts = [
        f"# PipeWire filter-chain — {label}",
        f"# gains(dB): {', '.join(str(g) for g in gains)}  Q={q}",
        f"context.modules = [",
        f"  {{ name = libpipewire-module-filter-chain",
        f"    args = {{",
        f"      node.description = \"{label}\"",
        f"      filter.graph = {{",
        f"        nodes = [",
    ]
    for i, (f, g) in enumerate(zip(freqs, gains)):
        parts.append(
            f"""          {{ type = builtin label = bq_peaking name = eq_{i}
             control = {{ "Freq" = {int(f)} "Q" = {q} "Gain" = {float(g)} }} }}"""
        )
    parts += ["        ]", "        links = ["]
    for i in range(len(freqs) - 1):
        parts.append(f"          {{ output = \"eq_{i}:Out\" input = \"eq_{i + 1}:In\" }}")
    parts += [
        "        ]",
        "      }",
        "    }",
        "  }",
        "]",
    ]
    return "\n".join(parts) + "\n"


def as_req_text(gains: Sequence[int], freqs: Sequence[float] | None = None) -> str:
    """Plain filter list (works with many EQs, e.g. EasyEffects style)."""
    freqs = list(freqs or DEFAULT_FREQS)
    return "\n".join(
        f"peak {int(f)} Hz {g:+.1f} dB Q {SOS_DEFAULT_Q}" for f, g in zip(freqs, gains)
    )
