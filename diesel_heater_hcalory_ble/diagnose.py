"""Bounded read-only test. Never print credentials, addresses or raw frames."""

import argparse
import asyncio
import json
from pathlib import Path

from bleak.exc import BleakError

from . import HCALORY
from .protocol import decode


class Probe(HCALORY):
    stage = "scan"

    async def write(self, data):
        self.stage = "login" if not self.ready else "status request"
        print(
            self.stage,
            "bytes",
            len(data),
            "limit",
            self.output.max_write_without_response_size,
            flush=True,
        )
        await super().write(data)
        self.stage = "login reply" if not self.ready else "telemetry"

    async def _wait_for_status_capacity(self):
        self.stage = "write capacity"
        print(
            "Authenticated. Initial limit",
            self.output.max_write_without_response_size,
            flush=True,
        )
        try:
            await super()._wait_for_status_capacity()
        except ConnectionError:
            if self.client and self.client.is_connected:
                await self._inspect_short_link()
            raise
        print(
            "Ready. Reported limit",
            self.output.max_write_without_response_size,
            flush=True,
        )

    async def _inspect_short_link(self):
        # Bleak's private BlueZ helper uses the first write-without-response
        # characteristic. Never fall back to another characteristic or notify.
        backend = getattr(self.client, "_backend", None)
        acquire = getattr(backend, "_acquire_mtu", None)
        if callable(acquire):
            try:
                first = next(
                    (
                        c
                        for c in self.client.services.characteristics.values()
                        if "write-without-response" in c.properties
                    ),
                    None,
                )
                if first is self.output:
                    await asyncio.wait_for(acquire(), 3)
                    mtu = self.client.mtu_size
                    print(
                        "BlueZ AcquireWrite ATT MTU",
                        mtu,
                        "payload",
                        mtu - 3,
                        "Bleak limit",
                        self.output.max_write_without_response_size,
                        flush=True,
                    )
                else:
                    print("Skipping MTU query: first writable characteristic differs")
            except (
                BleakError,
                OSError,
                AttributeError,
                AssertionError,
                RuntimeError,
                IndexError,
            ) as exc:
                print("MTU query failed", type(exc).__name__, flush=True)
        else:
            print("BlueZ MTU query unavailable")
        # Include any frames buffered since authentication during the wait.
        count = 0
        try:
            async with asyncio.timeout(2):
                while True:
                    item = await self.queue.get()
                    if item is None:
                        print("Disconnected while listening")
                        break
                    _, frame = item
                    if frame[7:9] == bytes([35, 3]):
                        try:
                            decode(frame)
                        except ValueError:
                            continue
                        count += 1
        except TimeoutError:
            pass
        print("Valid unsolicited status frames since login:", count, flush=True)


async def diagnose(binding):
    identity = {k: binding[k] for k in ("address", "pinFile", "name") if k in binding}
    for attempt in range(1, 4):
        if attempt > 1:
            await asyncio.sleep(10)
        h = Probe()
        print("Attempt", attempt, "of 3", flush=True)
        try:
            await asyncio.wait_for(
                h.connect({**identity, "allow": [], "allowSchedule": False}), 30
            )
            stream = h.observe()
            for n in range(1, 6):
                sample = await asyncio.wait_for(anext(stream), 7)
                print("Reading", n, json.dumps(sample), flush=True)
            return True
        except PermissionError:
            print("Authentication or file access denied. Stopping.")
            return False
        except (ConnectionError, TimeoutError, BleakError, StopAsyncIteration) as exc:
            stage = h.stage
            if stage == "scan" and h.client is not None:
                stage = "connection or service discovery"
            if isinstance(exc, BleakError) and "failed to discover services" in str(
                exc
            ):
                stage = "disconnected during service discovery"
            print("Failed at", stage, type(exc).__name__, flush=True)
        finally:
            await asyncio.wait_for(h.disconnect(), 5)
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("heater")
    args = parser.parse_args()
    if args.config.stat().st_mode & 0o077:
        parser.error("Use a private configuration")
    item = json.loads(args.config.read_text())["heaters"].get(args.heater)
    if not item or item.get("connector") != "hcalory_ble":
        parser.error("Select a configured HCALORY heater")
    if not asyncio.run(diagnose(item["binding"])):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
