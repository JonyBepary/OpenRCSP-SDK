"""Unit tests for QCY JL_NEW (0xFF CMD_CUSTOM tunnel) codec."""

from __future__ import annotations

import unittest

from openrcsp_sdk import protocol as P
from openrcsp_sdk import qcy_jl_new as Q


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
        self.assertEqual(push_frame.opcode, P.CMD_CUSTOM)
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
        self.assertEqual(Q.QcyAncSetting.from_name("off").to_state_changes(), {"AncMode": 0, "AncLevel": 0, "AncMax": 0})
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


if __name__ == "__main__":
    unittest.main()
