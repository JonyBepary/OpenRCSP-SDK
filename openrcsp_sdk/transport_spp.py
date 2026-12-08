"""RCSP over SPP/RFCOMM — the transport the vendor app actually uses.

Verified against a real HOCO EQ34 Plus ANC on 2026-12-08: the phone app talks to
the buds on RFCOMM channel 1 (PSM 0x0003, DLCI 2), carrying plain RCSP frames.
BLE (`ae00`) exists on the device but the firmware ignores RCSP there.

Captured session (see REPORT.md §11):

    >> 0x06 DisconnectClassicBluetooth    sn=0   01
    >> 0x03 GetTargetInfo                 sn=75  ffffffff 00
    << 0x03                               sn=75  LTVs: proto 2.0, authKey,
                                                  projectCode "jl_sdk_ac697_publish",
                                                  MTU 272/540, name, firmware
    >> 0x07 GetSysInfo mask 0x04          sn=76  ff 00000004
    >> 0xC1 GetADVInfo                    sn=77  ffffffff
    << 0xC2 NotifyAdvInfo                 sn=4   05d6... (VID 0x05D6)
    >> 0xC0 SetADVInfo                    sn=79  02 04 01
    >> 0x08 SetSysInfo EQ                 sn=83  ff 0c 04 00 08 08 04 00 00 00 00 02 02
    << 0x09 UpdateSysInfo                 sn=5   ff 0c 04 00 00 00 00 00 00 00 00
"""

from __future__ import annotations

import socket
import struct
import time
from typing import List, Optional, Tuple

from .protocol import Frame, FrameDecoder, encode_command

RFCOMM_CHANNEL = 1          # verified: DLCI 2 -> server channel 1
SPP_SERVICE_UUID = "0000ae00-0000-1000-8000-00805f9b34fc"


class SppTransport:
    """Blocking RFCOMM transport with frame reassembly.

    Minimal by design: it exposes `send_frame` / `poll`, so it can be driven by
    an event loop or a thread in a ported implementation.
    """

    def __init__(self, address: str, channel: int = RFCOMM_CHANNEL, connect_timeout: float = 10.0):
        self.address = address
        self.channel = channel
        self.connect_timeout = connect_timeout
        self.sock: Optional[socket.socket] = None
        self.decoder = FrameDecoder()
        self._sn = 0x40

    # ---------------------------------------------------------------- lifecycle

    def open(self, retries: int = 4, retry_delay: float = 3.0) -> None:
        last: Optional[Exception] = None
        for _ in range(retries):
            s = socket.socket(
                socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM
            )
            s.settimeout(self.connect_timeout)
            try:
                s.connect((self.address, self.channel))
            except OSError as exc:
                last = exc
                s.close()
                time.sleep(retry_delay)
                continue
            s.settimeout(0.5)
            self.sock = s
            return
        raise RuntimeError(
            f"cannot open RFCOMM ch{self.channel} to {self.address}: {last}"
        )

    def close(self) -> None:
        if self.sock is not None:
            try:
                self.sock.close()
            finally:
                self.sock = None

    def __enter__(self) -> "SppTransport":
        self.open()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------------ framing

    def send_frame(self, opcode: int, payload: bytes = b"", has_response: bool = True) -> int:
        """Send one command; returns the sequence number used."""
        self._sn = (self._sn + 1) & 0xFF
        if self.sock is None:
            raise RuntimeError("transport not open")
        self.sock.sendall(
            encode_command(opcode, payload, sn=self._sn, has_response=has_response)
        )
        return self._sn

    def poll(self, wait: float = 0.5) -> List[Frame]:
        """Read whatever arrives within `wait` seconds and return decoded frames."""
        if self.sock is None:
            raise RuntimeError("transport not open")
        buf = b""
        end = time.time() + wait
        while time.time() < end:
            try:
                chunk = self.sock.recv(1024)
            except socket.timeout:
                continue
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
        return self.decoder.feed(buf) if buf else []

    def request(
        self, opcode: int, payload: bytes = b"", wait: float = 2.0
    ) -> Tuple[Optional[Frame], List[Frame]]:
        """Send a command and collect (response, notifications)."""
        sn = self.send_frame(opcode, payload)
        notes: List[Frame] = []
        end = time.time() + wait
        while time.time() < end:
            for frame in self.poll(0.25):
                if frame.is_command:
                    notes.append(frame)
                elif frame.sn == sn:
                    return frame, notes
        return None, notes


def handshake(transport: SppTransport) -> dict:
    """GetTargetInfo (0x03) with mask -1 and platform 0, parsed into LTV dict."""
    from .protocol import parse_ltv

    frame, notes = transport.request(0x03, b"\xff\xff\xff\xff\x00", wait=3.0)
    _ = notes
    if frame is None:
        return {}
    return {a.type: a.data for a in parse_ltv(frame.payload)}
