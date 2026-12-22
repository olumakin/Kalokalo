import base64
import math

import pandas as pd

from src.webapp.ledger_view import header_html, league_edge_labels, signed, sparkline

CARD = {"n": 64, "draws": 22, "hit_rate": 22 / 64, "avg_forecast": 0.301, "n_priced": 57, "priced_draws": 21,
        "expected_draws": 15.3, "units": 16.68, "roi": 0.293, "p_luck": 0.062, "market_rate": 0.268,
        "break_even": 0.279}


def _html(card=CARD, luck=("🟡", "Promising, not yet proven")):
    return header_html(card, [0.0, 2.5, -1.0, 16.68], "Season 26/27", "22 Dec, 09:22 UTC", 0.275, luck)


class TestHeader:
    def test_shows_the_headline_numbers(self):
        out = _html()
        for text in ["+16.7", "+29% ROI", "34%", "22 of 64 matches", "21 <small>vs</small> 15",
                     "+6 draws above bookmaker expectations", "6%", "Promising, not yet proven",
                     "Bookmakers 27%", "Break-even 28%", "≥ 27.5% (fixed)", "Season 26/27", "22 Dec, 09:22 UTC"]:
            assert text in out, text

    def test_threshold_is_a_label_not_a_control(self):
        out = _html()
        assert "<input" not in out and "<select" not in out

    def test_no_inline_svg_because_st_html_strips_it(self):
        assert "<svg" not in _html()

    def test_losing_season_reads_as_loss(self):
        out = _html({**CARD, "units": -4.2, "roi": -0.07, "priced_draws": 12})
        assert "−4.2" in out and "chip down" in out and "draws below bookmaker" in out

    def test_missing_luck_figure_shows_dash(self):
        assert "–" in _html({**CARD, "p_luck": math.nan}, ("⚪", "Not enough priced matches yet"))

    def test_text_is_escaped(self):
        assert "<b>" not in header_html(CARD, [], "<b>x</b>", "now", 0.275, ("🟢", "ok"))


def test_sparkline_is_an_embedded_svg_image():
    out = sparkline([0, 1, -2, 5])
    svg = base64.b64decode(out.split("base64,")[1].split('"')[0]).decode()
    assert out.startswith("<img") and "<polyline" in svg
    assert sparkline([1.0]) == ""


def test_signed_uses_true_minus():
    assert signed(-1, 2) == "−1.00" and signed(2.5) == "+2.5"


def test_league_edge_labels():
    out = league_edge_labels(pd.DataFrame({"league": ["E0"], "draws": [10], "expected": [6.5]}))
    assert out.loc[0, "League"] == "Premier League" and out.loc[0, "label"] == "6.5 (+3.5)"
