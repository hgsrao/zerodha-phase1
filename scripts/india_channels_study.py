"""Indian market channels: which pre-open signals predict the 48 frozen stocks, and over what horizon?

All signals for session D come from reports published after the close of D-1 (NSE bhavcopy with
delivery, stock-futures bhavcopy, participant-wise open interest, sector indices, India VIX), so
they are known before D's 09:15 open. The only exception is the first-30-minutes signal, which is
known at 09:45 and is paired only with the 09:45->close target.

    python scripts/india_channels_study.py --frozen DIR --india DIR --out FILE

Targets (per stock, session D):
  intraday     open(D) -> close(D)                (what the intraday engine trades)
  after_0945   price at 09:45 -> close(D)         (paired with the first-30-minute move)
  swing3       open(D) -> open(D+3)               (2-3 day swing hold)
Evaluation: dates split once, first 2/3 to look and last 1/3 held out; per-day cross-sectional
Spearman correlation (IC) for stock signals and top-minus-bottom quintile returns in basis points.
Round-trip costs for scale: about 9 bp intraday (MIS), about 23 bp delivery (CNC).
"""
from __future__ import annotations

import argparse
import glob
import json
import os

import numpy as np
import pandas as pd

SECTOR = {**{s: "NIFTY_BANK" for s in ("AXISBANK", "HDFCBANK", "ICICIBANK", "KOTAKBANK", "SBIN", "BAJFINANCE",
                                        "BAJAJFINSV", "SHRIRAMFIN", "JIOFIN", "HDFCLIFE", "SBILIFE")},
          **{s: "NIFTY_IT" for s in ("INFY", "TCS", "HCLTECH", "TECHM", "WIPRO")},
          **{s: "NIFTY_AUTO" for s in ("BAJAJ-AUTO", "EICHERMOT", "M&M", "MARUTI")},
          **{s: "NIFTY_METAL" for s in ("HINDALCO", "JSWSTEEL", "TATASTEEL", "COALINDIA", "ADANIENT")},
          **{s: "NIFTY_PHARMA" for s in ("SUNPHARMA", "CIPLA", "DRREDDY", "APOLLOHOSP", "MAXHEALTH")},
          **{s: "NIFTY_FMCG" for s in ("HINDUNILVR", "ITC", "TATACONSUM")},
          **{s: "NIFTY_ENERGY" for s in ("RELIANCE", "ONGC", "NTPC", "POWERGRID")}}


def frozen_panel(frozen_dir):
    o, c, p945 = {}, {}, {}
    for path in sorted(glob.glob(os.path.join(frozen_dir, "*.csv"))):
        sym = os.path.basename(path).split("_minute_")[0].replace("NSE_", "")
        f = pd.read_csv(path, usecols=["timestamp", "open", "close"])
        f["date"] = pd.to_datetime(f["timestamp"].str[:10]); f["hm"] = f["timestamp"].str[11:16]
        g = f.groupby("date")
        o[sym], c[sym] = g["open"].first(), g["close"].last()
        p945[sym] = f[f["hm"] <= "09:44"].groupby("date")["close"].last()
    return pd.DataFrame(o).sort_index(), pd.DataFrame(c).sort_index(), pd.DataFrame(p945).sort_index()


def daily_csv(india_dir, name):
    d = pd.read_csv(os.path.join(india_dir, f"{name}.csv"))
    day = pd.to_datetime(d["timestamp_utc"], utc=True).dt.tz_convert("Asia/Kolkata").dt.normalize().dt.tz_localize(None)
    return pd.Series(d["close"].astype(float).values, index=day).groupby(level=0).last()


def delivery_panel(india_dir):
    frames = []
    for path in glob.glob(os.path.join(india_dir, "delivery", "delivery_*.csv")):
        f = pd.read_csv(path)
        f.columns = [c.strip().upper() for c in f.columns]
        if f.empty or "DELIV_PER" not in f.columns:
            continue
        f = f[f["SERIES"].astype(str).str.strip() == "EQ"]
        frames.append(pd.DataFrame({"date": pd.Timestamp(os.path.basename(path)[9:19]),
                                    "sym": f["SYMBOL"].astype(str).str.strip(),
                                    "deliv": pd.to_numeric(f["DELIV_PER"], errors="coerce")}))
    return pd.concat(frames).pivot_table(index="date", columns="sym", values="deliv").sort_index()


def fno_panel(india_dir):
    frames = []
    for path in glob.glob(os.path.join(india_dir, "fno", "fno_*.csv")):
        f = pd.read_csv(path)
        if f.empty:
            continue
        g = f.groupby("symbol").agg(oi=("open_interest", "sum"), doi=("change_in_oi", "sum"))
        g["date"] = pd.Timestamp(f["date"].iloc[0]); frames.append(g.reset_index())
    p = pd.concat(frames)
    return (p.pivot_table(index="date", columns="symbol", values="oi").sort_index(),
            p.pivot_table(index="date", columns="symbol", values="doi").sort_index())


def participant_oi(india_dir):
    rows = []
    for path in glob.glob(os.path.join(india_dir, "participant_oi", "poi_*.csv")):
        f = pd.read_csv(path, skiprows=1)
        f.columns = [c.strip() for c in f.columns]
        f = f.set_index(f.columns[0])
        get = lambda who, col: float(f.loc[who, col])
        rows.append({"date": pd.Timestamp(os.path.basename(path)[4:14]),
                     "fii_net_index_fut": get("FII", "Future Index Long") - get("FII", "Future Index Short"),
                     "client_net_index_fut": get("Client", "Future Index Long") - get("Client", "Future Index Short"),
                     "fii_net_stock_fut": get("FII", "Future Stock Long") - get("FII", "Future Stock Short")})
    return pd.DataFrame(rows).set_index("date").sort_index()


def ic_table(signal, target, split):
    """Per-day cross-sectional Spearman IC and quintile spread, look vs held-out."""
    out = {}
    for part, mask in (("look", signal.index < split), ("hold", signal.index >= split)):
        ics, spreads, tops, alls = [], [], [], []
        for day in signal.index[mask]:
            if day not in target.index:
                continue
            s, t = signal.loc[day], target.loc[day]
            ok = s.notna() & t.notna()
            if ok.sum() < 20:
                continue
            s, t = s[ok], t[ok]
            ics.append(s.rank().corr(t.rank()))
            q = pd.qcut(s.rank(method="first"), 5, labels=False)
            spreads.append(t[q == 4].mean() - t[q == 0].mean()); tops.append(t[q == 4].mean()); alls.append(t.mean())
        ics = pd.Series(ics)
        out[part] = {"days": int(len(ics)), "mean_ic": float(ics.mean()) if len(ics) else None,
                     "ic_t_stat": float(ics.mean() / ics.std() * np.sqrt(len(ics))) if len(ics) > 2 else None,
                     "top_minus_bottom_bp": float(np.mean(spreads) * 1e4) if spreads else None,
                     "top_quintile_vs_all_bp": float((np.mean(tops) - np.mean(alls)) * 1e4) if tops else None}
    return out


def ts_table(signal, target, split):
    """Market-level signal vs the equal-weight 48-stock target: correlation and quintile means."""
    out = {}
    df = pd.concat([signal.rename("s"), target.rename("t")], axis=1).dropna()
    for part, d in (("look", df[df.index < split]), ("hold", df[df.index >= split])):
        if len(d) < 30:
            out[part] = None; continue
        q = pd.qcut(d["s"].rank(method="first"), 5, labels=False)
        out[part] = {"days": int(len(d)), "corr": float(d["s"].corr(d["t"], method="spearman")),
                     "top_quintile_bp": float(d.loc[q == 4, "t"].mean() * 1e4),
                     "bottom_quintile_bp": float(d.loc[q == 0, "t"].mean() * 1e4),
                     "all_days_bp": float(d["t"].mean() * 1e4)}
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--frozen", required=True); p.add_argument("--india", required=True); p.add_argument("--out", required=True)
    a = p.parse_args()
    O, C, P945 = frozen_panel(a.frozen)
    dates = C.index
    nxt = lambda df, k: df.shift(-k)
    targets = {"intraday": C / O - 1.0, "after_0945": C / P945 - 1.0, "swing3": nxt(O, 3) / O - 1.0}
    prev_ret = C.pct_change()                                   # D-1 close-to-close, known before D
    lag = lambda df: df.shift(1).reindex(dates)                 # value of D-1 assigned to session D

    deliv = delivery_panel(a.india).reindex(dates)
    deliv_z = (deliv - deliv.rolling(20, min_periods=10).mean().shift(1)) / deliv.rolling(20, min_periods=10).std().shift(1)
    oi, doi = fno_panel(a.india)
    oi, doi = oi.reindex(dates), doi.reindex(dates)
    oi_chg = doi / (oi - doi).replace(0, np.nan)
    price_sign = np.sign(prev_ret)
    oi_sign = np.sign(oi_chg)
    # long build-up +1, short covering +0.5, long unwinding -0.5, short build-up -1
    buildup = (price_sign > 0) * ((oi_sign > 0) * 1.0 + (oi_sign < 0) * 0.5) + \
              (price_sign < 0) * ((oi_sign > 0) * -1.0 + (oi_sign < 0) * -0.5)
    sector = {}
    nifty = daily_csv(a.india, "NIFTY_MIDCAP")                  # loaded below for the market table too
    for name in set(SECTOR.values()):
        sector[name] = daily_csv(a.india, name).pct_change()
    sector_rel = pd.DataFrame({s: sector[SECTOR[s]].reindex(dates) for s in C.columns if s in SECTOR})
    first30 = P945 / O - 1.0

    stock_signals = {
        "delivery_conviction": lag(np.sign(prev_ret) * deliv_z),         # high delivery on an up day = buying
        "delivery_pct_z": lag(deliv_z),
        "futures_buildup": lag(buildup),
        "futures_oi_change": lag(oi_chg * np.sign(prev_ret)),
        "sector_prev_day": sector_rel.shift(1),
        "own_prev_day_return": lag(prev_ret),
        "own_5day_return": lag(C.pct_change(5)),
    }
    ew = {k: v.mean(axis=1) for k, v in targets.items()}
    poi = participant_oi(a.india).reindex(dates)
    vix = daily_csv(a.india, "INDIA_VIX_D").reindex(dates)
    mid = daily_csv(a.india, "NIFTY_MIDCAP").pct_change().reindex(dates)
    nifty_proxy = C.mean(axis=1).pct_change()
    market_signals = {
        "fii_index_fut_net_change": poi["fii_net_index_fut"].diff().shift(1),
        "fii_index_fut_net_level": poi["fii_net_index_fut"].shift(1),
        "client_index_fut_net_change": poi["client_net_index_fut"].diff().shift(1),
        "fii_stock_fut_net_change": poi["fii_net_stock_fut"].diff().shift(1),
        "india_vix_change": vix.diff().shift(1),
        "midcap_minus_large_prev_day": (mid - nifty_proxy).shift(1),
        "market_prev_day": nifty_proxy.shift(1),
    }
    split = dates[int(len(dates) * 2 / 3)]
    res = {"sessions": int(len(dates)), "held_out_from": str(split.date()), "stock_signals": {}, "market_signals": {}}
    for name, sig in stock_signals.items():
        res["stock_signals"][name] = {t: ic_table(sig, targets[t], split) for t in ("intraday", "swing3")}
    res["stock_signals"]["first_30_minutes"] = {"after_0945": ic_table(first30, targets["after_0945"], split)}
    for name, sig in market_signals.items():
        res["market_signals"][name] = {t: ts_table(sig, ew[t], split) for t in ("intraday", "swing3")}
    res["market_signals"]["market_first_30_minutes"] = {"after_0945": ts_table(first30.mean(axis=1), ew["after_0945"], split)}
    json.dump(res, open(a.out, "w"), indent=1)

    print(f"sessions {res['sessions']}  held out from {res['held_out_from']}  (costs: ~9 bp intraday, ~23 bp swing)\n")
    print("STOCK SIGNALS (cross-section of 48): IC look/hold  |  top-bottom quintile bp look/hold  |  top vs all bp hold")
    for name, by_t in res["stock_signals"].items():
        for t, r in by_t.items():
            L, H = r["look"], r["hold"]
            f = lambda v, fmt: (fmt % v) if v is not None else "  n/a"
            print(f"  {name:24s} {t:10s} IC {f(L['mean_ic'], '%+.3f')}/{f(H['mean_ic'], '%+.3f')} (t {f(H['ic_t_stat'], '%+.1f')})"
                  f"  spread {f(L['top_minus_bottom_bp'], '%+6.1f')}/{f(H['top_minus_bottom_bp'], '%+6.1f')}"
                  f"  top-vs-all {f(H['top_quintile_vs_all_bp'], '%+6.1f')}")
    print("\nMARKET SIGNALS (vs equal-weight 48): corr look/hold | held-out top / bottom quintile / all days, bp")
    for name, by_t in res["market_signals"].items():
        for t, r in by_t.items():
            L, H = r.get("look"), r.get("hold")
            if not L or not H:
                print(f"  {name:28s} {t:10s} insufficient data"); continue
            print(f"  {name:28s} {t:10s} corr {L['corr']:+.3f}/{H['corr']:+.3f}   top {H['top_quintile_bp']:+7.1f}"
                  f"  bottom {H['bottom_quintile_bp']:+7.1f}  all {H['all_days_bp']:+6.1f}")


if __name__ == "__main__":
    main()
