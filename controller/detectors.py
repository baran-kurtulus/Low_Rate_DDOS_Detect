"""Dedektörler: ortak arayüz predict(X) -> 0/1 (CLAUDE.md > Önleme).

  - VolumeThresholdDetector: pps veya bps eşiği aşarsa saldırı.
  - FlowThresholdDetector: src_flow_count veya src_new_flow_rate eşiği aşarsa.
  - MLDetector: ml/train.py'nin kaydettiği joblib paketi.
  - ConfirmWindow: kaynak bazlı onay; son window_s saniyede min_detections
    farklı olayda (ts) tespit alan kaynak engellenir. Aynı ts'li satırlar tek
    olaydır (bir poll ya da bir FlowRemoved).

Eşikler meşru eğitim satırlarının p99,9 yüzdeliğidir (spec:
docs/superpowers/specs/2026-12-14-h6-h7-model-egitimi-design.md, karar 5).
X, features.FEATURE_COLUMNS sütunlarını içeren bir DataFrame'dir. Ryu import
etmez; çevrimdışı değerlendirme ve kontrolcü aynı sınıfları kullanır.
"""

import datetime
import json
import os
import subprocess
from collections import defaultdict, deque

try:
    import numpy as np
except ImportError:  # sistem Python'u: yalnızca ConfirmWindow kullanılabilir
    np = None

from features import FEATURE_COLUMNS

DEFAULT_QUANTILE = 0.999


class _ThresholdDetector(object):
    name = None
    columns = ()  # (öznitelik sütunu, nitelik adı)

    def __init__(self, **thresholds):
        for _, attr in self.columns:
            setattr(self, attr, thresholds.get(attr))

    def fit(self, X_legit, q=DEFAULT_QUANTILE):
        for col, attr in self.columns:
            setattr(self, attr, float(np.quantile(X_legit[col].to_numpy(dtype=float), q)))
        return self

    def predict(self, X):
        hit = np.zeros(len(X), dtype=bool)
        for col, attr in self.columns:
            hit |= X[col].to_numpy(dtype=float) > getattr(self, attr)
        return hit.astype(int)

    def to_dict(self):
        return {attr: getattr(self, attr) for _, attr in self.columns}


class VolumeThresholdDetector(_ThresholdDetector):
    name = "threshold_volume"
    columns = (("pps", "pps"), ("bps", "bps"))


class FlowThresholdDetector(_ThresholdDetector):
    name = "threshold_flow"
    columns = (("src_flow_count", "flow_count"), ("src_new_flow_rate", "new_flow_rate"))


_THRESHOLD_CLASSES = {c.name: c for c in (VolumeThresholdDetector, FlowThresholdDetector)}


def save_thresholds(path, detectors):
    with open(path, "w") as fh:
        json.dump({name: d.to_dict() for name, d in detectors.items()}, fh, indent=2)


def load_thresholds(path):
    with open(path) as fh:
        data = json.load(fh)
    return {name: _THRESHOLD_CLASSES[name](**vals) for name, vals in data.items()}


def _git_commit():
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        return subprocess.check_output(["git", "-C", repo, "rev-parse", "--short", "HEAD"],
                                       stderr=subprocess.DEVNULL).decode().strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def make_bundle(model, name, threshold, metrics=None):
    try:
        import sklearn
        skv = sklearn.__version__
    except ImportError:
        skv = ""
    return {"model": model, "feature_columns": list(FEATURE_COLUMNS),
            "threshold": float(threshold), "name": name, "sklearn_version": skv,
            "git_commit": _git_commit(),
            "trained_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "metrics": metrics or {}}


def force_single_thread(model):
    """Modelin (ve pipeline adımlarının) n_jobs'unu 1 yapar. Ryu, eventlet'i
    thread=True ile yamalar; joblib'in iş parçacığı havuzu bu durumda kilitlenir
    ve kontrolcü ilk tahminde donar."""
    if hasattr(model, "get_params"):
        keys = [k for k in model.get_params(deep=True) if k.split("__")[-1] == "n_jobs"]
        if keys:
            model.set_params(**{k: 1 for k in keys})
    return model


class MLDetector(object):
    """Paketi bir kez yükler; skor >= eşik ise saldırı. predict_proba yoksa
    decision_function kullanılır (eşik genelde 0)."""

    name = "ml"

    def __init__(self, bundle_path=None, bundle=None):
        if bundle is None:
            import joblib
            bundle = joblib.load(bundle_path)
        self.bundle = bundle
        self.model = force_single_thread(bundle["model"])
        self.columns = bundle["feature_columns"]
        self.threshold = bundle["threshold"]

    def score(self, X):
        X = X[self.columns]
        if hasattr(self.model, "predict_proba"):
            return self.model.predict_proba(X)[:, 1]
        return np.asarray(self.model.decision_function(X), dtype=float)

    def predict(self, X):
        return (self.score(X) >= self.threshold).astype(int)


class ConfirmWindow(object):
    def __init__(self, window_s=30.0, min_detections=2):
        self.window_s = window_s
        self.min_detections = min_detections
        self.blocked = set()
        self._events = defaultdict(deque)

    def unblock(self, src):
        """DROP kuralı süresi dolunca (hard_timeout) çağrılır; kaynak yeniden
        tespit edilip engellenebilir."""
        self.blocked.discard(src)
        self._events.pop(src, None)

    def observe(self, src, ts):
        """Pozitif bir satırı bildirir; kaynak tam bu çağrıda engellenirse True."""
        if src in self.blocked:
            return False
        ev = self._events[src]
        while ev and ev[0] < ts - self.window_s:
            ev.popleft()
        if not ev or ev[-1] != ts:
            ev.append(ts)
        if len(ev) >= self.min_detections:
            self.blocked.add(src)
            del self._events[src]
            return True
        return False
