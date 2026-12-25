import asyncio
import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import AsyncMock, Mock, patch

from bleak.exc import BleakError

from diesel_heater_hcalory_ble import WRITE
from diesel_heater_hcalory_ble.diagnose import diagnose


class FakeBlueZ:
    __module__ = "bleak.backends.bluezdbus.client"


class Diagnostic(unittest.IsolatedAsyncioTestCase):
    async def test_retry_read_only_and_redacted(self):
        async def readings():
            for _ in range(5):
                yield {"ambientC": 21}

        first, second = Mock(), Mock()
        first.connect = AsyncMock(
            side_effect=BleakError("failed to discover services PRIVATE")
        )
        first.stage = "scan"
        second.connect = AsyncMock()
        first.disconnect = AsyncMock()
        second.disconnect = AsyncMock()
        second.observe.return_value = readings()
        binding = {
            "address": "PRIVATE",
            "pinFile": "PRIVATE",
            "allow": ["start"],
            "allowSchedule": True,
        }
        with (
            patch(
                "diesel_heater_hcalory_ble.diagnose.Probe", side_effect=[first, second]
            ),
            patch("asyncio.sleep", AsyncMock()),
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertTrue(await diagnose(binding))
        self.assertNotIn("PRIVATE", out.getvalue())
        self.assertIn("disconnected during service discovery", out.getvalue())
        self.assertEqual(out.getvalue().count("Reading"), 5)
        for h in (first, second):
            h.connect.assert_awaited_once_with(
                {**binding, "allow": [], "allowSchedule": False}
            )
            h.disconnect.assert_awaited_once()
            h.apply.assert_not_called()

    async def test_probe_session(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace

        from test_session import Client

        class FiveFrames(Client):
            async def write_gatt_char(self, c, data, response):
                await super().write_gatt_char(c, data, response)
                if len(data) == 22:
                    from test_protocol import incoming

                    for _ in range(4):
                        self.cb(c, incoming(b20=133, b21=1, b22=18, b23=2))

        with (
            TemporaryDirectory() as folder,
            patch(
                "diesel_heater_hcalory_ble.WatchedScanner.find_device_by_address",
                AsyncMock(return_value=SimpleNamespace(address="demo")),
            ),
            patch("diesel_heater_hcalory_ble.BleakClient", FiveFrames),
            redirect_stdout(io.StringIO()) as out,
        ):
            pin = Path(folder) / "pin"
            pin.write_text("2468")
            pin.chmod(0o600)
            self.assertTrue(await diagnose({"address": "demo", "pinFile": str(pin)}))
        self.assertIn("status request bytes 22 limit 64", out.getvalue())
        self.assertEqual(out.getvalue().count("Reading"), 5)
        self.assertNotIn("2468", out.getvalue())

    async def test_mtu_probe_only_measures_and_keeps_short_link_blocked(self):
        from types import SimpleNamespace

        from test_protocol import incoming

        from diesel_heater_hcalory_ble.diagnose import Probe

        for mtu in (23, 24):
            probe = Probe()
            probe.output = SimpleNamespace(
                uuid=WRITE,
                handle=2,
                obj=("/test/bdf7", {}),
                properties=["write-without-response"],
                max_write_without_response_size=20,
            )
            probe.queue = asyncio.Queue()
            probe.queue.put_nowait((0, incoming(b20=133, b21=1, b22=18, b23=2)))
            probe.queue.put_nowait(None)
            probe.client = Mock(is_connected=True, mtu_size=mtu)
            probe.client.services.get_characteristic.return_value = probe.output
            acquire = AsyncMock(return_value=mtu)
            probe.client._backend = FakeBlueZ()
            probe.client._backend._bus = object()
            with (
                patch("diesel_heater_hcalory_ble._acquire_write", acquire),
                patch("diesel_heater_hcalory_ble._WRITE_WAIT", 0.01),
                redirect_stdout(io.StringIO()) as out,
                self.assertLogs("diesel_heater_hcalory_ble", level="WARNING"),
                self.assertRaisesRegex(ConnectionError, "Insufficient"),
            ):
                await probe._wait_for_status_capacity()
            acquire.assert_awaited_once()
            probe.client.write_gatt_char.assert_not_called()
            self.assertIn(
                f"ATT MTU {mtu} payload {mtu - 3} Bleak limit 20", out.getvalue()
            )
            self.assertIn("frames since login: 1", out.getvalue())
            self.assertFalse(probe.ready)

    async def test_verified_session_allows_only_required_size(self):
        from types import SimpleNamespace

        from diesel_heater_hcalory_ble.diagnose import Probe
        from diesel_heater_hcalory_ble.protocol import button

        for mtu in (25, 247):
            h = Probe()
            h.output = SimpleNamespace(
                uuid=WRITE,
                handle=2,
                obj=("/test/bdf7", {}),
                properties=["write-without-response"],
                max_write_without_response_size=20,
            )
            client = h.client = Mock(is_connected=True, mtu_size=mtu)
            client._backend = FakeBlueZ()
            client._backend._bus = object()
            client.services.characteristics = {1: Mock(), 2: h.output}
            client.services.get_characteristic.side_effect = (
                client.services.characteristics.get
            )
            acquire = AsyncMock(return_value=mtu)
            client.write_gatt_char = AsyncMock()
            client.disconnect = AsyncMock()
            with (
                redirect_stdout(io.StringIO()),
                self.assertLogs("diesel_heater_hcalory_ble", level="WARNING"),
            ):
                with patch("diesel_heater_hcalory_ble._acquire_write", acquire):
                    await h._wait_for_status_capacity()
                acquire.assert_awaited_once_with(client._backend._bus, "/test/bdf7")
                h.ready = True
                await h.write(button(0))
                client.write_gatt_char.assert_awaited_once_with(
                    h.output, button(0), response=False
                )
                with self.assertRaises(ConnectionError):
                    await h.write(bytes(23))
                h.client = Mock(is_connected=True)
                self.assertEqual(h._write_limit(), 20)
                h.client = client
                await h.disconnect()
                self.assertEqual(h._write_limit(), 20)

    async def test_skip_other_characteristic_and_failed_acquisition(self):
        from types import SimpleNamespace

        from diesel_heater_hcalory_ble import HCALORY

        h = HCALORY()
        h.output = SimpleNamespace(
            uuid=WRITE,
            handle=2,
            obj=("/test/bdf7", {}),
            properties=["write-without-response"],
            max_write_without_response_size=20,
        )
        h.client = Mock(is_connected=True, mtu_size=247)
        h.client._backend = FakeBlueZ()
        h.client._backend._bus = object()
        with (
            patch(
                "diesel_heater_hcalory_ble._acquire_write",
                side_effect=BleakError("PRIVATE"),
            ) as acquire,
            self.assertLogs("diesel_heater_hcalory_ble", level="WARNING") as logs,
        ):
            h.client.services.get_characteristic.return_value = Mock()
            self.assertIsNone(await h._bluez_mtu())
            acquire.assert_not_called()
            h.client.services.get_characteristic.return_value = h.output
            self.assertIsNone(await h._bluez_mtu())
            acquire.assert_awaited_once()
        self.assertNotIn("PRIVATE", str(logs.output))
        self.assertEqual(h._write_limit(), 20)
