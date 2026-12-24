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
