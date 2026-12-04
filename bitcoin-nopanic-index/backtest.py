"""Walk-forward backtest of the NoPanic Index from 2021, using only data available on each day.

Band refits happen causally: whenever the 7-day ratio pierces the current upper band, the band is
redrawn through the previous top and the new one (a new top within 120 days of the last refit
just moves that anchor). Trades execute at the next day's close, 0.1% fee per trade, cash earns 0%.
"""
import json, os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nopanic as n

START = pd.Timestamp("2021-01-01")
FEE = 0.001

p = n.load()
ma = p.rolling(n.MA_DAYS).mean()
r = (p / ma).dropna()
rs = r.rolling(n.SMOOTH).mean().dropna()
yr = pd.Series(n.years(rs.index), rs.index)

# ---- causal band + index -------------------------------------------------
tops = [n.top(rs, "2013-09-01", "2014-03-01")[:2], n.top(rs, "2017-06-01", "2018-06-01")[:2]]  # known by 2021
band_line = lambda tp, t: tp[1][1] + (tp[1][1] - tp[0][1]) / (tp[1][0] - tp[0][0]) * (t - tp[1][0])
idx, refits = {}, []
for d in rs[START:].index:
    t, v = yr[d], rs[d]
    if v > band_line(tops, t):
        if t - tops[1][0] < 120 / 365.25:
            tops = [tops[0], (t, v)]
        else:
            tops = [tops[1], (t, v)]
            refits.append(d)
    up = band_line(tops, t)
    idx[d] = np.nan if up <= n.FLOOR else float(np.clip(100 * (v - n.FLOOR) / (up - n.FLOOR), 0, 100))
idx = pd.Series(idx)
px = p[START:]

# ---- strategies ----------------------------------------------------------
def run_positions(target):
    """target: Series of BTC weight in [0,1] decided at close of day d, executed at close of d+1."""
    target = target.reindex(px.index).ffill().shift(1).fillna(1.0)
    cash, btc, vals, trades = 0.0, 1.0 / px.iloc[0], [], 0
    for d, price in px.items():
        val = cash + btc * price
        w_now = btc * price / val
        if abs(target[d] - w_now) > 0.02:
            trade = (target[d] - w_now) * val
            cash -= trade + abs(trade) * FEE
            btc += trade / price
            trades += 1
        vals.append(cash + btc * price)
    return pd.Series(vals, px.index) * px.iloc[0], trades

def switch(hi, lo):
    w, state = {}, 1.0
    for d, v in idx.items():
        if not np.isnan(v):
            if v >= hi: state = 0.0
            elif v <= lo: state = 1.0
        w[d] = state
    return pd.Series(w)

def stats(v):
    ret = v.iloc[-1] / v.iloc[0] - 1
    dd = (v / v.cummax() - 1).min()
    yrs = (v.index[-1] - v.index[0]).days / 365.25
    return dict(final=round(v.iloc[-1]), total_return=f"{ret:+.0%}", cagr=f"{(1+ret)**(1/yrs)-1:+.1%}", max_drawdown=f"{dd:.0%}")

res = {}
bh = px / px.iloc[0] * px.iloc[0]
res["buy & hold"] = dict(stats(bh), trades=0)
for hi, lo in [(90, 10), (95, 5), (80, 20), (100, 15)]:
    v, k = run_positions(switch(hi, lo))
    res[f"switch: sell ≥{hi}, buy ≤{lo}"] = dict(stats(v), trades=k)
v, k = run_positions((1 - idx / 100).ffill())
res["proportional: weight = 1 − index/100"] = dict(stats(v), trades=k)

# DCA: $100 every Monday vs index-weighted ($100 × 2·(1 − index/100)); compare cost per BTC
mondays = px[px.index.dayofweek == 0]
iw = idx.reindex(mondays.index).ffill()
for name, amt in [("plain DCA", pd.Series(100.0, mondays.index)), ("index-weighted DCA", 200 * (1 - iw / 100))]:
    spent, coins = amt.sum(), (amt / mondays).sum()
    res[name] = dict(spent=round(spent), btc=round(coins, 4), avg_cost=round(spent / coins), value_now=round(coins * px.iloc[-1]),
                     multiple=round(coins * px.iloc[-1] / spent, 2))

# ---- bottom forecasts, monthly ------------------------------------------
fc_rows = []
for d in pd.date_range(START, p.index[-1], freq="MS"):
    rr = r[:d]
    if rr.iloc[-1] >= 1:
        continue
    start = n.current_leg_start(rr)
    legs = [x for x in n.bear_leg_days(rr) if x[1] + pd.Timedelta(days=180) < d] if d > pd.Timestamp("2022-12-31") else n.bear_leg_days(rr)[:2]
    mean_days = int(np.mean([x[2] for x in legs]))
    date = start + pd.Timedelta(days=mean_days)
    if date <= d:  # analogue clock already ran out: no forecast
        fc_rows.append(dict(asof=str(d.date()), predicted_date="expired (" + str(date.date()) + ")"))
        continue
    path, _ = n.simulate_path(p[:d], rr.iloc[-1], max((date - d).days, 1))
    window = p[d:date + pd.Timedelta(days=120)]
    hit_window = r[date - pd.Timedelta(days=60):date + pd.Timedelta(days=60)]
    fc_rows.append(dict(asof=str(d.date()), predicted_date=str(date.date()), predicted_price=round(path.iloc[-1]),
                        actual_low=round(window.min()), actual_low_date=str(window.idxmin().date()),
                        ratio_min_near_date=round(hit_window.min(), 3) if len(hit_window) else None,
                        resolved=bool(date + pd.Timedelta(days=60) <= p.index[-1])))

out = dict(period=f"{px.index[0].date()} → {px.index[-1].date()}", refits=[str(x.date()) for x in refits],
           strategies=res, bottom_forecasts=fc_rows)
json.dump(out, open(os.path.join(n.HERE, "backtest.json"), "w"), indent=2, ensure_ascii=False)
print(json.dumps({k: v for k, v in out.items() if k != "bottom_forecasts"}, indent=1, ensure_ascii=False))
print(pd.DataFrame(fc_rows).to_string(index=False))

# ---- chart ---------------------------------------------------------------
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt, seaborn as sns
sns.set_theme()
fig, (a1, a2) = plt.subplots(2, 1, figsize=(12, 6.5), dpi=150, sharex=True, gridspec_kw=dict(height_ratios=[2, 1]))
a1.plot(bh.index, bh, label="buy & hold", lw=1.8, color="#888")
for hi, lo in [(90, 10)]:
    v, _ = run_positions(switch(hi, lo)); a1.plot(v.index, v, label=f"switch (sell ≥{hi}, buy ≤{lo})", lw=1.8)
v, _ = run_positions((1 - idx / 100).ffill()); a1.plot(v.index, v, label="proportional", lw=1.8)
a1.set_yscale("log"); a1.set_ylabel("portfolio value (USD, starts at 1 BTC)"); a1.legend(fontsize=8)
a1.set_title("NoPanic Index, walk-forward from 2021")
a2.plot(idx.index, idx, lw=1.2)
for d in refits: a2.axvline(d, color="#ff4444", ls=":", lw=1)
a2.axhline(90, color="#aaa", lw=0.8); a2.axhline(10, color="#aaa", lw=0.8)
a2.set_ylim(0, 100); a2.set_ylabel("index (causal)")
fig.tight_layout(); fig.savefig(os.path.join(n.HERE, "backtest.png"))
