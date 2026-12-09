"""Tests for openrcsp_sdk.eq biquad math, presets, and Linux exporters."""

from __future__ import annotations

import unittest

from openrcsp_sdk import eq as E


class EqTests(unittest.TestCase):
    def test_clamp_gains_and_presets(self) -> None:
        self.assertEqual(E.clamp_gains([-20, -12.4, 0, 11.6, 99]), [-12, -12, 0, 12, 12])
        self.assertEqual(len(E.preset_gains(1)), E.EQ_BANDS)
        self.assertEqual(E.preset_name(4), "Jazz")
        with self.assertRaises(KeyError):
            E.preset_gains(99)

    def test_peaking_biquad_validation(self) -> None:
        with self.assertRaises(ValueError):
            E.peaking_biquad(1000.0, 6.0, 1.5, 0.0)
        b0, b1, b2, a1, a2 = E.peaking_biquad(1000.0, 0.0, 1.5, 48000.0)
        self.assertAlmostEqual(b0, 1.0, places=6)
        self.assertAlmostEqual(b1, a1, places=6)
        self.assertAlmostEqual(b2, a2, places=6)

    def test_curve_db_flat_and_peaking(self) -> None:
        flat = E.curve_db([0] * E.EQ_BANDS)
        self.assertEqual(len(flat), 64)
        for _f, db in flat:
            self.assertAlmostEqual(db, 0.0, places=6)

        gains = [0, 0, 0, 0, 0, 6, 0, 0, 0, 0]  # +6 dB at 1 kHz
        pts = [100.0, 1000.0, 10000.0]
        resp = dict(E.curve_db(gains, points=pts))
        self.assertAlmostEqual(resp[1000.0], 6.0, places=1)
        self.assertLess(abs(resp[100.0]), 0.5)
        self.assertLess(abs(resp[10000.0]), 0.5)

    def test_exporters(self) -> None:
        gains = E.preset_gains(1)
        pw = E.export_pipewire(gains, label="openrcsp-test")
        self.assertIn("libpipewire-module-filter-chain", pw)
        self.assertIn("bq_peaking", pw)
        self.assertIn("eq_9", pw)

        cdsp = E.export_camilladsp(gains, name="openrcsp-test")
        self.assertIn("filters:", cdsp)
        self.assertIn("type: Peaking", cdsp)
        self.assertIn("pipeline:", cdsp)
        self.assertIn("id: eq_9", cdsp)


if __name__ == "__main__":
    unittest.main()
