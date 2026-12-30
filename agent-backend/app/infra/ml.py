"""Run the V5 issue classifier and bundled evidence router in one process."""
from __future__ import annotations

from functools import lru_cache
import hashlib
import importlib
import importlib.util
import json
import os
from pathlib import Path
import sys
from threading import Lock

import joblib

_import_lock = Lock()
_CLASSIFIER_SHA256 = "9a62fad596e436fe74c16f76159f9120a50437bb9c056b65909de89f622525d7"
_ROUTER_VERSION = "2026-12-25_evidence_risk_v1"


def handoff_root() -> Path:
    return Path(__file__).resolve().parents[3] / "ml_models"


def router_root() -> Path:
    return Path(os.environ.get("ML_ROUTER_ROOT", handoff_root() / "router")).resolve()


def classifier_root() -> Path:
    return Path(os.environ.get("ML_CLASSIFIER_ROOT", handoff_root() / "classifier")).resolve()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _package(package: Path):
    spec = importlib.util.spec_from_file_location(
        "src", package / "__init__.py", submodule_search_locations=[str(package)]
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Model source package unavailable: {package}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["src"] = module
    spec.loader.exec_module(module)
    return module


@lru_cache(maxsize=4)
def _load_classifier(artifact: Path, package: Path):
    if _sha256(artifact) != _CLASSIFIER_SHA256:
        raise ValueError("V5 classifier artifact hash mismatch")
    # Pickle refers to src.preprocessing. Restore the Router's src after load.
    with _import_lock:
        saved = {name: module for name, module in sys.modules.items()
                 if name == "src" or name.startswith("src.")}
        for name in saved:
            del sys.modules[name]
        try:
            _package(package)
            importlib.import_module("src.preprocessing")
            model = joblib.load(artifact)
        finally:
            for name in tuple(sys.modules):
                if name == "src" or name.startswith("src."):
                    del sys.modules[name]
            sys.modules.update(saved)
    return model


def _router_modules():
    package = router_root() / "src"
    with _import_lock:
        existing = sys.modules.get("src")
        if existing is not None:
            if Path(existing.__file__ or "").resolve() != package / "__init__.py":
                raise RuntimeError("Conflicting src package; isolate the standalone classifier")
        else:
            _package(package)
        return (importlib.import_module("src.evidence_router"),
                importlib.import_module("src.features"))


def predict_incident(text: str) -> dict:
    """Use V5 probabilities for the evidence rule and optional fitted proxy."""
    mode = os.environ.get("ML_ROUTER_MODE", "rule")
    if mode not in ("rule", "ml"):
        raise ValueError("ML_ROUTER_MODE must be rule or ml")
    directory = Path(os.environ.get("ML_MODEL_DIRECTORY", router_root() / "models" / _ROUTER_VERSION))
    artifact = classifier_root() / "models" / "2026-12-30_grouped_v5_r2" / "classifier.joblib"
    try:
        router, features = _router_modules()
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        if (manifest["method"] != router.RUN_METHOD
                or manifest["feature_version"] != features.FEATURE_VERSION
                or manifest["normalization_version"] != features.NORMALIZATION_VERSION):
            raise ValueError("Incompatible Router artifact")
        if _sha256(directory / "classifier_train_only.joblib") != manifest["classifier_sha256"]:
            raise ValueError("Router paired classifier hash mismatch")
        classifier = _load_classifier(artifact, classifier_root() / "src")
        values, _ = features.extract_text_features(text)
        values.update(features.classifier_features(list(classifier.classes_), classifier.predict_proba([text])[0]))
        result = {**router.evidence_routing(values), "routing_method": router.RUN_METHOD,
                  "risk_threshold": router.RISK_THRESHOLD,
                  "classifier_label": values["classifier_label"],
                  "classifier_confidence": values["classifier_confidence"],
                  "confidence_margin": values["confidence_margin"]}
        if mode == "ml":
            proxy_path = directory / "router.pkl"
            if _sha256(proxy_path) != manifest["router_sha256"]:
                raise ValueError("Router proxy hash mismatch")
            proxy = joblib.load(proxy_path)
            p = float(router.strong_probability(proxy, [values], manifest["feature_columns"])[0])
            result.update(policy_version="D-010", proxy_threshold=router.PROXY_THRESHOLD,
                          model_strong_probability=p,
                          model_tier="strong" if p > router.PROXY_THRESHOLD else "cheap",
                          routing_method="evidence_risk_ml_proxy")
        return result
    except Exception as exc:
        return {"model_tier": "strong", "risk_score": None, "routing_method": "fallback",
                "reason": "MODEL_OR_INPUT_UNAVAILABLE", "error": str(exc)}
