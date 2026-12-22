"""Ledger dashboard -- is the High Draw Likelihood flag beating the bookmakers? Admin only.

Results are settled automatically on every pipeline run (app.py ->
src.pipeline.settle_finished_fixtures), so this page only reads.
"""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from src.ingestion.historical import current_season_start
from src.tracking.draw_dashboard import by_league, high_draw_cohort, luck_status, scorecard
from src.tracking.supabase_ledger import (
    fetch_predictions_since,
    is_ledger_online,
    latest_settlement_by_fixture,
    ledger_export,
    write_settlement,
)
from src.webapp.auth import require_admin

st.set_page_config(page_title="DVPE — Ledger", page_icon="📒", layout="wide")
require_admin()

# Must match app.py's HIGH_TIE_P_DRAW -- the threshold behind the
# "HIGH DRAW LIKELIHOOD" badge on the Matchday page.
HIGH_TIE_P_DRAW = 0.275

# Reference palette (dataviz skill, references/palette.md): slot 1 blue for
# the model's own results, slot 2 orange for the bookmakers' benchmark.
BLUE, ORANGE = "#257de0", "#f47230"
LEAGUE_NAMES = {"E0": "Premier League", "SP1": "La Liga", "I1": "Serie A", "D1": "Bundesliga", "F1": "Ligue 1"}

st.title("High Draw Likelihood scorecard")
st.caption(
    f"This season's matches the model flagged (forecast draw ≥ {HIGH_TIE_P_DRAW:.1%}), graded against real results "
    "and the bookmakers' odds. Results update automatically each time the pipeline runs."
)

ledger_online = is_ledger_online()
if not ledger_online:
    st.error("🔴 Ledger offline — Supabase is unreachable.")

season_start = current_season_start()
predictions = fetch_predictions_since(season_start)
if predictions.empty:
    st.info("No predictions logged this season yet. Run the pipeline on the **Matchday** page.")
    st.stop()
settlements = latest_settlement_by_fixture(limit=5000)

cohort = high_draw_cohort(predictions, settlements, HIGH_TIE_P_DRAW, since=season_start)
if cohort.empty:
    st.info("No settled High Draw Likelihood matches this season yet.")
    st.stop()
card = scorecard(cohort)

# --------------------------------------------------------------------------
# Tiles
# --------------------------------------------------------------------------
t1, t2, t3, t4 = st.columns(4)
t1.metric("Hit rate", f"{card['hit_rate']:.0%}", help=f"{card['draws']} draws in {card['n']} flagged matches. "
          f"The model's average draw forecast was {card['avg_forecast']:.0%}.")
t1.caption(f"{card['draws']} of {card['n']} matches")
t2.metric("Draws vs bookmakers", f"{card['priced_draws']} vs {card['expected_draws']:.0f}",
          help="Actual draws against the number the bookmakers' odds implied, over the "
               f"{card['n_priced']} matches with a saved draw price.")
t2.caption(f"over {card['n_priced']} priced matches")
t3.metric("Profit", f"{card['units']:+.1f} units",
          help="Return from staking 1 unit on the draw in every priced flagged match.")
t3.caption(f"{card['roi']:+.0%} return per stake")
icon, label = luck_status(card["p_luck"])
t4.metric("Chance it's luck", f"{card['p_luck']:.0%}",
          help="Chance of at least this many draws if the bookmakers' odds were exactly right.")
t4.caption(f"{icon} {label}")

# --------------------------------------------------------------------------
# Charts
# --------------------------------------------------------------------------
c_left, c_right = st.columns([3, 2])

with c_left:
    st.subheader("Profit across the season")
    # One point per matchday: several matches share a kick-off date, and a
    # per-match line just zig-zags vertically within the day.
    priced = cohort[cohort["units"].notna()].copy()
    priced["Date"] = priced["match_date"].dt.tz_localize(None).dt.normalize()
    daily = priced.groupby("Date").agg(
        matches=("units", "size"), draws=("was_draw", "sum"), units=("units", "sum"),
    ).reset_index()
    daily["cumulative"] = daily["units"].cumsum()
    base = alt.Chart(daily).encode(
        x=alt.X("Date:T", title=None, axis=alt.Axis(format="%d %b", grid=False)),
        y=alt.Y("cumulative:Q", title="Units (cumulative)"),
    )
    line = base.mark_line(color=BLUE, strokeWidth=2)
    points = base.mark_circle(color=BLUE, size=64)
    hover = base.mark_circle(size=400, opacity=0).encode(tooltip=[
        alt.Tooltip("Date:T", format="%d %b %Y"), alt.Tooltip("matches:Q", title="Flagged matches"),
        alt.Tooltip("draws:Q", title="Draws"), alt.Tooltip("units:Q", title="That day", format="+.2f"),
        alt.Tooltip("cumulative:Q", title="Season so far", format="+.2f"),
    ])
    zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color="#999999", strokeWidth=1).encode(y="y:Q")
    st.altair_chart((zero + line + points + hover).properties(height=320), use_container_width=True)

with c_right:
    st.subheader("Draws by league")
    lg = by_league(cohort)
    lg["League"] = lg["league"].map(LEAGUE_NAMES).fillna(lg["league"])
    long = pd.concat([
        lg.assign(Series="Actual draws", value=lg["draws"]),
        lg.assign(Series="Bookmakers expected", value=lg["expected"]),
    ])
    color = alt.Color("Series:N", scale=alt.Scale(domain=["Actual draws", "Bookmakers expected"], range=[BLUE, ORANGE]),
                      legend=alt.Legend(orient="top", title=None))
    y = alt.Y("League:N", sort=lg["League"].tolist(), title=None)
    tip = ["League:N", alt.Tooltip("matches:Q", title="Priced matches"), alt.Tooltip("draws:Q", title="Actual draws"),
           alt.Tooltip("expected:Q", title="Bookmakers expected", format=".1f"),
           alt.Tooltip("units:Q", title="Units", format="+.1f")]
    bars = alt.Chart(long).transform_filter(alt.datum.Series == "Actual draws").mark_bar(
        cornerRadiusEnd=4, height=18).encode(x=alt.X("value:Q", title="Draws"), y=y, color=color, tooltip=tip)
    ticks = alt.Chart(long).transform_filter(alt.datum.Series == "Bookmakers expected").mark_tick(
        thickness=3, size=26).encode(x="value:Q", y=y, color=color, tooltip=tip)
    st.altair_chart((bars + ticks).properties(height=320), use_container_width=True)

# --------------------------------------------------------------------------
# Recent matches
# --------------------------------------------------------------------------
st.subheader("Latest flagged matches")
recent = cohort.sort_values("match_date", ascending=False).head(10)
st.dataframe(
    pd.DataFrame({
        "Date": recent["match_date"].dt.strftime("%d %b"),
        "League": recent["league"].map(LEAGUE_NAMES).fillna(recent["league"]),
        "Match": recent["home_id"] + " v " + recent["away_id"],
        "Model draw %": recent["p_draw"],
        "Bookmakers draw %": recent["market_p_draw"],
        "Draw price": recent["entry_draw"],
        "Result": recent["was_draw"].map({True: "✅ Draw", False: "❌ No draw"}),
        "Units": recent["units"],
    }).style.format({"Model draw %": "{:.0%}", "Bookmakers draw %": "{:.0%}", "Draw price": "{:.2f}",
                     "Units": "{:+.2f}"}, na_rep="–"),
    use_container_width=True, hide_index=True,
)

# --------------------------------------------------------------------------
# Audit: full record, downloads, manual correction
# --------------------------------------------------------------------------
with st.expander("Full record, downloads and manual correction"):
    st.download_button(
        "Flagged matches (CSV)", cohort.to_csv(index=False).encode("utf-8"),
        file_name="dvpe_high_draw_likelihood.csv", mime="text/csv",
    )
    st.download_button(
        "All forecasts, one row per match (CSV)",
        ledger_export(predictions, settlements).to_csv(index=False).encode("utf-8"),
        file_name="dvpe_ledger_by_match.csv", mime="text/csv",
    )
    st.download_button(
        "Every logged forecast (CSV)", predictions.to_csv(index=False).encode("utf-8"),
        file_name="dvpe_ledger_all.csv", mime="text/csv",
    )

    st.markdown("**Record a result by hand** — only for a match the automatic check can't find.")
    settled_ids = set(settlements["fixture_id"]) if not settlements.empty else set()
    match_dates = pd.to_datetime(predictions["match_date"], utc=True)
    open_ids = sorted(predictions.loc[
        ~predictions["fixture_id"].isin(settled_ids) & (match_dates < pd.Timestamp.now(tz="UTC")), "fixture_id",
    ].dropna().unique().tolist())
    if not open_ids:
        st.caption("Every past match already has a result.")
    else:
        fixture_id = st.selectbox("Match", open_ids)
        g1, g2 = st.columns(2)
        home_goals = g1.number_input("Home goals", min_value=0, max_value=15, value=1, step=1)
        away_goals = g2.number_input("Away goals", min_value=0, max_value=15, value=1, step=1)
        if st.button("Save result", disabled=not ledger_online):
            actual = "D" if home_goals == away_goals else ("H" if home_goals > away_goals else "A")
            try:
                settled_by = st.user.email if st.user.is_logged_in else None
            except Exception:  # noqa: BLE001
                settled_by = None
            if write_settlement(fixture_id=fixture_id, home_goals=int(home_goals), away_goals=int(away_goals),
                                actual_result=actual, settled_by=settled_by):
                st.rerun()
            else:
                st.error("Save failed — Supabase may be unreachable.")
