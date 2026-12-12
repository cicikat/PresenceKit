"""Manual cross-client test fixture: python -m tests.fixtures.receipt_server.

Synthetic data and credentials only; loopback listener exits after 20 minutes.
No real model, outbound delivery or user configuration is needed.
"""
import gc
from pathlib import Path
import socket
import tempfile
import threading
import time

import pytest
import uvicorn


def main():
    from tests import conftest  # select public-only test config before application imports
    from tests.fixtures.public_assets import install_public_character_cards
    from tests.test_chat_delivery_receipts import fixture_app
    from core import sandbox

    with tempfile.TemporaryDirectory(prefix="pk-receipt-") as temp, pytest.MonkeyPatch.context() as patch:
        paths = sandbox.DataPaths(mode="test", test_session_id="native-receipt")
        paths._base = paths._project_root = root = Path(temp)
        patch.setattr(sandbox, "_instance", paths)
        install_public_character_cards(paths)
        app, _, _ = fixture_app(patch)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1",
                port=port, log_level="error", access_log=False))
            print(f"loopback=http://127.0.0.1:{port} stop={root / 'stop'}", flush=True)

            def watchdog():
                until = time.monotonic() + 1200
                while time.monotonic() < until and not (root / "stop").exists():
                    time.sleep(1)
                server.should_exit = True

            threading.Thread(target=watchdog, daemon=True).start()
            try:
                server.run(sockets=[sock])
            finally:
                # Release cyclic SQLite references before Windows removes the temp tree.
                gc.collect()


if __name__ == "__main__":
    main()
