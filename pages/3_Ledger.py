"""Ledger dashboard -- is the High Draw Likelihood flag beating the bookmakers? Admin only.

Results are settled automatically on every pipeline run (app.py ->
src.pipeline.settle_finished_fixtures), so this page only reads.
"""
from __future__ import annotations

import inspect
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
from src.webapp.ledger_view import BLUE, GREEN, LEAGUE_NAMES, ORANGE, RED, header_html, league_edge_labels, signed

st.set_page_config(page_title="DVPE — Ledger", page_icon="📒", layout="wide")
require_admin()

# Must match app.py's HIGH_TIE_P_DRAW -- the threshold behind the
# "HIGH DRAW LIKELIHOOD" badge on the Matchday page. Deliberately not a
# control: choosing the cut-off after seeing results would invalidate
# the "chance it's luck" figure.
HIGH_TIE_P_DRAW = 0.275
SERIES = ["Actual draws", "Bookmakers expected"]
# ProgressColumn gained `color` in recent Streamlit; older versions reject it.
PROGRESS_COLOUR = (
    {"color": BLUE} if "color" in inspect.signature(st.column_config.ProgressColumn).parameters else {}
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
cohort["League"] = cohort["league"].map(LEAGUE_NAMES).fillna(cohort["league"])
cohort["Date"] = cohort["match_date"].dt.tz_localize(None).dt.normalize()


def daily_profit(df: pd.DataFrame) -> pd.DataFrame:
    """One row per matchday with cumulative units (priced matches only)."""
    priced = df[df["units"].notna()]
    daily = priced.groupby("Date").agg(
        matches=("units", "size"), draws=("was_draw", "sum"), units=("units", "sum"),
    ).reset_index()
    daily["cumulative"] = daily["units"].cumsum()
    return daily


# --------------------------------------------------------------------------
# Header and tiles -- always the full season, never filtered.
# --------------------------------------------------------------------------
card = scorecard(cohort)
last_run = pd.to_datetime(predictions["created_at"], utc=True).max()
y0 = season_start.year
st.html(header_html(
    card, daily_profit(cohort)["cumulative"].tolist(), f"Season {y0 % 100:02d}/{(y0 + 1) % 100:02d}",
    f"{last_run:%d %b, %H:%M} UTC", HIGH_TIE_P_DRAW, luck_status(card["p_luck"]),
))

# --------------------------------------------------------------------------
# Filters -- chart and table only.
# --------------------------------------------------------------------------
f1, f2, f3 = st.columns([1, 1, 2])
league_pick = f1.selectbox("League", ["All leagues", *sorted(cohort["League"].unique())])
first, last = cohort["Date"].min().date(), cohort["Date"].max().date()
date_pick = f2.date_input("Date range", value=(first, last), min_value=first, max_value=last, format="DD/MM/YYYY")
f3.caption("")
f3.caption("Filters change the charts and table below. The tiles above always show the full season, "
           "because the luck figure is only valid for the whole flagged set.")

view = cohort
if league_pick != "All leagues":
    view = view[view["League"] == league_pick]
if isinstance(date_pick, (tuple, list)) and len(date_pick) == 2:
    view = view[(view["Date"].dt.date >= date_pick[0]) & (view["Date"].dt.date <= date_pick[1])]

if view.empty:
    st.info("No flagged matches for this filter.")
    st.stop()

# --------------------------------------------------------------------------
# Charts
# --------------------------------------------------------------------------
c_left, c_right = st.columns([3, 2], gap="medium")

with c_left, st.container(border=True):
    st.markdown("**Profit across the season**")
    st.caption("Cumulative units from flagged matches, by matchday · hover a point for detail")
    daily = daily_profit(view)
    if daily.empty:
        st.caption("No priced matches in this selection.")
    else:
        base = alt.Chart(daily).encode(
            x=alt.X("Date:T", title=None, axis=alt.Axis(format="%d %b", grid=False)),
            y=alt.Y("cumulative:Q", title="Units"),
        )
        area = base.mark_area(
            line=False, opacity=1,
            color=alt.Gradient(gradient="linear", x1=1, x2=1, y1=1, y2=0,
                               stops=[alt.GradientStop(color="rgba(37,99,235,0)", offset=0),
                                      alt.GradientStop(color="rgba(37,99,235,0.22)", offset=1)]),
        )
        line = base.mark_line(color=BLUE, strokeWidth=3)
        dots = base.mark_circle(color=BLUE, size=40)
        hover = base.mark_circle(size=400, opacity=0).encode(tooltip=[
            alt.Tooltip("Date:T", format="%d %b %Y"), alt.Tooltip("matches:Q", title="Flagged matches"),
            alt.Tooltip("draws:Q", title="Draws"), alt.Tooltip("units:Q", title="That day", format="+.2f"),
            alt.Tooltip("cumulative:Q", title="Season so far", format="+.2f"),
        ])
        peak_i, last_i = daily["cumulative"].idxmax(), daily.index[-1]
        marks = daily.loc[sorted({peak_i, last_i})].copy()
        marks["text"] = marks.apply(lambda r: f"{r['Date']:%d %b}  {r['cumulative']:+.1f} units", axis=1)
        notes = alt.Chart(marks).encode(x="Date:T", y="cumulative:Q")
        callouts = notes.mark_circle(color=BLUE, size=110, stroke="white", strokeWidth=2) + notes.mark_text(
            dy=-14, align="right", dx=-12, fontSize=11, fontWeight="bold", color=BLUE).encode(text="text:N")
        zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color="#999999", strokeDash=[3, 3]).encode(y="y:Q")
        st.altair_chart((area + zero + line + dots + hover + callouts).properties(height=300),
                        use_container_width=True)

with c_right, st.container(border=True):
    st.markdown("**Draws by league**")
    st.caption("Actual draws vs the bookmakers' expected draws, priced matches")
    lg = by_league(view)
    if lg.empty:
        st.caption("No priced matches in this selection.")
    else:
        lg = league_edge_labels(lg)
        long = pd.concat([
            lg.assign(Series=SERIES[0], value=lg["draws"], text=lg["draws"].astype(str)),
            lg.assign(Series=SERIES[1], value=lg["expected"], text=lg["label"]),
        ])
        enc = dict(
            y=alt.Y("League:N", sort=lg["League"].tolist(), title=None),
            yOffset=alt.YOffset("Series:N", sort=SERIES),
            x=alt.X("value:Q", title="Draws"),
        )
        tip = ["League:N", alt.Tooltip("matches:Q", title="Priced matches"),
               alt.Tooltip("draws:Q", title="Actual draws"),
               alt.Tooltip("expected:Q", title="Bookmakers expected", format=".1f"),
               alt.Tooltip("edge:Q", title="Edge (draws)", format="+.1f"),
               alt.Tooltip("units:Q", title="Units", format="+.1f")]
        bars = alt.Chart(long).mark_bar(cornerRadiusEnd=3, height=9).encode(
            **enc, tooltip=tip,
            color=alt.Color("Series:N", scale=alt.Scale(domain=SERIES, range=[BLUE, ORANGE]),
                            legend=alt.Legend(orient="top", title=None)),
        )
        labels = alt.Chart(long).mark_text(align="left", dx=4, fontSize=10, color="#8b95a3").encode(**enc, text="text:N")
        st.altair_chart((bars + labels).properties(height=300), use_container_width=True)

# --------------------------------------------------------------------------
# Matches table
# --------------------------------------------------------------------------
with st.container(border=True):
    h1, h2, h3, h4 = st.columns([2, 2, 2, 1], vertical_alignment="bottom")
    count_slot = h1.empty()
    query = h2.text_input("Search", placeholder="Team code, e.g. TOT", label_visibility="collapsed")
    outcome = h3.segmented_control("Result", ["All", "Draws", "No draw"], default="All",
                                   label_visibility="collapsed")
    rows = view.sort_values("match_date", ascending=False)
    if query:
        q = query.strip().upper()
        rows = rows[rows["home_id"].str.upper().str.contains(q, regex=False)
                    | rows["away_id"].str.upper().str.contains(q, regex=False)]
    if outcome == "Draws":
        rows = rows[rows["was_draw"]]
    elif outcome == "No draw":
        rows = rows[~rows["was_draw"]]
    count_slot.markdown(f"**Flagged matches** · {len(rows)} of {len(view)} shown")
    h4.download_button("Export CSV", rows.drop(columns=["Date"]).to_csv(index=False).encode("utf-8"),
                       file_name="dvpe_high_draw_likelihood.csv", mime="text/csv")

    table = pd.DataFrame({
        "Date": rows["match_date"].dt.strftime("%d %b"),
        "League": rows["League"],
        "Match": rows["home_id"] + " v " + rows["away_id"],
        "Model draw %": rows["p_draw"] * 100,
        "Bookmakers draw %": rows["market_p_draw"] * 100,
        "Draw price": rows["entry_draw"],
        "Result": rows["was_draw"].map({True: "✓ Draw", False: "× No draw"}),
        "Units": rows["units"],
    })

    def _colour(col):
        if col.name == "Result":
            return [f"color: {GREEN if v.startswith('✓') else RED}; font-weight: 600" for v in col]
        return [f"color: {GREEN if v >= 0 else RED}; font-weight: 600" if pd.notna(v) else "" for v in col]

    st.dataframe(
        table.style.apply(_colour, subset=["Result", "Units"]).format(
            {"Units": lambda v: "–" if pd.isna(v) else signed(v, 2), "Draw price": "{:.2f}",
             "Bookmakers draw %": "{:.0f}%"}, na_rep="–"),
        column_config={"Model draw %": st.column_config.ProgressColumn(
            "Model draw %", min_value=0, max_value=50, format="%.0f%%", **PROGRESS_COLOUR)},
        hide_index=True, use_container_width=True, height=min(38 + 35 * len(table), 460),
    )
    st.caption("● Results sync automatically after each pipeline run · full record, downloads and "
               "manual correction below")

# --------------------------------------------------------------------------
# Audit: full record, downloads, manual correction
# --------------------------------------------------------------------------
with st.expander("Full record, downloads and manual correction"):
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
