import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from test_protocol import incoming

from diesel_heater_hcalory_ble import HCALORY, NOTIFY, WRITE
from diesel_heater_hcalory_ble.protocol import button, command, login


class Client:
    def __init__(self, device, disconnected_callback):
        self.services = self
        self.is_connected = True
        self.writes = []
        self.properties = ["notify", "write-without-response"]
        self.max_write_without_response_size = 64

    async def connect(self):
        pass

    async def disconnect(self):
        self.is_connected = False

    def get_service(self, uuid):
        return self

    def get_characteristic(self, uuid):
        assert uuid in (WRITE, NOTIFY)
        return self

    async def start_notify(self, c, cb):
        self.cb = cb

    async def write_gatt_char(self, c, data, response):
        self.writes.append(data)
        if data[7:9] == bytes([10, 12]):
            self.cb(c, incoming(0x0B0C, 6, b17=1))
        else:
            frame = incoming(
                b20=133, b21=1, b22=data[12] if data[7] == 7 else 18, b23=2
            )
            self.cb(c, frame[:20])
            self.cb(c, frame[20:])


class Session(unittest.IsolatedAsyncioTestCase):
    async def test_session(self):
        device = SimpleNamespace(name="dummy", address="demo")
        with (
            TemporaryDirectory() as folder,
            patch(
                "diesel_heater_hcalory_ble.WatchedScanner.find_device_by_address",
                AsyncMock(return_value=device),
            ),
            patch("diesel_heater_hcalory_ble.BleakClient", Client),
        ):
            pin = Path(folder) / "demo"
            pin.write_text("2468")
            pin.chmod(0o600)
            h = HCALORY()
            await h.connect(
                {"pinFile": str(pin), "address": "demo", "allow": ["setTargetC"]}
            )
            stream = h.observe()
            self.assertEqual((await asyncio.wait_for(anext(stream), 1))["targetC"], 18)
            with self.assertRaises(ValueError):
                await h.apply("stop", True)
            await h.apply("setTargetC", 20)
            self.assertEqual((await anext(stream))["targetC"], 20)
            self.assertEqual(
                h.client.writes,
                [
                    login("2468"),
                    button(0),
                    bytes.fromhex("00020001000100070600000214001c"),
                ],
            )
            await h.disconnect()

    async def test_delayed_write_limit_after_login(self):
        class SlowClient(Client):
            async def write_gatt_char(self, c, data, response):
                if not self.writes:
                    self.max_write_without_response_size = 20
                    asyncio.get_running_loop().call_later(
                        0.01, setattr, self, "max_write_without_response_size", 22
                    )
                await super().write_gatt_char(c, data, response)

        with (
            TemporaryDirectory() as folder,
            patch(
                "diesel_heater_hcalory_ble.WatchedScanner.find_device_by_address",
                AsyncMock(return_value=SimpleNamespace(address="demo")),
            ),
            patch("diesel_heater_hcalory_ble.BleakClient", SlowClient),
        ):
            pin = Path(folder) / "demo"
            pin.write_text("2468")
            pin.chmod(0o600)
            h = HCALORY()
            self.addAsyncCleanup(h.disconnect)
            await h.connect({"pinFile": str(pin), "address": "demo"})
            sample = await asyncio.wait_for(anext(h.observe()), 1)
            self.assertEqual(sample["targetC"], 18)
            self.assertEqual(h.client.writes, [login("2468"), button(0)])
            self.assertFalse(h.capabilities()["operations"])

    async def test_short_limit_never_splits_or_sends(self):
        h = HCALORY()
        h.output = h.client = Client(None, None)
        h.output.max_write_without_response_size = 20
        with (
            patch("diesel_heater_hcalory_ble._WRITE_WAIT", 0.01),
            self.assertLogs("diesel_heater_hcalory_ble", level="WARNING") as logs,
        ):
            with self.assertRaisesRegex(ConnectionError, "Insufficient"):
                await h._wait_for_status_capacity()
            with self.assertRaisesRegex(ConnectionError, "payload too large"):
                await h.write(button(0))
        self.assertIn("needs 22 bytes, reported limit 20", logs.output[0])
        self.assertEqual(h.client.writes, [])
        self.assertFalse(h.ready)
        self.assertFalse(h.tasks)

    async def test_disconnect_during_negotiation(self):
        h = HCALORY()
        h.output = h.client = Client(None, None)
        h.output.max_write_without_response_size = 20
        asyncio.get_running_loop().call_soon(setattr, h.client, "is_connected", False)
        with self.assertRaisesRegex(ConnectionError, "Disconnected"):
            await asyncio.wait_for(h._wait_for_status_capacity(), 1)
        self.assertEqual(h.client.writes, [])

    def test_guards(self):
        t = incoming(b20=133, b21=1, b22=20, b23=1)
        gear = incoming(b20=133, b21=2, b22=4)
        self.assertEqual(command(t, "setAutoStartStop", False), button(5))
        self.assertEqual(command(gear, "setGear", 10)[12], 10)
        self.assertEqual(command(t, "setMode", "gear"), button(7))
        self.assertEqual(command(t, "stop", True), button(1))
        self.assertEqual(command(incoming(), "start", True), button(2))
        for args in [
            (gear, "setGear", 11),
            (t, "setAutoStartStop", True),
            (t, "start", True),
            (gear, "setTargetC", 20),
            (incoming(b20=240), "setTargetC", 20),
        ]:
            with self.assertRaises(ValueError):
                command(*args)
