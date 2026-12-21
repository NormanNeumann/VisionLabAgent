"""Check DOM interaction against the real loopback app with a temporary database."""

import os
import socket
import subprocess
import tempfile
import threading
import time

import uvicorn
from visionlab.api import create_app
from visionlab import research, loop_transport
from visionlab.store import connect
from visionlab.loop_worker import require_cloud


def main():
    require_cloud()
    with tempfile.TemporaryDirectory() as root, socket.socket() as sock:
        os.environ.update(VL_DB=root + "/tracker.db", VL_LEGACY_DB=root + "/empty.db")
        engine = connect("sqlite:///" + root + "/test.db")
        research.save(
            engine,
            research.Study(id="demo", name="读码验收", question="如何减少拒读？"),
        )

        def unexpected(*args):
            raise AssertionError("No real VM may be contacted in the UI test")

        loop_transport.perform = unexpected
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(create_app(engine), log_level="error"))
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            subprocess.run(
                [
                    "node",
                    "tests/loop_ui.cjs",
                    "http://127.0.0.1:" + str(sock.getsockname()[1]),
                ],
                check=True,
                timeout=40,
            )
        finally:
            server.should_exit = True
            thread.join(timeout=3)
            engine.dispose()


if __name__ == "__main__":
    main()
