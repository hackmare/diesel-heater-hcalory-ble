"""Read-only BlueZ service observation, independent of the Bluetooth radio."""

import asyncio
import re
import subprocess
import sys
from shutil import which


def _read_service():
    if sys.platform != "linux" or not which("systemctl"):
        return "unsupported", None
    try:
        result = subprocess.run(
            [
                "systemctl",
                "show",
                "bluetooth.service",
                "--property=ActiveState,InvocationID,LoadState",
            ],
            capture_output=True,
            text=True,
            timeout=4,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown", None
    fields = dict(
        line.split("=", 1) for line in result.stdout.splitlines() if "=" in line
    )
    if fields.get("LoadState") == "not-found":
        return "unsupported", None
    if fields.get("ActiveState") in ("failed", "inactive", "deactivating"):
        return "down", None
    invocation = fields.get("InvocationID", "")
    if (
        fields.get("ActiveState") == "active"
        and re.fullmatch("[a-f0-9]{32}", invocation)
        and int(invocation, 16)
    ):
        return "active", invocation
    return "unknown", None


async def service_status():
    return await asyncio.to_thread(_read_service)


async def recover_service():
    """Only restart through explicitly provisioned noninteractive privileges."""
    if sys.platform != "linux" or not which("sudo"):
        return "unsupported"
    from dbus_fast import BusType, Message, MessageType
    from dbus_fast.aio import MessageBus

    bus = None
    try:
        async with asyncio.timeout(5):
            bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
            reply = await bus.call(
                Message(
                    destination="org.bluez",
                    path="/",
                    interface="org.freedesktop.DBus.ObjectManager",
                    member="GetManagedObjects",
                )
            )
            if reply.message_type != MessageType.METHOD_RETURN:
                return "inventory_unavailable"
            objects = reply.body[0]
            if not any("org.bluez.Adapter1" in i for i in objects.values()):
                return "inventory_unavailable"
            for interfaces in objects.values():
                device = interfaces.get("org.bluez.Device1")
                if device is not None:
                    if "Connected" not in device:
                        return "inventory_unavailable"
                    if device["Connected"].value:
                        return "devices_connected"
    except Exception:  # noqa: BLE001 - fail closed on inventory errors
        return "inventory_unavailable"
    finally:
        if bus is not None:
            bus.disconnect()
    try:
        result = await asyncio.to_thread(
            subprocess.run,
            ["sudo", "-n", "systemctl", "restart", "bluetooth.service"],
            capture_output=True,
            timeout=20,
            check=False,
        )
        return "restart_requested" if result.returncode == 0 else "restart_failed"
    except (OSError, subprocess.SubprocessError):
        return "restart_failed"
