"""
Header and headline tiles for the Ledger scorecard (pages/3_Ledger.py).

Pure HTML string building from src.tracking.draw_dashboard.scorecard, so
it is testable without Streamlit. Colours use translucent fills and
inherited text so the cards read in both Streamlit's light and dark
themes. Interactive parts (filters, charts, table) are Streamlit
widgets on the page itself, not here.
"""
from __future__ import annotations

import base64
import html
import math

import pandas as pd

LEAGUE_NAMES = {"E0": "Premier League", "SP1": "La Liga", "I1": "Serie A", "D1": "Bundesliga", "F1": "Ligue 1"}

BLUE, ORANGE, GREEN, RED, AMBER = "#2563eb", "#f97316", "#138a5b", "#dc3f42", "#b7791f"

CSS = """
<style>
.hd{font-family:inherit}
.hd *{box-sizing:border-box}
.hd .top{display:flex;justify-content:space-between;align-items:flex-start;gap:20px;flex-wrap:wrap}
.hd h1{font-size:32px;letter-spacing:-.03em;margin:0 0 6px;padding:0;line-height:1.1}
.hd .lede{opacity:.68;margin:0;max-width:780px;font-size:14px}
.hd .badges{display:flex;gap:8px;flex-wrap:wrap;margin-top:14px}
.hd .badge{border:1px solid rgba(128,128,128,.28);border-radius:8px;padding:6px 10px;font-size:12px;font-weight:600;opacity:.9}
.hd .run{border:1px solid rgba(19,138,91,.35);background:rgba(19,138,91,.08);color:#138a5b;border-radius:999px;padding:6px 12px;
  font-size:12px;font-weight:700;white-space:nowrap}
.hd .stats{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin:18px 0 6px}
.hd .stat{border:1px solid rgba(128,128,128,.22);background:rgba(128,128,128,.04);border-radius:14px;padding:16px 18px;min-height:150px}
.hd .label{font-size:13px;font-weight:650;opacity:.7;display:flex;gap:6px;align-items:center}
.hd .info{width:15px;height:15px;border:1px solid rgba(128,128,128,.5);border-radius:50%;font-size:10px;display:inline-grid;place-items:center;cursor:help}
.hd .value{font-size:30px;font-weight:700;letter-spacing:-.03em;margin:8px 0 6px;display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.hd .value small{font-size:17px;opacity:.55;font-weight:650}
.hd .chip{font-size:11px;font-weight:700;border-radius:999px;padding:3px 8px}
.hd .chip.up{color:#138a5b;background:rgba(19,138,91,.12)}.hd .chip.down{color:#dc3f42;background:rgba(220,63,66,.12)}
.hd .chip.warn{color:#b7791f;background:rgba(247,183,49,.16)}.hd .chip.none{opacity:.7;background:rgba(128,128,128,.14)}
.hd .note{font-size:12px;opacity:.68;margin-top:6px}
.hd .note.up{color:#138a5b;opacity:1}.hd .note.down{color:#dc3f42;opacity:1}
.hd .track{position:relative;height:8px;border-radius:4px;background:rgba(128,128,128,.18);margin:12px 0 4px}
.hd .fill{position:absolute;left:0;top:0;bottom:0;border-radius:4px;background:#2563eb}
.hd .mark{position:absolute;top:-4px;bottom:-4px;width:3px;border-radius:2px}
.hd .legend{display:flex;gap:12px;flex-wrap:wrap;font-size:11px;opacity:.75}
.hd .legend i{display:inline-block;width:8px;height:8px;border-radius:2px;margin-right:4px}
@media(max-width:1000px){.hd .stats{grid-template-columns:repeat(2,1fr)}}
</style>
"""


def _e(value) -> str:
    return html.escape(str(value), quote=True)


def signed(x: float, digits: int = 1) -> str:
    """+1.5 / −1.5 with a true minus sign."""
    return f"{'+' if x >= 0 else '−'}{abs(x):.{digits}f}"


def sparkline(values: list[float], width: int = 220, height: int = 36) -> str:
    """Tiny cumulative-profit line for the Profit tile; a zero baseline
    when the line crosses it."""
    if len(values) < 2:
        return ""
    lo, hi = min(min(values), 0.0), max(max(values), 0.0)
    span = (hi - lo) or 1.0

    def y(v):
        return 2 + (height - 4) * (hi - v) / span

    step = width / (len(values) - 1)
    pts = " ".join(f"{i * step:.1f},{y(v):.1f}" for i, v in enumerate(values))
    colour = GREEN if values[-1] >= 0 else RED
    zero = f'<line x1="0" x2="{width}" y1="{y(0):.1f}" y2="{y(0):.1f}" stroke="rgba(128,128,128,.4)" stroke-dasharray="3 3"/>'
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" preserveAspectRatio="none">'
           f'{zero}<polyline points="{pts}" fill="none" stroke="{colour}" stroke-width="2" '
           'stroke-linejoin="round" vector-effect="non-scaling-stroke"/></svg>')
    # st.html's sanitizer strips inline <svg>; an <img> data URI survives.
    data = base64.b64encode(svg.encode()).decode()
    return f'<img src="data:image/svg+xml;base64,{data}" alt="" style="width:100%;height:{height}px;display:block">'


def _tile(label: str, tip: str, value: str, body: str) -> str:
    return (f'<div class="stat"><div class="label">{label}<span class="info" title="{_e(tip)}">?</span></div>'
            f'<div class="value">{value}</div>{body}</div>')


def header_html(card: dict, daily_cumulative: list[float], season_label: str, last_run: str,
                threshold: float, luck: tuple[str, str]) -> str:
    """Title, fixed-threshold and season badges, last-run badge, and the
    four headline tiles. The tiles always describe the full season: they
    deliberately ignore the page's league/date filters, because the luck
    figure is only valid for the whole pre-declared cohort."""
    icon, luck_label = luck
    luck_cls = {"🟢": "up", "🟡": "warn", "🔴": "down"}.get(icon, "none")
    excess = card["priced_draws"] - card["expected_draws"]
    up_down = "up" if card["units"] >= 0 else "down"

    # Hit-rate bar on a 0–50% scale with the two benchmarks marked.
    def pos(p):
        return 0 if math.isnan(p) else min(100.0, 100 * p / 0.5)

    bar = (f'<div class="track"><div class="fill" style="width:{pos(card["hit_rate"]):.1f}%"></div>'
           f'<div class="mark" style="left:{pos(card["market_rate"]):.1f}%;background:{ORANGE}"></div>'
           f'<div class="mark" style="left:{pos(card["break_even"]):.1f}%;background:currentColor;opacity:.55"></div></div>'
           f'<div class="legend"><span><i style="background:{BLUE}"></i>Hit rate</span>'
           f'<span><i style="background:{ORANGE}"></i>Bookmakers {card["market_rate"]:.0%}</span>'
           f'<span><i style="background:currentColor;opacity:.55"></i>Break-even {card["break_even"]:.0%}</span></div>')

    tiles = "".join([
        _tile("Net profit", "Return from staking 1 unit on the draw in every flagged match with a saved price.",
              f'{signed(card["units"])} <small>units</small>'
              f'<span class="chip {up_down}">{signed(card["roi"] * 100, 0)}% ROI</span>',
              sparkline(daily_cumulative)
              + f'<div class="note">Over {card["n_priced"]} priced matches · 1 unit per match</div>'),
        _tile("Hit rate", f"Share of flagged matches that ended in a draw ({card['draws']} of {card['n']}). "
              f"The model's average draw forecast was {card['avg_forecast']:.0%}. Break-even is the hit rate "
              "at which flat stakes return zero at the average saved price.",
              f'{card["hit_rate"]:.0%}', bar + f'<div class="note">{card["draws"]} of {card["n"]} matches</div>'),
        _tile("Draws vs bookmakers", "Actual draws against the number the bookmakers' de-vigged odds implied, "
              f"over the {card['n_priced']} flagged matches with a saved draw price.",
              f'{card["priced_draws"]} <small>vs</small> {card["expected_draws"]:.0f}',
              f'<div class="note {"up" if excess >= 0 else "down"}">{signed(excess, 0)} draws '
              f'{"above" if excess >= 0 else "below"} bookmaker expectations</div>'
              f'<div class="note">Over {card["n_priced"]} priced matches</div>'),
        _tile("Chance it's luck", "Chance of at least this many draws if the bookmakers' odds were exactly right.",
              "–" if math.isnan(card["p_luck"]) else f'{card["p_luck"]:.0%}',
              f'<span class="chip {luck_cls}">{icon} {_e(luck_label)}</span>'
              '<div class="note">Below 5% is the usual bar for a real edge</div>'),
    ])

    return CSS + f"""
<div class="hd">
  <div class="top"><div>
    <h1>High Draw Likelihood scorecard</h1>
    <p class="lede">This season's matches the model flagged, graded against real results and the bookmakers' odds.
    Results update automatically each time the pipeline runs.</p>
    <div class="badges"><span class="badge">Threshold: forecast draw ≥ {threshold:.1%} (fixed)</span>
    <span class="badge">{_e(season_label)}</span><span class="badge">Tiles: full season, all leagues</span></div>
  </div><span class="run">● Last run · {_e(last_run)}</span></div>
  <div class="stats">{tiles}</div>
</div>
"""


def league_edge_labels(leagues: pd.DataFrame) -> pd.DataFrame:
    """Per-league text for the grouped bar chart: '6.5 (+3.5)'."""
    out = leagues.copy()
    out["League"] = out["league"].map(LEAGUE_NAMES).fillna(out["league"])
    out["edge"] = out["draws"] - out["expected"]
    out["label"] = out.apply(lambda r: f"{r['expected']:.1f} ({signed(r['edge'])})", axis=1)
    return out
