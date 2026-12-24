"""One session per instance. The controller supervises reconnects."""

import asyncio
import logging
import time
from pathlib import Path

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

from .protocol import OPERATIONS, Framer, button, command, decode, login


def uuid(short):
    return f"0000{short}-0000-1000-8000-00805f9b34fb"


SERVICE = uuid("bd39")
WRITE = uuid("bdf7")
NOTIFY = uuid("bdf8")
_WRITE_WAIT = 5.0
_log = logging.getLogger(__name__)


class HCALORY:
    def __init__(self):
        self.enabled = set()
        self.client = None
        self.tasks = []
        self.latest = None
        self.ready = False
        self._verified_link = None
        self.tx = asyncio.Lock()

    def capabilities(self):
        return {
            "temperatureControl": True,
            "targetRangeC": [0, 40],
            "gearRange": [1, 10],
            "autoStartStop": True,
            "factoryTimers": None,
            "simulated": False,
            "operations": sorted(self.enabled),
        }

    async def discover(self):
        devices = await BleakScanner.discover(service_uuids=[SERVICE], timeout=8)
        return [{"name": p.name, "address": p.address} for p in devices]

    async def connect(self, binding):
        self._verified_link = None
        self.enabled = set(binding.get("allow", []))
        if not self.enabled <= OPERATIONS:
            raise ValueError("Unrecognized permission")
        address = binding["address"]
        pin = Path(binding["pinFile"])
        if not pin.is_file() or pin.stat().st_mode & 0o077:
            raise ValueError("Use an owner-only PIN file")
        device = await BleakScanner.find_device_by_address(
            address, timeout=10, service_uuids=[SERVICE]
        )
        if not device or device.address.lower() != address.lower():
            raise ConnectionError()
        q = asyncio.Queue(maxsize=32)
        self.queue = q
        parser = Framer()

        def accept(frame):
            if q.full():
                while not q.empty():
                    q.get_nowait()
                frame = None
            q.put_nowait(frame)

        def on_data(_, raw):
            for frame in parser.feed(raw):
                accept((time.monotonic(), frame))

        self.client = BleakClient(device, disconnected_callback=lambda _: accept(None))
        await self.client.connect()
        if binding.get("name") and device.name != binding["name"]:
            raise ConnectionError("Binding mismatch")
        service = self.client.services.get_service(SERVICE)
        if not service:
            raise ConnectionError("Unknown service")
        self.output = service.get_characteristic(WRITE)
        notify = service.get_characteristic(NOTIFY)
        if (
            not notify
            or "notify" not in notify.properties
            or not self.output
            or "write-without-response" not in self.output.properties
        ):
            raise ConnectionError("Unexpected characteristics")
        await self.client.start_notify(notify, on_data)
        await self.write(login(pin.read_text().strip()))
        async with asyncio.timeout(6):
            while True:
                _, f = await self.receive()
                if f[7:9] == bytes([11, 12]) and len(f) >= 19:
                    if f[17] != 1:
                        raise PermissionError("Device authentication failed")
                    break
        # BlueZ can initially report only 20 bytes even after the login reply.
        # Wait only during setup, never delay or replay an operator command.
        await self._wait_for_status_capacity()
        self.ready = True
        self.tasks = [asyncio.create_task(self.keepalive(q))]

    async def _bluez_mtu(self):
        # Bleak 3.1's helper temporarily acquires the first command characteristic.
        # Do not probe a different characteristic or the notification fallback.
        backend = getattr(self.client, "_backend", None)
        if type(backend).__module__ != "bleak.backends.bluezdbus.client":
            return None
        acquire = getattr(backend, "_acquire_mtu", None)
        if not callable(acquire):
            return None
        try:
            first = next(
                (
                    c
                    for c in self.client.services.characteristics.values()
                    if "write-without-response" in c.properties
                ),
                None,
            )
            if first is not self.output or first.uuid.lower() != WRITE:
                return None
            await asyncio.wait_for(acquire(), 2)
            mtu = self.client.mtu_size
            if type(mtu) is int and 23 <= mtu <= 517:
                return mtu
        except (
            BleakError,
            OSError,
            AttributeError,
            AssertionError,
            RuntimeError,
            IndexError,
            TypeError,
        ) as exc:
            _log.warning("BlueZ capacity query failed (%s)", type(exc).__name__)
        return None

    def _write_limit(self):
        reported = self.output.max_write_without_response_size
        if reported == 20 and self._verified_link is not None:
            client, output = self._verified_link
            if client is self.client and output is self.output:
                return len(button(0))
        return reported

    async def _wait_for_status_capacity(self):
        required = len(button(0))
        client, output = self.client, self.output
        limit = output.max_write_without_response_size
        queried = False
        try:
            async with asyncio.timeout(_WRITE_WAIT):
                while self.client and self.client.is_connected:
                    limit = self.output.max_write_without_response_size
                    if limit >= required:
                        return
                    if limit == 20 and not queried:
                        queried = True
                        mtu = await self._bluez_mtu()
                        if mtu is not None and mtu - 3 >= required:
                            # Allow BlueZ to finish releasing the temporary descriptor.
                            await asyncio.sleep(0.1)
                            if (
                                self.client is not client
                                or self.output is not output
                                or not client.is_connected
                            ):
                                raise ConnectionError(
                                    "Disconnected during BLE negotiation"
                                )
                            self._verified_link = (client, output)
                            if self._write_limit() >= required:
                                return
                    await asyncio.sleep(0.1)
                raise ConnectionError("Disconnected during BLE negotiation")
        except TimeoutError as exc:
            _log.warning(
                "BLE status request needs %d bytes, reported limit %d after %.1fs",
                required,
                limit,
                _WRITE_WAIT,
            )
            raise ConnectionError("Insufficient BLE write capacity") from exc

    async def write(self, data):
        async with self.tx:
            if not self.client or not self.client.is_connected:
                raise ConnectionError()
            limit = self._write_limit()
            if len(data) > limit:
                _log.warning(
                    "BLE write needs %d bytes, reported limit %d", len(data), limit
                )
                raise ConnectionError("BLE payload too large")
            await self.client.write_gatt_char(self.output, data, response=False)

    async def keepalive(self, q):
        try:
            while True:
                await self.write(button(0))
                await asyncio.sleep(2)
        except Exception:  # noqa: BLE001 - isolate transport failures
            if not q.full():
                q.put_nowait(None)
            else:
                self.ready = False

    async def receive(self):
        item = await self.queue.get()
        if item is None or time.monotonic() - item[0] > 5:
            raise ConnectionError()
        return item

    async def observe(self):
        while self.ready:
            received, f = await self.receive()
            if f[7:9] == bytes([35, 3]):
                self.latest = (received, f)
                yield decode(f)

    async def apply(self, operation, value):
        if not self.ready or operation not in self.enabled or not self.latest:
            raise ValueError("Unavailable or read only")
        received, frame = self.latest
        if (
            time.monotonic() - received > 4
            or not self.queue.empty()
            or self.tx.locked()
        ):
            raise ConnectionError("Refresh status")
        await self.write(command(frame, operation, value))

    async def disconnect(self):
        self._verified_link = None
        self.ready = False
        self.latest = None
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        self.tasks = []
        if self.client:
            client, self.client = self.client, None
            await client.disconnect()
