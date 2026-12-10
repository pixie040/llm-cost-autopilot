"""Train and compare four M05 approaches on the frozen validation partition."""
import argparse
import hashlib
import json
import platform
import sys
import warnings
from collections import Counter
from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path
from time import perf_counter

import joblib
import numpy as np
from scipy.sparse import issparse
from sklearn.dummy import DummyClassifier
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler
from threadpoolctl import threadpool_limits

from app.classifier.dataset import TIERS, DatasetError
from app.classifier.features import NUMERIC_NAMES, TFIDF_SETTINGS, length_features, make_features
from app.classifier.splitting import (
    AUTHORIZED, ROOT, SEED, TrainingExample, check_template_families, load_or_freeze_split,
    load_verified_snapshot, partition_summary, read_object, write_json_exclusive,
)

MODEL_DIR = ROOT / "models" / "m05"
MODEL_FILE = "classifier.joblib"
MANIFEST_FILE = "manifest.json"
MODEL_SETTINGS = {"solver": "lbfgs", "penalty": "l2", "C": 1.0, "class_weight": None,
                  "max_iter": 1000, "tol": 1e-4, "random_state": SEED}
PACKAGES = ("scikit-learn", "numpy", "scipy", "joblib", "threadpoolctl")
CANDIDATES = ("tfidf_only", "tfidf_numeric")
SELECTION = "Prefer macro F1 beyond 0.02; within 0.02 compare complex recall, then complex-to-simple errors, then prefer TF-IDF only."
LIMITATIONS = [
    "Small synthetic corpus with a mixture of human-verified and AI-reviewed labels.",
    "Prompt length can be a shortcut even for TF-IDF.",
    "Class probabilities are uncalibrated estimates. No generation quality or routing was evaluated.",
    "Final test membership was reserved and received no predictions.",
]


class TrainingError(RuntimeError):
    """Training or publication could not produce a valid artifact."""


def runtime_versions() -> dict[str, str]:
    return {"python": platform.python_version(), **{package: version(package) for package in PACKAGES}}


def make_models() -> dict[str, Pipeline | DummyClassifier]:
    return {
        "majority": DummyClassifier(strategy="most_frequent"),
        "length_only": Pipeline([("length", FunctionTransformer(length_features)),
                                 ("scale", StandardScaler()), ("model", LogisticRegression(**MODEL_SETTINGS))]),
        **{name: Pipeline([("features", make_features(with_numeric=name == "tfidf_numeric")),
                           ("model", LogisticRegression(**MODEL_SETTINGS))]) for name in CANDIDATES},
    }


def validation_metrics(truth: Sequence[str], predicted: Sequence[str]) -> dict:
    if len(truth) != len(predicted) or not len(truth):
        raise ValueError("Validation labels and predictions must have the same nonzero size")
    labels = list(TIERS)
    precision, recall, f1, support = precision_recall_fscore_support(
        truth, predicted, labels=labels, zero_division=0,
    )
    matrix = confusion_matrix(truth, predicted, labels=labels)
    per_class = {tier: {"precision": float(precision[i]), "recall": float(recall[i]),
                        "f1": float(f1[i]), "support": int(support[i]),
                        "predicted": int(matrix[:, i].sum())} for i, tier in enumerate(labels)}
    return {
        "count": len(truth), "accuracy": float(accuracy_score(truth, predicted)),
        "macro_precision": float(precision.mean()), "macro_recall": float(recall.mean()),
        "macro_f1": float(f1.mean()), "weighted_f1": float((f1 * support).sum() / len(truth)),
        "label_order": labels, "per_class": per_class, "confusion_matrix": matrix.tolist(),
        "complex_to_simple": int(matrix[2, 0]), "medium_to_simple": int(matrix[1, 0]),
        "simple_to_complex": int(matrix[0, 2]), "undefined_metric_value": 0,
    }


def _subgroup_results(
    examples: Sequence[TrainingExample], predictions: Sequence[str], contrasts: dict,
) -> dict:
    def score(indices: list[int]) -> dict:
        return {"count": len(indices), "correct": sum(examples[i].record.tier == predictions[i] for i in indices)}
    short_complex = [i for i, e in enumerate(examples) if e.record.tier == "complex" and len(e.record.prompt) < 80]
    long_simple = [i for i, e in enumerate(examples) if e.record.tier == "simple" and len(e.record.prompt) >= 160]
    tasks = sorted({e.record.task for e in examples})
    groups = {}
    for name, family in contrasts.items():
        indices = [i for i, e in enumerate(examples) if e.record.id in family["members"]]
        tiers = {predictions[i] for i in indices}
        groups[name] = {
            **score(indices), "ids": [examples[i].record.id for i in indices],
            "predicted_tiers": [predictions[i] for i in indices],
            "expected_pattern": family["type"],
            "pattern_matched": (None if len(indices) != len(family["members"])
                                else len(tiers) == 1 if family["type"] == "Type A" else len(tiers) > 1),
        }
    return {
        "short_complex_under_80_chars": score(short_complex),
        "long_simple_at_least_160_chars": score(long_simple),
        "provenance": {key: score([i for i, e in enumerate(examples) if e.provenance == key])
                       for key in ("human_verified", "ai_reviewed_only")},
        "tasks": {task: score([i for i, e in enumerate(examples) if e.record.task == task]) for task in tasks},
        "contrasts": groups,
    }


def _feature_stats(model: Pipeline, train_prompts: list[str], numeric: bool) -> dict:
    features = model.named_steps["features"]
    matrix = features.transform(train_prompts)
    vectorizer = dict(features.transformer_list)["tfidf"] if numeric else features
    return {"vocabulary": len(vectorizer.vocabulary_), "train_shape": list(matrix.shape),
            "sparse": issparse(matrix),
            "matrix_bytes": matrix.data.nbytes + matrix.indices.nbytes + matrix.indptr.nbytes}


def fit_and_evaluate(
    train: Sequence[TrainingExample], validation: Sequence[TrainingExample], contrasts: dict,
) -> tuple[dict[str, Pipeline | DummyClassifier], dict[str, dict]]:
    """The fitting API accepts exactly the two partitions M05 may use."""
    train_prompts = [e.record.prompt for e in train]
    train_tiers = [e.record.tier for e in train]
    validation_prompts = [e.record.prompt for e in validation]
    validation_tiers = [e.record.tier for e in validation]
    models = make_models()
    reports = {}
    with threadpool_limits(limits=1):
        for name, model in models.items():
            started = perf_counter()
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", ConvergenceWarning)
                    model.fit(train_prompts, train_tiers)
            except ConvergenceWarning as error:
                raise TrainingError(f"{name} did not converge: {error}") from error
            seconds = perf_counter() - started
            predicted = model.predict(validation_prompts).tolist()
            entry = {
                **validation_metrics(validation_tiers, predicted),
                "fit_seconds": seconds,
                "subgroups": _subgroup_results(validation, predicted, contrasts),
                "errors": [{"id": e.record.id, "true_tier": e.record.tier, "predicted_tier": guess,
                            "task": e.record.task, "provenance": e.provenance}
                           for e, guess in zip(validation, predicted, strict=True) if e.record.tier != guess],
            }
            if name != "majority":
                entry["optimizer_iterations"] = model.named_steps["model"].n_iter_.tolist()
                entry["converged"] = True
            if name in CANDIDATES:
                entry["features"] = _feature_stats(model, train_prompts, name == "tfidf_numeric")
            reports[name] = entry
    return models, reports


def select_model(reports: dict[str, dict]) -> str:
    best_f1 = max(reports[name]["macro_f1"] for name in CANDIDATES)
    near = [name for name in CANDIDATES if best_f1 - reports[name]["macro_f1"] <= 0.02]
    return min(near, key=lambda name: (
        -reports[name]["per_class"]["complex"]["recall"],
        reports[name]["complex_to_simple"], CANDIDATES.index(name),
    ))


def train_classifier(model_dir: Path, split_path: Path, report_path: Path) -> dict:
    if model_dir.exists() or report_path.exists():
        raise TrainingError("Model directory and validation report must be new paths. Reuse the existing split.")
    data = ROOT / "data"
    rows, source = load_verified_snapshot(
        data / "prompts_training_ai_assisted.csv", data / "prompts_training_ai_assisted_manifest.json",
    )
    families_path = data / "template_families.json"
    check_template_families(rows, families_path)
    contrasts = {k: v for k, v in read_object(families_path).items() if v["type"] in ("Type A", "Type B")}
    split, partitions = load_or_freeze_split(split_path, rows)
    started = perf_counter()
    models, reports = fit_and_evaluate(partitions["train"], partitions["validation"], contrasts)
    seconds = perf_counter() - started
    selected = select_model(reports)
    pipeline = models[selected]
    model_dir.mkdir(parents=True, exist_ok=False)
    artifact = model_dir / MODEL_FILE
    with artifact.open("xb") as stream:
        joblib.dump(pipeline, stream, compress=3)
    restored = joblib.load(artifact)
    validation_prompts = [e.record.prompt for e in partitions["validation"]]
    if (not np.array_equal(pipeline.predict(validation_prompts), restored.predict(validation_prompts))
            or not np.allclose(pipeline.predict_proba(validation_prompts),
                               restored.predict_proba(validation_prompts), rtol=1e-10, atol=1e-12)):
        raise TrainingError("Validation predictions changed after artifact reload")
    manifest = {
        "format_version": 1, "classifier_version": f"m05-v1-{selected.replace('_', '-')}-{split['split_sha256'][:12]}",
        "dataset_version": AUTHORIZED.version, "dataset_sha256": AUTHORIZED.ordered_sha256,
        "dataset_csv_sha256": AUTHORIZED.csv_sha256, "split_sha256": split["split_sha256"],
        "seed": SEED, "variant": selected, "model_type": "multinomial_logistic_regression",
        "model_settings": MODEL_SETTINGS, "vectorizer_settings": TFIDF_SETTINGS,
        "numeric_features": list(NUMERIC_NAMES) if selected == "tfidf_numeric" else [],
        "numeric_scaler": "StandardScaler fitted on train" if selected == "tfidf_numeric" else None,
        "classes": pipeline.classes_.tolist(), "runtime_versions": runtime_versions(),
        "training_seconds": reports[selected]["fit_seconds"],
        "validation_metrics": reports[selected], "artifact_sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
        "artifact_bytes": artifact.stat().st_size, "limitations": LIMITATIONS,
    }
    report = {
        "classifier_version": manifest["classifier_version"], "dataset_version": source["version"],
        "dataset_sha256": AUTHORIZED.ordered_sha256, "split_sha256": split["split_sha256"],
        "excluded": source["excluded"], "partitions": partition_summary(partitions),
        "selection_rule": SELECTION, "selected": selected, "validation": reports,
        "total_fit_and_validation_seconds": seconds, "reload_equivalence_verified": True, "blas_threads": 1, "platform": platform.platform(),
        "runtime_versions": manifest["runtime_versions"], "limitations": LIMITATIONS,
    }
    write_json_exclusive(report_path, report)
    write_json_exclusive(model_dir / MANIFEST_FILE, manifest)
    return {"classifier_version": manifest["classifier_version"], "selected": selected,
            "validation_macro_f1": reports[selected]["macro_f1"], "artifact_sha256": manifest["artifact_sha256"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, default=MODEL_DIR)
    parser.add_argument("--split", type=Path, default=ROOT / "reports" / "classifier_split.json")
    parser.add_argument("--report", type=Path, default=ROOT / "reports" / "classifier_validation.json")
    args = parser.parse_args(argv)
    try:
        targets = [p.resolve() for p in (args.split, args.report, args.model_dir)]
        if len(set(targets)) != len(targets) or any(targets[-1] in p.parents for p in targets[:-1]):
            raise TrainingError("Use distinct paths for the report, split and model directory")
        print(json.dumps(train_classifier(args.model_dir, args.split, args.report), indent=2))
    except (TrainingError, DatasetError, OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
