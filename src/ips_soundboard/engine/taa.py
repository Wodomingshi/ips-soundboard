"""Check the themes already held against the IPS's trend exit and time limit.

It never suggests a new theme: it only applies rules the investor wrote.

Finance choices:
  - Trend = last completed month-end close vs the average of the last N month-end closes (that one
    included). Monthly data ignores most daily noise and matches a "10-month average" rule.
  - Prices are in the instrument's own currency, so an FX move alone never triggers an exit. They are
    adjusted for dividends, so a payout does not look like a fall.
  - Reviews fall on the first day of each review period (quarterly: 1 Jan, 1 Apr, 1 Jul, 1 Oct), plus
    the day the theme started, because that is when its trend was first assessed. Past reviews are
    recomputed from prices, so nothing has to be stored between runs.

Not covered: sleeve tilts, valuation, and any contrarian exception to the trend exit.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

import pandas as pd

from ips_soundboard.display import pct
from ips_soundboard.engine.limits import Finding
from ips_soundboard.schemas.holdings import Holding
from ips_soundboard.schemas.ips import IPS, REVIEW_MONTHS

ThemeStatus = Literal["close", "below trend", "extended", "above trend", "not checked"]


@dataclass(frozen=True)
class ThemeCheck:
    key: str  # ticker, or name without one
    name: str
    since: date | None  # when the thesis was last written
    vs_average: float | None  # latest month-end close / its average - 1; None = not enough prices
    reviews_below: int  # consecutive reviews below trend, counting back from the latest
    next_review: date
    status: ThemeStatus


def theme_holdings(holdings: Sequence[Holding], ips: IPS) -> list[Holding]:
    return [h for h in holdings if h.role == "theme" and h.account in ips.scope.managed]


def history_start(ips: IPS, as_of: date) -> date:
    """First day of prices needed to recompute every review the exit rule looks at."""
    trend = ips.taa.trend
    if trend is None:
        return as_of
    reviews = trend.exit_after_reviews_below or 1
    months = trend.lookback_months + reviews * REVIEW_MONTHS[ips.rebalancing.monitoring_frequency] + 1
    return (pd.Timestamp(as_of) - pd.DateOffset(months=months)).date().replace(day=1)


def assess_themes(holdings: Sequence[Holding], ips: IPS, closes: pd.DataFrame, as_of: date) -> list[ThemeCheck]:
    """One check per theme held (lots are grouped). `closes`: daily, one column per ticker."""
    lots: dict[str, list[Holding]] = {}
    for h in theme_holdings(holdings, ips):
        lots.setdefault(h.ticker or h.name, []).append(h)
    return [_assess(key, group, ips, closes.get(key), as_of) for key, group in lots.items()]


def check_taa(themes: Sequence[ThemeCheck], ips: IPS, as_of: date) -> list[Finding]:
    """Findings for the trend exit, the entry gate (no adds) and the time limit."""
    findings = []
    for t in themes:
        findings += _trend_findings(t, ips) + _age_findings(t, ips, as_of)
    return findings


# --- dates and trend ------------------------------------------------------------

def vs_average(closes: pd.Series | None, lookback_months: int, as_of: date) -> float | None:
    """Last completed month-end close relative to its moving average, or None if a month is missing."""
    if closes is None:
        return None
    month = pd.Period(as_of, freq="M")
    if (as_of + timedelta(days=1)).month == as_of.month:
        month -= 1  # the month is still running
    prices = closes.dropna()
    monthly = prices.groupby(prices.index.to_period("M")).last()
    window = monthly.reindex(pd.period_range(end=month, periods=lookback_months, freq="M"))
    if window.isna().any():
        return None
    return float(window.iloc[-1] / window.mean() - 1.0)


def period_start(day: date, months: int) -> date:
    """First day of the calendar review period containing `day`."""
    return date(day.year, (day.month - 1) // months * months + 1, 1)


def latest_reviews(since: date | None, months: int, as_of: date, count: int) -> list[date]:
    """Up to `count` review dates, newest first, never earlier than the theme's start."""
    reviews: list[date] = []
    day = period_start(as_of, months)
    while len(reviews) < count and (since is None or day > since):
        reviews.append(day)
        day = (pd.Timestamp(day) - pd.DateOffset(months=months)).date()
    if since is not None and since <= as_of and len(reviews) < count:
        reviews.append(since)
    return reviews


# --- one theme --------------------------------------------------------------------

def _since(lots: Sequence[Holding]) -> date | None:
    """theme_since if given (a rewritten thesis restarts the clock), else the first purchase."""
    stated = [h.theme_since for h in lots if h.theme_since]
    bought = [h.purchase_date for h in lots if h.purchase_date]
    return max(stated) if stated else min(bought) if bought else None


def _assess(key: str, lots: Sequence[Holding], ips: IPS, closes: pd.Series | None, as_of: date) -> ThemeCheck:
    trend = ips.taa.trend
    months = REVIEW_MONTHS[ips.rebalancing.monitoring_frequency]
    since = _since(lots)
    next_review = (pd.Timestamp(period_start(as_of, months)) + pd.DateOffset(months=months)).date()
    now, below = None, 0
    status: ThemeStatus = "not checked"
    if trend is not None:
        now = vs_average(closes, trend.lookback_months, as_of)
        exit_after = trend.exit_after_reviews_below
        for review in latest_reviews(since, months, as_of, exit_after or 1):
            then = vs_average(closes, trend.lookback_months, review)
            if then is None or then >= 0:
                break
            below += 1
        if now is not None:
            if exit_after is not None and below >= exit_after:
                status = "close"
            elif now < 0:
                status = "below trend"
            elif trend.max_extension_above is not None and now > trend.max_extension_above:
                status = "extended"
            else:
                status = "above trend"
    return ThemeCheck(key, lots[0].name, since, now, below, next_review, status)


def _trend_findings(t: ThemeCheck, ips: IPS) -> list[Finding]:
    trend = ips.taa.trend
    if trend is None or t.status == "above trend":
        return []
    average = f"{trend.lookback_months}-month average"
    if t.vs_average is None:
        return [Finding("theme_trend_unchecked", "warning", t.key, None, None,
                        f"Theme {t.name}: not enough price history to check its {average}")]
    if t.status == "close":
        return [Finding("theme_trend_exit", "breach", t.key, t.vs_average, 0.0,
                        f"Theme {t.name} was below its {average} at {t.reviews_below} reviews in a row: "
                        f"the IPS says close it")]
    if t.status == "extended":
        return [Finding("theme_extended", "warning", t.key, t.vs_average, trend.max_extension_above,
                        f"Theme {t.name} is {pct(t.vs_average)} above its {average}, more than the "
                        f"{pct(trend.max_extension_above or 0.0)} the IPS allows for buying: no adds")]
    message = f"Theme {t.name} is {pct(-t.vs_average)} below its {average}: no adds"
    if trend.exit_after_reviews_below is not None and t.reviews_below + 1 == trend.exit_after_reviews_below:
        message += f". Close it if it is still below at the next review ({t.next_review})"
    return [Finding("theme_below_trend", "warning", t.key, t.vs_average, 0.0, message)]


def _age_findings(t: ThemeCheck, ips: IPS, as_of: date) -> list[Finding]:
    limit = ips.taa.max_age_months
    if limit is None:
        return []
    if t.since is None:
        return [Finding("theme_age_unchecked", "warning", t.key, None, float(limit),
                        f"Theme {t.name} has no theme_since or purchase date, so the {limit}-month limit "
                        f"cannot be checked")]
    expires = (pd.Timestamp(t.since) + pd.DateOffset(months=limit)).date()
    if as_of < expires:
        return []
    return [Finding("theme_max_age", "breach", t.key, None, float(limit),
                    f"Theme {t.name} passed its {limit}-month limit on {expires}: rewrite the thesis or close it")]
