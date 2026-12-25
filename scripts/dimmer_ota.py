"""Update the dimmer firmware over Wi-Fi.

The current firmware has the update switched off: flash over USB.

Usage:
    DIMMER_OTA_KEY=... uv run python3 scripts/dimmer_ota.py HOST IMAGE.bin

The dimmer takes updates only for 10 minutes after it boots, and only while the
lamp was not switched on since. See docs/hardware_v1/dimmer_ota.md.
"""

import argparse
import os
import sys
from pathlib import Path

from mpp_sdk.io.dimmer_ota import OTA_PORT, OtaError, update


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("host", help="address of the dimmer")
    parser.add_argument("image", type=Path, help="app image from espflash save-image")
    parser.add_argument("--port", type=int, default=OTA_PORT)
    args = parser.parse_args()
    key = os.environ.get("DIMMER_OTA_KEY", "").encode()
    if not key:
        parser.error("set the DIMMER_OTA_KEY environment variable")
    try:
        image = args.image.read_bytes()
        update(args.host, key, image, port=args.port)
    except (OSError, ValueError, OtaError) as exc:
        sys.exit(f"update failed: {exc}")
    print(f"sent {len(image)} bytes, the dimmer is rebooting")


if __name__ == "__main__":
    main()
