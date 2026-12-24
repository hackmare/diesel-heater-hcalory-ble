import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from bleak import BleakScanner
from bleak.exc import BleakDBusError

from diesel_heater_hcalory_ble import HCALORY
from diesel_heater_hcalory_ble.watchdog import DiscoveryFailure, WatchedScanner


class Watchdog(unittest.IsolatedAsyncioTestCase):
    async def test_blocked_start_and_stop(self):
        for method in ("start", "stop"):
            released = asyncio.Event()

            async def hang(released=released):
                try:
                    await asyncio.Future()
                finally:
                    released.set()

            with (
                patch.object(BleakScanner, method, AsyncMock(side_effect=hang)),
                patch(
                    "diesel_heater_hcalory_ble.watchdog." + method.upper() + "_SECONDS",
                    0.01,
                ),
            ):
                scanner = object.__new__(WatchedScanner)
                with self.assertRaises(DiscoveryFailure) as err:
                    await asyncio.wait_for(getattr(scanner, method)(), 1)
                self.assertEqual(
                    err.exception.health_code, "discovery_" + method + "_timeout"
                )
                self.assertTrue(released.is_set())

    async def test_errors_and_completed_scan_without_heater(self):
        with TemporaryDirectory() as folder:
            pin = Path(folder) / "pin"
            pin.write_text("1234")
            pin.chmod(0o600)
            binding = {"pinFile": str(pin), "address": "demo"}
            heater = HCALORY()
            with (
                patch.object(
                    WatchedScanner, "find_device_by_address", return_value=None
                ),
                self.assertRaisesRegex(DiscoveryFailure, "device_not_seen"),
            ):
                await heater.connect(binding)
            error = BleakDBusError("org.bluez.Error.NotReady", ["sensitive details"])
            with (
                patch.object(BleakScanner, "__init__", return_value=None),
                patch.object(BleakScanner, "start", side_effect=error),
                self.assertLogs("diesel_heater_hcalory_ble") as logs,
                self.assertRaisesRegex(DiscoveryFailure, "discovery_start_failed"),
            ):
                await heater.connect(binding)
            self.assertIn("org.bluez.Error.NotReady", str(logs.output))
            self.assertNotIn("sensitive", str(logs.output))
            self.assertIsNone(heater.client)
