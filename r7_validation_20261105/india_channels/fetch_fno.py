"""Stock-futures rows (all expiries) for the 48 symbols, one CSV per trading day, one schema:
date, symbol, expiry, close, open_interest, change_in_oi, contracts_or_volume."""
import io, os, sys, time, urllib.request, warnings, zipfile
import pandas as pd
warnings.filterwarnings("ignore")
OUT, DAYS, SYMS = sys.argv[1], sys.argv[2], set(sys.argv[3].split(","))
from nselib import derivatives
os.makedirs(OUT, exist_ok=True)
NEW_FORMAT_FROM = pd.Timestamp("2024-07-08")
ok = fail = 0
for d in [l.strip() for l in open(DAYS) if l.strip()]:
    path = os.path.join(OUT, f"fno_{d}.csv")
    if os.path.exists(path):
        ok += 1; continue
    t = pd.Timestamp(d)
    for attempt in range(3):
        try:
            if t < NEW_FORMAT_FROM:
                url = (f"https://archives.nseindia.com/content/historical/DERIVATIVES/{t.year}/{t.strftime('%b').upper()}/"
                       f"fo{t.strftime('%d%b%Y').upper()}bhav.csv.zip")
                z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(
                    urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30).read()))
                df = pd.read_csv(z.open(z.namelist()[0]))
                df = df[df["INSTRUMENT"].str.strip() == "FUTSTK"]
                out = pd.DataFrame({"date": d, "symbol": df["SYMBOL"].str.strip(), "expiry": df["EXPIRY_DT"],
                                    "close": df["CLOSE"], "open_interest": df["OPEN_INT"],
                                    "change_in_oi": df["CHG_IN_OI"], "contracts_or_volume": df["CONTRACTS"]})
            else:
                df = derivatives.fno_bhav_copy(t.strftime("%d-%m-%Y"))
                df = df[df["FinInstrmTp"].astype(str).str.strip() == "STF"]
                out = pd.DataFrame({"date": d, "symbol": df["TckrSymb"].astype(str).str.strip(), "expiry": df["XpryDt"],
                                    "close": df["ClsPric"], "open_interest": df["OpnIntrst"],
                                    "change_in_oi": df["ChngInOpnIntrst"], "contracts_or_volume": df["TtlTradgVol"]})
            out[out["symbol"].isin(SYMS)].to_csv(path, index=False); ok += 1; break
        except Exception as e:
            if attempt == 2:
                fail += 1; open(os.path.join(OUT, "FAILED.txt"), "a").write(f"{d} {repr(e)[:120]}\n")
            time.sleep(3 * (attempt + 1))
    time.sleep(0.5)
print("fno ok", ok, "failed", fail)
