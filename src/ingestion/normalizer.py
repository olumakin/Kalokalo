"""
Canonical team-identity resolution and schema unification.

Every downstream module (Dixon-Coles fitting, backtesting, ledger) keys
teams by a canonical code (e.g. "TOT") rather than a raw source string
(e.g. "Spurs" vs "Tottenham") so the optimizer never fragments one club's
rating across multiple aliases.
"""
from __future__ import annotations

import json
import logging
import unicodedata
from pathlib import Path

import pandas as pd

from src.ingestion.data_loader import select_match_odds

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
TEAM_MAPPINGS_PATH = REPO_ROOT / "config" / "team_mappings.json"

CANONICAL_COLUMNS = [
    "date", "league", "season", "home_team", "away_team",
    "home_goals", "away_goals", "result",
    "odds_home", "odds_draw", "odds_away", "price_source",
]


def load_team_mappings(path: Path = TEAM_MAPPINGS_PATH) -> dict:
    with open(path, "r") as f:
        return json.load(f)


# Club-type prefixes/suffixes that sources add or omit inconsistently
# ("VfB Stuttgart" vs "Stuttgart", "AS Roma" vs "Roma"). Dropped, along
# with any all-digit token ("1. FC Köln", "Schalke 04"), before matching.
_GENERIC_TOKENS = {
    "fc", "cf", "afc", "ac", "as", "sc", "rc", "rcd", "ca", "cd", "ud", "sd", "ss", "ssc", "us",
    "sv", "vfb", "vfl", "fsv", "tsg", "ogc", "aj", "osc", "sco", "estac",
}

_normalized_cache: dict[int, tuple[dict, dict[str, str | None]]] = {}
_warned: set[tuple[str, str]] = set()


def _normalize_name(name: str) -> str:
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    text = text.replace("&", " and ")
    text = "".join(ch if ch.isalnum() else " " for ch in text)
    tokens = [t for t in text.split() if t not in _GENERIC_TOKENS and not t.isdigit()]
    return " ".join(tokens)


def _normalized_index(league_map: dict) -> dict[str, str | None]:
    """Normalized alias -> code, built once per mapping dict. A normalized
    form shared by aliases of two different codes maps to None, so it is
    never resolved to the wrong club."""
    cached = _normalized_cache.get(id(league_map))
    if cached is not None and cached[0] is league_map:
        return cached[1]
    index: dict[str, str | None] = {}
    for alias, code in league_map.items():
        key = _normalize_name(alias)
        index[key] = code if index.get(key, code) == code else None
    _normalized_cache[id(league_map)] = (league_map, index)
    return index


def resolve_team(name: str, league: str, mappings: dict) -> str:
    """Map a raw source team name to its canonical code.

    Tries the exact name, then a normalized form (accents, case,
    punctuation and club-type prefixes ignored), so "1. FC Köln" from the
    odds feed and "FC Koln" from football-data.co.uk land on the same
    code. An unmapped name falls back to a slug, logged once; the slug
    never reuses another club's code (Malaga's "MAL" used to merge it
    into Mallorca), so an unmapped team is at worst a new team, not
    silently another one.
    """
    league_map = mappings.get(league, {})
    if name in league_map:
        return league_map[name]
    code = _normalized_index(league_map).get(_normalize_name(name))
    if code:
        return code
    slug = "".join(ch for ch in name.upper() if ch.isalnum()) or "UNK"
    fallback = slug[:3]
    if fallback in set(league_map.values()):
        fallback = slug
    if (league, name) not in _warned:
        _warned.add((league, name))
        logger.warning("No canonical mapping for %r in league %s; using fallback %r", name, league, fallback)
    return fallback


def build_display_names(league: str, mappings: dict | None = None) -> dict[str, str]:
    """Build a code -> human-readable club name lookup for one league.

    Codes are only unique *within* a league (e.g. "MON" is both Monaco in
    Ligue 1 and Monza in Serie A), so this is intentionally scoped to a
    single league rather than flattened globally. Picks the longest raw
    alias mapped to each code as a cheap proxy for "the fuller name"
    (e.g. "Tottenham" over "Spurs", "Atletico Madrid" over "Ath Madrid")
    without needing a second hand-maintained display-name file.
    """
    mappings = mappings or load_team_mappings()
    league_map = mappings.get(league, {})
    display_names: dict[str, str] = {}
    for raw_name, code in league_map.items():
        if code not in display_names or len(raw_name) > len(display_names[code]):
            display_names[code] = raw_name
    return display_names


def resolve_display_name(code: str, league: str, mappings: dict | None = None) -> str:
    """Best-effort code -> display name for one league; falls back to the
    code itself if it isn't in team_mappings.json (e.g. an uploaded CSV
    with codes for an unmapped club)."""
    mappings = mappings or load_team_mappings()
    return build_display_names(league, mappings).get(code, code)


def normalize_dataframe(raw: pd.DataFrame, mappings: dict | None = None) -> pd.DataFrame:
    """Convert raw football-data.co.uk rows into the canonical schema.

    Market odds are picked per row via a season-aware hierarchy (see
    src.ingestion.data_loader.select_match_odds / ODDS_HIERARCHY): the
    "best" available column family a given season/row actually
    populates wins, rather than one hardcoded pair — a `price_source`
    column records which tier was used, or NA if none was available.
    """
    if raw.empty:
        return pd.DataFrame(columns=CANONICAL_COLUMNS)

    mappings = mappings or load_team_mappings()
    df = raw.copy()

    df["date"] = pd.to_datetime(df["Date"], dayfirst=True, errors="coerce")
    df = df.dropna(subset=["date", "HomeTeam", "AwayTeam", "FTHG", "FTAG"])
    if df.empty:
        # dropna above can consume every row (e.g. an all-unparseable
        # Date column); df.apply(..., result_type="expand") on a 0-row
        # frame returns 0 columns, which breaks the fixed-width odds
        # unpacking below — short-circuit instead.
        return pd.DataFrame(columns=CANONICAL_COLUMNS)

    df["home_team"] = df.apply(lambda r: resolve_team(r["HomeTeam"], r["league"], mappings), axis=1)
    df["away_team"] = df.apply(lambda r: resolve_team(r["AwayTeam"], r["league"], mappings), axis=1)

    df["home_goals"] = df["FTHG"].astype(int)
    df["away_goals"] = df["FTAG"].astype(int)
    df["result"] = df["FTR"] if "FTR" in df.columns else df.apply(
        lambda r: "H" if r["home_goals"] > r["away_goals"] else ("A" if r["home_goals"] < r["away_goals"] else "D"),
        axis=1,
    )

    odds = df.apply(select_match_odds, axis=1, result_type="expand")
    odds.columns = ["odds_home", "odds_draw", "odds_away", "price_source"]
    df[["odds_home", "odds_draw", "odds_away", "price_source"]] = odds

    out = df[CANONICAL_COLUMNS].sort_values("date").reset_index(drop=True)
    return out
