"""The shadow model: predictions written aside, and the live-versus-candidate comparison."""

import json
from datetime import datetime, timezone

import pandas as pd

from raptor.db import SupabaseError
from raptor.model import predict as predict_module
from raptor.model.predict import save_shadow
from raptor.model.shadow import compare, newest

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def test_newest_keeps_the_last_prediction_before_the_deadline():
    rows = [
        {"player_id": 1, "gameweek_id": 17, "expected_points": 3.0, "created_at": "2026-12-17T09:00:00+00:00"},
        {"player_id": 1, "gameweek_id": 17, "expected_points": 5.0, "created_at": "2026-12-19T09:00:00+00:00"},
    ]
    assert newest(rows, "live").to_dict("records") == [{"player_id": 1, "gameweek_id": 17, "live": 5.0}]


def test_compare_scores_both_models_on_the_same_players():
    actual, live, shadow = [], [], []
    for gw in (16, 17):
        for pid, pts in ((1, 10), (2, 2), (3, 6), (4, 0)):
            actual.append({"player_id": pid, "gameweek_id": gw, "points": pts, "minutes": 90 if pts else 0})
            stamp = f"2026-12-{gw:02d}T09:00:00+00:00"
            live.append({"player_id": pid, "gameweek_id": gw, "expected_points": 4.0, "created_at": stamp})
            shadow.append({"player_id": pid, "gameweek_id": gw, "expected_points": float(pts), "created_at": stamp})
    shadow = [r for r in shadow if r["player_id"] != 4]  # the candidate skipped one player
    table = compare(actual, live, shadow)
    everyone = table[table["Players"] == "All players"].set_index("Predictor")
    assert everyone.loc["Candidate", "MAE"] == 0.0
    assert everyone.loc["Live model", "MAE"] == (6 + 2 + 2) / 3
    assert everyone.loc["Candidate", "Top pick avg pts"] == 10.0


def test_no_candidate_means_no_shadow(fake_db, tmp_path):
    assert save_shadow(fake_db, {}, [], {}, NOW, NOW.isoformat(), folder=tmp_path) == ""
    assert fake_db.rows("predictions_shadow") == []


def test_candidate_predictions_go_to_the_shadow_table(fake_db, tmp_path, monkeypatch):
    (tmp_path / "xpts.joblib").write_bytes(b"x")
    (tmp_path / "xpts.json").write_text(json.dumps({"version": "gbm-candidate", "features": ["f"]}))
    monkeypatch.setattr(predict_module.joblib, "load", lambda path: "model")
    frame = pd.DataFrame([{"player_id": 1, "gameweek_id": 17, "expected_points": 4.567}])
    monkeypatch.setattr(predict_module, "predict", lambda *args: frame)

    note = save_shadow(fake_db, {}, [], {}, NOW, "2026-12-18T12:00:00+00:00", folder=tmp_path)
    assert note == "; shadow model gbm-candidate: 1 predictions"
    assert fake_db.rows("predictions_shadow") == [
        {"player_id": 1, "gameweek_id": 17, "expected_points": 4.57, "model_version": "gbm-candidate", "created_at": "2026-12-18T12:00:00+00:00"}
    ]
    assert fake_db.rows("predictions") == []  # the live table is untouched


def test_shadow_skips_politely_before_the_migration(fake_db, tmp_path, monkeypatch):
    (tmp_path / "xpts.joblib").write_bytes(b"x")
    (tmp_path / "xpts.json").write_text(json.dumps({"version": "c", "features": []}))
    monkeypatch.setattr(predict_module.joblib, "load", lambda path: "model")
    monkeypatch.setattr(predict_module, "predict", lambda *args: pd.DataFrame([{"player_id": 1, "gameweek_id": 17, "expected_points": 1.0}]))

    def upsert(*args, **kwargs):
        raise SupabaseError('upsert predictions_shadow failed: HTTP 404 {"code":"PGRST205"}')

    fake_db.upsert = upsert
    note = save_shadow(fake_db, {}, [], {}, NOW, NOW.isoformat(), folder=tmp_path)
    assert note == "; shadow skipped (run supabase/migrations/20261221000000_predictions_shadow.sql)"


def test_captains_compares_each_models_pick_with_the_managers_own():
    from raptor.model.shadow import captains

    stamp = "2026-12-16T09:00:00+00:00"
    picks, actual, live, shadow = [], [], [], []
    # One manager, GW17: XI of players 1-3 (4 on the bench); the manager captained player 3.
    for pid, pos, cap in ((1, 1, False), (2, 2, False), (3, 3, True), (4, 12, False)):
        picks.append({"team_id": 9, "gameweek_id": 17, "player_id": pid, "squad_position": pos, "is_captain": cap})
    for pid, pts, live_xp, shadow_xp in ((1, 2, 6.0, 3.0), (2, 12, 4.0, 7.0), (3, 5, 5.0, 5.0), (4, 20, 9.0, 9.0)):
        actual.append({"player_id": pid, "gameweek_id": 17, "points": pts, "minutes": 90})
        live.append({"player_id": pid, "gameweek_id": 17, "expected_points": live_xp, "created_at": stamp})
        shadow.append({"player_id": pid, "gameweek_id": 17, "expected_points": shadow_xp, "created_at": stamp})
    table = captains(picks, actual, live, shadow).set_index("Captain chosen by")
    # The bench player (20 points, top xP) can't be captain: only the XI counts.
    assert table.loc["Live model", "Avg points (before doubling)"] == 2.0
    assert table.loc["Candidate", "Avg points (before doubling)"] == 12.0
    assert table.loc["The manager", "Avg points (before doubling)"] == 5.0
    assert table.loc["Hindsight best", "Avg points (before doubling)"] == 12.0
    assert table.loc["Live model", "Teams x gameweeks"] == 1
