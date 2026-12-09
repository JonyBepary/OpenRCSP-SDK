"""Tests for openrcsp_sdk.dialect interface and registry."""

from __future__ import annotations

import unittest

from openrcsp_sdk import dialect as D
from openrcsp_sdk import protocol as P
from openrcsp_sdk import state as S


class _MockVendorDialect(D.RcspDialect):
    name = "mock-vendor"
    capabilities = D.DialectCapabilities(requires_rcsp_auth=False, eq_bands=5)

    @classmethod
    def matches(cls, target_info, modalias: str = "") -> bool:
        return target_info.get(10) == b"\x1c\x52\x80\x79"

    def build_refresh_requests(self, state):
        return []

    def build_ensure_anc_requests(self, state):
        return []

    def decode_response(self, opcode, payload, state):
        return {}

    def decode_push(self, frame, state):
        return {}

    def build_set_anc(self, mode, level, state):
        return []

    def build_set_eq_preset(self, preset, state):
        return []

    def build_set_eq_gains(self, gains, state):
        return []

    def build_set_volume(self, volume, state):
        return []


class DialectTests(unittest.TestCase):
    def tearDown(self) -> None:
        if _MockVendorDialect in D._DIALECTS:
            D._DIALECTS.remove(_MockVendorDialect)

    def test_default_dialect_fallback_and_roundtrip(self) -> None:
        d = D.select_dialect({})
        self.assertIsInstance(d, D.DefaultRcspDialect)
        st = S.DeviceState(anc_mode=0, anc_level=0, anc_max=16384)
        reqs = d.build_set_anc(1, 8192, st)
        self.assertEqual(len(reqs), 1)
        self.assertEqual(reqs[0].opcode, P.CMD_SET_SYS_INFO)

        push = P.Frame(
            opcode=P.CMD_NOTIFY_ADV_INFO,
            is_command=True,
            has_response=False,
            sn=1,
            payload=bytes.fromhex("05d680c0e00d2200112233445502605e0065"),
        )
        changes = d.decode_push(push, st)
        self.assertEqual(changes["LeftBattery"], 96)
        self.assertEqual(changes["RightBattery"], 94)

    def test_register_dialect_priority(self) -> None:
        D.register_dialect(_MockVendorDialect)
        selected = D.select_dialect({10: b"\x1c\x52\x80\x79"})
        self.assertIsInstance(selected, _MockVendorDialect)
        self.assertFalse(selected.capabilities.requires_rcsp_auth)
        fallback = D.select_dialect({10: b"\x00\x00\x00\x00"})
        self.assertIsInstance(fallback, D.DefaultRcspDialect)


if __name__ == "__main__":
    unittest.main()
