/*
 * Fair-value engine for the Tadawul dashboard.
 * Pure functions, no DOM: works in the browser (window.Valuation) and in Node.
 *
 * Inputs per stock
 *   stock : record from data/market.json
 *   fin   : record from data/fundamentals_index.json (may be null)
 * Units: roe/roa/growth are decimals (0.13); dividendYield is a percentage (5.07).
 */
(function (root) {
  "use strict";

  var DEFAULTS = { costOfEquity: 10, terminalGrowth: 2.5, growthCap: 10, growthOverride: null };

  var BANK_CODES = ["1010", "1020", "1030", "1050", "1060", "1080", "1120", "1140", "1150", "1180"];

  var MODEL_NAMES = {
    dcf: "التدفقات النقدية المخصومة (DCF)",
    pe: "مكرر الربحية للقطاع (P/E)",
    pb: "القيمة الدفترية المبررة (P/B)",
    ddm: "خصم التوزيعات (DDM)",
    graham: "رقم جراهام"
  };

  function num(x) {
    if (x === null || x === undefined || x === "") return null;
    var n = Number(x);
    return isFinite(n) ? n : null;
  }

  function clamp(x, lo, hi) { return Math.min(hi, Math.max(lo, x)); }

  function median(arr) {
    var a = arr.filter(function (x) { return x !== null && isFinite(x); }).sort(function (x, y) { return x - y; });
    if (!a.length) return null;
    var m = a.length >> 1;
    return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2;
  }

  /* Banks, insurers and other leveraged financials are valued on book value
     and dividends: free cash flow is meaningless for them. */
  function isFinancial(stock, fin) {
    var code = String(stock.symbol || "");
    if (BANK_CODES.indexOf(code) !== -1) return true;
    if (code.charAt(0) === "8") return true;
    if (/financial|insurance|bank/i.test(String(stock.sector || ""))) return true;
    if (fin && fin.leverage !== null && fin.leverage !== undefined && fin.leverage >= 6) return true;
    return false;
  }

  /* Peer medians: same sector if it has enough members, else same type,
     else the whole market. */
  function buildContext(stocks, finIndex) {
    var rows = stocks.filter(function (s) { return num(s.price) > 0; }).map(function (s) {
      var f = finIndex ? finIndex[s.symbol] : null;
      return { s: s, financial: isFinancial(s, f) };
    });

    function pe(list) {
      return median(list.map(function (r) {
        var p = num(r.s.pe);
        return p !== null && p > 3 && p < 40 ? p : null;
      }));
    }

    var all = pe(rows);
    var bySector = {};
    var byType = { true: pe(rows.filter(function (r) { return r.financial; })),
                   false: pe(rows.filter(function (r) { return !r.financial; })) };

    var groups = {};
    rows.forEach(function (r) {
      var k = r.s.sector || "";
      if (!k) return;
      (groups[k] = groups[k] || []).push(r);
    });
    Object.keys(groups).forEach(function (k) {
      var valid = groups[k].filter(function (r) { var p = num(r.s.pe); return p > 3 && p < 40; });
      if (valid.length >= 6) bySector[k] = pe(groups[k]);
    });

    return { marketPE: all, typePE: byType, sectorPE: bySector };
  }

  function peerPE(stock, financial, ctx) {
    if (!ctx) return { value: null, label: "" };
    if (stock.sector && ctx.sectorPE[stock.sector]) {
      return { value: ctx.sectorPE[stock.sector], label: "وسيط القطاع" };
    }
    var t = ctx.typePE[financial];
    if (t) return { value: t, label: financial ? "وسيط الشركات المالية" : "وسيط الشركات غير المالية" };
    return { value: ctx.marketPE, label: "وسيط السوق" };
  }

  function growthPct(fin, a) {
    if (a.growthOverride !== null && a.growthOverride !== undefined && isFinite(a.growthOverride)) {
      return { value: clamp(a.growthOverride, -5, a.growthCap), source: "مُدخَل يدوياً" };
    }
    var g = fin ? num(fin.netIncomeGrowth) : null;
    if (g === null) return { value: 4, source: "افتراضي (لا يوجد تاريخ كافٍ)" };
    return { value: clamp(g * 100, 0, a.growthCap), source: "معدل نمو الأرباح التاريخي" + (fin && fin.basis === "TTM" ? " شاملاً آخر 12 شهراً حتى " + fin.latestPeriod : "") + " (محدود بين 0 و " + a.growthCap + "%)" };
  }

  function compute(stock, fin, ctx, opts) {
    var a = Object.assign({}, DEFAULTS, opts || {});
    var price = num(stock.price);
    var financial = isFinancial(stock, fin);

    var shares = num(stock.sharesOutstanding) || (num(stock.marketCap) > 0 && price > 0 ? stock.marketCap / price : null);

    /* EPS: prefer trailing-twelve-months from the latest quarters (includes
       2026), fall back to the market feed. Guard against share-count errors. */
    var epsFeed = num(stock.eps);
    var eps = epsFeed, epsSource = "ربحية السهم من مصدر السوق";
    var niTTM = fin ? num(fin.netIncomeTTM) : null;
    if (niTTM !== null && shares > 0 && fin.basis === "TTM") {
      var epsTTM = niTTM / shares;
      var ok = epsFeed === null || epsFeed <= 0 || epsTTM <= 0 ||
               (epsTTM / epsFeed > 0.5 && epsTTM / epsFeed < 2);
      if (ok) { eps = epsTTM; epsSource = "ربحية آخر 12 شهراً (TTM حتى " + fin.latestPeriod + ")"; }
    }
    var pb = num(stock.pb);
    var bvps = pb > 0 && price > 0 ? price / pb : num(stock.bookValue);
    var dy = num(stock.dividendYield);
    var dps = dy > 0 && price > 0 ? price * dy / 100 : null;

    var g = growthPct(fin, a);
    var ke = a.costOfEquity;
    var tg = a.terminalGrowth;
    var gLong = Math.min(g.value, 4, ke - 1);       // long-run growth for Gordon models

    var roe = fin && num(fin.roeAvg) !== null ? num(fin.roeAvg) : num(stock.roe);
    var roeSource = fin && num(fin.roeAvg) !== null ? (fin.basis === "TTM" ? "متوسط ROE (سنوات + TTM)" : "متوسط ROE التاريخي") : "ROE الحالي";
    if (roe !== null) roe = clamp(roe, 0.03, 0.30);

    var peer = peerPE(stock, financial, ctx);

    var models = [];

    function add(key, value, note) {
      var v = value !== null && isFinite(value) && value > 0 ? value : null;
      var reliable = v !== null && price > 0 && v <= price * 2.5 && v >= price / 3;
      models.push({
        key: key,
        name: MODEL_NAMES[key],
        value: v,
        used: reliable,
        note: v === null ? note.missing : (reliable ? note.ok : "خارج النطاق المعقول (أكثر من 2.5× أو أقل من ⅓ السعر)، لم يُحتسب في الوسيط. " + note.ok)
      });
    }

    /* DCF (operating companies only; FCF-to-equity proxy) */
    if (!financial) {
      var fcf = fin ? num(fin.fcfAvg3) : null;
      var dcf = null;
      if (fcf > 0 && shares > 0 && ke > tg) {
        var pv = 0, cur = fcf;
        for (var y = 1; y <= 5; y++) {
          var gy = g.value + (tg - g.value) * (y - 1) / 4;   // fade to terminal growth
          cur = cur * (1 + gy / 100);
          pv += cur / Math.pow(1 + ke / 100, y);
        }
        var tv = cur * (1 + tg / 100) / ((ke - tg) / 100);
        pv += tv / Math.pow(1 + ke / 100, 5);
        dcf = pv / shares;
      }
      add("dcf", dcf, {
        ok: (fin && fin.basis === "TTM" ? "متوسط التدفق النقدي الحر (TTM + آخر سنتين ماليتين)" : "متوسط التدفق النقدي الحر لآخر 3 سنوات") + "، نمو يتلاشى من " + g.value.toFixed(1) + "% إلى " + tg + "%، خصم " + ke + "%.",
        missing: "يتطلب تدفقاً نقدياً حراً موجباً وعدد أسهم."
      });
    }

    /* Peer P/E */
    add("pe", eps > 0 && peer.value ? eps * peer.value : null, {
      ok: "EPS " + (eps ? eps.toFixed(2) : "—") + " × " + (peer.value ? peer.value.toFixed(1) : "—") + " (" + peer.label + ").",
      missing: "يتطلب ربحية موجبة للسهم."
    });

    /* Justified P/B = (ROE - g) / (ke - g) */
    var pbValue = null;
    if (bvps > 0 && roe !== null && ke > gLong) {
      pbValue = bvps * ((roe * 100 - gLong) / (ke - gLong));
    }
    add("pb", pbValue, {
      ok: "القيمة الدفترية × (ROE − g) ÷ (Ke − g) باستخدام " + roeSource + " " + (roe !== null ? (roe * 100).toFixed(1) : "—") + "%.",
      missing: "يتطلب قيمة دفترية موجبة و ROE."
    });

    /* DDM */
    var ddm = dps > 0 && ke > gLong ? dps * (1 + gLong / 100) / ((ke - gLong) / 100) : null;
    add("ddm", ddm, {
      ok: "توزيع " + (dps ? dps.toFixed(2) : "—") + " ريال، نمو طويل الأجل " + gLong.toFixed(1) + "%، خصم " + ke + "%.",
      missing: "لا توجد توزيعات."
    });

    /* Graham number */
    var gn = eps > 0 && bvps > 0 ? Math.sqrt(22.5 * eps * bvps) : null;
    add("graham", gn, {
      ok: "√(22.5 × EPS × القيمة الدفترية للسهم) — " + epsSource + ".",
      missing: "يتطلب ربحية وقيمة دفترية موجبتين."
    });

    var usedVals = models.filter(function (m) { return m.used; }).map(function (m) { return m.value; });
    var n = usedVals.length;
    var base = n >= 2 ? median(usedVals) : null;
    var low = n >= 2 ? Math.min.apply(null, usedVals) : null;
    var high = n >= 2 ? Math.max.apply(null, usedVals) : null;

    var margin = base && price > 0 ? (base - price) / price * 100 : null;

    var confidence = "غير كافية";
    if (n >= 2) {
      var spread = high / low;
      if (n >= 4 && spread <= 1.6) confidence = "عالية";
      else if (n >= 3 && spread <= 2.5) confidence = "متوسطة";
      else confidence = "منخفضة";
    }

    return {
      type: financial ? "financial" : "operating",
      models: models,
      count: n,
      low: low, base: base, high: high,
      margin: margin,
      confidence: confidence,
      verdict: verdict(margin, n),
      inputs: { price: price, eps: eps, epsSource: epsSource, basis: fin ? fin.basis : null, latestPeriod: fin ? fin.latestPeriod : null, bvps: bvps, dps: dps, shares: shares, growth: g, ke: ke, terminalGrowth: tg, roe: roe, peerPE: peer }
    };
  }

  function verdict(margin, n) {
    if (margin === null || n < 2) return { key: "none", text: "لا توجد بيانات كافية لتقدير القيمة العادلة." };
    if (margin >= 25) return { key: "deep", text: "السعر أقل بكثير من القيمة العادلة التقديرية." };
    if (margin >= 10) return { key: "under", text: "السعر أقل من القيمة العادلة التقديرية." };
    if (margin > -10) return { key: "fair", text: "السعر قريب من نطاق القيمة العادلة." };
    if (margin > -25) return { key: "over", text: "السعر أعلى من القيمة العادلة التقديرية." };
    return { key: "rich", text: "السعر أعلى بكثير من القيمة العادلة التقديرية." };
  }

  var api = { compute: compute, buildContext: buildContext, isFinancial: isFinancial, DEFAULTS: DEFAULTS, MODEL_NAMES: MODEL_NAMES };

  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Valuation = api;
})(typeof window !== "undefined" ? window : this);
