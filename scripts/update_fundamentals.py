"""Weekly fundamentals + price history update (Yahoo Finance).

Outputs (all small, lazy-loaded by the dashboard):
  data/fundamentals/<symbol>.json  annual + quarterly summaries for one stock
  data/fundamentals_index.json     compact per-stock metrics used for valuation
  data/history/<symbol>.json       ~1 year of daily closes

Missing values are null, never zero.
"""

import json
import math
import os
import time
from datetime import datetime, timezone

MARKET_FILE = "data/market.json"
FUND_DIR = "data/fundamentals"
INDEX_FILE = "data/fundamentals_index.json"
HISTORY_DIR = "data/history"

YEARS_BACK = 5

MAPPINGS = {
    "revenue": ["Total Revenue", "Operating Revenue"],
    "grossProfit": ["Gross Profit"],
    "operatingIncome": ["Operating Income", "Total Operating Income As Reported"],
    "netIncome": [
        "Net Income",
        "Net Income Common Stockholders",
        "Net Income From Continuing Operations",
    ],
    "assets": ["Total Assets"],
    "liabilities": [
        "Total Liabilities Net Minority Interest",
        "Total Liabilities",
    ],
    "equity": [
        "Stockholders Equity",
        "Total Equity Gross Minority Interest",
        "Common Stock Equity",
    ],
    "operatingCash": [
        "Operating Cash Flow",
        "Cash Flow From Continuing Operating Activities",
    ],
    "capex": ["Capital Expenditure", "Capital Expenditures"],
}

SOURCE_OF = {
    "revenue": "income_statement",
    "grossProfit": "income_statement",
    "operatingIncome": "income_statement",
    "netIncome": "income_statement",
    "assets": "balance_sheet",
    "liabilities": "balance_sheet",
    "equity": "balance_sheet",
    "operatingCash": "cash_flow",
    "capex": "cash_flow",
}


# ---------------------------------------------------------------- helpers

def clean(value):
    try:
        if value is None:
            return None
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def load_symbols():
    with open(MARKET_FILE, "r", encoding="utf-8") as f:
        market = json.load(f)

    symbols = set()

    for stock in market.get("stocks", []):
        code = stock.get("symbol") or stock.get("code") or stock.get("ticker")

        if code:
            code = str(code).strip().upper()
            if code.endswith(".SR"):
                code = code[:-3]
            if code.isdigit():
                symbols.add(code)

    return sorted(symbols)


def dataframe_to_records(df):
    if df is None or df.empty:
        return []

    records = []

    for column in df.columns:
        values = {}

        for index, value in df[column].items():
            number = clean(value)
            if number is not None:
                values[str(index)] = number

        if values:
            records.append({"period": str(column)[:10], "values": values})

    return records


def find_value(records, period_prefix, aliases):
    for record in records:
        if not record["period"].startswith(period_prefix):
            continue
        for alias in aliases:
            if alias in record["values"]:
                return record["values"][alias]
    return None


def summarize_period(statements, period_prefix):
    """One period (a year like '2025' or a date like '2025-09-30')."""
    row = {}

    for key, aliases in MAPPINGS.items():
        row[key] = find_value(statements[SOURCE_OF[key]], period_prefix, aliases)

    ocf, capex = row["operatingCash"], row["capex"]

    # Yahoo reports capital expenditure as a negative number.
    row["fcf"] = ocf + capex if ocf is not None and capex is not None else None

    return row


def build_annual_summary(annual):
    this_year = datetime.now().year
    return {
        str(year): summarize_period(annual, str(year))
        for year in range(this_year, this_year - YEARS_BACK, -1)
    }


def build_quarterly_summary(quarterly, limit=6):
    periods = sorted(
        {r["period"] for recs in quarterly.values() for r in recs},
        reverse=True,
    )[:limit]

    return [{"period": p, **summarize_period(quarterly, p)} for p in periods]


# ------------------------------------------------------- derived metrics

def _series(summary, key):
    """[(year, value)] ascending, non-null only."""
    return sorted(
        (int(y), row[key])
        for y, row in summary.items()
        if row.get(key) is not None
    )


def cagr(points):
    """CAGR over the first/last positive points; None if not meaningful."""
    pos = [(y, v) for y, v in points if v > 0]

    if len(pos) < 2:
        return None

    (y0, v0), (y1, v1) = pos[0], pos[-1]

    if y1 <= y0:
        return None

    return (v1 / v0) ** (1.0 / (y1 - y0)) - 1


def build_index_record(summary):
    net = _series(summary, "netIncome")
    rev = _series(summary, "revenue")
    fcf = _series(summary, "fcf")

    roes = []
    for y, row in summary.items():
        ni, eq = row.get("netIncome"), row.get("equity")
        if ni is not None and eq and eq > 0:
            roes.append(ni / eq)

    latest_years = sorted(
        int(y) for y, row in summary.items()
        if any(row.get(k) is not None for k in ("revenue", "netIncome", "assets"))
    )

    latest = summary.get(str(latest_years[-1])) if latest_years else {}

    leverage = None
    if latest and latest.get("assets") and latest.get("equity"):
        if latest["equity"] > 0:
            leverage = latest["assets"] / latest["equity"]

    recent_fcf = [v for _, v in fcf[-3:]]

    return {
        "latestYear": latest_years[-1] if latest_years else None,
        "yearsAvailable": len(latest_years),
        "netIncomeGrowth": cagr(net),
        "revenueGrowth": cagr(rev),
        "roeAvg": sum(roes) / len(roes) if roes else None,
        "fcfAvg3": sum(recent_fcf) / len(recent_fcf) if recent_fcf else None,
        "leverage": leverage,
        "netIncomeLatest": latest.get("netIncome") if latest else None,
    }


# --------------------------------------------------------------- writing

def write_json(path, data, compact=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)

    with open(path, "w", encoding="utf-8") as f:
        if compact:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        else:
            json.dump(data, f, ensure_ascii=False, indent=1)


def build_stock_payload(code, annual, quarterly):
    annual_summary = build_annual_summary(annual)

    return {
        "symbol": code,
        "annual_summary": annual_summary,
        "quarterly_summary": build_quarterly_summary(quarterly),
        "metrics": build_index_record(annual_summary),
    }


# ----------------------------------------------------------------- yahoo

def get_statements(ticker):
    getters = {
        "income_statement": ("income_stmt", "quarterly_income_stmt"),
        "balance_sheet": ("balance_sheet", "quarterly_balance_sheet"),
        "cash_flow": ("cashflow", "quarterly_cashflow"),
    }

    annual, quarterly = {}, {}

    for key, (a_attr, q_attr) in getters.items():
        for target, attr in ((annual, a_attr), (quarterly, q_attr)):
            try:
                target[key] = dataframe_to_records(getattr(ticker, attr))
            except Exception as error:
                print(f"  {attr} error: {error}")
                target[key] = []

    return annual, quarterly


def get_history(ticker):
    try:
        df = ticker.history(period="1y", interval="1d", auto_adjust=False)
        df = df.dropna(subset=["Close"])

        if df.empty:
            return None

        return {
            "d": [i.strftime("%Y-%m-%d") for i in df.index],
            "c": [round(float(v), 2) for v in df["Close"]],
        }

    except Exception as error:
        print(f"  history error: {error}")
        return None


def main():
    import yfinance as yf

    symbols = load_symbols()
    print(f"Total symbols found: {len(symbols)}")

    index = {}
    available = 0

    for n, code in enumerate(symbols, start=1):
        print(f"[{n}/{len(symbols)}] {code}")

        try:
            ticker = yf.Ticker(code + ".SR")

            annual, quarterly = get_statements(ticker)
            payload = build_stock_payload(code, annual, quarterly)

            has_data = any(annual.values()) or any(quarterly.values())
            payload["available"] = has_data

            write_json(f"{FUND_DIR}/{code}.json", payload)
            index[code] = payload["metrics"] if has_data else None

            if has_data:
                available += 1

            history = get_history(ticker)
            if history:
                write_json(f"{HISTORY_DIR}/{code}.json", history, compact=True)

        except Exception as error:
            print(f"  failed: {error}")
            index[code] = None

        time.sleep(0.5)

    write_json(
        INDEX_FILE,
        {
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "source": "Yahoo Finance",
            "coverage_note": (
                "Availability depends on Yahoo Finance coverage. "
                "Missing values are null, not zero."
            ),
            "statistics": {
                "total": len(symbols),
                "available": available,
                "unavailable": len(symbols) - available,
            },
            "stocks": index,
        },
    )

    print(f"Done. available={available}/{len(symbols)}")


if __name__ == "__main__":
    main()
