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

  var DEFAULTS = { costOfEquity: 9.5, terminalGrowth: 2.5, growthCap: 10, growthOverride: null, currency: "ريال" };

  var BANK_CODES = ["1010", "1020", "1030", "1050", "1060", "1080", "1120", "1140", "1150", "1180"];

  var MODEL_NAMES = {
    dcf: "التدفقات النقدية المخصومة (DCF)",
    pe: "مكرر الربحية للقطاع (P/E)",
    pb: "الدخل المتبقي (القيمة الدفترية المبررة)",
    peg: "مكرر الربحية المعدَّل بالنمو (PEG)",
    fpe: "مكرر الأرباح المتوقعة (Forward P/E)",
    pbroe: "P/B المستنتج من علاقة السوق بالعائد على الحقوق",
    ddm: "خصم التوزيعات على مرحلتين (DDM)",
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
    /* a market feed may state the type explicitly (e.g. payment networks are
       operating businesses even though Yahoo files them under Financial Services) */
    if (stock.valuationType === "financial") return true;
    if (stock.valuationType === "operating") return false;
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

    var industryPE = {};
    var byInd = {};
    rows.forEach(function (r) {
      var k = r.s.industry || "";
      if (!k) return;
      (byInd[k] = byInd[k] || []).push(r);
    });
    Object.keys(byInd).forEach(function (k) {
      var valid = byInd[k].filter(function (r) { var p = num(r.s.pe); return p > 3 && p < 40; });
      if (valid.length >= 5) industryPE[k] = pe(byInd[k]);
    });

    /* Market-implied P/B = a + b × ROE, fitted separately for financial and
       operating companies (OLS, outliers beyond 2σ removed once). */
    function fit(list) {
      var pts = list.map(function (r) { return { x: num(r.s.roe), y: num(r.s.pb) }; })
        .filter(function (q) { return q.x !== null && q.y !== null && q.x >= 0.02 && q.x <= 0.40 && q.y >= 0.3 && q.y <= 8; });
      function ols(a) {
        var n = a.length, mx = 0, my = 0, i;
        for (i = 0; i < n; i++) { mx += a[i].x; my += a[i].y; }
        mx /= n; my /= n;
        var sxy = 0, sxx = 0, syy = 0;
        for (i = 0; i < n; i++) { sxy += (a[i].x - mx) * (a[i].y - my); sxx += (a[i].x - mx) * (a[i].x - mx); syy += (a[i].y - my) * (a[i].y - my); }
        if (!sxx) return null;
        var b = sxy / sxx, c = my - b * mx;
        var sse = 0; for (i = 0; i < n; i++) { var e = a[i].y - (c + b * a[i].x); sse += e * e; }
        return { a: c, b: b, n: n, r2: syy ? 1 - sse / syy : 0, sd: Math.sqrt(sse / Math.max(1, n - 2)) };
      }
      if (pts.length < 8) return null;
      var f = ols(pts);
      if (!f) return null;
      var kept = pts.filter(function (q) { return Math.abs(q.y - (f.a + f.b * q.x)) <= 2 * f.sd; });
      if (kept.length >= 8) f = ols(kept) || f;
      return f.b > 0 && f.r2 >= 0.2 ? f : null;
    }
    var regPB = { true: fit(rows.filter(function (r) { return r.financial; })),
                  false: fit(rows.filter(function (r) { return !r.financial; })) };

    /* forward P/E of peers (price / consensus forward EPS) */
    function fwd(list) {
      return median(list.map(function (r) {
        var p = num(r.s.price), f = num(r.s.forwardEps);
        return p > 0 && f > 0 && p / f > 3 && p / f < 40 ? p / f : null;
      }));
    }
    var fwdPE = { true: fwd(rows.filter(function (r) { return r.financial; })),
                  false: fwd(rows.filter(function (r) { return !r.financial; })) };
    var fwdInd = {};
    Object.keys(byInd).forEach(function (k) {
      var n = byInd[k].filter(function (r) { return num(r.s.forwardEps) > 0; }).length;
      if (n >= 5) fwdInd[k] = fwd(byInd[k]);
    });

    return { fwdPE: fwdPE, fwdInd: fwdInd, marketPE: all, typePE: byType, sectorPE: bySector, industryPE: industryPE, regPB: regPB };
  }

  function peerPE(stock, financial, ctx) {
    if (!ctx) return { value: null, label: "" };
    if (stock.industry && ctx.industryPE && ctx.industryPE[stock.industry]) {
      return { value: ctx.industryPE[stock.industry], label: "وسيط الصناعة: " + stock.industry };
    }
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

  /* Overlay the Saudi Exchange official daily indicators (data/official_indicators.json)
     on the market feed: EPS, P/E, book value and P/B become the official ones, and the
     official trailing net income is attached to the fundamentals for the value screen.
     The Yahoo values are kept under stock.yahoo. Mutates stocks and finIndex. */
  function applyOfficial(stocks, official, finIndex, asOf) {
    if (!official) return 0;
    var n = 0;
    stocks.forEach(function (s) {
      var o = official[s.symbol];
      if (!o || !isFinite(o.eps)) return;
      /* A 2x disagreement with the feed is more likely a one-off item or a data problem
         than a real change: keep the feed and flag it for review instead of guessing. */
      var fe = num(s.eps);
      if (fe !== null && fe > 0 && o.eps > 0 && (o.eps / fe > 2 || o.eps / fe < 0.5)) {
        s.officialConflict = { eps: o.eps, pe: o.pe, date: asOf || null };
        return;
      }
      if (!s.yahoo) s.yahoo = { eps: s.eps, pe: s.pe, pb: s.pb, bookValue: s.bookValue };
      s.officialEps = o.eps; s.officialDate = asOf || null;
      s.eps = o.eps;
      s.pe = o.eps > 0 && isFinite(o.pe) ? o.pe : null;
      if (isFinite(o.bv) && o.bv > 0) { s.bookValue = o.bv; if (isFinite(o.pb)) s.pb = o.pb; }
      var f = finIndex && finIndex[s.symbol];
      if (f && isFinite(o.ni)) f.officialNI = o.ni * 1e6;
      n++;
    });
    return n;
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
    var epsOfficial = num(stock.officialEps);
    if (epsOfficial !== null) {
      /* Saudi Exchange daily indicators: newest filings, trailing 12 months */
      eps = epsOfficial;
      epsSource = "ربحية السهم الرسمية من تداول (" + (stock.officialDate || "") + ")";
    } else if (niTTM !== null && shares > 0 && fin.basis === "TTM") {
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

    var payout = num(stock.payoutRatio);
    payout = payout === null ? (dps > 0 && eps > 0 ? dps / eps : 0.5) : payout;
    payout = clamp(payout, 0.1, 0.9);

    /* Residual income (10 years, ROE fades toward Ke, 40–70% of the excess
       return persists) — rewards high-quality ROE without a fixed multiple. */
    var riValue = null, roeLR = null, persist = null;
    if (bvps > 0 && roe !== null && ke > tg) {
      var kk = ke / 100, gg = tg / 100, N = 10, bvPrev = bvps, pvRI = 0;
      /* persistence of excess return: 70% when every observed year (≥3) earned
         at least Ke + 3pp (a proven franchise), otherwise 40% */
      persist = fin && fin.roeCount >= 3 && num(fin.roeMin) !== null && fin.roeMin >= kk + 0.03 ? 0.7 : 0.4;
      roeLR = kk + (roe - kk) * persist;
      for (var t = 1; t <= N; t++) {
        var roeT = roe + (roeLR - roe) * (t - 1) / (N - 1);
        pvRI += (roeT - kk) * bvPrev / Math.pow(1 + kk, t);
        bvPrev = bvPrev * (1 + roeT * (1 - payout));
      }
      var tv = (roeLR - kk) * bvPrev / (kk - gg);
      riValue = bvps + pvRI + tv / Math.pow(1 + kk, N);
    }
    add("pb", riValue, {
      ok: "القيمة الدفترية + القيمة الحالية للعوائد الزائدة عن الخصم لمدة 10 سنوات؛ ROE " + (roe !== null ? (roe * 100).toFixed(1) : "—") +
          "% يتراجع تدريجياً نحو " + (roeLR !== null ? (roeLR * 100).toFixed(1) : "—") + "% (استمرار العائد الزائد " + (persist !== null ? persist * 100 : "—") + "%" + (persist === 0.7 ? " لثبات العائد تاريخياً" : "") + ")، واحتجاز أرباح " + ((1 - payout) * 100).toFixed(0) + "%.",
      missing: "يتطلب قيمة دفترية موجبة و ROE."
    });

    /* PEG: fair P/E = growth × 1.2 (Lynch-style, slightly above 1 for quality),
       growth taken from the earnings CAGR (3%–15%). Needs ≥ 3 years of history. */
    var gPeg = fin && num(fin.netIncomeGrowth) !== null && fin.yearsAvailable >= 3 ? clamp(fin.netIncomeGrowth * 100, 3, Math.max(15, a.growthCap)) : null;
    if (a.growthOverride !== null && a.growthOverride !== undefined) gPeg = clamp(a.growthOverride, 3, Math.max(15, a.growthCap));
    add("peg", eps > 0 && gPeg !== null ? eps * gPeg * 1.2 : null, {
      ok: "EPS × (نمو " + (gPeg !== null ? gPeg.toFixed(1) : "—") + "% × 1.2).",
      missing: "يتطلب ربحية موجبة وتاريخ نمو كافياً."
    });

    /* Forward P/E: consensus forward EPS × peer forward multiple */
    var fEps = num(stock.forwardEps);
    var fPeer = ctx && ctx.fwdPE ? ((stock.industry && ctx.fwdInd[stock.industry]) || ctx.fwdPE[financial]) : null;
    add("fpe", fEps > 0 && fPeer ? fEps * fPeer : null, {
      ok: "الربحية المتوقعة " + (fEps ? fEps.toFixed(2) : "—") + " × " + (fPeer ? fPeer.toFixed(1) : "—") + " (وسيط مكرر الأرباح المتوقعة للأقران).",
      missing: "لا تتوفر تقديرات المحللين للأرباح المتوقعة بعد (تُجلب مع التحديث القادم)."
    });

    /* Market-implied P/B from the ROE regression across peers of the same type */
    var reg = ctx && ctx.regPB ? ctx.regPB[financial] : null;
    var roeNow = num(stock.roe);
    var pbReg = reg && bvps > 0 && roeNow !== null ? bvps * Math.max(0.3, reg.a + reg.b * clamp(roeNow, 0.02, 0.40)) : null;
    add("pbroe", pbReg, {
      ok: reg ? "P/B = " + reg.a.toFixed(2) + " + " + reg.b.toFixed(1) + " × ROE الحالي (" + (roeNow * 100).toFixed(1) + "%) من " + reg.n + " شركة، R² = " + reg.r2.toFixed(2) + "." : "",
      missing: "لا تتوفر عينة كافية لعلاقة P/B والعائد على الحقوق."
    });

    /* Two-stage DDM: dividend growth fades from g to terminal growth over 5 years */
    var ddm = null;
    if (dps > 0 && ke > tg) {
      var pvD = 0, d = dps;
      for (var y2 = 1; y2 <= 5; y2++) {
        d = d * (1 + (g.value + (tg - g.value) * (y2 - 1) / 4) / 100);
        pvD += d / Math.pow(1 + ke / 100, y2);
      }
      pvD += d * (1 + tg / 100) / ((ke - tg) / 100) / Math.pow(1 + ke / 100, 5);
      ddm = pvD;
    }
    add("ddm", ddm, {
      ok: "توزيع " + (dps ? dps.toFixed(2) : "—") + " " + a.currency + "، نمو يتلاشى من " + g.value.toFixed(1) + "% إلى " + tg + "% خلال 5 سنوات، خصم " + ke + "%.",
      missing: "لا توجد توزيعات."
    });

    /* Graham number: a rule of thumb for ordinary operating companies; it
       assumes P/B ≈ 1.5 and does not suit banks or high-ROE franchises. */
    var gn = !financial && eps > 0 && bvps > 0 ? Math.sqrt(22.5 * eps * bvps) : null;
    if (!financial) add("graham", gn, {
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
      inputs: { targetMean: num(stock.targetMeanPrice), analysts: num(stock.analystCount), price: price, eps: eps, epsSource: epsSource, basis: fin ? fin.basis : null, latestPeriod: fin ? fin.latestPeriod : null, bvps: bvps, dps: dps, shares: shares, growth: g, ke: ke, terminalGrowth: tg, roe: roe, peerPE: peer }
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

  var api = { applyOfficial: applyOfficial, compute: compute, buildContext: buildContext, isFinancial: isFinancial, DEFAULTS: DEFAULTS, MODEL_NAMES: MODEL_NAMES };

  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Valuation = api;
})(typeof window !== "undefined" ? window : this);
