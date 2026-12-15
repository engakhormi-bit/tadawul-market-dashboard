# تحديث المؤشرات الرسمية (أسبوعياً)

1. افتح صفحة «المؤشرات المالية اليومية» في موقع تداول:
   https://www.saudiexchange.sa/Resources/Reports-v2/DailyFinancialIndicators_ar.html
2. احفظها من المتصفح: `Ctrl+S` ← النوع **Webpage, Complete** (أو **Webpage, HTML only**)، واسم الملف `official.html`.
   - بديل: حدّد الجدول كاملاً، انسخه، والصقه في ملف نصي باسم `official.txt`.
3. من صفحة المستودع على GitHub: **Add file ← Upload files** وأفلِت الملف في هذا المجلد `inbox/` ثم **Commit**.
4. خلال دقيقة يعالجه Actions (Update Official Indicators)، ويحدّث `data/official_indicators.json`، ويحذف الملف من هنا.

إن لم تصلك النتيجة، افتح تبويب Actions وانظر السجل، أو أرسل الملف لـ Claude.
