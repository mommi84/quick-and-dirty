"""Bitcoin NoPanic Index -- reconstruction.

BTC / MA(365) plotted against a hard floor (0.42) and an exponentially
shrinking upper envelope fitted through cycle tops. The index rescales the
ratio to 0-100 between the two curves. The "next potential bottom" is the
date the ratio would reach the floor if the current bear leg lasts as long
as previous ones did, priced at floor x MA(365) along a self-consistent path.

Usage: python nopanic.py [--asof YYYY-MM-DD] [--refresh]
"""
import argparse, json, os, urllib.request
import numpy as np, pandas as pd
from scipy.optimize import brentq

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data", "btc_daily.csv")
FLOOR = 0.42
MA_DAYS = 365
SMOOTH = 7  # days of smoothing on the ratio, for peak picking and the index
# Cycle tops the upper envelope is anchored to (the curve is fitted through these).
TOP_WINDOWS = [("2017-06-01", "2018-06-01"), ("2023-06-01", "2024-09-01")]
# The Oct-2026 high broke through the original band; the refit uses it as the latest top.
REFIT_WINDOWS = [("2023-06-01", "2024-09-01"), ("2026-08-01", "2026-11-15")]
# Bear legs used as analogues: (window containing the cycle top and the floor touch).
BEAR_LEGS = [("2013-11-01", "2015-06-01"), ("2017-12-01", "2019-03-01"), ("2021-11-01", "2022-12-31")]


def fetch():
    """blockchain.info daily average (2010+) patched with Kraken daily closes (last ~720 days)."""
    def get(url):
        req = urllib.request.Request(url, headers={"User-Agent": "nopanic-index"})
        return json.load(urllib.request.urlopen(req, timeout=60))
    bc = get("https://api.blockchain.info/charts/market-price?timespan=all&format=json&sampled=false")["values"]
    s = pd.Series({pd.Timestamp(v["x"], unit="s").normalize(): v["y"] for v in bc if v["y"] > 0})
    kr = get("https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=1440")["result"]["XXBTZUSD"]
    k = pd.Series({pd.Timestamp(r[0], unit="s").normalize(): float(r[4]) for r in kr})
    p = pd.concat([s[s.index < k.index[0]], k]).asfreq("D").interpolate()
    os.makedirs(os.path.dirname(DATA), exist_ok=True)
    p.rename("price").to_csv(DATA, index_label="date")


def load(asof=None):
    p = pd.read_csv(DATA, index_col=0, parse_dates=True)["price"]
    return p[:asof] if asof else p


def years(idx):
    return idx.year + (idx.dayofyear - 1) / 365.25


def top(rs, a, b):
    t = rs[a:b].idxmax()
    return years(pd.DatetimeIndex([t]))[0], float(rs[t]), str(t.date())


def fit_upper(rs, windows):
    """Upper envelope: straight line (in linear space) through the last two cycle tops.
    On a log axis it bends down ever faster -- the 'exponentially shrinking' band."""
    (t1, y1, d1), (t2, y2, d2) = [top(rs, a, b) for a, b in windows[-2:]]
    slope = (y2 - y1) / (t2 - t1)
    f = lambda t: y2 + slope * (np.asarray(t) - t2)
    collapse = t2 + (FLOOR - y2) / slope  # year where the band meets the floor
    return f, dict(tops=[(d1, round(y1, 3)), (d2, round(y2, 3))], slope_per_year=round(slope, 4), collapse=round(collapse, 2))


def to_date(year):
    return (pd.Timestamp(f"{int(year)}-01-01") + pd.Timedelta(days=(year % 1) * 365.25)).date()


def bear_leg_days(r):
    """Days from first close below MA365 (after a cycle top) to the floor touch, per past cycle."""
    out = []
    for a, b in BEAR_LEGS:
        seg = r[a:b]
        top = seg.idxmax()
        after = seg[top:]
        first_below = after[after < 1].index[0]
        out.append((first_below, after.idxmin(), (after.idxmin() - first_below).days))
    return out


def current_leg_start(r):
    """Start of the current bear leg: first close below 1 after the last close above 1 that was preceded by
    a sustained (30d-mean) stay above 1. Returns None if the ratio is currently above 1."""
    if r.iloc[-1] >= 1:
        return None
    above = r[r >= 1]
    last_above = above.index[-1]
    return r[last_above:].index[1]


def simulate_path(p, r_now, days):
    """Ratio glides log-linearly from r_now to FLOOR over `days`; price solved so that
    price = r * MA365(including itself). Returns daily price path and MA path."""
    hist = list(p.values[-(MA_DAYS - 1):])
    prices, mas = [], []
    for i in range(1, days + 1):
        rt = r_now * (FLOOR / r_now) ** (i / days)
        S = sum(hist[-(MA_DAYS - 1):])
        price = rt * S / (MA_DAYS - rt)
        hist.append(price)
        prices.append(price); mas.append((S + price) / MA_DAYS)
    idx = pd.date_range(p.index[-1] + pd.Timedelta(days=1), periods=days)
    return pd.Series(prices, idx), pd.Series(mas, idx)


def run(asof=None, plot=True, tag=""):
    p = load(asof)
    ma = p.rolling(MA_DAYS).mean()
    r = (p / ma).dropna()
    rs = r.rolling(SMOOTH).mean().dropna()
    bands = {"original": fit_upper(rs, TOP_WINDOWS)}
    if rs.index[-1] > pd.Timestamp(REFIT_WINDOWS[-1][1]):
        bands["refit"] = fit_upper(rs, REFIT_WINDOWS)
    t = years(rs.index)
    idx = {k: (100 * (rs - FLOOR) / (pd.Series(f(t), rs.index) - FLOOR)).where(lambda x: x >= 0, 0).clip(upper=100)
           for k, (f, _) in bands.items()}
    # once the band has collapsed below the floor the index is meaningless
    for k, (f, meta) in bands.items():
        idx[k][t >= meta["collapse"]] = np.nan
    t_now = years(pd.DatetimeIndex([rs.index[-1]]))[0]

    legs = bear_leg_days(r)
    leg_days = [d for *_, d in legs]
    start = current_leg_start(r)
    today = p.index[-1]
    fc = dict(asof=str(today.date()), price=round(p.iloc[-1], 2), ma365=round(ma.iloc[-1], 2),
              ratio=round(r.iloc[-1], 4), ratio_7d=round(rs.iloc[-1], 4),
              bands={k: dict(meta, upper_now=round(float(f(t_now)), 3), collapse_date=str(to_date(meta["collapse"])),
                             index_now=None if np.isnan(idx[k].iloc[-1]) else round(float(idx[k].iloc[-1]), 1))
                     for k, (f, meta) in bands.items()},
              past_bear_legs=[dict(first_below=str(a.date()), floor=str(b.date()), days=d) for a, b, d in legs],
              floor_now=round(FLOOR * ma.iloc[-1], 0))
    if start is not None:
        eta = {}
        for name, d in [("fast", min(leg_days)), ("mean", int(np.mean(leg_days))), ("slow", max(leg_days))]:
            date = start + pd.Timedelta(days=d)
            remaining = max((date - today).days, 1)
            path, mpath = simulate_path(p, r.iloc[-1], remaining)
            eta[name] = dict(date=str(date.date()), price=round(path.iloc[-1], 0), ma365=round(mpath.iloc[-1], 0))
        fc.update(leg_start=str(start.date()), bottom=eta)
    if plot:
        make_plots(r, rs, bands, idx, fc, tag)
    return fc


def make_plots(r, rs, bands, idx, fc, tag):
    import matplotlib; matplotlib.use("Agg")
    import matplotlib.pyplot as plt, seaborn as sns
    sns.set_theme()
    w = rs.resample("W").last()
    end = r.index[-1] + pd.Timedelta(days=60)
    if "bottom" in fc:
        end = max(end, pd.Timestamp(fc["bottom"]["slow"]["date"]) + pd.Timedelta(days=60))
    tt = pd.date_range(w.index[0], end, freq="W")
    for scale, suffix in [("log", ""), ("linear", "-linear")]:
        fig, ax = plt.subplots(figsize=(14, 4.2), dpi=150)
        ax.plot(w.index, w.values, lw=2, label="BTC / MA(365), 7-day mean")
        for k, ls in [("original", "--"), ("refit", ":")]:
            if k in bands:
                u = pd.Series(bands[k][0](years(tt)), tt)
                u = u[u > FLOOR * 0.98]
                ax.plot(u.index, u.values, ls, color="#ff4444", lw=2, label=f"upper band ({k}, meets floor {fc['bands'][k]['collapse_date'][:7]})")
        ax.plot([tt[0], tt[-1]], [FLOOR, FLOOR], "--", color="#ff4444", lw=2)
        if "bottom" in fc:
            for k, m in [("fast", "v"), ("mean", "o"), ("slow", "^")]:
                b = fc["bottom"][k]
                ax.plot(pd.Timestamp(b["date"]), FLOOR, m, color="black", ms=7,
                        label=f"potential bottom ({k}): {b['date']}, ${b['price']:,.0f}")
        ax.set_yscale(scale); ax.set_xlim(w.index[0], tt[-1])
        if scale == "linear": ax.set_ylim(0, None)
        ax.legend(loc="upper right", fontsize=8, ncol=2)
        ax.set_title(f"Bitcoin price relative to MA(365) — as of {fc['asof']}")
        fig.tight_layout(); fig.savefig(os.path.join(HERE, f"btc-over-ma365{suffix}{tag}.png")); plt.close(fig)

    fig, ax = plt.subplots(figsize=(7, 2.2), dpi=150)
    for k, ls in [("original", "-"), ("refit", ":")]:
        if k in idx:
            iw = idx[k]["2012-07":].resample("W").last()
            ax.plot(iw.index, iw.values, ls, label=k)
    ax.set_ylim(0, 100); ax.set_xlim(pd.Timestamp("2012-07-01"), r.index[-1])
    if len(idx) > 1: ax.legend(fontsize=7, loc="upper left")
    fig.tight_layout(); fig.savefig(os.path.join(HERE, f"index{tag}.png")); plt.close(fig)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--asof"); ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()
    if a.refresh or not os.path.exists(DATA):
        fetch()
    fc = run(a.asof, tag="" if not a.asof else f"-{a.asof}")
    print(json.dumps(fc, indent=2, default=str))
    if not a.asof:
        json.dump(fc, open(os.path.join(HERE, "forecast.json"), "w"), indent=2, default=str)
