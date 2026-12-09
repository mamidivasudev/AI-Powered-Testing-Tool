"""Run the synthetic HMS demo app standalone (used by CI): ``python -m demo_application --port 8000``."""

from __future__ import annotations

import argparse
import time

from demo_application.server import HMSDemoServer


def main() -> int:
    ap = argparse.ArgumentParser(description="RecordOnce HMS demo application (synthetic data)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000, help="0 = pick a free port")
    args = ap.parse_args()
    server = HMSDemoServer(host=args.host, port=args.port)
    print(server.start(), flush=True)  # first line is the base URL, so scripts can read it
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
