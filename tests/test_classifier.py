import csv
import hashlib
import json
import subprocess
import sys
from collections import Counter
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace

import joblib
import numpy as np
import pytest
from pydantic import ValidationError
from scipy.sparse import issparse

from app.classifier.dataset import COLUMNS, DatasetError, PromptRecord
from app.classifier.dataset_quality import fingerprint
from app.classifier.features import length_features, numeric_features
from app.classifier.predict import ClassifierError, ComplexityClassifier
from app.classifier.splitting import (
    AUTHORIZED, ROOT, SnapshotIdentity, TrainingExample, _membership_hash, check_template_families,
    create_split, load_or_freeze_split, load_verified_snapshot, verify_split,
)
from app.classifier.train import MANIFEST_FILE, MODEL_FILE, fit_and_evaluate, runtime_versions, select_model, validation_metrics
from app.schemas import Prediction


@pytest.fixture
def examples():
    prototypes = {
        "simple": "What is the capital city",
        "medium": "Explain how two processes differ with an example",
        "complex": "Prove correctness of a concurrent protocol with failures and memory constraints",
    }
    return [
        TrainingExample(PromptRecord(f"{tier}-{i:02}", f"{text} item{i}?", "logic", tier,
                                     "synthetic", f"paired-{tier}" if i < 2 else f"{tier}-{i}"),
                        "human_verified" if i % 3 == 0 else "ai_reviewed_only")
        for tier, text in prototypes.items() for i in range(12)
    ]


@pytest.fixture
def frozen_fixture(tmp_path, examples):
    dataset, manifest = tmp_path / "training.csv", tmp_path / "manifest.json"
    with dataset.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, (*COLUMNS, "label_provenance"))
        writer.writeheader()
        writer.writerows({**asdict(e.record), "label_provenance": e.provenance} for e in examples)
    identity = SnapshotIdentity("fixture", hashlib.sha256(dataset.read_bytes()).hexdigest(),
                                fingerprint([e.record for e in examples]))
    manifest.write_text(json.dumps({
        "authorization": "explicit_ai_assisted_export_flag", "version": identity.version,
        "export_csv_sha256": identity.csv_sha256, "ordered_records_sha256": identity.ordered_sha256,
        "provenance_counts": dict(Counter(e.provenance for e in examples)),
        "included": len(examples), "excluded": {},
    }), encoding="utf-8")
    return dataset, manifest, identity


def test_authorized_snapshot_and_contrast_metadata():
    data = ROOT / "data"
    rows, manifest = load_verified_snapshot(data / "prompts_training_ai_assisted.csv",
                                           data / "prompts_training_ai_assisted_manifest.json")
    assert len(rows) == 272
    assert manifest["provenance_counts"] == {"human_verified": 74, "ai_reviewed_only": 198}
    check_template_families(rows, data / "template_families.json")


def test_load_fixture(frozen_fixture, examples):
    assert load_verified_snapshot(*frozen_fixture)[0] == examples


@pytest.mark.parametrize("file_index", [0, 1])
def test_missing_snapshot(file_index, frozen_fixture):
    frozen_fixture[file_index].unlink()
    with pytest.raises(DatasetError):
        load_verified_snapshot(*frozen_fixture)


@pytest.mark.parametrize("field", ["version", "authorization", "ordered_records_sha256", "provenance_counts", "excluded"])
def test_invalid_snapshot_manifest(field, frozen_fixture):
    _, manifest, _ = frozen_fixture
    content = json.loads(manifest.read_text(encoding="utf-8"))
    content[field] = "tampered"
    manifest.write_text(json.dumps(content), encoding="utf-8")
    with pytest.raises(DatasetError):
        load_verified_snapshot(*frozen_fixture)


def test_csv_hash_mismatch(frozen_fixture):
    dataset, _, _ = frozen_fixture
    dataset.write_bytes(dataset.read_bytes() + b"\n")
    with pytest.raises(DatasetError, match="authorized snapshot"):
        load_verified_snapshot(*frozen_fixture)


def test_deterministic_split_preserves_groups(examples):
    split = create_split(examples)
    assert split == create_split(list(reversed(examples)))
    partitions = verify_split(split, examples)
    groups = [{e.record.template_group for e in batch} for batch in partitions.values()]
    assert sum(map(len, groups)) == len(set.union(*groups))
    assert {e.record.id for batch in partitions.values() for e in batch} == {e.record.id for e in examples}
    assert all(len({e.record.tier for e in batch}) == 3 for batch in partitions.values())


@pytest.mark.parametrize("tamper", ["fingerprint", "repeat_id", "group", "prompt"])
def test_invalid_frozen_split(tamper, examples):
    split = create_split(examples)
    membership = split["partitions"]
    if tamper == "fingerprint":
        split["split_sha256"] = "changed"
    elif tamper == "repeat_id":
        membership["validation"].append(membership["train"][0])
    else:
        source = next(i for i, e in enumerate(examples) if e.record.id == membership["train"][0])
        target = next(e.record for e in examples if e.record.id == membership["validation"][0])
        changes = {"template_group": target.template_group} if tamper == "group" else {"prompt": target.prompt.swapcase()}
        examples[source] = replace(examples[source], record=replace(examples[source].record, **changes))
    if tamper != "fingerprint":
        split["split_sha256"] = _membership_hash(membership, AUTHORIZED, 42)
    with pytest.raises(DatasetError):
        verify_split(split, examples)


def test_insufficient_groups(examples):
    with pytest.raises(DatasetError, match="groups"):
        create_split([replace(e, record=replace(e.record, template_group="only")) for e in examples])


def test_freeze_reuse_preserves_file(tmp_path, examples):
    path = tmp_path / "split.json"
    first, _ = load_or_freeze_split(path, examples)
    before = path.read_bytes()
    assert load_or_freeze_split(path, examples)[0] == first
    assert path.read_bytes() == before


def test_numeric_features_are_deterministic():
    prompts = ["a bc?\ndef f(x)", "+ -"]
    assert length_features(prompts).tolist() == [[14, 5], [3, 0]]
    assert numeric_features(prompts).tolist() == [[14, 5, 1.6, 2, 2, 1, 1], [3, 0, 0, 1, 1, 0, 0]]


@pytest.fixture
def fitted(examples):
    train = [e for e in examples if int(e.record.id.rsplit("-", 1)[1]) < 9]
    validation = [replace(e, record=replace(e.record, prompt=e.record.prompt + " validationonlytoken"))
                  for e in examples if e not in train]
    return train, validation, fit_and_evaluate(train, validation, {})


def test_fit_has_train_only_vocabulary_and_scaling(fitted):
    train, validation, (models, reports) = fitted
    numeric = models["tfidf_numeric"].named_steps["features"]
    vectorizer = dict(numeric.transformer_list)["tfidf"]
    assert "validationonlytoken" not in vectorizer.vocabulary_
    assert vectorizer.transform(["unseentoken"]).nnz == 0
    assert "human_verified" not in vectorizer.vocabulary_ and "paired" not in vectorizer.vocabulary_
    expected_means = numeric_features([e.record.prompt for e in train]).mean(axis=0)
    np.testing.assert_allclose(dict(numeric.transformer_list)["numeric"].named_steps["scale"].mean_, expected_means)
    assert issparse(numeric.transform([validation[0].record.prompt]))
    assert len(models) == 4 and all(result["count"] == len(validation) for result in reports.values())
    assert reports["majority"]["accuracy"] == pytest.approx(1/3)
    assert models["length_only"].predict(["A"]).shape == (1,)
    assert len(models["tfidf_only"].classes_) == 3


def test_confusion_matrix_and_missing_class():
    result = validation_metrics(["simple", "medium", "complex"], ["simple", "simple", "simple"])
    assert result["confusion_matrix"] == [[1, 0, 0], [1, 0, 0], [1, 0, 0]]
    assert result["complex_to_simple"] == result["medium_to_simple"] == 1
    assert result["per_class"]["complex"]["precision"] == 0
    assert result["macro_f1"] == pytest.approx(1/6)


def test_selection_prefers_sparse_only_when_tied(fitted):
    _, _, (_, reports) = fitted
    reports["tfidf_numeric"] = reports["tfidf_only"].copy()
    assert select_model(reports) == "tfidf_only"


@pytest.fixture
def model_files(tmp_path, fitted):
    train, _, (models, _) = fitted
    pipeline = models["tfidf_numeric"]
    manifest = {
        "format_version": 1, "variant": "tfidf_numeric", "classes": pipeline.classes_.tolist(),
        "runtime_versions": runtime_versions(), "dataset_sha256": AUTHORIZED.ordered_sha256,
        "dataset_version": AUTHORIZED.version, "classifier_version": "m05-v1-fixture", "split_sha256": "0" * 64,
    }
    artifact = tmp_path / MODEL_FILE
    joblib.dump(pipeline, artifact, compress=3)
    manifest["artifact_sha256"] = hashlib.sha256(artifact.read_bytes()).hexdigest()
    (tmp_path / MANIFEST_FILE).write_text(json.dumps(manifest), encoding="utf-8")
    return tmp_path, pipeline, train[0].record.prompt


def test_fresh_process_reload_and_probability_mapping(model_files):
    model_dir, pipeline, prompt = model_files
    classifier = ComplexityClassifier.load(model_dir)
    prediction, probabilities = classifier.predict_with_probabilities(prompt)
    assert isinstance(prediction, Prediction)
    assert prediction.confidence == probabilities[prediction.tier]
    assert list(probabilities) == pipeline.classes_.tolist()
    fresh = subprocess.run([sys.executable, "-m", "app.classifier.predict", "--prompt", prompt,
                            "--model-dir", str(model_dir)], check=True, capture_output=True, text=True, timeout=30)
    assert json.loads(fresh.stdout)["probabilities"] == pytest.approx(probabilities)
    np.testing.assert_allclose(list(probabilities.values()), pipeline.predict_proba([prompt])[0])


@pytest.mark.parametrize("mode", ["missing_manifest", "missing_model", "bad_checksum", "corrupt_model", "versions", "class_order"])
def test_artifact_failures(mode, model_files):
    path, _, _ = model_files
    artifact, man = path / MODEL_FILE, path / MANIFEST_FILE
    settings = json.loads(man.read_text(encoding="utf-8"))
    if mode == "missing_manifest":
        man.unlink()
    elif mode == "missing_model":
        artifact.unlink()
    elif mode in {"bad_checksum", "corrupt_model"}:
        artifact.write_bytes(b"bad pickle")
        if mode == "corrupt_model":
            settings["artifact_sha256"] = hashlib.sha256(artifact.read_bytes()).hexdigest()
    elif mode == "versions":
        settings["runtime_versions"]["scikit-learn"] = "incompatible"
    else:
        settings["classes"] = ["invalid", "medium", "simple"]
    if man.exists():
        man.write_text(json.dumps(settings), encoding="utf-8")
    with pytest.raises(ClassifierError):
        ComplexityClassifier.load(path)


@pytest.mark.parametrize("prompt", ["", "   ", 123, "x"*8001])
def test_invalid_prompt(prompt, fitted):
    _, _, (models, _) = fitted
    pipeline = models["tfidf_only"]
    classifier = ComplexityClassifier(pipeline, {"classifier_version": "fixture", "classes": pipeline.classes_.tolist()})
    with pytest.raises(ValidationError):
        classifier.predict_complexity(prompt)


@pytest.mark.parametrize("probabilities", [[[float("nan"), 0, 1]], [[-0.1, 0.1, 1]], [[0.1, 0.1, 0.1]], [[1.0]]])
def test_invalid_probabilities(probabilities):
    model = SimpleNamespace(classes_=["complex","simple","medium"], predict=lambda _: ["simple"],
                            predict_proba=lambda _: probabilities)
    service = ComplexityClassifier(model, {"classifier_version": "fixture", "classes": model.classes_})
    with pytest.raises(ClassifierError, match="invalid class probabilities"):
        service.predict_complexity("Describe the weather")
