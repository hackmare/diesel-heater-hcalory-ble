# HCALORY BLE connector draft

Implement the controller's connector interface for MVP2 first. Verify each
device separately before enabling writes. Model names alone cannot establish
compatibility. Bind a logical heater ID to a locally confirmed device on each
host. Authenticate using local secret storage without writing PINs to logs.

The Mac prototype observed service BD39, write characteristic BDF7 and
notifications on BDF8. Reassemble split messages and validate length and
checksum before interpreting data. In the tested 43-byte status layout,
zero-based byte 20 combines state and step, 21 indicates mode, 22 carries
the setting or fault, and 23 indicates Auto Start/Stop. Flag 1 means enabled
and 2 disabled. Preserve unknown flag values as null. Voltage and temperature
require unit and sign handling. Never interpret the setting as a temperature
during a fault.

The prototype verified a thermostat target change while stopped, gear changes
from 4 through 10, and factory automatic shutdown and startup initiation.
Gear 10 displays as HH10. This alone does not establish a cleaning procedure.
Periodic requests maintained one connection for about twelve minutes.
Long-running recovery, direct start and stop, factory timers and simultaneous
heaters remain unverified. Keep live hardware tests separate from CI.

Reference for independent protocol validation:
[HCALORY protocol notes](https://github.com/Spettacolo83/homeassistant-diesel-heater/blob/main/docs/protocols/HCALORY.md).

## Write size during connection

The 18-byte login can succeed while the reported write limit is still 20
bytes. After authentication, the connector waits up to five seconds for
the characteristic to accept a whole 22-byte status request. A persistently
short limit produces a warning with the required and reported lengths and
a connection failure. The controller can then reconnect. No packet is split
and no control command is queued for later delivery.

On Linux check `bluetoothctl --version`. [Bleak documents](https://bleak.readthedocs.io/en/latest/api/index.html#bleak.backends.characteristic.BleakGATTCharacteristic.max_write_without_response_size)
that BlueZ older than 5.62 always reports 20 for this property. A newer
version alone does not guarantee a sufficient negotiated limit.

For an isolated read-only check with other Bluetooth clients stopped, run
`python -m diesel_heater_hcalory_ble.diagnose CONFIG_FILE HEATER_ID`.
It uses the saved identity, disables controls, and requests five readings.
It reports the connection stage and write limits, with up to three attempts
ten seconds apart. Login rejection stops the test. It does not run schedules.

When the characteristic reports 20 bytes, the Linux connector checks
BlueZ immediately after login via Bleak’s Linux D-Bus connection. It targets
the selected BDF7 characteristic by handle and object path, independent
of enumeration order. The connector closes the acquired descriptor. A fresh
ATT MTU of at least 25 permits a 22-byte protocol frame on that client and
characteristic only. A different client or a disconnect invalidates the
fallback. An unavailable or insufficient MTU never raises the write limit.
The normal characteristic limit still applies outside this fallback.

Add `--sustained` to the diagnostic to require at least 20 seconds of
readings and five completed status writes within 40 seconds per session.
A completed write without response does not prove the heater acted on it.
This check does not enable heating controls. On a short link the diagnostic
counts unsolicited status packets separately.

## Bluetooth discovery watchdog

Normal discovery attempts have three separate limits. The scanner has
8 seconds to start, up to 10 seconds to find the bound heater during a
connection attempt, and 4 seconds to stop. The watchdog uses the existing
scan and does not open a second discovery session or restart BlueZ.

A failed attempt raises a ConnectionError with a health_code attribute.
The controller can distinguish discovery_start_timeout, discovery_stop_timeout,
discovery_start_failed, discovery_stop_failed and device_not_seen. The last
code means discovery completed without the expected advertisement. A timeout
identifies the stalled phase and does not establish whether the underlying
cause is the adapter, BlueZ or another client. Logs include the D-Bus error
name when available and exclude the message body. Recovery follows the
controller's normal retry schedule.

### Health reporting

The controller can read an exception's stable `health_code` to distinguish
authentication, binding, service discovery, write capacity, status polling,
notification overflow, stale frames and link loss. Raw error messages stay
out of the health feed.

The optional asynchronous `service_status()` probe checks bluetooth.service
through systemctl on Linux. It returns active with a private invocation ID,
down for an inactive or failed service, unknown when the check is inconclusive,
or unsupported when unavailable. It never starts discovery or changes the service.
A healthy service can still have a stalled scanner.

Optional automatic recovery checks BlueZ's connected-device inventory before
requesting a restart through systemd's noninteractive authorization. Missing inventory, connected
devices or insufficient privileges prevent recovery. The check is a point-in-time
observation, and another client may connect immediately afterward. Enable this
only on a host where restarting the shared Bluetooth service is acceptable.
The administrator must explicitly grant narrowly scoped service restart privileges.
The connector calls `systemctl --no-ask-password restart bluetooth.service`.
On a systemd host using polkit it can be authorized using a rule matching the
service account, the `org.freedesktop.systemd1.manage-units` action, the exact
`bluetooth.service` unit and the `restart` verb. Preserve
`NoNewPrivileges=yes` on the controller. Do not grant general unit management
or passwordless sudo. If authorization is denied the connector reports a failed
restart attempt without changing privileges.
