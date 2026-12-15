"""Read the holdings table from one private Google Sheet, with a read-only service account.

The sheet's owner shares it (view only) with the service account's email address. The account's key
and the sheet's link live in the app's secrets. The values become CSV text, so they go through
exactly the same validation as an uploaded file. One sheet per deployment, chosen by its owner:
never let visitors enter a link, because the account can open every sheet shared with it.
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any
from urllib.parse import quote

SHEET, TAB, ACCOUNT = "holdings_sheet", "holdings_tab", "google_service_account"  # secret names
DEFAULT_TAB = "App"
SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
TIMEOUT_SECONDS = 30

Fetch = Callable[[str, Mapping[str, str], str], tuple[int, Any]]  # (url, parameters, key) -> (status, JSON body)
_override: Fetch | None = None


class SheetError(Exception):
    """The sheet could not be read. The message says what to fix and never contains the key."""


def set_fetch(fetch: Fetch | None) -> None:
    """Use `fetch` instead of Google (None restores the default). For tests."""
    global _override
    _override = fetch


def is_configured(secrets: Mapping[str, Any]) -> bool:
    return bool(secrets.get(SHEET))


def read_sheet(link: str, tab: str, key: str) -> str:
    """The tab's contents as CSV text. `key` is the service account's JSON key file, as text."""
    email = account_email(key)
    # Unformatted: 4000 rather than "4,000.00", whatever the cell's number format.
    url = f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id(link)}/values/{quote(_tab_range(tab), safe='')}"
    try:
        status, body = (_override or _google_fetch)(url, {"valueRenderOption": "UNFORMATTED_VALUE"}, key)
    except Exception as error:  # network and sign-in errors come in many types; show the type only
        raise SheetError(f"Google could not be reached or refused the service account key "
                         f"({type(error).__name__})") from None
    if status != 200:
        raise SheetError(_explain(status, body, tab, email))
    rows = body.get("values", [])
    if not rows:
        raise SheetError(f"the tab '{tab}' is empty")
    return to_csv(rows)


def to_csv(rows: Sequence[Sequence[Any]]) -> str:
    """Google leaves out empty cells at the end of a row; pad them so every row has all columns."""
    width = len(rows[0])
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    for row in rows:
        writer.writerow([*row, *[""] * (width - len(row))])
    return out.getvalue()


def sheet_id(link: str) -> str:
    """The id inside a sheet's link, or the id itself."""
    match = re.search(r"/spreadsheets/d/([\w-]+)", link) or re.fullmatch(r"\s*([\w-]{20,})\s*", link)
    if match is None:
        raise SheetError(f"{SHEET} is not a Google Sheets link")
    return match.group(1)


def account_email(key: str) -> str:
    try:
        return str(json.loads(key)["client_email"])
    except (ValueError, KeyError, TypeError):
        raise SheetError(f"{ACCOUNT} is not a service account key: paste the whole JSON file between "
                         f"''' and '''") from None


def _tab_range(tab: str) -> str:
    return "'" + tab.replace("'", "''") + "'"


def _explain(status: int, body: Any, tab: str, email: str) -> str:
    text = json.dumps(body)
    if "SERVICE_DISABLED" in text:
        return "the Google Sheets API is not enabled in the service account's Google Cloud project"
    if status == 403:
        return f"the sheet is not shared with the app: share it, view only, with {email}"
    if status == 404:
        return f"no sheet was found at the link in {SHEET}"
    if status == 400:
        return f"the sheet has no tab called '{tab}', or the file is not a Google Sheet"
    return f"Google answered with error {status}"


def _google_fetch(url: str, parameters: Mapping[str, str], key: str) -> tuple[int, Any]:
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials

    session = AuthorizedSession(Credentials.from_service_account_info(json.loads(key), scopes=[SCOPE]))
    response = session.get(url, params=parameters, timeout=TIMEOUT_SECONDS)
    try:
        return response.status_code, response.json()
    except ValueError:
        return response.status_code, {}
