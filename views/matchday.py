"""
DVPE Matchday page (Streamlit) — public home page, served by app.py's
page menu (st.navigation).

Phase 0 (revised): this page is public. A public visitor gets a
read-only view of the most recently published predictions, fetched
from Supabase — this page never fits a model, calls a data feed, or
writes anything for anyone who isn't a signed-in admin
(src.webapp.auth.is_admin). Admin controls (data source selection, Run
pipeline) render only inside the `if admin:` sidebar block below.
"""
from __future__ import annotations

import math
import os

import pandas as pd
import streamlit as st

from src.analytics.edge import calculate_ev
from src.ingestion.historical import current_season_start, load_settings
from src.ingestion.normalizer import build_display_names, load_team_mappings
from src.ingestion.odds_feed import (
    FIXTURE_SOURCE_FREE_SCHEDULE,
    FIXTURE_SOURCE_LIVE_ODDS,
    FIXTURE_SOURCE_SAMPLE_CARD,
    get_upcoming_fixtures,
)
from src.models.simulator import build_score_matrix, top_scorelines
from src.pipeline import (
    build_predictions,
    fit_model,
    load_historical_matches,
    record_predictions_to_supabase,
    settle_finished_fixtures,
)
from src.tracking.supabase_ledger import fetch_gate_status, fetch_latest_predictions, is_ledger_online
from src.webapp.auth import is_admin
from src.webapp.matchday_view import (
    card_html,
    day_header_html,
    fair_price_html,
    header_html,
    legend_html,
    snapshot_html,
)

st.set_page_config(page_title="DVPE — Matchday forecasts", page_icon="⚽", layout="wide")

# Cards shown per day before "Show more"; the date filter defaults to
# the next 7 days, so the page stays short.
CARDS_PER_DAY = 4

# Draw-likelihood badge threshold on the real model's P(draw) — not an
# absolute magic number: comfortably above the Big-5 baseline draw rate
# (~24-26%).
HIGH_TIE_P_DRAW = 0.275

# Step 7's draw-only blend test (ad hoc run against
# data/gate_reports/20261023_132033/results.csv, src.validation.blend's
# draw-only variant) found a 0.10 model / 0.90 de-vigged-market blend
# minimizes log-loss for I1 specifically -- the one league where any
# blend beat both sources alone; every other league's best weight was
# 0.00 (pure market). Not a general rule, so this is keyed by league
# rather than applied to every gate-cleared league automatically -- a
# future league clearing the gate needs its own blend weight checked,
# not an assumed 0.10.
DRAW_BLEND_WEIGHT_BY_LEAGUE = {"I1": 0.10}

_FEED_LABELS = {
    FIXTURE_SOURCE_LIVE_ODDS: "live odds (consensus)",
    FIXTURE_SOURCE_FREE_SCHEDULE: "free schedule (football-data.co.uk)",
    FIXTURE_SOURCE_SAMPLE_CARD: "sample fixture card",
}



def _resolve_odds_api_key() -> str:
    """ODDS_API_KEY from the environment, then Streamlit secrets if a
    secrets.toml is configured — st.secrets raises if none exists at
    all, so that lookup is guarded rather than assumed available."""
    key = os.environ.get("ODDS_API_KEY", "")
    if key:
        return key
    try:
        return st.secrets.get("ODDS_API_KEY", "")
    except Exception:
        return ""


def _resolve_rg_url() -> str:
    """Configurable Responsible Gambling resource link — env/secrets
    override, defaulting to BeGambleAware."""
    url = os.environ.get("RG_URL", "")
    if url:
        return url
    try:
        return st.secrets.get("RG_URL", "https://www.begambleaware.org/")
    except Exception:
        return "https://www.begambleaware.org/"


def _format_age(delta: pd.Timedelta) -> str:
    hours = delta.total_seconds() / 3600
    if hours < 1:
        return f"{int(delta.total_seconds() / 60)}m"
    if hours < 48:
        return f"{hours:.0f}h"
    return f"{hours / 24:.0f}d"


@st.cache_data(show_spinner=False, ttl="2m")
def _cached_latest_predictions() -> pd.DataFrame:
    return fetch_latest_predictions()


@st.cache_data(show_spinner=False, ttl="2m")
def _cached_gate_status() -> dict:
    return fetch_gate_status()


@st.cache_data(show_spinner=False, ttl="6h")
def _cached_historical_download(
    leagues: tuple[str, ...], seasons_back: int, _settings: dict, window_days: int,
) -> pd.DataFrame:
    return load_historical_matches(list(leagues), seasons_back, _settings, window_days=window_days)


@st.cache_data(show_spinner=False, ttl="15m")
def _cached_upcoming_fixtures(leagues: tuple[str, ...], api_key: str) -> tuple[pd.DataFrame, str]:
    return get_upcoming_fixtures(list(leagues), api_key=api_key or None)


settings = load_settings()
league_options = list(settings["leagues"].keys())

# --------------------------------------------------------------------------
# Age gate — must confirm before any content (public or admin) renders,
# remembered for the browser session only (st.session_state).
# --------------------------------------------------------------------------
if not st.session_state.get("age_confirmed"):
    st.warning(
        "**You must be 18 or older to use this site.** This system is under technical "
        "validation. Outputs are forecasting research only — **NOT FINANCIAL ADVICE** and "
        "not a recommendation to place a bet. "
        f"[Responsible Gambling Resources]({_resolve_rg_url()})"
    )
    if st.button("I am 18 or older — continue"):
        st.session_state["age_confirmed"] = True
        st.rerun()
    st.stop()

# Header + research-only notice. Read here (cached, Supabase only) so the
# header can show the last run; an admin run below clears the cache and
# reruns, so this never shows a stale run after publishing.
predictions = _cached_latest_predictions()
if predictions.empty:
    _last_run, _feed = "none yet", "no feed"
else:
    _last_run = f"{pd.to_datetime(predictions['created_at'], utc=True).max().tz_convert('Europe/London'):%d %b, %H:%M} UK"
    _feed = _FEED_LABELS.get(predictions["entry_source"].dropna().iloc[0] if predictions["entry_source"].notna().any()
                             else None, "unknown feed")
_season_start = current_season_start()
st.html(header_html(
    f"Season {_season_start.year % 100:02d}/{(_season_start.year + 1) % 100:02d}", _last_run, _feed, _resolve_rg_url(),
))

admin = is_admin()

# --------------------------------------------------------------------------
# Sidebar: admin-only pipeline controls. A public visitor sees a login
# prompt and nothing else here — no data source, no run control.
# --------------------------------------------------------------------------
run_clicked = False
with st.sidebar:
    st.caption(f"⚠️ Forecast research only — not financial advice. [Responsible Gambling]({_resolve_rg_url()})")

    if not admin:
        st.info("Admin sign-in required to run the pipeline.")
        try:
            st.login()
        except Exception:  # noqa: BLE001 — [auth] not configured yet
            st.caption("Admin login isn't configured yet.")
    else:
        try:
            st.button("Log out", on_click=st.logout, use_container_width=True)
        except Exception:  # noqa: BLE001
            pass

        st.markdown("**1 · Historical data**")
        st.caption("football-data.co.uk match logs and closing odds.")
        dl_leagues = st.multiselect(
            "Active Leagues", league_options, default=league_options,
            format_func=lambda c: f"{c} — {settings['leagues'][c]}", key="hist_leagues_multiselect",
        )
        validated_window_days = settings["model"]["rolling_window_days"]
        dl_window_days = st.slider(
            "Historical window (days)", min_value=365, max_value=1460,
            value=validated_window_days, step=5, key="hist_window_slider",
            help="Defaults to the WP3-validated window. Moving this off the validated value is an "
                 "admin experiment -- public cards will show forecast-only (no validated badge or "
                 "fair price) for this run, regardless of gate_status, until a run at the validated "
                 "window is recorded again.",
        )
        if dl_window_days != validated_window_days:
            st.warning(
                f"⚠️ {dl_window_days}d is not the validated window ({validated_window_days}d). "
                f"This run will show as forecast-only publicly, even for a gate-cleared league."
            )
        # Enough whole seasons to cover the window, plus one extra for a
        # reference date that falls early in the current season --
        # season-CSV loading is the only way to get the raw rows at all;
        # the exact window is enforced by the trim below (src.pipeline
        # .trim_to_rolling_window), not by how many seasons this fetches.
        dl_seasons_back = math.ceil(dl_window_days / 365) + 1

        st.markdown("**2 · Market feed**")
        st.caption("Upcoming fixtures are fetched automatically — no source to pick.")
        odds_api_key = _resolve_odds_api_key()
        if odds_api_key:
            st.success("🟢 Live Odds API configured")
        else:
            odds_api_key = st.text_input(
                "Odds API Key (optional)", type="password", key="odds_api_key_input",
                help="Enter your API key, or set ODDS_API_KEY in your environment or Streamlit secrets. "
                     "Free tier: 500 requests/month, live odds only (no historical endpoint).",
            )
            st.caption(
                "🔵 Default mode: free football-data.co.uk feed active. If the key is missing, "
                "invalid, or rate-limited, this is used automatically — no error, no blank screen."
            )

        st.markdown("**3 · Run**")
        ledger_online = is_ledger_online()
        if not ledger_online:
            st.error("🔴 Ledger offline — Supabase is unreachable. Run is disabled until it recovers.")
        run_clicked = st.button(
            "Run pipeline", type="primary", use_container_width=True, disabled=not ledger_online,
        )

# --------------------------------------------------------------------------
# Admin pipeline execution — unreachable for anyone `admin` is False for,
# since `run_clicked` can only be True inside the `if admin:` sidebar
# block above.
# --------------------------------------------------------------------------
if admin and run_clicked:
    with st.spinner("Loading historical data..."):
        if not dl_leagues:
            st.error("Select at least one league.")
            st.stop()
        matches = _cached_historical_download(tuple(dl_leagues), dl_seasons_back, settings, dl_window_days)

    if matches.empty:
        st.error("No historical matches loaded — cannot fit the model.")
        st.stop()

    missing_leagues = sorted(set(dl_leagues) - set(matches["league"].unique()))
    if missing_leagues:
        names = ", ".join(f"{c} ({settings['leagues'].get(c, c)})" for c in missing_leagues)
        st.warning(
            f"⚠️ No historical data could be fetched for: {names}. "
            f"These leagues will be silently skipped for this run — no fixtures or "
            f"predictions will be produced for them. This is usually a source-side "
            f"availability issue at football-data.co.uk, not a bug here; try again "
            f"in a bit, or check the app logs for the download error."
        )

    with st.spinner("Fitting Dixon-Coles model..."):
        try:
            models = fit_model(matches, settings)
        except ValueError as exc:
            st.error(f"Model fit failed: {exc}")
            st.stop()

    with st.spinner("Fetching upcoming fixtures..."):
        # Scoped to whichever leagues actually ended up in `matches` — a
        # league the model never saw historical data for has every team
        # "unseen", so predict() would silently default both teams to
        # generic league-median ratings rather than a real prediction.
        fixture_leagues = sorted(matches["league"].unique().tolist())
        fixtures, fixture_source_used = _cached_upcoming_fixtures(tuple(fixture_leagues), odds_api_key)

    if fixtures.empty:
        st.error(
            "No upcoming fixtures from any source (live odds, free schedule, sample card). "
            "Nothing was published — the Matchday page still shows the previous run."
        )
        st.stop()

    predictions_out = build_predictions(fixtures, models, settings)
    result = record_predictions_to_supabase(
        predictions_out, models, settings, price_source=fixture_source_used, window_days=dl_window_days,
    )

    # Session-only handoff to the admin-only Model Diagnostics / Backtest
    # pages — never used by the public read path below. Stashed before the
    # failure check so a failed write doesn't also lose this.
    st.session_state["models"] = models
    st.session_state["matches"] = matches
    st.session_state["settings"] = settings

    if result["failed"] > 0:
        # Previously followed by an immediate st.rerun(), which wiped this
        # message before anyone could read it -- a write failure looked
        # identical to success, just with stale data left on screen. Stop
        # here instead so the error stays visible; the admin re-runs the
        # pipeline manually once it's addressed, rather than this retrying
        # on its own.
        st.error(f"Supabase write failed: {result['status']}. Predictions were NOT updated — retry once resolved.")
        st.stop()

    with st.spinner("Checking for finished matches..."):
        settle = settle_finished_fixtures(fixture_leagues, settings)
    if settle["status"] != "OK" and settle["status"] != "no predictions this season":
        st.warning(f"Results check: {settle['status']}. Predictions were saved.")

    st.success(
        f"Recorded {len(predictions_out)} predictions to Supabase (run {result['run_id'][:8]}...); "
        f"settled {settle['settled']} finished match(es)."
    )
    _cached_latest_predictions.clear()
    st.rerun()

# --------------------------------------------------------------------------
# Public content — always renders for everyone, reads only from Supabase.
# --------------------------------------------------------------------------
if predictions.empty:
    st.info("No predictions published yet. Check back after the next admin run.")
else:
    mappings = load_team_mappings()
    predictions = predictions.copy()
    predictions["match_date"] = pd.to_datetime(predictions["match_date"], utc=True)
    predictions["created_at"] = pd.to_datetime(predictions["created_at"], utc=True)
    predictions["kickoff"] = predictions["match_date"].dt.tz_convert("Europe/London")

    league_names = {lg: build_display_names(lg, mappings) for lg in predictions["league"].dropna().unique()}

    def team_name(code: str, league: str) -> str:
        return league_names.get(league, {}).get(code, code)

    short_names = {"E0": "Premier League", "SP1": "La Liga", "I1": "Serie A", "D1": "Bundesliga", "F1": "Ligue 1"}

    def league_label(code: str) -> str:
        return short_names.get(code) or settings["leagues"].get(code, f"Unknown code: {code}")

    # Gate status is read for every visitor, not just admin: the public
    # cards need it to tell a WP3-cleared league (fair price, "your
    # price" and market figures shown) from a forecast-only one
    # (src.validation.gate_report.compute_gate_decision is where
    # "cleared" is actually decided; this just reads the result).
    gate_status = _cached_gate_status()
    now_utc = pd.Timestamp.now(tz="UTC")

    # Second, independent gate: gate_status alone isn't enough -- it
    # only says a league's model/market historically cleared the bar,
    # not that *this run*'s window matches what was validated (a
    # league's gate can be 'proceed' while an admin experiment at a
    # different --rolling-window-days is what's actually on screen).
    # window_days is logged per prediction row; missing (older rows /
    # unmigrated schema) is treated as "not validated", never silently
    # assumed to be 730.
    window_days_used = None
    if "window_days" in predictions.columns:
        non_null = predictions["window_days"].dropna()
        if not non_null.empty:
            window_days_used = non_null.iloc[0]
    window_is_validated = window_days_used == settings["model"]["rolling_window_days"]

    def league_proceeds(code: str) -> bool:
        league_gate = gate_status.get(code, {})
        return (
            window_is_validated
            and league_gate.get("status") == "proceed"
            and bool(league_gate.get("approved_at"))
        )

    # ----------------------------------------------------------------------
    # Filters: league pills (with counts), high-draw switch, sort, dates.
    # ----------------------------------------------------------------------
    order = list(short_names)
    available_leagues = sorted(predictions["league"].dropna().unique().tolist(),
                               key=lambda c: (order.index(c) if c in order else len(order), c))
    counts = predictions["league"].value_counts()
    league_pick = st.pills(
        "Competitions", ["All", *available_leagues], default="All", key="league_pills",
        format_func=lambda c: f"All · {len(predictions)}" if c == "All" else f"{league_label(c)} · {counts.get(c, 0)}",
        label_visibility="collapsed",
    )
    _spacer, f_hi, f_sort, f_date = st.columns([3, 1.3, 1.3, 1.3], vertical_alignment="center")
    with f_hi:
        high_only = st.toggle("High draw only", key="high_draw_only",
                              help=f"Only fixtures with a draw chance of at least {HIGH_TIE_P_DRAW:.1%}.")
    with f_sort:
        sort_mode = st.selectbox("Sort", ["Kick-off", "Draw chance", "Total exp. goals"], key="sort_mode",
                                 label_visibility="collapsed")
    with f_date:
        date_mode = st.selectbox("Dates", ["Next 7 days", "Next 14 days", "All dates"], key="date_mode",
                                 label_visibility="collapsed")

    filtered = predictions
    if league_pick and league_pick != "All":
        filtered = filtered[filtered["league"] == league_pick]
    if high_only:
        filtered = filtered[filtered["p_draw"] >= HIGH_TIE_P_DRAW]
    if date_mode != "All dates":
        horizon = now_utc + pd.Timedelta(days=7 if date_mode == "Next 7 days" else 14)
        filtered = filtered[filtered["match_date"] <= horizon]

    if filtered.empty:
        st.warning("No published fixtures match these filters.")
    else:
        top_tie = filtered.sort_values("p_draw", ascending=False).iloc[0]
        validated_names = [league_label(c) for c in available_leagues if league_proceeds(c)]
        st.html(snapshot_html(
            n_fixtures=len(filtered),
            n_high=int((filtered["p_draw"] >= HIGH_TIE_P_DRAW).sum()),
            strongest=f"{team_name(top_tie['home_id'], top_tie['league'])} v {team_name(top_tie['away_id'], top_tie['league'])}",
            strongest_note=f"{top_tie['p_draw']:.0%} · {top_tie['kickoff']:%a %-d %b}",
            validated=", ".join(validated_names), threshold=HIGH_TIE_P_DRAW,
        ))

        if sort_mode == "Kick-off":
            display_df = filtered.sort_values("match_date")
        elif sort_mode == "Draw chance":
            display_df = filtered.sort_values("p_draw", ascending=False)
        else:
            display_df = filtered.assign(total_xg=filtered["lambda_val"] + filtered["mu_val"]).sort_values(
                "total_xg", ascending=False
            )
        display_df = display_df.assign(day=display_df["kickoff"].dt.normalize())

        def render_card(match: pd.Series, key: str) -> None:
            proceeds = league_proceeds(match["league"])
            high = match["p_draw"] >= HIGH_TIE_P_DRAW
            # Scorelines are derived at read time from the stored
            # lambda/mu/rho, not written to the DB themselves -- they're a
            # pure function of those three numbers.
            matrix = build_score_matrix(match["lambda_val"], match["mu_val"], match["rho_val"])
            source = match.get("entry_source") or "unknown source"
            with st.container(border=True, key=f"md_card_{'hi_' if high else ''}{key}"):
                st.html(card_html(
                    league=league_label(match["league"]), kickoff=match["kickoff"],
                    home=team_name(match["home_id"], match["league"]), away=team_name(match["away_id"], match["league"]),
                    p_home=match["p_home"], p_draw=match["p_draw"], p_away=match["p_away"],
                    exp_home=match["lambda_val"], exp_away=match["mu_val"], top=top_scorelines(matrix, n=2),
                    high=high, validated=proceeds, market_p_draw=match.get("market_p_draw"),
                    draw_price=match.get("entry_draw"),
                    priced=f"Priced {_format_age(now_utc - match['created_at'])} ago · {source}",
                ))

                # Fair price + "your price": public, platform-agnostic,
                # and scoped to leagues the gate has actually cleared --
                # a forecast-only league gets no edge-shaped number.
                # Priced off the league's validated blend (model draw
                # probability blended with the de-vigged market, per
                # DRAW_BLEND_WEIGHT_BY_LEAGUE), not the raw model. No
                # market price on this row -> say so explicitly.
                blend_w = DRAW_BLEND_WEIGHT_BY_LEAGUE.get(match["league"])
                market_p_draw = match.get("market_p_draw")
                if proceeds and blend_w is not None and pd.isna(market_p_draw):
                    st.caption("Fair price unavailable (no market price on this fixture).")
                elif proceeds and blend_w is not None and pd.notna(market_p_draw):
                    p_draw_priced = blend_w * match["p_draw"] + (1 - blend_w) * market_p_draw
                    st.html(fair_price_html(1.0 / p_draw_priced, match.get("entry_draw")))
                    your_price = st.number_input(
                        "Your price (draw odds on your own platform)",
                        min_value=1.01, step=0.01, value=None, key=f"your_price_{match['fixture_id']}",
                        help="Enter the draw odds you're actually being offered, wherever you check "
                             "them -- this doesn't assume a specific bookmaker's feed.",
                    )
                    if your_price:
                        your_ev = calculate_ev(p_draw_priced, your_price)
                        st.caption(f"Your edge at that price: **{your_ev:+.1%}** EV — informational only, "
                                   "not a bet recommendation.")

                if admin and proceeds:
                    with st.expander("Shadow: not validated"):
                        stake = match.get("stake_shadow")
                        ev = match.get("ev_entry")
                        ev_str = f"EV {ev:+.1%}" if pd.notna(ev) else "EV n/a"
                        stake_str = f", stake {stake:.1%} of bankroll" if pd.notna(stake) else ""
                        st.caption(f"{ev_str}{stake_str} — shadow figure, not a validated recommendation.")

        def render_grid(frame: pd.DataFrame, prefix: str) -> None:
            rows = list(frame.iterrows())
            for i in range(0, len(rows), 2):
                cols = st.columns(2)
                for j, (col, (_, match)) in enumerate(zip(cols, rows[i:i + 2])):
                    with col:
                        render_card(match, f"{prefix}_{i + j}")

        if sort_mode == "Kick-off":
            # Grouped by day; long days collapse behind "Show more".
            expanded = st.session_state.setdefault("expanded_days", set())
            for d_i, (day, group) in enumerate(display_df.groupby("day", sort=True)):
                st.html(day_header_html(day, len(group), int((group["p_draw"] >= HIGH_TIE_P_DRAW).sum())))
                show_all = day in expanded or len(group) <= CARDS_PER_DAY
                render_grid(group if show_all else group.head(CARDS_PER_DAY), f"d{d_i}")
                if not show_all:
                    if st.button(f"Show {len(group) - CARDS_PER_DAY} more on {day:%A}", key=f"more_{d_i}",
                                 use_container_width=True):
                        expanded.add(day)
                        st.rerun()
        else:
            # Ranked views are one list, not grouped by day.
            limit = st.session_state.setdefault("ranked_limit", 10)
            render_grid(display_df.head(limit), "r")
            if len(display_df) > limit and st.button(f"Show {min(10, len(display_df) - limit)} more",
                                                     key="more_ranked", use_container_width=True):
                st.session_state["ranked_limit"] = limit + 10
                st.rerun()

        st.html(legend_html(any(league_proceeds(c) for c in filtered["league"].unique())))

        public_cols = [
            "match_date", "league", "home_id", "away_id", "p_home", "p_draw", "p_away",
        ]
        public_cols = [c for c in public_cols if c in filtered.columns]
        with st.expander(f"Full fixture list ({len(filtered)})"):
            styled = filtered[public_cols].rename(columns={"home_id": "home_team", "away_id": "away_team"}).style.format({
                "match_date": lambda d: pd.to_datetime(d).strftime("%d %b %Y"),
                "p_home": "{:.1%}", "p_draw": "{:.1%}", "p_away": "{:.1%}",
            })
            st.dataframe(styled, use_container_width=True, height=min(60 + 35 * len(filtered), 600))
            st.download_button(
                "Download predictions (CSV)",
                filtered[public_cols].to_csv(index=False).encode("utf-8"),
                file_name="dvpe_predictions.csv",
                mime="text/csv",
            )

st.divider()
try:
    st.page_link("pages/4_Terms.py", label="Terms of Use (draft)")
except Exception:  # noqa: BLE001 — page not registered (e.g. run outside app.py's menu)
    st.caption("See the Terms of Use page in the sidebar.")
