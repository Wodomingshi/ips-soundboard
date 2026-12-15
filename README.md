# IPS Checker

Review a portfolio against its own Investment Policy Statement (IPS): allocation drift, rule breaches, concentration and risk, with a written analysis.

> **Status:** all planned MVP modules are in place: IPS and holdings schemas, valuation / allocation / limits engine (including exclusions), market data (Yahoo), risk analyser, quarterly new-money plan, Streamlit dashboard, and three LLM steps (IPS extraction, holdings classification, written report) whose output is checked by code. The LLM steps still need a first live evaluation.

## What it does (target MVP)

```
IPS (Markdown / PDF) ──► [LLM extraction] ──► ips.yaml (validated)
                                                   │
holdings.csv ──► [LLM-assisted classification] ──► │
                                                   ▼
                              deterministic engine (Python, tested)
                       prices · FX · weights · drift vs SAA · limits ·
                       risk (volatility, drawdown, VaR/CVaR, risk contribution) ·
                       theme trend exit · new-money plan (where to invest new savings)
                                                   │
                                                   ▼
                       [LLM narrative, from computed facts only] ──► report
```

## Design principles

1. **The LLM never does the maths.** Every number in a report comes from the deterministic engine. The LLM is used only to (a) extract structured rules from a free-text IPS, (b) suggest holding classifications for the user to confirm, and (c) write commentary from computed results.
2. **Everything an LLM produces is validated** against a pydantic schema before use.
3. **The IPS is the source of truth.** The tool reports against the investor's own rules; it does not supply its own.
4. **No hardcoded tickers or weights.** All investor-specific inputs live in config files.

## Repository layout

```
src/ips_soundboard/
  schemas/ips.py        # IPS schema: SAA, limits, TAA rules, liquidity, rebalancing
examples/
  sample_investor_eur/  # synthetic investor used in tests and demos
private/                # your own IPS and holdings (git-ignored, never committed)
tests/
docs/architecture.md
```

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
streamlit run app/dashboard.py     # dashboard; pick "Demo: sample investor" in the sidebar
```

Validate an IPS config:

```python
from ips_soundboard.schemas.ips import load_ips
ips = load_ips("examples/sample_investor_eur/ips.yaml")
print(ips.saa)
```

Fetch live prices and FX for a holdings file (needs internet; cached per day in `data/cache/`):

```bash
python -m ips_soundboard.marketdata examples/sample_investor_eur/holdings.csv --base EUR
```

Risk report (volatility, drawdown, historical VaR/CVaR, risk contribution, FX exposure, stress tests):

```bash
python -m ips_soundboard.risk examples/sample_investor_eur/holdings.csv examples/sample_investor_eur/ips.yaml
```

Where to invest new savings (cash reserve first, then the SAA sleeves furthest below target; buys only):

```bash
python -m ips_soundboard.contribute examples/sample_investor_eur/holdings.csv examples/sample_investor_eur/ips.yaml --amount 9000
```

### Start from a short list of holdings

You don't have to write the full holdings file by hand. A list with a ticker and a quantity per row is enough:

```csv
ticker,quantity,purchase_date
ROG.SW,10,2024-02-01
AMS:IMEU,900,
```

```bash
python -m ips_soundboard.prepare my_list.csv --account brokerage
```

- Name and currency come from Yahoo; rows without an account get `--account` (default `main`, which must match your IPS scope).
- Tickers can be Yahoo style (`ROG.SW`, `MU`) or `EXCHANGE:SYMBOL` (`SWX:NESN`). Assets without a price (property, private funds) need a `name` and a `manual_value`, plus `--currency` if the row has none.
- Your values are never changed. A different official name is listed as a suggestion (`--official-names` uses it); a currency that contradicts the price feed is flagged, not fixed.
- Rows that can't be completed are listed under "Needs your input" and kept in the file. Fix them in `my_list.prepared.csv` (git-ignored) and run the command again on that file.
- Common headers are understood (`symbol`, `shares`, `qty`, `date`, …); other columns are left out with a note. `purchase_date` and `purchase_price` are optional, but without a date the value chart treats the holding as held from the start.
- Add `--classify ips.yaml` to let Claude suggest sleeves, roles and types straight after (see below).

### Check your themes against your exit rules

For holdings with the role `theme`, the Compliance tab checks the trend and the time limit your IPS sets:

```yaml
taa:
  trend:
    lookback_months: 10           # last month-end price vs the average of the last 10
    max_extension_above: 0.15     # further above than this: no adds
    exit_after_reviews_below: 2   # below at 2 reviews in a row: close. Leave out for no trend exit
  max_age_months: 18              # then rewrite the thesis or close
```

- Reviews fall on the first day of each review period (quarterly: 1 January, 1 April, ...). The day the theme started counts as its first review. Past reviews are recomputed from prices, so there is nothing to record.
- Put the date you last wrote the thesis in the optional holdings column `theme_since`. Without it, the first `purchase_date` is used.
- Prices are in the fund's own currency and adjusted for dividends.
- Not covered: sleeve tilts, valuation, and contrarian exceptions to the trend exit.

### Extract an IPS document with Claude

**In the app:** pick "Upload files", add your holdings and your IPS document (txt, md or pdf) instead of an `ips.yaml`, and click **Read my IPS with Claude**. You see every value with the sentence it came from, the settings your document doesn't state, and the draft settings to edit (checked as you type, including whether the sleeve names match your holdings). Then **Use this IPS**, or download it as `ips.yaml`. Needs `ANTHROPIC_API_KEY` in the environment or the app's secrets ([docs/deploy.md](docs/deploy.md)); Haiku by default.

**On the command line:**

Turns a free-text IPS (Markdown, text or PDF) into a **draft** `ips.yaml` plus a review report. Install with `pip install -e ".[llm]"` and set `ANTHROPIC_API_KEY` (a Codespaces secret, or a git-ignored `.env` file).

```bash
python -m ips_soundboard.extract examples/sample_investor_eur/IPS.md --compare examples/sample_investor_eur/ips.yaml
```

Choose the model with `--model` or the `IPS_SOUNDBOARD_MODEL` environment variable (default: Sonnet). `pytest` never calls the API unless you opt in with `RUN_LIVE_TESTS=1 pytest`.

The model only reads; code checks everything it returns:
- values are copied as written ("25%") and converted by code, never by the model;
- every value carries a verbatim quote, and the quote must appear in the document;
- every number must appear in its own quote;
- the result must pass the IPS schema, with one automatic retry that sends the errors back;
- settings the document does not state are listed, never guessed.

`--compare` diffs the draft against a hand-written config: the sample investor doubles as a benchmark. The draft (`ips.draft.yaml`, git-ignored) is for you to review before renaming it to `ips.yaml`. Running it on your own IPS sends the document to the Anthropic API.

### Classify holdings with Claude

Suggests instrument type, sleeve, role, flags, issuer and industry for each holding, and audits the values already in your file:

```bash
python -m ips_soundboard.classify examples/sample_investor_eur/holdings.csv examples/sample_investor_eur/ips.yaml
```

- The model can only choose from fixed lists: your IPS's sleeves, the schema's types and roles, and the industry vocabulary in `src/ips_soundboard/schemas/industries.yaml` (which IPS exclusions use too).
- Blanks are filled only when the model is confident; your existing values are never changed (a different opinion is reported instead).
- Only names, tickers and currencies are sent to the API: no quantities or values.
- Output: `holdings.suggested.csv` (git-ignored) and a report, including the exclusion check run on the suggestions.

The exclusion check itself is deterministic: a directly held stock or bond whose issuer or industry the IPS excludes is a breach, whether the columns were filled by hand or by the classifier.

### Written review with Claude

```bash
python -m ips_soundboard.report examples/sample_investor_eur/holdings.csv examples/sample_investor_eur/ips.yaml --amount 9000
```

1. The engine computes everything (allocation, rule findings, risk, stress tests, optionally a new-money plan) into a JSON of **facts**, with every number already formatted ("37.3%", "116,500 EUR").
2. Claude writes the narrative from those facts only: no market views, no causes beyond the scenario labels, no advice beyond what the IPS findings say.
3. **Number check:** every number in the text must appear in the facts (percentages against percentages). Sentences that fail are sent back once; any still failing are removed and listed at the end of the report.
4. Tables are written by code from the same facts.

Output: `reports/out/review-<date>.md` plus the `.facts.json` it used (both git-ignored). Only computed results are sent to the API, not the holdings file. Limitation: the check proves a number exists in the facts, not that a sentence attaches it to the right thing; the tables next to the text make that easy to verify.

### Your own private copy online (for your phone)

See [docs/deploy.md](docs/deploy.md): Streamlit Community Cloud, restricted to your email. Holdings can be read live from a private Google Sheet, or stored with your IPS as the app's secrets (`python tools/make_secrets.py private` prepares them).

### Checking the layout on desktop and phone

```bash
streamlit run tools/offline_dashboard.py --server.port 8599 --server.headless true &
python tools/screenshots.py --url http://localhost:8599 --out screenshots
```

Runs the dashboard offline on the fictional investor (the `private/` option is hidden), screenshots every tab at desktop and phone size into `screenshots/` (git-ignored), and exits with an error if any tab is wider than a phone screen.

Tickers use the `EXCHANGE:SYMBOL` format (e.g. `SWX:NESN`, `NYSEARCA:VPU`). Exchange codes are mapped to provider symbols in `src/ips_soundboard/marketdata/exchanges.yaml`.

## Disclaimer

This is an educational and analytical tool. It compares a portfolio with rules the user has written themselves. It is **not investment, tax or legal advice**, and nothing it produces is a recommendation to buy or sell any security. The new-money plan only applies the user's own IPS rules (targets, minimum trade, sleeve cap) as arithmetic; it does not judge any instrument. All sample investors in this repository are fictional.
