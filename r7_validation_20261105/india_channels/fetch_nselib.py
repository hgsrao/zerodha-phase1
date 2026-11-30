"""Download one nselib daily report per trading day, keeping only the 48 frozen symbols."""
import os, sys, time, warnings
import pandas as pd
warnings.filterwarnings("ignore")
KIND, OUT, DAYS, SYMS = sys.argv[1], sys.argv[2], sys.argv[3], set(sys.argv[4].split(","))
from nselib import capital_market, derivatives
os.makedirs(OUT, exist_ok=True)
ok = fail = 0
for d in [l.strip() for l in open(DAYS) if l.strip()]:
    path = os.path.join(OUT, f"{KIND}_{d}.csv")
    if os.path.exists(path):
        ok += 1; continue
    ds = pd.Timestamp(d).strftime("%d-%m-%Y")
    for attempt in range(3):
        try:
            df = (capital_market.bhav_copy_with_delivery(ds) if KIND == "delivery" else derivatives.fno_bhav_copy(ds))
            col = "SYMBOL" if "SYMBOL" in df.columns else next(c for c in df.columns if c.upper() in ("TCKRSYMB", "SYMBOL"))
            df[df[col].astype(str).str.strip().isin(SYMS)].to_csv(path, index=False); ok += 1; break
        except Exception as e:
            if attempt == 2:
                fail += 1; open(os.path.join(OUT, "FAILED.txt"), "a").write(f"{d} {repr(e)[:120]}\n")
            time.sleep(3 * (attempt + 1))
    time.sleep(0.5)
print(KIND, "ok", ok, "failed", fail)
