"""
Starts FinGuard: the API with the web app, and the background worker.

    python run.py                 then open http://127.0.0.1:8000   (Ctrl+C stops both)
    python run.py --port 8001     if port 8000 is in use
"""
import argparse
import signal
import subprocess
import sys
import time
from pathlib import Path

import app  # noqa: E402,F401  (stops here with an explanation if Windows blocks a library FinGuard needs)

ROOT = Path(__file__).resolve().parent


def stop(*_):
    raise KeyboardInterrupt


def main():
    signal.signal(signal.SIGTERM, stop)            # closing the terminal or a service manager stops both parts too
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    port = ap.parse_args().port
    processes = [subprocess.Popen([sys.executable, *args], cwd=ROOT) for args in (
        ["-m", "uvicorn", "app.main:app", "--port", str(port)], [str(ROOT / "app" / "worker.py")])]
    print(f"FinGuard is starting: http://127.0.0.1:{port}   (Ctrl+C to stop)")
    try:
        api, worker = processes
        while api.poll() is None:
            if worker and worker.poll() is not None:
                print("The background worker stopped - see the message above. The web app, transfers and fraud rules keep working;\n"
                      "model scores, detection logs and e-mails wait until you start it again:  python app/worker.py")
                worker = None
            time.sleep(0.5)
        print("The API stopped - see the message above.")
    except KeyboardInterrupt:
        pass
    finally:
        for p in processes:
            if p.poll() is None:
                p.terminate()
        for p in processes:
            p.wait()


if __name__ == "__main__":
    main()
