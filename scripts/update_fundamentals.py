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


def _period_end(statements, year):
    """Fiscal period end date ('2026-01-25') of the statement column for `year`."""
    for records in statements.values():
        for r in records:
            if r["period"].startswith(str(year)):
                return r["period"]
    return None


def build_annual_summary(annual):
    this_year = datetime.now().year
    out = {}
    for year in range(this_year, this_year - YEARS_BACK, -1):
        row = summarize_period(annual, str(year))
        end = _period_end(annual, year)
        if end:
            row["_end"] = end     # lets non-calendar fiscal years be handled correctly
        out[str(year)] = row
    return out


def build_quarterly_summary(quarterly, limit=8):
    periods = sorted(
        {r["period"] for recs in quarterly.values() for r in recs},
        reverse=True,
    )[:limit]

    return [{"period": p, **summarize_period(quarterly, p)} for p in periods]


# ------------------------------------------------- TTM / year-to-date

FLOW_KEYS = ("revenue", "grossProfit", "operatingIncome", "netIncome",
             "operatingCash", "capex", "fcf")
STOCK_KEYS = ("assets", "liabilities", "equity")


QUARTER_ENDS = ("03-31", "06-30", "09-30", "12-31")


def fill_missing_quarters(quarterly_summary, annual_summary):
    """Yahoo often drops one quarter (typically Q3). For a calendar fiscal
    year with a full-year statement and the other three quarters present,
    the missing quarter's flows = full year - the three known quarters.
    Derived rows are flagged and balance-sheet items stay null."""
    by_period = {q["period"]: dict(q) for q in quarterly_summary}

    for year, fy in annual_summary.items():
        periods = [f"{year}-{e}" for e in QUARTER_ENDS]
        rows = [by_period.get(p) for p in periods]

        for k in FLOW_KEYS:
            if fy.get(k) is None:
                continue
            known = [(p, r[k]) for p, r in zip(periods, rows)
                     if r is not None and r.get(k) is not None]
            if len(known) != 3:
                continue
            missing = next(p for p in periods if p not in dict(known))
            row = by_period.setdefault(missing, {"period": missing,
                                                 **{x: None for x in MAPPINGS}, "fcf": None})
            row[k] = fy[k] - sum(v for _, v in known)
            row["derived"] = True
        # keep rows list in sync for the next key
        rows = [by_period.get(p) for p in periods]

    return sorted(by_period.values(), key=lambda r: r["period"], reverse=True)


def _months_apart(a, b):
    ya, ma = int(a[:4]), int(a[5:7])
    yb, mb = int(b[:4]), int(b[5:7])
    return (ya - yb) * 12 + (ma - mb)


def build_ttm(quarters):
    """Trailing twelve months from the 4 latest *consecutive* quarters.

    Flows (revenue, profit, cash flow) are summed; balance-sheet items are
    taken from the latest quarter. A flow is null unless all 4 quarters
    report it, so a partial sum is never presented as a full year.
    """
    qs = sorted(quarters, key=lambda r: r["period"], reverse=True)
    qs = [q for q in qs if any(q.get(k) is not None for k in FLOW_KEYS)]

    if len(qs) < 4:
        return None

    last4 = qs[:4]
    for newer, older in zip(last4, last4[1:]):
        if not 2 <= _months_apart(newer["period"], older["period"]) <= 4:
            return None

    row = {"period": "TTM", "endDate": last4[0]["period"],
           "startDate": last4[-1]["period"], "quarters": 4}

    for k in FLOW_KEYS:
        vals = [q.get(k) for q in last4]
        row[k] = sum(vals) if all(v is not None for v in vals) else None

    for k in STOCK_KEYS:
        row[k] = last4[0].get(k)

    return row


def build_ytd(quarters, year):
    """Sum of the reported quarters of `year` (e.g. 9M 2026)."""
    qs = sorted((q for q in quarters if q["period"].startswith(str(year))),
                key=lambda r: r["period"], reverse=True)

    if not qs:
        return None

    row = {"period": f"{year}-YTD", "endDate": qs[0]["period"], "quarters": len(qs)}

    for k in FLOW_KEYS:
        vals = [q.get(k) for q in qs]
        row[k] = sum(vals) if all(v is not None for v in vals) else None

    for k in STOCK_KEYS:
        row[k] = qs[0].get(k)

    return row


def _year_fraction(date):
    """'2026-09-30' -> 2026.75 so CAGR uses the real elapsed time."""
    return int(date[:4]) + (int(date[5:7]) - 12) / 12.0


# ------------------------------------------------------- derived metrics

def _series(summary, key):
    """[(year, value)] ascending, non-null only."""
    return sorted(
        (int(y), row[key])
        for y, row in summary.items()
        if row.get(key) is not None
    )


def cagr(points):
    """CAGR over the first/last positive points; None if not meaningful.
    Years may be fractional (a TTM point ending Sep-2026 is 2026.75)."""
    pos = [(y, v) for y, v in points if v > 0]

    if len(pos) < 2:
        return None

    (y0, v0), (y1, v1) = pos[0], pos[-1]

    if y1 - y0 < 0.99:
        return None

    return (v1 / v0) ** (1.0 / (y1 - y0)) - 1


def build_index_record(summary, ttm=None):
    """Valuation inputs. When a TTM row exists it is treated as the latest
    period (it includes the 2026 quarters), and the last *complete* fiscal
    year that it overlaps is kept only for growth history."""
    annual_years = sorted(
        int(y) for y, row in summary.items()
        if any(row.get(k) is not None for k in ("revenue", "netIncome", "assets"))
    )

    ends = [summary[str(y)].get("_end") for y in annual_years if summary[str(y)].get("_end")]

    if ends:
        use_ttm = bool(ttm) and ttm["endDate"] > max(ends)
    else:
        use_ttm = bool(ttm) and (
            not annual_years or ttm["endDate"] > f"{annual_years[-1]}-12-31"
            or ttm["endDate"][:4] > str(annual_years[-1])
        )

    def xpos(y):
        e = summary[str(y)].get("_end")
        return _year_fraction(e) if e else float(y)

    def series(key):
        pts = [(xpos(y), summary[str(y)][key]) for y in annual_years
               if summary[str(y)].get(key) is not None]
        if use_ttm and ttm.get(key) is not None:
            pts.append((_year_fraction(ttm["endDate"]), ttm[key]))
        return pts

    net = series("netIncome")
    rev = series("revenue")
    fcf = series("fcf")

    roes = []
    for y in annual_years:
        row = summary[str(y)]
        ni, eq = row.get("netIncome"), row.get("equity")
        if ni is not None and eq and eq > 0:
            roes.append(ni / eq)
    if use_ttm and ttm.get("netIncome") is not None and ttm.get("equity"):
        if ttm["equity"] > 0:
            roes.append(ttm["netIncome"] / ttm["equity"])
    roes = roes[-5:]

    latest = ttm if use_ttm else (summary.get(str(annual_years[-1])) if annual_years else {})

    leverage = None
    if latest and latest.get("assets") and latest.get("equity"):
        if latest["equity"] > 0:
            leverage = latest["assets"] / latest["equity"]

    recent_fcf = [v for _, v in fcf[-3:]]

    return {
        "latestYear": annual_years[-1] if annual_years else None,
        "latestPeriod": ttm["endDate"] if use_ttm else (
            f"{annual_years[-1]}-FY" if annual_years else None),
        "basis": "TTM" if use_ttm else "FY",
        "yearsAvailable": len(annual_years),
        "netIncomeGrowth": cagr(net),
        "revenueGrowth": cagr(rev),
        "roeAvg": sum(roes) / len(roes) if roes else None,
        "roeMin": min(roes) if roes else None,
        "roeCount": len(roes),
        "fcfAvg3": sum(recent_fcf) / len(recent_fcf) if recent_fcf else None,
        "leverage": leverage,
        "netIncomeLatest": latest.get("netIncome") if latest else None,
        "netIncomeTTM": ttm.get("netIncome") if ttm else None,
        "netIncomeFY": (summary.get(str(annual_years[-1])) or {}).get("netIncome") if annual_years else None,
        "revenueTTM": ttm.get("revenue") if ttm else None,
        "fcfTTM": ttm.get("fcf") if ttm else None,
    }


# --------------------------------------------------------------- writing

def write_json(path, data, compact=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)

    with open(path, "w", encoding="utf-8") as f:
        if compact:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        else:
            json.dump(data, f, ensure_ascii=False, indent=1)


def build_stock_payload(code, annual, quarterly, fill_quarters=True):
    annual_summary = build_annual_summary(annual)
    quarterly_summary = build_quarterly_summary(quarterly)
    return payload_from_summaries(code, annual_summary, quarterly_summary, fill_quarters)


def payload_from_summaries(code, annual_summary, quarterly_summary, fill_quarters=True):
    # Deriving a missing quarter assumes the fiscal year equals the calendar year.
    if fill_quarters:
        quarterly_summary = fill_missing_quarters(quarterly_summary, annual_summary)
    ttm = build_ttm(quarterly_summary)
    this_year = datetime.now().year

    # A fiscal year that has not closed yet has no annual statement; drop the
    # empty placeholder so it is not mistaken for "no data".
    annual_summary = {y: r for y, r in annual_summary.items()
                      if any(r.get(k) is not None for k in MAPPINGS)}

    return {
        "symbol": code,
        "annual_summary": annual_summary,
        "quarterly_summary": quarterly_summary,
        "ttm": ttm,
        "ytd": build_ytd(quarterly_summary, this_year),
        "metrics": build_index_record(annual_summary, ttm),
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


HISTORY_PERIOD = "2y"   # 200-day average needs ~1 year of warm-up before the chart window


def get_history(ticker, period=HISTORY_PERIOD):
    """Daily OHLCV: d (dates), c (close), h (high), l (low), v (volume)."""
    try:
        df = ticker.history(period=period, interval="1d", auto_adjust=False)
        df = df.dropna(subset=["Close"])

        if df.empty:
            return None

        def col(name, digits=2):
            if name not in df:
                return None
            out = []
            for v in df[name]:
                n = clean(v)
                out.append(None if n is None else (round(n, digits) if digits else int(n)))
            return out if any(x is not None for x in out) else None

        data = {"d": [i.strftime("%Y-%m-%d") for i in df.index], "c": col("Close")}
        for key, name, digits in (("h", "High", 2), ("l", "Low", 2), ("v", "Volume", 0)):
            values = col(name, digits)
            if values:
                data[key] = values

        # Fill a missing high/low with the close so the arrays stay aligned.
        for key in ("h", "l"):
            if key in data:
                data[key] = [x if x is not None else c for x, c in zip(data[key], data["c"])]

        return data

    except Exception as error:
        print(f"  history error: {error}")
        return None


def main():
    import yfinance as yf

    symbols = load_symbols()
    print(f"Total symbols found: {len(symbols)}")

    index = {}
    available = 0
    with_ttm = 0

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
            if payload.get("ttm"):
                with_ttm += 1

            history = get_history(ticker)
            if history:
                write_json(f"{HISTORY_DIR}/{code}.json", history, compact=True)

        except Exception as error:
            print(f"  failed: {error}")
            index[code] = None

        time.sleep(0.5)

    try:
        tasi = get_history(yf.Ticker("^TASI.SR"))
        if tasi:
            write_json(f"{HISTORY_DIR}/TASI.json", tasi, compact=True)
            print(f"TASI history: {len(tasi['d'])} days")
    except Exception as error:
        print(f"TASI history failed: {error}")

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
                "withTTM": with_ttm,
            },
            "stocks": index,
        },
    )

    print(f"Done. available={available}/{len(symbols)}")


if __name__ == "__main__":
    main()
