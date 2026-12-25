import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from diesel_heater_hcalory_ble.service import _read_service


class Probe(unittest.TestCase):
    @patch("diesel_heater_hcalory_ble.service.sys.platform", "linux")
    @patch("diesel_heater_hcalory_ble.service.which", return_value="/usr/bin/systemctl")
    @patch("diesel_heater_hcalory_ble.service.subprocess.run")
    def test_read_only(self, run, _which):
        service_id = "a" * 32
        run.return_value = SimpleNamespace(
            stdout="ActiveState=active\nInvocationID=" + service_id + "\n"
        )
        self.assertEqual(_read_service(), ("active", service_id))
        self.assertEqual(
            run.call_args.args[0][:3], ["systemctl", "show", "bluetooth.service"]
        )
        run.return_value = SimpleNamespace(stdout="ActiveState=inactive\n")
        self.assertEqual(_read_service(), ("down", None))
        run.side_effect = subprocess.TimeoutExpired("systemctl", 4)
        self.assertEqual(_read_service(), ("unknown", None))

    @patch("diesel_heater_hcalory_ble.service.sys.platform", "darwin")
    @patch("diesel_heater_hcalory_ble.service.subprocess.run")
    def test_no_systemd(self, run):
        self.assertEqual(_read_service(), ("unsupported", None))
        run.assert_not_called()


class Recovery(unittest.IsolatedAsyncioTestCase):
    async def test_inventory_and_restart(self):
        from unittest.mock import AsyncMock, MagicMock
        from diesel_heater_hcalory_ble.service import recover_service

        bus = MagicMock()
        bus.call = AsyncMock()
        factory = MagicMock()
        factory.return_value.connect = AsyncMock(return_value=bus)
        modules = {
            "dbus_fast": SimpleNamespace(
                BusType=SimpleNamespace(SYSTEM=1),
                Message=MagicMock(),
                MessageType=SimpleNamespace(METHOD_RETURN=2),
            ),
            "dbus_fast.aio": SimpleNamespace(MessageBus=factory),
        }
        with (
            patch.dict("sys.modules", modules),
            patch("diesel_heater_hcalory_ble.service.sys.platform", "linux"),
            patch(
                "diesel_heater_hcalory_ble.service.which", return_value="/usr/bin/systemctl"
            ),
            patch("diesel_heater_hcalory_ble.service.subprocess.run") as run,
        ):
            bus.call.return_value = SimpleNamespace(message_type=2, body=[{}])
            self.assertEqual(await recover_service(), "inventory_unavailable")
            objects = {
                "/adapter": {"org.bluez.Adapter1": {}},
                "/device": {
                    "org.bluez.Device1": {"Connected": SimpleNamespace(value=True)}
                },
            }
            bus.call.return_value.body = [objects]
            self.assertEqual(await recover_service(), "devices_connected")
            run.assert_not_called()
            objects["/device"]["org.bluez.Device1"]["Connected"].value = False
            run.return_value.returncode = 0
            self.assertEqual(await recover_service(), "restart_requested")
            self.assertEqual(
                run.call_args.args[0],
                ["systemctl", "--no-ask-password", "restart", "bluetooth.service"],
            )
            run.return_value.returncode = 1
            self.assertEqual(await recover_service(), "restart_failed")
