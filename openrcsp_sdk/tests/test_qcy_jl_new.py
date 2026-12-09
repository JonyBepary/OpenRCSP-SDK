"""Unit tests for QCY JL_NEW (0xFF CMD_EXTRA_CUSTOM tunnel) codec."""

from __future__ import annotations

import unittest

from openrcsp_sdk import dialect as D
from openrcsp_sdk import eq as E
from openrcsp_sdk import protocol as P
from openrcsp_sdk import qcy_jl_new as Q
from openrcsp_sdk import state as S


class QcyJlNewTests(unittest.TestCase):
    def test_vid_pid_detection(self) -> None:
        vid, pid = Q.parse_vid_pid(bytes.fromhex("1c528079"))
        self.assertEqual(vid, Q.QCY_VID)
        self.assertEqual(pid, 0x8079)
        self.assertTrue(Q.is_qcy_jl_new_pid(pid))
        self.assertFalse(Q.is_qcy_jl_new_pid(0x000A))

    def test_tunnel_frame_roundtrip_and_push_decode(self) -> None:
        req_raw = Q.encode_read_frame(Q.QCY_CMD_BATTERY, sn=5)
        self.assertEqual(req_raw.hex(), "fedcbac0ff000405fe012fef")

        push_raw = bytes.fromhex("fedcba80ff00060c1703010302ef")
        push_frame = P.decode_frame(push_raw)
        self.assertTrue(push_frame.is_command)
        self.assertFalse(push_frame.has_response)
        self.assertEqual(push_frame.opcode, P.CMD_EXTRA_CUSTOM)
        cmd_id, params = Q.decode_item(push_frame.payload)
        self.assertEqual(cmd_id, Q.QCY_CMD_ANC)
        anc = Q.QcyAncSetting.decode(params)
        self.assertEqual(anc.mode_name, "anc")
        self.assertEqual(anc.scene_name, "indoor")
        self.assertEqual(anc.strength, 2)
        self.assertEqual(anc.to_state_changes(), {"AncMode": 1, "AncLevel": 2, "AncMax": 2})

    def test_forbidden_commands_rejected(self) -> None:
        for cid in (0x01, 0x02, 0x03, 0x18):
            with self.assertRaises(ValueError):
                Q.encode_write_payload(cid, b"\x00")

    def test_anc_modes_and_state_mapping(self) -> None:
        self.assertEqual(Q.QcyAncSetting.from_name("off").encode().hex(), "020000")
        self.assertEqual(Q.QcyAncSetting.from_name("off").to_state_changes(), {"AncMode": 0, "AncLevel": 0, "AncMax": 2})
        self.assertEqual(Q.QcyAncSetting.from_name("transparency").encode().hex(), "030104")
        self.assertEqual(
            Q.QcyAncSetting.from_name("transparency").to_state_changes(),
            {"AncMode": 2, "AncLevel": 4, "AncMax": 7},
        )
        self.assertEqual(Q.QcyAncSetting.from_name("adaptive", strength=2).encode().hex(), "010500")
        self.assertEqual(Q.QcyAncSetting.from_name("indoor", strength=1).encode().hex(), "010301")

    def test_eq_v2_preset_and_custom(self) -> None:
        default_hex = (
            "01aefc18006cfd9600042b00c8004800029600c8fb4f0002c7019600500002"
            "b80bf401640002e015d4fe96000260225802960002bc3490016e0003"
        )
        eq = Q.QcyEqV2.decode(bytes.fromhex(default_hex))
        self.assertEqual(eq.eq_id, 1)
        self.assertEqual(eq.master_db, -8.5)
        self.assertEqual(len(eq.bands), 8)
        self.assertEqual(Q.QCY_N20_PRO_PRESETS["default"].encode().hex(), default_hex)

        custom = Q.QcyEqV2.custom([10.0, 2.0, 0.0, -1.0, -9.0, 0.0, 1.0, 2.0, 3.0, 0.0])
        decoded_custom = Q.QcyEqV2.decode(custom.encode())
        self.assertEqual(decoded_custom.eq_id, Q.EQ_CUSTOM_ID)
        self.assertEqual(decoded_custom.master_db, -8.0)
        self.assertEqual(len(decoded_custom.bands), 10)
        self.assertEqual(decoded_custom.bands[0].gain_db, 8.0)
        self.assertEqual(decoded_custom.bands[4].gain_db, -8.0)

    def test_switches_battery_firmware_and_auto_off(self) -> None:
        self.assertEqual(Q.encode_zero_off(False), b"\x00")
        self.assertFalse(Q.decode_zero_off(b"\x00"))
        self.assertEqual(Q.encode_two_off(False), b"\x02")
        self.assertFalse(Q.decode_two_off(b"\x02"))
        self.assertEqual(Q.decode_firmware(bytes.fromhex("02020b")), "2.2.11")
        self.assertEqual(Q.decode_tone_volume(bytes.fromhex("0508")), (5, 8))
        self.assertEqual(Q.encode_tone_volume(99, max_vol=8).hex(), "08")
        self.assertEqual(Q.decode_auto_off(bytes.fromhex("ffff0000")), 0)
        self.assertEqual(Q.decode_auto_off(Q.encode_auto_off(30)), 30)
        self.assertEqual(
            Q.decode_battery(bytes.fromhex("646400")),
            {
                "LeftBattery": 100,
                "LeftCharging": False,
                "RightBattery": 100,
                "RightCharging": False,
                "CaseBattery": 0,
                "CaseCharging": False,
                "Battery": 100,
                "Charging": False,
            },
        )


class QcyJlNewDialectTests(unittest.TestCase):
    def test_auto_registration_and_matching(self) -> None:
        self.assertIn(Q.QcyJlNewDialect, D.registered_dialects())

        d_ltv = D.select_dialect({P.LTV_VID_AND_PID: bytes.fromhex("1c528079")})
        self.assertIsInstance(d_ltv, Q.QcyJlNewDialect)
        self.assertEqual(d_ltv.name, "qcy-jl-new")
        self.assertFalse(d_ltv.capabilities.requires_rcsp_auth)
        self.assertEqual(d_ltv.capabilities.rfcomm_channel, 1)
        self.assertEqual(d_ltv.capabilities.eq_bands, 10)
        self.assertTrue(d_ltv.capabilities.has_ldac)
        self.assertTrue(d_ltv.capabilities.has_multipoint)
        self.assertEqual(
            d_ltv.capabilities.anc_scenes,
            ("noisy", "commuting", "indoor", "anti_wind", "adaptive"),
        )

        d_modalias = D.select_dialect({}, modalias="bluetooth:v521Cp8079d0200")
        self.assertIsInstance(d_modalias, Q.QcyJlNewDialect)

        self.assertIsInstance(D.select_dialect({}), D.DefaultRcspDialect)
        self.assertIsInstance(
            D.select_dialect({P.LTV_VID_AND_PID: b"\x1c\x52"}), D.DefaultRcspDialect
        )
        self.assertIsInstance(
            D.select_dialect({P.LTV_VID_AND_PID: bytes.fromhex("d605000a")}),
            D.DefaultRcspDialect,
        )
        self.assertIsInstance(
            D.select_dialect({P.LTV_VID_AND_PID: bytes.fromhex("1c52000a")}),
            D.DefaultRcspDialect,
        )

    def test_refresh_and_ensure_anc_requests(self) -> None:
        dialect = Q.QcyJlNewDialect()
        st = S.DeviceState()
        reqs = dialect.build_refresh_requests(st)
        self.assertEqual(len(reqs), 4)
        self.assertTrue(all(r.opcode == P.CMD_EXTRA_CUSTOM for r in reqs))
        self.assertEqual(
            [r.payload for r in reqs],
            [
                bytes.fromhex("fe012f"),
                bytes.fromhex("fe0117"),
                bytes.fromhex("fe0122"),
                bytes.fromhex("fe011d"),
            ],
        )

        ensure_reqs = dialect.build_ensure_anc_requests(st)
        self.assertEqual(len(ensure_reqs), 1)
        self.assertEqual(ensure_reqs[0].payload, bytes.fromhex("fe0117"))

        self.assertEqual(dialect.build_ensure_anc_requests(S.DeviceState(anc_max=2)), [])

    def test_decode_response_and_push_normalized_keys(self) -> None:
        dialect = Q.QcyJlNewDialect()
        st = S.DeviceState()

        # Battery (0x2F)
        bat_changes = dialect.decode_response(
            P.CMD_EXTRA_CUSTOM, bytes.fromhex("2f0355d0be"), st
        )
        self.assertEqual(
            bat_changes,
            {
                "LeftBattery": 85,
                "LeftCharging": False,
                "RightBattery": 80,
                "RightCharging": True,
                "CaseBattery": 62,
                "CaseCharging": True,
                "Battery": 80,
                "Charging": True,
            },
        )

        # ANC response + push (0x17)
        anc_changes = dialect.decode_response(
            P.CMD_EXTRA_CUSTOM, bytes.fromhex("1703010101"), st
        )
        self.assertEqual(anc_changes, {"AncMode": 1, "AncLevel": 1, "AncMax": 2})

        push_frame = P.decode_frame(bytes.fromhex("fedcba80ff00060c1703010302ef"))
        self.assertEqual(
            dialect.decode_push(push_frame, st),
            {"AncMode": 1, "AncLevel": 2, "AncMax": 2},
        )

        # EQ v2 (0x22) emits int lists for D-Bus an/aq
        default_eq = Q.QCY_N20_PRO_PRESETS["default"].encode()
        eq_changes = dialect.decode_response(
            P.CMD_EXTRA_CUSTOM, bytes([0x22, len(default_eq)]) + default_eq, st
        )
        self.assertEqual(eq_changes["EqPreset"], 0)
        self.assertIsInstance(eq_changes["EqGains"], list)
        self.assertIsInstance(eq_changes["EqFreqs"], list)
        self.assertTrue(all(isinstance(x, int) for x in eq_changes["EqGains"]))
        self.assertTrue(all(isinstance(x, int) for x in eq_changes["EqFreqs"]))
        self.assertEqual(eq_changes["EqGains"], [-7, 2, -11, 2, 5, -3, 6, 4])
        self.assertEqual(eq_changes["EqFreqs"], [24, 43, 150, 455, 3000, 5600, 8800, 13500])

        custom_eq = Q.QcyEqV2.custom([1.4, -2.6, 0, 0, 0, 0, 0, 0, 0, 8.0]).encode()
        custom_changes = dialect.decode_response(
            P.CMD_EXTRA_CUSTOM, bytes([0x22, len(custom_eq)]) + custom_eq, st
        )
        self.assertEqual(custom_changes["EqPreset"], 9)
        self.assertEqual(custom_changes["EqGains"][0], 1)
        self.assertEqual(custom_changes["EqGains"][1], -3)
        self.assertEqual(custom_changes["EqGains"][9], 8)
        self.assertEqual(custom_changes["EqFreqs"], list(Q.EQ_CUSTOM_FREQS))

        # Prompt tone volume (0x1D)
        vol_changes = dialect.decode_response(P.CMD_EXTRA_CUSTOM, bytes.fromhex("1d02050a"), st)
        self.assertEqual(vol_changes, {"Volume": 5})

        # ADV 0xC1 / 0xC2 fallback still decoded
        adv_info_changes = dialect.decode_response(
            P.CMD_GET_ADV_INFO, bytes.fromhex("0400605e00"), st
        )
        self.assertEqual(adv_info_changes["LeftBattery"], 96)
        self.assertEqual(adv_info_changes["RightBattery"], 94)

        adv_push = P.Frame(
            opcode=P.CMD_NOTIFY_ADV_INFO,
            is_command=True,
            has_response=False,
            sn=2,
            payload=bytes.fromhex("05d680c0e00d2200112233445502605e0065"),
        )
        adv_push_changes = dialect.decode_push(adv_push, st)
        self.assertEqual(adv_push_changes["LeftBattery"], 96)

        # Safe handling for empty write acks, unknown opcodes/items, malformed payloads
        self.assertEqual(dialect.decode_response(P.CMD_EXTRA_CUSTOM, b"", st), {})
        self.assertEqual(dialect.decode_response(P.CMD_EXTRA_CUSTOM, b"\x99\x01\x00", st), {})
        self.assertEqual(dialect.decode_response(P.CMD_EXTRA_CUSTOM, b"\x17\x01\x01", st), {})
        self.assertEqual(dialect.decode_response(P.CMD_GET_SYS_INFO, b"\xff", st), {})
        self.assertEqual(
            dialect.decode_push(
                P.Frame(P.CMD_GET_TARGET_INFO, is_command=True, has_response=False), st
            ),
            {},
        )

    def test_build_set_anc_preserves_scene_and_strength(self) -> None:
        dialect = Q.QcyJlNewDialect()
        st = S.DeviceState(anc_mode=1, anc_level=1, anc_max=2)

        # Observe noisy scene (0x01) level 1
        dialect.decode_response(P.CMD_EXTRA_CUSTOM, bytes.fromhex("1703010101"), st)

        off_reqs = dialect.build_set_anc(0, 0, st)
        self.assertEqual(off_reqs[0].opcode, P.CMD_EXTRA_CUSTOM)
        self.assertEqual(off_reqs[0].payload, bytes.fromhex("1703020000"))

        # Off -> ANC toggle (level=None) restores remembered noisy + strength 1
        on_reqs = dialect.build_set_anc(1, None, S.DeviceState(anc_mode=0, anc_level=0, anc_max=2))
        self.assertEqual(on_reqs[0].payload, bytes.fromhex("1703010101"))

        # Explicit level clamping
        hi_reqs = dialect.build_set_anc(1, 99, st)
        self.assertEqual(hi_reqs[0].payload, bytes.fromhex("1703010102"))

        # Transparency default (4) and explicit
        tr_def = dialect.build_set_anc(2, None, st)
        self.assertEqual(tr_def[0].payload, bytes.fromhex("1703030104"))
        tr_max = dialect.build_set_anc(2, 99, st)
        self.assertEqual(tr_max[0].payload, bytes.fromhex("1703030107"))

        # Adaptive scene (0x05) has no strength; explicit strength > 0 switches to indoor (0x03)
        dialect.decode_response(P.CMD_EXTRA_CUSTOM, bytes.fromhex("1703010500"), st)
        adapt_none = dialect.build_set_anc(1, None, S.DeviceState(anc_mode=0, anc_level=0, anc_max=0))
        self.assertEqual(adapt_none[0].payload, bytes.fromhex("1703010500"))
        adapt_lvl = dialect.build_set_anc(1, 2, st)
        self.assertEqual(adapt_lvl[0].payload, bytes.fromhex("1703010302"))

        with self.assertRaises(ValueError):
            dialect.build_set_anc(99, 0, st)

    def test_build_set_eq_and_volume(self) -> None:
        dialect = Q.QcyJlNewDialect()
        st = S.DeviceState(eq_gains=[1, 0, -1, 0, 2, 0, 0, 0, 0, 3])

        # Native preset 0 -> default (id 1), 1 -> classic (id 6)
        r0 = dialect.build_set_eq_preset(0, st)
        self.assertEqual(r0[0].opcode, P.CMD_EXTRA_CUSTOM)
        self.assertEqual(
            Q.decode_item(r0[0].payload),
            (Q.QCY_CMD_EQ_V2, Q.QCY_N20_PRO_PRESETS["default"].encode()),
        )
        r1 = dialect.build_set_eq_preset(1, st)
        self.assertEqual(
            Q.decode_item(r1[0].payload),
            (Q.QCY_CMD_EQ_V2, Q.QCY_N20_PRO_PRESETS["classic"].encode()),
        )

        # OpenRCSP GUI preset 4 (Jazz) maps cleanly via 10-band custom curve
        r4 = dialect.build_set_eq_preset(4, st)
        cid4, params4 = Q.decode_item(r4[0].payload)
        self.assertEqual(cid4, Q.QCY_CMD_EQ_V2)
        eq4 = Q.QcyEqV2.decode(params4)
        self.assertEqual(eq4.eq_id, Q.EQ_CUSTOM_ID)
        self.assertEqual([int(b.gain_db) for b in eq4.bands], E.preset_gains(4))

        # Preset 9 uses state.eq_gains
        r9 = dialect.build_set_eq_preset(9, st)
        _, params9 = Q.decode_item(r9[0].payload)
        self.assertEqual([int(b.gain_db) for b in Q.QcyEqV2.decode(params9).bands], st.eq_gains)

        # Native QCY preset IDs 10 (spatial) / 13 (game)
        r10 = dialect.build_set_eq_preset(10, st)
        self.assertEqual(
            Q.decode_item(r10[0].payload),
            (Q.QCY_CMD_EQ_V2, Q.QCY_N20_PRO_PRESETS["spatial"].encode()),
        )

        with self.assertRaises(KeyError):
            dialect.build_set_eq_preset(42, st)

        # Custom gains clamped to -8..+8 dB
        rg = dialect.build_set_eq_gains([12, -12, 0, 1, 2, 3, -3, 4, -4, 5], st)
        _, paramsg = Q.decode_item(rg[0].payload)
        eqg = Q.QcyEqV2.decode(paramsg)
        self.assertEqual(eqg.eq_id, Q.EQ_CUSTOM_ID)
        self.assertEqual([int(b.gain_db) for b in eqg.bands], [8, -8, 0, 1, 2, 3, -3, 4, -4, 5])

        # Volume respects discovered tone max_vol (defaults to 8)
        dialect.decode_response(P.CMD_EXTRA_CUSTOM, bytes.fromhex("1d02050a"), st)
        rv = dialect.build_set_volume(15, st)
        self.assertEqual(rv[0].opcode, P.CMD_EXTRA_CUSTOM)
        self.assertEqual(rv[0].payload, bytes.fromhex("1d010a"))


if __name__ == "__main__":
    unittest.main()
