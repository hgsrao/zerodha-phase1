"""July 2026, each session as its own window, all 48 stocks: R7 alone vs R7 + Indian stock-score gate."""
import json, os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
OUT = sys.argv[1]; os.makedirs(OUT, exist_ok=True)
days = [l.strip() for l in open("/home/user/channels_india/days.txt") if "2026-07-01" <= l.strip() <= "2026-07-31"]
jobs = [(d, arm) for d in days for arm in ("r7_base", "r7_score")]
def run(job):
    d, arm = job; out = os.path.join(OUT, arm, d); os.makedirs(out, exist_ok=True)
    if os.path.exists(os.path.join(out, "SUMMARY.json")):
        return job
    cmd = [sys.executable, "/home/user/r7/scripts/run_quarterly_backtest.py", "--day", d, "--workers", "1", "--mode", "r7",
           "--data-dir", "/home/user/frozen_data/frozen", "--grid-manifest", "/home/user/frozen_data/grid-manifest-here.json",
           "--out", out]
    if arm == "r7_score":
        cmd += ["--stock-score-csv", "/home/user/india_combined_score.csv", "--stock-gate", "0.2"]
    env = {**os.environ, "LIVE_TRADING_ENABLED": "False", "PYTHONPATH": "/home/user/r7"}
    subprocess.run(cmd, cwd="/home/user/r7", env=env, stdout=open(os.path.join(out, "run.log"), "w"), stderr=subprocess.STDOUT)
    return job
with ThreadPoolExecutor(max_workers=4) as ex:
    for d, arm in ex.map(run, jobs):
        print("done", d, arm, flush=True)
rows = []
for d, arm in jobs:
    f = os.path.join(OUT, arm, d, f"D{d}.json")
    if os.path.exists(f):
        r = json.load(open(f)); g = r.get("r7_gate_counts", {})
        rows.append({"date": d, "arm": arm, "trades": r["trades"], "wins": r["wins"], "gross": r["gross_pnl"],
                     "costs": r["costs"], "net": r["net_pnl"],
                     "rejected_by_score": g.get("REJECTED_BY_STOCK_SCORE", 0), "admitted_by_score": g.get("ADMITTED_BY_STOCK_SCORE", 0)})
df = pd.DataFrame(rows); df.to_csv(os.path.join(OUT, "MONTH_AB.csv"), index=False)
print(df.groupby("arm")[["trades", "wins", "gross", "costs", "net", "rejected_by_score", "admitted_by_score"]].sum().round(2).to_string())
print("days positive:", df[df.net > 0].groupby("arm").size().to_dict(), "| days with trades:", df[df.trades > 0].groupby("arm").size().to_dict())
