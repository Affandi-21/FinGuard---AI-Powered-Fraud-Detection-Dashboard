"""Where the models and results are kept: the trees in models/*.json, the metrics in models/metrics_<dataset>.json and in
MongoDB (model_runs)."""
import json
import os

from pymongo.errors import PyMongoError

from app import mongo
from app.config import ROOT

MODEL_DIR = ROOT / "models"
MODEL_FILE = MODEL_DIR / "finguard_models.json"        # trained on this computer by train.py
INCLUDED_FILE = MODEL_DIR / "included_models.json"     # delivered with the project, used until train.py has run
DATASETS = ("synthetic", "kaggle_ulb")


def model_file():
    return MODEL_FILE if MODEL_FILE.exists() else INCLUDED_FILE


def read_models(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_models(bundle, path=MODEL_FILE):
    """Written in one step, because the worker may be reading the file."""
    MODEL_DIR.mkdir(exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps(bundle, separators=(",", ":")), encoding="utf-8")
    os.replace(part, path)


def save_run(run):
    MODEL_DIR.mkdir(exist_ok=True)
    (MODEL_DIR / f"metrics_{run['dataset']}.json").write_text(json.dumps(run, indent=2), encoding="utf-8")
    try:
        mongo.log_model_run(run)
        print("Metrics saved to models/ and to the MongoDB collection model_runs.")
    except PyMongoError:
        print("Metrics saved to models/. MongoDB is not reachable, so model_runs was not updated.")


def latest_run(dataset):
    """The newest metrics: from MongoDB, or from the file when MongoDB is down or empty."""
    try:
        run = mongo.latest_model_run(dataset)
    except PyMongoError:
        run = None
    if run is None:
        f = MODEL_DIR / f"metrics_{dataset}.json"
        run = json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
    return run
