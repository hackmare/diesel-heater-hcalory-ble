"""One session per instance. The controller supervises reconnects."""

import asyncio
import logging
import os
import time
from pathlib import Path

from bleak import BleakClient
from bleak.exc import BleakError

from .protocol import OPERATIONS, Framer, button, command, decode, login
from .service import recover_service, service_status
from .watchdog import DiscoveryFailure, WatchedScanner, error_name


def uuid(short):
    return f"0000{short}-0000-1000-8000-00805f9b34fb"


SERVICE = uuid("bd39")
WRITE = uuid("bdf7")
NOTIFY = uuid("bdf8")
_WRITE_WAIT = 5.0
_log = logging.getLogger(__name__)


async def _acquire_write(bus, path):
    # dbus-fast is a Linux-only dependency of Bleak. Only query the selected
    # characteristic. Bleak's private MTU helper chooses the first writable one.
    from dbus_fast.message import Message

    reply = await bus.call(
        Message(
            destination="org.bluez",
            path=path,
            interface="org.bluez.GattCharacteristic1",
            member="AcquireWrite",
            signature="a{sv}",
            body=[{}],
        )
    )
    if reply is None:
        _log.warning("BDF7 AcquireWrite returned no reply")
        return None
    try:
        if reply.error_name:
            _log.warning("BDF7 AcquireWrite rejected (%s)", reply.error_name)
            return None
        if (
            reply.signature != "hq"
            or len(reply.unix_fds) != 1
            or len(reply.body) != 2
            or reply.body[0] != 0
        ):
            _log.warning("Unexpected BDF7 AcquireWrite reply")
            return None
        return reply.body[1]
    finally:
        # Release the BlueZ write lock before using Bleak WriteValue.
        for fd in reply.unix_fds:
            os.close(fd)


class LoginFailure(PermissionError):
    health_code = "authentication_failed"


class LinkFailure(ConnectionError):
    def __init__(self, code, detail):
        self.health_code = code
        super().__init__(detail)


class HCALORY:
    service_status = staticmethod(service_status)
    recover_service = staticmethod(recover_service)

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
        devices = await WatchedScanner.discover(service_uuids=[SERVICE], timeout=8)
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
        try:
            device = await WatchedScanner.find_device_by_address(
                address, timeout=10, service_uuids=[SERVICE]
            )
        except DiscoveryFailure as exc:
            _log.warning(
                "Bluetooth %s (%s)", exc.health_code, error_name(exc.__cause__)
            )
            raise
        if not device or device.address.lower() != address.lower():
            raise DiscoveryFailure("device_not_seen")
        q = asyncio.Queue(maxsize=32)
        self.queue = q
        parser = Framer()

        def accept(frame):
            if q.full():
                while not q.empty():
                    q.get_nowait()
                frame = LinkFailure(
                    "notification_overflow", "BLE notification queue full"
                )
            q.put_nowait(frame)

        def on_data(_, raw):
            for frame in parser.feed(raw):
                accept((time.monotonic(), frame))

        self.client = BleakClient(device, disconnected_callback=lambda _: accept(None))
        await self.client.connect()
        if binding.get("name") and device.name != binding["name"]:
            raise LinkFailure("binding_mismatch", "Binding mismatch")
        service = self.client.services.get_service(SERVICE)
        if not service:
            raise LinkFailure("service_mismatch", "Unknown service")
        self.output = service.get_characteristic(WRITE)
        notify = service.get_characteristic(NOTIFY)
        if (
            not notify
            or "notify" not in notify.properties
            or not self.output
            or "write-without-response" not in self.output.properties
        ):
            raise LinkFailure("service_mismatch", "Unexpected characteristics")
        await self.client.start_notify(notify, on_data)
        await self.write(login(pin.read_text().strip()))
        async with asyncio.timeout(6):
            while True:
                _, f = await self.receive()
                if f[7:9] == bytes([11, 12]) and len(f) >= 19:
                    if f[17] != 1:
                        raise LoginFailure("Device authentication failed")
                    break
        # BlueZ can initially report only 20 bytes even after the login reply.
        # Wait only during setup, never delay or replay an operator command.
        await self._wait_for_status_capacity()
        self.ready = True
        self.tasks = [asyncio.create_task(self.keepalive(q))]

    async def _bluez_mtu(self):
        backend = getattr(self.client, "_backend", None)
        if (
            getattr(self.client, "backend_id", None) != "bluez_dbus"
            and type(backend).__module__ != "bleak.backends.bluezdbus.client"
        ):
            _log.info("Skipping BDF7 query on non-BlueZ backend")
            return None
        try:
            if (
                self.output.uuid.lower() != WRITE
                or "write-without-response" not in self.output.properties
                or self.client.services.get_characteristic(self.output.handle)
                is not self.output
            ):
                _log.warning("BDF7 is not the active command characteristic")
                return None
            bus = getattr(backend, "_bus", None)
            if bus is None:
                _log.warning("No active BlueZ bus for BDF7 query")
                return None
            path = self.output.obj[0]
            mtu = await asyncio.wait_for(_acquire_write(bus, path), 2)
            if isinstance(mtu, int) and 23 <= mtu <= 517:
                return int(mtu)
            if mtu is not None:
                _log.warning("Invalid ATT MTU for BDF7")
        except (
            BleakError,
            OSError,
            AttributeError,
            ImportError,
            RuntimeError,
            IndexError,
            KeyError,
            TypeError,
            ValueError,
        ) as exc:
            _log.warning("BDF7 capacity query failed (%s)", type(exc).__name__)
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
            raise LinkFailure(
                "write_capacity", "Insufficient BLE write capacity"
            ) from exc

    async def write(self, data):
        async with self.tx:
            if not self.client or not self.client.is_connected:
                raise LinkFailure("link_lost", "Bluetooth link lost")
            limit = self._write_limit()
            if len(data) > limit:
                _log.warning(
                    "BLE write needs %d bytes, reported limit %d", len(data), limit
                )
                raise LinkFailure("write_capacity", "BLE payload too large")
            try:
                await self.client.write_gatt_char(self.output, data, response=False)
            except BleakError as exc:
                raise LinkFailure("write_failed", "BLE write failed") from exc

    async def keepalive(self, q):
        try:
            while True:
                await self.write(button(0))
                await asyncio.sleep(2)
        except Exception:  # noqa: BLE001 - isolate transport failures
            if not q.full():
                q.put_nowait(
                    LinkFailure("keepalive_failed", "BLE status request failed")
                )
            else:
                self.ready = False

    async def receive(self):
        item = await self.queue.get()
        if isinstance(item, LinkFailure):
            raise item
        if item is None:
            raise LinkFailure("link_lost", "Bluetooth link lost")
        if time.monotonic() - item[0] > 5:
            raise LinkFailure("stale_telemetry", "Delayed Bluetooth frame")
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
