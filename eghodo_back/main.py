import atexit
import os
import subprocess
import sys
from pathlib import Path

from app import create_app

app = create_app()


if __name__ == "__main__":
    from waitress import serve

    # The slow work, such as reading a scan, happens in a second program, so the website stays quick.
    worker = subprocess.Popen([sys.executable, "worker.py", str(os.getpid())], cwd=Path(__file__).parent)
    atexit.register(worker.terminate)
    print(f"Eghodo is running at http://localhost:{app.config['PORT']}")
    serve(
        app, host=app.config["HOST"], port=app.config["PORT"], threads=8,
        max_request_body_size=app.config["MOST_SCAN_BYTES"] + 1024 * 1024,
    )  # fmt: skip
