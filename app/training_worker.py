from threading import Lock
from contextlib import contextmanager

import requests
from fastapi import FastAPI, HTTPException

from app.compute_features import compute_and_save_features
from app.train_xgboost import train_champion_model

app = FastAPI()
job_lock = Lock()


@contextmanager
def single_job():
    if not job_lock.acquire(blocking=False):
        raise HTTPException(409, "A batch job is already running")
    try:
        yield
    finally:
        job_lock.release()


@app.post("/compute_features")
def compute_features():
    with single_job():
        return {"status": "success", "message": "Features committed", "summary": compute_and_save_features()}


@app.post("/retrain_model")
def retrain_model():
    with single_job():
        metadata = train_champion_model()
        response = requests.post("http://api:8000/reload_model", timeout=60)
        response.raise_for_status()
        return {"status": "success", "message": "Champion reloaded", "metadata": metadata}
