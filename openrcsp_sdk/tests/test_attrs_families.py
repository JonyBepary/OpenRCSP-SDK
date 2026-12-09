"""Attribute parity (attrs.py) and the remaining opcode families (families.py)."""

from __future__ import annotations

import struct
import unittest

from openrcsp_sdk import attrs as A
from openrcsp_sdk import commands as C
from openrcsp_sdk.eq import preset_gains
from openrcsp_sdk import families as F
from openrcsp_sdk import protocol as P


class AttrDecodeTests(unittest.TestCase):
    def test_single_byte_attrs(self) -> None:
        self.assertEqual(A.parse_attr(P.Attr(A.ATTR_BATTERY, b"\x58")).value, 88)
        self.assertEqual(A.parse_attr(P.Attr(A.ATTR_VOLUME, b"\x0c")).value, 12)
        v = A.parse_attr(P.Attr(15, b"\x02"))
        self.assertEqual((v.type, v.value), (15, 2))
        self.assertIn("phone-status", v.describe())

    def test_eq_and_voice_mode(self) -> None:
        eq = A.parse_attr(P.Attr(A.ATTR_EQ, P.EqValue(mode=1, dynamic=False,
                                                     gains=preset_gains(1)).encode()))
        self.assertIsInstance(eq, P.EqValue)
        self.assertEqual(eq.gains, preset_gains(1))
        vm = P.VoiceMode(1, 0x4000, 0x4000, 0x2000, 0x2000)
        parsed = A.parse_attr(P.Attr(A.ATTR_CURRENT_NOISE_MODE, vm.encode()))
        self.assertEqual((parsed.mode, parsed.left_max, parsed.left_cur), (1, 0x4000, 0x2000))

    def test_noise_mode_list(self) -> None:
        payload = P.VoiceMode(0, 1, 1, 0, 0).encode() + P.VoiceMode(2, 1, 1, 1, 1).encode()
        modes = A.parse_attr(P.Attr(A.ATTR_ALL_NOISE_MODE, payload))
        self.assertEqual([m.mode for m in modes], [0, 2])
        with self.assertRaises(ValueError):
            A.all_noise_modes(b"\x00" * 5)

    def test_high_bass(self) -> None:
        hb = A.parse_attr(P.Attr(A.ATTR_HIGH_AND_BASS, A.HighBass(arg2=3, arg1=-2).encode()))
        self.assertEqual((hb.arg2, hb.arg1), (3, -2))
        self.assertEqual(hb.encode(), struct.pack(">ii", 3, -2))

    def test_voice_toggles(self) -> None:
        wind = A.parse_attr(P.Attr(24, bytes([0, 1])))
        self.assertEqual((wind.feature, wind.version, wind.on), ("wind-noise-detection", 0, True))
        booster_off = A.parse_attr(P.Attr(25, bytes([0, 0])))
        self.assertFalse(booster_off.on)
        v1 = A.parse_attr(P.Attr(25, bytes([1, 9])))          # non-zero version: no flag
        self.assertIsNone(v1.on)
        with self.assertRaises(ValueError):
            A.voice_toggle("x")(b"")

    def test_scene_smart_adaptive(self) -> None:
        scene = A.parse_attr(P.Attr(23, bytes([0, 2])))
        self.assertEqual((scene.version, scene.mode), (0, 2))
        self.assertIn("balance", scene.describe())
        smart = A.parse_attr(P.Attr(22, bytes([0, 0, 1])))
        self.assertEqual((smart.op, smart.on), (0, True))
        adaptive = A.parse_attr(P.Attr(21, bytes([1, 2, 3])))
        self.assertEqual((adaptive.on, adaptive.state, adaptive.code), (True, 2, 3))
        self.assertEqual(adaptive.encode(), bytes([1, 2, 3]))

    def test_sound_card_and_fixed_len(self) -> None:
        gain = A.parse_attr(P.Attr(18, bytes([3, 10, 20, 30])))
        self.assertEqual(gain.gains, [10, 20, 30])
        self.assertEqual(gain.encode(), bytes([3, 10, 20, 30]))
        info = A.parse_attr(P.Attr(19, bytes([1, 0, 200])))
        self.assertEqual((info.kind, info.value), (1, 200))
        fixed = A.parse_attr(P.Attr(16, bytes([1, 0xFF])))
        self.assertEqual(fixed.kind, 1)
        self.assertIn("dynamic-limiter", fixed.describe())

    def test_light_and_alarm_delegate(self) -> None:
        state = C.LightState.scene(11)
        parsed = A.parse_attr(P.Attr(A.ATTR_LIGHT, state.encode()))
        self.assertEqual(parsed.scene_mode, 11)
        self.assertIn("music-rhythm", parsed.describe())

    def test_raw_fallback(self) -> None:
        raw = A.parse_attr(P.Attr(20, b"\x01\x02"))      # hearing assist: unverified
        self.assertIsInstance(raw, A.RawAttr)
        self.assertEqual(raw.data, b"\x01\x02")
        self.assertIn("0102", raw.describe())
        unknown = A.parse_attr(P.Attr(200, b"\x00"))
        self.assertIsNone(unknown.name)

    def test_parse_attrs_map(self) -> None:
        parsed = A.parse_attrs([P.Attr(A.ATTR_BATTERY, b"\x64"),
                                P.Attr(15, b"\x01")])
        self.assertEqual(parsed[A.ATTR_BATTERY].value, 100)
        self.assertEqual(parsed[15].value, 1)
        self.assertEqual(len(A.ATTR_NAMES), 28)          # public namespace
        self.assertEqual(len(A.ATTR_IDS), 55)            # vendor table
        self.assertEqual(A.ATTR_NAMES[0], "battery")     # not the SPDIF/ID3 id 0
        self.assertEqual(A.ATTR_NAMES[20], "hearing-assist")

    def test_builders(self) -> None:
        self.assertEqual(A.light_attr(C.LightState.off()).type, A.ATTR_LIGHT)
        hb = A.high_bass_attr(arg1=-2, arg2=3)
        self.assertEqual(hb.encode().hex(), "09" + "0b" + "00000003" + "fffffffe")
        self.assertEqual(A.voice_toggle_attr(24, True).encode().hex(), "03" + "18" + "0001")
        self.assertEqual(A.scene_denoise_attr(3).encode().hex(), "03" + "17" + "0003")
        self.assertEqual(A.smart_no_pick_attr(True).encode().hex(), "04" + "16" + "000001")
        self.assertEqual(A.adaptive_anc_attr(True).encode().hex(), "04" + "15" + "010000")


class FamilyTests(unittest.TestCase):
    def test_auracast(self) -> None:
        msg = F.AuracastAssistant(op=F.AURACAST_SCAN_BROADCAST, payload=b"\x01\x02")
        self.assertEqual(msg.encode().hex(), "010102")
        self.assertEqual(F.AuracastAssistant.decode(msg.encode()), msg)
        self.assertIn("scan-broadcast", msg.describe())
        self.assertEqual(len(F.AURACAST_OPS), 9)
        self.assertEqual(F.AURACAST_OPS[F.AURACAST_DEVICE_LOGIN], "device-login")
        self.assertEqual(F.AURACAST_ACTIONS[F.ACTION_NOTIFY], "notify")

    def test_auracast_errors(self) -> None:
        with self.assertRaises(ValueError):
            F.AuracastAssistant(op=256).encode()
        with self.assertRaises(ValueError):
            F.AuracastAssistant.decode(b"")

    def test_translation(self) -> None:
        msg = F.TranslationMode(op=F.TRANSLATION_SET_MODE, payload=b"\x03")
        self.assertEqual(msg.encode().hex(), "0103")
        self.assertEqual(F.TranslationMode.decode(msg.encode()), msg)
        self.assertEqual(len(F.TRANSLATION_OPS), 6)
        self.assertEqual(F.TRANSLATION_OPS[F.TRANSLATION_CHECK_CACHE], "check-cache")
        with self.assertRaises(ValueError):
            F.TranslationMode.decode(b"")

    def test_health_push_is_opaque(self) -> None:
        msg = F.HealthPush(payload=b"\xaa\xbb")
        self.assertEqual(msg.encode().hex(), "aabb")
        self.assertEqual(F.HealthPush.decode(b"\xaa\xbb"), msg)
        self.assertIn("2 B", msg.describe())


if __name__ == "__main__":
    unittest.main()
