"""Does any pre-09:15-IST market channel predict the next Indian session for the 48 frozen stocks?
Target per date: equal-weight mean of (session close / session open - 1) across the 48 stocks (the
intraday move the engine trades), plus the opening gap. Split: first 2/3 of dates to look, last 1/3 held out."""
import glob, os, sys, json
import numpy as np, pandas as pd
FROZEN, RAW, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
rows = []
for path in sorted(glob.glob(os.path.join(FROZEN, "*.csv"))):
    f = pd.read_csv(path, usecols=["timestamp", "open", "close"])
    f["date"] = f["timestamp"].str[:10]
    g = f.groupby("date").agg(o=("open", "first"), c=("close", "last"))
    g["intraday"] = g["c"] / g["o"] - 1.0
    g["gap"] = g["o"] / g["c"].shift(1) - 1.0
    g["sym"] = os.path.basename(path).split("_")[1]
    rows.append(g)
panel = pd.concat(rows)
tgt = panel.groupby(level=0).agg(intraday=("intraday", "mean"), gap=("gap", "mean"),
                                 breadth=("intraday", lambda x: float((x > 0).mean())), n=("sym", "count"))
tgt.index = pd.to_datetime(tgt.index)
tgt = tgt[tgt["n"] >= 40]

def load(name):
    d = pd.read_csv(os.path.join(RAW, f"{name}.csv"))
    d["ts"] = pd.to_datetime(d["timestamp_utc"], utc=True)
    return d
feat = pd.DataFrame(index=tgt.index)
# US: session date = UTC date of the open stamp; its close (before 02:30 IST next day) is known for India date > it.
for name in ("SP500", "NASDAQ", "US_VIX", "US10Y", "DXY", "BRENT", "GOLD", "USDINR"):
    d = load(name); d["date"] = d["ts"].dt.tz_convert("America/New_York").dt.normalize().dt.tz_localize(None)
    s = d.set_index("date")["close"].astype(float).groupby(level=0).last()
    chg = (s.diff() if name in ("US10Y", "US_VIX") else s.pct_change())
    # last value strictly before the Indian date (conservative: previous US calendar day or earlier)
    feat[name] = [chg[chg.index < day].iloc[-1] if (chg.index < day).any() else np.nan for day in tgt.index]
# Asia: today's opening gap is printed before 09:15 IST (Tokyo 05:30, HK/Shanghai 07:00 IST).
for name in ("NIKKEI", "HANG_SENG", "SHANGHAI"):
    d = load(name); d["date"] = d["ts"].dt.tz_convert("Asia/Tokyo").dt.normalize().dt.tz_localize(None)
    s = d.set_index("date")[["open", "close"]].astype(float).groupby(level=0).last()
    gap = s["open"] / s["close"].shift(1) - 1.0
    feat[name + "_gap"] = gap.reindex(tgt.index)
data = pd.concat([tgt, feat], axis=1).dropna()
cut = data.index[int(len(data) * 2 / 3)]
look, hold = data[data.index < cut], data[data.index >= cut]
res = {"days": len(data), "look_days": len(look), "hold_days": len(hold), "hold_from": str(cut.date()),
       "base_intraday_mean_bp": float(data["intraday"].mean() * 1e4), "channels": {}}
for col in feat.columns:
    r = {}
    for nm, part in (("look", look), ("hold", hold)):
        r[nm + "_corr_intraday"] = float(part[col].corr(part["intraday"], method="spearman"))
        r[nm + "_corr_gap"] = float(part[col].corr(part["gap"], method="spearman"))
        q_lo, q_hi = part[col].quantile(0.2), part[col].quantile(0.8)
        r[nm + "_intraday_bp_worst20"] = float(part.loc[part[col] <= q_lo, "intraday"].mean() * 1e4)
        r[nm + "_intraday_bp_best20"] = float(part.loc[part[col] >= q_hi, "intraday"].mean() * 1e4)
    res["channels"][col] = r
json.dump(res, open(OUT, "w"), indent=1)
print(json.dumps({k: v for k, v in res.items() if k != "channels"}))
print(f"{'channel':12s} {'gap corr look/hold':>20s} {'intraday corr look/hold':>25s} {'hold intraday bp worst20/best20':>34s}")
for col, r in res["channels"].items():
    print(f"{col:12s} {r['look_corr_gap']:>9.2f} /{r['hold_corr_gap']:>6.2f}   {r['look_corr_intraday']:>12.2f} /{r['hold_corr_intraday']:>6.2f}   {r['hold_intraday_bp_worst20']:>15.1f} /{r['hold_intraday_bp_best20']:>7.1f}")
