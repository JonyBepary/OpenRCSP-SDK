"""OTA (0xE1–0xE8) tests: payload codecs, error maps and a full driven update.

The fake device below mirrors the vendor flow in ``BluetoothOTAManager``
(``jl_bt_ota`` 1.11.0): it announces the content size (0xE8), then *pulls*
firmware blocks with 0xE5 requests and finishes with a zero-length request.
No hardware and no transport is involved.
"""

from __future__ import annotations

import struct
import unittest

from openrcsp_sdk import ota, reference as REF
from openrcsp_sdk.protocol import (
    CMD_OTA_CONTENT_SIZE,
    CMD_OTA_ENTER_UPDATE_MODE,
    CMD_OTA_FW_BLOCK,
    CMD_OTA_FW_STATUS,
    CMD_OTA_GET_FILE_OFFSET,
    CMD_OTA_INQUIRE,
    CMD_REBOOT_DEVICE,
    Frame,
)

FIRMWARE = bytes(range(256)) * 4          # 1024 deterministic bytes
FLAG_OFFSET, FLAG_LEN = 0, 16


def device_frame(opcode: int, payload: bytes = b"", sn: int = 1) -> Frame:
    return Frame(opcode=opcode, is_command=True, has_response=True,
                 sn=sn, payload=payload)


def response(opcode: int, payload: bytes = b"", sn: int = 1, status: int = 0) -> Frame:
    return Frame(opcode=opcode, is_command=False, has_response=False,
                 status=status, sn=sn, payload=payload)


class FakeDevice:
    """Pulls the firmware the way the earbuds do (0xE5 requests)."""

    def __init__(self, firmware: bytes, block: int = 256) -> None:
        self.firmware = firmware
        self.block = block
        self.offset = 0
        self.received = bytearray()

    def next_pull(self) -> Frame:
        if self.offset >= len(self.firmware):
            return device_frame(CMD_OTA_FW_BLOCK, struct.pack(">IH", 0, 0), sn=0x50)
        length = min(self.block, len(self.firmware) - self.offset)
        payload = struct.pack(">IH", self.offset, length)
        self.offset += length
        return device_frame(CMD_OTA_FW_BLOCK, payload, sn=0x50 + self.offset // self.block)

    def accept(self, reply: Frame) -> None:
        if reply.status:
            raise AssertionError("host replied with an error")
        self.received.extend(reply.payload)


class PayloadCodecTests(unittest.TestCase):
    def test_file_offset_parse(self) -> None:
        off = ota.parse_file_offset(struct.pack(">IH", 0x1234, 0x20))
        self.assertEqual((off.offset, off.length), (0x1234, 0x20))

    def test_file_offset_short_payload(self) -> None:
        self.assertEqual(ota.parse_file_offset(b"\x00\x01"), ota.FileOffset(0, 0))

    def test_block_request_parse(self) -> None:
        req = ota.parse_block_request(struct.pack(">IH", 0x1000, 0x100))
        self.assertEqual((req.offset, req.length), (0x1000, 0x100))
        self.assertFalse(req.is_complete)

    def test_block_request_complete_marker(self) -> None:
        req = ota.parse_block_request(struct.pack(">IH", 0, 0))
        self.assertTrue(req.is_complete)

    def test_block_request_malformed(self) -> None:
        self.assertIsNone(ota.parse_block_request(b"\x00\x01"))

    def test_content_size_parse(self) -> None:
        info = ota.parse_content_size(struct.pack(">II", 65536, 8192))
        self.assertEqual((info.size, info.progress), (65536, 8192))
        self.assertEqual(ota.parse_content_size(struct.pack(">I", 4096)).progress, 0)

    def test_block_response_is_raw_data(self) -> None:
        self.assertEqual(ota.build_block_response(b"\xaa\xbb"), b"\xaa\xbb")

    def test_inquire_and_reboot_payloads(self) -> None:
        self.assertEqual(ota.encode_inquire(b"\x01\x02"), b"\x01\x02")
        self.assertEqual(ota.encode_reboot(), b"\x00")
        self.assertEqual(ota.encode_reboot(ota.REBOOT_MODE_POWER_OFF), b"\x01")
        self.assertEqual(ota.encode_empty(), b"")

    def test_can_update_parse(self) -> None:
        self.assertEqual(ota.parse_can_update(b"\x00"), 0)
        self.assertEqual(ota.parse_can_update(b"\x03"), 3)
        self.assertEqual(ota.parse_can_update(b""), -1)


class ErrorTableTests(unittest.TestCase):
    def test_e2_codes_map_to_vendor_names(self) -> None:
        expected = {
            1: "SUB_ERR_DEVICE_LOW_VOLTAGE",
            2: "SUB_ERR_CHECK_UPGRADE_FILE",
            3: "SUB_ERR_UPGRADE_FILE_VERSION_SAME",
            4: "SUB_ERR_TWS_NOT_CONNECT",
            5: "SUB_ERR_HEADSET_NOT_IN_CHARGING_BIN",
            6: "SUB_ERR_OTA_IN_PROGRESS",
            7: "SUB_ERR_DEVICE_IN_DOUBLE_CONNECTION",
        }
        self.assertEqual(ota.OTA_INQUIRE_ERRORS, expected)
        for code, name in expected.items():
            self.assertEqual(ota.error_code(name), REF.OTA_ERRORS_BY_NAME[name])

    def test_e6_codes_map_to_vendor_names(self) -> None:
        for code, name in ota.OTA_STATUS_ERRORS.items():
            self.assertIn(name, REF.OTA_ERRORS_BY_NAME)
            self.assertEqual(ota.error_code(name), REF.OTA_ERRORS_BY_NAME[name])

    def test_describe(self) -> None:
        self.assertIn("SUB_ERR_OTA_FAILED", ota.describe_ota_error("SUB_ERR_OTA_FAILED"))
        self.assertEqual(ota.describe_ota_error(None), "unknown")


class UpdateFileTests(unittest.TestCase):
    def test_read_window(self) -> None:
        fw = ota.UpdateFile(FIRMWARE)
        self.assertEqual(fw.size, len(FIRMWARE))
        self.assertEqual(fw.read(0, 4), FIRMWARE[:4])
        self.assertEqual(fw.read(10, 2), FIRMWARE[10:12])

    def test_read_out_of_range(self) -> None:
        fw = ota.UpdateFile(FIRMWARE[:16])
        with self.assertRaises(ValueError):
            fw.read(15, 2)

    def test_exactly_one_source_required(self) -> None:
        with self.assertRaises(ValueError):
            ota.UpdateFile()
        with self.assertRaises(ValueError):
            ota.UpdateFile(data=b"", path="/tmp/x")


class FullUpdateTests(unittest.TestCase):
    def run_update(self, *, e2_code: int = 0, e6_code: int = 0,
                   block: int = 256) -> tuple[ota.OtaStateMachine, FakeDevice]:
        fw = ota.UpdateFile(FIRMWARE)
        sm = ota.OtaStateMachine(fw, allow_write=True)
        dev = FakeDevice(FIRMWARE, block=block)
        sn = 1
        pending: list[Frame] = [device_frame(
            CMD_OTA_CONTENT_SIZE, struct.pack(">II", len(FIRMWARE), 0), sn=0x40)]

        guard = 0
        while True:
            guard += 1
            self.assertLess(guard, 200, "state machine did not converge")

            # device → host traffic first (pulls/blocks/progress)
            for frame in list(pending):
                pending.remove(frame)
                reply = sm.on_device_request(frame)
                if reply is not None and frame.opcode == CMD_OTA_FW_BLOCK:
                    dev.accept(reply)

            request = sm.next_request()
            if request is None:
                if sm.done or sm.failed:
                    break
                if sm.progress.phase is ota.OtaPhase.TRANSFER:
                    if dev.offset >= len(FIRMWARE):
                        pending.append(dev.next_pull())      # completion marker
                    else:
                        pending.append(dev.next_pull())
                    continue
                self.fail(f"stalled in phase {sm.progress.phase}")

            # host → device command
            if request.opcode == CMD_OTA_GET_FILE_OFFSET:
                sm.on_response(response(CMD_OTA_GET_FILE_OFFSET,
                                        struct.pack(">IH", FLAG_OFFSET, FLAG_LEN), sn))
            elif request.opcode == CMD_OTA_INQUIRE:
                self.assertEqual(request.payload, FIRMWARE[FLAG_OFFSET:FLAG_OFFSET + FLAG_LEN])
                sm.on_response(response(CMD_OTA_INQUIRE, bytes([e2_code]), sn))
            elif request.opcode == CMD_OTA_ENTER_UPDATE_MODE:
                sm.on_response(response(CMD_OTA_ENTER_UPDATE_MODE, b"\x00", sn))
            elif request.opcode == CMD_OTA_FW_STATUS:
                sm.on_response(response(CMD_OTA_FW_STATUS, bytes([e6_code]), sn))
            elif request.opcode == CMD_REBOOT_DEVICE:
                sm.on_response(response(CMD_REBOOT_DEVICE, b"", sn))
            else:
                self.fail(f"unexpected request 0x{request.opcode:02X}")
            sn += 1
        return sm, dev

    def test_full_update_succeeds(self) -> None:
        sm, dev = self.run_update()
        self.assertTrue(sm.done, f"phase={sm.progress.phase} err={sm.progress.last_error}")
        self.assertEqual(bytes(dev.received), FIRMWARE)
        self.assertEqual(sm.progress.percent, 100)
        self.assertEqual(sm.progress.blocks, 4)
        self.assertIsNone(sm.progress.last_error)

    def test_full_update_with_small_blocks(self) -> None:
        sm, dev = self.run_update(block=64)
        self.assertTrue(sm.done)
        self.assertEqual(bytes(dev.received), FIRMWARE)
        self.assertEqual(sm.progress.blocks, 16)

    def test_device_refuses_update(self) -> None:
        sm, _dev = self.run_update(e2_code=1)
        self.assertTrue(sm.failed)
        self.assertIn("SUB_ERR_DEVICE_LOW_VOLTAGE", sm.progress.last_error or "")

    def test_status_error_after_transfer(self) -> None:
        sm, _dev = self.run_update(e6_code=3)
        self.assertTrue(sm.failed)
        self.assertIn("SUB_ERR_UPGRADE_KEY_NOT_MATCH", sm.progress.last_error or "")

    def test_unknown_status_code_is_reported(self) -> None:
        sm, _dev = self.run_update(e6_code=99)
        self.assertTrue(sm.failed)
        self.assertIn("SUB_ERR_UPGRADE_UNKNOWN", sm.progress.last_error or "")

    def test_block_read_past_end_fails_cleanly(self) -> None:
        sm = ota.OtaStateMachine(ota.UpdateFile(FIRMWARE[:32]), allow_write=True)
        bad = device_frame(CMD_OTA_FW_BLOCK, struct.pack(">IH", 30, 8))
        reply = sm.on_device_request(bad)
        self.assertIsNotNone(reply)
        self.assertEqual(reply.status, 1)
        self.assertTrue(sm.failed)

    def test_content_size_notification_sets_total(self) -> None:
        sm = ota.OtaStateMachine(ota.UpdateFile(FIRMWARE), allow_write=True)
        sm.on_device_request(device_frame(CMD_OTA_CONTENT_SIZE,
                                          struct.pack(">II", 4096, 1024)))
        self.assertEqual(sm.progress.total, 4096)
        self.assertEqual(sm.progress.sent, 1024)
        self.assertEqual(sm.progress.percent, 25)

    def test_command_error_status_fails(self) -> None:
        sm = ota.OtaStateMachine(ota.UpdateFile(FIRMWARE), allow_write=True)
        sm.next_request()                     # E1
        sm.on_response(response(CMD_OTA_GET_FILE_OFFSET, b"", status=0x03))
        self.assertTrue(sm.failed)
        self.assertIn("0x03", sm.progress.last_error or "")


class WriteGateTests(unittest.TestCase):
    """Firmware writing must be impossible without explicit, informed opt-in."""

    def test_default_refuses_at_enter_update_mode(self) -> None:
        sm = ota.OtaStateMachine(ota.UpdateFile(FIRMWARE))
        self.assertFalse(sm.allow_write)
        self.assertEqual(ota.FLASHING_SUPPORTED, False)

        request = sm.next_request()
        self.assertEqual((request.name, request.opcode), ("GetFileOffset", CMD_OTA_GET_FILE_OFFSET))
        sm.on_response(response(CMD_OTA_GET_FILE_OFFSET,
                                struct.pack(">IH", FLAG_OFFSET, FLAG_LEN)))
        request = sm.next_request()
        self.assertEqual(request.name, "InquireUpdate")
        sm.on_response(response(CMD_OTA_INQUIRE, b"\x00"))
        # device said "updatable", but the machine must refuse to enter update mode
        self.assertIsNone(sm.next_request())
        self.assertTrue(sm.failed)
        self.assertIn("firmware writing is disabled", sm.progress.last_error or "")
        self.assertNotEqual(sm.progress.phase, ota.OtaPhase.TRANSFER)

    def test_assert_flash_allowed_requires_everything(self) -> None:
        with self.assertRaises(ota.FirmwareWriteRefused):
            ota.assert_flash_allowed(allow_write=False)
        with self.assertRaises(ota.FirmwareWriteRefused):
            ota.assert_flash_allowed(allow_write=True)
        with self.assertRaises(ota.FirmwareWriteRefused):
            ota.assert_flash_allowed(allow_write=True,
                                     consent=ota.FLASH_CONSENT_TOKEN)
        with self.assertRaises(ota.FirmwareWriteRefused):
            ota.assert_flash_allowed(allow_write=True, image_source="x.bin")
        with self.assertRaises(ota.FirmwareWriteRefused):
            ota.assert_flash_allowed(allow_write=True, consent="yes", image_source="x.bin")
        ota.assert_flash_allowed(allow_write=True,
                                 consent=ota.FLASH_CONSENT_TOKEN,
                                 image_source="hoco-eq34-1.2.3.bin")   # no raise

    def test_opt_in_machine_can_enter_update_mode(self) -> None:
        sm = ota.OtaStateMachine(ota.UpdateFile(FIRMWARE), allow_write=True)
        sm.next_request()
        sm.on_response(response(CMD_OTA_GET_FILE_OFFSET,
                                struct.pack(">IH", FLAG_OFFSET, FLAG_LEN)))
        sm.next_request()
        sm.on_response(response(CMD_OTA_INQUIRE, b"\x00"))
        request = sm.next_request()
        self.assertEqual(request.opcode, CMD_OTA_ENTER_UPDATE_MODE)


if __name__ == "__main__":
    unittest.main()
