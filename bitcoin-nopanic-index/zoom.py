"""Zoomed view of 2026-27: ratio vs bands (top) and price with projected glide paths (bottom)."""
import json, os, sys
import pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nopanic as n
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt, matplotlib.dates as mdates, seaborn as sns

X0, X1 = pd.Timestamp("2026-01-01"), pd.Timestamp("2027-12-31")
p = n.load(); ma = p.rolling(n.MA_DAYS).mean(); r = (p / ma).dropna(); rs = r.rolling(n.SMOOTH).mean().dropna()
fc = n.run(plot=False)
bands = {"original": n.fit_upper(rs, n.TOP_WINDOWS)[0], "refit": n.fit_upper(rs, n.REFIT_WINDOWS)[0]}
paths = {k: n.simulate_path(p, r.iloc[-1], (pd.Timestamp(fc["bottom"][k]["date"]) - p.index[-1]).days) for k in ["fast", "mean", "slow"]}

sns.set_theme()
fig, (a1, a2) = plt.subplots(2, 1, figsize=(12, 7), dpi=150, sharex=True)
tt = pd.date_range(X0, X1)
a1.plot(r[X0:].index, r[X0:], lw=0.8, alpha=0.5, label="BTC / MA(365), daily")
a1.plot(rs[X0:].index, rs[X0:], lw=2, color="C0", label="7-day mean")
for k, ls in [("original", "--"), ("refit", ":")]:
    u = pd.Series(bands[k](n.years(tt)), tt); u = u[u > n.FLOOR]
    a1.plot(u.index, u, ls, color="#ff4444", lw=2, label=f"upper band ({k})")
a1.axhline(n.FLOOR, ls="--", color="#ff4444", lw=2)
for (k, (pp, mm)), c in zip(paths.items(), ["#999", "black", "#555"]):
    a1.plot(pp.index, pp / mm, color=c, lw=1.2, ls="-." if k != "mean" else "-", label=f"glide to floor ({k})")
a1.set_ylim(0.3, 1.5); a1.set_ylabel("BTC / MA(365)"); a1.legend(fontsize=7, ncol=3, loc="upper right")
a1.set_title(f"NoPanic, 2026–27 (as of {fc['asof']})")

a2.plot(p[X0:].index, p[X0:], lw=1.5, label="BTC (USD)")
a2.plot(ma[X0:].index, ma[X0:], lw=1.5, color="C2", label="MA(365)")
a2.plot(ma[X0:].index, n.FLOOR * ma[X0:], "--", color="#ff4444", lw=1.5, label="floor × MA(365)")
for (k, (pp, mm)), c in zip(paths.items(), ["#999", "black", "#555"]):
    a2.plot(pp.index, pp, color=c, lw=1.2, ls="-." if k != "mean" else "-")
    a2.plot(mm.index, n.FLOOR * mm, "--", color="#ff4444", lw=1, alpha=0.5)
    if k == "mean":
        a2.plot(mm.index, mm, "--", color="C2", lw=1.2, label="MA(365), projected (mean path)")
    b = fc["bottom"][k]
    a2.plot(pd.Timestamp(b["date"]), b["price"], "o", color=c, ms=6)
    a2.annotate(f"{k}: {b['date']}\n${b['price']:,.0f}", (pd.Timestamp(b["date"]), b["price"]),
                textcoords="offset points", xytext=(8, -22 if k == "mean" else (6 if k == "fast" else -40)), fontsize=7)
a2.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"${v/1000:.0f}k"))
a2.set_ylim(0, None); a2.legend(fontsize=7, loc="upper right")
a2.set_xlim(X0, X1); a2.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
fig.tight_layout(); fig.savefig(os.path.join(n.HERE, "zoom-2026-27.png"))
