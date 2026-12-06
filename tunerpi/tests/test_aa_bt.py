import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import aa_bt  # noqa: E402


class FakePhone(unittest.TestCase):
    def test_handshake(self):
        sess = aa_bt.Session('10.42.0.1', 5277, 'TunerPi-AA', 'secret', 'DC:A6:32:80:DF:20', log=lambda m: None)
        msgs, _ = aa_bt.parse_frames(sess.hello())
        self.assertEqual(msgs[0][0], aa_bt.WIFI_START_REQUEST)
        self.assertIn(b'10.42.0.1', msgs[0][1])
        self.assertTrue(msgs[0][1].endswith(bytes([0x10]) + aa_bt.varint(5277)))   # field 2 = port
        # the phone asks for Wi-Fi info, arriving split across two reads
        req = aa_bt.frame(aa_bt.WIFI_INFO_REQUEST)
        self.assertEqual(sess.feed(req[:2]), b'')
        reply, _ = aa_bt.parse_frames(sess.feed(req[2:]))
        self.assertEqual(reply[0][0], aa_bt.WIFI_INFO_RESPONSE)
        for needle in (b'TunerPi-AA', b'secret', b'DC:A6:32:80:DF:20'):
            self.assertIn(needle, reply[0][1])
        self.assertTrue(reply[0][1].endswith(bytes([0x20, 8, 0x28, 1])))           # WPA2, dynamic AP
        sess.feed(aa_bt.frame(aa_bt.WIFI_START_RESPONSE, b'\x08\x00'))
        sess.feed(aa_bt.frame(aa_bt.WIFI_CONNECT_STATUS, b'\x08\x00'))
        self.assertTrue(sess.done)


if __name__ == '__main__':
    unittest.main()
