"""
High Draw Likelihood scorecard: the numbers behind the Ledger dashboard.

Pure functions over the predictions and settlements tables, so the page
only draws and the arithmetic is tested. The cohort is one row per
settled match whose last forecast saved before kick-off had
p_draw >= threshold -- the same definition used for the season hit-rate
analysis, so the page and that analysis agree.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src.tracking.supabase_ledger import latest_forecast_per_match

COHORT_COLUMNS = [
    "fixture_id", "match_date", "league", "home_id", "away_id",
    "p_draw", "market_p_draw", "entry_draw", "actual_result", "was_draw", "units",
]


def high_draw_cohort(
    predictions: pd.DataFrame, settlements: pd.DataFrame, threshold: float, since: pd.Timestamp | None = None,
) -> pd.DataFrame:
    """Settled High Draw Likelihood matches, oldest first.

    - Only forecasts saved before kick-off count; a re-run after the
      match started would otherwise grade a forecast made with hindsight.
    - A club plays once a day, so two fixture ids for the same league,
      day and home (or away) club are one match logged under two team
      codes (before the team-mapping fix, e.g. Getafe v "ATL" and
      Getafe v "ATM"); the later forecast is kept.
    - `units` is the 1-unit flat-stake return at the saved draw price;
      NaN where no price was saved.
    """
    if predictions.empty or settlements.empty:
        return pd.DataFrame(columns=COHORT_COLUMNS)

    df = predictions.copy()
    df["match_date"] = pd.to_datetime(df["match_date"], utc=True)
    df["created_at"] = pd.to_datetime(df["created_at"], utc=True)
    df = df[df["created_at"] <= df["match_date"]]
    if since is not None:
        df = df[df["match_date"] >= since]
    df = latest_forecast_per_match(df)
    if df.empty:
        return pd.DataFrame(columns=COHORT_COLUMNS)

    df = df[df["p_draw"] >= threshold].merge(
        settlements[["fixture_id", "actual_result"]], on="fixture_id", how="inner",
    )
    if df.empty:
        return pd.DataFrame(columns=COHORT_COLUMNS)

    df["match_day"] = df["match_date"].dt.date
    df = df.sort_values("created_at")
    df = df.drop_duplicates(subset=["league", "match_day", "home_id"], keep="last")
    df = df.drop_duplicates(subset=["league", "match_day", "away_id"], keep="last")

    for col in ("market_p_draw", "entry_draw"):
        if col not in df.columns:
            df[col] = np.nan
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["was_draw"] = df["actual_result"] == "D"
    df["units"] = np.where(
        df["entry_draw"].notna(), np.where(df["was_draw"], df["entry_draw"] - 1, -1.0), np.nan,
    )
    return df[COHORT_COLUMNS].sort_values("match_date").reset_index(drop=True)


def prob_at_least(k: int, probs) -> float:
    """P(at least k successes) for independent events with the given
    probabilities (Poisson-binomial), computed exactly."""
    dist = np.array([1.0])
    for p in probs:
        dist = np.append(dist * (1 - p), 0.0) + np.append(0.0, dist * p)
    return float(dist[k:].sum()) if k < len(dist) else 0.0


def scorecard(cohort: pd.DataFrame) -> dict:
    """Headline numbers. The bookmaker comparison uses only matches with
    a saved draw price, so actual and expected draws cover the same
    matches. `p_luck` is the chance of at least that many draws if the
    bookmakers' de-vigged probabilities were exactly right."""
    priced = cohort[cohort["entry_draw"].notna() & cohort["market_p_draw"].notna()]
    n, n_priced = len(cohort), len(priced)
    priced_draws = int(priced["was_draw"].sum())
    return {
        "n": n,
        "draws": int(cohort["was_draw"].sum()),
        "hit_rate": cohort["was_draw"].mean() if n else float("nan"),
        "avg_forecast": cohort["p_draw"].mean() if n else float("nan"),
        "n_priced": n_priced,
        "priced_draws": priced_draws,
        "expected_draws": float(priced["market_p_draw"].sum()),
        "units": float(priced["units"].sum()),
        "roi": float(priced["units"].sum()) / n_priced if n_priced else float("nan"),
        "p_luck": prob_at_least(priced_draws, priced["market_p_draw"]) if n_priced else float("nan"),
        # Benchmarks for the hit rate: the bookmakers' average draw
        # probability, and the hit rate at which a flat 1-unit stake
        # breaks even at the average saved price (h * mean odds = 1).
        "market_rate": float(priced["market_p_draw"].mean()) if n_priced else float("nan"),
        "break_even": float(1 / priced["entry_draw"].mean()) if n_priced else float("nan"),
    }


def by_league(cohort: pd.DataFrame) -> pd.DataFrame:
    """Per league, over priced matches: actual draws vs the bookmakers'
    expected draws, plus match count and units."""
    priced = cohort[cohort["entry_draw"].notna() & cohort["market_p_draw"].notna()]
    if priced.empty:
        return pd.DataFrame(columns=["league", "matches", "draws", "expected", "units"])
    return (
        priced.groupby("league")
        .agg(matches=("was_draw", "size"), draws=("was_draw", "sum"),
             expected=("market_p_draw", "sum"), units=("units", "sum"))
        .reset_index()
        .astype({"draws": int})
        .sort_values("matches", ascending=False)
        .reset_index(drop=True)
    )


def luck_status(p_luck: float) -> tuple[str, str]:
    """(icon, label) for the luck tile; never colour alone."""
    if np.isnan(p_luck):
        return "⚪", "Not enough priced matches yet"
    if p_luck < 0.05:
        return "🟢", "Unlikely to be luck (below 5%)"
    if p_luck < 0.20:
        return "🟡", "Promising, not yet proven"
    return "🔴", "Could easily be luck (above 20%)"
