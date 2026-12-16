import json
import math

import pytest

from pull_trades import unique_rows
from vol import DAY_MS, HOUR_MS, YEAR_MS, black_scholes, implied_vol, realized_vol, resample


def test_black_scholes_matches_a_textbook_value():
    # Spot 100, strike 100, 1 year, 20% vol, zero rates: call = put = 7.9656
    assert black_scholes(100, 100, 1, 0.2, True) == pytest.approx(7.9656, abs=1e-4)
    assert black_scholes(100, 100, 1, 0.2, False) == pytest.approx(7.9656, abs=1e-4)


@pytest.mark.parametrize("strike", [70, 95, 100, 130])
def test_put_call_parity(strike):
    call = black_scholes(100, strike, 0.25, 0.6, True)
    put = black_scholes(100, strike, 0.25, 0.6, False)
    assert call - put == pytest.approx(100 - strike)


@pytest.mark.parametrize("call", [True, False])
@pytest.mark.parametrize("sigma", [0.15, 0.5, 1.2])
@pytest.mark.parametrize("strike", [90, 100, 115])
def test_implied_vol_recovers_the_vol_that_made_the_price(call, sigma, strike):
    price = black_scholes(100, strike, 30 / 365.25, sigma, call)
    assert implied_vol(price, 100, strike, 30 / 365.25, call) == pytest.approx(sigma, abs=1e-3)


@pytest.mark.parametrize("price", [10.0, 9.0, 100.0])
def test_impossible_prices_have_no_implied_vol(price):
    # An in-the-money call is worth more than 10 and less than the spot price.
    assert implied_vol(price, 100, 90, 0.1, True) is None


def test_resample_keeps_the_last_price_when_trades_arrive_newest_first():
    newest_first = [(HOUR_MS + 5, 103.0), (50, 102.0), (10, 101.0)]
    assert resample(newest_first) == [(50, 102.0), (HOUR_MS + 5, 103.0)]


def hourly_walk(daily_vol, days):
    """A price that moves up and down by the same amount every hour."""
    step = daily_vol / math.sqrt(24)
    return [(i * HOUR_MS, 100 * math.exp(step * (i % 2))) for i in range(days * 24 + 1)]


def test_realized_vol_matches_a_known_series():
    assert realized_vol(hourly_walk(0.02, 30), 0, 30 * DAY_MS) == pytest.approx(0.02 * math.sqrt(365.25))


def test_realized_vol_divides_by_the_time_that_passed():
    # One 10% move across a 2-day gap is a 2-day return, not a 1-hour return.
    series = [(0, 100.0), (2 * DAY_MS, 110.0)]
    expected = abs(math.log(1.1)) / math.sqrt(2 * DAY_MS / YEAR_MS)
    assert realized_vol(series, 0, 2 * DAY_MS, min_obs=2) == pytest.approx(expected)


def test_realized_vol_needs_enough_data():
    assert realized_vol([(0, 100.0), (HOUR_MS, 101.0)], 0, DAY_MS) is None


def test_both_sides_of_a_trade_are_kept_and_repeats_are_dropped():
    rows = [("t1", 1), ("t1", 2), ("t1", 1), ("t2", 1)]
    lines = [json.dumps({"trade_id": t, "subaccount_id": a}) for t, a in rows]
    assert list(unique_rows(lines)) == [lines[0], lines[1], lines[3]]
