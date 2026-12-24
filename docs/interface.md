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

If the reported limit stays short, the diagnostic checks for a second
measurement on Linux. When Bleak's private BlueZ MTU helper is available
and its first write-without-response characteristic is BDF7, it queries
AcquireWrite and releases the descriptor without sending a packet. It
reports ATT MTU, the corresponding payload ceiling (MTU minus three),
the characteristic limit and a count of unsolicited valid status frames.
These observations never override a write limit or enable a connection.
