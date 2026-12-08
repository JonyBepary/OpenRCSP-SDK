"""RFCOMM-over-L2CAP transport with JieLi RcspAuth — the working Linux path.

Why not the kernel's RFCOMM (`SOCK_STREAM`/`BTPROTO_RFCOMM`)?  The buds require a
specific RFCOMM bring-up order and a raw authentication exchange that the kernel
socket interface cannot express:

    PN (dlci 2)  ->  DLC SABM  ->  UA  ->  tx MSC  ->  rx MSC + credit frame
    ->  tx MSC reply  ->  RcspAuth (reset, challenge, pass, answer, pass)
    ->  RCSP frames are accepted

Verified against the real HOCO EQ34 Plus ANC (PROTOCOL.md §11.1): after this
sequence `GetTargetInfo`, `GetSysInfo` and `SetSysInfo` all work from Linux.
"""

from __future__ import annotations

import logging
import os
import socket
import struct
import time
from typing import List, Optional, Tuple

from .jieli_auth import PASS, RESET_AUTH, jieli_auth

log = logging.getLogger("hoco.rfcomm")

L2CAP_PSM_RFCOMM = 3
SERVER_CHANNEL = 1
DLCI = SERVER_CHANNEL << 1          # 2
MCC_DLCI = 0

SABM, DISC, UA, DM, UIH = 0x2F, 0x43, 0x63, 0x0F, 0xEF
TEST, FCON, FCOFF, MSC, RPN, RLS, PN, NSC = 0x08, 0x28, 0x18, 0x38, 0x24, 0x14, 0x20, 0x04
V24_DV, V24_IC, V24_RTR, V24_RTC, V24_FC = 0x80, 0x40, 0x08, 0x04, 0x02
RFCOMM_DEFAULT_CREDITS = 7

_CRC = [
    0x00, 0x91, 0xe3, 0x72, 0x07, 0x96, 0xe4, 0x75, 0x0e, 0x9f, 0xed, 0x7c, 0x09, 0x98, 0xea, 0x7b,
    0x1c, 0x8d, 0xff, 0x6e, 0x1b, 0x8a, 0xf8, 0x69, 0x12, 0x83, 0xf1, 0x60, 0x15, 0x84, 0xf6, 0x67,
    0x38, 0xa9, 0xdb, 0x4a, 0x3f, 0xae, 0xdc, 0x4d, 0x36, 0xa7, 0xd5, 0x44, 0x31, 0xa0, 0xd2, 0x43,
    0x24, 0xb5, 0xc7, 0x56, 0x23, 0xb2, 0xc0, 0x51, 0x2a, 0xbb, 0xc9, 0x58, 0x2d, 0xbc, 0xce, 0x5f,
    0x70, 0xe1, 0x93, 0x02, 0x77, 0xe6, 0x94, 0x05, 0x7e, 0xef, 0x9d, 0x0c, 0x79, 0xe8, 0x9a, 0x0b,
    0x6c, 0xfd, 0x8f, 0x1e, 0x6b, 0xfa, 0x88, 0x19, 0x62, 0xf3, 0x81, 0x10, 0x65, 0xf4, 0x86, 0x17,
    0x48, 0xd9, 0xab, 0x3a, 0x4f, 0xde, 0xac, 0x3d, 0x46, 0xd7, 0xa5, 0x34, 0x41, 0xd0, 0xa2, 0x33,
    0x54, 0xc5, 0xb7, 0x26, 0x53, 0xc2, 0xb0, 0x21, 0x5a, 0xcb, 0xb9, 0x28, 0x5d, 0xcc, 0xbe, 0x2f,
    0xe0, 0x71, 0x03, 0x92, 0xe7, 0x76, 0x04, 0x95, 0xee, 0x7f, 0x0d, 0x9c, 0xe9, 0x78, 0x0a, 0x9b,
    0xfc, 0x6d, 0x1f, 0x8e, 0xfb, 0x6a, 0x18, 0x89, 0xf2, 0x63, 0x11, 0x80, 0xf5, 0x64, 0x16, 0x87,
    0xd8, 0x49, 0x3b, 0xaa, 0xdf, 0x4e, 0x3c, 0xad, 0xd6, 0x47, 0x35, 0xa4, 0xd1, 0x40, 0x32, 0xa3,
    0xc4, 0x55, 0x27, 0xb6, 0xc3, 0x52, 0x20, 0xb1, 0xca, 0x5b, 0x29, 0xb8, 0xcd, 0x5c, 0x2e, 0xbf,
    0x10, 0x81, 0xf3, 0x62, 0x17, 0x86, 0xf4, 0x65, 0x1e, 0x8f, 0xfd, 0x6c, 0x19, 0x88, 0xfa, 0x6b,
    0x0c, 0x9d, 0xef, 0x7e, 0x0b, 0x9a, 0xe8, 0x79, 0x02, 0x93, 0xe1, 0x70, 0x05, 0x94, 0xe6, 0x77,
    0x30, 0xa1, 0xd3, 0x42, 0x37, 0xa6, 0xd4, 0x45, 0x3e, 0xaf, 0xdd, 0x4c, 0x39, 0xa8, 0xda, 0x4b,
    0x2c, 0xbd, 0xcf, 0x5e, 0x2b, 0xba, 0xc8, 0x59, 0x22, 0xb3, 0xc1, 0x50, 0x25, 0xb4, 0xc6, 0x57,
]


def crc8(data: bytes) -> int:
    c = _CRC[0xFF ^ data[0]]
    for b in data[1:]:
        c = _CRC[c ^ b]
    return 0xFF - c


def _addr(dlci: int, cr: int) -> int:
    return ((dlci & 0x3F) << 2) | ((cr & 1) << 1) | 0x01


def _mcc_type(type_: int, cr: int) -> int:
    return ((type_ << 2) | ((cr & 1) << 1) | 0x01) & 0xFF


def _len8(n: int) -> int:
    return (n << 1) | 0x01


class L2capRfcomm:
    """Blocking RFCOMM + RcspAuth session over L2CAP PSM 3.

    Typical use::

        link = L2capRfcomm("AA:BB:..")
        link.open()                      # includes authentication
        link.send(b"\\xfe\\xdc\\xba...")   # one RCSP frame (UIH + credit)
        for payload in link.poll(): ...  # RCSP payloads from the device
    """

    def __init__(self, address: str, *, mtu: int = 1011,
                 credits: int = RFCOMM_DEFAULT_CREDITS,
                 flow_ctrl: int = 0xF0, timeout: float = 3.0) -> None:
        self.address = address
        self.mtu = mtu
        self.our_credits = credits          # credits we grant the device
        self.flow_ctrl = flow_ctrl
        self.timeout = timeout
        self.sock: Optional[socket.socket] = None
        self.tx_credits = 0
        self.peer_pn: Optional[dict] = None
        self.authenticated = False
        self._granted = credits             # credits still offered in frames

    # ------------------------------------------------------------------ open

    def open(self, retries: int = 3, delay: float = 2.0, do_auth: bool = True) -> None:
        last: Optional[Exception] = None
        for attempt in range(retries):
            s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_SEQPACKET,
                              socket.BTPROTO_L2CAP)
            s.settimeout(max(self.timeout, 12.0))
            try:
                s.connect((self.address, L2CAP_PSM_RFCOMM))
            except OSError as exc:
                last = exc
                s.close()
                log.info("L2CAP connect attempt %d failed: %s", attempt + 1, exc)
                time.sleep(delay)
                continue
            self.sock = s
            log.debug("L2CAP PSM %d connected to %s", L2CAP_PSM_RFCOMM, self.address)
            break
        if self.sock is None:
            raise ConnectionError(f"cannot open L2CAP PSM 3: {last}")

        self.sock.settimeout(self.timeout)
        self._open_mux()
        self._open_dlc()
        self._modem_status()
        if do_auth:
            self.authenticate()
        self.sock.settimeout(0.4)      # poll-friendly

    def close(self) -> None:
        sock, self.sock = self.sock, None
        if sock is not None:
            try:
                sock.sendall(self._frame(_addr(MCC_DLCI, 1), 0x43 | 0x10))
            except OSError:
                pass
            sock.close()
        self.authenticated = False

    def __enter__(self) -> "L2capRfcomm":
        self.open()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------- framing helpers

    def _frame(self, addr: int, ctrl: int, payload: bytes = b"",
               credit: Optional[int] = None, uih: bool = False) -> bytes:
        body = bytes([addr, ctrl])
        if len(payload) > 127:
            body += struct.pack("<H", len(payload) << 1)
        else:
            body += bytes([_len8(len(payload))])
        if credit is not None:
            body += bytes([credit & 0xFF])
        body += payload
        fcs = crc8(bytes([addr, ctrl])) if uih else crc8(body)
        return body + bytes([fcs])

    def _send(self, addr: int, ctrl: int, payload: bytes = b"",
              credit: Optional[int] = None, uih: bool = False) -> None:
        if self.sock is None:
            raise ConnectionError("link closed")
        raw = self._frame(addr, ctrl, payload, credit, uih)
        log.debug("tx %s", raw.hex())
        self.sock.sendall(raw)

    def _recv(self, timeout: Optional[float] = None) -> Optional[bytes]:
        if self.sock is None:
            return None
        if timeout is not None:
            self.sock.settimeout(timeout)
        try:
            raw = self.sock.recv(2048)
        except socket.timeout:
            return None
        except OSError as exc:
            log.debug("recv failed: %s", exc)
            return None
        log.debug("rx %s", raw.hex())
        return raw or None

    def _mcc(self, type_: int, payload: bytes = b"", cr: int = 1) -> None:
        self._send(_addr(MCC_DLCI, 1), UIH,
                   bytes([_mcc_type(type_, cr), _len8(len(payload))]) + payload,
                   uih=True)

    def _handle_mcc(self, raw: bytes) -> None:
        ctrl = raw[1]
        i = 2
        ln = raw[i]
        if ln & 1:
            length = ln >> 1
            i += 1
        else:
            length = (ln >> 1) | (raw[i + 1] << 7)
            i += 2
        body = raw[i:i + length]
        if len(body) < 2:
            return
        mcc = (body[0] & 0xFC) >> 2
        cr = (body[0] >> 1) & 1
        mcc_len = (body[1] & 0xFE) >> 1
        payload = body[2:2 + mcc_len]
        if mcc == PN and len(payload) >= 8:
            dlci, fc, _pr, _ack, mtu, _rt, credits = struct.unpack("<BBBBHBB", payload[:8])
            self.peer_pn = dict(dlci=dlci, flow_ctrl=fc, mtu=mtu, credits=credits)
            if fc in (0xF0, 0xE0):
                self.tx_credits = credits
            log.debug("PN: fc=0x%02X mtu=%d credits=%d", fc, mtu, credits)
        elif mcc == MSC and len(payload) >= 2:
            if cr:
                self._mcc(MSC, bytes([_addr(DLCI, 0), payload[1]]), cr=0)
        elif mcc == TEST:
            self._mcc(TEST, payload, cr=0)

    def _parse_uih(self, raw: bytes) -> Optional[bytes]:
        """Strip RFCOMM header/credit; returns the information field."""
        ctrl = raw[1]
        dlci = (raw[0] & 0xFC) >> 2
        i = 2
        ln = raw[i]
        if ln & 1:
            length = ln >> 1
            i += 1
        else:
            length = (ln >> 1) | (raw[i + 1] << 7)
            i += 2
        if ctrl & 0x10:            # P/F -> credit octet (outside the length)
            self.tx_credits += raw[i]
            i += 1
        data = raw[i:i + length]
        if dlci == MCC_DLCI:
            self._handle_mcc(raw)
            return None
        return data or None

    # ------------------------------------------------------- bring-up steps

    def _open_mux(self) -> None:
        self._send(_addr(MCC_DLCI, 1), 0x2F | 0x10)     # SABM + P
        end = time.monotonic() + self.timeout
        while time.monotonic() < end:
            raw = self._recv(0.5)
            if raw and (raw[1] & 0xEF) == UA:
                return
        raise ConnectionError("no UA for multiplexer SABM")

    def _open_dlc(self) -> None:
        # PN first (this order matters: the device ignores PN sent after SABM)
        pn = struct.pack("<BBBBHBB", DLCI, self.flow_ctrl, 0, 0, self.mtu, 0,
                         self.our_credits)
        self._mcc(PN, pn, cr=1)
        self._send(_addr(DLCI, 1), 0x2F | 0x10)         # DLC SABM + P
        end = time.monotonic() + self.timeout
        while time.monotonic() < end:
            raw = self._recv(0.5)
            if not raw:
                continue
            if (raw[1] & 0xEF) == UA and ((raw[0] & 0xFC) >> 2) == DLCI:
                return
            if (raw[1] & 0xEF) == UIH:
                self._parse_uih(raw)                    # collect PN reply/credits
        raise ConnectionError("no UA for data DLC")

    def _modem_status(self) -> None:
        v24 = V24_DV | V24_RTR | V24_RTC
        self._mcc(MSC, bytes([_addr(DLCI, 0), v24]), cr=1)
        end = time.monotonic() + 2.5
        while time.monotonic() < end and self.tx_credits == 0:
            raw = self._recv(0.4)
            if raw and (raw[1] & 0xEF) == UIH:
                self._parse_uih(raw)
        log.debug("tx credits=%d", self.tx_credits)
        self._mcc(MSC, bytes([_addr(DLCI, 0), v24]), cr=0)

    # -------------------------------------------------------------- auth

    def authenticate(self, timeout: float = 3.0) -> None:
        """Raw RcspAuth exchange; without it the buds drop every RCSP frame."""
        self._send(_addr(DLCI, 1), UIH | 0x10, RESET_AUTH, credit=33, uih=True)
        time.sleep(0.05)

        challenge = os.urandom(16)
        self._send(_addr(DLCI, 1), UIH, b"\x00" + challenge, uih=True)
        answer = self._read_raw(17, timeout)
        if not answer or answer[0] != 0x01:
            raise ConnectionError("no RcspAuth answer from the device")
        if answer[1:] != jieli_auth(challenge):
            raise ConnectionError("device auth answer failed local E1 verification")

        self._send(_addr(DLCI, 1), UIH | 0x10, PASS, credit=1, uih=True)
        dev = self._read_raw(17, timeout)
        if not dev or dev[0] != 0x00:
            raise ConnectionError("no device challenge")
        self._send(_addr(DLCI, 1), UIH | 0x10, b"\x01" + jieli_auth(dev[1:]),
                   credit=1, uih=True)
        result = self._read_raw(5, timeout)
        if result != PASS:
            raise ConnectionError(f"authentication rejected: {result.hex() if result else 'none'}")
        self.authenticated = True
        log.info("RcspAuth complete")

    def _read_raw(self, n: int, timeout: float) -> Optional[bytes]:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            raw = self._recv(0.4)
            if not raw:
                continue
            if (raw[1] & 0xEF) != UIH:
                continue
            data = self._parse_uih(raw)
            if data and len(data) == n:
                return data
        return None

    # -------------------------------------------------------------- data

    def send(self, payload: bytes, *, pf: bool = True) -> None:
        """Send one RCSP frame as UIH data (with a credit octet when pf)."""
        if self.tx_credits <= 0:
            end = time.monotonic() + 1.5
            while time.monotonic() < end and self.tx_credits <= 0:
                raw = self._recv(0.3)
                if raw and (raw[1] & 0xEF) == UIH:
                    self._parse_uih(raw)
        credit = self.our_credits if pf else None
        self._send(_addr(DLCI, 1), UIH | (0x10 if pf else 0), payload,
                   credit=credit, uih=True)
        if self.tx_credits > 0:
            self.tx_credits -= 1

    def poll(self, timeout: float = 0.5) -> List[bytes]:
        """Collect RCSP payloads that arrive within `timeout` seconds."""
        out: List[bytes] = []
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            raw = self._recv(0.2)
            if not raw:
                continue
            if (raw[1] & 0xEF) != UIH:
                continue
            data = self._parse_uih(raw)
            if data:
                out.append(data)
        return out
