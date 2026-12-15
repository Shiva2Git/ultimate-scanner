from __future__ import annotations

import unittest
from unittest.mock import patch

import pandas as pd

from markets.nse import data_provider


def make_yahoo_batch(
    tickers: list[str],
    *,
    ticker_first: bool = True,
    include_second_ticker: bool = True,
) -> pd.DataFrame:
    fields = ["Open", "High", "Low", "Close", "Volume"]
    selected_tickers = tickers if include_second_ticker else tickers[:1]
    columns = []
    values = {}
    for ticker_index, ticker in enumerate(selected_tickers):
        base = 100.0 + ticker_index * 100.0
        for field, value in zip(
            fields,
            [base, base + 5, base - 2, base + 3, 50000 + ticker_index],
        ):
            column = (ticker, field) if ticker_first else (field, ticker)
            columns.append(column)
            values[column] = [value, value + 1]

    frame = pd.DataFrame(values, index=pd.to_datetime(["2026-12-14", "2026-12-15"]))
    frame.columns = pd.MultiIndex.from_tuples(columns)
    return frame


class YahooBatchNormalizationTests(unittest.TestCase):
    def setUp(self) -> None:
        with data_provider._CACHE_LOCK:
            data_provider._CANDLE_CACHE.clear()

    def test_extracts_each_ticker_without_mixing_ohlcv(self) -> None:
        tickers = ["ALPHA.NS", "BETA.NS"]
        raw = make_yahoo_batch(tickers, ticker_first=True)

        with patch.object(data_provider.yf, "download", return_value=raw) as download:
            frames, errors = data_provider.fetch_daily_ohlcv_batch(
                ["ALPHA", "BETA"],
                start="2026-12-01",
                end="2026-12-16",
                download_threads=4,
            )

        self.assertEqual(errors, {})
        self.assertEqual(float(frames["ALPHA"]["Open"].iloc[0]), 100.0)
        self.assertEqual(float(frames["BETA"]["Open"].iloc[0]), 200.0)
        self.assertEqual(float(frames["ALPHA"]["Close"].iloc[0]), 103.0)
        self.assertEqual(float(frames["BETA"]["Close"].iloc[0]), 203.0)
        self.assertEqual(download.call_count, 1)

    def test_supports_reversed_yahoo_multiindex_levels(self) -> None:
        tickers = ["GAMMA.NS", "DELTA.NS"]
        raw = make_yahoo_batch(tickers, ticker_first=False)

        with patch.object(data_provider.yf, "download", return_value=raw):
            frames, errors = data_provider.fetch_daily_ohlcv_batch(
                ["GAMMA", "DELTA"],
                start="2026-12-01",
                end="2026-12-16",
            )

        self.assertEqual(errors, {})
        self.assertEqual(float(frames["GAMMA"]["Close"].iloc[0]), 103.0)
        self.assertEqual(float(frames["DELTA"]["Close"].iloc[0]), 203.0)

    def test_missing_ticker_group_is_reported_as_empty_data_not_wrong_stock_data(self) -> None:
        tickers = ["EPSILON.NS", "ZETA.NS"]
        raw = make_yahoo_batch(tickers, include_second_ticker=False)

        with patch.object(data_provider.yf, "download", return_value=raw):
            frames, errors = data_provider.fetch_daily_ohlcv_batch(
                ["EPSILON", "ZETA"],
                start="2026-12-01",
                end="2026-12-16",
            )

        self.assertEqual(errors, {})
        self.assertFalse(frames["EPSILON"].empty)
        self.assertTrue(frames["ZETA"].empty)

    def test_successful_batch_is_cached_for_repeat_scans(self) -> None:
        tickers = ["THETA.NS", "IOTA.NS"]
        raw = make_yahoo_batch(tickers)

        with patch.object(data_provider.yf, "download", return_value=raw) as download:
            first, first_errors = data_provider.fetch_daily_ohlcv_batch(
                ["THETA", "IOTA"],
                start="2026-12-01",
                end="2026-12-16",
            )
            second, second_errors = data_provider.fetch_daily_ohlcv_batch(
                ["THETA", "IOTA"],
                start="2026-12-01",
                end="2026-12-16",
            )

        self.assertEqual(first_errors, {})
        self.assertEqual(second_errors, {})
        self.assertEqual(download.call_count, 1)
        self.assertEqual(float(second["THETA"]["Close"].iloc[0]), 103.0)
        self.assertIsNot(first["THETA"], second["THETA"])


if __name__ == "__main__":
    unittest.main()
