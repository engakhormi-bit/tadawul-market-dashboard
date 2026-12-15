/* Technical analysis engine for ميزان المرافق.
 *
 * Pure functions, no DOM: works in the browser (window.Technical) and in Node
 * (scripts/build_technical.js), so the table signal and the chart always agree.
 *
 * History format: { d:[dates], c:[closes], h?:[highs], l?:[lows], v?:[volumes] }
 * High/low/volume are optional; without them levels are built from closes.
 */
(function (root) {
  "use strict";

  /* ------------------------------------------------------------ helpers */

  function isNum(x) { return typeof x === "number" && isFinite(x); }
  function last(a) { for (var i = a.length - 1; i >= 0; i--) if (isNum(a[i])) return a[i]; return null; }
  function at(a, back) { var i = a.length - 1 - back; return i >= 0 && isNum(a[i]) ? a[i] : null; }

  function sma(values, n) {
    var out = new Array(values.length).fill(null), sum = 0;
    for (var i = 0; i < values.length; i++) {
      sum += values[i];
      if (i >= n) sum -= values[i - n];
      if (i >= n - 1) out[i] = sum / n;
    }
    return out;
  }

  function ema(values, n) {
    var out = new Array(values.length).fill(null), k = 2 / (n + 1), prev = null, start = -1;
    for (var i = 0; i < values.length; i++) {
      if (!isNum(values[i])) continue;
      if (start < 0) start = i;
      if (i - start < n - 1) continue;
      if (prev === null) {                       // seed with SMA of the first n values
        var s = 0; for (var j = i - n + 1; j <= i; j++) s += values[j];
        prev = s / n;
      } else prev = values[i] * k + prev * (1 - k);
      out[i] = prev;
    }
    return out;
  }

  /* Wilder's RSI */
  function rsi(closes, n) {
    var out = new Array(closes.length).fill(null);
    if (closes.length <= n) return out;
    var gain = 0, loss = 0;
    for (var i = 1; i <= n; i++) {
      var ch = closes[i] - closes[i - 1];
      if (ch > 0) gain += ch; else loss -= ch;
    }
    gain /= n; loss /= n;
    out[n] = loss === 0 ? 100 : 100 - 100 / (1 + gain / loss);
    for (i = n + 1; i < closes.length; i++) {
      ch = closes[i] - closes[i - 1];
      gain = (gain * (n - 1) + (ch > 0 ? ch : 0)) / n;
      loss = (loss * (n - 1) + (ch < 0 ? -ch : 0)) / n;
      out[i] = loss === 0 ? 100 : 100 - 100 / (1 + gain / loss);
    }
    return out;
  }

  function macd(closes) {
    var e12 = ema(closes, 12), e26 = ema(closes, 26);
    var line = closes.map(function (_, i) { return isNum(e12[i]) && isNum(e26[i]) ? e12[i] - e26[i] : null; });
    var sig = ema(line, 9);
    var hist = line.map(function (v, i) { return isNum(v) && isNum(sig[i]) ? v - sig[i] : null; });
    return { line: line, signal: sig, hist: hist };
  }

  /* Average true range (falls back to close-to-close moves without OHLC) */
  function atr(h, l, c, n) {
    var tr = [];
    for (var i = 1; i < c.length; i++) {
      var hi = h ? h[i] : c[i], lo = l ? l[i] : c[i];
      tr.push(Math.max(hi - lo, Math.abs(hi - c[i - 1]), Math.abs(lo - c[i - 1])));
    }
    var recent = tr.slice(-n);
    return recent.length ? recent.reduce(function (a, b) { return a + b; }, 0) / recent.length : null;
  }

  /* -------------------------------------------- support & resistance */

  /* Swing pivots: a bar whose high (low) is the highest (lowest) of k bars on
     each side. Nearby pivots are clustered; a level's strength is how many
     times price turned there. */
  function levels(hist, price, opt) {
    var k = opt.pivotWindow, lookback = opt.levelLookback;
    var n = hist.c.length, from = Math.max(0, n - lookback);
    var H = hist.h || hist.c, L = hist.l || hist.c;
    var piv = [];

    for (var i = from + k; i < n - k; i++) {
      var isHi = true, isLo = true;
      for (var j = i - k; j <= i + k; j++) {
        if (j === i) continue;
        if (H[j] > H[i]) isHi = false;
        if (L[j] < L[i]) isLo = false;
      }
      if (isHi) piv.push({ p: H[i], i: i });
      if (isLo) piv.push({ p: L[i], i: i });
    }

    piv.sort(function (a, b) { return a.p - b.p; });
    var tol = opt.clusterPct / 100, clusters = [];
    piv.forEach(function (pt) {
      var c = clusters[clusters.length - 1];
      if (c && Math.abs(pt.p - c.mean) / c.mean <= tol) {
        c.pts.push(pt);
        c.mean = c.pts.reduce(function (s, q) { return s + q.p; }, 0) / c.pts.length;
      } else clusters.push({ mean: pt.p, pts: [pt] });
    });

    var all = clusters.map(function (c) {
      var lastI = Math.max.apply(null, c.pts.map(function (q) { return q.i; }));
      return { price: c.mean, touches: c.pts.length, lastDate: hist.d[lastI], ageBars: n - 1 - lastI };
    });

    var band = opt.zonePct / 100;
    var supports = all.filter(function (x) { return x.price < price * (1 - band); })
      .sort(function (a, b) { return b.price - a.price; }).slice(0, 3);
    var resistances = all.filter(function (x) { return x.price > price * (1 + band); })
      .sort(function (a, b) { return a.price - b.price; }).slice(0, 3);

    return { supports: supports, resistances: resistances };
  }

  /* --------------------------------------------------------- analysis */

  var DEFAULTS = {
    pivotWindow: 5,       // bars on each side for a swing high/low
    levelLookback: 250,   // ~1 trading year for S/R
    clusterPct: 1.5,      // pivots within 1.5% form one level
    zonePct: 0.5,         // levels within ±0.5% of price are "at price", not above/below
    rsiLow: 40, rsiHigh: 70,
    benchName: "تاسي"     // label of the benchmark index (overridable per market)
  };

  /* Put today's market price at the end when history is older than the snapshot. */
  function withLivePrice(hist, price, date) {
    if (!hist || !hist.c || !hist.c.length || !isNum(price)) return hist;
    var lastDate = hist.d[hist.d.length - 1];
    var out = { d: hist.d.slice(), c: hist.c.slice() };
    ["h", "l", "v"].forEach(function (k) { if (hist[k]) out[k] = hist[k].slice(); });
    if (date && date > lastDate) {
      out.d.push(date); out.c.push(price);
      if (out.h) out.h.push(Math.max(price, out.c[out.c.length - 2]));
      if (out.l) out.l.push(Math.min(price, out.c[out.c.length - 2]));
      if (out.v) out.v.push(null);
    } else {
      out.c[out.c.length - 1] = price;
    }
    out.live = date && date > lastDate;
    return out;
  }

  function changeOver(closes, bars) {
    var a = at(closes, bars), b = last(closes);
    return a && b ? (b / a - 1) * 100 : null;
  }

  function relativeStrength(hist, tasi, bars) {
    if (!tasi || !tasi.c || tasi.c.length < 2) return null;
    var endDate = hist.d[hist.d.length - 1];
    var startDate = hist.d[Math.max(0, hist.d.length - 1 - bars)];
    function closeOn(h, date) {
      for (var i = h.d.length - 1; i >= 0; i--) if (h.d[i] <= date) return h.c[i];
      return null;
    }
    var s0 = closeOn(hist, startDate), s1 = last(hist.c);
    var t0 = closeOn(tasi, startDate), t1 = closeOn(tasi, endDate);
    if (!s0 || !s1 || !t0 || !t1) return null;
    return ((s1 / s0) - (t1 / t0)) * 100;
  }

  function analyze(hist, opts) {
    var o = Object.assign({}, DEFAULTS, opts || {});
    if (!hist || !hist.c || hist.c.length < 60) return null;

    var c = hist.c, n = c.length;
    var price = c[n - 1];
    var s20 = sma(c, 20), s50 = sma(c, 50), s200 = sma(c, 200);
    var r = rsi(c, 14), m = macd(c);
    var hasOHLC = !!(hist.h && hist.l), hasVol = !!(hist.v && hist.v.some(isNum));

    var year = c.slice(-250);
    var hiSrc = hasOHLC ? hist.h.slice(-250) : year, loSrc = hasOHLC ? hist.l.slice(-250) : year;
    var high52 = Math.max.apply(null, hiSrc), low52 = Math.min.apply(null, loSrc);

    var lv = levels(hist, price, o);
    var A = atr(hasOHLC ? hist.h : null, hasOHLC ? hist.l : null, c, 14);

    var v20 = null, v50 = null;
    if (hasVol) {
      var vols = hist.v.filter(isNum);
      var avg = function (a) { return a.length ? a.reduce(function (x, y) { return x + y; }, 0) / a.length : null; };
      v20 = avg(vols.slice(-20)); v50 = avg(vols.slice(-50));
    }

    var cur = {
      price: price, sma20: last(s20), sma50: last(s50), sma200: n >= 200 ? last(s200) : null,
      sma50Prev: at(s50, 20), rsi: last(r), rsiMin20: Math.min.apply(null, r.slice(-20).filter(isNum)),
      macd: last(m.line), macdSignal: last(m.signal), macdHist: last(m.hist), macdHistPrev: at(m.hist, 1)
    };

    var sup = lv.supports[0] || null, res = lv.resistances[0] || null;
    var distSupport = sup ? (price / sup.price - 1) * 100 : null;
    /* Risk is measured to the invalidation level (nearest support minus half
       an ATR), not to the support itself, so a support sitting right under
       the price does not inflate the reward/risk ratio. */
    var invalidation = sup ? sup.price - (A || 0) * 0.5 : null;
    var upside = res ? (res.price / price - 1) * 100 : null;
    var downside = invalidation ? (1 - invalidation / price) * 100 : null;
    var rr = upside !== null && downside > 0 ? upside / downside : null;
    var rs3m = relativeStrength(hist, o.tasi, 63);

    /* ---- checks: each returns pass true/false, or null when data is missing ---- */
    var checks = [
      { key: "aboveSma50", label: "السعر فوق متوسط 50 يوماً", pass: cur.sma50 ? price > cur.sma50 : null,
        value: cur.sma50, why: "يدل على أن الاتجاه القصير/المتوسط بدأ يتحسن." },
      { key: "sma50Up", label: "ميل متوسط 50 يوماً صاعد", pass: cur.sma50 && cur.sma50Prev ? cur.sma50 > cur.sma50Prev : null,
        value: cur.sma50 && cur.sma50Prev ? (cur.sma50 / cur.sma50Prev - 1) * 100 : null, unit: "%",
        why: "مقارنة بالمتوسط قبل 20 جلسة؛ الميل الصاعد يؤكد التحوّل." },
      { key: "rsiZone", label: "RSI بين " + o.rsiLow + " و " + o.rsiHigh, pass: isNum(cur.rsi) ? cur.rsi >= o.rsiLow && cur.rsi < o.rsiHigh : null,
        value: cur.rsi, why: "زخم إيجابي دون تشبّع شرائي." },
      { key: "macdBull", label: "MACD فوق خط الإشارة", pass: isNum(cur.macd) && isNum(cur.macdSignal) ? cur.macd > cur.macdSignal : null,
        value: cur.macdHist, why: "تحوّل الزخم إلى الإيجاب." },
      { key: "nearSupport", label: "السعر قريب من دعم (≤ 8%)", pass: distSupport !== null ? distSupport <= 8 : null,
        value: distSupport, unit: "%", why: "قرب الدعم يقلّل المخاطرة حتى مستوى الإبطال." },
      { key: "rr", label: "العائد/المخاطرة ≥ 1.5", pass: rr !== null ? rr >= 1.5 : (res === null && sup ? true : null),
        value: rr, why: "المسافة لأقرب مقاومة مقابل المسافة لمستوى الإبطال." },
      { key: "rs", label: "أداء أفضل من " + o.benchName + " (3 أشهر)", pass: rs3m !== null ? rs3m > 0 : null,
        value: rs3m, unit: "%", why: "القوة النسبية مقابل السوق." },
      { key: "volume", label: "سيولة آخر 20 جلسة أعلى من متوسط 50", pass: v20 && v50 ? v20 > v50 : null,
        value: v20 && v50 ? (v20 / v50 - 1) * 100 : null, unit: "%", why: "ارتفاع السيولة يدعم صحة الحركة." }
    ];

    var applicable = checks.filter(function (x) { return x.pass !== null; });
    var score = applicable.filter(function (x) { return x.pass; }).length;

    var trend;
    if (cur.sma50 && cur.sma200) {
      if (price > cur.sma50 && cur.sma50 > cur.sma200) trend = { key: "up", text: "صاعد (السعر > م50 > م200)" };
      else if (price < cur.sma50 && cur.sma50 < cur.sma200) trend = { key: "down", text: "هابط (السعر < م50 < م200)" };
      else trend = { key: "mixed", text: "متذبذب / مرحلة تحوّل" };
    } else if (cur.sma50) {
      trend = price > cur.sma50 ? { key: "up", text: "صاعد على المدى المتوسط (م200 غير متاح)" }
                                : { key: "down", text: "هابط على المدى المتوسط (م200 غير متاح)" };
    } else trend = { key: "mixed", text: "غير محدد" };

    var macdBull = isNum(cur.macd) && isNum(cur.macdSignal) && cur.macd > cur.macdSignal;
    var ratio = applicable.length ? score / applicable.length : 0;
    var signal;
    if (cur.sma50 && price > cur.sma50 && macdBull && ratio >= 0.6) signal = { key: "pos", text: "إيجابي" };
    else if (cur.sma50 && price < cur.sma50 && !macdBull && (trend.key === "down" || ratio < 0.35)) signal = { key: "neg", text: "سلبي" };
    else signal = { key: "neu", text: "محايد / انتظار تأكيد" };

    return {
      n: n, from: hist.d[0], to: hist.d[n - 1], live: !!hist.live,
      hasOHLC: hasOHLC, hasVolume: hasVol, hasTasi: rs3m !== null,
      series: { sma20: s20, sma50: s50, sma200: s200, rsi: r, macd: m },
      current: cur, high52: high52, low52: low52,
      fromHigh: (price / high52 - 1) * 100, fromLow: (price / low52 - 1) * 100,
      change: { m1: changeOver(c, 21), m3: changeOver(c, 63), m6: changeOver(c, 126), y1: changeOver(c, Math.min(250, n - 1)) },
      atr: A, atrPct: A ? A / price * 100 : null,
      supports: lv.supports, resistances: lv.resistances,
      upside: upside, downside: downside, rr: rr, rs3m: rs3m, invalidation: invalidation,
      checks: checks, score: score, applicable: applicable.length,
      trend: trend, signal: signal, options: o
    };
  }

  /* ---------------------------------------- value + technical decision */

  var VALUE_RULES = { minMargin: 15, minModels: 3, maxEarningsDrop: -20 };

  /* Stage 1: is the stock credibly undervalued? */
  function valueScreen(v, fin) {
    var r = VALUE_RULES;
    /* official trailing net income (Saudi Exchange) is newer than the Yahoo-derived TTM */
    var niT = fin ? (isNum(fin.officialNI) ? fin.officialNI : fin.netIncomeTTM) : null;
    var tests = [
      { label: "هامش أمان ≥ " + r.minMargin + "%", pass: !!v && v.margin !== null && v.margin >= r.minMargin },
      { label: r.minModels + " نماذج معتمدة على الأقل", pass: !!v && v.count >= r.minModels },
      { label: "درجة ثقة متوسطة أو عالية", pass: !!v && (v.confidence === "متوسطة" || v.confidence === "عالية") },
      { label: "بيانات حديثة (آخر 12 شهراً TTM)", pass: !!fin && (fin.basis === "TTM" || isNum(fin.officialNI)) },
      { label: "صافي ربح آخر 12 شهراً موجب", pass: isNum(niT) && niT > 0 },
      { label: "الأرباح لم تتراجع أكثر من " + Math.abs(r.maxEarningsDrop) + "% عن آخر سنة", pass:
          !!fin && isNum(niT) && isNum(fin.netIncomeFY) && fin.netIncomeFY > 0
            ? (niT / fin.netIncomeFY - 1) * 100 >= r.maxEarningsDrop : null }
    ];
    var cheap = tests[0].pass && tests[1].pass && tests[2].pass;
    var quality = tests.slice(3).every(function (t) { return t.pass !== false; });
    return { cheap: cheap, quality: quality, pass: cheap && quality, tests: tests };
  }

  /* tech may be a full analyze() result or the compact summary from technical_index.json */
  function decide(v, fin, tech) {
    var vs = valueScreen(v, fin);
    var sig = tech ? (tech.signal && tech.signal.key ? tech.signal.key : tech.signal) : null;
    var nearLow = tech ? (isNum(tech.fromLow) ? tech.fromLow <= 5 : false) : false;

    if (!vs.cheap) return { key: "out", text: "خارج نطاق الفرص", note: "لا يجتاز فلتر القيمة (هامش ≥ 15% وثقة كافية).", value: vs };
    if (!sig) return { key: "nodata", text: "قيمة — بلا بيانات فنية", note: "السهم يجتاز فلتر القيمة لكن لا تتوفر بيانات سعرية كافية.", value: vs };

    if (sig === "neg" && (!vs.quality || nearLow))
      return { key: "trap", text: "فخ قيمة محتمل", note: "رخيص لكن السعر يواصل الهبوط" + (!vs.quality ? " والأرباح تضعف" : " قرب قاع 52 أسبوعاً") + ".", value: vs };
    if (!vs.quality)
      return { key: "watchq", text: "مراقبة — جودة الأرباح", note: "رخيص فنياً ومالياً لكن أحد شروط جودة الأرباح لم يتحقق.", value: vs };
    if (sig === "pos")
      return { key: "entry", text: "فرصة مؤكدة", note: "القيمة مؤكدة والزخم الفني تحوّل إيجابياً.", value: vs };
    return { key: "watch", text: "مراقبة", note: sig === "neg" ? "القيمة جيدة لكن الاتجاه ما زال هابطاً؛ انتظر تحوّل الزخم." : "القيمة جيدة والإشارة الفنية لم تكتمل بعد.", value: vs };
  }

  /* Compact form stored in data/technical_index.json */
  function summary(a) {
    if (!a) return null;
    var r2 = function (x) { return isNum(x) ? Math.round(x * 100) / 100 : null; };
    return {
      signal: a.signal.key, trend: a.trend.key, score: a.score, of: a.applicable,
      rsi: r2(a.current.rsi), sma50: r2(a.current.sma50), sma200: r2(a.current.sma200),
      support: a.supports[0] ? r2(a.supports[0].price) : null,
      resistance: a.resistances[0] ? r2(a.resistances[0].price) : null,
      rr: r2(a.rr), fromLow: r2(a.fromLow), fromHigh: r2(a.fromHigh), rs3m: r2(a.rs3m), to: a.to
    };
  }

  var api = {
    sma: sma, ema: ema, rsi: rsi, macd: macd, atr: atr, levels: levels,
    withLivePrice: withLivePrice, analyze: analyze, valueScreen: valueScreen, decide: decide, summary: summary,
    DEFAULTS: DEFAULTS, VALUE_RULES: VALUE_RULES
  };

  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Technical = api;
})(typeof window !== "undefined" ? window : this);
