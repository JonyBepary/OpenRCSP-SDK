"""JieLi RcspAuth (Bluetooth E1) tests — pure crypto, no hardware."""

from __future__ import annotations

import unittest

from openrcsp_sdk.jieli_auth import (
    AUTH_ADDR,
    AUTH_KEY,
    PASS,
    RESET_AUTH,
    jieli_auth,
    selftest,
)

# Published vectors (see PROTOCOL.md §11.2)
VECTORS = [
    ("abb2cdc69bb454110e827441213ddc87", "61721f97c869523ccce093d7f849ca02"),
    ("67c6697351ff4aec29cdbaabf2fbe346", "023a02126fa284879236e9da27ba0b8d"),
    ("1439e36f5cb18111a44538232a5f9ee5", "f050c81c51dea64adbc55ae692729b0c"),
]


class E1Tests(unittest.TestCase):
    def test_published_vectors(self) -> None:
        for challenge_hex, expected_hex in VECTORS:
            with self.subTest(challenge=challenge_hex):
                self.assertEqual(jieli_auth(bytes.fromhex(challenge_hex)).hex(),
                                 expected_hex)

    def test_module_selftest(self) -> None:
        selftest()          # raises on mismatch

    def test_output_is_16_bytes_and_deterministic(self) -> None:
        challenge = bytes(range(16))
        out = jieli_auth(challenge)
        self.assertEqual(len(out), 16)
        self.assertEqual(out, jieli_auth(challenge))
        self.assertNotEqual(out, jieli_auth(bytes(16)))

    def test_rejects_wrong_length(self) -> None:
        with self.assertRaises(ValueError):
            jieli_auth(b"\x00" * 15)

    def test_protocol_constants(self) -> None:
        self.assertEqual(RESET_AUTH.hex(), "fedcbac00600020001ef")
        self.assertEqual(PASS, b"\x02pass")
        self.assertEqual(AUTH_KEY.hex(), "06775f87918dd423005df1d8cf0c142b")
        self.assertEqual(AUTH_ADDR.hex(), "112233332211")


if __name__ == "__main__":
    unittest.main()
