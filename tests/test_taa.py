from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from ips_soundboard.dashboard import run_analysis, tables
from ips_soundboard.engine.taa import assess_themes, check_taa, history_start, latest_reviews, vs_average
from ips_soundboard.marketdata import FakeProvider, Quote
from ips_soundboard.schemas.holdings import Holding
from ips_soundboard.schemas.ips import IPS, load_ips

SAMPLE_DIR = Path(__file__).resolve().parents[1] / "examples" / "sample_investor_eur"
THEME = "XETRA:THEME"  # fictional


def make_ips(**trend) -> IPS:
    raw = load_ips(SAMPLE_DIR / "ips.yaml").model_dump()
    raw["taa"] = {"themes": {"max_total": 0.10, "max_per_theme": 0.03, "max_count": 3},
                  "trend": {"lookback_months": 10, "max_extension_above": 0.15, "exit_after_reviews_below": 2, **trend},
                  "max_age_months": 18}
    return IPS.model_validate(raw)


def theme(**kwargs) -> Holding:
    return Holding(**{"name": "Robots", "account": "brokerage", "currency": "EUR", "ticker": THEME, "quantity": 1,
                      "role": "theme", "instrument_type": "etf", "sleeve": "robots",
                      "theme_since": date(2026, 11, 2), **kwargs})


def prices(changes: dict[str, float], start: str = "2025-01-01", end: str = "2027-06-30") -> pd.DataFrame:
    """Daily closes at 100, moving to a new level from each given date."""
    days = pd.bdate_range(start, end)
    series = pd.Series(100.0, index=days)
    for day, level in changes.items():
        series[days >= pd.Timestamp(day)] = level
    return series.to_frame(THEME)


def run(closes: pd.DataFrame, as_of: date, ips: IPS | None = None, *lots: Holding):
    ips = ips or make_ips()
    checks = assess_themes(list(lots) or [theme()], ips, closes.loc[:pd.Timestamp(as_of)], as_of)
    return checks, {f.rule: f for f in check_taa(checks, ips, as_of)}


# --- the trend measure -------------------------------------------------------------

def test_vs_average_uses_completed_month_ends_only() -> None:
    closes = prices({"2026-03-01": 110.0, "2026-04-10": 50.0})[THEME]
    # On 15 April, April is still running: nine months at 100 and March at 110, average 101.
    assert vs_average(closes, 10, date(2026, 4, 15)) == pytest.approx(110 / 101 - 1)
    # On 30 April the month is complete: eight at 100, one at 110, one at 50, average 96.
    assert vs_average(closes, 10, date(2026, 4, 30)) == pytest.approx(50 / 96 - 1)


def test_vs_average_needs_every_month() -> None:
    closes = prices({}, start="2026-01-01")[THEME]
    assert vs_average(closes, 10, date(2026, 6, 15)) is None
    stale = prices({}, end="2026-03-31")[THEME]  # prices stopped: never judged on old data
    assert vs_average(stale, 10, date(2026, 6, 15)) is None
    assert vs_average(None, 10, date(2026, 6, 15)) is None


def test_reviews_are_calendar_quarters_plus_the_start_date() -> None:
    since = date(2026, 11, 2)
    assert latest_reviews(since, 3, date(2026, 12, 15), 2) == [since]
    assert latest_reviews(since, 3, date(2027, 1, 10), 2) == [date(2027, 1, 1), since]
    assert latest_reviews(None, 3, date(2027, 1, 10), 2) == [date(2027, 1, 1), date(2026, 10, 1)]
    assert latest_reviews(date(2027, 1, 1), 3, date(2027, 1, 10), 2) == [date(2027, 1, 1)]  # counted once


# --- the exit rule -----------------------------------------------------------------

def test_first_review_below_trend_stops_adds_and_announces_the_exit() -> None:
    checks, found = run(prices({"2026-09-01": 80.0}), date(2026, 12, 15))
    assert (checks[0].status, checks[0].reviews_below) == ("below trend", 1)
    assert found["theme_below_trend"].severity == "warning"
    assert "no adds" in found["theme_below_trend"].message and "2027-01-01" in found["theme_below_trend"].message


def test_second_review_below_trend_says_close() -> None:
    checks, found = run(prices({"2026-09-01": 80.0}), date(2027, 1, 10))
    assert checks[0].status == "close"
    assert found["theme_trend_exit"].severity == "breach"


def test_recovery_before_the_second_review_resets_the_count() -> None:
    checks, found = run(prices({"2026-09-01": 80.0, "2026-12-01": 105.0}), date(2027, 1, 10))
    assert (checks[0].status, checks[0].reviews_below) == ("above trend", 0)
    assert found == {}


def test_dip_between_reviews_is_only_a_warning() -> None:
    checks, found = run(prices({"2027-01-15": 80.0}), date(2027, 2, 10))
    assert checks[0].reviews_below == 0
    assert set(found) == {"theme_below_trend"} and "Close it" not in found["theme_below_trend"].message


def test_without_an_exit_rule_the_trend_never_closes_a_theme() -> None:
    _, found = run(prices({"2026-01-01": 80.0, "2026-09-01": 60.0}), date(2027, 1, 10),
                   make_ips(exit_after_reviews_below=None))
    assert set(found) == {"theme_below_trend"}


def test_extended_price_stops_adds() -> None:
    checks, found = run(prices({"2026-11-01": 140.0}), date(2026, 12, 15))
    assert checks[0].status == "extended" and found["theme_extended"].severity == "warning"


def test_missing_prices_are_reported_not_assumed() -> None:
    checks = assess_themes([theme()], make_ips(), pd.DataFrame(), date(2026, 12, 15))
    assert checks[0].status == "not checked"
    assert [f.rule for f in check_taa(checks, make_ips(), date(2026, 12, 15))] == ["theme_trend_unchecked"]


# --- the time limit ----------------------------------------------------------------

def test_theme_past_its_time_limit() -> None:
    flat = prices({})
    lot = theme(theme_since=None, purchase_date=date(2025, 6, 10))
    assert "theme_max_age" not in run(flat, date(2026, 12, 9), None, lot)[1]
    assert run(flat, date(2026, 12, 10), None, lot)[1]["theme_max_age"].severity == "breach"


def test_rewritten_thesis_restarts_the_clock_and_lots_are_grouped() -> None:
    old = theme(theme_since=None, purchase_date=date(2023, 1, 5))
    checks, found = run(prices({}), date(2026, 12, 15), None, old, theme(purchase_date=date(2024, 1, 5)))
    assert len(checks) == 1 and checks[0].since == date(2026, 11, 2)
    assert found == {}


def test_unknown_age_is_a_warning() -> None:
    _, found = run(prices({}), date(2026, 12, 15), None, theme(theme_since=None))
    assert found["theme_age_unchecked"].severity == "warning"


# --- scope and wiring --------------------------------------------------------------

def test_only_managed_themes_are_checked() -> None:
    others = [theme(role="satellite"), theme(account="company_pension")]
    assert assess_themes(others, make_ips(), prices({}), date(2026, 12, 15)) == []


@pytest.mark.parametrize("as_of", [date(2027, 1, 1), date(2027, 1, 10), date(2027, 3, 31)])
def test_requested_history_covers_every_review(as_of: date) -> None:
    ips = make_ips()
    closes = prices({"2026-01-01": 90.0, "2026-06-01": 70.0}).loc[pd.Timestamp(history_start(ips, as_of)):]
    checks, _ = run(closes, as_of, ips, theme(theme_since=date(2025, 12, 1)))
    assert checks[0].vs_average is not None and checks[0].reviews_below >= 1


def test_pipeline_reports_theme_findings_with_breaches_first() -> None:
    market = FakeProvider(quotes={THEME: Quote(80.0, "EUR")}, closes=prices({"2026-09-01": 80.0}))
    core = Holding(name="Core", account="brokerage", currency="EUR", manual_value=10_000, sleeve="eu_equity",
                   instrument_type="etf", role="core")
    a = run_analysis([theme(), core], make_ips(), market, as_of=date(2027, 1, 10), with_risk=False)
    severities = [f.severity for f in a.findings]
    assert "theme_trend_exit" in {f.rule for f in a.findings}
    assert severities == sorted(severities)  # "breach" < "warning"
    assert list(tables.themes_table(a)["Status"]) == ["Close"]
