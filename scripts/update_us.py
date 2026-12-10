"""US mega-cap dashboard data (Yahoo Finance): market snapshot, fundamentals,
2-year OHLCV history and the S&P 500 benchmark, for US companies whose market
capitalisation is at or above MIN_MARKET_CAP.

Outputs (all under data/us/):
  market.json                 snapshot of the included companies
  fundamentals/<sym>.json     annual / quarterly / TTM summaries
  fundamentals_index.json     compact valuation metrics
  history/<sym>.json          2y daily OHLCV
  history/SPX.json            S&P 500 daily history (benchmark)

The universe is CANDIDATES filtered by live market cap, so a company enters or
leaves automatically when it crosses the threshold. Foreign-domiciled ADRs
(TSM, ASML, ...) are intentionally not candidates.
"""

import json
import math
import os
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import update_fundamentals as uf  # noqa: E402

OUT = "data/us"
MIN_MARKET_CAP = 100e9
HYSTERESIS = 0.05          # a current member stays until it falls 5% below the threshold

# US-listed American companies from roughly $70B up (headroom below the $100B
# threshold). Add a ticker here to have it considered; the live market-cap
# filter decides inclusion. Foreign-domiciled ADRs are intentionally left out.
CANDIDATES = [
    "NVDA", "GOOGL", "AAPL", "MSFT", "AMZN", "AVGO", "META", "TSLA", "WMT",
    "BRK-B", "JPM", "LLY", "XOM", "V", "MU", "AMD", "JNJ", "INTC",
    "ORCL", "COST", "MA", "CAT", "NFLX", "CVX", "BAC", "ABBV", "CSCO",
    "PG", "KO", "UNH", "PLTR", "HD", "LRCX", "AMAT", "GE", "MS",
    "GEV", "GS", "MRK", "PM", "TXN", "WFC", "RTX", "LIN", "KLAC",
    "AXP", "C", "ANET", "IBM", "PEP", "TMUS", "MCD", "NEE", "VZ",
    "ADI", "QCOM", "AMGN", "DIS", "T", "APH", "BA", "TMO", "BLK",
    "TJX", "ETN", "GILD", "ISRG", "SNDK", "UNP", "DE", "SCHW", "ABT",
    "BX", "WELL", "COP", "UBER", "PFE", "STX", "APP", "WDC", "PANW",
    "MRVL", "CRM", "GLW", "DELL", "HON", "PLD", "LOW", "BKNG", "SPGI",
    "CB", "DHR", "VRT", "BMY", "MO", "COF", "SYK", "SBUX", "LMT",
    "NEM", "PGR", "PH", "CRWD", "CEG", "ACN", "PWR", "SO", "TT",
    "VRTX", "INTU", "EQIX", "CVS", "CME", "MDT", "DUK", "MCK", "ADBE",
    "HWM", "HCA", "CMCSA", "FDX", "MAR", "WM", "WMB", "GD", "KKR",
    "CMI", "SNPS", "UPS", "BK", "NOW", "CDNS", "PNC", "ICE", "JCI",
    "USB", "CVNA", "BSX", "ADP", "AMT", "SLB", "CSX", "ABNB", "ORLY",
    "FCX", "NOC", "ELV", "MCO", "BE", "MPWR", "EMR", "MDLZ", "SHW",
    "SPG", "CI", "MMM", "VLO", "MNST", "EOG", "CIEN", "AEP", "ITW",
    "APO", "NXPI", "HLT", "ECL", "DASH", "ROST", "KMI", "MPC", "MSI",
    "NET", "REGN", "PSX", "DLR", "NSC", "RCL", "CTAS", "GM", "BKR",
    "CL", "APD", "AON", "NKE", "HOOD", "TDG", "TRV", "SPCX", "SOMN",
]

# Industries valued on book value / dividends rather than free cash flow.
FINANCIAL_INDUSTRIES = ("Banks", "Insurance", "Capital Markets", "Asset Management", "Mortgage")


def clean(value):
    try:
        if value is None:
            return None
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def valuation_type(industry):
    text = industry or ""
    return "financial" if any(k in text for k in FINANCIAL_INDUSTRIES) else "operating"


def build_record(symbol, info, hist):
    closes, volumes = hist["c"], hist.get("v") or []
    price, previous = closes[-1], closes[-2] if len(closes) > 1 else None
    change = price - previous if previous else None
    market_cap = clean(info.get("marketCap"))

    # Multi-class companies (GOOGL, BRK-B, META...) report share counts per class,
    # so the implied total share count (market cap / price) is the consistent one.
    implied_shares = market_cap / price if market_cap and price else clean(info.get("sharesOutstanding"))

    industry = info.get("industry")
    return {
        "symbol": symbol,
        "yahoo_symbol": symbol,
        "name": info.get("shortName") or info.get("longName") or symbol,
        "name_en": info.get("longName") or info.get("shortName") or symbol,
        "sector": info.get("sector"),
        "industry": industry,
        "valuationType": valuation_type(industry),
        "price": round(price, 2),
        "previous": round(previous, 2) if previous else None,
        "change": round(change, 2) if change is not None else None,
        "changePct": round(change / previous * 100, 2) if change is not None and previous else None,
        "volume": clean(volumes[-1]) if volumes else None,
        "marketCap": market_cap,
        "sharesOutstanding": implied_shares,
        "eps": clean(info.get("trailingEps")),
        "pe": clean(info.get("trailingPE")),
        "pb": clean(info.get("priceToBook")),
        "bookValue": clean(info.get("bookValue")),
        "roe": clean(info.get("returnOnEquity")),
        "roa": clean(info.get("returnOnAssets")),
        "dividendYield": clean(info.get("dividendYield")),
        "payoutRatio": clean(info.get("payoutRatio")),
        "forwardEps": clean(info.get("forwardEps")),
        "targetMeanPrice": clean(info.get("targetMeanPrice")),
        "analystCount": clean(info.get("numberOfAnalystOpinions")),
        "beta": clean(info.get("beta")),
        "fiftyTwoWeekHigh": clean(info.get("fiftyTwoWeekHigh")),
        "fiftyTwoWeekLow": clean(info.get("fiftyTwoWeekLow")),
        "stale": False,
    }


def get_info(ticker, tries=3):
    for n in range(tries):
        try:
            info = ticker.info
            if info and clean(info.get("marketCap")):
                return info
        except Exception as error:
            print(f"  info error: {error}")
        time.sleep(1.5 * (n + 1))
    return None


def fiscal_year_is_calendar(annual):
    """True when annual statements end in December (derived quarters assume it)."""
    for records in annual.values():
        if records:
            return records[0]["period"][5:7] == "12"
    return True


def main():
    import yfinance as yf

    old = load_json(f"{OUT}/market.json", {"stocks": []})
    old_by_symbol = {s["symbol"]: s for s in old.get("stocks", [])}

    stocks, excluded, index = [], [], {}
    available = with_ttm = 0

    for n, symbol in enumerate(CANDIDATES, start=1):
        print(f"[{n}/{len(CANDIDATES)}] {symbol}")

        try:
            ticker = yf.Ticker(symbol)
            info = get_info(ticker)
            cap = clean(info.get("marketCap")) if info else None

            if cap is None:
                raise RuntimeError("no market cap returned")

            keep_floor = MIN_MARKET_CAP * (1 - HYSTERESIS) if symbol in old_by_symbol else MIN_MARKET_CAP
            if cap < keep_floor:
                excluded.append({"symbol": symbol, "marketCap": cap})
                print(f"  below threshold ({cap / 1e9:.0f}B)")
                continue

            hist = uf.get_history(ticker)
            if not hist or not hist.get("c"):
                raise RuntimeError("no price history")

            record = build_record(symbol, info, hist)
            stocks.append(record)
            uf.write_json(f"{OUT}/history/{symbol}.json", hist, compact=True)

            annual, quarterly = uf.get_statements(ticker)
            payload = uf.build_stock_payload(symbol, annual, quarterly,
                                             fill_quarters=fiscal_year_is_calendar(annual))
            has_data = any(annual.values()) or any(quarterly.values())
            payload["available"] = has_data
            uf.write_json(f"{OUT}/fundamentals/{symbol}.json", payload)
            index[symbol] = payload["metrics"] if has_data else None
            available += 1 if has_data else 0
            with_ttm += 1 if payload.get("ttm") else 0

        except Exception as error:
            print(f"  failed: {error}")
            if symbol in old_by_symbol:                       # keep last good snapshot, flagged stale
                record = dict(old_by_symbol[symbol], stale=True)
                stocks.append(record)
                index[symbol] = (load_json(f"{OUT}/fundamentals_index.json", {}).get("stocks") or {}).get(symbol)

        time.sleep(0.8)

    stocks.sort(key=lambda s: -(s.get("marketCap") or 0))

    benchmark = old.get("benchmark")
    try:
        spx = yf.Ticker("^GSPC")
        h = uf.get_history(spx)
        if h:
            uf.write_json(f"{OUT}/history/SPX.json", h, compact=True)
            prev = h["c"][-2] if len(h["c"]) > 1 else None
            benchmark = {
                "symbol": "^GSPC", "name": "S&P 500", "price": h["c"][-1], "previous": prev,
                "change": round(h["c"][-1] - prev, 2) if prev else None,
                "changePct": round((h["c"][-1] / prev - 1) * 100, 2) if prev else None,
            }
    except Exception as error:
        print(f"benchmark failed: {error}")

    now = datetime.now(timezone.utc).isoformat()

    if not stocks:
        print("No companies returned — leaving existing files untouched.")
        return

    uf.write_json(f"{OUT}/market.json", {
        "updated_at": now,
        "source": "Yahoo Finance",
        "market": "US",
        "currency": "USD",
        "minMarketCap": MIN_MARKET_CAP,
        "benchmark": benchmark,
        "stocks": stocks,
        "belowThreshold": sorted(excluded, key=lambda x: -x["marketCap"]),
    })

    uf.write_json(f"{OUT}/fundamentals_index.json", {
        "updated_at": now,
        "source": "Yahoo Finance",
        "coverage_note": "Availability depends on Yahoo Finance coverage. Missing values are null, not zero.",
        "statistics": {"total": len(stocks), "available": available,
                       "unavailable": len(stocks) - available, "withTTM": with_ttm},
        "stocks": index,
    })

    print(f"Done. {len(stocks)} companies >= {MIN_MARKET_CAP / 1e9:.0f}B, TTM for {with_ttm}.")


if __name__ == "__main__":
    main()
