"""MVP2 wire format. Offsets are zero based. See docs/interface.md."""

HEADER = b"\x00\x01\x00\x01\x00"


def packet(kind, payload):
    data = (
        b"\x00\x02"
        + HEADER
        + kind.to_bytes(2, "big")
        + bytes([0, 0, len(payload)])
        + payload
    )
    return data + bytes([sum(data[8:]) % 256])


def login(pin):
    if len(pin) != 4 or not pin.isascii() or not pin.isdecimal():
        raise ValueError("Invalid PIN format")
    return packet(0x0A0C, bytes([1, *map(int, pin)]))


def button(code):
    return packet(0x0E04, bytes(8) + bytes([code]))


class Framer:
    def __init__(self):
        self.buffer = bytearray()

    def feed(self, raw):
        b = self.buffer
        b.extend(raw)
        while len(b) >= 12:
            if (
                b[0] != 0
                or b[1] not in (1, 3)
                or b[2:7] != HEADER
                or b[9:11] != bytes(2)
                or b[11] > 64
            ):
                del b[0]
                continue
            n = b[11] + 13
            if len(b) < n:
                break
            if sum(b[8 : n - 1]) % 256 != b[n - 1]:
                del b[0]
                continue
            frame = bytes(b[:n])
            del b[:n]
            yield frame


def decode(frame):
    if len(frame) != 43 or frame[7:9] != bytes([35, 3]) or frame[37] not in (0, 1):
        raise ValueError("Unsupported status layout")
    state, step = divmod(frame[20], 16)
    phase = {0: "off", 4: "cooling", 15: "fault"}.get(state, "unknown")
    if state == 8:
        phase = {
            0: "starting",
            1: "starting",
            3: "starting",
            5: "running",
            7: "standby",
        }.get(step, "unknown")
    mode = {1: "thermostat", 2: "gear", 3: "ventilation"}.get(frame[21])
    value = frame[22]

    def word(i):
        return int.from_bytes(frame[i : i + 2], "big") / 10

    def temp(i):
        if frame[i] not in (0, 1) or frame[37]:
            return None
        return word(i + 1) * (-1 if frame[i] else 1)

    return {
        "state": phase,
        "mode": mode,
        "gear": value if mode == "gear" and state == 8 and 1 <= value <= 10 else None,
        "targetC": value
        if frame[37] == 0
        and phase not in ("unknown", "fault")
        and frame[21] in (0, 1)
        and value <= 40
        else None,
        "ambientC": temp(29),
        "bodyC": temp(26),
        "supplyV": word(24),
        "autoStartStop": {1: True, 2: False}.get(frame[23]),
        "fault": value if state == 15 else None,
    }


OPERATIONS = {"setTargetC", "setGear", "setMode", "setAutoStartStop", "start", "stop"}


def command(status, op, value):
    s = decode(status)
    state = s["state"]
    if state in ("fault", "unknown") or status[37] != 0:
        raise ValueError("Unsupported state or units")
    if (
        op == "setTargetC"
        and s["targetC"] is not None
        and type(value) is int
        and 0 <= value <= 40
    ):
        return packet(0x0706, bytes([value, 0]))
    if (
        op == "setGear"
        and state == "running"
        and s["mode"] == "gear"
        and type(value) is int
        and 1 <= value <= 10
    ):
        return packet(0x0607, bytes([value]))
    if op == "setMode" and state == "running" and value in ("thermostat", "gear"):
        return button(6 if value == "thermostat" else 7)
    if (
        op == "setAutoStartStop"
        and s["mode"] == "thermostat"
        and type(value) is bool
        and s["autoStartStop"] is not None
        and s["autoStartStop"] != value
    ):
        return button(5)
    if op == "start" and state == "off" and value is True:
        return button(2)
    if op == "stop" and state in ("running", "starting", "standby") and value is True:
        return button(1)
    raise ValueError("Incompatible command")
