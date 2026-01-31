"""Boot server for Sergio Mode desktop app."""

from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import threading
from typing import Optional
from wsgiref.simple_server import make_server

from ui import app as ui_app
from ui import config


class ServerController:
    def __init__(self) -> None:
        self._server = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    def start(self) -> int:
        base_dir = config.ensure_app_data_dir()
        os.environ["UI_BASE_DIR"] = str(base_dir)
        app_instance = ui_app.create_app()
        wsgi_app = app_instance._flask_app or app_instance._dispatch_wsgi

        server = make_server("127.0.0.1", 0, wsgi_app)
        self._server = server
        port = server.server_port

        def run_server() -> None:
            server.serve_forever()

        self._thread = threading.Thread(target=run_server, daemon=True)
        self._thread.start()
        return port

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
        self._stop.set()

    def wait(self) -> None:
        self._stop.wait()


def main() -> int:
    controller = ServerController()

    def handle_signal(signum: int, frame: object | None) -> None:
        controller.stop()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    port = controller.start()
    payload = {"url": f"http://127.0.0.1:{port}"}
    print(json.dumps(payload, sort_keys=True, ensure_ascii=True), flush=True)
    controller.wait()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
