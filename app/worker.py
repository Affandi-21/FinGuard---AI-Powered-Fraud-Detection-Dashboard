"""
FinGuard background worker. python run.py starts it for you; on its own:  python app/worker.py

PostgreSQL signals every new transaction, alert and review with NOTIFY. The worker then
  1. scores new transactions with the ML models and raises model alerts   (also while MongoDB is down)
  2. copies new alerts and status changes to MongoDB (alert_logs)
  3. writes a simulated e-mail for every new high-severity alert (email_outbox)
It also checks every 30 seconds by itself, so nothing is lost if it was stopped for a while.
"""
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import mongo  # noqa: E402
from app.emails import queue_emails  # noqa: E402
from app.ml.scoring import Scorer  # noqa: E402
from app.ml.store import MODEL_FILE, model_file  # noqa: E402
from app.mongo_sync import log, watch  # noqa: E402


def run(stop, poll_seconds=30, quiet=False):
    scorer = Scorer()
    watch(stop, poll_seconds, quiet, before_sync=scorer.score_new, after_sync=queue_emails)


def main():
    if not model_file().exists():
        log("no ML models found, so only the rules raise alerts. Run  python app/ml/train.py")
    elif not MODEL_FILE.exists():
        log("using the ML models delivered with the project. Test them on your data with  python app/ml/train.py")
    if not mongo.is_available():
        log(f"MongoDB is not reachable at {mongo.safe_url()} - will keep trying")
    log("worker started (Ctrl+C to stop)")
    stop = threading.Event()
    try:
        run(stop)
    except KeyboardInterrupt:
        stop.set()
        log("worker stopped")


if __name__ == "__main__":
    main()
