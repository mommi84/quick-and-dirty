"""Upper band as a curve instead of a line: compare families fitted (least squares, log residuals)
through the cycle tops, today's index, when each band meets the floor, and a walk-forward backtest."""
import json, os, sys, warnings
import numpy as np, pandas as pd
from scipy.optimize import curve_fit, brentq
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nopanic as n
warnings.filterwarnings("ignore")

F, T0 = n.FLOOR, 2018.0
FAMILIES = {
    # name: (f(t, *params), initial guess, min points)
    "line (least squares)": (lambda t, a, b: a + b * (t - T0), (4, -0.5), 2),
    "exp → floor": (lambda t, A, lam: F + A * np.exp(-lam * (t - T0)), (5, 0.15), 2),
    "exp → fitted asymptote": (lambda t, c, A, lam: c + A * np.exp(-lam * (t - T0)), (0, 5, 0.1), 3),
    "parabola": (lambda t, a, b, c: a + b * (t - T0) + c * (t - T0) ** 2, (4, -0.5, 0), 3),
}
TOPS = [("2013-09-01", "2014-03-01"), ("2017-06-01", "2018-06-01"), ("2020-12-01", "2021-06-01"),
        ("2023-06-01", "2024-09-01"), ("2026-08-01", "2026-11-15")]

def fit(name, pts):
    f, p0, k = FAMILIES[name]
    t, y = np.array([q[0] for q in pts]), np.array([q[1] for q in pts])
    if len(pts) < k:
        return None
    def logf(t, *a):
        v = f(t, *a)
        return np.log(np.where(v > 1e-6, v, 1e-6))
    try:
        if len(pts) == k:   # exactly determined: solve, don't regress
            par, _ = curve_fit(logf, t, np.log(y), p0=p0, maxfev=20000)
        else:
            par, _ = curve_fit(logf, t, np.log(y), p0=p0, maxfev=20000)
    except Exception:
        return None
    return lambda tt: f(np.asarray(tt, float), *par), par

def collapse(fn, t_from):
    g = lambda t: fn(t) - F
    grid = np.arange(t_from - 15, 2100, 0.01)
    v = g(grid)
    cross = np.where((v[:-1] > 0) & (v[1:] <= 0))[0]
    return grid[cross[0]] if len(cross) else None

p = n.load(); ma = p.rolling(n.MA_DAYS).mean(); r = (p / ma).dropna(); rs = r.rolling(n.SMOOTH).mean().dropna()
yr = pd.Series(n.years(rs.index), rs.index)
tops = [n.top(rs, a, b)[:2] for a, b in TOPS]
t_now = yr.iloc[-1]

summary = {}
fits = {}
for name in FAMILIES:
    fn, par = fit(name, tops)
    fits[name] = fn
    c = collapse(fn, t_now)
    up = float(fn(t_now))
    resid = [float(np.log(y / fn(t))) for t, y in tops]
    summary[name] = dict(params=[round(x, 4) for x in par], upper_now=round(up, 3),
                         index_now=round(float(np.clip(100 * (rs.iloc[-1] - F) / (up - F), 0, 100)), 1) if up > F else None,
                         meets_floor=str(n.to_date(c)) if c else "never",
                         rms_log_resid=round(float(np.sqrt(np.mean(np.square(resid)))), 3))

# ---- walk-forward 90/10 switch with causal refits --------------------------
START = pd.Timestamp("2021-01-01"); FEE = 0.001
px = p[START:]
def walk(name):
    known = [n.top(rs, *TOPS[0])[:2], n.top(rs, *TOPS[1])[:2]]
    fn = fit(name, known) or fit("line (least squares)", known)
    fn = fn[0]; idx = {}
    for d in rs[START:].index:
        t, v = yr[d], rs[d]
        up = fn(t)  # band as known before today's data
        idx[d] = np.nan if up <= F else float(np.clip(100 * (v - F) / (up - F), 0, 100))
        if v > up:
            if t - known[-1][0] < 120 / 365.25:
                if v > known[-1][1]:
                    known[-1] = (t, v)
            else:
                known.append((t, v))
            fn = (fit(name, known) or fit("line (least squares)", known[-2:]))[0]
    idx = pd.Series(idx)
    w, state = {}, 1.0
    for d, v in idx.items():
        if not np.isnan(v):
            state = 0.0 if v >= 90 else (1.0 if v <= 10 else state)
        w[d] = state
    target = pd.Series(w).reindex(px.index).ffill().shift(1).fillna(1.0)
    cash, btc, vals, trades = 0.0, 1.0, [], []
    for d, price in px.items():
        val = cash + btc * price
        wn = btc * price / val
        if abs(target[d] - wn) > 0.02:
            tr = (target[d] - wn) * val; cash -= tr + abs(tr) * FEE; btc += tr / price
            trades.append(f"{'BUY' if tr > 0 else 'SELL'} {d.date()} ${price:,.0f}")
        vals.append(cash + btc * price)
    return idx, pd.Series(vals, px.index), trades

for name in FAMILIES:
    idx, v, tr = walk(name)
    summary[name].update(switch_final=round(v.iloc[-1]), switch_maxdd=f"{(v / v.cummax() - 1).min():.0%}", trades=tr)
    fits[name + "_idx"] = idx
summary["buy & hold"] = dict(final=round(px.iloc[-1]), maxdd=f"{(px / px.cummax() - 1).min():.0%}")

json.dump(summary, open(os.path.join(n.HERE, "curves.json"), "w"), indent=2, ensure_ascii=False)
print(json.dumps(summary, indent=1, ensure_ascii=False))

# ---- charts --------------------------------------------------------------
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt, matplotlib.dates as mdates, seaborn as sns
sns.set_theme()
cols = dict(zip(FAMILIES, ["#ff4444", "C1", "C2", "C4"]))
fig, axes = plt.subplots(2, 2, figsize=(14, 8), dpi=150, gridspec_kw=dict(width_ratios=[2, 1], height_ratios=[3, 2]))
for ax, (x0, x1, scale) in zip(axes[0], [("2011-08-01", "2028-12-31", "log"), ("2025-06-01", "2028-12-31", "linear")]):
    w = rs[x0:].resample("W").last() if scale == "log" else rs[x0:]
    ax.plot(w.index, w, lw=1.8, color="C0", label="BTC / MA(365), 7-day mean")
    tt = pd.date_range(x0, x1, freq="W")
    for name, fn in [(k, fits[k]) for k in FAMILIES]:
        u = pd.Series(fn(n.years(tt)), tt); u = u[u > F * 0.97]
        s = summary[name]
        ax.plot(u.index, u, "--", color=cols[name], lw=1.6,
                label=f"{name}: index now {s['index_now'] if s['index_now'] is not None else 'n/a'}, meets floor {s['meets_floor'][:7]}")
    ax.axhline(F, color="#444", lw=1.5, ls=":")
    ax.plot([pd.Timestamp(n.to_date(t)) for t, _ in tops], [y for _, y in tops], "o", color="black", ms=4)
    ax.set_yscale(scale); ax.set_xlim(pd.Timestamp(x0), pd.Timestamp(x1))
    if scale == "linear":
        ax.set_ylim(0.3, 1.6); ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=[1, 7])); ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
axes[0, 0].legend(fontsize=7, loc="upper right"); axes[0, 0].set_title("Upper band: line vs curves (fitted through the black tops)")
axes[0, 1].set_title("Zoom, linear y")
ax = axes[1, 0]
ax.plot(px.index, px / px.iloc[0] * px.iloc[0], color="#888", lw=1.6, label=f"buy & hold (${px.iloc[-1]/1000:.0f}k)")
for name in FAMILIES:
    _, v, _ = walk(name)
    ax.plot(v.index, v, color=cols[name], lw=1.4, label=f"{name} (${v.iloc[-1]/1000:.0f}k)")
ax.set_yscale("log"); ax.legend(fontsize=7); ax.set_title("Walk-forward 90/10 switch from 2021, causal refits (start: 1 BTC)")
ax = axes[1, 1]
for name in FAMILIES:
    i = fits[name + "_idx"]
    ax.plot(i["2024":].index, i["2024":], color=cols[name], lw=1.2)
ax.set_ylim(0, 100); ax.axhline(90, color="#aaa", lw=0.8); ax.set_title("Causal index since 2024 (band known on each day)")
ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=[1, 7])); ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
fig.tight_layout(); fig.savefig(os.path.join(n.HERE, "curves.png"))
