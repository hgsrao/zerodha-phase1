import csv, json, sys, time, urllib.request, urllib.parse, os
from datetime import datetime, timezone
OUT = sys.argv[1]
SYMBOLS = {"NIFTY_BANK": "^NSEBANK", "NIFTY_IT": "^CNXIT", "NIFTY_AUTO": "^CNXAUTO", "NIFTY_METAL": "^CNXMETAL",
           "NIFTY_PHARMA": "^CNXPHARMA", "NIFTY_FMCG": "^CNXFMCG", "NIFTY_ENERGY": "^CNXENERGY",
           "NIFTY_MIDCAP": "^NSEMDCP50", "INDIA_VIX_D": "^INDIAVIX"}
p1 = int(datetime(2023, 1, 1, tzinfo=timezone.utc).timestamp()); p2 = int(datetime(2026, 8, 26, tzinfo=timezone.utc).timestamp())
for name, sym in SYMBOLS.items():
    url = f"https://query2.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?period1={p1}&period2={p2}&interval=1d"
    for attempt in range(5):
        try:
            d = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30))
            r = d["chart"]["result"][0]; q = r["indicators"]["quote"][0]
            rows = [(datetime.fromtimestamp(t, tz=timezone.utc).isoformat(), o, h, l, c)
                    for t, o, h, l, c in zip(r["timestamp"], q["open"], q["high"], q["low"], q["close"]) if c is not None]
            with open(os.path.join(OUT, f"{name}.csv"), "w", newline="") as f:
                w = csv.writer(f); w.writerow(["timestamp_utc", "open", "high", "low", "close"]); w.writerows(rows)
            print(name, sym, len(rows), rows[0][0][:10], rows[-1][0][:10], flush=True); break
        except Exception as e:
            print(name, "retry", attempt, repr(e)[:90], flush=True); time.sleep(10 * (attempt + 1))
    time.sleep(4)
