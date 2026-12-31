"""
English / Hebrew texts for the web UI (analyze_web.py).

`T("English text {name}", name=...)` returns the Hebrew text when the current
request's language is "he", and the English text otherwise, so a missing
translation always falls back to English. The language is kept per request
(thread-local), because the web server handles each request in its own thread.
"""
import re
import threading

CTX = threading.local()
LANGS = ("en", "he")


def lang():
    return getattr(CTX, "lang", "en")


def T(text, **kw):
    s = HE.get(text, text) if lang() == "he" else text
    return s.format(**kw) if kw else s


# --------------------------------------------------------------------------
# Interface texts (key = the English text used in the code)
# --------------------------------------------------------------------------
HE = {
    # navigation and home
    "Nasdaq analysis": "ניתוח נאסד״ק",
    "Home": "בית",
    "chart": "גרף",
    "Price and volume chart of a symbol": "גרף מחיר ומחזור של נייר ערך",
    "Pick an analysis.": "בחר ניתוח.",
    "Database not available: {db}. Create it with load_csv_to_db.py.":
        "מסד הנתונים אינו זמין: {db}. צור אותו באמצעות load_csv_to_db.py.",
    "Trading days": "ימי מסחר",
    "From": "מתאריך",
    "To": "עד תאריך",
    "Securities": "ניירות ערך",
    "Price rows": "שורות מחיר",
    "Active splits": "פיצולים פעילים",
    "Language": "שפה",
    # analysis page
    "Options": "אפשרויות",
    "Run": "הרץ",
    "Reset": "איפוס",
    "(comma separated)": "(מופרד בפסיקים)",
    "Pick a date": "בחר תאריך מלוח שנה",
    "(Select all)": "(בחר הכל)",
    "All": "הכל",
    "None": "ללא",
    "selected": "נבחרו",
    "{a} to {b}": "{a} עד {b}",
    "{n} trading days": "{n} ימי מסחר",
    "{n} rows": "{n} שורות",
    "Download CSV": "הורד CSV",
    "Export table to CSV": "ייצוא הטבלה ל-CSV",
    "Show fewer columns": "הצג פחות עמודות",
    "Show all metrics": "הצג את כל המדדים",
    "No results for these options.": "אין תוצאות עבור אפשרויות אלו.",
    "Click a column header to sort.": "לחץ על כותרת עמודה כדי למיין.",
    "good": "טוב",
    "borderline": "גבולי",
    "bad": "רע",
    "Open the chart in a new tab": "פתח את הגרף בלשונית חדשה",
    "Invalid options.": "אפשרויות לא תקינות.",
    "Database error: {e}": "שגיאת מסד נתונים: {e}",
    "Internal error: {e}": "שגיאה פנימית: {e}",
    "Not found": "לא נמצא",
    "Back home": "חזרה לדף הבית",
    # chart page
    "Chart": "גרף",
    "Ticker": "סימול",
    # symbol comparison page
    "Symbol comparison": "השוואת סימולים",
    "Compare selected symbols in one chart": "השוואת סימולים נבחרים בגרף אחד",
    "Selected symbols: {n} / {max}": "סימולים נבחרים: {n} / {max}",
    "Add ticker": "הוסף סימול",
    "Add": "הוסף",
    "Delete ticker": "מחק סימול",
    "Delete": "מחק",
    "Enter a ticker.": "הזן סימול.",
    "Select a ticker to delete.": "בחר סימול למחיקה.",
    "Maximum of {max} selected symbols reached.": "הגעת למקסימום של {max} סימולים נבחרים.",
    "{t} is already in the selected symbols table.": "{t} כבר נמצא בטבלת הסימולים הנבחרים.",
    "Ticker {t} was not found in the database.": "הסימול {t} לא נמצא במסד הנתונים.",
    "No symbols selected yet. Add a ticker above.": "לא נבחרו סימולים עדיין. הוסף סימול למעלה.",
    "No price data for the selected symbols in this window.": "אין נתוני מחיר עבור הסימולים הנבחרים בטווח זה.",
    "Added": "נוסף בתאריך",
    "Action": "פעולה",
    "Upper: Close price line": "חלק עליון: קו מחיר סגירה",
    "Bottom bars: volume (shares) line": "חלק תחתון: קו מחזור (מניות)",
    # online analysis box (chart page)
    "Online analysis": "ניתוח אונליין",
    "Analysis of {t} (daily data, 1 year)": "ניתוח של {t} (נתונים יומיים, שנה)",
    "Analysis failed: {e}": "הניתוח נכשל: {e}",
    "Loading analysis...": "טוען ניתוח...",
    "As of": "נכון ל־",
    "Last close": "סגירה אחרונה",
    "5-day return %": "תשואה 5 ימים %",
    "21-day return %": "תשואה 21 ימים %",
    "Vs 20-day average %": "מול ממוצע 20 יום %",
    "Vs 50-day average %": "מול ממוצע 50 יום %",
    "RSI (14)": "RSI (14)",
    "From 1-year high %": "מהשיא של שנה %",
    "Above 1-year low %": "מעל השפל של שנה %",
    "Drop from peak %": "ירידה מהשיא %",
    "Max drawdown %": "ירידה מקסימלית %",
    "Annualized volatility %": "תנודתיות שנתית %",
    "Volume vs 20-day average (x)": "מחזור מול ממוצע 20 יום (x)",
    "Market cap": "שווי שוק",
    "Fundamentals (FMP)": "נתוני יסוד (FMP)",
    "Analyst grades (FMP)": "דירוגי אנליסטים (FMP)",
    "Last 90 days: {n} grade actions, {u} upgrades, {d} downgrades":
        "90 הימים האחרונים: {n} פעולות דירוג, {u} העלאות, {d} הורדות",
    "Note": "הערה",
    "Ratios and analyst data are not available for this symbol on the current FMP plan.":
        "יחסים ונתוני אנליסטים אינם זמינים לסימול זה בתוכנית ה־FMP הנוכחית.",
    "Sector": "סקטור",
    "Industry": "תעשייה",
    "P/E (TTM)": "מכפיל רווח (TTM)",
    "P/S (TTM)": "מכפיל מכירות (TTM)",
    "P/B (TTM)": "מכפיל הון (TTM)",
    "Gross margin %": "שיעור רווח גולמי %",
    "Net margin %": "שיעור רווח נקי %",
    "Debt to equity": "חוב להון",
    "Current ratio": "יחס שוטף",
    "Dividend yield %": "תשואת דיבידנד %",
    "Piotroski score (0-9)": "ציון פיוטרוסקי (0-9)",
    "Altman Z-score": "ציון אלטמן Z",
    "Analyst consensus": "קונצנזוס אנליסטים",
    "Analyst price target": "מחיר יעד אנליסטים",
    "buy": "קנייה", "hold": "החזק", "sell": "מכירה",
    "Flags": "דגלים",
    "Key takeaways": "מסקנות עיקריות",
    "Momentum vs. extension: trading {a:.1f}% below its 1-year high (and "
    "{b:.1f}% above the low), so trend strength is intact but pullback "
    "risk is elevated.":
        "מומנטום מול מתיחת יתר: נסחר {a:.1f}% מתחת לשיא של שנה (ו־{b:.1f}% מעל השפל), "
        "ולכן עוצמת המגמה נשמרת אך הסיכון לתיקון מוגבר.",
    "Drawdown regime: currently {a:.1f}% off its peak (max drawdown in the "
    "window {b:.1f}%), putting it in repair/rebound territory.":
        "משטר ירידה: כרגע {a:.1f}% מתחת לשיא (ירידה מקסימלית בתקופה {b:.1f}%), "
        "כלומר בשלב התאוששות/ריבאונד.",
    "Mid-range positioning: {a:.1f}% below the 1-year high and {b:+.1f}% "
    "over about 1 month.":
        "מיקום באמצע הטווח: {a:.1f}% מתחת לשיא של שנה ו־{b:+.1f}% בכחודש האחרון.",
    "Mid-range positioning: {a:.1f}% below the 1-year high.":
        "מיקום באמצע הטווח: {a:.1f}% מתחת לשיא של שנה.",
    "above both the 20-day and 50-day averages": "מעל שני הממוצעים (20 ו־50 יום)",
    "below both the 20-day and 50-day averages": "מתחת לשני הממוצעים (20 ו־50 יום)",
    "mixed versus the 20-day and 50-day averages": "מעורב מול הממוצעים (20 ו־50 יום)",
    "Trend: {t} ({a:+.1f}% vs 20-day average, {b:+.1f}% vs 50-day "
    "average; RSI14 {r}).":
        "מגמה: {t} ({a:+.1f}% מול ממוצע 20 יום, {b:+.1f}% מול ממוצע 50 יום; RSI14 {r}).",
    "Volatility: extreme annualized volatility ({v:.0f}%) - expect sharp gaps "
    "and favor limit orders and smaller sizing.":
        "תנודתיות: תנודתיות שנתית קיצונית ({v:.0f}%) - צפו לפערים חדים, העדיפו הוראות לימיט "
        "וגודל פוזיציה קטן.",
    "Volatility: elevated annualized volatility ({v:.0f}%) - wide stops or "
    "position caps matter.":
        "תנודתיות: תנודתיות שנתית גבוהה ({v:.0f}%) - חשובים סטופים רחבים או הגבלת גודל פוזיציה.",
    "Volatility: moderate annualized volatility ({v:.0f}%).":
        "תנודתיות: תנודתיות שנתית מתונה ({v:.0f}%).",
    "Volume: heavy participation ({v:.2f}x the 20-day average), signaling "
    "strong conviction or event flow.":
        "מחזור: השתתפות גבוהה ({v:.2f} פעמים הממוצע ל־20 יום), מצביעה על שכנוע חזק או זרימת אירוע.",
    "Volume: light participation ({v:.2f}x the 20-day average), so moves "
    "can be noisy.":
        "מחזור: השתתפות נמוכה ({v:.2f} פעמים הממוצע ל־20 יום), ולכן התנועות עשויות להיות רועשות.",
    "Size check: market cap about {m:,.1f}M; still verify dilution and "
    "filings for small caps.":
        "בדיקת גודל: שווי שוק של כ־{m:,.1f} מיליון; עדיין יש לבדוק דילול ודיווחים בחברות קטנות.",
    "Data caveat: market cap was not returned; verify sizing and float in "
    "filings.":
        "הסתייגות נתונים: שווי השוק לא הוחזר; יש לוודא גודל ומניות ציבור בדיווחים.",
    "Extreme volatility (above 80% a year)": "תנודתיות קיצונית (מעל 80% בשנה)",
    "Overbought (RSI 70 or more)": "קנייה יתר (RSI 70 ומעלה)",
    "Oversold (RSI 30 or less)": "מכירת יתר (RSI 30 ומטה)",
    "Near the 1-year high (within 10%)": "קרוב לשיא של שנה (עד 10%)",
    "Volume spike (2x the 20-day average or more)": "זינוק במחזור (פי 2 ויותר מהממוצע ל־20 יום)",
    "Rule-based flags only, not financial advice.": "דגלים מבוססי כללים בלבד, לא ייעוץ פיננסי.",

    "Last N trading days": "N ימי המסחר האחרונים",
    "Days must be a whole number from 1 to {max}.":
        "מספר הימים חייב להיות מספר שלם בין 1 ל־{max}.",
    "Enter a ticker to chart.": "הזן סימול להצגת גרף.",
    "The database has no price data.": "במסד הנתונים אין נתוני מחירים.",
    "No data for {t} between {a} and {b}.": "אין נתונים עבור {t} בין {a} ל־{b}.",
    " It has {n} days outside this window.": " יש לו {n} ימים מחוץ לחלון זה.",
    " The ticker is not in the database.": " הסימול אינו קיים במסד הנתונים.",
    "{k} of the last {n} trading days have no data for {t} (shown shaded).":
        "ב־{k} מתוך {n} ימי המסחר האחרונים אין נתונים עבור {t} (מוצגים מוצללים).",
    "last {n} trading days in the database ({k} with data)":
        "{n} ימי המסחר האחרונים במסד הנתונים ({k} עם נתונים)",
    "Up day (close above open)": "יום עלייה (סגירה מעל הפתיחה)",
    "Down day (close below open)": "יום ירידה (סגירה מתחת לפתיחה)",
    "Unchanged day": "יום ללא שינוי",
    "Close price line": "קו מחיר הסגירה",
    "Wick: day low to day high": "פתיל: מהנמוך ליום ועד הגבוה ליום",
    "Bottom bars: volume (shares)": "עמודות תחתונות: מחזור מסחר (מניות)",
    "No data that day": "אין נתונים באותו יום",
    "no data for this symbol": "אין נתונים לסימול זה",
    "{d}: no data for this symbol": "{d}: אין נתונים לסימול זה",
    "Date": "תאריך", "Open": "פתיחה", "High": "גבוה", "Low": "נמוך",
    "Close": "סגירה", "Change": "שינוי", "Volume": "מחזור",
    "Value traded": "ערך הנסחר", "Raw close": "סגירה גולמית",
    "Raw volume": "מחזור גולמי", "Split factor": "פקטור פיצול",
    "start of chart": "תחילת הגרף",
    "{p} since {d} close": "{p} מאז סגירת {d}",
    "Change: {since}": "שינוי: {since}",
    ("Prices and volume are split-adjusted with the active rows of the <b>splits</b> "
     "table; <b>Raw</b> columns are as traded. Change is versus the previous day shown. "
     "Hover a candle for its values and its % change since the first close in the chart."):
        ("המחירים והמחזור מתואמים לפיצולים לפי השורות הפעילות בטבלת <b>splits</b>; "
         "עמודות <b>הגולמיות</b> הן כפי שנסחרו. השינוי הוא ביחס ליום הקודם המוצג. "
         "העבר את העכבר מעל נר כדי לראות את ערכיו ואת השינוי באחוזים מאז הסגירה "
         "הראשונה בגרף."),
}

# --------------------------------------------------------------------------
# Analyses: menu title and description
# --------------------------------------------------------------------------
ANALYSIS_HE = {
    "top-investments": (
        "מחזור כספי מוביל",
        "N הסימולים המובילים לפי סך המחזור הכספי שנסחר (סכום סגירה × מחזור) בין שני תאריכים"),
    "top-growth": (
        "צמיחה מובילה",
        "N הסימולים המובילים לפי צמיחה באחוזים של מחיר הסגירה המתואם לפיצולים, "
        "מהיום הראשון ועד האחרון שיש להם נתונים בטווח"),
    "splits": (
        "פיצולי מניות",
        "פיצולי מניות שהוחלו על המחירים: שזוהו (היוריסטית) וידניים, פעילים או נדחים"),
    "data-quality": (
        "איכות נתונים",
        "לכל יום מסחר: שורות שנטענו, וסימולים שיש להם נתונים בימים קודמים ומאוחרים "
        "אך לא ביום זה (נתונים חסרים)"),
    "screen": (
        "סינון טכני",
        "סינון טכני עם 9 קריטריונים (מגמה, מומנטום, חוזק יחסי, מחזור, פריצה, תנודתיות, "
        "סיכון, נזילות, עקביות) על מחירים מתואמים לפיצולים, נכון ליום האחרון בטווח"),
    "range-position": (
        "מרחק משיא ושפל",
        "מרחק הסגירה האחרונה משיא ומשפל הטווח, עם אינדיקציה אם המניה מתאוששת או צוללת: "
        "near_high, recovering, bottoming, diving (סגירות מתואמות לפיצולים)"),
    "reversal-detection": (
        "זיהוי היפוך מגמה",
        "זיהוי היפוך עם 6 אותות: ירידה שבועית רצופה ואחריה ימי עלייה, שפל גבוה יותר "
        "אחרי שפל חדש, מעבר מירידות יומיות לעלייה, עלייה במחיר עם גידול במחזור, פריצה "
        "מעל ממוצע נע וחציית ממוצע מהיר מעל איטי (מתואם לפיצולים, נכון ליום האחרון בטווח)"),
    "reversal": (
        "היפוך מגמה",
        "סימולים שירדו מ-Z עד Y ימי מסחר אחורה ועלו מאז (Y הימים האחרונים), עם סגירה "
        "אחרונה מעל V; סגירות מתואמות לפיצולים"),
}

# --------------------------------------------------------------------------
# Option descriptions (key = argparse help text, with %% written as %)
# --------------------------------------------------------------------------
HELP_HE = {
    "first day, YYYY-MM-DD (default: first day in the database)":
        "היום הראשון (ברירת מחדל: היום הראשון במסד הנתונים)",
    "last day, YYYY-MM-DD (default: last day in the database)":
        "היום האחרון (ברירת מחדל: היום האחרון במסד הנתונים)",
    "how many symbols (default 10)": "כמה סימולים להציג (ברירת מחדל 10)",
    "only these security types (default: all)":
        "רק סוגי ניירות ערך אלה (ברירת מחדל: הכול)",
    "only these exchanges, e.g. Nasdaq NYSE 'NYSE Arca' (default: all)":
        "רק בורסות אלה, למשל Nasdaq NYSE 'NYSE Arca' (ברירת מחדל: הכול)",
    ("only symbols with data on every trading day of the range (default: symbols with "
     "missing days are ranked on the days they have; the `missing` column shows how "
     "many are absent)"):
        ("רק סימולים עם נתונים בכל ימי המסחר בטווח (ברירת מחדל: סימולים עם ימים חסרים "
         "מדורגים לפי הימים שיש להם; העמודה `missing` מראה כמה ימים חסרים)"),
    "symbol needs at least N trading days with data in the range (default 2, the minimum to measure growth)":
        "לסימול נדרשים לפחות N ימי מסחר עם נתונים בטווח (ברירת מחדל 2, המינימום למדידת צמיחה)",
    "ignore symbols whose first close is below this price (default 0: no filter; use e.g. 1 to drop penny stocks)":
        "התעלם מסימולים שהסגירה הראשונה שלהם נמוכה ממחיר זה (ברירת מחדל 0: ללא סינון; "
        "למשל 1 כדי להסיר מניות פני)",
    "do not adjust for stock splits (default: prices are adjusted with the active rows of the `splits` table)":
        "אל תתאם לפיצולי מניות (ברירת מחדל: המחירים מתואמים לפי השורות הפעילות בטבלת `splits`)",
    "three moving-average lengths in trading days, short to long (default 20 50 100)":
        "שלושה אורכי ממוצע נע בימי מסחר, מהקצר לארוך (ברירת מחדל 20 50 100)",
    "three return horizons in trading days (default 20 60 120)":
        "שלושה אופקי תשואה בימי מסחר (ברירת מחדל 20 60 120)",
    "index proxy for relative strength (default QQQ)":
        "נייר ייחוס לחוזק יחסי (ברירת מחדל QQQ)",
    "days for average volume and average dollar volume (default 20)":
        "ימים לחישוב מחזור ממוצע ומחזור כספי ממוצע (ברירת מחדל 20)",
    "days for the rolling high used for the breakout test (default 60)":
        "ימים לשיא הנע המשמש לבדיקת הפריצה (ברירת מחדל 60)",
    "breakout passes when the close is within PCT% of the high (default 5)":
        "הפריצה עוברת כשהסגירה במרחק של עד PCT% מהשיא (ברירת מחדל 5)",
    "ATR period in trading days (default 14)": "תקופת ATR בימי מסחר (ברירת מחדל 14)",
    "volatility passes when ATR% is at most PCT (default 5)":
        "התנודתיות עוברת כש-ATR% הוא לכל היותר PCT (ברירת מחדל 5)",
    "risk passes when the worst fall from a peak in the range is at most PCT% (default 20)":
        "הסיכון עובר כשהירידה הגרועה ביותר משיא בטווח היא לכל היותר PCT% (ברירת מחדל 20)",
    "liquidity passes when average daily close x volume is at least USD (default 1,000,000)":
        "הנזילות עוברת כשממוצע יומי של סגירה × מחזור הוא לפחות USD (ברירת מחדל 1,000,000)",
    "days used for the share of rising days (default 20)":
        "ימים לחישוב חלקם של ימי העלייה (ברירת מחדל 20)",
    "consistency passes when at least PCT% of those days rose and the 5-day return is positive (default 55)":
        "העקביות עוברת כשלפחות PCT% מהימים האלה עלו ותשואת 5 הימים חיובית (ברירת מחדל 55)",
    "only symbols that pass at least N criteria (default 0)":
        "רק סימולים שעוברים לפחות N קריטריונים (ברירת מחדל 0)",
    "W: number of consecutive weekly closes (5 trading days apart) that fell before the bounce (default 3)":
        "W: מספר סגירות שבועיות רצופות (במרחק 5 ימי מסחר) שירדו לפני ההתאוששות (ברירת מחדל 3)",
    "U: number of consecutive rising days after the decline (default 3)":
        "U: מספר ימי עלייה רצופים אחרי הירידה (ברירת מחדל 3)",
    "N: window in trading days searched for the earlier low (default 60)":
        "N: חלון בימי מסחר לחיפוש השפל הקודם (ברירת מחדל 60)",
    "R: the last R trading days form the recent low, which must be higher than the earlier low (default 10)":
        "R: R ימי המסחר האחרונים יוצרים את השפל האחרון, שחייב להיות גבוה מהשפל הקודם (ברירת מחדל 10)",
    "D: falling days in a row that must end with a rising day (default 3)":
        "D: ימי ירידה רצופים שחייבים להסתיים ביום עלייה (ברירת מחדל 3)",
    "V: price and average volume of the last V days are compared with the V days before (default 5)":
        "V: המחיר והמחזור הממוצע של V הימים האחרונים מושווים ל-V הימים שלפניהם (ברירת מחדל 5)",
    "N: the close breaks above the N-day moving average (default 20)":
        "N: הסגירה פורצת מעל הממוצע הנע של N ימים (ברירת מחדל 20)",
    "F: fast moving average that crosses above the slow one (default 20)":
        "F: ממוצע נע מהיר שחוצה מעל האיטי (ברירת מחדל 20)",
    "S: slow moving average, must be greater than F (default 50)":
        "S: ממוצע נע איטי, חייב להיות גדול מ-F (ברירת מחדל 50)",
    "L: a breakout or cross counts when it happened within the last L trading days (default 5)":
        "L: פריצה או חציה נחשבות אם קרו ב-L ימי המסחר האחרונים (ברירת מחדל 5)",
    "only symbols that show at least N of the 6 signals (default 1)":
        "רק סימולים עם לפחות N מתוך 6 האותות (ברירת מחדל 1)",
    "only these signals (default: all)": "רק אותות אלה (ברירת מחדל: הכול)",
    "recent trend: the close is compared with the close N trading days earlier (default 5)":
        "מגמה אחרונה: הסגירה מושווית לסגירה לפני N ימי מסחר (ברירת מחדל 5)",
    ("a symbol counts as fallen when its close is at least PCT% below the high of the "
     "range; otherwise it is near_high (default 10)"):
        ("סימול נחשב כנפל כשהסגירה שלו נמוכה לפחות ב-PCT% משיא הטווח; אחרת האות הוא "
         "near_high (ברירת מחדל 10)"),
    ("a fallen symbol is recovering when its close is at least PCT% above the low of the "
     "range and the recent trend is up (default 5)"):
        ("סימול שנפל מתאושש כשהסגירה שלו גבוהה לפחות ב-PCT% משפל הטווח והמגמה האחרונה "
         "עולה (ברירת מחדל 5)"),
    "the last close must be above this price (default 0)":
        "הסגירה האחרונה חייבת להיות מעל מחיר זה (ברירת מחדל 0)",
    "limit the list to the N strongest risers (default: all)":
        "הגבל את הרשימה ל-N העולים החזקים ביותר (ברירת מחדל: הכול)",
    "Y: the price must have risen over the last Y trading days (default 5)":
        "Y: המחיר חייב לעלות ב-Y ימי המסחר האחרונים (ברירת מחדל 5)",
    "Z: before that, from Z to Y trading days ago, the price must have fallen; Z must be greater than Y (default 10)":
        "Z: לפני כן, מ-Z עד Y ימי מסחר אחורה, המחיר חייב לרדת; Z חייב להיות גדול מ-Y (ברירת מחדל 10)",
    "rank by the STRS score (ties: confirmation score) instead of the default order; --top is then applied after scoring":
        "דירוג לפי ציון STRS (בשוויון: ציון האישור) במקום הסדר ברירת המחדל; --top חל אחרי החישוב",
    "V: the last close must be above this price (default 0)":
        "V: הסגירה האחרונה חייבת להיות מעל מחיר זה (ברירת מחדל 0)",
}

# --------------------------------------------------------------------------
# Column headers and cell values
# --------------------------------------------------------------------------
COL_HE = {
    "rank": "דירוג", "ticker": "סימול", "name": "שם", "exchange": "בורסה", "type": "סוג",
    "total_value_traded": "סך מחזור כספי", "total_shares": "סך מניות", "days": "ימים",
    "missing": "חסרים", "avg_price": "מחיר ממוצע", "current_price": "מחיר נוכחי",
    "first_day": "יום ראשון",
    "last_day": "יום אחרון", "first_close": "סגירה ראשונה", "last_close": "סגירה אחרונה",
    "growth_pct": "צמיחה %", "trade_date": "תאריך", "source": "מקור", "status": "סטטוס",
    "factor": "פקטור", "ratio_old_per_new": "יחס (ישן לחדש)", "rows": "שורות",
    "gaps": "פערים", "securities_total": "סה״כ ניירות", "history": "היסטוריה",
    "close": "סגירה", "passed": "עברו", "computable": "ניתנים לחישוב",
    "ret_5d": "תשואה 5 ימים", "day_chg": "שינוי יומי", "vol_ratio": "מחזור / ממוצע",
    "ret_21d": "תשואה 21 ימים", "rsi": "RSI", "strs": "STRS", "confirm": "אישור",
    "strs_class": "סיווג STRS",
    "dist_high": "מרחק משיא", "atr_pct": "ATR %", "max_dd": "ירידה מקסימלית",
    "up_pct": "ימי עלייה", "liquidity": "נזילות", "close_start": "סגירה בתחילה",
    "close_turn": "סגירה בנקודת המפנה", "close_last": "סגירה אחרונה",
    "fall_pct": "ירידה %", "rise_pct": "עלייה %", "net_pct": "נטו %",
    "period_high": "שיא תקופה", "high_day": "יום השיא", "period_low": "שפל תקופה",
    "low_day": "יום השפל", "from_high_pct": "מרחק משיא %", "from_low_pct": "מרחק משפל %",
    "range_pos_pct": "מיקום בטווח %", "trend_pct": "מגמה אחרונה %", "signal": "אינדיקציה",
    "low_prev": "שפל קודם", "low_recent": "שפל אחרון", "vol_chg_pct": "שינוי מחזור %",
    "sma_break": "ממוצע פריצה", "sma_fast": "ממוצע מהיר", "sma_slow": "ממוצע איטי",
    "ok_decline_up": "ירידה ואז עלייה", "ok_higher_low": "שפל גבוה יותר",
    "ok_daily_turn": "מעבר יומי", "ok_volume_up": "עלייה עם מחזור",
    "ok_golden_cross": "חציית ממוצעים",
    "ok_trend": "מגמה", "ok_momentum": "מומנטום", "ok_rel_strength": "חוזק יחסי",
    "ok_volume": "מחזור מסחר", "ok_breakout": "פריצה", "ok_volatility": "תנודתיות",
    "ok_risk": "סיכון", "ok_liquidity": "נזילות", "ok_consistency": "עקביות",
}

VALUE_HE = {
    "type": {"stock": "מניה", "etf": "קרן סל", "warrant": "כתב אופציה", "right": "זכות",
             "unit": "יחידה", "unknown": "לא ידוע"},
    "status": {"active": "פעיל", "rejected": "נדחה"},
    "source": {"detected": "זוהה", "manual": "ידני"},
    "flag": {"Y": "כן", "N": "לא"},
    "signal": {"near_high": "ליד השיא", "recovering": "מתאושש", "bottoming": "מגבש תחתית",
               "diving": "צולל"},
    "strs_class": {"strong": "מועמדת חזקה", "interesting": "מועמדת מעניינת",
                   "watch": "מעקב", "weak": "חלשה", "rejected": "פסילה"},
}
VALUE_HE["security_type"] = VALUE_HE["type"]

CRITERIA_HE = {"decline_up": "ירידה ואז עלייה", "higher_low": "שפל גבוה יותר",
               "daily_turn": "מעבר יומי", "volume_up": "עלייה עם מחזור",
               "golden_cross": "חציית ממוצעים", "trend": "מגמה", "momentum": "מומנטום", "rel_strength": "חוזק יחסי",
               "volume": "מחזור מסחר", "breakout": "פריצה", "volatility": "תנודתיות",
               "risk": "סיכון", "liquidity": "נזילות", "consistency": "עקביות"}


def col_label(col):
    return COL_HE.get(col)


def value_text(col, v):
    """Hebrew display text for an enumerated cell value, or None."""
    if lang() != "he":
        return None
    group = "flag" if col.startswith("ok_") else col
    return VALUE_HE.get(group, {}).get(str(v))


def analysis_title(name, description):
    """(menu title, description) for the current language."""
    if lang() == "he" and name in ANALYSIS_HE:
        return ANALYSIS_HE[name]
    return name, description


def help_text(text):
    text = (text or "").replace("%%", "%")
    return HELP_HE.get(text, text) if lang() == "he" else text


# --------------------------------------------------------------------------
# Messages produced by analyze.py (patterns -> Hebrew templates)
# --------------------------------------------------------------------------
def _criteria(m):
    return ", ".join(CRITERIA_HE.get(x.strip(), x.strip()) for x in m.split(","))


_MSG = [
    (r"Closes compared: (?P<a>.+?) \(Z=(?P<z>\d+) days ago\), (?P<b>.+?) "
     r"\(Y=(?P<y>\d+) days ago\), (?P<c>.+?) \(last day\)",
     lambda m: f"סגירות שהושוו: {m['a']} (Z={m['z']} ימים אחורה), {m['b']} "
               f"(Y={m['y']} ימים אחורה), {m['c']} (היום האחרון)"),
    (r"Not computable with (?P<n>\d+) trading days of history \(shorten the windows, "
     r"e\.g\. (?P<ex>.+?)\): (?P<lst>.+)",
     lambda m: f"לא ניתן לחשב עם {m['n']} ימי מסחר של היסטוריה (קצר את החלונות, "
               f"למשל {m['ex']}): {_criteria(m['lst'])}"),
    (r"Note: benchmark (?P<b>\S+) has no data on (?P<d>.+?); relative strength cannot "
     r"be computed\.",
     lambda m: f"הערה: לנייר הייחוס {m['b']} אין נתונים ב-{m['d']}; לא ניתן לחשב חוזק יחסי."),
    (r"Database (?P<db>.+) not found\. Create it with load_csv_to_db\.py\.",
     lambda m: f"מסד הנתונים {m['db']} לא נמצא. צור אותו באמצעות load_csv_to_db.py."),
    (r"The database has no price data\. Load CSV files first\.",
     lambda m: "במסד הנתונים אין נתוני מחירים. טען תחילה קובצי CSV."),
    (r"--from must not be after --to\.",
     lambda m: "תאריך ההתחלה אינו יכול להיות אחרי תאריך הסיום."),
    (r"--top must be at least 1\.", lambda m: "--top חייב להיות לפחות 1."),
    (r"No trading days in that range\.", lambda m: "אין ימי מסחר בטווח זה."),
    (r"--rise-days \(Y\) must be at least 1 and --fall-days \(Z\) greater than Y\.",
     lambda m: "--rise-days (Y) חייב להיות לפחות 1 ו---fall-days (Z) חייב להיות גדול מ-Y."),
    (r"Z = (?P<z>\d+) trading days ago needs at least (?P<n>\d+) trading days in the "
     r"range; it has (?P<h>\d+)\.",
     lambda m: f"Z = {m['z']} ימי מסחר אחורה דורש לפחות {m['n']} ימי מסחר בטווח; "
               f"בטווח יש {m['h']}."),
    (r"(?P<f>--[\w-]+): enter all three values or leave them blank\.",
     lambda m: f"{m['f']}: הזן את שלושת הערכים או השאר ריק."),
    (r"(?P<f>--[\w-]+): enter a date as dd/mm/yyyy\.",
     lambda m: f"{m['f']}: הזן תאריך בפורמט dd/mm/yyyy."),
]


def tr_msg(text):
    """Translate a message from analyze.py (line by line) when the language is Hebrew."""
    if lang() != "he" or not text:
        return text
    out = []
    for line in str(text).splitlines():
        for pattern, make in _MSG:
            m = re.fullmatch(pattern, line.strip())
            if m:
                line = make(m)
                break
        out.append(line)
    return "\n".join(out)
