"""RTC alarm codecs: alarm list, delete/stop, audition, 0x25 bell args."""

from __future__ import annotations

import unittest

from openrcsp_sdk import alarm as A
from openrcsp_sdk.protocol import Attr


class AlarmListTests(unittest.TestCase):
    def test_legacy_entry_layout(self) -> None:
        entry = A.AlarmEntry(index=1, open=True, repeat_mode=2, hour=7, minute=30,
                             name="Wake")
        payload = A.encode_alarm_list([entry])
        # op=0 | count=1 | index | open | repeat | hour | min | nameLen | name
        self.assertEqual(payload.hex(), "0001" "01010207" "1e" "04" "57616b65")
        self.assertEqual(A.decode_alarm_list(payload), [entry])

    def test_v1_entry_with_bell_fields(self) -> None:
        entry = A.AlarmEntry(index=2, hour=8, minute=15, name="B",
                             version=A.ALARM_VERSION_BELL,
                             bell_type=3, dev_index=1, bell_cluster=0x00010203,
                             bell_name="Bells")
        payload = A.encode_alarm_list([entry], version=A.ALARM_VERSION_BELL)
        self.assertEqual(
            payload.hex(),
            "0001" "02" "01" "00" "08" "0f" "01" "42"
            "03" "01" "00010203" "05" "42656c6c73")
        back = A.decode_alarm_list(payload, version=A.ALARM_VERSION_BELL)
        self.assertEqual(back, [entry])

    def test_multiple_entries(self) -> None:
        entries = [A.AlarmEntry(index=i, hour=6 + i, name=f"a{i}") for i in range(3)]
        payload = A.encode_alarm_list(entries)
        self.assertEqual(payload[1], 3)
        self.assertEqual(A.decode_alarm_list(payload), entries)

    def test_closed_alarm(self) -> None:
        entry = A.AlarmEntry(index=0, open=False, name="x")
        self.assertEqual(A.decode_alarm_list(A.encode_alarm_list([entry]))[0].open, False)

    def test_validation(self) -> None:
        with self.assertRaises(ValueError):
            A.AlarmEntry(hour=24).encode()
        with self.assertRaises(ValueError):
            A.AlarmEntry(minute=60).encode()
        with self.assertRaises(ValueError):
            A.AlarmEntry(index=256).encode()
        with self.assertRaises(ValueError):
            A.AlarmEntry(name="x" * 300).encode()

    def test_truncated_entry(self) -> None:
        with self.assertRaises(ValueError):
            A.AlarmEntry.decode(b"\x01\x01\x02")
        with self.assertRaises(ValueError):
            A.AlarmEntry.decode(b"\x01\x01\x02\x03\x04\x05")     # name missing

    def test_describe(self) -> None:
        self.assertEqual(A.AlarmEntry(index=1, hour=7, minute=5, name="Wake").describe(),
                         "#1 07:05 on repeat=0 'Wake'")

    def test_empty_list(self) -> None:
        payload = A.encode_alarm_list([])
        self.assertEqual(payload.hex(), "0000")
        self.assertEqual(A.decode_alarm_list(payload), [])


class DeleteStopTests(unittest.TestCase):
    def test_delete(self) -> None:
        self.assertEqual(A.encode_delete([1, 2]).hex(), "01020102")
        decoded = A.decode_alarm_list(A.encode_delete([5]))
        self.assertEqual([e.index for e in decoded], [5])

    def test_stop(self) -> None:
        self.assertEqual(A.stop_payload(), b"\x02")
        self.assertEqual(A.stop_alarm_attr().type, A.ATTR_RTC_ALARM)
        self.assertEqual(A.stop_alarm_attr().data, b"\x02")

    def test_attrs(self) -> None:
        attr = A.alarm_list_attr([A.AlarmEntry(index=3)])
        self.assertEqual(attr.type, A.ATTR_RTC_ALARM)
        self.assertEqual(attr.data[0], A.OP_ADD_OR_MODIFY)
        self.assertEqual(A.delete_alarm_attr([4]).data[0], A.OP_DELETE)

    def test_decode_ignores_short_delete_tail(self) -> None:
        decoded = A.decode_alarm_list(bytes([A.OP_DELETE, 5]) + bytes([1]))
        self.assertEqual([e.index for e in decoded], [1])


class AuditionTests(unittest.TestCase):
    def test_payload(self) -> None:
        attr = A.audition_attr(2, 5, 0x01020304)
        self.assertEqual(attr.type, A.ATTR_RTC_AUDITION)
        self.assertEqual(attr.data.hex(), "01020501020304")
        self.assertEqual(A.parse_audition(attr.data), (2, 5, 0x01020304))

    def test_short_payload(self) -> None:
        self.assertIsNone(A.parse_audition(b"\x01\x02"))


class BellArgTests(unittest.TestCase):
    def test_record_layout(self) -> None:
        arg = A.BellArg(index=3, count=5, interval=2, duration=9,
                        can_set_interval=False)
        self.assertEqual(arg.encode().hex(), "0403850289")

    def test_roundtrip_flags(self) -> None:
        arg = A.BellArg(index=1, count=7, interval=3, duration=11,
                        can_set_count=False, can_set_interval=True,
                        can_set_duration=False)
        self.assertEqual(A.BellArg.decode(arg.encode()), arg)

    def test_values_clamped_to_15(self) -> None:
        arg = A.BellArg(index=0, count=99, interval=99, duration=99)
        self.assertEqual(A.BellArg.decode(arg.encode()).count, 15)

    def test_record_too_short(self) -> None:
        with self.assertRaises(ValueError):
            A.BellArg.decode(b"\x04\x01")

    def test_list_framing(self) -> None:
        args = [A.BellArg(index=1, count=1), A.BellArg(index=2, count=2)]
        payload = A.encode_bell_args(args)
        # [len=4][index][count|0x80][interval|0x80][duration|0x80]
        self.assertEqual(payload.hex(), "0401818080" "0402828080")
        self.assertEqual(A.decode_bell_args(payload), args)

    def test_truncated_tail_ignored(self) -> None:
        payload = A.encode_bell_args([A.BellArg(index=1)]) + b"\x04\x02"
        decoded = A.decode_bell_args(payload)
        self.assertEqual(len(decoded), 1)

    def test_empty(self) -> None:
        self.assertEqual(A.decode_bell_args(b""), [])

    def test_xm25_payloads(self) -> None:
        self.assertEqual(A.read_bell_args_payload(3).hex(), "0003")
        arg = A.BellArg(index=3, count=5, interval=2, duration=9,
                        can_set_interval=False)
        self.assertEqual(A.set_bell_args_payload(arg).hex(), "01" "0403850289")


class ConstantsTests(unittest.TestCase):
    def test_attribute_ids(self) -> None:
        self.assertEqual((A.ATTR_RTC_TIME, A.ATTR_RTC_ALARM, A.ATTR_RTC_STOP,
                          A.ATTR_RTC_VERSION, A.ATTR_RTC_DEFAULT_BELLS,
                          A.ATTR_RTC_AUDITION, A.ATTR_RTC_EXPAND_FLAG),
                         (0, 1, 3, 4, 5, 6, 7))
        self.assertEqual(A.FUNC_RTC, 2)

    def test_masks(self) -> None:
        self.assertEqual(A.ALARM_LIST_MASK, 146)
        self.assertEqual(A.DEFAULT_BELL_LIST_MASK, 32)

    def test_ops(self) -> None:
        self.assertEqual((A.OP_ADD_OR_MODIFY, A.OP_DELETE, A.OP_STOP), (0, 1, 2))


if __name__ == "__main__":
    unittest.main()
