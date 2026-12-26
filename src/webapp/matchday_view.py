"""
HTML for the Matchday page (views/matchday.py): header, research-only
notice, snapshot tiles, day headers, fixture cards and legend.

Pure string building so it is testable without Streamlit; the page
renders each piece with st.html (CSS applies, no JavaScript runs) and
adds the interactive controls (filters, "your price", show more) as
Streamlit widgets around them. The theme is pinned light in
.streamlit/config.toml, so solid colours are safe here.

Market figures (bookmakers' draw probability, draw price) are shown on
a card only when its league is validated, matching the rule that a
forecast-only league gets no edge-shaped number.
"""
from __future__ import annotations

import html

import pandas as pd

TEAL, TEAL_DARK, ORANGE = "#14b8a6", "#0f766e", "#f97316"

CSS = """
<style>
.md-eyebrow{font-size:11px;letter-spacing:.06em;text-transform:uppercase;font-weight:700;color:#0f766e}
.md-h1{padding:0;font-size:30px;font-weight:800;margin:4px 0 2px;letter-spacing:-.03em;color:#14202b;line-height:1.15}
.md-lede{margin:0;color:#5b6b7b;font-size:15px}
.md-notice{margin:14px 0 4px;padding:10px 14px;border-radius:10px;background:#fff7e6;border:1px solid #f3d9a4;color:#6b4a0b;font-size:13px}
.md-notice a{color:#8a5a00;font-weight:700;margin-left:6px}
.md-snap{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:4px 0 8px}
.md-snap>div{background:#fff;border:1px solid #e3e7ec;border-radius:12px;padding:12px 14px}
.md-k{display:block;font-size:12px;color:#6b7a89;font-weight:600}
.md-snap b{display:block;font-size:20px;margin:4px 0 1px;letter-spacing:-.02em;color:#14202b}
.md-snap small{color:#8593a1;font-size:12px}
.md-day{font-size:16px;font-weight:750;margin:18px 0 2px;color:#14202b;display:flex;gap:10px;align-items:baseline}
.md-day span{font-size:12px;color:#8593a1;font-weight:600}
.md-meta{display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:12px;color:#6b7a89;font-weight:600}
.md-badges{display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end}
.md-b{border-radius:999px;padding:3px 9px;font-size:11px;font-weight:700;white-space:nowrap}
.md-b-high{background:#ccfbf1;color:#0f5f58}.md-b-mod{background:#eef1f4;color:#55636f}
.md-b-val{background:#e0e7ff;color:#3730a3}.md-b-fo{border:1px solid #d6dce3;color:#6b7a89}
.md-teams{display:grid;grid-template-columns:1fr auto 1fr;align-items:center;gap:10px;margin:12px 0}
.md-tm{font-weight:750;font-size:16px;letter-spacing:-.01em;color:#14202b}.md-tm.r{text-align:right}
.md-score{text-align:center;background:#f5f6f8;border-radius:10px;padding:6px 14px;min-width:118px}
.md-sc{font-size:24px;font-weight:800;letter-spacing:.02em;color:#14202b;line-height:1.2}
.md-scp{font-size:11px;color:#0f766e;font-weight:700}.md-alt{font-size:11px;color:#8593a1}
.md-bar{position:relative;display:flex;height:10px;gap:2px}.md-bar i{display:block;height:100%}
.md-bar .h{background:#5b6b7b;border-radius:5px 0 0 5px}.md-bar .d{background:#14b8a6}
.md-bar .a{background:#b9c3cd;border-radius:0 5px 5px 0}
.md-mkt{position:absolute;top:-4px;bottom:-4px;width:2px;background:#f97316;border-radius:1px}
.md-lbl{display:flex;justify-content:space-between;font-size:12px;color:#5b6b7b;margin-top:6px}
.md-lbl b{color:#14202b}.md-lbl .dl b{color:#0f766e}.md-lbl em{font-style:normal;color:#c2560c;font-size:11px;margin-left:4px}
.md-foot{display:flex;justify-content:space-between;gap:8px;font-size:12px;color:#8593a1;margin-top:8px;border-top:1px dashed #e3e7ec;padding-top:8px}
.md-foot b{color:#14202b}
.md-fair{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:10px;background:#eef2ff;border-radius:10px;padding:8px 10px}
.md-fair b{font-size:16px;color:#14202b}.md-fair small{display:block;color:#6b7a89;font-size:11px}
.md-legend{margin-top:14px;font-size:12px;color:#6b7a89;display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.md-lg{display:inline-block;width:12px;height:8px;border-radius:2px;margin-left:8px}
/* Cards: Streamlit bordered containers keyed md_card_* / md_card_hi_* */
div[class*="st-key-md_card_"]{background:#fff;border-radius:14px}
div[class*="st-key-md_card_hi_"]{box-shadow:inset 4px 0 0 #14b8a6}
@media(max-width:900px){.md-snap{grid-template-columns:repeat(2,1fr)}}
</style>
"""


def _e(value) -> str:
    return html.escape(str(value), quote=True)


def header_html(season_label: str, last_run: str, feed_label: str, rg_url: str) -> str:
    return CSS + (
        f'<div class="md-eyebrow">{_e(season_label)} · last run {_e(last_run)} · {_e(feed_label)}</div>'
        '<h1 class="md-h1">Matchday forecasts</h1>'
        '<p class="md-lede">Most likely scores and draw chances for the next fixtures.</p>'
        '<div class="md-notice"><b>Research only — not financial advice.</b> This system is under technical '
        'validation. Forecasts are not a recommendation to place a bet.'
        f'<a href="{_e(rg_url)}" target="_blank">Responsible gambling resources</a></div>'
    )


def snapshot_html(n_fixtures: int, n_high: int, strongest: str, strongest_note: str,
                  validated: str, threshold: float) -> str:
    def tile(k, v, note):
        return f'<div><span class="md-k">{k}</span><b>{_e(v)}</b><small>{_e(note)}</small></div>'

    return '<div class="md-snap">' + "".join([
        tile("Fixtures", n_fixtures, "in this view"),
        tile("High draw flags", n_high, f"draw chance ≥ {threshold:.1%}"),
        tile("Strongest draw", strongest, strongest_note),
        tile("Validated leagues", validated or "None yet", "others forecast only"),
    ]) + "</div>"


def day_header_html(day: pd.Timestamp, n: int, n_high: int) -> str:
    return f'<div class="md-day">{day:%A %-d %B}<span>{n} matches · {n_high} high draw</span></div>'


def card_html(
    *, league: str, kickoff: pd.Timestamp, home: str, away: str,
    p_home: float, p_draw: float, p_away: float, exp_home: float, exp_away: float,
    top: list[tuple[int, int, float]], high: bool, validated: bool,
    market_p_draw: float | None, draw_price: float | None, priced: str,
) -> str:
    """One fixture card. Market figures appear only when `validated`; the
    draw price itself sits in the fair-price box below the card body."""
    (h1, a1, p1), (h2, a2, p2) = top[0], top[1]
    draw_badge = (f'<span class="md-b md-b-high">High draw · {p_draw:.0%}</span>' if high
                  else f'<span class="md-b md-b-mod">Draw {p_draw:.0%}</span>')
    gate = ('<span class="md-b md-b-val">✓ Validated</span>' if validated
            else '<span class="md-b md-b-fo">Forecast only</span>')

    show_market = validated and market_p_draw is not None and not pd.isna(market_p_draw)
    tick = (f'<span class="md-mkt" style="left:{100 * (p_home + market_p_draw):.1f}%" '
            f'title="Bookmakers\' draw probability {market_p_draw:.0%}"></span>' if show_market else "")
    vs_market = f'<em>bookmakers {market_p_draw:.0%}</em>' if show_market else ""

    return f"""
<div class="md-meta"><span>{_e(league)} · {kickoff:%H:%M}</span><span class="md-badges">{draw_badge}{gate}</span></div>
<div class="md-teams"><div class="md-tm">{_e(home)}</div>
  <div class="md-score"><div class="md-sc">{h1}–{a1}</div><div class="md-scp">{p1:.0%} most likely</div>
  <div class="md-alt">then {h2}–{a2} · {p2:.0%}</div></div>
  <div class="md-tm r">{_e(away)}</div></div>
<div class="md-bar"><i class="h" style="width:{100 * p_home:.1f}%"></i><i class="d" style="width:{100 * p_draw:.1f}%"></i><i class="a" style="width:{100 * p_away:.1f}%"></i>{tick}</div>
<div class="md-lbl"><span>Home <b>{p_home:.0%}</b></span><span class="dl">Draw <b>{p_draw:.0%}</b> {vs_market}</span><span>Away <b>{p_away:.0%}</b></span></div>
<div class="md-foot"><span>Exp. goals <b>{exp_home:.2f}</b> – <b>{exp_away:.2f}</b></span><span>{_e(priced)}</span></div>
"""


def fair_price_html(fair_price: float, market_price: float | None) -> str:
    market = (f'<div><small>Market price</small><b>{market_price:.2f}</b></div>'
              if market_price is not None and not pd.isna(market_price) else "<div></div>")
    return (
        f'<div class="md-fair" title="Breakeven decimal odds for a draw, from this league\'s validated '
        f'model/market blend. Not tied to any one bookmaker."><div><small>Fair draw price</small>'
        f'<b>{fair_price:.2f}</b></div>{market}</div>'
    )


def legend_html(any_validated: bool) -> str:
    tick = (f'<span class="md-lg" style="width:2px;height:12px;background:{ORANGE}"></span>'
            "Bookmakers' draw probability (validated leagues)" if any_validated else "")
    return (
        '<div class="md-legend">Legend: <span class="md-lg" style="background:#5b6b7b"></span>Home'
        f'<span class="md-lg" style="background:{TEAL}"></span>Draw'
        '<span class="md-lg" style="background:#b9c3cd"></span>Away'
        f'{tick}<span style="margin-left:8px">· Kick-off times are UK time</span></div>'
    )
