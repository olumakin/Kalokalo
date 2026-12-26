import ast
from pathlib import Path

import pandas as pd

from src.webapp.matchday_view import card_html, day_header_html, fair_price_html, header_html, legend_html, snapshot_html

REPO_ROOT = Path(__file__).resolve().parents[1]
KICKOFF = pd.Timestamp("2026-12-26 12:30", tz="Europe/London")


def _card(**over):
    args = dict(league="Premier League", kickoff=KICKOFF, home="Aston Villa", away="Leeds United",
                p_home=0.38, p_draw=0.29, p_away=0.33, exp_home=1.29, exp_away=1.19,
                top=[(1, 1, 0.14), (1, 0, 0.10)], high=True, validated=False,
                market_p_draw=0.27, draw_price=3.49, priced="Priced 9h ago · live_odds")
    args.update(over)
    return card_html(**args)


class TestCard:
    def test_shows_forecast_score_and_probabilities(self):
        out = _card()
        for text in ["Aston Villa", "Leeds United", "12:30", "1–1", "14% most likely", "then 1–0 · 10%",
                     "Home <b>38%</b>", "Draw <b>29%</b>", "Away <b>33%</b>", "<b>1.29</b>", "High draw · 29%"]:
            assert text in out, text

    def test_forecast_only_card_has_no_market_figures(self):
        out = _card(validated=False)
        assert "Forecast only" in out
        assert "bookmakers" not in out and "md-mkt" not in out and "3.49" not in out

    def test_validated_card_shows_bookmakers_tick(self):
        out = _card(validated=True)
        assert "✓ Validated" in out and "bookmakers 27%" in out
        assert "left:65.0%" in out  # tick sits at home share + market draw probability

    def test_validated_card_without_market_price_shows_no_tick(self):
        out = _card(validated=True, market_p_draw=float("nan"))
        assert "md-mkt" not in out and "bookmakers" not in out

    def test_moderate_badge_below_threshold(self):
        assert "Draw 27%" in _card(p_draw=0.274, high=False) and "High draw" not in _card(p_draw=0.274, high=False)

    def test_team_names_are_escaped(self):
        assert "<script>" not in _card(home="<script>x</script>")


def test_header_keeps_research_notice_and_rg_link():
    out = header_html("Season 26/27", "25 Dec, 23:25 UK", "live odds", "https://www.begambleaware.org/")
    assert "not financial advice" in out and "https://www.begambleaware.org/" in out and "<h1" in out


def test_snapshot_day_header_fair_price_and_legend():
    snap = snapshot_html(20, 7, "Hull City v Leeds United", "34% · Tue 29 Dec", "Serie A", 0.275)
    assert "Hull City v Leeds United" in snap and "≥ 27.5%" in snap and "Serie A" in snap
    assert "None yet" in snapshot_html(1, 0, "A v B", "", "", 0.275)
    assert "Saturday 26 December" in day_header_html(KICKOFF, 7, 5) and "5 high draw" in day_header_html(KICKOFF, 7, 5)
    assert "3.19" in fair_price_html(3.19, 2.97) and "2.97" in fair_price_html(3.19, 2.97)
    assert "Bookmakers" in legend_html(True) and "Bookmakers" not in legend_html(False)


def test_admin_pages_are_only_in_the_menu_for_admins():
    """app.py must register the admin pages only inside `if is_admin():`."""
    tree = ast.parse((REPO_ROOT / "app.py").read_text())
    admin_blocks = [n for n in ast.walk(tree) if isinstance(n, ast.If) and "is_admin" in ast.unparse(n.test)]
    assert admin_blocks
    inside = {ast.unparse(n) for b in admin_blocks for n in ast.walk(b)}
    source = (REPO_ROOT / "app.py").read_text()
    for page in ("pages/1_Model_Diagnostics.py", "pages/2_Backtest.py", "pages/3_Ledger.py"):
        assert source.count(page) == 1 and any(page in s for s in inside), page
