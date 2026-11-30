
import json
import os
import time
import math
from datetime import datetime, timezone

import yfinance as yf
import pandas as pd

MARKET_FILE = "data/market.json"
OUTPUT_FILE = "data/fundamentals.json"

def clean(value):
    try:
        if value is None or pd.isna(value):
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
        code = (
            stock.get("symbol")
            or stock.get("code")
            or stock.get("ticker")
        )

        if code:
            code = str(code).strip().upper()
            if code.endswith(".SR"):
                code = code[:-3]

            if code.isdigit():
                symbols.add(code + ".SR")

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
            records.append({
                "period": str(column)[:10],
                "values": values
            })

    return records


def get_statement(ticker, statement_type, quarterly=False):
    try:
        if statement_type == "income":
            df = (
                ticker.quarterly_income_stmt
                if quarterly else ticker.income_stmt
            )

        elif statement_type == "balance":
            df = (
                ticker.quarterly_balance_sheet
                if quarterly else ticker.balance_sheet
            )

        elif statement_type == "cashflow":
            df = (
                ticker.quarterly_cashflow
                if quarterly else ticker.cashflow
            )

        else:
            return []

        return dataframe_to_records(df)

    except Exception as error:
        print(f"{statement_type} error: {error}")
        return []


def find_value(records, year, aliases):
    for record in records:
        if not record["period"].startswith(str(year)):
            continue

        values = record["values"]

        for alias in aliases:
            if alias in values:
                return values[alias]

    return None


def build_annual_summary(annual):
    summary = {}

    mappings = {
        "revenue": ["Total Revenue", "Operating Revenue"],
        "netIncome": [
            "Net Income",
            "Net Income Common Stockholders",
            "Net Income From Continuing Operations"
        ],
        "assets": ["Total Assets"],
        "liabilities": [
            "Total Liabilities Net Minority Interest",
            "Total Liabilities"
        ],
        "equity": [
            "Stockholders Equity",
            "Total Equity Gross Minority Interest",
            "Common Stock Equity"
        ],
        "operatingCash": [
            "Operating Cash Flow",
            "Cash Flow From Continuing Operating Activities"
        ],
        "capex": [
            "Capital Expenditure",
            "Capital Expenditures"
        ]
    }

    income = annual["income_statement"]
    balance = annual["balance_sheet"]
    cashflow = annual["cash_flow"]

    for year in range(datetime.now().year, datetime.now().year - 5, -1):
        summary[str(year)] = {
            "revenue": find_value(income, year, mappings["revenue"]),
            "netIncome": find_value(income, year, mappings["netIncome"]),
            "assets": find_value(balance, year, mappings["assets"]),
            "liabilities": find_value(balance, year, mappings["liabilities"]),
            "equity": find_value(balance, year, mappings["equity"]),
            "operatingCash": find_value(cashflow, year, mappings["operatingCash"]),
            "capex": find_value(cashflow, year, mappings["capex"])
        }

        operating_cash = summary[str(year)]["operatingCash"]
        capex = summary[str(year)]["capex"]

        # Yahoo reports capital expenditure commonly as a negative value.
        if operating_cash is not None and capex is not None:
            summary[str(year)]["fcf"] = operating_cash + capex
        else:
            summary[str(year)]["fcf"] = None

    return summary


def main():
    symbols = load_symbols()

    print(f"Total symbols found: {len(symbols)}")

    result = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "source": "Yahoo Finance",
        "coverage_note": (
            "Availability depends on Yahoo Finance coverage. "
            "Missing values are null, not zero."
        ),
        "stocks": {},
        "statistics": {
            "total": len(symbols),
            "available": 0,
            "unavailable": 0
        }
    }

    for index, symbol in enumerate(symbols, start=1):
        code = symbol.replace(".SR", "")

        print(f"[{index}/{len(symbols)}] {symbol}")

        stock = {
            "symbol": code,
            "annual": {
                "income_statement": [],
                "balance_sheet": [],
                "cash_flow": []
            },
            "quarterly": {
                "income_statement": [],
                "balance_sheet": [],
                "cash_flow": []
            }
        }

        try:
            ticker = yf.Ticker(symbol)

            for statement in ["income", "balance", "cashflow"]:
                key = {
                    "income": "income_statement",
                    "balance": "balance_sheet",
                    "cashflow": "cash_flow"
                }[statement]

                stock["annual"][key] = get_statement(
                    ticker, statement, False
                )

                stock["quarterly"][key] = get_statement(
                    ticker, statement, True
                )

            stock["annual_summary"] = build_annual_summary(
                stock["annual"]
            )

            stock["available"] = any(
                stock["annual"][key] or stock["quarterly"][key]
                for key in [
                    "income_statement",
                    "balance_sheet",
                    "cash_flow"
                ]
            )

        except Exception as error:
            stock["available"] = False
            stock["error"] = str(error)

        result["stocks"][code] = stock

        if stock["available"]:
            result["statistics"]["available"] += 1
        else:
            result["statistics"]["unavailable"] += 1

        print(
            f"{code}: available={stock['available']}"
        )

        time.sleep(0.5)

    os.makedirs("data", exist_ok=True)

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(
            result,
            f,
            ensure_ascii=False,
            indent=2
        )

    print("Financial data update completed.")
    print(result["statistics"])


if __name__ == "__main__":
    main()
