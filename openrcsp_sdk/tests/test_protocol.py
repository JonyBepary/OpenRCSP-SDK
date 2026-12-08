"""Protocol self-tests — no hardware, no BLE stack needed.

    cd /home/jony/earbud && python3 -m unittest discover -s openrcsp/tests -v
"""

from __future__ import annotations

import unittest

from openrcsp_sdk import eq as eqmod
from openrcsp_sdk.protocol import (
    ATTR_EQ,
    CMD_FUNCTION,
    CMD_GET_SYS_INFO,
    CMD_SET_SYS_INFO,
    END_FLAG,
    FUNC_MUSIC,
    FUNC_PUBLIC,
    Attr,
    EqPreset,
    EqValue,
    FrameDecoder,
    VoiceMode,
    decode_attrs,
    decode_frame,
    encode_command,
    get_sysinfo_payload,
    mask_for,
    parse_ltv,
    set_sysinfo_payload,
)


class FrameTests(unittest.TestCase):
    def test_get_eq_request_matches_captured_layout(self) -> None:
        # REPORT.md example: read EQ (mask 1<<4), sn 0x2A
        raw = encode_command(CMD_GET_SYS_INFO, get_sysinfo_payload(FUNC_PUBLIC, 1 << ATTR_EQ), sn=0x2A)
        self.assertEqual(raw.hex().upper(), "FEDCBAC0070006" + "2A" + "FF00000010" + "EF")
        self.assertEqual(len(raw), 6 + 8)
        frame = decode_frame(raw)
        self.assertTrue(frame.is_command)
        self.assertTrue(frame.has_response)
        self.assertEqual(frame.opcode, CMD_GET_SYS_INFO)
        self.assertEqual(frame.sn, 0x2A)
        self.assertEqual(frame.payload, bytes([FUNC_PUBLIC]) + (1 << ATTR_EQ).to_bytes(4, "big"))

    def test_set_eq_request_roundtrip(self) -> None:
        value = EqValue(mode=3, dynamic=False, gains=[0, 8, 8, 4, 0, 0, 0, 0, 2, 2])
        payload = set_sysinfo_payload(FUNC_PUBLIC, [Attr(ATTR_EQ, value.encode())])
        raw = encode_command(CMD_SET_SYS_INFO, payload, sn=0x2B)
        frame = decode_frame(raw)
        self.assertEqual(frame.payload[1], 0x0C)  # attr length byte
        self.assertEqual(frame.payload[2], ATTR_EQ)
        attrs = decode_attrs(frame.payload[1:])
        self.assertEqual(len(attrs), 1)
        self.assertEqual(EqValue.decode(attrs[0].data).gains, value.gains)
        self.assertEqual(len(raw), len(payload) + 1 + 8)

    def test_end_flag_present(self) -> None:
        self.assertEqual(encode_command(CMD_GET_SYS_INFO, b"\xFF", sn=1)[-1], END_FLAG)

    def test_response_decode(self) -> None:
        raw = bytes.fromhex("FEDCBA00070003" + "00" + "2A" + "FF" + "EF")
        frame = decode_frame(raw)
        self.assertFalse(frame.is_command)
        self.assertEqual(frame.status, 0)
        self.assertEqual(frame.sn, 0x2A)
        self.assertEqual(frame.payload, b"\xFF")

    def test_incremental_decoder_chunks(self) -> None:
        one = encode_command(CMD_FUNCTION, bytes([FUNC_MUSIC, 5]), sn=1)
        two = bytes.fromhex("FEDCBA000800020100EF")
        dec = FrameDecoder()
        self.assertEqual(dec.feed(one[:4]), [])
        out = dec.feed(one[4:] + two)
        self.assertEqual(len(out), 2)
        self.assertTrue(out[0].is_command)
        self.assertFalse(out[1].is_command)

    def test_decoder_resyncs_on_garbage(self) -> None:
        dec = FrameDecoder()
        out = dec.feed(b"\x00\x01\x02" + encode_command(CMD_GET_SYS_INFO, b"\xff", sn=2))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].sn, 2)


class AttrTests(unittest.TestCase):
    def test_attr_tlv(self) -> None:
        attr = Attr(4, bytes(range(11)))
        raw = attr.encode()
        self.assertEqual(raw[0], 12)      # length byte counts the type byte
        self.assertEqual(raw[1], 4)
        again, used = Attr.decode_one(raw)
        self.assertEqual(used, len(raw))
        self.assertEqual(again.data, bytes(range(11)))

    def test_ltv(self) -> None:
        # [len=3][type=13(MTU)][0x01 0x20 = 288] + [len=1][type=11(authKey, empty)]
        payload = bytes([3, 13, 0x01, 0x20, 1, 11])
        ltv = parse_ltv(payload)
        self.assertEqual([a.type for a in ltv], [13, 11])
        self.assertEqual(ltv[0].data, b"\x01\x20")
        self.assertEqual(ltv[1].data, b"")


class EqTests(unittest.TestCase):
    def test_static_value(self) -> None:
        v = EqValue(mode=3, dynamic=False, gains=[-12, -1, 0, 1, 12, 5, 4, 3, 2, 1])
        raw = v.encode()
        self.assertEqual(len(raw), 11)
        self.assertEqual(raw[0], 3)
        back = EqValue.decode(raw)
        self.assertEqual(back.gains, v.gains)
        self.assertFalse(back.dynamic)

    def test_dynamic_value(self) -> None:
        v = EqValue(mode=6, dynamic=True, gains=[2, -2, 4])
        raw = v.encode()
        self.assertEqual(raw[0], 6 | 0x80)
        self.assertEqual(raw[1], 3)
        back = EqValue.decode(raw)
        self.assertTrue(back.dynamic)
        self.assertEqual(back.mode, 6)
        self.assertEqual(back.gains, [2, -2, 4])

    def test_preset_parse(self) -> None:
        freqs = [31, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
        body = bytearray([len(freqs)])
        for f in freqs:
            body += f.to_bytes(2, "big")
        body += bytes([0]) + bytes([0] * 10)          # standard
        body += bytes([1]) + bytes([0, 8, 8, 4, 0, 0, 0, 0, 2, 2])  # rock-ish
        preset = EqPreset.decode(bytes(body))
        self.assertEqual(preset.number, 10)
        self.assertEqual(preset.freqs, freqs)
        self.assertEqual(len(preset.entries), 2)
        self.assertEqual(preset.entries[1].gains, [0, 8, 8, 4, 0, 0, 0, 0, 2, 2])

    def test_preset_table_shape(self) -> None:
        self.assertEqual(len(eqmod.PRESETS), 10)
        for mode, (name, gains) in eqmod.PRESETS.items():
            self.assertEqual(len(gains), eqmod.EQ_BANDS, f"preset {mode} {name}")
            for g in gains:
                self.assertGreaterEqual(g, eqmod.GAIN_MIN_DB)
                self.assertLessEqual(g, eqmod.GAIN_MAX_DB)

    def test_clamp(self) -> None:
        self.assertEqual(eqmod.clamp_gain(-99), -12)
        self.assertEqual(eqmod.clamp_gain(99), 12)
        self.assertEqual(eqmod.clamp_gain(3.4), 3)

    def test_flat_curve_is_zero(self) -> None:
        curve = eqmod.curve_db([0] * 10, fs=48000.0)
        self.assertAlmostEqual(max(abs(db) for _, db in curve), 0.0, places=6)

    def test_boost_curve_peaks_near_band(self) -> None:
        gains = [0] * 10
        gains[5] = 12  # 1 kHz band
        curve = eqmod.curve_db(gains, fs=48000.0)
        peak_f, peak_db = max(curve, key=lambda p: p[1])
        self.assertGreater(peak_db, 11.0)
        self.assertLess(abs(peak_f - 1000.0) / 1000.0, 0.25)

    def test_exporters_contain_all_bands(self) -> None:
        gains = eqmod.preset_gains(1)
        self.assertEqual(eqmod.export_camilladsp(gains).count("type: Biquad"), 10)
        self.assertEqual(eqmod.export_pipewire(gains).count("bq_peaking"), 10)
        self.assertEqual(len(eqmod.as_req_text(gains).strip().splitlines()), 10)


class VoiceModeTests(unittest.TestCase):
    def test_voice_mode_roundtrip(self) -> None:
        vm = VoiceMode(mode=1, left_max=5, right_max=5, left_cur=2, right_cur=3)
        back = VoiceMode.decode(vm.encode())
        self.assertEqual(back, vm)

    def test_bad_length(self) -> None:
        with self.assertRaises(ValueError):
            VoiceMode.decode(b"\x00" * 8)


if __name__ == "__main__":
    unittest.main()
