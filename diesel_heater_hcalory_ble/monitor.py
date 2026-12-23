"""Record HCALORY status without enabling heating controls."""

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from bleak.exc import BleakError

from . import HCALORY


def timestamp():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


async def record(heater, binding, output):
    identity = {key: binding[key] for key in ("address", "pinFile")}
    if binding.get("name"):
        identity["name"] = binding["name"]
    try:
        await asyncio.wait_for(heater.connect({**identity, "allow": []}), 25)
        if heater.capabilities()["operations"]:
            raise RuntimeError("Expected a read-only connection")
        stream = heater.observe()
        while True:
            sample = await asyncio.wait_for(anext(stream), 7)
            print(json.dumps({"at": timestamp(), **sample}), file=output, flush=True)
    finally:
        await heater.disconnect()


async def monitor(binding, folder):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / datetime.now().strftime("voltage-%Y%m%d-%H%M%S-%f.jsonl")
    with path.open("x", encoding="utf-8") as output:
        print(path, flush=True)
        while True:
            try:
                await record(HCALORY(), binding, output)
            except (
                ConnectionError,
                TimeoutError,
                BleakError,
                StopAsyncIteration,
            ) as exc:
                print(
                    timestamp(),
                    type(exc).__name__,
                    "Retrying in 15 seconds",
                    file=sys.stderr,
                )
                await asyncio.sleep(15)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument(
        "heater", help="Logical heater ID in the controller configuration"
    )
    args = parser.parse_args()
    if args.config.stat().st_mode & 0o077:
        parser.error("Use an owner-only configuration file")
    item = json.loads(args.config.read_text())["heaters"].get(args.heater)
    if not item or item.get("connector") != "hcalory_ble":
        parser.error("Select a configured HCALORY heater")
    try:
        asyncio.run(monitor(item["binding"], args.config.parent / "private"))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
