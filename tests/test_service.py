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
