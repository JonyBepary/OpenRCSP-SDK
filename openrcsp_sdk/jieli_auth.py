"""JieLi RCSP mutual authentication (Bluetooth legacy pairing E1 / SAFER+).

The buds drop every `FE DC BA … EF` frame until the raw challenge/response
exchange below completes on the SPP channel (see PROTOCOL.md §11.2):

    Host   -> FE DC BA C0 06 00 02 00 01 EF      (auth reset)
    Host   -> 00 || host_challenge[16]
    Device -> 01 || E1(host_challenge)[16]
    Host   -> 02 70 61 73 73                      ("pass")
    Device -> 00 || device_challenge[16]
    Host   -> 01 || E1(device_challenge)[16]
    Device -> 02 70 61 73 73                      ("pass")   -> RCSP unlocked

`E1` is the Bluetooth Core legacy-pairing function (Vol 2 Part H §5) run with
JieLi's fixed key and pseudo-address.  This implementation is vendored from
`atgabara/jlab-movie-mode-keeper` (MIT, Copyright (c) 2026 GO Pop ANC Movie Mode
contributors); it reproduces the three published vectors in `selftest()`.
"""

from __future__ import annotations

from typing import List, Optional

AUTH_KEY = bytes.fromhex("06775f87918dd423005df1d8cf0c142b")
AUTH_ADDR = bytes.fromhex("112233332211")
RESET_AUTH = bytes.fromhex("fedcbac00600020001ef")
PASS = b"\x02pass"

# --- Compact Bluetooth E1 implementation ---------------------------------
_EXP45 = [pow(45, i, 257) % 256 for i in range(256)]
_POS = {v: i for i, v in enumerate(_EXP45)}
_MIX_POS = {0, 3, 4, 7, 8, 11, 12, 15}
_PERM = (8, 11, 12, 15, 2, 1, 6, 5, 10, 9, 14, 13, 0, 7, 4, 3)


def _add1(a: bytearray, b: bytearray) -> bytearray:
    return bytearray((a[i] ^ b[i]) if i in _MIX_POS else ((a[i] + b[i]) & 0xFF) for i in range(16))


def _add2(a: bytearray, b: bytearray) -> bytearray:
    return bytearray(((a[i] + b[i]) & 0xFF) if i in _MIX_POS else (a[i] ^ b[i]) for i in range(16))


def _nonlinear(a: bytearray) -> bytearray:
    return bytearray(_EXP45[a[i]] if i in _MIX_POS else _POS[a[i]] for i in range(16))


def _pht(a: bytearray) -> bytearray:
    out = bytearray(16)
    for i in range(0, 16, 2):
        x, y = a[i], a[i + 1]
        out[i] = (2 * x + y) & 0xFF
        out[i + 1] = (x + y) & 0xFF
    return out


def _perm(a: bytearray) -> bytearray:
    return bytearray(a[i] for i in _PERM)


def _biases() -> list[Optional[bytearray]]:
    b: list[Optional[bytearray]] = [None] * 18
    for n in range(2, 18):
        row = bytearray()
        for i in range(16):
            exponent = pow(45, 17 * n + i + 1, 257)
            row.append(pow(45, exponent, 257) % 256)
        b[n] = row
    return b


def _rol3(x: int) -> int:
    return ((x << 3) & 0xFF) | (x >> 5)


def _select(n: int, k17: bytearray) -> bytearray:
    shift = n - 1
    r = k17[shift:] + k17[:shift]
    return bytearray(r[:16])


def _add_bytes(a: bytearray, b: bytearray) -> bytearray:
    return bytearray((x + y) & 0xFF for x, y in zip(a, b))


def _xor_bytes(a: bytearray, b: bytearray) -> bytearray:
    return bytearray(x ^ y for x, y in zip(a, b))


def _key_schedule(key: bytearray) -> list[Optional[bytearray]]:
    keys: list[Optional[bytearray]] = [None] * 18
    biases = _biases()
    parity = 0
    for x in key:
        parity ^= x
    state = bytearray(key) + bytearray([parity])
    keys[1] = _select(1, state)
    for n in range(2, 18):
        state = bytearray(_rol3(x) for x in state)
        keys[n] = _add_bytes(_select(n, state), biases[n])  # type: ignore[arg-type]
    return keys


def _key_tilde(k: bytearray) -> bytearray:
    return bytearray([
        (k[0] + 233) & 0xFF, k[1] ^ 229,
        (k[2] + 223) & 0xFF, k[3] ^ 193,
        (k[4] + 179) & 0xFF, k[5] ^ 167,
        (k[6] + 149) & 0xFF, k[7] ^ 131,
        k[8] ^ 233, (k[9] + 229) & 0xFF,
        k[10] ^ 223, (k[11] + 193) & 0xFF,
        k[12] ^ 179, (k[13] + 167) & 0xFF,
        k[14] ^ 149, (k[15] + 131) & 0xFF,
    ])


def _rounds(keys: list[Optional[bytearray]], inp: bytearray, prime: bool) -> bytearray:
    first = bytearray(inp)
    state = bytearray(inp)
    round9 = None
    for r in range(1, 9):
        if prime and r == 3:
            state = _add1(state, first)
        state = _add1(state, keys[2 * r - 1])  # type: ignore[arg-type]
        state = _nonlinear(state)
        state = _add2(state, keys[2 * r])  # type: ignore[arg-type]
        for stage in range(4):
            state = _pht(state)
            if stage != 3:
                state = _perm(state)
        if r == 8:
            round9 = bytearray(state)
    assert round9 is not None
    return _add1(round9, keys[17])  # type: ignore[arg-type]


def jieli_auth(challenge: bytes) -> bytes:
    if len(challenge) != 16:
        raise ValueError("challenge must be exactly 16 bytes")
    k = bytearray(AUTH_KEY)
    rand = bytearray(challenge)
    addr = bytearray(AUTH_ADDR)
    keys = _key_schedule(k)
    a = _rounds(keys, rand, False)
    pre = _xor_bytes(a, rand)
    addr16 = bytearray(addr[i % 6] for i in range(16))
    second_in = _add_bytes(addr16, pre)
    out = _rounds(_key_schedule(_key_tilde(k)), second_in, True)
    return bytes(out)


def _self_test() -> None:
    # Public JieLi test vector.
    assert jieli_auth(bytes.fromhex("abb2cdc69bb454110e827441213ddc87")) == bytes.fromhex(
        "61721f97c869523ccce093d7f849ca02"
    )
    # Two vectors from the supplied GO Pop ANC capture.
    assert jieli_auth(bytes.fromhex("67c6697351ff4aec29cdbaabf2fbe346")) == bytes.fromhex(
        "023a02126fa284879236e9da27ba0b8d"
    )
    assert jieli_auth(bytes.fromhex("1439e36f5cb18111a44538232a5f9ee5")) == bytes.fromhex(
        "f050c81c51dea64adbc55ae692729b0c"
    )


def selftest() -> None:
    """Run the published E1 vectors; raises AssertionError on mismatch."""
    _self_test()
