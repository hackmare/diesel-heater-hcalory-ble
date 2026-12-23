# diesel-heater-hcalory-ble
Bluetooth Low Energy connector for HCALORY diesel heaters, starting with the MVP2 protocol.

## Project status

Interface design. No operational heater control is included in this draft.

Keep Bluetooth details inside this connector. Test protocol changes on synthetic data first.

[Interface notes](docs/interface.md) · [Synthetic snapshot](docs/example.json)

## Related projects

- [diesel-heater-controller](https://github.com/hackmare/diesel-heater-controller)
- [signalk-diesel-heater](https://github.com/hackmare/signalk-diesel-heater)

## Roadmap

- [ ] Build and test a streaming MVP2 decoder
- [ ] Implement authenticated telemetry, keepalive and reconnects
- [ ] Validate supervised operations separately for each device

## Development

Run the example check from the repository root.

```sh
python3 -m unittest discover -s tests
```

The draft targets API v1. Packages will use independent semantic versions. No release has been published.

## License

[MIT](LICENSE)
