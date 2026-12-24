import io
import json
import unittest
from datetime import datetime
from unittest.mock import AsyncMock, Mock

from diesel_heater_hcalory_ble.monitor import record


class MonitorTest(unittest.IsolatedAsyncioTestCase):
    async def test_read_only_log_and_disconnect(self):
        async def readings():
            yield {"supplyV": 25.5, "state": "off"}
            raise ConnectionError()

        heater = Mock(connect=AsyncMock(), disconnect=AsyncMock())
        heater.capabilities.return_value = {"operations": []}
        heater.observe.return_value = readings()
        binding = {"address": "demo", "pinFile": "dummy", "allow": ["start"]}
        log = io.StringIO()
        with self.assertRaises(ConnectionError):
            await record(heater, binding, log)
        heater.connect.assert_awaited_once_with({**binding, "allow": []})
        heater.apply.assert_not_called()
        heater.disconnect.assert_awaited_once()
        sample = json.loads(log.getvalue())
        self.assertIsNotNone(datetime.fromisoformat(sample.pop("at")).tzinfo)
        self.assertEqual(sample, {"supplyV": 25.5, "state": "off"})
