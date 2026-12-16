import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from source.database.database import SessionLocal  # noqa: E402
from source.services.devices import provision_device  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Provision a GPS device and assign it to a truck.")
    parser.add_argument("--identifier", required=True, help="Hardware identifier, e.g. MAC address")
    parser.add_argument("--truck-id", required=True, type=int, help="Truck to assign the device to")
    parser.add_argument(
        "--protocol", choices=["http", "teltonika"], default="http",
        help="Device protocol; teltonika requires a 15-digit IMEI as identifier",
    )
    args = parser.parse_args()
    if args.protocol == "teltonika" and not (
        args.identifier.isascii() and args.identifier.isdigit() and len(args.identifier) == 15
    ):
        print("A Teltonika identifier must be a 15-digit IMEI", file=sys.stderr)
        return 1

    db = SessionLocal()
    try:
        token = provision_device(db, args.identifier, args.truck_id, args.protocol)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        db.close()

    print(f"Device token: {token}")
    print("WARNING: this token is shown only once. Store it on the device now.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
