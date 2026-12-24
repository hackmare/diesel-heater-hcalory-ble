"""Linux-only Bleak 3.1 integration with a fake bus and no radio."""

import os
import sys
import unittest
from unittest.mock import AsyncMock

from diesel_heater_hcalory_ble import HCALORY, SERVICE, WRITE, uuid
from diesel_heater_hcalory_ble.protocol import button


@unittest.skipUnless(sys.platform == "linux", "requires BlueZ backend")
class Linux(unittest.IsolatedAsyncioTestCase):
    async def test_selected_path_and_descriptor_release(self):
        from bleak import BleakClient
        from bleak.backends.characteristic import BleakGATTCharacteristic
        from bleak.backends.service import BleakGATTService, BleakGATTServiceCollection
        from dbus_fast.message import Message

        h = HCALORY()
        h.client = BleakClient("00:00:00:00:00:01")
        backend = h.client._backend
        backend.services = BleakGATTServiceCollection()
        service = BleakGATTService(None, 1, SERVICE)
        backend.services.add_service(service)
        for handle, name in [(2, uuid("abcd")), (3, WRITE)]:
            ch = BleakGATTCharacteristic(
                (f"/test/char{handle}", {}),
                handle,
                name,
                ["write-without-response"],
                lambda: 20,
                service,
            )
            backend.services.add_characteristic(ch)
        h.output = service.get_characteristic(WRITE)
        backend._is_connected = True
        backend._bus = AsyncMock()
        fd = os.open(os.devnull, os.O_RDONLY)

        def call(msg):
            self.assertEqual(msg.path, "/test/char3")
            msg.serial = 1
            if msg.member == "AcquireWrite":
                return Message.new_method_return(
                    msg, signature="hq", body=[0, 247], unix_fds=[fd]
                )
            self.assertEqual(msg.member, "WriteValue")
            self.assertEqual(msg.body[0], button(0))
            self.assertEqual(msg.body[1]["type"].value, "command")
            return Message.new_method_return(msg)

        backend._bus.call.side_effect = call
        await h._wait_for_status_capacity()
        with self.assertRaises(OSError):
            os.fstat(fd)
        await h.write(button(0))
        self.assertEqual(backend._bus.call.await_count, 2)
