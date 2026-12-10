/* Builds data/technical_index.json: one compact technical summary per stock,
 * computed with the same engine the dashboard uses (assets/technical.js).
 * Runs offline from data/history/*.json and data/market.json.
 *
 * Usage (repo root):  node scripts/build_technical.js
 */
"use strict";

const fs = require("fs");
const path = require("path");
const Technical = require("../assets/technical.js");

const ROOT = path.join(__dirname, "..");
/* node scripts/build_technical.js [us]  — default is the Saudi market */
const MARKET = process.argv[2] === "us" ? "us" : "tadawul";
const DIR = MARKET === "us" ? "data/us" : "data";
const BENCH = MARKET === "us" ? { file: "SPX.json", name: "S&P 500" } : { file: "TASI.json", name: "تاسي" };
const read = (p) => JSON.parse(fs.readFileSync(path.join(ROOT, p), "utf8"));
const exists = (p) => fs.existsSync(path.join(ROOT, p));

if (!exists(`${DIR}/market.json`)) { console.log(`no ${DIR}/market.json — skipped`); process.exit(0); }
const market = read(`${DIR}/market.json`);
const marketDate = (market.updated_at || "").slice(0, 10) || null;
let tasi = exists(`${DIR}/history/${BENCH.file}`) ? read(`${DIR}/history/${BENCH.file}`) : null;

/* Yahoo sometimes returns almost no history for an index (^TASI.SR gave one day).
   In that case build a market-cap weighted composite from the stocks' own histories
   and flag it, so the dashboard can label it honestly. */
function compositeIndex() {
  const hists = [];
  for (const s of market.stocks || []) {
    const f = `${DIR}/history/${s.symbol}.json`;
    if (!exists(f) || !(s.marketCap > 0)) continue;
    const h = read(f);
    if (!h.c || h.c.length < 60) continue;
    const m = new Map(h.d.map((d, i) => [d, h.c[i]]));
    hists.push({ w: s.marketCap, m, d: h.d });
  }
  if (hists.length < 10) return null;
  const dates = [...new Set(hists.flatMap((x) => x.d))].sort();
  const out = { d: [dates[0]], c: [1000] };
  for (let i = 1; i < dates.length; i++) {
    let num = 0, den = 0;
    for (const x of hists) {
      const a = x.m.get(dates[i - 1]), b = x.m.get(dates[i]);
      if (a > 0 && b > 0) { num += x.w * (b / a - 1); den += x.w; }
    }
    if (den > 0) { out.d.push(dates[i]); out.c.push(Math.round(out.c[out.c.length - 1] * (1 + num / den) * 100) / 100); }
  }
  return { ...out, proxy: true, name: "مؤشر السوق المركّب (موزون بالقيمة السوقية)" };
}

if (!tasi || !tasi.c || tasi.c.length < 60) {
  const proxy = compositeIndex();
  if (proxy) {
    tasi = proxy;
    fs.writeFileSync(path.join(ROOT, `${DIR}/history/${BENCH.file}`), JSON.stringify(proxy));
    console.log(`benchmark: composite of ${proxy.c.length} days (index history unavailable)`);
  }
}
const benchName = tasi && tasi.proxy ? tasi.name : BENCH.name;

const stocks = {};
const counts = { pos: 0, neu: 0, neg: 0, none: 0 };
let ohlc = 0;

for (const s of market.stocks || []) {
  const file = `${DIR}/history/${s.symbol}.json`;
  let summary = null;

  if (exists(file)) {
    const hist = Technical.withLivePrice(read(file), s.stale ? null : s.price, marketDate);
    const a = Technical.analyze(hist, { tasi, benchName });
    summary = Technical.summary(a);
    if (a && a.hasOHLC) ohlc++;
  }

  stocks[s.symbol] = summary;
  counts[summary ? summary.signal : "none"]++;
}

const out = {
  updated_at: new Date().toISOString(),
  market_date: marketDate,
  engine: "assets/technical.js",
  statistics: { ...counts, withOHLC: ohlc, tasiHistory: !!tasi },
  stocks,
};

fs.writeFileSync(path.join(ROOT, `${DIR}/technical_index.json`), JSON.stringify(out));
console.log("technical_index:", JSON.stringify(out.statistics));
