"""Swing backtest: cross-sectional momentum on the 48 frozen stocks, a few days per holding,
with an optional global risk-off filter from the market channels. Daily bars are built from
the frozen 1-minute files (session open = first bar's open, session close = last bar's close).

    python scripts/run_swing_backtest.py --frozen DIR --channels DIR --out DIR

Every decision on day D uses closes up to D-1 and channel values known before 09:15 IST on D;
orders fill at D's open. Costs are the project's Zerodha delivery (CNC) schedule
(zerodha_delivery_costs.py), including the flat DP charge per sale. Capital is a fixed Rs
5,00,000; positions are whole shares in four equal slots. Nothing connects to a broker.

The variants and the pass/fail criteria are fixed in PREREGISTERED below and written to the
output before any variant runs.
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from zerodha_delivery_costs import buy_cost, sell_cost  # noqa: E402

CAPITAL = 500_000.0
SLOTS = 4
HOLD_DAYS = 3

PREREGISTERED = {
    "fixed_before_any_result": True,
    "primary_variant": "A_12_1",
    "variants": {
        "A_12_1": "rank by return close[t-252]->close[t-21] (Jegadeesh-Titman 12-1, as in V11); top 4; "
                  "re-ranked every 3 sessions; a held name is kept while it stays in the top 4",
        "A_12_1_FILTER": "A_12_1, but on a risk-off morning at a re-rank, hold cash for that 3-session period",
        "B_3M": "rank by close[t-63]->close[t-5] (3-month, 1-week skip); otherwise as A (exploratory)",
        "B_3M_FILTER": "B_3M with the risk-off filter (exploratory)",
    },
    "risk_off_definition": ("any of: S&P 500 previous US session <= -1.0%; US VIX change >= +2.0 points; "
                            "Brent previous day >= +3.0%; USD/INR previous day >= +0.5% (rupee weaker)"),
    "criteria_for_primary": {
        "net_total_return_positive": True,
        "beats_equal_weight_48_buy_and_hold": True,
        "max_drawdown_at_most": 0.20,
        "fraction_of_months_positive_at_least": 0.55,
        "held_out_last_third_net_positive": True,
    },
    "filter_judged_useful_only_if": ("in the held-out last third the FILTER variant has both a smaller max "
                                     "drawdown and a higher return/drawdown ratio than its unfiltered twin"),
    "caveats": ["48 stocks are today's index members (survivorship bias)",
                "V11 itself was researched on 2023-2026 data that overlaps this sample",
                "4 variants are run; only the primary is judged against the criteria"],
}


def daily_bars(frozen_dir):
    opens, closes = {}, {}
    for path in sorted(glob.glob(os.path.join(frozen_dir, "*.csv"))):
        sym = os.path.basename(path).split("_minute_")[0].replace("NSE_", "")
        f = pd.read_csv(path, usecols=["timestamp", "open", "close"])
        f["date"] = pd.to_datetime(f["timestamp"].str[:10])
        g = f.groupby("date").agg(o=("open", "first"), c=("close", "last"))
        opens[sym], closes[sym] = g["o"], g["c"]
    return pd.DataFrame(opens).sort_index(), pd.DataFrame(closes).sort_index()


def risk_off_flags(channels_dir, dates):
    def last_change_before(name, kind):
        d = pd.read_csv(os.path.join(channels_dir, f"{name}.csv"))
        day = pd.to_datetime(d["timestamp_utc"], utc=True).dt.tz_convert("America/New_York").dt.normalize().dt.tz_localize(None)
        s = pd.Series(d["close"].astype(float).values, index=day).groupby(level=0).last()
        chg = s.diff() if kind == "diff" else s.pct_change()
        return pd.Series([chg[chg.index < t].iloc[-1] if (chg.index < t).any() else np.nan for t in dates], index=dates)
    sp, vix = last_change_before("SP500", "pct"), last_change_before("US_VIX", "diff")
    brent, inr = last_change_before("BRENT", "pct"), last_change_before("USDINR", "pct")
    flag = (sp <= -0.010) | (vix >= 2.0) | (brent >= 0.030) | (inr >= 0.005)
    return flag.fillna(False), pd.DataFrame({"sp500": sp, "vix_chg": vix, "brent": brent, "usdinr": inr})


def run_variant(opens, closes, lookback, skip, use_filter, risk_off, monthly=False, score=None, keep_rank=None,
                hold_days=HOLD_DAYS):
    dates = closes.index
    equity_curve, trades, cash = [], [], CAPITAL
    holdings = {}          # sym -> shares
    costs_total = 0.0
    next_rank_i = lookback + 1
    for i, day in enumerate(dates):
        due = (i >= lookback + 1 and (i == lookback + 1 or day.month != dates[i - 1].month)) if monthly else i >= next_rank_i
        if due:
            next_rank_i = i + hold_days
            past = closes.iloc[:i]                       # closes up to D-1 only
            if score is not None:                        # pre-open score for D (built from D-1 reports)
                mom = score.loc[day].dropna() if day in score.index else pd.Series(dtype=float)
            else:
                mom = past.iloc[-1 - skip] / past.iloc[-1 - lookback] - 1.0
                mom = mom.dropna()
            ranked = list(mom.sort_values(ascending=False).index)
            if keep_rank is not None:
                # Hysteresis: keep a holding while it stays within the top keep_rank; fill free slots
                # with the best-ranked names not already held.
                kept = [s for s in holdings if s in ranked[:keep_rank]]
                target = kept + [s for s in ranked if s not in kept][:SLOTS - len(kept)]
            else:
                target = ranked[:SLOTS]
            if use_filter and bool(risk_off.loc[day]):
                target = []
            if len(mom) < 40:
                target = list(holdings)                  # not enough ranked names: change nothing
            px = opens.loc[day]
            for sym in [s for s in holdings if s not in target]:
                if not np.isfinite(px.get(sym, np.nan)):
                    continue
                value = holdings[sym] * float(px[sym]); c = sell_cost(value).total
                cash += value - c; costs_total += c
                trades.append({"date": str(day.date()), "side": "SELL", "symbol": sym, "shares": holdings.pop(sym),
                               "price": float(px[sym]), "cost": c})
            free = [s for s in target if s not in holdings and np.isfinite(px.get(s, np.nan))]
            if free:
                slot_value = (cash + sum(holdings[s] * float(px[s]) for s in holdings if np.isfinite(px.get(s, np.nan)))) / SLOTS
                for sym in free:
                    budget = min(slot_value, cash)
                    shares = int(budget / (float(px[sym]) * 1.0012))
                    if shares <= 0:
                        continue
                    value = shares * float(px[sym]); c = buy_cost(value).total
                    if value + c > cash:
                        continue
                    cash -= value + c; costs_total += c; holdings[sym] = shares
                    trades.append({"date": str(day.date()), "side": "BUY", "symbol": sym, "shares": shares,
                                   "price": float(px[sym]), "cost": c})
        mark = closes.loc[day]
        equity_curve.append(cash + sum(n * float(mark[s]) for s, n in holdings.items() if np.isfinite(mark.get(s, np.nan))))
    eq = pd.Series(equity_curve, index=dates)
    return eq, trades, costs_total


def stats(eq, start):
    eq = eq[eq.index >= start]
    if len(eq) < 2:
        return {}
    rets = eq.pct_change().dropna()
    peak = eq.cummax(); mdd = float(((peak - eq) / peak).max())
    monthly = eq.resample("ME").last().pct_change().dropna()
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    total = float(eq.iloc[-1] / eq.iloc[0] - 1.0)
    return {"start": str(eq.index[0].date()), "end": str(eq.index[-1].date()), "total_return": total,
            "annualized": float((1 + total) ** (1 / years) - 1) if years > 0 else None, "max_drawdown": mdd,
            "return_over_drawdown": (total / mdd) if mdd > 0 else None,
            "months": int(len(monthly)), "fraction_months_positive": float((monthly > 0).mean()) if len(monthly) else None,
            "daily_vol_annualized": float(rets.std() * math.sqrt(252))}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--frozen", required=True)
    p.add_argument("--channels", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--score-csv", help="rank by this pre-open per-(date, stock) score instead of momentum")
    p.add_argument("--hold-days", type=int, default=HOLD_DAYS, help="sessions between re-ranks")
    p.add_argument("--smooth", type=int, default=1, help="with --score-csv: average the score over this many sessions")
    p.add_argument("--keep-rank", type=int, default=None,
                   help="with --score-csv: keep a holding while it ranks within this many (turnover control)")
    p.add_argument("--v11-monthly", action="store_true",
                   help="run only V11 as specified: 12-1 momentum, top 4, rebalanced on each month's first session")
    a = p.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    if a.v11_monthly:
        return run_v11_monthly(a, out)
    if a.score_csv:
        return run_score(a, out)
    (out / "PREREGISTERED.json").write_text(json.dumps(PREREGISTERED, indent=1))
    opens, closes = daily_bars(a.frozen)
    risk_off, inputs = risk_off_flags(a.channels, closes.index)
    variants = {"A_12_1": (252, 21, False), "A_12_1_FILTER": (252, 21, True),
                "B_3M": (63, 5, False), "B_3M_FILTER": (63, 5, True)}
    first_trade = closes.index[252 + 1]                  # common start: the slowest ranking's first day
    third = closes.index[closes.index >= first_trade]
    hold_from = third[int(len(third) * 2 / 3)]
    ew = (closes[closes.index >= first_trade] / closes[closes.index >= first_trade].iloc[0]).mean(axis=1) * CAPITAL
    results = {"first_trade_day": str(first_trade.date()), "held_out_from": str(hold_from.date()),
               "risk_off_days_fraction": float(risk_off[risk_off.index >= first_trade].mean()),
               "benchmark_equal_weight_48": {"full": stats(ew, first_trade), "held_out": stats(ew, hold_from)},
               "variants": {}}
    for name, (lb, skip, filt) in variants.items():
        eq, trades, costs = run_variant(opens, closes, lb, skip, filt, risk_off)
        sells = [t for t in trades if t["side"] == "SELL"]
        results["variants"][name] = {"full": stats(eq, first_trade), "held_out": stats(eq, hold_from),
                                     "trades": len(trades), "round_trips": len(sells), "total_costs": costs}
        pd.DataFrame(trades).to_csv(out / f"{name}_trades.csv", index=False)
        eq.to_csv(out / f"{name}_equity.csv", header=["equity"])
    prim = results["variants"]["A_12_1"]; c = PREREGISTERED["criteria_for_primary"]
    checks = {
        "net_total_return_positive": prim["full"]["total_return"] > 0,
        "beats_equal_weight_48_buy_and_hold": prim["full"]["total_return"] > results["benchmark_equal_weight_48"]["full"]["total_return"],
        "max_drawdown_within_limit": prim["full"]["max_drawdown"] <= c["max_drawdown_at_most"],
        "months_positive_enough": (prim["full"]["fraction_months_positive"] or 0) >= c["fraction_of_months_positive_at_least"],
        "held_out_last_third_net_positive": prim["held_out"]["total_return"] > 0,
    }
    def filter_useful(base, filt):
        b, f = results["variants"][base]["held_out"], results["variants"][filt]["held_out"]
        return bool(f["max_drawdown"] < b["max_drawdown"] and (f["return_over_drawdown"] or -1e9) > (b["return_over_drawdown"] or -1e9))
    results["primary_checks"] = checks
    results["primary_verdict"] = "PASS" if all(checks.values()) else "FAIL"
    results["filter_useful"] = {"A": filter_useful("A_12_1", "A_12_1_FILTER"), "B": filter_useful("B_3M", "B_3M_FILTER")}
    (out / "SUMMARY.json").write_text(json.dumps(results, indent=1))
    inputs.assign(risk_off=risk_off).to_csv(out / "risk_off_inputs.csv")
    print(json.dumps({k: results[k] for k in ("first_trade_day", "held_out_from", "risk_off_days_fraction",
                                              "primary_verdict", "primary_checks", "filter_useful")}, indent=1))
    for name, r in [("EQUAL_WEIGHT_48", results["benchmark_equal_weight_48"])] + list(results["variants"].items()):
        f, h = r["full"], r["held_out"]
        extra = f"  trades={r['trades']} costs=Rs{r['total_costs']:,.0f}" if "trades" in r else ""
        print(f"{name:16s} full {f['total_return']:+7.1%} ann {f['annualized']:+6.1%} mdd {f['max_drawdown']:5.1%} "
              f"months+ {f['fraction_months_positive']:.0%} | held-out {h['total_return']:+6.1%} mdd {h['max_drawdown']:5.1%}{extra}")


SCORE_PREREGISTERED = {
    "fixed_before_any_result": True,
    "variant": "INDIA_SCORE_3D: score = mean cross-sectional rank of delivery_pct_z and -(previous-day return), "
               "both from D-1 reports; top 4 equal slots; re-ranked every 3 sessions at the open; CNC costs",
    "criteria": PREREGISTERED["criteria_for_primary"],
    "caveats": ["the two inputs were chosen from 15 signals on this data (both periods agreed)",
                "48 stocks are today's index members (survivorship bias)"],
}


def run_score(a, out):
    (out / "PREREGISTERED.json").write_text(json.dumps({**SCORE_PREREGISTERED, "keep_rank": a.keep_rank, "hold_days": a.hold_days,
                                                           "smooth": a.smooth}, indent=1))
    opens, closes = daily_bars(a.frozen)
    score = pd.read_csv(a.score_csv, index_col=0, parse_dates=True).reindex(closes.index)
    if a.smooth > 1:                                       # each day's value uses only that day and earlier
        score = score.rolling(a.smooth, min_periods=a.smooth).mean()
    no_filter = pd.Series(False, index=closes.index)
    first_trade = closes.index[22]                         # 20-day delivery baseline + 1 lag available
    span = closes.index[closes.index >= first_trade]
    hold_from = span[int(len(span) * 2 / 3)]
    ew = (closes[closes.index >= first_trade] / closes[closes.index >= first_trade].iloc[0]).mean(axis=1) * CAPITAL
    eq, trades, costs = run_variant(opens, closes, 21, 0, False, no_filter, score=score, keep_rank=a.keep_rank,
                                    hold_days=a.hold_days)
    eq = eq[eq.index >= first_trade]
    pd.DataFrame(trades).to_csv(out / "INDIA_SCORE_trades.csv", index=False)
    eq.to_csv(out / "INDIA_SCORE_equity.csv", header=["equity"])
    full, held = stats(eq, first_trade), stats(eq, hold_from)
    bench, bench_held = stats(ew, first_trade), stats(ew, hold_from)
    c = SCORE_PREREGISTERED["criteria"]
    checks = {"net_total_return_positive": full["total_return"] > 0,
              "beats_equal_weight_48_buy_and_hold": full["total_return"] > bench["total_return"],
              "max_drawdown_within_limit": full["max_drawdown"] <= c["max_drawdown_at_most"],
              "months_positive_enough": (full["fraction_months_positive"] or 0) >= c["fraction_of_months_positive_at_least"],
              "held_out_last_third_net_positive": held["total_return"] > 0}
    res = {"verdict": "PASS" if all(checks.values()) else "FAIL", "checks": checks, "full": full, "held_out": held,
           "benchmark_full": bench, "benchmark_held_out": bench_held, "held_out_from": str(hold_from.date()),
           "trades": len(trades), "total_costs": costs}
    (out / "SUMMARY.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({k: res[k] for k in ("verdict", "checks", "trades", "total_costs", "held_out_from")}, indent=1))
    print(f"India score 3d  full {full['total_return']:+.1%} ann {full['annualized']:+.1%} mdd {full['max_drawdown']:.1%} "
          f"months+ {full['fraction_months_positive']:.0%} | held-out {held['total_return']:+.1%} mdd {held['max_drawdown']:.1%}")
    print(f"EW 48 hold      full {bench['total_return']:+.1%} ann {bench['annualized']:+.1%} mdd {bench['max_drawdown']:.1%} "
          f"months+ {bench['fraction_months_positive']:.0%} | held-out {bench_held['total_return']:+.1%}")


V11_PREREGISTERED = {
    "fixed_before_any_result": True,
    "variant": "V11_MONTHLY_12_1: rank by close[t-252]->close[t-21]; top 4 equal slots; rebalance on the first "
               "session of each calendar month at the open; held names kept while still in the top 4; no filter",
    "criteria": PREREGISTERED["criteria_for_primary"],
    "caveats": PREREGISTERED["caveats"][:2],
}


def run_v11_monthly(a, out):
    (out / "PREREGISTERED.json").write_text(json.dumps(V11_PREREGISTERED, indent=1))
    opens, closes = daily_bars(a.frozen)
    no_filter = pd.Series(False, index=closes.index)
    first_trade = closes.index[252 + 1]
    span = closes.index[closes.index >= first_trade]
    hold_from = span[int(len(span) * 2 / 3)]
    ew = (closes[closes.index >= first_trade] / closes[closes.index >= first_trade].iloc[0]).mean(axis=1) * CAPITAL
    eq, trades, costs = run_variant(opens, closes, 252, 21, False, no_filter, monthly=True)
    pd.DataFrame(trades).to_csv(out / "V11_MONTHLY_trades.csv", index=False)
    eq.to_csv(out / "V11_MONTHLY_equity.csv", header=["equity"])
    full, held, bench = stats(eq, first_trade), stats(eq, hold_from), stats(ew, first_trade)
    last_month = eq.index[eq.index >= eq.index[-1].replace(day=1)]
    lm_eq, lm_ew = eq.loc[last_month], ew.loc[last_month]
    c = V11_PREREGISTERED["criteria"]
    checks = {"net_total_return_positive": full["total_return"] > 0,
              "beats_equal_weight_48_buy_and_hold": full["total_return"] > bench["total_return"],
              "max_drawdown_within_limit": full["max_drawdown"] <= c["max_drawdown_at_most"],
              "months_positive_enough": (full["fraction_months_positive"] or 0) >= c["fraction_of_months_positive_at_least"],
              "held_out_last_third_net_positive": held["total_return"] > 0}
    monthly = eq.resample("ME").last()
    monthly_ret = monthly.pct_change().dropna()
    ew_monthly = ew.resample("ME").last().pct_change().dropna()
    holdings_by_month = {}
    for t in trades:
        holdings_by_month.setdefault(t["date"][:7], []).append(f"{t['side'][0]}:{t['symbol']}")
    res = {"verdict": "PASS" if all(checks.values()) else "FAIL", "checks": checks, "full": full, "held_out": held,
           "held_out_from": str(hold_from.date()), "benchmark_equal_weight_48": bench,
           "trades": len(trades), "rebalances": len(holdings_by_month), "total_costs": costs,
           "last_month": {"month": str(eq.index[-1])[:7], "strategy": float(lm_eq.iloc[-1] / lm_eq.iloc[0] - 1),
                          "equal_weight_48": float(lm_ew.iloc[-1] / lm_ew.iloc[0] - 1)},
           "monthly_returns": {str(k)[:7]: round(float(v), 4) for k, v in monthly_ret.items()},
           "equal_weight_monthly_returns": {str(k)[:7]: round(float(v), 4) for k, v in ew_monthly.items()},
           "orders_by_month": holdings_by_month}
    (out / "SUMMARY.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({k: res[k] for k in ("verdict", "checks", "trades", "rebalances", "total_costs", "last_month")}, indent=1))
    print(f"V11 monthly  full {full['total_return']:+.1%} ann {full['annualized']:+.1%} mdd {full['max_drawdown']:.1%} "
          f"months+ {full['fraction_months_positive']:.0%} | held-out {held['total_return']:+.1%}")
    print(f"EW 48 hold   full {bench['total_return']:+.1%} ann {bench['annualized']:+.1%} mdd {bench['max_drawdown']:.1%} "
          f"months+ {bench['fraction_months_positive']:.0%}")
    for m, r in res["monthly_returns"].items():
        print(m, f"{r:+.1%}", f"(EW {res['equal_weight_monthly_returns'].get(m, float('nan')):+.1%})", " ".join(res["orders_by_month"].get(m, [])))


if __name__ == "__main__":
    main()
