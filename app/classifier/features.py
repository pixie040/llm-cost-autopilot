"""Prompt-only preprocessing for the M05 baselines and logistic models."""
import re
from collections.abc import Sequence

import numpy as np
from scipy.sparse import csr_matrix
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler

TOKEN_PATTERN = r"(?u)\b\w+\b|[=+*/<>%&|^~:-]"
TFIDF_SETTINGS = {
    "lowercase": True, "token_pattern": TOKEN_PATTERN, "ngram_range": (1, 2),
    "min_df": 1, "max_features": 6000, "sublinear_tf": True, "norm": "l2",
    "use_idf": True, "smooth_idf": True,
}
NUMERIC_NAMES = ("chars", "words", "mean_word_length", "sentence_segments", "lines", "question_marks", "code_marker")
WORDS = re.compile(r"\w+")
SENTENCES = re.compile(r"[.!?]+(?:\s|$)")
CODE = re.compile(r"\x60|\b(?:def|SELECT)\s|\b\w+\([^)]*\)")


def length_features(prompts: Sequence[str]) -> np.ndarray:
    return np.asarray([(len(prompt), len(WORDS.findall(prompt))) for prompt in prompts],
                      dtype=float).reshape((-1, 2))


def numeric_features(prompts: Sequence[str]) -> np.ndarray:
    values = []
    for prompt in prompts:
        words = WORDS.findall(prompt)
        segments = sum(bool(part.strip()) for part in SENTENCES.split(prompt))
        values.append((len(prompt), len(words), sum(map(len, words)) / len(words) if words else 0.0,
                       segments, len(prompt.splitlines()), prompt.count("?"), bool(CODE.search(prompt))))
    return np.asarray(values, dtype=float).reshape((-1, len(NUMERIC_NAMES)))


def sparse_numeric(scaled: np.ndarray) -> csr_matrix:
    return csr_matrix(scaled)


def make_features(with_numeric: bool) -> TfidfVectorizer | FeatureUnion:
    vectorizer = TfidfVectorizer(**TFIDF_SETTINGS)
    if not with_numeric:
        return vectorizer
    numeric = Pipeline([
        ("extract", FunctionTransformer(numeric_features)),
        ("scale", StandardScaler()),
        ("sparse", FunctionTransformer(sparse_numeric)),
    ])
    return FeatureUnion([("tfidf", vectorizer), ("numeric", numeric)])
