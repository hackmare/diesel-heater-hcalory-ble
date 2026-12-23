# diesel-heater-hcalory-ble
Bluetooth Low Energy connector for HCALORY diesel heaters, starting with the MVP2 protocol.

## Project status

Install with Python 3.11+ in the same environment as the controller using `python -m pip install .`. The entry point is hcalory_ble. Run `python -m diesel_heater_hcalory_ble discover` only on the intended host with Bluetooth permission. It lists local candidates without opening sessions. A radio address or Mac identifier is host-specific. Confirm each device separately.

Example private heater entry for the controller configuration, with placeholders.

```json
{
  "cabin": {
    "connector": "hcalory_ble",
    "binding": {
      "address": "LOCAL_IDENTIFIER",
      "pinFile": "/absolute/private/path/to/device-pin",
      "allow": [],
      "allowSchedule": false
    }
  }
}
```

The owner-only PIN file (mode 0600) holds the device password as text. Keep it outside Git. An optional name must match the advertised name exactly. The empty allow list blocks heating controls. Login and periodic status requests still use Bluetooth writes. A short negotiated write length can prevent connection.

The allow list recognizes setTargetC, setMode, setGear, setAutoStartStop, start and stop. Physical scheduled changes additionally require allowSchedule true. Keep both gates closed until supervised validation. The Python driver has synthetic test coverage. Live operation on each F or TB variant is unverified. HH10 represents gear 10. This package provides no automatic cleaning cycle.

[Interface notes](docs/interface.md) · [Synthetic snapshot](docs/example.json)

## Related projects

- [diesel-heater-controller](https://github.com/hackmare/diesel-heater-controller)
- [signalk-diesel-heater](https://github.com/hackmare/signalk-diesel-heater)

## Development

Run the tests from the repository root.

```sh
python3 -m unittest discover -s tests
```

The draft targets API v1. Packages will use independent semantic versions. No release has been published.

## License

[MIT](LICENSE)

## Read-only telemetry log

For a standalone observation session, stop any competing Bluetooth clients
first. With a private controller configuration containing a configured
hcalory_ble heater called cabin, run the following from the Python environment.

```sh
python -m diesel_heater_hcalory_ble.monitor /path/to/config.json cabin
```

The monitor ignores control permissions and schedules. It authenticates and
requests status only. Each sample is flushed as a timestamped JSON line in
an owner-only file under private/ beside the configuration. A dropped link
can leave gaps while the monitor retries. Press Ctrl+C to disconnect.
Logs grow until stopped. Keep them outside version control.
