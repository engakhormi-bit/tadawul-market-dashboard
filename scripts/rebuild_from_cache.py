"""Recompute TTM / YTD / valuation metrics from the stored per-stock files,
without touching the network. Run after changing the metric logic:

    python scripts/rebuild_from_cache.py
"""

import glob
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import update_fundamentals as uf  # noqa: E402


def main():
    with open(uf.INDEX_FILE, "r", encoding="utf-8") as f:
        old_index = json.load(f)

    index, available, ttm_count = {}, 0, 0

    for path in sorted(glob.glob(f"{uf.FUND_DIR}/*.json")):
        with open(path, "r", encoding="utf-8") as f:
            stock = json.load(f)

        code = stock["symbol"]
        payload = uf.payload_from_summaries(
            code, stock.get("annual_summary", {}), stock.get("quarterly_summary", []))
        payload["available"] = bool(stock.get("available"))

        uf.write_json(path, payload)
        index[code] = payload["metrics"] if payload["available"] else None
        available += payload["available"]
        ttm_count += 1 if payload["ttm"] else 0

    old_index["stocks"] = index
    old_index["statistics"] = {
        "total": len(index), "available": available,
        "unavailable": len(index) - available, "withTTM": ttm_count,
    }
    old_index["metrics_rebuilt_at"] = datetime.now(timezone.utc).isoformat()
    uf.write_json(uf.INDEX_FILE, old_index)
    print(f"Rebuilt {len(index)} stocks, TTM available for {ttm_count}")


if __name__ == "__main__":
    main()
