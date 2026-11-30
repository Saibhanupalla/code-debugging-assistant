from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
from pydantic import BaseModel, Field


class ConfidenceFeatures(BaseModel):
    localization_confidence: float = Field(ge=0.0, le=1.0)
    citation_coverage: float = Field(ge=0.0, le=1.0)
    hard_gate_ratio: float = Field(ge=0.0, le=1.0)
    patch_size_score: float = Field(ge=0.0, le=1.0)
    attempt_score: float = Field(ge=0.0, le=1.0)

    def vector(self) -> list[float]:
        return [
            self.localization_confidence,
            self.citation_coverage,
            self.hard_gate_ratio,
            self.patch_size_score,
            self.attempt_score,
        ]


class LogisticCalibrator:
    """Small dependency-light success calibrator fitted on benchmark outcomes."""

    def __init__(
        self,
        weights: list[float] | None = None,
        bias: float = 0.0,
    ):
        self.weights = weights or [0.8, 1.2, 2.0, 0.4, 0.3]
        self.bias = bias

    def predict(self, features: ConfidenceFeatures) -> float:
        logit = self.bias + sum(
            weight * value for weight, value in zip(self.weights, features.vector())
        )
        return 1.0 / (1.0 + math.exp(-max(min(logit, 30), -30)))

    def fit(
        self,
        features: list[ConfidenceFeatures],
        labels: list[int],
        *,
        learning_rate: float = 0.1,
        epochs: int = 500,
        l2: float = 0.01,
    ) -> None:
        if len(features) != len(labels) or not features:
            raise ValueError("features and labels must be non-empty and aligned")
        matrix = np.asarray([item.vector() for item in features], dtype=np.float64)
        targets = np.asarray(labels, dtype=np.float64)
        weights = np.asarray(self.weights, dtype=np.float64)
        bias = float(self.bias)
        for _ in range(epochs):
            logits = np.clip(matrix @ weights + bias, -30, 30)
            predictions = 1.0 / (1.0 + np.exp(-logits))
            errors = predictions - targets
            weight_gradient = (matrix.T @ errors) / len(targets) + l2 * weights
            bias_gradient = float(errors.mean())
            weights -= learning_rate * weight_gradient
            bias -= learning_rate * bias_gradient
        self.weights = weights.tolist()
        self.bias = bias

    def save(self, path: str | Path) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps({"weights": self.weights, "bias": self.bias}, indent=2),
            encoding="utf-8",
        )

    @classmethod
    def load(cls, path: str | Path) -> "LogisticCalibrator":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(weights=data["weights"], bias=data["bias"])
