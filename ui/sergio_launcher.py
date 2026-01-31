"""One-click Sergio launcher for the local UI."""

from __future__ import annotations

import json
import signal
import webbrowser
from typing import Optional
from wsgiref.simple_server import make_server

from ui import app as ui_app


def _serve() -> Optional[str]:
    app = ui_app.create_app()
    wsgi_app = app._flask_app or getattr(app, "_dispatch_wsgi")
    server = make_server("127.0.0.1", 0, wsgi_app)

    def _shutdown_handler(signum, frame):
        server.shutdown()

    signal.signal(signal.SIGINT, _shutdown_handler)
    signal.signal(signal.SIGTERM, _shutdown_handler)

    url = f"http://127.0.0.1:{server.server_port}"
    print(json.dumps({"url": url}), flush=True)
    try:
        webbrowser.open(url)
    except Exception:
        pass

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
    return url


def main() -> int:
    _serve()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
