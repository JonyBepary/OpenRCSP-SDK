"""PublicSettings (0x33) and music/ID3 codec tests (vendor-verified layouts)."""

from __future__ import annotations

import struct
import unittest

from openrcsp_sdk import music as M
from openrcsp_sdk import settings as S
from openrcsp_sdk.protocol import Attr


class PublicSettingTests(unittest.TestCase):
    def test_header_layout(self) -> None:
        msg = S.PublicSetting.write(S.FUNC_BRIGHTNESS, b"\x64")
        self.assertEqual(msg.encode().hex(), "000001000164")   # version|fn u16|ver|op|payload
        back = S.PublicSetting.decode(msg.encode())
        self.assertEqual((back.version, back.function, back.func_version, back.op),
                         (0, S.FUNC_BRIGHTNESS, 0, S.OP_SET))
        self.assertEqual(back.payload, b"\x64")

    def test_roundtrip_with_func_version(self) -> None:
        msg = S.PublicSetting(function=S.FUNC_SCREEN_INFO, op=S.OP_NOTIFY,
                              payload=b"\x01\x02", func_version=3, version=0)
        self.assertEqual(S.PublicSetting.decode(msg.encode()), msg)

    def test_short_payload_rejected(self) -> None:
        with self.assertRaises(ValueError):
            S.PublicSetting.decode(b"\x00\x01\x00\x00")

    def test_function_range(self) -> None:
        with self.assertRaises(ValueError):
            S.PublicSetting(function=0x10000).encode()

    def test_helpers(self) -> None:
        self.assertEqual(S.brightness_level(b"\x50"), 80)
        self.assertTrue(S.flashlight_state(b"\x01"))
        self.assertIsNone(S.brightness_level(b""))
        self.assertIsNone(S.flashlight_state(b""))

    def test_tables(self) -> None:
        self.assertEqual(S.OPS, {0: "read", 1: "set", 2: "notify"})
        self.assertEqual(S.FUNCTIONS[S.FUNC_SDK_MESSAGE], "sdk-message")
        self.assertEqual(len(S.FUNCTIONS), 8)

    def test_describe(self) -> None:
        self.assertEqual(S.PublicSetting.write(S.FUNC_FLASHLIGHT, b"\x01").describe(),
                         "flashlight/set (1 B payload)")


class MusicStatusTests(unittest.TestCase):
    def test_layout(self) -> None:
        payload = bytes([1]) + struct.pack(">II", 30, 120) + bytes([2])
        st = M.MusicStatus.decode(payload)
        self.assertTrue(st.playing)
        self.assertEqual((st.current, st.total, st.device), (30, 120, 2))
        self.assertAlmostEqual(st.progress, 0.25)

    def test_encode_roundtrip(self) -> None:
        st = M.MusicStatus(playing=False, current=5, total=60, device=1)
        self.assertEqual(M.MusicStatus.decode(st.encode()), st)

    def test_empty_payload(self) -> None:
        with self.assertRaises(ValueError):
            M.MusicStatus.decode(b"")

    def test_short_payload_is_tolerated(self) -> None:
        st = M.MusicStatus.decode(bytes([1]))
        self.assertEqual((st.current, st.total, st.device), (0, 0, 0))

    def test_describe(self) -> None:
        self.assertEqual(M.MusicStatus(1, 30, 120, 2).describe(), "playing 30s/120s dev2")


class MusicNameTests(unittest.TestCase):
    def test_utf16_roundtrip(self) -> None:
        nm = M.MusicName(index=7, encoding=0, name="Song Ünïcode")
        back = M.MusicName.decode(nm.encode())
        self.assertEqual(back, nm)
        self.assertEqual(back.index, 7)

    def test_gbk_roundtrip(self) -> None:
        nm = M.MusicName(index=1, encoding=1, name="歌曲")
        self.assertEqual(M.MusicName.decode(nm.encode()), nm)

    def test_short_payload(self) -> None:
        with self.assertRaises(ValueError):
            M.MusicName.decode(b"\x00\x01")

    def test_empty_name(self) -> None:
        self.assertEqual(M.MusicName.decode(struct.pack(">I", 0) + b"\x00").name, "")


class Id3Tests(unittest.TestCase):
    def attrs(self):
        return [
            Attr(M.ID3_TITLE, "Title".encode()),
            Attr(M.ID3_ARTIST, "Artist".encode()),
            Attr(M.ID3_ALBUM, "Album".encode()),
            Attr(M.ID3_TOTAL_TIME, struct.pack(">H", 120)),
            Attr(M.ID3_PLAY_STATUS, b"\x01"),
            Attr(M.ID3_CURRENT_TIME, struct.pack(">I", 65000)),
            Attr(3, b"\x05"),
        ]

    def test_parse(self) -> None:
        info = M.parse_id3(self.attrs())
        self.assertEqual((info.title, info.artist, info.album), ("Title", "Artist", "Album"))
        self.assertEqual((info.total_time, info.current_time, info.playing), (120, 65, True))
        self.assertEqual(info.extra, {3: b"\x05"})

    def test_no_extra(self) -> None:
        self.assertIsNone(M.parse_id3([Attr(0, b"T")]).extra)

    def test_empty_strings_become_none(self) -> None:
        self.assertIsNone(M.parse_id3([Attr(M.ID3_TITLE, b"\x00")]).title)

    def test_describe(self) -> None:
        self.assertIn("Artist – Title", M.parse_id3(self.attrs()).describe())

    def test_music_helpers(self) -> None:
        attrs = [Attr(M.MUSIC_STATUS_ATTR, bytes([1]) + struct.pack(">II", 1, 2)),
                 Attr(M.MUSIC_NAME_ATTR, struct.pack(">I", 0) + b"\x00" + "x".encode("utf-16le")),
                 Attr(M.MUSIC_PLAY_MODE_ATTR, b"\x03")]
        self.assertTrue(M.parse_music_status(attrs).playing)
        self.assertEqual(M.parse_music_name(attrs).name, "x")
        self.assertEqual(M.parse_play_mode(attrs), 3)
        self.assertEqual(M.PLAY_MODES[3], "random")
        self.assertIsNone(M.parse_music_name([]))


if __name__ == "__main__":
    unittest.main()
