# Bitcoin NoPanic Index (reconstruction)

A rebuild of the [Bitcoin NoPanic Index](https://tommaso-soru.it/portfolio/bitcoin-nopanic-index)
from the published description and charts. The original code was lost (or at least, it's on the laptop).

```
pip install pandas numpy scipy matplotlib seaborn
python nopanic.py --refresh           # fetch fresh prices, write charts + forecast.json
python nopanic.py --asof 2026-02-15   # backtest as of a past date
```

## Method

* **Ratio**: BTC price / MA(365). Prices come from blockchain.info's daily average (2010 onwards),
  patched with Kraken daily closes for the last ~720 days.
* **Floor**: 0.42, the empirical level the ratio reached at least four times without breaking below it.
* **Upper band**: a straight line (in linear space) through the last two cycle tops of the 7-day-mean
  ratio. On the log chart it bends down ever faster, which is the "exponentially shrinking" look.
  The *original* band uses the 2017-12 and 2024-03 tops. The ratio broke through it in Oct 2026,
  so a *refit* band uses the 2024-03 and 2026-10 tops instead.
* **Index**: `100 · (ratio − floor) / (upper − floor)`, clipped to 0–100. Undefined once the band meets the floor.
* **Next potential bottom**: past bear legs went from the first close below MA(365) to the floor in
  153, 183 and 202 days (2014, 2021–22, 2018). The script applies the same fast, mean and slow durations
  to the current leg. The price is the floor × MA(365) on a path where the ratio glides log-linearly
  to 0.42 and the MA is recomputed from that same path.

Backtest as of 2026-02-15: the index comes out at 41.5 (published: 41.8). The bottom window is
10 May to 2 June 2026 (published: late May 2026, $41,415). For the record, BTC was ~$73k in late May 2026.
