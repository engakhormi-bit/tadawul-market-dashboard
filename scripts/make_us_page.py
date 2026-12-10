"""Generates us/index.html from the Saudi index.html (same UI, US configuration).

Run after changing index.html so the two pages stay identical in behaviour:
    python scripts/make_us_page.py
"""

import re

SRC, DST = "index.html", "us/index.html"
s = open(SRC, encoding="utf-8").read()


def rep(old, new, count=1):
    global s
    assert s.count(old) == count, (old[:70], s.count(old))
    s = s.replace(old, new)


# ---- text
rep("<title>ميزان المرافق | السوق السعودي</title>", "<title>ميزان المرافق | عمالقة السوق الأمريكي</title>")
rep('<div class="sub">لوحة متابعة وتحليل وتقييم الأسهم السعودية — <a href="us/" style="color:#8fc7ff">السوق الأمريكي (عمالقة ≥ 500 مليار دولار) ←</a></div>',
    '<div class="sub">لوحة متابعة وتحليل وتقييم الشركات الأمريكية بقيمة سوقية ‎500‎ مليار دولار فأكثر — <a href="../" style="color:#8fc7ff">← السوق السعودي</a></div>')
rep('<div class="label">مؤشر تاسي TASI</div>', '<div class="label">مؤشر S&amp;P 500</div>')
rep('<div class="sub">السوق الرئيسية</div>', '<div class="sub">500 مليار دولار فأكثر</div>')
rep("<h2>قائمة الأسهم السعودية</h2>", "<h2>قائمة الشركات الأمريكية العملاقة</h2>")
rep("المصدر: بيانات السوق (يومياً) والقوائم المالية (أسبوعياً) من Yahoo Finance عبر GitHub Actions.<br>",
    "المصدر: Yahoo Finance عبر GitHub Actions، تُحدَّث يومياً بعد إغلاق السوق الأمريكي. تدخل الشركة أو تخرج تلقائياً حسب قيمتها السوقية (حد ‎500‎ مليار دولار مع هامش 5% لتفادي التذبذب).<br>"
    "المبالغ بالدولار الأمريكي؛ السنوات المالية لبعض الشركات لا تنتهي في ديسمبر (مثل إنفيديا ومايكروسوفت وأبل)، ولذلك يعتمد التقييم على آخر 12 شهراً (TTM).<br>")
rep("ميزان المرافق — منصة تحليلية تعليمية وليست توصية استثمارية.", "ميزان المرافق — السوق الأمريكي — منصة تحليلية تعليمية وليست توصية استثمارية.")
rep('<tr><td>القوة النسبية مقابل تاسي (3 أشهر)</td>', '<tr><td>القوة النسبية مقابل S&amp;P 500 (3 أشهر)</td>')
rep('<tr><td>مؤشر تاسي للمقارنة</td>', '<tr><td>مؤشر S&amp;P 500 للمقارنة</td>')
rep("رمز السهم: ", "الرمز: ")

# ---- data paths (served from /us/, data lives in ../data/us/)
rep('fetchJSON("data/history/TASI.json", true)', 'fetchJSON("../data/us/history/SPX.json", true)')
s = s.replace('"data/', '"../data/us/')
assert '"data/' not in s

# ---- currency
s = s.replace(" ريال", " دولار")
s = s.replace("مليون ريال", "مليون دولار")
s = s.replace("statements are stored in riyals", "statements are stored in dollars")

# ---- benchmark key, favourites key
rep("const t = payload.tasi || {};", "const t = payload.benchmark || {};")
s = s.replace('"mizan_favorites"', '"mizan_us_favorites"')

# ---- market-cap formatting (trillions)
rep('function fmtBn(x) { return isNum(x) ? fmt(Number(x) / 1e9, 1) + " مليار" : "—"; }',
    'function fmtBn(x) { return !isNum(x) ? "—" : Number(x) >= 1e12 ? fmt(Number(x) / 1e12, 2) + " تريليون" : fmt(Number(x) / 1e9, 1) + " مليار"; }')

# ---- US assumptions: Ke 9%, terminal growth 3%, growth cap 20%
s = s.replace("{ costOfEquity: 9.5, terminalGrowth: 2.5, growthOverride: null }",
              "{ costOfEquity: 9, terminalGrowth: 3, growthOverride: null }")
rep("الجدول الرئيسي يستخدم الافتراضات الأصلية (خصم 9.5% ونمو نهائي 2.5%)",
    "الجدول الرئيسي يستخدم الافتراضات الأصلية (خصم 9% ونمو نهائي 3%)")
rep('<script src="assets/valuation.js"></script>\n<script src="assets/technical.js"></script>',
    '<script src="../assets/valuation.js"></script>\n<script src="../assets/technical.js"></script>\n'
    '<script>\n'
    '/* US market configuration */\n'
    'Object.assign(Valuation.DEFAULTS, { costOfEquity: 9, terminalGrowth: 3, growthCap: 20, currency: "دولار" });\n'
    'Technical.DEFAULTS.benchName = "S&P 500";\n'
    '</script>')
rep('id="aKe" value="${assumptions.costOfEquity}"', 'id="aKe" value="${assumptions.costOfEquity}"')

rep('min="-5" max="15" id="aG"', 'min="-5" max="25" id="aG"')

open(DST, "w", encoding="utf-8").write(s)
print("wrote", DST, len(s))
