import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import AsyncMock, Mock, patch

from bleak.exc import BleakError

from diesel_heater_hcalory_ble.diagnose import diagnose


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
                "diesel_heater_hcalory_ble.BleakScanner.find_device_by_address",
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
