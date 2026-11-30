"""Pre-open market-channel score for R7 (optional, offline).

One number in [-1, 1] per Indian session date, built only from values known before 09:15 IST:
the previous US session's changes (S&P 500, Nasdaq, VIX, dollar index, US 10-year yield, Brent,
USD/INR) and today's Asian opening gaps (Nikkei, Hang Seng, Shanghai). Each change is divided by
the standard deviation of that channel's own daily changes over the previous 250 sessions, signed
by the direction in which it moved Indian openings in the 2023-2026 study (gap correlation),
averaged, then clamped. The sign convention is fixed here, not fitted per day.
"""
from __future__ import annotations

import os

import numpy as np
import pandas as pd

# +1: a rise in the channel went with a higher Indian open; -1: with a lower one.
CHANNEL_SIGNS = {"SP500": +1, "NASDAQ": +1, "US_VIX": -1, "DXY": -1, "US10Y": -1, "BRENT": -1, "USDINR": -1,
                 "NIKKEI_gap": +1, "HANG_SENG_gap": +1, "SHANGHAI_gap": +1}
DIFF_CHANNELS = {"US_VIX", "US10Y"}           # level changes (points) rather than percentage changes
NORMALIZATION_WINDOW = 250


def _series(channels_dir, name, tz):
    d = pd.read_csv(os.path.join(channels_dir, f"{name}.csv"))
    day = pd.to_datetime(d["timestamp_utc"], utc=True).dt.tz_convert(tz).dt.normalize().dt.tz_localize(None)
    return d.assign(day=day).set_index("day")[["open", "close"]].astype(float).groupby(level=0).last()


def channel_scores(channels_dir, dates):
    """Score per date (pd.Series indexed by the given session dates) plus the per-channel z inputs."""
    dates = pd.DatetimeIndex(pd.to_datetime(dates)).normalize()
    z = pd.DataFrame(index=dates)
    for name in ("SP500", "NASDAQ", "US_VIX", "DXY", "US10Y", "BRENT", "USDINR"):
        close = _series(channels_dir, name, "America/New_York")["close"]
        chg = close.diff() if name in DIFF_CHANNELS else close.pct_change()
        vals = []
        for day in dates:
            past = chg[chg.index < day].dropna()            # strictly before the Indian session date
            if len(past) < 30:
                vals.append(np.nan)
                continue
            sd = past.iloc[-NORMALIZATION_WINDOW - 1:-1].std()
            vals.append(past.iloc[-1] / sd if sd > 0 else np.nan)
        z[name] = vals
    for name in ("NIKKEI", "HANG_SENG", "SHANGHAI"):
        s = _series(channels_dir, name, "Asia/Tokyo")
        gap = (s["open"] / s["close"].shift(1) - 1.0).dropna()
        vals = []
        for day in dates:
            if day not in gap.index:
                vals.append(np.nan)                          # market closed that morning
                continue
            hist = gap[gap.index < day].iloc[-NORMALIZATION_WINDOW:]
            sd = hist.std()
            vals.append(gap.loc[day] / sd if len(hist) >= 30 and sd > 0 else np.nan)
        z[f"{name}_gap"] = vals
    signed = z.apply(lambda col: col * CHANNEL_SIGNS[col.name])
    score = (signed.mean(axis=1, skipna=True) / 2.0).clip(-1.0, 1.0)  # a 2-sigma average move saturates
    return score, z
