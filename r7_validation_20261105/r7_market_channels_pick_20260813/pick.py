"""Pick the stock the market channels rank best for one session, using only pre-session data,
and check the same picking rule walk-forward over the previous year."""
import glob, os, sys, json
import numpy as np, pandas as pd
sys.path.insert(0, "/home/user/r7")
from revision7_avr.r7_market_channels import channel_scores, CHANNEL_SIGNS
FROZEN, CH, DAY, OUT = sys.argv[1], sys.argv[2], pd.Timestamp(sys.argv[3]), sys.argv[4]
intr = {}
for path in sorted(glob.glob(os.path.join(FROZEN, "*.csv"))):
    sym = os.path.basename(path).split("_minute_")[0].replace("NSE_", "")
    f = pd.read_csv(path, usecols=["timestamp", "open", "close"])
    f["date"] = pd.to_datetime(f["timestamp"].str[:10])
    g = f.groupby("date").agg(o=("open", "first"), c=("close", "last"))
    intr[sym] = g["c"] / g["o"] - 1.0
R = pd.DataFrame(intr).sort_index()                       # intraday open->close return, date x symbol
_, z = channel_scores(CH, R.index)
X = z.apply(lambda c: c * CHANNEL_SIGNS[c.name]).fillna(0.0)     # signed channel z, known pre-open
X["const"] = 1.0
LAM = 5.0                                                 # ridge penalty, fixed (not tuned)

def fit_predict(train_X, train_y, x_today):
    A = train_X.values; y = train_y.values
    pen = LAM * np.eye(A.shape[1]); pen[-1, -1] = 0.0
    beta = np.linalg.solve(A.T @ A + pen, A.T @ y)
    return float(x_today.values @ beta)

def rank_day(day, min_hist=120):
    past = R.index[R.index < day]
    if len(past) < min_hist:
        return None
    preds = {}
    for sym in R.columns:
        y = R.loc[past, sym].dropna()
        if len(y) < min_hist or pd.isna(R.loc[day, sym]) if day in R.index else False:
            continue
        preds[sym] = fit_predict(X.loc[y.index], y, X.loc[day])
    return pd.Series(preds).sort_values(ascending=False)

ranking = rank_day(DAY)
# Walk-forward check over the year before DAY: every day, fit on prior days only, pick the top stock.
check_days = [d for d in R.index if DAY - pd.Timedelta(days=365) <= d < DAY]
rows = []
for d in check_days:
    rk = rank_day(d)
    if rk is None or rk.empty:
        continue
    top = rk.index[0]
    rows.append({"date": str(d.date()), "top": top, "top_intraday": float(R.loc[d, top]),
                 "avg_intraday": float(R.loc[d].mean()), "bottom": rk.index[-1],
                 "bottom_intraday": float(R.loc[d, rk.index[-1]])})
wf = pd.DataFrame(rows)
summary = {"day": str(DAY.date()), "ranking_top10": {k: round(v * 1e4, 1) for k, v in ranking.head(10).items()},
           "ranking_bottom5": {k: round(v * 1e4, 1) for k, v in ranking.tail(5).items()},
           "walk_forward_days": int(len(wf)),
           "wf_top_pick_mean_intraday_bp": float(wf["top_intraday"].mean() * 1e4),
           "wf_all_stocks_mean_intraday_bp": float(wf["avg_intraday"].mean() * 1e4),
           "wf_bottom_pick_mean_intraday_bp": float(wf["bottom_intraday"].mean() * 1e4),
           "wf_top_beats_average_fraction": float((wf["top_intraday"] > wf["avg_intraday"]).mean()),
           "wf_top_positive_fraction": float((wf["top_intraday"] > 0).mean())}
json.dump(summary, open(OUT, "w"), indent=1); wf.to_csv(OUT.replace(".json", "_walkforward.csv"), index=False)
print(json.dumps(summary, indent=1))
