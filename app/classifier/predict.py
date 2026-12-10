"""Predict rubric complexity using a trusted, locally trained M05 artifact."""
import argparse
import hashlib
import io
import json
import re
import sys
from pathlib import Path

import joblib
import numpy as np
from pydantic import Field, ValidationError
from sklearn.pipeline import Pipeline

from app.classifier.dataset import TIERS, DatasetError
from app.classifier.splitting import AUTHORIZED, read_object
from app.classifier.train import CANDIDATES, MANIFEST_FILE, MODEL_DIR, MODEL_FILE, runtime_versions
from app.schemas.prediction import ComplexityTier, Prediction
from app.schemas.request import PromptRequest


class ClassifierError(RuntimeError):
    """The classifier could not load or produce a valid prediction."""


class ClassifierPrediction(Prediction):
    classifier_version: str = Field(min_length=1)


class ComplexityClassifier:
    def __init__(self, pipeline: Pipeline, manifest: dict) -> None:
        self.pipeline = pipeline
        self.classifier_version = manifest["classifier_version"]
        try:
            self.classes = tuple(ComplexityTier(label) for label in pipeline.classes_)
        except (ValueError, TypeError, AttributeError) as error:
            raise ClassifierError("Fitted artifact has unexpected class labels") from error
        if len(self.classes) != len(TIERS) or set(self.classes) != set(TIERS) or list(self.classes) != manifest["classes"]:
            raise ClassifierError("Fitted artifact class ordering does not match its manifest")

    @classmethod
    def load(cls, model_dir: Path = MODEL_DIR) -> "ComplexityClassifier":
        """Only call with paths whose Joblib bytes and manifest are trusted."""
        try:
            manifest = read_object(model_dir / MANIFEST_FILE)
            version_tag = manifest.get("classifier_version")
            classes = manifest.get("classes")
            split_hash = manifest.get("split_sha256")
            if (manifest.get("format_version") != 1 or manifest.get("variant") not in CANDIDATES
                    or manifest.get("dataset_sha256") != AUTHORIZED.ordered_sha256
                    or manifest.get("dataset_version") != AUTHORIZED.version
                    or not isinstance(version_tag, str) or not version_tag.startswith("m05-v1-")
                    or not isinstance(split_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", split_hash)
                    or not isinstance(classes, list) or len(classes) != len(TIERS)
                    or not all(isinstance(label, str) and label in TIERS for label in classes)
                    or set(classes) != set(TIERS)):
                raise ClassifierError("Incompatible classifier manifest")
            if manifest.get("runtime_versions") != runtime_versions():
                raise ClassifierError("Classifier was trained with incompatible package or Python versions")
            artifact = (model_dir / MODEL_FILE).read_bytes()
            if hashlib.sha256(artifact).hexdigest() != manifest.get("artifact_sha256"):
                raise ClassifierError("Model artifact checksum mismatch")
            pipeline = joblib.load(io.BytesIO(artifact))
        except ClassifierError:
            raise
        except Exception as error:
            raise ClassifierError(f"Could not load trusted classifier from {model_dir}: {error}") from error
        if not isinstance(pipeline, Pipeline):
            raise ClassifierError("Unexpected model artifact type")
        return cls(pipeline, manifest)

    def predict_with_probabilities(self, prompt: str) -> tuple[ClassifierPrediction, dict[str, float]]:
        text = PromptRequest(prompt=prompt).prompt
        try:
            predicted = self.pipeline.predict([text])
            if len(predicted) != 1:
                raise ClassifierError("Classifier returned an unexpected number of predictions")
            tier = ComplexityTier(predicted[0])
            values = np.asarray(self.pipeline.predict_proba([text]), dtype=float)
            if (values.shape != (1, len(self.classes)) or not np.isfinite(values).all()
                    or ((values < 0) | (values > 1)).any() or not np.isclose(values.sum(), 1.0)):
                raise ClassifierError("Classifier returned invalid class probabilities")
            probabilities = {label: float(value) for label, value in zip(self.classes, values[0], strict=True)}
            if not np.isclose(probabilities[tier], values.max()):
                raise ClassifierError("Predicted tier disagrees with class probabilities")
            return ClassifierPrediction(tier=tier, confidence=probabilities[tier],
                                        classifier_version=self.classifier_version), probabilities
        except ClassifierError:
            raise
        except Exception as error:
            raise ClassifierError(f"Classifier prediction failed: {error}") from error

    def predict_complexity(self, prompt: str) -> ClassifierPrediction:
        return self.predict_with_probabilities(prompt)[0]


def predict_complexity(prompt: str, *, model_dir: Path = MODEL_DIR) -> ClassifierPrediction:
    request = PromptRequest(prompt=prompt)
    return ComplexityClassifier.load(model_dir).predict_complexity(request.prompt)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--model-dir", type=Path, default=MODEL_DIR)
    args = parser.parse_args(argv)
    try:
        request = PromptRequest(prompt=args.prompt)
        prediction, probabilities = ComplexityClassifier.load(args.model_dir).predict_with_probabilities(request.prompt)
    except (DatasetError, ClassifierError, ValidationError) as error:
        print(error, file=sys.stderr)
        return 1
    print(json.dumps({"prompt": request.prompt, **prediction.model_dump(mode="json"),
                      "probabilities": probabilities}, indent=2, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
