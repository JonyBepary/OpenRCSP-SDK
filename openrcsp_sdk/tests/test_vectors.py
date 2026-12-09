"""Validate language-agnostic golden vectors in spec/test_vectors.json."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from openrcsp_sdk import dialect as D
from openrcsp_sdk import jieli_auth as A
from openrcsp_sdk import protocol as P
from openrcsp_sdk import qcy_jl_new as Q
from openrcsp_sdk import rfcomm_l2cap as R
from openrcsp_sdk import state as S

VECTORS_PATH = Path(__file__).resolve().parents[2] / "spec" / "test_vectors.json"


class GoldenVectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.data = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))

    def test_frames_roundtrip(self) -> None:
        for vec in self.data["frames"]:
            with self.subTest(name=vec["name"]):
                raw = bytes.fromhex(vec["frame_hex"])
                frame = P.decode_frame(raw)
                self.assertEqual(frame.is_command, vec["is_command"])
                self.assertEqual(frame.opcode, int(vec["opcode"], 16))
                self.assertEqual(frame.sn, vec["sn"])
                self.assertEqual(frame.payload.hex(), vec["payload_hex"])
                if "status" in vec:
                    self.assertEqual(frame.status, vec["status"])
                if "xm_opcode" in vec:
                    self.assertEqual(frame.xm_opcode, vec["xm_opcode"])
                self.assertEqual(frame.encode().hex(), vec["frame_hex"])

    def test_stream_reassembly(self) -> None:
        for vec in self.data["stream_reassembly"]:
            with self.subTest(name=vec["name"]):
                dec = P.FrameDecoder()
                out = []
                for chunk in vec["chunks_hex"]:
                    out.extend(f.encode().hex() for f in dec.feed(bytes.fromhex(chunk)))
                self.assertEqual(out, vec["expected_frames_hex"])

    def test_rcsp_auth_vectors(self) -> None:
        auth = self.data["rcsp_auth"]
        self.assertEqual(A.AUTH_KEY.hex(), auth["auth_key_hex"])
        self.assertEqual(A.AUTH_ADDR.hex(), auth["auth_addr_hex"])
        self.assertEqual(A.RESET_AUTH.hex(), auth["reset_auth_hex"])
        self.assertEqual(A.PASS.hex(), auth["pass_hex"])
        for vec in auth["vectors"]:
            with self.subTest(challenge=vec["challenge_hex"]):
                got = A.jieli_auth(bytes.fromhex(vec["challenge_hex"])).hex()
                self.assertEqual(got, vec["response_hex"])

    def test_voice_modes(self) -> None:
        for vec in self.data["voice_modes"]:
            with self.subTest(name=vec["name"]):
                vm = P.VoiceMode.decode(bytes.fromhex(vec["hex"]))
                self.assertEqual(vm.mode, vec["mode"])
                self.assertEqual(vm.left_max, vec["left_max"])
                self.assertEqual(vm.right_max, vec["right_max"])
                self.assertEqual(vm.left_cur, vec["left_cur"])
                self.assertEqual(vm.right_cur, vec["right_cur"])
                self.assertEqual(vm.encode().hex(), vec["hex"])

    def test_eq_values_and_preset(self) -> None:
        for vec in self.data["eq_values"]:
            with self.subTest(name=vec["name"]):
                ev = P.EqValue.decode(bytes.fromhex(vec["hex"]))
                self.assertEqual(ev.mode, vec["mode"])
                self.assertEqual(ev.dynamic, vec["dynamic"])
                self.assertEqual(list(ev.gains), vec["gains"])
                self.assertEqual(ev.encode().hex(), vec["hex"])

        ep_vec = self.data["eq_preset"]
        ep = P.EqPreset.decode(bytes.fromhex(ep_vec["hex"]))
        self.assertEqual(list(ep.freqs), ep_vec["expected_freqs"])
        self.assertEqual(len(ep.entries), len(ep_vec["expected_presets"]))

    def test_adv_pushes(self) -> None:
        for vec in self.data["adv_pushes"]:
            with self.subTest(name=vec["name"]):
                self.assertEqual(S.parse_adv_push(bytes.fromhex(vec["hex"])), vec["expected"])
        for vec in self.data.get("adv_info", []):
            with self.subTest(name=vec["name"]):
                self.assertEqual(S.parse_adv_info(bytes.fromhex(vec["hex"])), vec["expected"])

    def test_rfcomm_l2cap_vectors(self) -> None:
        rf = self.data["rfcomm_l2cap"]
        for vec in rf["crc8"]:
            got = f"{R.crc8(bytes.fromhex(vec['data_hex'])):02x}"
            self.assertEqual(got, vec["fcs_hex"])
        link = R.L2capRfcomm("00:11:22:33:44:55")
        self.assertEqual(link._parse_uih(bytes.fromhex(rf["uih_without_credit_hex"])), b"\xfe\xdc\xba\xef")
        self.assertEqual(link._parse_uih(bytes.fromhex(rf["uih_with_credit_hex"])), b"\xfe\xdc\xba\xef")
        self.assertEqual(link.tx_credits, 7)

    def test_qcy_jl_new_vectors(self) -> None:
        q = self.data["qcy_jl_new"]
        self.assertEqual(Q.encode_read_frame(Q.QCY_CMD_BATTERY, sn=5).hex(), q["read_frame_hex"])
        self.assertEqual(
            Q.encode_write_frame(Q.QCY_CMD_ANC, bytes.fromhex("010302"), sn=2).hex(),
            q["write_anc_frame_hex"],
        )
        push_frame = P.decode_frame(bytes.fromhex(q["push_anc_frame_hex"]))
        cmd_id, params = Q.decode_item(push_frame.payload)
        self.assertEqual(cmd_id, Q.QCY_CMD_ANC)
        self.assertEqual(params.hex(), "010302")

        vp = q["target_vid_pid"]
        vid, pid = Q.parse_vid_pid(bytes.fromhex(vp["hex"]))
        self.assertEqual(vid, vp["vid"])
        self.assertEqual(pid, vp["pid"])
        self.assertEqual(Q.is_qcy_jl_new_pid(pid), vp["is_qcy_jl_new"])

        for vec in q["anc_modes"]:
            with self.subTest(name=vec["name"]):
                anc = Q.QcyAncSetting.decode(bytes.fromhex(vec["hex"]))
                self.assertEqual(anc.mode_name, vec["mode"])
                self.assertEqual(anc.scene_name, vec["scene"])
                self.assertEqual(anc.strength, vec["strength"])
                self.assertEqual(anc.encode().hex(), vec["hex"])

        eq_vec = q["eq_v2_default"]
        eq = Q.QcyEqV2.decode(bytes.fromhex(eq_vec["hex"]))
        self.assertEqual(eq.eq_id, eq_vec["eq_id"])
        self.assertEqual(eq.master_db, eq_vec["master_db"])
        self.assertEqual(len(eq.bands), eq_vec["band_count"])
        self.assertEqual(eq.encode().hex(), eq_vec["hex"])

        self.assertEqual(
            Q.decode_battery(bytes.fromhex(q["battery"]["hex"])),
            q["battery"]["expected"],
        )
        self.assertEqual(
            Q.decode_firmware(bytes.fromhex(q["firmware"]["hex"])),
            q["firmware"]["expected"],
        )

        tv = q["tone_volume"]
        self.assertEqual(Q.decode_tone_volume(bytes.fromhex(tv["hex"])), (tv["volume"], tv["max_volume"]))
        self.assertEqual(
            Q.encode_tone_volume(tv["volume"], max_vol=tv["max_volume"]).hex(),
            tv["write_hex"],
        )

        selected = D.select_dialect({P.LTV_VID_AND_PID: bytes.fromhex(vp["hex"])})
        self.assertIsInstance(selected, Q.QcyJlNewDialect)
        st = S.DeviceState()
        self.assertEqual(
            selected.decode_push(push_frame, st),
            {"AncMode": 1, "AncLevel": 2, "AncMax": 2},
        )
        self.assertEqual(
            selected.decode_response(
                P.CMD_CUSTOM,
                b"\x2f\x03" + bytes.fromhex(q["battery"]["hex"]),
                st,
            ),
            q["battery"]["expected"],
        )


if __name__ == "__main__":
    unittest.main()
