"""File-transfer family: browse (PathData), small/large files, delete, 0x30."""

from __future__ import annotations

import unittest

from openrcsp_sdk import filetransfer as F


class PathDataTests(unittest.TestCase):
    def test_layout(self) -> None:
        pd = F.PathData(type=F.PATH_TYPE_FOLDER, read_num=3, offset=5,
                        dev_handle=1, path=[7, 8])
        self.assertEqual(pd.encode().hex(),
                         "00" "03" "0005" "00000001" "0008" "00000007" "00000008")
        self.assertEqual(F.PathData.decode(pd.encode()), pd)

    def test_empty_path(self) -> None:
        pd = F.PathData(dev_handle=0x01020304)
        self.assertEqual(pd.encode().hex(), "00" "00" "0000" "01020304" "0000")
        self.assertEqual(F.PathData.decode(pd.encode()), pd)

    def test_short_payload(self) -> None:
        with self.assertRaises(ValueError):
            F.PathData.decode(b"\x00" * 9)

    def test_malformed_chain(self) -> None:
        with self.assertRaises(ValueError):
            F.PathData.decode(bytes(8) + b"\x00\x03" + b"\x00\x00\x00")

    def test_describe(self) -> None:
        self.assertIn("folder", F.PathData().describe())


class SmallFileTests(unittest.TestCase):
    def test_read_layout(self) -> None:
        req = F.small_file_read(1, 0x1234, 0, 512, 1)
        self.assertEqual(req.encode().hex(), "0101" "1234" "0000" "0200" "01")
        self.assertEqual(F.SmallFileRequest.decode(req.encode()), req)

    def test_add_layout(self) -> None:
        req = F.SmallFileRequest(op=F.SMALL_FILE_ADD, file_type=1, offset=0,
                                 size=4, crc16=0xABCD, data=b"ABCD")
        self.assertEqual(req.encode().hex(), "0201" "0000" "0004" "abcd" "41424344")
        self.assertEqual(F.SmallFileRequest.decode(req.encode()), req)

    def test_update_layout(self) -> None:
        req = F.SmallFileRequest(op=F.SMALL_FILE_UPDATE, file_type=1, file_id=2,
                                 offset=0, size=2, crc16=1, data=b"hi")
        self.assertEqual(req.encode().hex(), "0301" "0002" "0000" "0002" "0001" "6869")
        self.assertEqual(F.SmallFileRequest.decode(req.encode()), req)

    def test_delete_and_query(self) -> None:
        self.assertEqual(F.small_file_delete(1, 5).encode().hex(), "0401" "0005")
        self.assertEqual(F.small_file_query(2).encode().hex(), "0002")
        self.assertEqual(F.SmallFileRequest.decode(b"\x04\x01\x00\x05").file_id, 5)
        self.assertEqual(F.SmallFileRequest.decode(b"\x00\x02").op, F.SMALL_FILE_QUERY)

    def test_unknown_op(self) -> None:
        with self.assertRaises(ValueError):
            F.SmallFileRequest(op=9).encode()
        with self.assertRaises(ValueError):
            F.SmallFileRequest.decode(b"\x09\x00")

    def test_truncated(self) -> None:
        with self.assertRaises(ValueError):
            F.SmallFileRequest.decode(b"\x01")
        with self.assertRaises(ValueError):
            F.SmallFileRequest.decode(b"\x01\x01\x00\x01")

    def test_describe(self) -> None:
        self.assertIn("small-file read", F.small_file_read(0, 1, 0, 1).describe())


class LargeFileTests(unittest.TestCase):
    def test_layout(self) -> None:
        req = F.LargeFileStart(path="/music/a.mp3", size=0x12345678, crc16=0xBEEF)
        self.assertEqual(req.encode().hex(), "12345678" "beef" "2f6d757369632f612e6d7033")
        self.assertEqual(F.LargeFileStart.decode(req.encode()), req)

    def test_negative_size(self) -> None:
        with self.assertRaises(ValueError):
            F.LargeFileStart(path="x", size=-1).encode()

    def test_short_payload(self) -> None:
        with self.assertRaises(ValueError):
            F.LargeFileStart.decode(b"\x00\x00")


class ControlTests(unittest.TestCase):
    def test_notify(self) -> None:
        self.assertEqual(F.FileTransferNotify(op=1).encode(), b"\x01")
        self.assertEqual(F.FileTransferNotify.decode(b"\x01").op, 1)
        with self.assertRaises(ValueError):
            F.FileTransferNotify.decode(b"")

    def test_delete_dev_file(self) -> None:
        req = F.DeleteDevFile(dev_handle=1, cluster=0x0A0B0C0D, type=2, last=True)
        self.assertEqual(req.encode().hex(), "01" "00000001" "02" "0a0b0c0d")
        self.assertEqual(F.DeleteDevFile.decode(req.encode()), req)
        with self.assertRaises(ValueError):
            F.DeleteDevFile.decode(b"\x00" * 9)

    def test_data_transfer(self) -> None:
        self.assertEqual(F.DataTransfer.cancel().encode(), b"\x02")
        dt = F.DataTransfer.decode(b"\x00\x01\x02")
        self.assertEqual((dt.op, dt.payload), (F.DATA_TRANSFER_PARAMS, b"\x01\x02"))
        self.assertEqual(dt.encode(), b"\x00\x01\x02")
        self.assertIn("params", dt.describe())
        with self.assertRaises(ValueError):
            F.DataTransfer.decode(b"")

    def test_reexports(self) -> None:
        self.assertEqual(F.FileTransferStart(path="x", size=1).encode()[0], 1)
        self.assertEqual(F.FileTransferStop(1).encode(), b"\x01")


if __name__ == "__main__":
    unittest.main()
