
import json
import os
from datetime import datetime, timezone

import yfinance as yf

# اختبار أولي لثلاث شركات
SYMBOLS = ["1120.SR", "2222.SR", "7010.SR"]

def clean(value):
    try:
        if value is None:
            return None
        value = float(value)
        if value != value or abs(value) == float("inf"):
            return None
        return value
    except (TypeError, ValueError):
        return None

def dataframe_to_records(df):
    if df is None or df.empty:
        return []

    records = []
    for column in df.columns:
        period = str(column)
        values = {}

        for index, value in df[column].items():
            number = clean(value)
            if number is not None:
                values[str(index)] = number

        if values:
            records.append({
                "period": period,
                "values": values
            })

    return records

def main():
    result = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "source": "Yahoo Finance",
        "stocks": []
    }

    for symbol in SYMBOLS:
        print(f"Downloading financials: {symbol}")

        try:
            ticker = yf.Ticker(symbol)

            stock = {
                "symbol": symbol.replace(".SR", ""),
                "income_statement": dataframe_to_records(
                    ticker.financials
                ),
                "balance_sheet": dataframe_to_records(
                    ticker.balance_sheet
                ),
                "cash_flow": dataframe_to_records(
                    ticker.cashflow
                )
            }

            has_data = any([
                stock["income_statement"],
                stock["balance_sheet"],
                stock["cash_flow"]
            ])

            stock["available"] = has_data
            result["stocks"].append(stock)

            print(
                f"{symbol}: financial data available = {has_data}"
            )

        except Exception as error:
            print(f"Error {symbol}: {error}")

            result["stocks"].append({
                "symbol": symbol.replace(".SR", ""),
                "available": False,
                "error": str(error)
            })

    os.makedirs("data", exist_ok=True)

    with open(
        "data/fundamentals.json",
        "w",
        encoding="utf-8"
    ) as file:
        json.dump(
            result,
            file,
            ensure_ascii=False,
            indent=2
        )

    print("Fundamentals file saved.")

if __name__ == "__main__":
    main()
