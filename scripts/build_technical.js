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
const tasi = exists(`${DIR}/history/${BENCH.file}`) ? read(`${DIR}/history/${BENCH.file}`) : null;

const stocks = {};
const counts = { pos: 0, neu: 0, neg: 0, none: 0 };
let ohlc = 0;

for (const s of market.stocks || []) {
  const file = `${DIR}/history/${s.symbol}.json`;
  let summary = null;

  if (exists(file)) {
    const hist = Technical.withLivePrice(read(file), s.stale ? null : s.price, marketDate);
    const a = Technical.analyze(hist, { tasi, benchName: BENCH.name });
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
