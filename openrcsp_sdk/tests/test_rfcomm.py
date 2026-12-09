"""Unit tests for openrcsp_sdk.rfcomm_l2cap framing, CRC-8, and bring-up."""

from __future__ import annotations

import struct
import unittest

from openrcsp_sdk import rfcomm_l2cap as R


class _FakeSeqPacketSocket:
    def __init__(self, rx_queue: list[bytes]) -> None:
        self.rx = list(rx_queue)
        self.tx: list[bytes] = []
        self.timeout = None

    def settimeout(self, t: float) -> None:
        self.timeout = t

    def sendall(self, data: bytes) -> None:
        self.tx.append(data)

    def recv(self, _n: int) -> bytes:
        if not self.rx:
            return b""
        return self.rx.pop(0)

    def close(self) -> None:
        pass


class RfcommL2capTests(unittest.TestCase):
    def test_crc8_fcs_reference(self) -> None:
        self.assertEqual(R.crc8(bytes.fromhex("0bff")), 0xF4)
        self.assertEqual(R.crc8(bytes.fromhex("033f01")), 0xD3)

    def test_uih_credit_octet_outside_length(self) -> None:
        link = R.L2capRfcomm("00:11:22:33:44:55")
        payload = b"\xfe\xdc\xba\xc0\x03\x00\x01\x01\xef"
        no_credit = link._frame(R._addr(R.DLCI, 1), R.UIH, payload, credit=None, uih=True)
        with_credit = link._frame(R._addr(R.DLCI, 1), R.UIH | 0x10, payload, credit=7, uih=True)

        # Length field (byte 2) encodes len(payload), NOT len(payload) + 1
        self.assertEqual(no_credit[2] >> 1, len(payload))
        self.assertEqual(with_credit[2] >> 1, len(payload))
        self.assertEqual(len(with_credit), len(no_credit) + 1)

        self.assertEqual(link._parse_uih(no_credit), payload)
        self.assertEqual(link._parse_uih(with_credit), payload)
        self.assertEqual(link.tx_credits, 7)

    def test_pn_before_sabm_and_msc_ordering(self) -> None:
        link = R.L2capRfcomm("00:11:22:33:44:55", timeout=0.5)
        ua_dlc = link._frame(R._addr(R.DLCI, 1), R.UA, uih=False)
        pn_resp = link._frame(
            R._addr(R.MCC_DLCI, 0),
            R.UIH,
            bytes([R._mcc_type(R.PN, 0), R._len8(8)])
            + struct.pack("<BBBBHBB", R.DLCI, 0xE0, 0, 0, 1011, 0, 5),
            uih=True,
        )
        msc_cmd = link._frame(
            R._addr(R.MCC_DLCI, 0),
            R.UIH,
            bytes([R._mcc_type(R.MSC, 1), R._len8(2), R._addr(R.DLCI, 0), R.V24_DV | R.V24_RTR | R.V24_RTC]),
            uih=True,
        )
        fake = _FakeSeqPacketSocket([pn_resp, ua_dlc, msc_cmd])
        link.sock = fake

        link._open_dlc()
        link._modem_status()

        # Verify PN was sent before SABM(DLCI)
        self.assertGreaterEqual(len(fake.tx), 3)
        # tx[0] = MCC PN (DLCI 0, UIH), tx[1] = SABM (DLCI 2, ctrl 0x3F)
        self.assertEqual((fake.tx[0][0] & 0xFC) >> 2, R.MCC_DLCI)
        self.assertEqual(fake.tx[1][1] & 0xEF, R.SABM)
        self.assertEqual((fake.tx[1][0] & 0xFC) >> 2, R.DLCI)
        self.assertEqual(link.tx_credits, 5)


if __name__ == "__main__":
    unittest.main()
