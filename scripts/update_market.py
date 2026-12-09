"""Daily market snapshot for Tadawul main market (Yahoo Finance).

Writes data/market.json. Symbols that fail to download keep their previous
record flagged with "stale": true instead of disappearing from the dashboard.
"""

import json
import os
from datetime import datetime, timezone

import yfinance as yf

MARKET_FILE = "data/market.json"
COMPANIES_FILE = "data/companies.json"


# جميع أسهم السوق الرئيسية
# سيتم توسيع القائمة لاحقًا من مصدر الشركات السعودي
SYMBOLS = [
    "1010.SR",
    "1020.SR",
    "1030.SR",
    "1050.SR",
    "1060.SR",
    "1080.SR",
    "1111.SR",
    "1120.SR",
    "1140.SR",
    "1150.SR",
    "1180.SR",
    "1182.SR",
    "1183.SR",
    "1201.SR",
    "1202.SR",
    "1211.SR",
    "1212.SR",
    "1213.SR",
    "1214.SR",
    "1301.SR",
    "1302.SR",
    "1303.SR",
    "1304.SR",
    "1320.SR",
    "1321.SR",
    "1322.SR",
    "1323.SR",
    "1324.SR",
    "1325.SR",
    "1326.SR",
    "1327.SR",
    "1328.SR",
    "1329.SR",
    "1330.SR",
    "1331.SR",
    "1332.SR",
    "1333.SR",
    "1830.SR",
    "2001.SR",
    "2010.SR",
    "2020.SR",
    "2030.SR",
    "2040.SR",
    "2050.SR",
    "2060.SR",
    "2070.SR",
    "2080.SR",
    "2082.SR",
    "2083.SR",
    "2090.SR",
    "2100.SR",
    "2110.SR",
    "2120.SR",
    "2130.SR",
    "2140.SR",
    "2150.SR",
    "2160.SR",
    "2170.SR",
    "2180.SR",
    "2190.SR",
    "2200.SR",
    "2210.SR",
    "2220.SR",
    "2223.SR",
    "2222.SR",
    "2230.SR",
    "2240.SR",
    "2250.SR",
    "2270.SR",
    "2280.SR",
    "2290.SR",
    "2300.SR",
    "2310.SR",
    "2320.SR",
    "2330.SR",
    "2340.SR",
    "2350.SR",
    "2360.SR",
    "2370.SR",
    "2380.SR",
    "2381.SR",
    "2382.SR",
    "2383.SR",
    "2384.SR",
    "2385.SR",
    "2386.SR",
    "2387.SR",
    "2388.SR",
    "2389.SR",
    "3001.SR",
    "3002.SR",
    "3003.SR",
    "3004.SR",
    "3005.SR",
    "3007.SR",
    "3008.SR",
    "3009.SR",
    "3010.SR",
    "3020.SR",
    "3030.SR",
    "3040.SR",
    "3050.SR",
    "3060.SR",
    "3080.SR",
    "3090.SR",
    "3091.SR",
    "3092.SR",
    "4001.SR",
    "4002.SR",
    "4003.SR",
    "4004.SR",
    "4005.SR",
    "4006.SR",
    "4007.SR",
    "4008.SR",
    "4009.SR",
    "4010.SR",
    "4011.SR",
    "4012.SR",
    "4013.SR",
    "4014.SR",
    "4015.SR",
    "4016.SR",
    "4017.SR",
    "4018.SR",
    "4019.SR",
    "4020.SR",
    "4030.SR",
    "4031.SR",
    "4040.SR",
    "4050.SR",
    "4061.SR",
    "4070.SR",
    "4071.SR",
    "4080.SR",
    "4081.SR",
    "4082.SR",
    "4083.SR",
    "4084.SR",
    "4090.SR",
    "4100.SR",
    "4110.SR",
    "4130.SR",
    "4140.SR",
    "4141.SR",
    "4142.SR",
    "4143.SR",
    "4144.SR",
    "4145.SR",
    "4147.SR",
    "4148.SR",
    "4149.SR",
    "4150.SR",
    "4160.SR",
    "4161.SR",
    "4162.SR",
    "4163.SR",
    "4164.SR",
    "4165.SR",
    "4170.SR",
    "4180.SR",
    "4190.SR",
    "4200.SR",
    "4210.SR",
    "4220.SR",
    "4230.SR",
    "4240.SR",
    "4250.SR",
    "4260.SR",
    "4261.SR",
    "4262.SR",
    "4263.SR",
    "4264.SR",
    "4265.SR",
    "4270.SR",
    "4280.SR",
    "4290.SR",
    "4300.SR",
    "4310.SR",
    "4320.SR",
    "4321.SR",
    "4322.SR",
    "4323.SR",
    "4324.SR",
    "4325.SR",
    "4326.SR",
    "4327.SR",
    "4328.SR",
    "4329.SR",
    "4330.SR",
    "4331.SR",
    "4332.SR",
    "4333.SR",
    "4334.SR",
    "4335.SR",
    "4336.SR",
    "4337.SR",
    "4338.SR",
    "4339.SR",
    "4340.SR",
    "4342.SR",
    "4344.SR",
    "4345.SR",
    "4346.SR",
    "4347.SR",
    "4348.SR",
    "4349.SR",
    "5110.SR",
    "6001.SR",
    "6002.SR",
    "6004.SR",
    "6010.SR",
    "6012.SR",
    "6013.SR",
    "6014.SR",
    "6015.SR",
    "6016.SR",
    "6017.SR",
    "6018.SR",
    "6019.SR",
    "6020.SR",
    "6040.SR",
    "6050.SR",
    "6060.SR",
    "6070.SR",
    "6090.SR",
    "7010.SR",
    "7020.SR",
    "7030.SR",
    "7040.SR",
    "7200.SR",
    "7201.SR",
    "7202.SR",
    "7203.SR",
    "7204.SR",
    "8010.SR",
    "8012.SR",
    "8020.SR",
    "8030.SR",
    "8040.SR",
    "8050.SR",
    "8060.SR",
    "8070.SR",
    "8080.SR",
    "8100.SR",
    "8120.SR",
    "8150.SR",
    "8160.SR",
    "8170.SR",
    "8180.SR",
    "8190.SR",
    "8200.SR",
    "8210.SR",
    "8230.SR",
    "8240.SR",
    "8250.SR",
    "8260.SR",
    "8270.SR",
    "8280.SR",
    "8300.SR",
    "8310.SR",
    "8311.SR",
    "8313.SR",
    "8314.SR",
    "8315.SR",
    "8317.SR",
    "8318.SR",
    "8319.SR",
    "8320.SR",
    "8321.SR",
    "8322.SR",
    "8323.SR",
    "8324.SR",
    "8325.SR",
    "8326.SR",
    "8327.SR",
    "8328.SR",
    "8329.SR",
    "8330.SR",
    "8340.SR",
    "8350.SR",
    "8360.SR",
    "8370.SR",
    "8380.SR",
    "8390.SR"
]


def clean_number(value):
    try:
        if value is None:
            return None

        value = float(value)

        if value != value or value in (float("inf"), float("-inf")):
            return None

        return value

    except Exception:
        return None


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def load_arabic_names():
    data = load_json(COMPANIES_FILE, {})
    return {
        str(item.get("symbol")): item.get("name")
        for item in data.get("stocks", [])
        if item.get("symbol") and item.get("name")
    }


def change_from_history(history):
    """Return (price, previous, change, change_pct) from a daily history."""
    history = history.dropna(subset=["Close"])

    if history.empty:
        return None

    price = clean_number(history.iloc[-1]["Close"])

    if price is None:
        return None

    previous = None
    if len(history) >= 2:
        previous = clean_number(history.iloc[-2]["Close"])

    change = None
    change_pct = None

    if previous:
        change = price - previous
        change_pct = change / previous * 100

    return price, previous, change, change_pct


def get_stock(symbol, arabic_names):

    try:
        ticker = yf.Ticker(symbol)

        history = ticker.history(
            period="1mo",
            interval="1d",
            auto_adjust=False
        )

        if history.empty:
            return None

        result = change_from_history(history)

        if result is None:
            return None

        price, previous, change, change_pct = result
        latest = history.dropna(subset=["Close"]).iloc[-1]

        code = symbol.replace(".SR", "")

        info = {}
        try:
            info = ticker.info or {}
        except Exception:
            pass

        name_en = (
            info.get("longName")
            or info.get("shortName")
            or code
        )

        return {
            "symbol": code,
            "yahoo_symbol": symbol,
            "name": arabic_names.get(code) or name_en,
            "name_en": name_en,
            "sector": info.get("sector"),
            "industry": info.get("industry"),
            "price": price,
            "previous": previous,
            "change": change,
            "changePct": change_pct,
            "volume": clean_number(latest.get("Volume")),
            "marketCap": clean_number(info.get("marketCap")),
            "sharesOutstanding": clean_number(info.get("sharesOutstanding")),
            "eps": clean_number(info.get("trailingEps")),
            "pe": clean_number(info.get("trailingPE")),
            "pb": clean_number(info.get("priceToBook")),
            "bookValue": clean_number(info.get("bookValue")),
            # Yahoo returns ROE/ROA as decimals (0.13 = 13%).
            "roe": clean_number(info.get("returnOnEquity")),
            "roa": clean_number(info.get("returnOnAssets")),
            # dividendYield is already a percentage (5.07 = 5.07%).
            "dividendYield": clean_number(info.get("dividendYield")),
            "payoutRatio": clean_number(info.get("payoutRatio")),
            # Forward-looking reference data (analyst consensus, may be null).
            "forwardEps": clean_number(info.get("forwardEps")),
            "targetMeanPrice": clean_number(info.get("targetMeanPrice")),
            "analystCount": clean_number(info.get("numberOfAnalystOpinions")),
            "beta": clean_number(info.get("beta")),
            "fiftyTwoWeekHigh": clean_number(info.get("fiftyTwoWeekHigh")),
            "fiftyTwoWeekLow": clean_number(info.get("fiftyTwoWeekLow")),
            "stale": False
        }

    except Exception as e:
        print(f"Error {symbol}: {e}")
        return None


def get_tasi():
    try:
        history = yf.Ticker("^TASI.SR").history(period="1mo", interval="1d")
        result = change_from_history(history)

        if result is None:
            return None

        price, previous, change, change_pct = result

        return {
            "symbol": "^TASI.SR",
            "name": "TASI",
            "price": price,
            "previous": previous,
            "change": change,
            "changePct": change_pct
        }

    except Exception as e:
        print(f"TASI error: {e}")
        return None


def main():

    arabic_names = load_arabic_names()

    old = load_json(MARKET_FILE, {})
    old_stocks = {
        str(s.get("symbol")): s for s in old.get("stocks", [])
    }

    stocks = []
    kept_stale = 0

    print(f"Processing {len(SYMBOLS)} symbols...")

    for symbol in SYMBOLS:
        code = symbol.replace(".SR", "")

        print(f"Downloading {symbol}")

        stock = get_stock(symbol, arabic_names)

        if stock is None and code in old_stocks:
            # Keep last known data, clearly flagged.
            stock = dict(old_stocks[code])
            stock["stale"] = True
            kept_stale += 1

        if stock:
            if arabic_names.get(code):
                stock["name"] = arabic_names[code]
            stocks.append(stock)

    stocks.sort(key=lambda x: x["symbol"])

    tasi = get_tasi() or old.get("tasi")

    data = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "source": "Yahoo Finance",
        "market": "Saudi Main Market",
        "tasi": tasi,
        "stocks": stocks
    }

    os.makedirs("data", exist_ok=True)

    with open(MARKET_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"Saved {len(stocks)} stocks ({kept_stale} kept as stale)")


if __name__ == "__main__":
    main()
