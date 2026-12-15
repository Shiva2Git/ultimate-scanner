from __future__ import annotations

import unittest
from unittest.mock import patch

import pandas as pd

from markets.nse.intraday_backtester import simulate_symbol_trades
from markets.nse.intraday_strategies import BREAKOUT_STRATEGY


class IntradayBacktesterTests(unittest.TestCase):
    def make_history(self, session_volume: int = 30000) -> pd.DataFrame:
        index = pd.date_range(
            "2026-12-10 09:15",
            periods=30,
            freq="5min",
            tz="Asia/Kolkata",
        )
        per_bar = session_volume // len(index)
        frame = pd.DataFrame(
            {
                "Open": [100.0] * len(index),
                "High": [101.0] * len(index),
                "Low": [99.0] * len(index),
                "Close": [100.0] * len(index),
                "Volume": [per_bar] * len(index),
            },
            index=index,
        )
        frame.iloc[-2, frame.columns.get_loc("Open")] = 101.0
        frame.iloc[-1, frame.columns.get_loc("Close")] = 103.0
        return frame

    def test_enters_next_bar_open_exits_same_session_close_and_deducts_costs(self) -> None:
        candles = self.make_history()
        signal_time = candles.index[-3]

        fake_signal = {
            "Strategy": "Combined VWAP Pullback + Impulse Breakout",
            "Strategy Key": "COMBINED_VWAP_IMPULSE_BUY",
            "Side": "BUY",
            "Timeframe": "5m",
            "Candle Time": signal_time.isoformat(),
            "Entry": 100.0,
            "Volume Ratio": 1.5,
            "Reason": "Synthetic signal for test.",
            "Setup": "VWAP Pullback Continuation",
        }

        with patch(
            "markets.nse.intraday_backtester.evaluate_intraday_strategies",
            side_effect=lambda frame, **kwargs: (
                [fake_signal] if frame.index[-1] == signal_time else []
            ),
        ):
            trades, stats = simulate_symbol_trades(
                candles,
                "TEST",
                timeframe="5m",
                start_date=signal_time.date(),
                end_date=signal_time.date(),
                minimum_session_volume=20000,
                min_price=1.0,
                max_price=1000.0,
                capital_per_trade=20000.0,
                charges_bps_round_trip=6.0,
                slippage_bps_per_side=5.0,
            )

        self.assertEqual(len(trades), 1)
        trade = trades[0]
        self.assertAlmostEqual(trade["Entry"], 101.0)
        self.assertAlmostEqual(trade["Exit"], 103.0)
        self.assertEqual(trade["Quantity"], 198)
        self.assertGreater(trade["Gross P&L"], trade["Net P&L"])
        self.assertGreater(trade["Charges"], 0)
        self.assertGreater(trade["Slippage"], 0)
        self.assertEqual(stats["signals_detected"], 1)

    def test_backtester_rejects_signal_from_unselected_strategy(self) -> None:
        candles = self.make_history()
        signal_time = candles.index[-3]
        unrelated_signal = {
            "Strategy": "VWAP Pullback Continuation",
            "Strategy Key": "VWAP_PULLBACK_CONTINUATION",
            "Side": "BUY",
            "Timeframe": "5m",
            "Candle Time": signal_time.isoformat(),
            "Entry": 100.0,
            "Volume Ratio": 1.5,
            "Reason": "This setup was not selected.",
        }

        with patch(
            "markets.nse.intraday_backtester.evaluate_intraday_strategies",
            side_effect=lambda frame, **kwargs: (
                [unrelated_signal] if frame.index[-1] == signal_time else []
            ),
        ):
            trades, stats = simulate_symbol_trades(
                candles,
                "TEST",
                timeframe="5m",
                start_date=signal_time.date(),
                end_date=signal_time.date(),
                minimum_session_volume=20000,
                min_price=1.0,
                max_price=1000.0,
                capital_per_trade=20000.0,
                charges_bps_round_trip=6.0,
                slippage_bps_per_side=5.0,
                selected_strategy=BREAKOUT_STRATEGY,
            )

        self.assertEqual(trades, [])
        self.assertEqual(stats["signals_detected"], 0)

    def test_backtester_evaluates_only_the_selected_strategy(self) -> None:
        candles = self.make_history()
        signal_time = candles.index[-3]
        fake_signal = {
            "Strategy": BREAKOUT_STRATEGY,
            "Strategy Key": "IMPULSE_CONSOLIDATION_BREAKOUT",
            "Side": "BUY",
            "Timeframe": "5m",
            "Candle Time": signal_time.isoformat(),
            "Entry": 100.0,
            "Volume Ratio": 1.5,
            "Reason": "Selected breakout strategy test.",
        }
        evaluated_strategies = []

        def selected_strategy_detector(frame, **kwargs):
            selected = kwargs.get("enabled_strategies")
            evaluated_strategies.append(selected)
            if frame.index[-1] == signal_time and selected == [BREAKOUT_STRATEGY]:
                return [fake_signal]
            return []

        with patch(
            "markets.nse.intraday_backtester.evaluate_intraday_strategies",
            side_effect=selected_strategy_detector,
        ):
            trades, stats = simulate_symbol_trades(
                candles,
                "TEST",
                timeframe="5m",
                start_date=signal_time.date(),
                end_date=signal_time.date(),
                minimum_session_volume=20000,
                min_price=1.0,
                max_price=1000.0,
                capital_per_trade=20000.0,
                charges_bps_round_trip=6.0,
                slippage_bps_per_side=5.0,
                selected_strategy=BREAKOUT_STRATEGY,
            )

        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["Setup"], BREAKOUT_STRATEGY)
        self.assertIn([BREAKOUT_STRATEGY], evaluated_strategies)
        self.assertEqual(stats["signals_detected"], 1)

    def test_ignores_signal_until_session_volume_reaches_threshold(self) -> None:
        candles = self.make_history(session_volume=15000)
        signal_time = candles.index[-3]
        fake_signal = {
            "Strategy": "Combined VWAP Pullback + Impulse Breakout",
            "Strategy Key": "COMBINED_VWAP_IMPULSE_BUY",
            "Side": "BUY",
            "Timeframe": "5m",
            "Candle Time": signal_time.isoformat(),
            "Entry": 100.0,
            "Volume Ratio": 1.5,
            "Reason": "Synthetic signal for test.",
            "Setup": "Impulse and Consolidation Breakout",
        }

        with patch(
            "markets.nse.intraday_backtester.evaluate_intraday_strategies",
            return_value=[fake_signal],
        ) as detector:
            trades, stats = simulate_symbol_trades(
                candles,
                "TEST",
                timeframe="5m",
                start_date=signal_time.date(),
                end_date=signal_time.date(),
                minimum_session_volume=20000,
                min_price=1.0,
                max_price=1000.0,
                capital_per_trade=20000.0,
                charges_bps_round_trip=6.0,
                slippage_bps_per_side=5.0,
            )

        self.assertEqual(trades, [])
        self.assertEqual(detector.call_count, 0)
        self.assertEqual(stats["low_volume_sessions"], 1)


if __name__ == "__main__":
    unittest.main()
