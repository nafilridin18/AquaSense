"""Model loading and inference.

Model 1: scikit-learn DecisionTreeClassifier(max_depth=5), irrigate / don't.
Model 2: one LightGBM regressor per horizon (2, 4, 6, 12, 24 h) that predicts the
         CHANGE in soil moisture (percentage points).

Models are loaded lazily and exactly once (thread-safe), straight from the files
under ``models/``. The files are never modified. Model 2 is loaded from the text
boosters with ``lightgbm.Booster(model_file=...)``, never from the pickle.
"""
from __future__ import annotations

import importlib.util
import json
import threading
import time
from functools import lru_cache
from pathlib import Path

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
import sklearn

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
MODEL1_FEATURES = ["moisture_pct", "temp", "humidity"]   # order matters
MIN_HISTORY_HOURS = 25                                    # consecutive hourly values


def process_rss_mb() -> float:
    """Resident memory of this process in MB (Render free tier limit: 512 MB)."""
    try:
        with open("/proc/self/status", encoding="ascii") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024.0
    except OSError:
        pass
    import resource  # fallback (peak, not current)
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


class ModelStore:
    def __init__(self, models_dir: Path | str | None = None):
        self._dir = Path(models_dir) if models_dir else MODELS_DIR
        self._load_lock = threading.Lock()
        self._predict_lock = threading.Lock()
        self._loaded = False
        self._m1 = None
        self._boosters: dict[int, lgb.Booster] = {}
        self._feats: list[str] = []
        self._make_features = None
        self.load_seconds: float | None = None
        self.rss_after_load_mb: float | None = None

    # ------------------------------------------------------------------ loading
    @property
    def loaded(self) -> bool:
        return self._loaded

    def load(self) -> None:
        """Load both models once. Safe to call many times and from many threads."""
        if self._loaded:
            return
        with self._load_lock:
            if self._loaded:
                return
            started = time.perf_counter()
            self._load_model1()
            self._load_model2()
            self.load_seconds = time.perf_counter() - started
            self.rss_after_load_mb = process_rss_mb()
            self._loaded = True
            print(
                f"[models] loaded in {self.load_seconds:.2f}s | "
                f"process RSS = {self.rss_after_load_mb:.1f} MB (Render free limit: 512 MB)",
                flush=True,
            )

    def _load_model1(self) -> None:
        model = joblib.load(self._dir / "irrigation" / "irrigation_model.pkl")
        if type(model).__name__ != "DecisionTreeClassifier":
            raise RuntimeError(f"Model 1 is {type(model).__name__}, expected DecisionTreeClassifier")
        if list(model.feature_names_in_) != MODEL1_FEATURES:
            raise RuntimeError(f"Model 1 features are {list(model.feature_names_in_)}, expected {MODEL1_FEATURES}")
        if [int(c) for c in model.classes_] != [0, 1]:
            raise RuntimeError(f"Model 1 classes are {list(model.classes_)}, expected [0, 1]")
        self._m1 = model

    def _load_model2(self) -> None:
        fdir = self._dir / "forecast"
        meta = json.loads((fdir / "forecast_meta.json").read_text(encoding="utf-8"))
        self._feats = list(meta["feats"])

        # feature code shipped with the model: loaded from file, used unchanged
        spec = importlib.util.spec_from_file_location("aqua_features", fdir / "aqua_features.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self._make_features = module.make_features

        for h in meta["HZ"]:
            booster = lgb.Booster(model_file=str(fdir / "boosters" / f"h{h}.txt"))
            if booster.feature_name() != self._feats:
                raise RuntimeError(f"Booster h{h} feature names do not match forecast_meta.json")
            self._boosters[int(h)] = booster

    # ---------------------------------------------------------------- inference
    @property
    def horizons(self) -> list[int]:
        self.load()
        return sorted(self._boosters)

    def predict_irrigation(self, moisture: float, temp: float, humidity: float) -> float:
        """Model 1: probability that irrigation is needed (class 1)."""
        self.load()
        x = pd.DataFrame([[moisture, temp, humidity]], columns=MODEL1_FEATURES, dtype="float64")
        with self._predict_lock:
            return float(self._m1.predict_proba(x)[0][1])

    def forecast(self, series: pd.Series) -> dict[int, float] | None:
        """Model 2: forecast moisture (%) at +2/+4/+6/+12/+24 h.

        ``series``: hourly regular-grid Series (DatetimeIndex, values 0-100 %).
        Returns None unless the last 25 values are 25 consecutive, finite hourly values.
        """
        self.load()
        if not isinstance(series.index, pd.DatetimeIndex) or len(series) < MIN_HISTORY_HOURS:
            return None
        tail = series.iloc[-MIN_HISTORY_HOURS:].astype("float64")
        if not np.isfinite(tail.to_numpy()).all():
            return None
        if not ((tail.index[1:] - tail.index[:-1]) == pd.Timedelta(hours=1)).all():
            return None

        row = self._make_features(tail)[self._feats].iloc[[-1]]
        if row.isna().to_numpy().any():
            return None
        x = row.to_numpy()
        current = float(tail.iloc[-1])
        with self._predict_lock:
            return {
                h: float(np.clip(current + booster.predict(x)[0], 0.0, 100.0))
                for h, booster in sorted(self._boosters.items())
            }

    def version_tag(self) -> str:
        """Compact model-version string stored with every decision."""
        return (
            f"m1=dtree5(sklearn{sklearn.__version__});"
            f"m2=lgbm-h{'/'.join(str(h) for h in sorted(self._boosters) or [2, 4, 6, 12, 24])}"
            f"(lightgbm{lgb.__version__})"
        )


@lru_cache(maxsize=1)
def get_store() -> ModelStore:
    """Process-wide store. Models are loaded on first use (or at startup)."""
    return ModelStore()
