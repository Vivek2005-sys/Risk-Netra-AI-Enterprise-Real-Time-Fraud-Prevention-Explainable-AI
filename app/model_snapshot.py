from pathlib import Path
import hashlib
import json
import joblib


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def load_snapshot(directory):
    directory = Path(directory)
    metadata = json.loads((directory / "model_metadata.json").read_text())
    path = directory / "champion_model.pkl"
    expected = metadata.get("model_sha256", "")
    if len(expected) == 64 and all(ch in "0123456789abcdef" for ch in expected):
        archived = directory / "versions" / (expected + ".pkl")
        if archived.is_file():
            path = archived
    with path.open("rb") as f:
        checksum = hashlib.file_digest(f, "sha256").hexdigest()
        if metadata.get("model_sha256", checksum) != checksum:
            raise ValueError("Champion model and metadata checksum mismatch")
        f.seek(0)
        model = joblib.load(f)
    if list(model.feature_names_in_) != metadata["feature_cols"]:
        raise ValueError("Champion model and metadata feature names differ")
    identity = {"name": "RiskNetra_Champion", "version": metadata.get("model_version"),
                "run_id": metadata.get("mlflow_run_id"), "sha256": checksum}
    return model, metadata, identity
