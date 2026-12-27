"""Desktop launcher must not take over an occupied localhost port."""

import socket

from scripts import launch_desktop


def test_launcher_uses_free_port_if_default_is_occupied(monkeypatch):
    with socket.socket() as existing:
        existing.bind(("127.0.0.1", 0))
        existing.listen()
        occupied = existing.getsockname()[1]
        monkeypatch.setattr(launch_desktop, "DEFAULT_PORT", occupied)
        with launch_desktop.reserve_socket() as listener:
            assert listener.getsockname()[0] == "127.0.0.1"
            assert listener.getsockname()[1] != occupied
