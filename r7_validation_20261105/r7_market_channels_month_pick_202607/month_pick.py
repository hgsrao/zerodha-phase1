"""For each session of a month: rank the 48 stocks by the channels (pre-session data only),
take the top one, and run R7 on that stock alone for that session via the backtest runner."""
import json, os, subprocess, sys, importlib.util
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
FROZEN, CH, START, END, OUT = sys.argv[1:6]
spec = importlib.util.spec_from_file_location("pick", os.path.join(os.path.dirname(__file__), "pick.py"))
src = open(spec.origin).read().split("ranking = rank_day(DAY)")[0]          # reuse the ranking code only
ns = {}
sys.argv = ["pick", FROZEN, CH, START, "/dev/null"]
exec(compile(src, "pick.py", "exec"), ns)
R, rank_day = ns["R"], ns["rank_day"]
days = [d for d in R.index if pd.Timestamp(START) <= d <= pd.Timestamp(END)]
os.makedirs(OUT, exist_ok=True)
picks = []
for d in days:
    rk = rank_day(d)
    top = rk.index[0]
    picks.append({"date": str(d.date()), "pick": top, "predicted_bp": round(float(rk.iloc[0]) * 1e4, 1),
                  "actual_open_to_close_bp": round(float(R.loc[d, top]) * 1e4, 1),
                  "avg_stock_open_to_close_bp": round(float(R.loc[d].mean()) * 1e4, 1)})
json.dump(picks, open(os.path.join(OUT, "PICKS.json"), "w"), indent=1)
def run(p):
    out = os.path.join(OUT, p["date"])
    os.makedirs(out, exist_ok=True)
    cmd = [sys.executable, "/home/user/r7/scripts/run_quarterly_backtest.py", "--day", p["date"], "--workers", "1",
           "--mode", "r7", "--symbols", p["pick"], "--data-dir", FROZEN,
           "--grid-manifest", "/home/user/frozen_data/grid-manifest-here.json", "--out", out]
    env = {**os.environ, "LIVE_TRADING_ENABLED": "False", "PYTHONPATH": "/home/user/r7"}
    subprocess.run(cmd, cwd="/home/user/r7", env=env, stdout=open(os.path.join(out, "run.log"), "w"), stderr=subprocess.STDOUT)
    r = json.load(open(os.path.join(out, f"D{p['date']}.json")))
    trades = json.load(open(os.path.join(out, f"D{p['date']}_trades.json")))
    return {**p, "trades": r["trades"], "gross": r["gross_pnl"], "costs": r["costs"], "net": r["net_pnl"],
            "trade_detail": [{k: t.get(k) for k in ("side", "entry_timestamp", "exit_timestamp", "quantity",
                                                     "entry_price", "exit_price", "reason", "net_pnl")} for t in trades]}
with ThreadPoolExecutor(max_workers=3) as ex:
    results = list(ex.map(run, picks))
json.dump(results, open(os.path.join(OUT, "MONTH_RESULTS.json"), "w"), indent=1, default=str)
tot = sum(r["net"] for r in results)
print(f"{'date':10s} {'pick':11s} {'pred':>6s} {'actual':>7s} {'avg':>6s} {'trades':>6s} {'net Rs':>9s}")
for r in results:
    print(f"{r['date']} {r['pick']:11s} {r['predicted_bp']:>6.1f} {r['actual_open_to_close_bp']:>7.1f} {r['avg_stock_open_to_close_bp']:>6.1f} {r['trades']:>6d} {r['net']:>9.2f}")
pk = pd.DataFrame(results)
print(json.dumps({"days": len(results), "days_with_trades": int((pk.trades > 0).sum()), "total_trades": int(pk.trades.sum()),
                  "total_net_rs": round(tot, 2), "total_costs_rs": round(float(pk.costs.sum()), 2),
                  "pick_beat_average_stock_days": int((pk.actual_open_to_close_bp > pk.avg_stock_open_to_close_bp).sum()),
                  "pick_positive_days": int((pk.actual_open_to_close_bp > 0).sum()),
                  "mean_pick_open_to_close_bp": round(float(pk.actual_open_to_close_bp.mean()), 1),
                  "mean_avg_stock_open_to_close_bp": round(float(pk.avg_stock_open_to_close_bp.mean()), 1)}, indent=1))
