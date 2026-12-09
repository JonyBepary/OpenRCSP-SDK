"""Feature codec tests: light control, key settings, file transfer.

Layouts are pinned to the vendor sources (see commands.py docstring and
PROTOCOL.md §17), so these also serve as the golden-vector backing tests.
"""

from __future__ import annotations

import unittest

from openrcsp_sdk import commands as C
from openrcsp_sdk.protocol import ATTR_LIGHT, Attr


class LightTests(unittest.TestCase):
    def test_layout_matches_vendor_formula(self) -> None:
        # LightControlInfo.toByteArray(): head = state | (mode << 2)
        state = C.LightState(switch_state=1, light_mode=0,
                             red=0x11, green=0x22, blue=0x33,
                             hue=0x0102, saturation=0x40, luminance=0x80)
        self.assertEqual(state.encode().hex(), "01112233000000" "0102" "40" "80")
        self.assertEqual(len(state.encode()), C.LIGHT_PAYLOAD_LEN)

    def test_scene_mode_packs_mode_bits(self) -> None:
        state = C.LightState(switch_state=2, light_mode=2, scene_mode=11,
                             saturation=100, luminance=100)
        raw = state.encode()
        self.assertEqual(raw[0], 0x0A)              # 2 | (2 << 2)
        self.assertEqual(raw.hex(), "0a00000000000b00006464")

    def test_roundtrip(self) -> None:
        for state in (
            C.LightState.off(),
            C.LightState.colourful(0x10, 0x20, 0x30, 200),
            C.LightState.twinkle(6, 3),
            C.LightState.scene(5, hue=0x1234, saturation=128, luminance=64),
        ):
            with self.subTest(state=state.describe()):
                back = C.LightState.decode(state.encode())
                self.assertEqual(back, state)

    def test_decode_real_vendor_reply(self) -> None:
        # bytes as parsed by RcspEventHandler (attr 7)
        payload = bytes([0x09, 0xFF, 0x80, 0x00, 0x02, 0x01, 0x0B, 0x01, 0x2C, 0x64, 0x32])
        state = C.LightState.decode(payload)
        self.assertEqual(state.switch_state, 1)
        self.assertEqual(state.light_mode, 2)       # (0x09 >> 2) & 3
        self.assertEqual((state.red, state.green, state.blue), (0xFF, 0x80, 0x00))
        self.assertEqual((state.twinkle_mode, state.twinkle_freq, state.scene_mode), (2, 1, 11))
        self.assertEqual(state.hue, 0x012C)
        self.assertEqual((state.saturation, state.luminance), (100, 50))
        self.assertIn("music-rhythm", state.describe())

    def test_short_payload_rejected(self) -> None:
        with self.assertRaises(ValueError):
            C.LightState.decode(b"\x01" * 10)

    def test_attr_wrapper(self) -> None:
        state = C.LightState.colourful(1, 2, 3)
        attr = C.light_attr(state)
        self.assertEqual(attr.type, ATTR_LIGHT)
        self.assertEqual(attr.encode()[0], C.LIGHT_PAYLOAD_LEN + 1)   # TLV length byte
        self.assertEqual(C.describe_light_attr(attr), state.describe())
        self.assertIsNone(C.describe_light_attr(Attr(4, b"\x00")))

    def test_hue_clamped(self) -> None:
        state = C.LightState(hue=0x1FFFF)
        self.assertEqual(state.encode()[7:9], b"\xff\xff")


class KeySettingTests(unittest.TestCase):
    def test_triples_roundtrip(self) -> None:
        items = [C.KeySetting(1, 1, 5), C.KeySetting(2, 4, 2)]
        raw = C.encode_key_settings(items)
        self.assertEqual(raw.hex(), "010105" "020402")
        self.assertEqual(C.parse_key_settings(raw), items)

    def test_trailing_partial_triple_ignored(self) -> None:
        self.assertEqual(C.parse_key_settings(b"\x01\x01\x05\x02"), [C.KeySetting(1, 1, 5)])

    def test_names(self) -> None:
        self.assertEqual(C.KeySetting(1, 2, 3).describe(), "left/double-click/previous-track")
        self.assertEqual(C.KeySetting(2, 4, 99).describe(), "right/long-press/unknown(99)")

    def test_empty(self) -> None:
        self.assertEqual(C.parse_key_settings(b""), [])


class FileTransferTests(unittest.TestCase):
    def test_start_layout(self) -> None:
        req = C.FileTransferStart(path="/music/a.mp3", size=0x1234)
        raw = req.encode()
        self.assertEqual(raw[0], C.FILE_TRANSFER_FLAG_OVERWRITE)
        self.assertEqual(raw[1:5], b"\x00\x00\x12\x34")
        self.assertEqual(raw[5:], b"/music/a.mp3")
        self.assertEqual(C.FileTransferStart.decode(raw), req)

    def test_start_rejects_negative_size(self) -> None:
        with self.assertRaises(ValueError):
            C.FileTransferStart(path="x", size=-1).encode()

    def test_start_short_payload(self) -> None:
        with self.assertRaises(ValueError):
            C.FileTransferStart.decode(b"\x01\x00")

    def test_stop(self) -> None:
        self.assertEqual(C.FileTransferStop(reason=1).encode(), b"\x01")
        self.assertEqual(C.FileTransferStop.decode(b"\x01").reason, 1)
        with self.assertRaises(ValueError):
            C.FileTransferStop.decode(b"")


if __name__ == "__main__":
    unittest.main()
