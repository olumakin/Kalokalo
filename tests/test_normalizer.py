import pandas as pd

import pytest

from src.ingestion import normalizer
from src.ingestion.normalizer import CANONICAL_COLUMNS, load_team_mappings, normalize_dataframe, resolve_team


def _raw_row(**odds_cols) -> pd.DataFrame:
    row = {
        "Date": "12/08/2023", "HomeTeam": "Arsenal", "AwayTeam": "Chelsea",
        "FTHG": 2, "FTAG": 1, "FTR": "H", "league": "E0", "season": "2324",
    }
    row.update(odds_cols)
    return pd.DataFrame([row])


class TestNormalizeDataframe:
    def test_empty_input_returns_empty_canonical_frame(self):
        out = normalize_dataframe(pd.DataFrame())
        assert out.empty
        assert list(out.columns) == CANONICAL_COLUMNS

    def test_all_rows_unparseable_returns_empty_without_raising(self):
        raw = pd.DataFrame([{"Date": "not-a-date", "HomeTeam": "Arsenal", "AwayTeam": "Chelsea",
                              "FTHG": 2, "FTAG": 1, "league": "E0", "season": "2324"}])
        out = normalize_dataframe(raw)
        assert out.empty
        assert list(out.columns) == CANONICAL_COLUMNS

    def test_odds_hierarchy_prefers_market_average(self):
        raw = _raw_row(AvgH=2.0, AvgD=3.3, AvgA=3.8, B365H=2.1, B365D=3.2, B365A=3.7)
        out = normalize_dataframe(raw)
        row = out.iloc[0]
        assert (row["odds_home"], row["odds_draw"], row["odds_away"]) == (2.0, 3.3, 3.8)
        assert row["price_source"] == "market average"

    def test_odds_hierarchy_falls_back_when_average_missing(self):
        raw = _raw_row(B365H=2.1, B365D=3.2, B365A=3.7)
        out = normalize_dataframe(raw)
        row = out.iloc[0]
        assert (row["odds_home"], row["odds_draw"], row["odds_away"]) == (2.1, 3.2, 3.7)
        assert row["price_source"] == "Bet365"

    def test_no_odds_columns_leaves_odds_and_source_null(self):
        raw = _raw_row()
        out = normalize_dataframe(raw)
        row = out.iloc[0]
        assert pd.isna(row["odds_home"]) and pd.isna(row["odds_draw"]) and pd.isna(row["odds_away"])
        assert pd.isna(row["price_source"])

    def test_home_goals_result_and_canonical_columns(self):
        raw = _raw_row(B365H=2.1, B365D=3.2, B365A=3.7)
        out = normalize_dataframe(raw)
        assert list(out.columns) == CANONICAL_COLUMNS
        row = out.iloc[0]
        assert (row["home_goals"], row["away_goals"], row["result"]) == (2, 1, "H")


class TestResolveTeam:
    # Names as The Odds API sends them, which football-data.co.uk spells
    # differently. Before this matching, each fell back to a code the
    # results data never uses, so the model rated the club as unseen.
    @pytest.mark.parametrize("league,name,code", [
        ("D1", "1. FC Köln", "KOL"),
        ("D1", "VfB Stuttgart", "STU"),
        ("D1", "FSV Mainz 05", "MAI"),
        ("D1", "FC Schalke 04", "SCH"),
        ("D1", "Borussia Monchengladbach", "MGL"),
        ("E0", "Brighton and Hove Albion", "BHA"),
        ("F1", "AS Monaco", "MON"),
        ("I1", "AS Roma", "ROM"),
        ("SP1", "Atlético Madrid", "ATM"),
        ("SP1", "CA Osasuna", "OSA"),
        ("SP1", "Málaga", "MLG"),
    ])
    def test_feed_names_match_results_codes(self, league, name, code):
        assert resolve_team(name, league, load_team_mappings()) == code

    def test_malaga_and_mallorca_are_different_clubs(self):
        m = load_team_mappings()
        assert resolve_team("Malaga", "SP1", m) != resolve_team("Mallorca", "SP1", m)

    def test_fallback_never_reuses_another_clubs_code(self):
        m = {"SP1": {"Mallorca": "MAL"}}
        assert resolve_team("Malmo", "SP1", m) == "MALMO"

    def test_fallback_keeps_short_slug_when_free(self):
        assert resolve_team("Wrexham", "E0", {"E0": {"Arsenal": "ARS"}}) == "WRE"

    def test_ambiguous_normalized_alias_is_not_resolved(self):
        m = {"SP1": {"FC Foo": "AAA", "Foo": "BBB"}}
        assert resolve_team("SC Foo", "SP1", m) not in {"AAA", "BBB"}

    def test_config_has_no_ambiguous_aliases(self):
        m = load_team_mappings()
        for league, league_map in m.items():
            index = normalizer._normalized_index(league_map)
            assert [k for k, v in index.items() if v is None] == [], league
