# Are crypto options overpriced?

[![CI](https://github.com/warfield2016/crypto-options-study/actions/workflows/ci.yml/badge.svg)](https://github.com/warfield2016/crypto-options-study/actions/workflows/ci.yml)

If options cost more than the price moves that follow, selling them should pay. I tested that on [Derive](https://www.derive.xyz), an on-chain options exchange, using 80,796 trades from 23 June to 21 September 2026.

**It depends on how you measure it:**

- **By volatility, yes.** About two thirds of the expired BTC and ETH trades were priced for bigger moves than the ones that followed.
- **By money, there is no clear answer.** Before trading costs, buyers of BTC options lost 23.5% of what they paid, buyers of ETH options gained 51.2%, and HYPE was close to even.
- **At live quotes, no.** On 22 September, four of the six expiries in the chart were already below recent volatility. After trading costs, all six were.

![Premium before and after trading costs](images/after-costs.svg)

## Results

For the 48,371 trades in options that have since expired, I compared the volatility in the price with the volatility that followed:

| | Trades | Implied vol | Realized vol | Median premium | Buyers' result |
|---|---|---|---|---|---|
| BTC | 13,426 | 38.5% | 37.2% | +3.3 points | −23.5% |
| ETH | 22,574 | 51.9% | 48.2% | +5.3 points | +51.2% |
| HYPE | 9,128 | 79.3% | 74.6% | +8.5 points | +0.7% |

The two volatility columns are averages. The buyers' result is the payoff compared with the exchange's mark price, before costs. SOL, ZEC, XRP and XAUT had fewer than 1,000 trades each, too few to rely on.

The chart shows the same question for options on sale on 22 September, for every expiry with at least six two-sided quotes near the money. After half the spread, the premium is between −3.0 and −4.8 points.

## What this can't show

- **One kind of market.** BTC rose 36.5% and ETH 65% in these 90 days, with no crash. Of the 4,447 trades in BTC and ETH puts more than 5% out of the money, all but 3 expired worthless. A backtest on this window will always say "sell puts", and that would be hindsight.
- **Mostly short-dated options.** Only 7% of the expired trades were in options with more than 30 days left.
- **Uncertain realized volatility.** Sampling prices hourly, every four hours or daily moves the 30-day figure by about 5 to 8 points. That is more than any premium before costs in the chart.

## Mistakes the code now guards against

- The exchange lists trades newest first. Without sorting, hourly prices used the first trade of each hour instead of the last.
- Both sides of a trade share one ID. Removing duplicates by that ID alone drops half of the data.
- Settlement prices guessed from nearby trades were up to 2.2% off. The study uses the exchange's own, and stops if it can't get them.

## Run it

Needs Python 3.11, [uv](https://docs.astral.sh/uv/) and curl. No account or API key.

```bash
uv run python pull_trades.py              # 90 days of trades, can be stopped and restarted
uv run python pull_quotes.py BTC ETH HYPE # current quotes
uv run python backtest_expired.py         # were past prices too high?
uv run python forward_premium.py          # what do prices imply now?
uv run python after_costs.py              # what is left after the spread?
uv run pytest
```

The trade data isn't included, because Derive limits how its data can be shared. New downloads cover a different 90 days, so the numbers will differ. Not financial advice.
