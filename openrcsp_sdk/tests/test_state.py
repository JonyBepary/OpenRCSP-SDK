"""Tests for openrcsp_sdk.state reducers and helpers."""

from __future__ import annotations

import struct
import unittest

from openrcsp_sdk import protocol as P
from openrcsp_sdk import state as S


class StateTests(unittest.TestCase):
    def test_battery_clamp_and_charging(self) -> None:
        self.assertEqual(S.clamp_battery(0x45), 69)
        self.assertFalse(S.is_charging(0x45))
        self.assertEqual(S.clamp_battery(0xD3), 83)
        self.assertTrue(S.is_charging(0xD3))
        self.assertEqual(S.clamp_battery(0xFF), 100)

    def test_parse_adv_push_ltv_and_fallback(self) -> None:
        self.assertEqual(S.parse_adv_push(b""), {})
        self.assertEqual(
            S.parse_adv_push(b"\x02\x00\xc5"),
            {"LeftBattery": 69, "LeftCharging": True, "Battery": 69, "Charging": True},
        )
        # Fixed 05 D6 VID block parses L/R/Case at offsets 14..16 (never trailing 0x65)
        self.assertEqual(
            S.parse_adv_push(bytes.fromhex("05d680c0e00d2200112233445502605e0065")),
            {
                "LeftBattery": 96,
                "LeftCharging": False,
                "RightBattery": 94,
                "RightCharging": False,
                "CaseBattery": 0,
                "CaseCharging": False,
                "Battery": 94,
                "Charging": False,
            },
        )
        # Fallback to last byte when no type-0 LTV matches
        self.assertEqual(S.parse_adv_push(b"\x02\x01\x01\x32"), {"Battery": 50, "Charging": False})
        # Truncated LTV length still falls back safely
        self.assertEqual(S.parse_adv_push(b"\x10\x00\x20"), {"Battery": 32, "Charging": False})

    def test_parse_adv_info_ltv_triple(self) -> None:
        self.assertEqual(
            S.parse_adv_info(bytes.fromhex("0400d55ed00501484f434f")),
            {
                "LeftBattery": 85,
                "LeftCharging": True,
                "RightBattery": 94,
                "RightCharging": False,
                "CaseBattery": 80,
                "CaseCharging": True,
                "Battery": 85,
                "Charging": True,
            },
        )

    def test_clamp_anc_level_and_build_voice_mode(self) -> None:
        self.assertEqual(S.clamp_anc_level(500, 0), 0)
        self.assertEqual(S.clamp_anc_level(-5, 16384), 0)
        self.assertEqual(S.clamp_anc_level(20000, 16384), 16384)
        st = S.DeviceState(anc_mode=1, anc_level=8192, anc_max=16384)
        vm = S.build_voice_mode(st, mode=2, level=25000)
        self.assertEqual((vm.mode, vm.left_max, vm.right_max, vm.left_cur, vm.right_cur),
                         (2, 16384, 16384, 16384, 16384))

    def test_state_changes_from_attrs(self) -> None:
        freqs = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
        ep_raw = bytes([10]) + b"".join(struct.pack(">H", f) for f in freqs) + bytes([0]) + bytes(10)
        attrs = [
            P.Attr(P.ATTR_CURRENT_NOISE_MODE, P.VoiceMode(1, 16384, 16384, 9000, 9000).encode()),
            P.Attr(P.ATTR_EQ, P.EqValue(9, False, [1, -1, 2, -2, 0, 0, 3, -3, 4, -4]).encode()),
            P.Attr(P.ATTR_EQ_PRESET, ep_raw),
            P.Attr(P.ATTR_VOLUME, b"\x0d"),
        ]
        changes = S.state_changes_from_attrs(attrs)
        self.assertEqual(changes["AncMode"], 1)
        self.assertEqual(changes["AncMax"], 16384)
        self.assertEqual(changes["AncLevel"], 9000)
        self.assertEqual(changes["EqPreset"], 9)
        self.assertEqual(changes["EqGains"], [1, -1, 2, -2, 0, 0, 3, -3, 4, -4])
        self.assertEqual(changes["EqFreqs"], freqs)
        self.assertEqual(changes["Volume"], 13)

    def test_state_changes_ignores_malformed_attrs(self) -> None:
        attrs = [
            P.Attr(P.ATTR_CURRENT_NOISE_MODE, b"\x01\x02"),
            P.Attr(P.ATTR_EQ, b""),
            P.Attr(P.ATTR_EQ_PRESET, b"\x0a\x00"),
            P.Attr(P.ATTR_VOLUME, b""),
        ]
        self.assertEqual(S.state_changes_from_attrs(attrs), {})


if __name__ == "__main__":
    unittest.main()
