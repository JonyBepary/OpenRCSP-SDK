"""Read-file content (0x24) and device-extend (0x27) payload tests."""

from __future__ import annotations

import unittest

from openrcsp_sdk import fileops as O


class NameEncodingTests(unittest.TestCase):
    def test_gbk(self) -> None:
        self.assertEqual(O.encode_name("song").hex(), "736f6e67")
        self.assertEqual(O.decode_name(bytes.fromhex("736f6e67")), "song")

    def test_unicode_marker(self) -> None:
        raw = O.encode_name("Ünïcode", unicode=True)
        self.assertTrue(raw.startswith(b"\\U"))
        self.assertEqual(raw[:2].hex(), "5c55")
        self.assertEqual(O.decode_name(raw), "Ünïcode")

    def test_auto_detect(self) -> None:
        self.assertEqual(O.decode_name(O.encode_name("歌曲")), "歌曲")

    def test_invalid_utf8_fallback(self) -> None:
        self.assertIsInstance(O.decode_name(b"\xff\xfe\x00"), str)


class ReadFileTests(unittest.TestCase):
    def test_start_with_name(self) -> None:
        req = O.ReadFileRequest(op=O.READ_FILE_WITH_NAME, offset=0x100, name="a.mp3")
        self.assertEqual(req.encode().hex(), "00" "00000100" "612e6d7033")
        self.assertEqual(O.ReadFileRequest.decode(req.encode()), req)

    def test_start_with_cluster(self) -> None:
        req = O.ReadFileRequest(op=O.READ_FILE_WITH_CLUSTER, dev_handle=1,
                                offset=2, cluster=3)
        self.assertEqual(req.encode().hex(), "01" "00000001" "00000002" "00000003")
        self.assertEqual(O.ReadFileRequest.decode(req.encode()), req)
        self.assertEqual(len(req.encode()), 13)

    def test_start_with_dev_and_name(self) -> None:
        req = O.ReadFileRequest(op=O.READ_FILE_WITH_DEV_AND_NAME, dev_handle=1,
                                offset=2, name="x")
        self.assertEqual(req.encode().hex(), "02" "00000001" "00000002" "01" "78")
        self.assertEqual(O.ReadFileRequest.decode(req.encode()), req)

    def test_unicode_name(self) -> None:
        req = O.ReadFileRequest(op=O.READ_FILE_WITH_NAME, offset=0, name="ü",
                                unicode=True)
        raw = req.encode()
        self.assertEqual(raw[1:5].hex(), "00000000")
        self.assertEqual(O.ReadFileRequest.decode(raw), req)

    def test_stop_and_cancel(self) -> None:
        self.assertEqual(O.ReadFileRequest(op=O.READ_FILE_STOP).encode(), b"\x80")
        cancel = O.read_file_cancel(1)
        self.assertEqual(cancel.encode(), b"\x81\x01")
        self.assertEqual(O.ReadFileRequest.decode(b"\x81\x01"), cancel)

    def test_name_length_limit(self) -> None:
        with self.assertRaises(ValueError):
            O.ReadFileRequest(op=O.READ_FILE_WITH_DEV_AND_NAME, name="x" * 300).encode()

    def test_unknown_op(self) -> None:
        with self.assertRaises(ValueError):
            O.ReadFileRequest(op=7).encode()
        with self.assertRaises(ValueError):
            O.ReadFileRequest.decode(b"\x07")

    def test_truncated(self) -> None:
        with self.assertRaises(ValueError):
            O.ReadFileRequest.decode(b"")
        with self.assertRaises(ValueError):
            O.ReadFileRequest.decode(b"\x00\x00")
        with self.assertRaises(ValueError):
            O.ReadFileRequest.decode(b"\x01\x00")
        with self.assertRaises(ValueError):
            O.ReadFileRequest.decode(b"\x02\x00\x00")
        with self.assertRaises(ValueError):
            O.ReadFileRequest.decode(b"\x81")

    def test_describe(self) -> None:
        self.assertIn("start-with-name",
                      O.ReadFileRequest(op=O.READ_FILE_WITH_NAME).describe())
        self.assertIn("cancel", O.read_file_cancel().describe())


class DeviceExtendTests(unittest.TestCase):
    def test_file_transfer_op(self) -> None:
        ext = O.DeviceExtend(op=O.EXTEND_FILE_TRANSFER, dev_handle=7, has_crc16=True)
        self.assertEqual(ext.encode().hex(), "00" "00000007" "01")
        self.assertEqual(O.DeviceExtend.decode(ext.encode()), ext)

    def test_delete_and_read_ops(self) -> None:
        for op in (O.EXTEND_DELETE_FILE, O.EXTEND_READ_FILE):
            with self.subTest(op=op):
                ext = O.DeviceExtend(op=op, dev_handle=1)
                self.assertEqual(ext.encode().hex(), f"{op:02x}" "00000001")
                self.assertEqual(O.DeviceExtend.decode(ext.encode()), ext)

    def test_extra_payload_preserved(self) -> None:
        ext = O.DeviceExtend(op=O.EXTEND_READ_FILE, dev_handle=1, extra=b"\x01\x02")
        self.assertEqual(O.DeviceExtend.decode(ext.encode()).extra, b"\x01\x02")

    def test_short_payload(self) -> None:
        with self.assertRaises(ValueError):
            O.DeviceExtend.decode(b"\x00\x00\x00\x00")

    def test_describe(self) -> None:
        self.assertIn("file-transfer",
                      O.DeviceExtend(op=O.EXTEND_FILE_TRANSFER).describe())

    def test_ops_table(self) -> None:
        self.assertEqual(O.EXTEND_OPS, {0: "file-transfer", 1: "delete-file",
                                        2: "read-file"})
        self.assertEqual(sorted(O.READ_FILE_OPS), [0, 1, 2, 0x80, 0x81])


if __name__ == "__main__":
    unittest.main()
