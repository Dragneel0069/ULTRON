"""Export MT5 demo H1 bars via an ephemeral Windows loopback bridge."""

import argparse
import os
import secrets
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

import uvicorn

from scripts.desk_review import main
from ultron_execution.mt5_bridge.demo_history import create_demo_app


@contextmanager
def demo_bridge() -> Iterator[None]:
    os.environ.update(
        ULTRON_MT5_ENABLE="true",
        MT5_BRIDGE_TOKEN=secrets.token_urlsafe(32),
        MT5_BRIDGE_HMAC_SECRET=secrets.token_urlsafe(32),
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        os.environ["MT5_BRIDGE_URL"] = "http://127.0.0.1:" + str(sock.getsockname()[1])
        os.environ["NO_PROXY"] = "127.0.0.1"
        server = uvicorn.Server(uvicorn.Config(create_demo_app(), log_level="warning"))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                if not worker.is_alive() or time.monotonic() >= deadline:
                    raise RuntimeError("Local demo bridge failed to start")
                time.sleep(0.05)
            yield
        finally:
            server.should_exit = True
            worker.join(timeout=5)


def export() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("symbol")
    parser.add_argument("output_csv")
    parser.add_argument("--count", type=int, default=500, choices=range(100, 5001))
    args = parser.parse_args()
    symbol, output = args.symbol, args.output_csv
    with demo_bridge():
        main(["--mt5-demo-symbol", symbol, "--save-bars", output, "--count", str(args.count)])


if __name__ == "__main__":
    export()
