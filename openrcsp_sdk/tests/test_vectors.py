"""Validate language-agnostic golden vectors in spec/test_vectors.json."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from openrcsp_sdk import dialect as D
from openrcsp_sdk import jieli_auth as A
from openrcsp_sdk import protocol as P
from openrcsp_sdk import alarm as ALM
from openrcsp_sdk import attrs as ATT
from openrcsp_sdk import commands as CMD
from openrcsp_sdk import families as FAM
from openrcsp_sdk import fileops as FOP
from openrcsp_sdk import filetransfer as FT
from openrcsp_sdk import music as MUS
from openrcsp_sdk import settings as SET
from openrcsp_sdk import ota as OTA
from openrcsp_sdk import reference as REF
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

    def test_reference_tables(self) -> None:
        """The vendor snapshot (official JieLi SDKs) must match the module tables."""
        ref = self.data["reference"]
        self.assertEqual(ref["snapshot_version"], 1)
        self.assertEqual(ref["opcode_count"], len(REF.OPCODES))
        for hex_code, name in ref["opcodes"].items():
            with self.subTest(opcode=hex_code):
                self.assertEqual(REF.opcode_name(int(hex_code, 16)), name)
        for code, name in ref["ota_opcodes"].items():
            with self.subTest(ota=code):
                self.assertEqual(REF.OTA_OPCODES[int(code)], name)
        for code, name in ref["errors"].items():
            with self.subTest(error=code):
                self.assertEqual(REF.error_name(int(code)), name)
        for flag, name in ref["chip_flags"].items():
            with self.subTest(chip=flag):
                self.assertEqual(REF.chip_name(int(flag)), name)
        for value, name in ref["device_types"].items():
            with self.subTest(device_type=value):
                self.assertEqual(REF.device_type_name(int(value)), name)
        for code, flag in ref["project_codes"].items():
            with self.subTest(project_code=code):
                self.assertEqual(REF.chip_flag_from_project_code(code), flag)
        for group, size in ref["group_sizes"].items():
            with self.subTest(group=group):
                self.assertEqual(len(getattr(REF, group)), size)
        for local, vendor in ref["local_aliases"].items():
            with self.subTest(alias=local):
                self.assertEqual(REF.local_alias(local), vendor)

    def test_protocol_aliases_match_vendor_values(self) -> None:
        """Every vendor-canonical opcode name must exist in protocol with that value."""
        reverse_alias = {vendor: local for local, vendor in REF.LOCAL_ALIASES.items()}
        for name, value in REF.OPCODE_VALUES.items():
            local = reverse_alias.get(name, name)
            with self.subTest(name=name, local=local):
                self.assertTrue(hasattr(P, local), f"protocol.{local} missing")
                self.assertEqual(getattr(P, local), value)
        # historical names keep their values (backward compatibility)
        for local, vendor in REF.LOCAL_ALIASES.items():
            if hasattr(P, local) and vendor in REF.OPCODE_VALUES:
                with self.subTest(local=local):
                    self.assertEqual(getattr(P, local), REF.OPCODE_VALUES[vendor])

    def test_vendor_table_integrity(self) -> None:
        self.assertEqual(len(REF.OPCODES), len(set(REF.OPCODES.values())))
        self.assertEqual(len(REF.ERRORS), len(set(REF.ERRORS)))
        # the device under test: AC697x -> chip flag 4
        self.assertEqual(REF.chip_name(4), "JL_CHIP_FLAG_697X_TWS_HEADSET")
        # 0xFF is the app tunnel; 0xF0 is the vendor CMD_CUSTOM
        self.assertEqual(REF.opcode_name(0xFF), "CMD_EXTRA_CUSTOM")
        self.assertEqual(REF.opcode_name(0xF0), "CMD_CUSTOM")

    def test_adv_pushes(self) -> None:
        for vec in self.data["adv_pushes"]:
            with self.subTest(name=vec["name"]):
                self.assertEqual(S.parse_adv_push(bytes.fromhex(vec["hex"])), vec["expected"])
        for vec in self.data.get("adv_info", []):
            with self.subTest(name=vec["name"]):
                self.assertEqual(S.parse_adv_info(bytes.fromhex(vec["hex"])), vec["expected"])

    def test_ota_vectors(self) -> None:
        """OTA payload codecs + a full scripted device-driven update."""
        v = self.data["ota"]
        expected = {
            "get_file_offset": P.CMD_OTA_GET_FILE_OFFSET,
            "inquire": P.CMD_OTA_INQUIRE,
            "enter": P.CMD_OTA_ENTER_UPDATE_MODE,
            "exit": P.CMD_OTA_EXIT_UPDATE_MODE,
            "send_block": P.CMD_OTA_FW_BLOCK,
            "status": P.CMD_OTA_FW_STATUS,
            "reboot": P.CMD_REBOOT_DEVICE,
            "content_size": P.CMD_OTA_CONTENT_SIZE,
        }
        for name, opcode in v["opcodes"].items():
            with self.subTest(opcode=name):
                self.assertEqual(expected[name], opcode)

        off = OTA.parse_file_offset(bytes.fromhex(v["get_file_offset_response"]["payload_hex"]))
        self.assertEqual((off.offset, off.length),
                         (v["get_file_offset_response"]["offset"],
                          v["get_file_offset_response"]["length"]))
        blk = OTA.parse_block_request(bytes.fromhex(v["send_block_request"]["payload_hex"]))
        self.assertEqual((blk.offset, blk.length),
                         (v["send_block_request"]["offset"], v["send_block_request"]["length"]))
        done = OTA.parse_block_request(bytes.fromhex(v["send_block_complete"]["payload_hex"]))
        self.assertTrue(done.is_complete)
        cs = OTA.parse_content_size(bytes.fromhex(v["content_size"]["payload_hex"]))
        self.assertEqual((cs.size, cs.progress),
                         (v["content_size"]["size"], v["content_size"]["progress"]))
        self.assertEqual(OTA.encode_reboot().hex(), v["reboot_payload_hex"])
        self.assertEqual(OTA.parse_can_update(bytes.fromhex(v["inquire_response"]["payload_hex"])),
                         v["inquire_response"]["can_update"])
        for code, name in v["e2_errors"].items():
            self.assertEqual(OTA.OTA_INQUIRE_ERRORS[int(code)], name)
        for code, name in v["e6_errors"].items():
            self.assertEqual(OTA.OTA_STATUS_ERRORS[int(code)], name)

        # replay the recorded flow through the state machine
        fw = bytes.fromhex(v["flow"]["firmware_hex"])
        # protocol replay (no device): the write path needs the explicit opt-in
        sm = OTA.OtaStateMachine(OTA.UpdateFile(fw), allow_write=True)
        steps = list(v["flow"]["steps"])
        guard = 0
        while steps:
            guard += 1
            self.assertLess(guard, 100)
            step = steps.pop(0)
            opcode = int(step["opcode"], 16)
            payload = bytes.fromhex(step["payload_hex"])
            if step["dir"] == "device":
                if opcode == P.CMD_OTA_FW_BLOCK or opcode == P.CMD_OTA_CONTENT_SIZE:
                    reply = sm.on_device_request(P.Frame(
                        opcode=opcode, is_command=True, has_response=True,
                        sn=1, payload=payload))
                    if opcode == P.CMD_OTA_FW_BLOCK:
                        self.assertIsNotNone(reply)
                        self.assertEqual(reply.payload.hex(), steps[0]["payload_hex"])
                        steps.pop(0)          # the host reply that follows in the flow
                else:
                    sm.on_response(P.Frame(opcode=opcode, is_command=False,
                                           has_response=False, status=step.get("status", 0),
                                           sn=1, payload=payload))
            else:
                request = sm.next_request()
                self.assertIsNotNone(request, f"no request for step {step}")
                self.assertEqual(request.opcode, opcode)
                self.assertEqual(request.payload.hex(), step["payload_hex"])
        self.assertTrue(sm.done, f"phase={sm.progress.phase} err={sm.progress.last_error}")
        self.assertEqual(sm.progress.percent, 100)

    def test_feature_codec_vectors(self) -> None:
        """Light / key-settings / file-transfer payloads (Android + iOS verified)."""
        f = self.data["features"]

        light = CMD.LightState.decode(bytes.fromhex(f["light_colourful"]["payload_hex"]))
        for field, value in f["light_colourful"]["fields"].items():
            with self.subTest(field=field):
                self.assertEqual(getattr(light, field), value)
        self.assertEqual(light.encode().hex(), f["light_colourful"]["payload_hex"])

        scene = CMD.LightState.decode(bytes.fromhex(f["light_scene"]["payload_hex"]))
        for field, value in f["light_scene"]["fields"].items():
            with self.subTest(field=field):
                self.assertEqual(getattr(scene, field), value)
        self.assertEqual(CMD.SCENE_MODES[scene.scene_mode], "music-rhythm")

        keys = CMD.parse_key_settings(bytes.fromhex(f["key_settings"]["payload_hex"]))
        self.assertEqual([{"key": k.key, "action": k.action, "function": k.function}
                          for k in keys], f["key_settings"]["items"])
        self.assertEqual(CMD.encode_key_settings(keys).hex(),
                         f["key_settings"]["payload_hex"])
        for code, name in f["light_scene_names"].items():
            self.assertEqual(CMD.SCENE_MODES[int(code)], name)
        for code, name in f["key_functions"].items():
            self.assertEqual(CMD.KEY_FUNCTIONS[int(code)], name)

        start = CMD.FileTransferStart.decode(
            bytes.fromhex(f["file_transfer_start"]["payload_hex"]))
        self.assertEqual((start.flag, start.size, start.path),
                         (f["file_transfer_start"]["flag"], f["file_transfer_start"]["size"],
                          f["file_transfer_start"]["path"]))
        self.assertEqual(start.encode().hex(), f["file_transfer_start"]["payload_hex"])
        stop = CMD.FileTransferStop.decode(bytes.fromhex(f["file_transfer_stop"]["payload_hex"]))
        self.assertEqual(stop.reason, f["file_transfer_stop"]["reason"])

    def test_public_settings_vectors(self) -> None:
        v = self.data["public_settings"]
        msg = SET.PublicSetting.decode(bytes.fromhex(v["brightness_set"]["payload_hex"]))
        self.assertEqual((msg.version, msg.function, msg.func_version, msg.op),
                         (v["brightness_set"]["version"], v["brightness_set"]["function"],
                          v["brightness_set"]["func_version"], v["brightness_set"]["op"]))
        self.assertEqual(msg.payload.hex(), v["brightness_set"]["data_hex"])
        self.assertEqual(msg.encode().hex(), v["brightness_set"]["payload_hex"])
        read = SET.PublicSetting.decode(bytes.fromhex(v["flashlight_read"]["payload_hex"]))
        self.assertEqual((read.function, read.op),
                         (v["flashlight_read"]["function"], v["flashlight_read"]["op"]))
        for code, name in v["ops"].items():
            self.assertEqual(SET.OPS[int(code)], name)
        for code, name in v["functions"].items():
            self.assertEqual(SET.FUNCTIONS[int(code)], name)

    def test_music_vectors(self) -> None:
        v = self.data["music"]
        st = MUS.MusicStatus.decode(bytes.fromhex(v["status"]["payload_hex"]))
        for field, value in v["status"]["fields"].items():
            self.assertEqual(getattr(st, field), value, field)
        self.assertEqual(st.encode().hex(), v["status"]["payload_hex"])

        nm = MUS.MusicName.decode(bytes.fromhex(v["name_utf16"]["payload_hex"]))
        self.assertEqual((nm.index, nm.encoding, nm.name),
                         (v["name_utf16"]["index"], v["name_utf16"]["encoding"],
                          v["name_utf16"]["name"]))
        self.assertEqual(nm.encode().hex(), v["name_utf16"]["payload_hex"])

        attrs = [P.Attr(a["type"], bytes.fromhex(a["payload_hex"]))
                 for a in v["id3"]["attrs"]]
        info = MUS.parse_id3(attrs)
        for field, value in v["id3"]["expected"].items():
            self.assertEqual(getattr(info, field), value, field)
        for code, name in v["play_modes"].items():
            self.assertEqual(MUS.PLAY_MODES[int(code)], name)

    def test_alarm_vectors(self) -> None:
        """RTC alarm payloads (0x08 fn 2 attr 1) and 0x25 bell-arg records."""
        v = self.data["alarms"]
        self.assertEqual(ALM.FUNC_RTC, v["function"])
        for name, attr_id in v["attribute_ids"].items():
            self.assertEqual(getattr(ALM, f"ATTR_RTC_{name.upper()}"), attr_id, name)
        self.assertEqual(ALM.ALARM_LIST_MASK, v["masks"]["alarm_list"])
        self.assertEqual(ALM.DEFAULT_BELL_LIST_MASK, v["masks"]["default_bell_list"])
        self.assertEqual(ALM.OP_ADD_OR_MODIFY, v["ops"]["add_or_modify"])
        self.assertEqual(ALM.OP_DELETE, v["ops"]["delete"])
        self.assertEqual(ALM.OP_STOP, v["ops"]["stop"])

        legacy = ALM.decode_alarm_list(bytes.fromhex(v["list_legacy"]["payload_hex"]))
        self.assertEqual(len(legacy), 1)
        for field, value in v["list_legacy"]["entry"].items():
            self.assertEqual(getattr(legacy[0], field), value, field)
        self.assertEqual(ALM.encode_alarm_list(legacy).hex(), v["list_legacy"]["payload_hex"])

        v1 = ALM.decode_alarm_list(bytes.fromhex(v["list_v1"]["payload_hex"]),
                                   version=ALM.ALARM_VERSION_BELL)
        for field, value in v["list_v1"]["entry"].items():
            self.assertEqual(getattr(v1[0], field), value, field)
        self.assertEqual(
            ALM.encode_alarm_list(v1, version=ALM.ALARM_VERSION_BELL).hex(),
            v["list_v1"]["payload_hex"])

        deleted = ALM.decode_alarm_list(bytes.fromhex(v["delete"]["payload_hex"]))
        self.assertEqual([e.index for e in deleted], v["delete"]["indices"])
        self.assertEqual(ALM.encode_delete(v["delete"]["indices"]).hex(),
                         v["delete"]["payload_hex"])
        self.assertEqual(ALM.stop_payload().hex(), v["stop"]["payload_hex"])

        audition = bytes.fromhex(v["audition"]["attr_data_hex"])
        self.assertEqual(ALM.parse_audition(audition),
                         (v["audition"]["bell_type"], v["audition"]["bell_index"],
                          v["audition"]["cluster"]))
        self.assertEqual(ALM.audition_attr(v["audition"]["bell_type"],
                                           v["audition"]["bell_index"],
                                           v["audition"]["cluster"]).data.hex(),
                         v["audition"]["attr_data_hex"])

        bell = ALM.BellArg.decode(bytes.fromhex(v["bell_arg"]["record_hex"]))
        for field in ("index", "count", "interval", "duration", "can_set_interval"):
            self.assertEqual(getattr(bell, field), v["bell_arg"][field], field)
        self.assertEqual(bell.encode().hex(), v["bell_arg"]["record_hex"])
        self.assertEqual(ALM.decode_bell_args(bytes.fromhex(v["bell_args"]["payload_hex"])),
                         [bell])
        self.assertEqual(ALM.read_bell_args_payload(bell.index).hex(),
                         v["bell_args"]["read_payload_hex"])
        self.assertEqual(ALM.set_bell_args_payload(bell).hex(),
                         v["bell_args"]["set_payload_hex"])
        for code, name in v["repeat_mode_hints"].items():
            self.assertEqual(ALM.REPEAT_MODE_HINTS[int(code)], name)

    def test_filetransfer_vectors(self) -> None:
        """Browse, small/large file, delete and 0x30 payloads."""
        v = self.data["filetransfer"]

        pd = FT.PathData.decode(bytes.fromhex(v["path_data"]["payload_hex"]))
        for field, value in v["path_data"]["fields"].items():
            with self.subTest(field=field):
                got = getattr(pd, field)
                self.assertEqual(list(got) if field == "path" else got, value)
        self.assertEqual(pd.encode().hex(), v["path_data"]["payload_hex"])

        sf = v["small_file"]
        q = FT.SmallFileRequest.decode(bytes.fromhex(sf["query"]["payload_hex"]))
        self.assertEqual((q.op, q.file_type), (FT.SMALL_FILE_QUERY, sf["query"]["file_type"]))
        self.assertEqual(q.encode().hex(), sf["query"]["payload_hex"])

        rd = FT.SmallFileRequest.decode(bytes.fromhex(sf["read"]["payload_hex"]))
        for field, value in sf["read"]["fields"].items():
            self.assertEqual(getattr(rd, field), value, field)
        self.assertEqual(rd.encode().hex(), sf["read"]["payload_hex"])

        for name in ("add", "update"):
            with self.subTest(op=name):
                req = FT.SmallFileRequest.decode(bytes.fromhex(sf[name]["payload_hex"]))
                for field, value in sf[name]["fields"].items():
                    if field == "data_hex":
                        self.assertEqual(req.data.hex(), value)
                    else:
                        self.assertEqual(getattr(req, field), value, field)
                self.assertEqual(req.encode().hex(), sf[name]["payload_hex"])

        dl = FT.SmallFileRequest.decode(bytes.fromhex(sf["delete"]["payload_hex"]))
        for field, value in sf["delete"]["fields"].items():
            self.assertEqual(getattr(dl, field), value, field)
        self.assertEqual(dl.encode().hex(), sf["delete"]["payload_hex"])
        for code, name in sf["ops"].items():
            self.assertEqual(FT.SMALL_FILE_OPS[int(code)], name)

        lf = FT.LargeFileStart.decode(bytes.fromhex(v["large_file_start"]["payload_hex"]))
        self.assertEqual((lf.size, lf.crc16, lf.path),
                         (v["large_file_start"]["size"], v["large_file_start"]["crc16"],
                          v["large_file_start"]["path"]))
        self.assertEqual(lf.encode().hex(), v["large_file_start"]["payload_hex"])

        nt = FT.FileTransferNotify.decode(bytes.fromhex(v["notify"]["payload_hex"]))
        self.assertEqual(nt.op, v["notify"]["op"])
        self.assertEqual(nt.encode().hex(), v["notify"]["payload_hex"])

        dd = FT.DeleteDevFile.decode(bytes.fromhex(v["delete_dev_file"]["payload_hex"]))
        for field in ("dev_handle", "cluster", "type", "last"):
            self.assertEqual(getattr(dd, field), v["delete_dev_file"][field], field)
        self.assertEqual(dd.encode().hex(), v["delete_dev_file"]["payload_hex"])

        self.assertEqual(FT.DataTransfer.cancel().encode().hex(),
                         v["data_transfer"]["cancel_hex"])
        for code, name in v["data_transfer"]["ops"].items():
            self.assertEqual(FT.DATA_TRANSFER_OPS[int(code)], name)
        for code, name in v["path_types"].items():
            self.assertEqual(FT.PATH_TYPES[int(code)], name)

    def test_fileops_vectors(self) -> None:
        """0x24 read-file-content and 0x27 device-extend payloads + name encoding."""
        v = self.data["fileops"]

        enc = v["name_encoding"]
        self.assertEqual(FOP.encode_name("song").hex(), enc["gbk_hex"])
        self.assertEqual(FOP.encode_name("Ünï", unicode=True).hex(), enc["unicode_hex"])
        self.assertEqual(FOP.UNICODE_PREFIX.hex(), enc["unicode_prefix_hex"])

        rf = v["read_file"]
        for name in ("with_name", "with_cluster", "with_dev_and_name", "unicode_name"):
            with self.subTest(case=name):
                req = FOP.ReadFileRequest.decode(bytes.fromhex(rf[name]["payload_hex"]))
                for field, value in rf[name]["fields"].items():
                    self.assertEqual(getattr(req, field), value, field)
                self.assertEqual(req.encode().hex(), rf[name]["payload_hex"])
        self.assertEqual(FOP.ReadFileRequest.decode(
            bytes.fromhex(rf["stop"]["payload_hex"])).op, FOP.READ_FILE_STOP)
        cancel = FOP.ReadFileRequest.decode(bytes.fromhex(rf["cancel"]["payload_hex"]))
        self.assertEqual(cancel.reason, rf["cancel"]["reason"])
        self.assertEqual(cancel.encode().hex(), rf["cancel"]["payload_hex"])
        for code, name in rf["ops"].items():
            self.assertEqual(FOP.READ_FILE_OPS[int(code)], name)

        de = v["device_extend"]
        ext = FOP.DeviceExtend.decode(bytes.fromhex(de["file_transfer"]["payload_hex"]))
        for field, value in de["file_transfer"]["fields"].items():
            self.assertEqual(getattr(ext, field), value, field)
        self.assertEqual(ext.encode().hex(), de["file_transfer"]["payload_hex"])
        for key in ("delete_file", "read_file"):
            with self.subTest(case=key):
                d = FOP.DeviceExtend.decode(bytes.fromhex(de[key]["payload_hex"]))
                self.assertEqual(d.encode().hex(), de[key]["payload_hex"])
        for code, name in de["ops"].items():
            self.assertEqual(FOP.EXTEND_OPS[int(code)], name)

    def test_attr_and_family_vectors(self) -> None:
        """Attribute decoders (typed + raw fallback) and the misc opcode families."""
        attrs = self.data["attrs"]
        self.assertEqual(len(ATT.ATTR_NAMES), attrs["names_count"])
        self.assertEqual(len(ATT.ATTR_IDS), attrs["vendor_ids_count"])
        self.assertEqual(sorted(ATT.DECODERS), attrs["decoded_ids"])
        self.assertEqual(sorted(ATT.U8_ATTRS), attrs["u8_ids"])
        for name, vec in attrs["samples"].items():
            with self.subTest(sample=name):
                parsed = ATT.parse_attr(P.Attr(vec["type"], bytes.fromhex(vec["payload_hex"])))
                self.assertEqual(ATT.describe_attr(parsed), vec["describe"])

        fam = self.data["families"]
        for code, label in fam["auracast"]["ops"].items():
            self.assertEqual(FAM.AURACAST_OPS[int(code)], label)
        for code, label in fam["auracast"]["actions"].items():
            self.assertEqual(FAM.AURACAST_ACTIONS[int(code)], label)
        a = fam["auracast"]["sample"]
        msg = FAM.AuracastAssistant(op=a["op"], payload=bytes.fromhex(a["payload_hex"]))
        self.assertEqual(msg.encode().hex(), a["encode_hex"])
        self.assertEqual(FAM.AuracastAssistant.decode(msg.encode()), msg)

        for code, label in fam["translation"]["ops"].items():
            self.assertEqual(FAM.TRANSLATION_OPS[int(code)], label)
        t = fam["translation"]["sample"]
        tmsg = FAM.TranslationMode(op=t["op"], payload=bytes.fromhex(t["payload_hex"]))
        self.assertEqual(tmsg.encode().hex(), t["encode_hex"])
        self.assertEqual(FAM.TranslationMode.decode(tmsg.encode()), tmsg)

        self.assertEqual(FAM.HealthPush(bytes.fromhex(
            fam["health"]["sample_payload_hex"])).encode().hex(),
            fam["health"]["sample_payload_hex"])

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
                P.CMD_EXTRA_CUSTOM,
                b"\x2f\x03" + bytes.fromhex(q["battery"]["hex"]),
                st,
            ),
            q["battery"]["expected"],
        )


if __name__ == "__main__":
    unittest.main()
