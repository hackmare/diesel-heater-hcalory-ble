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
