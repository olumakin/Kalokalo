import numpy as np
import pandas as pd
import pytest
from scipy.stats import binom

from src.tracking.draw_dashboard import by_league, high_draw_cohort, luck_status, prob_at_least, scorecard


def _pred(fid, league, home, away, p_draw, created, kickoff, market=0.27, price=3.5):
    return {"fixture_id": fid, "league": league, "home_id": home, "away_id": away, "p_draw": p_draw,
            "created_at": created, "match_date": kickoff, "market_p_draw": market, "entry_draw": price}


def _settle(fid, result):
    return {"fixture_id": fid, "actual_result": result}


class TestHighDrawCohort:
    def test_uses_last_forecast_before_kickoff(self):
        preds = pd.DataFrame([
            _pred("f1", "E0", "ARS", "CHE", 0.30, "2026-10-01T10:00Z", "2026-10-01T15:00Z"),
            # saved after kick-off with a lower forecast: must be ignored
            _pred("f1", "E0", "ARS", "CHE", 0.20, "2026-10-01T16:00Z", "2026-10-01T15:00Z"),
        ])
        out = high_draw_cohort(preds, pd.DataFrame([_settle("f1", "D")]), 0.275)
        assert len(out) == 1 and out.iloc[0]["p_draw"] == 0.30

    def test_below_threshold_and_unsettled_are_excluded(self):
        preds = pd.DataFrame([
            _pred("f1", "E0", "ARS", "CHE", 0.25, "2026-10-01T10:00Z", "2026-10-01T15:00Z"),
            _pred("f2", "E0", "LIV", "EVE", 0.30, "2026-10-01T10:00Z", "2026-10-01T15:00Z"),
        ])
        assert high_draw_cohort(preds, pd.DataFrame([_settle("f1", "D")]), 0.275).empty

    def test_same_match_under_two_team_codes_counts_once(self):
        preds = pd.DataFrame([
            _pred("2026-11-22_SP1_GET_ATL", "SP1", "GET", "ATL", 0.33, "2026-11-21T10:00Z", "2026-11-22T15:00Z"),
            _pred("2026-11-22_SP1_GET_ATM", "SP1", "GET", "ATM", 0.29, "2026-11-22T09:00Z", "2026-11-22T15:00Z"),
        ])
        sets = pd.DataFrame([_settle("2026-11-22_SP1_GET_ATL", "A"), _settle("2026-11-22_SP1_GET_ATM", "A")])
        out = high_draw_cohort(preds, sets, 0.275)
        assert out["fixture_id"].tolist() == ["2026-11-22_SP1_GET_ATM"]

    def test_units_at_saved_price_and_nan_when_unpriced(self):
        preds = pd.DataFrame([
            _pred("f1", "E0", "ARS", "CHE", 0.30, "2026-10-01T10:00Z", "2026-10-01T15:00Z", price=3.4),
            _pred("f2", "E0", "LIV", "EVE", 0.30, "2026-10-02T10:00Z", "2026-10-02T15:00Z", price=3.2),
            _pred("f3", "E0", "BOU", "LEE", 0.30, "2026-10-03T10:00Z", "2026-10-03T15:00Z", market=None, price=None),
        ])
        sets = pd.DataFrame([_settle("f1", "D"), _settle("f2", "H"), _settle("f3", "D")])
        out = high_draw_cohort(preds, sets, 0.275).set_index("fixture_id")
        assert out.loc["f1", "units"] == pytest.approx(2.4)
        assert out.loc["f2", "units"] == -1.0
        assert np.isnan(out.loc["f3", "units"])

    def test_since_drops_earlier_matches(self):
        preds = pd.DataFrame([_pred("f1", "E0", "ARS", "CHE", 0.30, "2026-05-01T10:00Z", "2026-05-01T15:00Z")])
        out = high_draw_cohort(preds, pd.DataFrame([_settle("f1", "D")]), 0.275,
                               since=pd.Timestamp("2026-08-01", tz="UTC"))
        assert out.empty


class TestScorecard:
    def test_prob_at_least_matches_binomial_when_probs_equal(self):
        assert prob_at_least(21, [0.268] * 57) == pytest.approx(binom.sf(20, 57, 0.268))

    def test_prob_at_least_edges(self):
        assert prob_at_least(0, [0.3, 0.4]) == pytest.approx(1.0)
        assert prob_at_least(3, [0.3, 0.4]) == 0.0

    def test_bookmaker_comparison_uses_priced_matches_only(self):
        cohort = pd.DataFrame({
            "league": ["E0", "E0", "SP1"], "p_draw": [0.3, 0.3, 0.3], "was_draw": [True, False, True],
            "market_p_draw": [0.25, 0.25, np.nan], "entry_draw": [4.0, 4.0, np.nan], "units": [3.0, -1.0, np.nan],
        })
        card = scorecard(cohort)
        assert (card["n"], card["draws"], card["n_priced"], card["priced_draws"]) == (3, 2, 2, 1)
        assert card["expected_draws"] == pytest.approx(0.5)
        assert card["units"] == pytest.approx(2.0) and card["roi"] == pytest.approx(1.0)
        assert card["p_luck"] == pytest.approx(1 - 0.75 ** 2)
        assert card["market_rate"] == pytest.approx(0.25) and card["break_even"] == pytest.approx(0.25)
        assert by_league(cohort).to_dict("records") == [
            {"league": "E0", "matches": 2, "draws": 1, "expected": 0.5, "units": 2.0}]

    @pytest.mark.parametrize("p,icon", [(0.01, "🟢"), (0.06, "🟡"), (0.5, "🔴"), (float("nan"), "⚪")])
    def test_luck_status_always_has_icon_and_label(self, p, icon):
        got_icon, label = luck_status(p)
        assert got_icon == icon and label
