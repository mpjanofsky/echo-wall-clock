import unittest

import agt


class FramingTests(unittest.TestCase):
    def test_discover_matches_documented_wire_bytes(self):
        expected = (b"\xf0\x02\x00\x01\x0a\x1d\x0a\x1b\x0a\x0fAlexa.Discovery"
                    b"\x12\x08Discover\x09\x91\xf1")
        self.assertEqual(agt.Framer().frame(agt.discover()), expected)

    def test_escaped_payload_and_checksum_across_chunks(self):
        framer = agt.Framer()
        payload = bytes([agt.STX, agt.ETX, agt.ESC])
        frame = framer.frame(payload)
        escaped_checksum_frame = framer.frame(b"\xee")
        self.assertEqual(escaped_checksum_frame, bytes.fromhex("f0 02 00 02 ee 00 f2 02 f1"))

        deframer = agt.Deframer()
        frames = []
        for byte in frame + escaped_checksum_frame:
            frames.extend(deframer.feed(bytes([byte])))
        self.assertEqual(frames, [(2, 0, 1, payload, True), (2, 0, 2, b"\xee", True)])

    def test_sequence_skips_reserved_bytes_and_wraps(self):
        framer = agt.Framer(first_seq=0xEF)
        frames = b"".join(framer.frame(b"") for _ in range(15))
        self.assertEqual(
            [seq for _, _, seq, _, _ in agt.Deframer().feed(frames)],
            [0xEF, *range(0xF3, 0x100), 0],
        )

    def test_corrupt_frame_does_not_hide_following_frame(self):
        data = bytes.fromhex("99 f0 02 f1 f0 02 00 01 41 00 44 f1")
        good = agt.Framer(first_seq=2).frame(b"B")
        self.assertEqual(
            agt.Deframer().feed(data + good),
            [(2, 0, 1, b"A", False), (2, 0, 2, b"B", True)],
        )


class MessageTests(unittest.TestCase):
    def test_protobuf_wire_types_and_repeated_values(self):
        data = bytes.fromhex("08 ac 02 12 02 6f 6b 1d 78 56 34 12 21 08 07 06 05 04 03 02 01")
        self.assertEqual(
            agt.parse_fields(data),
            [(1, 0, 300), (2, 2, b"ok"), (3, 5, 0x12345678), (4, 1, 0x0102030405060708)],
        )
        self.assertEqual(agt.decode_any(b"\x08\x01\x08\x02"), {"1": [1, 2]})

    def test_malformed_fields(self):
        for data in [b"\x00", b"\x0b", b"\x12\x04ok"]:
            with self.subTest(data=data):
                with self.assertRaises(ValueError):
                    agt.parse_fields(data)
        self.assertEqual(agt.decode_message(b"\x80"), {"raw": "80"})

    def test_directive_headers_and_payloads(self):
        cases = [
            (agt.state_update({"timers": "active", "timeinfo": "now"}),
             "Alexa.Gadget.StateListener", "StateUpdate",
             {"1": [{"1": "timers", "2": "active"}, {"1": "timeinfo", "2": "now"}]}),
            (agt.set_alert("test-token", "TIMER", "2026-01-02T10:00:00+00:00"),
             "Alerts", "SetAlert",
             {"1": "test-token", "2": "TIMER", "3": "2026-01-02T10:00:00+00:00"}),
            (agt.delete_alert("test-token"), "Alerts", "DeleteAlert", {"1": "test-token"}),
            (agt.set_indicator(), "Notifications", "SetIndicator", {"1": 1}),
            (agt.set_indicator(False, True), "Notifications", "SetIndicator", {"2": 1}),
            (agt.clear_indicator(), "Notifications", "ClearIndicator", ""),
        ]
        for data, namespace, name, payload in cases:
            with self.subTest(namespace=namespace, name=name, payload=payload):
                self.assertEqual(
                    agt.decode_message(data),
                    {"namespace": namespace, "name": name, "messageId": None, "payload": payload},
                )

    def test_discovery_response_with_message_id(self):
        data = agt.directive("Alexa.Discovery", "Discover.Response",
                             agt.field_bytes(1, b"test-device"), message_id="fixture")
        self.assertEqual(agt.decode_message(data), {
            "namespace": "Alexa.Discovery", "name": "Discover.Response",
            "messageId": "fixture", "payload": {"1": "test-device"},
        })
