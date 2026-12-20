"""Start the Steadesk API server.

    python server.py                 # http://127.0.0.1:8000
    STEADESK_PORT=8123 python server.py

The desktop app normally starts this itself on a free port and passes STEADESK_PORT
and STEADESK_TOKEN; run it by hand only for development (then the app reads the
token from ~/.steadesk/api_token). STEADESK_LOG_LEVEL=DEBUG logs every model call and tool result.
"""

import os

import uvicorn

from steadesk.logs.setup import configure_logging

configure_logging()   # before the app import: it logs where the API token went

from steadesk.api.app import app  # noqa: E402


def main() -> None:
    port = int(os.environ.get("STEADESK_PORT") or 8000)
    # Loopback only: the API controls this computer.
    uvicorn.run(app, host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
