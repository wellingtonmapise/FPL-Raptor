"""Live model against candidate model, on gameweeks that have finished.

    uv run --env-file .env python -m raptor.model.shadow

While a candidate model sits in jobs/model/candidate/, every prediction run
also writes its predictions to predictions_shadow. Once some gameweeks have
been played, this scores both against the real points in player_gameweeks,
with the same measures as the model report (error, rank correlation, the
top 20 and the top pick each week). Read-only.

Each gameweek is scored on the last prediction made before its deadline
(predictions stop updating for a gameweek once it's no longer ahead), and
only on players both models predicted, so the comparison is like for like.

It also compares captains on real teams: for every tracked manager's starting
XI in those gameweeks, the player each model rates highest, against the
captain the manager actually chose, scored with that player's real points.
"""

from __future__ import annotations

import sys

import numpy as np
import pandas as pd

from raptor.config import load_settings
from raptor.db import Database
from raptor.model.predict import SHADOW_TABLE
from raptor.model.train import evaluate, to_markdown


def _in(values) -> str:
    return "in.(" + ",".join(str(v) for v in values) + ")"


def newest(rows: list[dict], column: str) -> pd.DataFrame:
    """The newest prediction per player and gameweek, whatever the model version."""
    frame = pd.DataFrame(rows, columns=["player_id", "gameweek_id", "expected_points", "created_at"])
    frame = frame.sort_values("created_at").drop_duplicates(["player_id", "gameweek_id"], keep="last")
    return frame.rename(columns={"expected_points": column})[["player_id", "gameweek_id", column]]


def compare(actual: list[dict], live: list[dict], shadow: list[dict]) -> pd.DataFrame:
    """evaluate() for the live and the shadow model on the same player-gameweeks."""
    points = pd.DataFrame(actual, columns=["player_id", "gameweek_id", "points", "minutes"])
    points = points.sort_values(["player_id", "gameweek_id"])
    # Average minutes over the six gameweeks before, for evaluate()'s "regulars".
    points["minutes_l6"] = (
        points.groupby("player_id")["minutes"].transform(lambda m: m.shift(1).rolling(6, min_periods=1).mean()).fillna(0)
    )
    frame = points.merge(newest(live, "live"), on=["player_id", "gameweek_id"]).merge(
        newest(shadow, "shadow"), on=["player_id", "gameweek_id"]
    )
    frame = frame.rename(columns={"gameweek_id": "gameweek"})
    frame[["live", "shadow", "points"]] = frame[["live", "shadow", "points"]].astype(float)
    return evaluate(frame, {"Live model": "live", "Candidate": "shadow"})


def captains(picks: list[dict], actual: list[dict], live: list[dict], shadow: list[dict]) -> pd.DataFrame:
    """Average real points of the captain each model would pick from each manager's XI, and the managers' own."""
    xi = pd.DataFrame(picks, columns=["team_id", "gameweek_id", "player_id", "squad_position", "is_captain"])
    xi = xi[xi["squad_position"] <= 11]
    points = pd.DataFrame(actual, columns=["player_id", "gameweek_id", "points", "minutes"])[["player_id", "gameweek_id", "points"]]
    frame = (
        xi.merge(points, on=["player_id", "gameweek_id"], how="left")
        .merge(newest(live, "live"), on=["player_id", "gameweek_id"], how="left")
        .merge(newest(shadow, "shadow"), on=["player_id", "gameweek_id"], how="left")
        .fillna({"points": 0})
    )
    rows = []
    for (team, gw), team_xi in frame.groupby(["team_id", "gameweek_id"]):
        if team_xi["live"].isna().all() or team_xi["shadow"].isna().all():
            continue
        own = team_xi[team_xi["is_captain"].astype(bool)]
        rows.append(
            {
                "live": float(team_xi.loc[team_xi["live"].idxmax(), "points"]),
                "shadow": float(team_xi.loc[team_xi["shadow"].idxmax(), "points"]),
                "manager": float(own["points"].iloc[0]) if len(own) else np.nan,
                "best": float(team_xi["points"].max()),
            }
        )
    table = pd.DataFrame(rows, columns=["live", "shadow", "manager", "best"])
    return pd.DataFrame(
        [
            {"Captain chosen by": label, "Teams x gameweeks": int(table[col].notna().sum()), "Avg points (before doubling)": float(table[col].mean())}
            for label, col in (("Live model", "live"), ("Candidate", "shadow"), ("The manager", "manager"), ("Hindsight best", "best"))
        ]
    )


def main() -> int:
    settings = load_settings()
    db = Database(settings.supabase_url, settings.supabase_secret_key)
    shadow = db.select(SHADOW_TABLE, "player_id,gameweek_id,expected_points,created_at")
    if not shadow:
        print("No shadow predictions yet: put a candidate model in jobs/model/candidate/ and let the fetch run.")
        return 0
    final = [
        g["id"]
        for g in db.select("gameweeks", "id,finished,data_checked")
        if g.get("finished") and g.get("data_checked") and g["id"] in {r["gameweek_id"] for r in shadow}
    ]
    if not final:
        print("No gameweek with shadow predictions has final points yet.")
        return 0
    actual = db.select("player_gameweeks", "player_id,gameweek_id,points,minutes", {"gameweek_id": _in(final)})
    live = db.select("predictions", "player_id,gameweek_id,expected_points,created_at", {"gameweek_id": _in(final)})
    print(f"Gameweeks {', '.join(f'GW{g}' for g in sorted(final))}\n")
    shadow_final = [r for r in shadow if r["gameweek_id"] in final]
    print(to_markdown(compare(actual, live, shadow_final)))
    picks = db.select("picks", "team_id,gameweek_id,player_id,squad_position,is_captain", {"gameweek_id": _in(final)})
    print("\nCaptains on real teams\n")
    print(to_markdown(captains(picks, actual, live, shadow_final)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
