"""One-time migration: split the legacy data/fundamentals.json (15 MB) into
per-stock files + data/fundamentals_index.json, using the same logic as
update_fundamentals.py. Safe to re-run; does not touch the network.

Usage (from repo root):  python scripts/split_fundamentals.py
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import update_fundamentals as uf  # noqa: E402

LEGACY = "data/fundamentals.json"


def main():
    with open(LEGACY, "r", encoding="utf-8") as f:
        legacy = json.load(f)

    index, available = {}, 0

    for code, stock in sorted(legacy["stocks"].items()):
        payload = uf.build_stock_payload(code, stock["annual"], stock["quarterly"])
        payload["available"] = bool(stock.get("available"))

        uf.write_json(f"{uf.FUND_DIR}/{code}.json", payload)
        index[code] = payload["metrics"] if payload["available"] else None
        available += 1 if payload["available"] else 0

    uf.write_json(
        uf.INDEX_FILE,
        {
            "updated_at": legacy.get("updated_at"),
            "source": legacy.get("source"),
            "coverage_note": legacy.get("coverage_note"),
            "statistics": {
                "total": len(index),
                "available": available,
                "unavailable": len(index) - available,
            },
            "stocks": index,
        },
    )

    print(f"Wrote {len(index)} stock files, {available} with data")


if __name__ == "__main__":
    main()
