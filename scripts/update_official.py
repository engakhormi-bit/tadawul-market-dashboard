#!/usr/bin/env python3
"""Fetch the Saudi Exchange "المؤشرات المالية اليومية" (daily financial indicators)
and write data/official_indicators.json.

The table carries, for every main-market company, the official trailing-twelve-month
net income and the ratios computed from it: EPS (العائد على السهم), P/E (السعر للعائد),
book value and P/B. These follow the newest filings, so they are fresher than Yahoo.

Source page: https://www.saudiexchange.sa/Resources/Reports-v2/DailyFinancialIndicators_ar.html

Usage:
  python scripts/update_official.py                 # download (requests, then a headless browser)
  python scripts/update_official.py --file page.html   # a page saved from the browser (Ctrl+S)
  python scripts/update_official.py --dump raw.html    # also keep the downloaded HTML

The existing output is only replaced when the new table looks complete
(>= 150 companies with EPS) and is not older than what is already stored.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "official_indicators.json"
URL = "https://www.saudiexchange.sa/Resources/Reports-v2/DailyFinancialIndicators_ar.html"
MIN_ROWS = 150

# default DOM order (same as the printed table, right to left) when headers can't be matched
POSITIONAL = ["sym", "name", "px", "sh", "ni", "eq", "mcap", "wt", "eps", "pe", "bv", "pb"]


# ------------------------------------------------------------------ parsing
def norm(t: str) -> str:
    t = re.sub(r"[ً-ْـ]", "", t or "")           # diacritics, tatweel
    return re.sub(r"[\s/\\()٪%*]+", "", t)


def field_of(header: str) -> str | None:
    h = norm(header)
    if not h:
        return None
    if h.startswith("الرمز"):
        return "sym"
    if "الدفترية" in h:
        return "pb" if "السعر" in h else "bv"
    if "السعر" in h and ("عائد" in h or "ربح" in h):
        return "pe"
    if "العائدعلىالسهم" in h or "ربحيةالسهم" in h:
        return "eps"
    if "الثقل" in h:
        return "wt"
    if "القيمةالسوقية" in h:
        return "mcap"
    if "حقوق" in h:
        return "eq"
    if "صافيالدخل" in h or "صافيالربح" in h:
        return "ni"
    if "الأسهم" in h or "الاسهم" in h:
        return "sh"
    if "الإغلاق" in h or "الاغلاق" in h:
        return "px"
    if "الشركة" in h:
        return "name"
    return None


def to_num(t: str | None) -> float | None:
    if t is None:
        return None
    t = t.strip().replace("‎", "").replace("‏", "").replace(",", "").replace("٫", ".")
    if t in ("", "-", "—", "س", "ـ"):
        return None
    neg = t.endswith("-") or t.startswith("-") or (t.startswith("(") and t.endswith(")"))
    t = re.sub(r"[^0-9.]", "", t)
    if not t or t == ".":
        return None
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def parse_html(html: str) -> tuple[dict, str | None]:
    """Return ({symbol: record}, as-of date 'YYYY-MM-DD' or None)."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text(" ", strip=True)
    asof = None
    m = re.search(r"(\d{4})/(\d{2})/(\d{2})", text)
    if m:
        asof = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    best: dict = {}
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        if len(rows) < 20:
            continue
        # header: first row with <th>, else the first row
        header_cells = None
        for tr in rows[:5]:
            ths = tr.find_all("th")
            if len(ths) >= 8:
                header_cells = [c.get_text(" ", strip=True) for c in ths]
                break
        cols = [field_of(h) for h in header_cells] if header_cells else []
        if sum(1 for c in cols if c) < 8:
            cols = POSITIONAL
        got = {}
        for tr in rows:
            tds = [c.get_text(" ", strip=True) for c in tr.find_all("td")]
            if len(tds) < len(cols) - 1:
                continue
            rec = {k: v for k, v in zip(cols, tds) if k}
            sym = re.sub(r"\D", "", rec.get("sym", ""))
            if len(sym) != 4:
                continue                              # sector / total rows
            r = {k: to_num(rec.get(k)) for k in ("px", "sh", "ni", "eq", "mcap", "eps", "pe", "bv", "pb")}
            r["name"] = rec.get("name", "")
            got[sym] = r
        if len(got) > len(best):
            best = got
    return best, asof


def parse_text(text: str) -> tuple[dict, str | None]:
    """Rows copied from the page (tab separated) or exported as CSV; positional columns."""
    asof = None
    m = re.search(r"(\d{4})/(\d{2})/(\d{2})", text)
    if m:
        asof = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    got = {}
    for line in text.splitlines():
        cells = [c.strip() for c in (line.split("\t") if "\t" in line else line.split(","))]
        if len(cells) < 11:
            continue
        sym = re.sub(r"\D", "", cells[0])
        if len(sym) != 4:
            continue
        rec = dict(zip(POSITIONAL, cells))
        r = {k: to_num(rec.get(k)) for k in ("px", "sh", "ni", "eq", "mcap", "eps", "pe", "bv", "pb")}
        r["name"] = rec.get("name", "")
        got[sym] = r
    return got, asof


def sane(r: dict) -> bool:
    """Loose accounting check (EPS ~ net income / shares) used only for the log."""
    try:
        return abs(r["eps"] - r["ni"] / r["sh"]) <= max(0.03 * abs(r["eps"]), 0.002)
    except (TypeError, ZeroDivisionError):
        return False


# ---------------------------------------------------------------- download
def fetch_requests() -> str | None:
    import requests

    try:
        r = requests.get(URL, timeout=60, headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
            "Accept-Language": "ar,en;q=0.8",
        })
        r.raise_for_status()
        r.encoding = r.encoding or "utf-8"
        return r.text
    except Exception as e:  # noqa: BLE001
        print(f"requests failed: {type(e).__name__}: {e}", file=sys.stderr)
        return None


def fetch_browser() -> str | None:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("playwright not installed — browser fallback skipped", file=sys.stderr)
        return None
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            page = b.new_page(locale="ar-SA")
            page.goto(URL, wait_until="networkidle", timeout=90000)
            try:
                page.wait_for_selector("table tbody tr", timeout=30000)
            except Exception:  # noqa: BLE001
                pass
            html = page.content()
            b.close()
            return html
    except Exception as e:  # noqa: BLE001
        print(f"browser failed: {type(e).__name__}: {e}", file=sys.stderr)
        return None


# -------------------------------------------------------------------- main
def remind(days: int, out: Path) -> None:
    try:
        asof = json.loads(out.read_text(encoding="utf-8")).get("asOf")
        age = (datetime.now(timezone.utc).date() - datetime.strptime(asof, "%Y-%m-%d").date()).days
    except (OSError, ValueError, TypeError):
        age, asof = 999, None
    if age < days:
        print(f"stored indicators are {age} days old — no reminder")
        return
    sys.path.insert(0, str(ROOT / "scripts"))
    from alerts import send_telegram

    send_telegram(f"📌 <b>تحديث المؤشرات الرسمية</b>\nآخر ملف بتاريخ {asof or 'غير معروف'} ({age} يوماً).\n"
                  "افتح صفحة المؤشرات المالية اليومية في تداول، احفظها (Ctrl+S ← Webpage, Complete) "
                  "وارفعها إلى مجلد inbox في المستودع باسم official.html.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", help="parse a saved HTML page instead of downloading")
    ap.add_argument("--dump", help="write the downloaded HTML here (for debugging)")
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--no-browser", action="store_true", help="skip the headless-browser fallback")
    ap.add_argument("--remind", type=int, metavar="DAYS",
                    help="if the stored data is older than DAYS, send a Telegram reminder to upload a new file")
    args = ap.parse_args(argv)
    out = Path(args.out)

    stocks, asof, html = {}, None, None
    if args.remind is not None and not args.file:
        rc = _download_and_write(args, out)
        remind(args.remind, out)
        return 0  # a blocked download is expected; the reminder covers it
    return _download_and_write(args, out)


def _download_and_write(args, out: Path) -> int:
    stocks, asof, html = {}, None, None
    if args.file:
        html = Path(args.file).read_text(encoding="utf-8", errors="replace")
        stocks, asof = parse_html(html) if "<table" in html.lower() else parse_text(html)
    else:
        fetchers = [("requests", fetch_requests)] + ([] if args.no_browser else [("browser", fetch_browser)])
        for name, fn in fetchers:
            html = fn()
            if not html:
                continue
            stocks, asof = parse_html(html)
            n_eps = sum(1 for r in stocks.values() if r.get("eps") is not None)
            print(f"{name}: {len(stocks)} rows, {n_eps} with EPS, as of {asof}")
            if args.dump:
                Path(args.dump).write_text(html, encoding="utf-8")
            if n_eps >= MIN_ROWS:
                break
        else:
            pass

    n_eps = sum(1 for r in stocks.values() if r.get("eps") is not None)
    if n_eps < MIN_ROWS:
        print(f"table incomplete ({len(stocks)} rows, {n_eps} with EPS) — existing file kept", file=sys.stderr)
        if html and args.dump:
            Path(args.dump).write_text(html, encoding="utf-8")
        return 1

    asof = asof or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    old = {}
    if out.exists():
        try:
            old = json.loads(out.read_text(encoding="utf-8"))
        except ValueError:
            pass
    if old.get("asOf") and asof < old["asOf"]:
        print(f"page is dated {asof}, older than stored {old['asOf']} — kept")
        return 0

    n_ok = sum(1 for r in stocks.values() if sane(r))
    payload = {
        "asOf": asof,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "Saudi Exchange — Daily Financial Indicators",
        "units": {"ni": "SAR million", "eq": "SAR million", "mcap": "SAR million", "sh": "million"},
        "count": len(stocks),
        "stocks": {s: {k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items() if k != "name"} for s, r in sorted(stocks.items())},
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {out.name}: {len(stocks)} companies, as of {asof}; EPS≈NI/shares for {n_ok}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
