import unittest

from diesel_heater_hcalory_ble.protocol import Framer, button, decode, login


def incoming(kind=0x2303, size=30, **fields):
    b = (
        bytearray.fromhex("00010001000100")
        + kind.to_bytes(2, "big")
        + bytes([0, 0, size])
        + bytes(size)
    )
    for k, v in fields.items():
        b[int(k[1:])] = v
    b.append(sum(b[8:]) % 256)
    return bytes(b)


class Frames(unittest.TestCase):
    def test_chunks(self):
        a = incoming(b20=133, b21=1, b22=20, b23=1, b25=250, b29=1, b31=45)
        f = Framer()
        self.assertEqual(list(f.feed(b"noise" + a[:20])), [])
        self.assertEqual(list(f.feed(a[20:] + a)), [a, a])
        self.assertEqual(decode(a)["ambientC"], -4.5)
        self.assertEqual(decode(a)["state"], "running")
        self.assertEqual(list(f.feed(a[:-1] + bytes([a[-1] ^ 1]) + a)), [a])

    def test_states(self):
        for value, phase in [
            (0, "off"),
            (65, "cooling"),
            (131, "starting"),
            (135, "standby"),
            (240, "fault"),
        ]:
            s = decode(incoming(b20=value, b22=17))
            self.assertEqual(s["state"], phase)
            self.assertEqual(s["targetC"], None if value == 240 else 17)
            self.assertIsNone(s["autoStartStop"])

    def test_heartbeat(self):
        self.assertEqual(
            button(0).hex(), "000200010001000e040000090000000000000000000d"
        )
        with self.assertRaises(ValueError):
            login("invalid")
