from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator
from zoneinfo import ZoneInfo

ROOT_DIR = Path(__file__).resolve().parents[1]
DB_PATH = Path(os.getenv("SCANNER_DB_PATH", ROOT_DIR / "data" / "ultimate_scanner.db"))

DEFAULT_SETTINGS = {
    "primary_data_provider": "Yahoo Finance",
    "watchlist_file": "equity_l.csv",
    "eq_series_only": "true",
    "min_price": "150",
    "max_price": "3000",
    "min_daily_volume": "20000",
    "timezone": "Asia/Kolkata",
    "telegram_enabled": "false",
}


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init_db() -> None:
    with get_connection() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS app_settings (
                setting_key TEXT PRIMARY KEY,
                setting_value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS scan_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                market TEXT NOT NULL DEFAULT 'NSE',
                timeframe TEXT NOT NULL DEFAULT '1D',
                started_at TEXT NOT NULL,
                completed_at TEXT,
                status TEXT NOT NULL,
                symbols_scanned INTEGER NOT NULL DEFAULT 0,
                matches_found INTEGER NOT NULL DEFAULT 0,
                message TEXT
            );

            CREATE TABLE IF NOT EXISTS signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                market TEXT NOT NULL DEFAULT 'NSE',
                symbol TEXT NOT NULL,
                signal_type TEXT NOT NULL,
                timeframe TEXT NOT NULL DEFAULT '1D',
                pattern_name TEXT,
                signal_date TEXT NOT NULL,
                close_price REAL,
                created_at TEXT NOT NULL,
                UNIQUE(market, symbol, signal_type, timeframe, signal_date, pattern_name)
            );

            CREATE INDEX IF NOT EXISTS idx_signals_date
            ON signals(signal_date);

            CREATE INDEX IF NOT EXISTS idx_scan_runs_started
            ON scan_runs(started_at);
            """
        )
        now = datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(timespec="seconds")
        for key, value in DEFAULT_SETTINGS.items():
            connection.execute(
                """
                INSERT OR IGNORE INTO app_settings(setting_key, setting_value, updated_at)
                VALUES (?, ?, ?)
                """,
                (key, value, now),
            )

        # Yahoo Finance is fixed as the daily OHLCV source in the NSE-first release.
        connection.execute(
            """
            UPDATE app_settings
            SET setting_value = ?, updated_at = ?
            WHERE setting_key = 'primary_data_provider'
            """,
            ("Yahoo Finance", now),
        )
        connection.execute(
            "DELETE FROM app_settings WHERE setting_key = 'fallback_data_provider'"
        )


def get_settings() -> dict[str, str]:
    init_db()
    with get_connection() as connection:
        rows = connection.execute(
            "SELECT setting_key, setting_value FROM app_settings"
        ).fetchall()
    settings = DEFAULT_SETTINGS.copy()
    settings.update({row["setting_key"]: row["setting_value"] for row in rows})
    settings["primary_data_provider"] = "Yahoo Finance"
    return settings


def save_settings(values: dict[str, object]) -> None:
    values = {key: value for key, value in values.items() if key != "primary_data_provider"}
    now = datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(timespec="seconds")
    with get_connection() as connection:
        for key, value in values.items():
            connection.execute(
                """
                INSERT INTO app_settings(setting_key, setting_value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(setting_key) DO UPDATE SET
                    setting_value = excluded.setting_value,
                    updated_at = excluded.updated_at
                """,
                (key, str(value).lower() if isinstance(value, bool) else str(value), now),
            )


def get_dashboard_metrics() -> dict[str, object]:
    init_db()
    settings = get_settings()
    try:
        today = datetime.now(ZoneInfo(settings.get("timezone", "Asia/Kolkata"))).date().isoformat()
    except Exception:
        today = datetime.now().date().isoformat()

    with get_connection() as connection:
        signal_count = connection.execute(
            "SELECT COUNT(*) FROM signals WHERE market = 'NSE' AND signal_date = ? AND signal_type NOT LIKE '%SELL' AND signal_type NOT LIKE '%WATCH'",
            (today,),
        ).fetchone()[0]
        run = connection.execute(
            """
            SELECT * FROM scan_runs
            WHERE market = 'NSE'
            ORDER BY id DESC LIMIT 1
            """
        ).fetchone()
        total_signals = connection.execute(
            "SELECT COUNT(*) FROM signals WHERE market = 'NSE' AND signal_type NOT LIKE '%SELL' AND signal_type NOT LIKE '%WATCH'"
        ).fetchone()[0]

    return {
        "today_signals": signal_count,
        "total_signals": total_signals,
        "last_scan": dict(run) if run else None,
        "database_path": str(DB_PATH),
    }


def get_recent_signals(limit: int = 10) -> list[dict[str, object]]:
    init_db()
    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT market, symbol, signal_type, timeframe, pattern_name,
                   signal_date, close_price, created_at
            FROM signals
            WHERE market = 'NSE' AND signal_type NOT LIKE '%SELL' AND signal_type NOT LIKE '%WATCH'
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]



def record_scan_run(
    *,
    selected_date: str,
    started_at: str,
    completed_at: str,
    status: str,
    symbols_scanned: int,
    matches_found: int,
    message: str = "",
) -> None:
    with get_connection() as connection:
        connection.execute(
            """
            INSERT INTO scan_runs(
                market, timeframe, started_at, completed_at, status,
                symbols_scanned, matches_found, message
            )
            VALUES ('NSE', '1D', ?, ?, ?, ?, ?, ?)
            """,
            (
                started_at,
                completed_at,
                status,
                int(symbols_scanned),
                int(matches_found),
                f"Selected session: {selected_date}. {message}".strip(),
            ),
        )


def save_scan_signals(matches: list[dict[str, object]], selected_date: str) -> int:
    if not matches:
        return 0

    now = datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(timespec="seconds")
    saved = 0
    with get_connection() as connection:
        for row in matches:
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO signals(
                    market, symbol, signal_type, timeframe, pattern_name,
                    signal_date, close_price, created_at
                )
                VALUES ('NSE', ?, 'BULLISH_3_CANDLE_CONSOLIDATION', '1D', 'BULLISH_IMPULSE_3_TO_5_PLUS_2_CONSOLIDATION', ?, ?, ?)
                """,
                (
                    str(row["Symbol"]),
                    selected_date,
                    float(row["Close"]),
                    now,
                ),
            )
            saved += cursor.rowcount
    return saved



def record_intraday_scan_run(
    *,
    selected_date: str,
    timeframe: str,
    started_at: str,
    completed_at: str,
    status: str,
    symbols_scanned: int,
    matches_found: int,
    message: str = "",
) -> None:
    if timeframe not in {"1D", "1h", "5m", "15m"}:
        raise ValueError("Scanner timeframe must be 1D, 1h, 5m or 15m.")
    with get_connection() as connection:
        connection.execute(
            """
            INSERT INTO scan_runs(
                market, timeframe, started_at, completed_at, status,
                symbols_scanned, matches_found, message
            )
            VALUES ('NSE', ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                timeframe,
                started_at,
                completed_at,
                status,
                int(symbols_scanned),
                int(matches_found),
                f"Selected session: {selected_date}. {message}".strip(),
            ),
        )


def save_intraday_scan_signals(
    matches: list[dict[str, object]],
    selected_date: str,
) -> int:
    if not matches:
        return 0

    now = datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(timespec="seconds")
    saved = 0
    with get_connection() as connection:
        for row in matches:
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO signals(
                    market, symbol, signal_type, timeframe, pattern_name,
                    signal_date, close_price, created_at
                )
                VALUES ('NSE', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(row["Symbol"]),
                    f"{row['Strategy Key']}_{row['Side']}",
                    str(row["Timeframe"]),
                    str(row["Strategy"]),
                    str(row.get("Date") or selected_date),
                    float(row["Entry"]),
                    now,
                ),
            )
            saved += cursor.rowcount
    return saved
