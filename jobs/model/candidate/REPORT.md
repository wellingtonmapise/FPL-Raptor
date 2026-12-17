# Candidate: the two-part model

Model `minutes-2026-12-17` (`jobs/raptor/model/minutes.py`): a classifier for the chance a player plays in a
fixture at all, times a regressor for his points when he does (trained only on fixtures he played).
Same features, history and settings as the live single model. While it sits in
`jobs/model/candidate/`, every prediction run also writes its predictions to `predictions_shadow`
for the live comparison (`python -m raptor.model.shadow`); nothing in the app uses it.

Measured exactly like the live model's report (`jobs/model/REPORT.md`): each backtest trains only on
matches before the test weeks.

## A. 2025-26 GW20-38 (15,572 player-fixtures)

| Players | Predictor | MAE | RMSE | Rank corr. | Top-20 avg pts | Top pick avg pts |
| --- | --- | --- | --- | --- | --- | --- |
| All players | Two-part model | 0.948 | 1.866 | 0.718 | 4.621 | 6.526 |
| All players | Single model (live) | 0.952 | 1.872 | 0.714 | 4.534 | 7.421 |
| All players | Form (last 6) | 1.013 | 2.036 | 0.714 | 4.092 | 5.474 |
| Regulars (45+ min/game lately) | Two-part model | 2.230 | 2.956 | 0.383 | 4.616 | 6.526 |
| Regulars (45+ min/game lately) | Single model (live) | 2.223 | 2.968 | 0.364 | 4.555 | 7.421 |
| Regulars (45+ min/game lately) | Form (last 6) | 2.518 | 3.247 | 0.209 | 4.063 | 5.474 |

How well it tells who will play: AUC 0.946, Brier score 0.087 (on the same fixtures).

## B. 2024-25 GW20-38, every week

| Players | Predictor | MAE | RMSE | Rank corr. | Top-20 avg pts | Top pick avg pts |
| --- | --- | --- | --- | --- | --- | --- |
| All players | Two-part model | 0.957 | 1.898 | 0.706 | 5.003 | 7.421 |
| All players | Single model (live) | 0.967 | 1.911 | 0.703 | 4.832 | 6.000 |
| Regulars (45+ min/game lately) | Two-part model | 2.125 | 2.987 | 0.367 | 5.034 | 7.421 |
| Regulars (45+ min/game lately) | Single model (live) | 2.126 | 3.014 | 0.358 | 4.845 | 6.000 |

## B, on the 16 weeks with FPL's xP

| Players | Predictor | MAE | RMSE | Rank corr. | Top-20 avg pts | Top pick avg pts |
| --- | --- | --- | --- | --- | --- | --- |
| All players | Two-part model | 0.954 | 1.900 | 0.707 | 4.984 | 7.625 |
| All players | Single model (live) | 0.966 | 1.915 | 0.705 | 4.831 | 5.500 |
| All players | FPL's xP | 1.090 | 2.130 | 0.639 | 4.241 | 6.375 |
| Regulars (45+ min/game lately) | Two-part model | 2.116 | 2.981 | 0.376 | 4.988 | 7.625 |
| Regulars (45+ min/game lately) | Single model (live) | 2.122 | 3.013 | 0.366 | 4.816 | 5.500 |
| Regulars (45+ min/game lately) | FPL's xP | 2.387 | 3.350 | 0.319 | 4.219 | 6.375 |

## Season replays: more accurate, but the bot scores less

Better predictions on average didn't make the bot better. With the same settings
(`jobs/backtest/REPORT.md`, "Candidates"):

| Season | Live model | Two-part for everything | Hybrid: two-part picks only the captain |
| --- | ---: | ---: | ---: |
| 2024/25 | 2,204 | 2,184 (−20) | 2,228 (+24) |
| 2025/26 | 2,107 | 1,989 (−118) | 2,122 (+15) |

- **Two-part for everything:** captains improve (566 → 657 and 470 → 501), but the players it buys
  fall further short of their predictions (by 3.1% vs 0.7%, and 11.8% vs 6.2%), which costs more.
- **Hybrid:** identical squads and transfers, so the gain is captaincy alone. But it chose a different
  captain in 15 and 14 weeks and was better in only 6 of them each season (worse in 7 and 6); the lead
  rests on a few big hauls. Promising, not proven.

So it stays a candidate: it runs in shadow, and `python -m raptor.model.shadow` compares its captain
picks with the live model's and the managers' own on real teams, week by week. Switch the captain
advice only if it keeps winning there.

Regenerate with `uv run python -m raptor.model.train --minutes`.
