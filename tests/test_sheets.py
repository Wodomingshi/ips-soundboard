import csv
import json
from pathlib import Path

import pytest

from ips_soundboard.dashboard import sheets
from ips_soundboard.dashboard.providers import set_provider
from ips_soundboard.holdings import parse_holdings
from test_dashboard import SAMPLE_DIR, sample_market

ROOT = Path(__file__).resolve().parents[1]
LINK = "https://docs.google.com/spreadsheets/d/abc_DEF-1234567890abcdef/edit?gid=0#gid=0"
KEY = json.dumps({"client_email": "reader@example.iam.gserviceaccount.com", "private_key": "TOP-SECRET"})


@pytest.fixture
def google():
    """Set what Google answers; records the requests."""
    calls = []

    def answer(status: int, body) -> list:
        def fetch(url, parameters, key):
            calls.append((url, dict(parameters)))
            return status, body
        sheets.set_fetch(fetch)
        return calls
    yield answer
    sheets.set_fetch(None)


def sample_rows() -> list[list]:
    """The sample holdings as Google returns them: numbers as numbers, no empty cells at the end."""
    with (SAMPLE_DIR / "holdings.csv").open(encoding="utf-8") as handle:
        rows = [list(row) for row in csv.reader(handle)]
    quantity = rows[0].index("quantity")
    for row in rows[1:]:
        if row[quantity]:
            row[quantity] = int(row[quantity])
        while row[-1] == "":
            row.pop()
    return rows


def test_sheet_gives_the_same_holdings_as_the_csv(google) -> None:
    calls = google(200, {"values": sample_rows()})
    text = sheets.read_sheet(LINK, "App", KEY)
    assert parse_holdings(text) == parse_holdings((SAMPLE_DIR / "holdings.csv").read_text(encoding="utf-8"))
    url, parameters = calls[0]
    assert "/abc_DEF-1234567890abcdef/values/" in url and url.endswith("%27App%27")
    assert parameters == {"valueRenderOption": "UNFORMATTED_VALUE"}


def test_names_with_commas_and_quotes_survive() -> None:
    text = sheets.to_csv([["name", "account", "currency", "manual_value", "ticker"], ['A "B", C', "main", "EUR", 1.5]])
    assert parse_holdings(text)[0].name == 'A "B", C'


@pytest.mark.parametrize(("status", "body", "expected"), [
    (403, {"error": {"status": "PERMISSION_DENIED"}}, "reader@example.iam.gserviceaccount.com"),
    (403, {"error": {"details": [{"reason": "SERVICE_DISABLED"}]}}, "not enabled"),
    (404, {}, "no sheet was found"),
    (400, {}, "no tab called 'App'"),
    (500, {}, "error 500"),
    (200, {}, "is empty"),
])
def test_errors_say_what_to_fix(google, status, body, expected) -> None:
    google(status, body)
    with pytest.raises(sheets.SheetError, match=expected):
        sheets.read_sheet(LINK, "App", KEY)


def test_bad_settings_are_explained() -> None:
    with pytest.raises(sheets.SheetError, match="not a Google Sheets link"):
        sheets.sheet_id("https://example.com")
    for key in ("", "{}", "not json", "[]"):
        with pytest.raises(sheets.SheetError, match="not a service account key"):
            sheets.account_email(key)


def test_the_key_never_reaches_an_error_message() -> None:
    with pytest.raises(sheets.SheetError) as caught:  # the real Google client rejects this key offline
        sheets.read_sheet(LINK, "App", KEY)
    assert "TOP-SECRET" not in str(caught.value) and "refused the service account key" in str(caught.value)


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_app_reads_the_sheet_reloads_it_and_never_shows_old_holdings(google) -> None:
    streamlit_testing = pytest.importorskip("streamlit.testing.v1")
    calls = google(200, {"values": sample_rows()})
    set_provider(sample_market())
    try:
        at = streamlit_testing.AppTest.from_file(str(ROOT / "app" / "dashboard.py"), default_timeout=60)
        at.secrets["holdings_sheet"] = LINK
        at.secrets["google_service_account"] = KEY
        at.secrets["holdings_csv"] = "old holdings that must not be used"
        at.secrets["ips_yaml"] = (SAMPLE_DIR / "ips.yaml").read_text(encoding="utf-8")
        at.run()
        assert not at.exception, at.exception
        assert at.sidebar.radio[0].value == "My portfolio"
        assert any("116,500 EUR" in m.value for m in at.markdown)
        at.run()
        assert len(calls) == 1  # cached between reruns
        google(403, {})
        at.sidebar.button[0].click().run()
        assert "not shared with the app" in at.error[0].value
        assert not any("116,500 EUR" in m.value for m in at.markdown)
    finally:
        set_provider(None)
