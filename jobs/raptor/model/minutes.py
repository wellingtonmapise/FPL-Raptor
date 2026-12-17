"""A two-part expected-points model: will he play, and how many points if he does.

The single model (train.make_model) predicts points straight from the
features, so one number has to carry both "is he a regular starter?" and "how
good is he when he plays?". Recent minutes is by far its strongest input
(model REPORT.md), which says the first question drives most of the error.

This splits them:

  play    a classifier for the chance he plays at all in a fixture
          (minutes > 0), trained on every player-fixture
  points  a regressor for his points in fixtures where he played

  expected points = P(plays) x points if he plays

A player who doesn't play scores 0, so the product is still an expected
points figure. It has the same predict() as the single model, so the live job
(predict.py) and the season replay use it unchanged; only training needs the
minutes as well (fit(X, points, minutes)).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

from raptor.model.features import CATEGORICAL, FEATURES
from raptor.model.train import make_model


def make_play_model(max_iter: int = 600, features: list[str] = FEATURES) -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        learning_rate=0.05,
        max_iter=max_iter,
        max_leaf_nodes=31,
        min_samples_leaf=40,
        l2_regularization=1.0,
        categorical_features=[features.index(c) for c in CATEGORICAL if c in features],
        early_stopping=True,
        validation_fraction=0.1,
        n_iter_no_change=30,
        random_state=0,
    )


class MinutesModel:
    """P(plays) x points if he plays, with the single model's predict() interface."""

    kind = "minutes"

    def __init__(self, features: list[str] = FEATURES, iterations: tuple[int, int] | None = None) -> None:
        """iterations=(play, points) trains each part for exactly that many rounds with no early
        stopping (the final fit on all data, as train.py does for the single model)."""
        self.features = list(features)
        self.iterations = iterations

    def _part(self, factory, which: int):
        if self.iterations is None:
            return factory(600, self.features)
        return factory(max(self.iterations[which], 50), self.features).set_params(early_stopping=False)

    def fit(self, X: pd.DataFrame, points: pd.Series, minutes: pd.Series) -> "MinutesModel":
        played = np.asarray(minutes, dtype=float) > 0
        self.play = self._part(make_play_model, 0)
        self.play.fit(X, played.astype(int))
        self.points = self._part(make_model, 1)
        self.points.fit(X[played], np.asarray(points, dtype=float)[played])
        return self

    @property
    def n_iter_(self) -> int:
        return max(self.play.n_iter_, self.points.n_iter_)

    def play_probability(self, X: pd.DataFrame) -> np.ndarray:
        return self.play.predict_proba(X)[:, 1]

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return self.play_probability(X) * np.clip(self.points.predict(X), 0, None)
