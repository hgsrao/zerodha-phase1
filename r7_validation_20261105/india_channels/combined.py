"""Pre-fixed combination: score = mean of cross-sectional ranks (0..1) of delivery_pct_z and of
-(previous-day return), both from D-1 reports. Saves the per-(date, stock) score for the engine."""
import sys, json, warnings
warnings.filterwarnings("ignore")
sys.path.insert(0, "/home/user/r7/scripts")
import numpy as np, pandas as pd
import india_channels_study as S
O, C, P945 = S.frozen_panel("/home/user/frozen_data/frozen")
dates = C.index
deliv = S.delivery_panel("/home/user/channels_india").reindex(dates)
dz = (deliv - deliv.rolling(20, min_periods=10).mean().shift(1)) / deliv.rolling(20, min_periods=10).std().shift(1)
prev = C.pct_change()
sig_deliv = dz.shift(1); sig_rev = -prev.shift(1)
rank = lambda df: df.rank(axis=1, pct=True)
score = (rank(sig_deliv) + rank(sig_rev)) / 2.0
score = (score - 0.5) * 2.0                                    # scaled to about -1..+1, 0 = neutral
targets = {"intraday": C / O - 1.0, "swing3": O.shift(-3) / O - 1.0}
split = dates[int(len(dates) * 2 / 3)]
res = {t: S.ic_table(score, targets[t], split) for t in targets}
print(json.dumps(res, indent=1))
score.to_csv("/home/user/india_combined_score.csv")
