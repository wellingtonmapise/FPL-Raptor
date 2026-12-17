"""The two-part model: chance of playing x points if he plays."""

import numpy as np
import pandas as pd

from raptor.model.minutes import MinutesModel


def frame(n=600, seed=0):
    rng = np.random.default_rng(seed)
    regular = rng.integers(0, 2, n)  # 1: always plays, 0: never does
    quality = rng.uniform(0, 1, n)
    X = pd.DataFrame({"position": rng.integers(1, 5, n), "minutes_l3": regular * 90.0, "quality": quality})
    minutes = regular * 90
    points = np.where(regular == 1, 2 + 6 * quality, 0)
    return X, pd.Series(points), pd.Series(minutes)


def test_predicts_near_zero_for_players_who_never_play_and_ranks_the_rest():
    X, points, minutes = frame()
    model = MinutesModel(features=list(X.columns)).fit(X, points, minutes)
    xp = model.predict(X)
    assert xp.shape == (len(X),) and (xp >= 0).all()
    assert xp[minutes.to_numpy() == 0].max() < 0.5
    plays = minutes.to_numpy() > 0
    assert np.corrcoef(xp[plays], X["quality"].to_numpy()[plays])[0, 1] > 0.9
    assert model.play_probability(X)[plays].min() > 0.9


def test_fixed_iterations_train_without_early_stopping():
    X, points, minutes = frame()
    model = MinutesModel(features=list(X.columns), iterations=(60, 70)).fit(X, points, minutes)
    assert (model.play.n_iter_, model.points.n_iter_) == (60, 70)
    assert model.n_iter_ == 70


def test_survives_a_round_trip_through_joblib(tmp_path):
    import joblib

    X, points, minutes = frame()
    model = MinutesModel(features=list(X.columns)).fit(X, points, minutes)
    joblib.dump(model, tmp_path / "m.joblib")
    again = joblib.load(tmp_path / "m.joblib")
    assert np.allclose(again.predict(X), model.predict(X))
