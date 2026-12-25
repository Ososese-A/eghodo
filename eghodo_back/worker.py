import sys

import psutil

from app import create_app
from app.services import jobs

if __name__ == "__main__":
    # main.py gives its own number, so this program stops by itself when the website is gone.
    website = int(sys.argv[1]) if len(sys.argv) > 1 else None
    with create_app().app_context():
        jobs.work_forever(lambda: website is None or psutil.pid_exists(website))
