"""Opt-in cross-repo loopback; no production credentials, models or phone records."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import threading
import time

import pytest

from tests.test_phone_usage import device, phone, OWNER, CHAR, usage, dispatcher
from admin.routers import chat

MOBILE = os.environ.get("PK14_MOBILE_CHECKOUT")
REAL_TIME = time.time


@pytest.mark.skipif(not MOBILE, reason="set PK14_MOBILE_CHECKOUT for the paired Flutter checkout")
def test_flutter_fastapi_tool_roundtrip(device):
    import uvicorn
    from fastapi import FastAPI, Request
    from admin.routers import sensor
    app = FastAPI()
    app.include_router(chat.router)
    app.include_router(sensor.router)
    outcomes = []

    @app.middleware("http")
    async def audit(request: Request, call_next):
        device.clock[0] = REAL_TIME()
        response = await call_next(request)
        if request.method == "POST" and request.url.path == "/sensor/phone-usage":
            for period in ("recent", "week"):
                result = await dispatcher.execute_structured("read_phone_usage", {"period": period},
                    OWNER, OWNER, False, object(), char_id=CHAR, origin="assistant_loop")
                outcomes.append(result.result)
        return response

    flutter = shutil.which("flutter")
    root = Path(MOBILE).resolve(strict=True)
    assert flutter and (root / "test/phone_usage_fastapi_test.dart").is_file()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        instance = uvicorn.Server(uvicorn.Config(app, log_level="error", host="127.0.0.1", port=port))
        worker = threading.Thread(target=instance.run, kwargs={"sockets":[sock]}, daemon=True)
        worker.start()
        try:
            for _ in range(100):
                if instance.started:
                    break
                time.sleep(.05)
            assert instance.started
            subprocess.run([flutter, "test", "--no-pub", "--reporter=expanded",
                            f"--dart-define=PK14_TEST_PORT={port}", "test/phone_usage_fastapi_test.dart"],
                           cwd=root, check=True, timeout=150)
            assert len(outcomes) == 4
            assert "2222" in outcomes[0] and "4612" in outcomes[1]
            assert "test.app" not in str(outcomes)
            assert all("paused" in text for text in outcomes[2:])
            assert not usage.can_read(OWNER, CHAR)
        finally:
            instance.should_exit = True
            worker.join(timeout=5)
