#!/usr/bin/env python3
"""Market-hours alerts -> Telegram.

Runs every ~10 minutes from GitHub Actions (see .github/workflows/alerts.yml).
For the stocks you care about it checks, against fresh Yahoo quotes:

  * a stock newly became "فرصة مؤكدة" (entry) or "فخ قيمة" (trap)
  * price near support / broke the invalidation level / broke resistance
  * a large move versus the previous close
  * new Yahoo news headlines

Universe = config/alerts.json watchlist  +  every stock whose current decision is
in "auto_include" (data/alert_levels.json, built by scripts/build_alert_levels.js).

Each event is sent once per day (state in data/alerts_state.json).
Secrets: TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID. Without them the script only prints.

Usage:
  python scripts/alerts.py                 # every market that is open right now
  python scripts/alerts.py --market us --force
  python scripts/alerts.py --test          # send one test message and exit
  python scripts/alerts.py --dry           # print, send nothing, don't save state
"""
from __future__ import annotations

import argparse
import html
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "alerts.json"
STATE = ROOT / "data" / "alerts_state.json"

MARKETS = {
    "tadawul": {
        "label": "تداول", "tz": "Asia/Riyadh", "days": {6, 0, 1, 2, 3},  # Sun-Thu (Mon=0)
        "open": (10, 0), "close": (15, 0), "dir": "data", "suffix": ".SR", "cur": "ريال",
        "dash": "",
    },
    "us": {
        "label": "السوق الأمريكي", "tz": "America/New_York", "days": {0, 1, 2, 3, 4},
        "open": (9, 30), "close": (16, 0), "dir": "data/us", "suffix": "", "cur": "دولار",
        "dash": "us/",
    },
}

DEFAULT_CONFIG = {
    "watchlist": {"tadawul": [], "us": []},
    "auto_include": ["entry", "watch", "trap"],
    "touch_pct": 0.7,        # "near support/resistance" = within this % of the level
    "move_pct": 3.0,         # alert when |change vs previous close| >= this
    "news": True,
    "news_max_age_hours": 12,
    "max_news_per_stock": 2,
    "dashboard_url": "",
}

EVENT_TITLES = {
    "entry": "🟢 تحوّل إلى «فرصة مؤكدة»",
    "trap": "🔴 تحوّل إلى «فخ قيمة»",
    "support": "🟡 قرب الدعم",
    "invalid": "🔴 كسر مستوى الإبطال",
    "resist": "🟢 اختراق المقاومة",
    "nearres": "🟡 قرب المقاومة",
    "move_up": "📈 ارتفاع حاد",
    "move_dn": "📉 هبوط حاد",
}


# ------------------------------------------------------------------ helpers
def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    user = load_json(CONFIG, {})
    for k, v in user.items():
        if not str(k).startswith("_"):
            cfg[k] = v
    return cfg


def is_open(market: str, now: datetime | None = None) -> bool:
    m = MARKETS[market]
    now = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(m["tz"]))
    if now.weekday() not in m["days"]:
        return False
    t = (now.hour, now.minute)
    return m["open"] <= t <= m["close"]


def fmt(x, nd=2):
    return "—" if x is None else f"{x:,.{nd}f}"


# --------------------------------------------------------------- data fetch
def fetch_quotes(symbols: list[str]) -> dict[str, dict]:
    """{yahoo_symbol: {price, prev}} — symbols that fail are simply missing."""
    import yfinance as yf

    out = {}
    for sym in symbols:
        try:
            fi = yf.Ticker(sym).fast_info
            price, prev = fi["last_price"], fi["previous_close"]
            if price and price > 0:
                out[sym] = {"price": float(price), "prev": float(prev) if prev else None}
        except Exception as e:  # noqa: BLE001 - one bad symbol must not stop the run
            print(f"  quote failed {sym}: {type(e).__name__}", file=sys.stderr)
        time.sleep(0.3)
    return out


def fetch_news(sym: str) -> list[dict]:
    """[{id, title, publisher, url, ts}] newest first; tolerant of both yfinance formats."""
    import yfinance as yf

    try:
        raw = yf.Ticker(sym).news or []
    except Exception as e:  # noqa: BLE001
        print(f"  news failed {sym}: {type(e).__name__}", file=sys.stderr)
        return []
    items = []
    for n in raw:
        c = n.get("content") if isinstance(n.get("content"), dict) else n
        title = c.get("title")
        if not title:
            continue
        ts = None
        if c.get("pubDate"):
            try:
                ts = datetime.fromisoformat(c["pubDate"].replace("Z", "+00:00")).timestamp()
            except ValueError:
                pass
        elif n.get("providerPublishTime"):
            ts = float(n["providerPublishTime"])
        url = ((c.get("canonicalUrl") or {}).get("url")) or c.get("link") or n.get("link")
        prov = (c.get("provider") or {}).get("displayName") or c.get("publisher") or ""
        items.append({"id": str(n.get("id") or c.get("id") or url or title), "title": title,
                      "publisher": prov, "url": url, "ts": ts})
    items.sort(key=lambda i: i["ts"] or 0, reverse=True)
    return items


# ------------------------------------------------------------------- logic
def build_universe(market: str, cfg: dict, levels: dict) -> dict[str, dict]:
    """symbol -> level record, restricted to watchlist + auto-included decisions."""
    wl = {str(s) for s in cfg["watchlist"].get(market, [])}
    auto = set(cfg["auto_include"])
    return {sym: rec for sym, rec in levels.items() if sym in wl or rec.get("decision") in auto}


def detect(sym: str, rec: dict, q: dict, cfg: dict, prev_decision: str | None) -> list[tuple[str, str]]:
    """Return [(event_key, detail line)] for one stock."""
    ev = []
    price, prev = q["price"], q.get("prev")
    dec = rec.get("decision")
    touch = cfg["touch_pct"] / 100.0

    if dec != prev_decision and prev_decision is not None:
        if dec == "entry":
            ev.append(("entry", "القيمة مؤكدة والزخم الفني تحوّل إيجابياً."))
        elif dec == "trap":
            ev.append(("trap", "رخيص لكن السعر يواصل الهبوط — تجنّب الشراء المتسرع."))

    inv, sup, res = rec.get("invalidation"), rec.get("support"), rec.get("resistance")
    live = dec in ("entry", "watch", "watchq", "trap") or sym in {str(x) for x in cfg["_wl"]}
    if live:
        if inv and price < inv:
            ev.append(("invalid", f"السعر {fmt(price)} تحت مستوى الإبطال {fmt(inv)}."))
        elif sup and (abs(price / sup - 1) <= touch or (inv and inv < price < sup)):
            ev.append(("support", f"السعر {fmt(price)} عند الدعم {fmt(sup)}"
                                  + (f" (الإبطال {fmt(inv)})." if inv else ".")))
        if res and price > res * (1 + 0.001):
            ev.append(("resist", f"السعر {fmt(price)} فوق المقاومة {fmt(res)}."))
        elif res and 0 <= (res / price - 1) <= touch:
            ev.append(("nearres", f"السعر {fmt(price)} قرب المقاومة {fmt(res)}."))

    if prev:
        chg = (price / prev - 1) * 100
        if abs(chg) >= cfg["move_pct"]:
            ev.append(("move_up" if chg > 0 else "move_dn", f"{chg:+.1f}% عن إغلاق أمس (السعر {fmt(price)})."))
    return ev


def run_market(market: str, cfg: dict, state: dict, now: datetime, fetchers: dict) -> list[str]:
    """Return message blocks (already HTML) for this market; mutates state."""
    m = MARKETS[market]
    levels_doc = load_json(ROOT / m["dir"] / "alert_levels.json", {})
    levels = levels_doc.get("stocks", {})
    if not levels:
        print(f"[{market}] no alert_levels.json — skipped")
        return []

    universe = build_universe(market, cfg, levels)
    print(f"[{market}] universe: {len(universe)} stocks")
    if not universe:
        return []

    quotes = fetchers["quotes"]([rec.get("yahoo") or sym + m["suffix"] for sym, rec in universe.items()])
    today = now.astimezone(ZoneInfo(m["tz"])).strftime("%Y-%m-%d")
    sent = state.setdefault("sent", {})
    decs = state.setdefault("decisions", {}).setdefault(market, {})
    seen = state.setdefault("news_seen", {}).setdefault(market, {})
    cfg = dict(cfg, _wl=cfg["watchlist"].get(market, []))
    blocks = []

    for sym, rec in universe.items():
        ysym = rec.get("yahoo") or sym + m["suffix"]
        name = rec.get("name") or sym
        lines = []

        q = quotes.get(ysym)
        if q:
            for key, detail in detect(sym, rec, q, cfg, decs.get(sym)):
                dedupe = f"{market}:{sym}:{key}:{today}"
                if dedupe in sent:
                    continue
                sent[dedupe] = now.isoformat()
                lines.append(f"<b>{EVENT_TITLES[key]}</b>\n{html.escape(detail)}")
        decs[sym] = rec.get("decision")

        if cfg["news"]:
            first_time = sym not in seen
            ids = set(seen.get(sym, []))
            cutoff = now.timestamp() - cfg["news_max_age_hours"] * 3600
            fresh = []
            for it in fetchers["news"](ysym):
                if it["id"] in ids:
                    continue
                ids.add(it["id"])
                if not first_time and (it["ts"] is None or it["ts"] >= cutoff):
                    fresh.append(it)
            seen[sym] = sorted(ids)[-30:]
            for it in fresh[: cfg["max_news_per_stock"]]:
                link = f' <a href="{html.escape(it["url"], quote=True)}">فتح</a>' if it.get("url") else ""
                pub = f" — {html.escape(it['publisher'])}" if it.get("publisher") else ""
                lines.append(f"📰 {html.escape(it['title'])}{pub}{link}")

        if lines:
            head = f"<b>{html.escape(name)}</b> ({html.escape(sym)})"
            ctx = ""
            if rec.get("fair"):
                ctx = f"\nالقيمة العادلة {fmt(rec['fair'])} {m['cur']} · هامش {fmt(rec.get('margin'), 0)}%"
            blocks.append(head + ctx + "\n" + "\n".join(lines))
    return blocks


# ---------------------------------------------------------------- telegram
def send_telegram(text: str) -> bool:
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        print("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set — printing only:\n" + text)
        return False
    data = urllib.parse.urlencode({
        "chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true",
    }).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status == 200
    except Exception as e:  # noqa: BLE001
        # never print the URL: it contains the bot token
        print(f"telegram send failed: {type(e).__name__}", file=sys.stderr)
        return False


def chunk(blocks: list[str], header: str, limit: int = 3800) -> list[str]:
    msgs, cur = [], header
    for b in blocks:
        if len(cur) + len(b) + 2 > limit and cur != header:
            msgs.append(cur)
            cur = header
        cur += "\n\n" + b
    if cur != header:
        msgs.append(cur)
    return msgs


def prune(state: dict, now: datetime) -> None:
    cutoff = (now - timedelta(days=7)).isoformat()
    state["sent"] = {k: v for k, v in state.get("sent", {}).items() if v >= cutoff}


# -------------------------------------------------------------------- main
def main(argv=None, fetchers=None, now=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--market", choices=["auto", "tadawul", "us"], default="auto")
    ap.add_argument("--force", action="store_true", help="ignore market hours")
    ap.add_argument("--dry", action="store_true", help="send nothing, keep state untouched")
    ap.add_argument("--test", action="store_true", help="send a test message and exit")
    args = ap.parse_args(argv)

    if args.test:
        ok = send_telegram("✅ اختبار تنبيهات «ميزان المرافق» — الاتصال يعمل.")
        return 0 if ok else 1

    fetchers = fetchers or {"quotes": fetch_quotes, "news": fetch_news}
    now = now or datetime.now(timezone.utc)
    cfg = load_config()
    state = load_json(STATE, {})
    wanted = ["tadawul", "us"] if args.market == "auto" else [args.market]
    if not args.force:
        wanted = [mk for mk in wanted if is_open(mk, now)]
    if not wanted:
        print("no market open — nothing to do")
        return 0

    state_before = json.dumps(state, sort_keys=True)
    total = 0
    send_failed = False
    for mk in wanted:
        blocks = run_market(mk, cfg, state, now, fetchers)
        if not blocks:
            continue
        url = cfg.get("dashboard_url", "").rstrip("/")
        link = f'\n<a href="{html.escape(url + "/" + MARKETS[mk]["dash"], quote=True)}">فتح اللوحة</a>' if url else ""
        header = f"<b>تنبيهات {MARKETS[mk]['label']}</b> · {now.astimezone(ZoneInfo(MARKETS[mk]['tz'])).strftime('%H:%M')}"
        msgs = chunk(blocks, header)
        if link:
            msgs[-1] += "\n" + link
        for text in msgs:
            if args.dry:
                print(text + "\n---")
            elif not send_telegram(text):
                send_failed = True
        total += len(blocks)

    prune(state, now)
    if send_failed:
        # keep state untouched so the same alerts are retried on the next run
        print("send failed — state not saved")
        return 1
    if not args.dry and json.dumps(state, sort_keys=True) != state_before:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(state, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    print(f"done — {total} alert block(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
