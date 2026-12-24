"""List local candidates only. Never open a heater session here."""

import argparse
import asyncio
import json

from . import HCALORY


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["discover"])
    parser.parse_args()
    print(json.dumps(asyncio.run(HCALORY().discover()), indent=2))


if __name__ == "__main__":
    main()
