"""Watch normal discovery attempts without opening a second scanner."""

import asyncio

from bleak import BleakScanner
from bleak.exc import BleakDBusError, BleakError

START_SECONDS = 8
STOP_SECONDS = 4


class DiscoveryFailure(ConnectionError):
    def __init__(self, code):
        self.health_code = code
        super().__init__(code)


class WatchedScanner(BleakScanner):
    # Bleak's find_device_by_address timeout only covers advertisements.
    async def start(self):
        try:
            async with asyncio.timeout(START_SECONDS):
                await super().start()
        except TimeoutError as exc:
            raise DiscoveryFailure("discovery_start_timeout") from exc
        except BleakError as exc:
            raise DiscoveryFailure("discovery_start_failed") from exc

    async def stop(self):
        try:
            async with asyncio.timeout(STOP_SECONDS):
                await super().stop()
        except TimeoutError as exc:
            raise DiscoveryFailure("discovery_stop_timeout") from exc
        except BleakError as exc:
            raise DiscoveryFailure("discovery_stop_failed") from exc


def error_name(exc):
    """Only forward known D-Bus identifiers. Messages can contain device data."""
    if isinstance(exc, BleakDBusError):
        return exc.dbus_error
    return type(exc).__name__
