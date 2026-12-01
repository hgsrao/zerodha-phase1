import os, sys, time, urllib.request
import pandas as pd
OUT, DAYS = sys.argv[1], sys.argv[2]
days = [l.strip() for l in open(DAYS) if l.strip()]
ok = miss = 0
for d in days:
    dd = pd.Timestamp(d).strftime("%d%m%Y"); path = os.path.join(OUT, f"poi_{d}.csv")
    if os.path.exists(path):
        ok += 1; continue
    url = f"https://archives.nseindia.com/content/nsccl/fao_participant_oi_{dd}.csv"
    for attempt in range(3):
        try:
            data = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=20).read()
            open(path, "wb").write(data); ok += 1; break
        except Exception as e:
            if "404" in repr(e):
                miss += 1; break
            time.sleep(3 * (attempt + 1))
    time.sleep(0.4)
print("fetched", ok, "missing", miss)
