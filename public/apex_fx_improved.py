#!/usr/bin/env python3
"""APEX FX INTELLIGENCE - single-file Forex signal platform (signals only; NO trade execution).

HOW TO USE (Windows):
  1. Install Python 3.10+ (3.12 recommended) from python.org and tick "Add python.exe to PATH".
  2. Open MetaTrader 5 and log in to your broker account (it must stay open).
  3. Save this file anywhere (e.g. your Desktop) and DOUBLE-CLICK it.
     First run installs the packages it needs, creates a .env file next to it with a random access key,
     starts the platform and opens your browser already signed in. Close the black window to stop it.
OPTIONAL: edit the .env file that appears next to this file (broker UTC offset, Telegram, calendar feed).
          Set SERVER_UTC_OFFSET_HOURS to your broker's server time minus UTC (recommended).
TESTS:    pip install pytest, then:  pytest apex_fx.py -q   (fixture data only; MT5 code needs a real terminal)
NOTE:     the dashboard loads Tailwind and TradingView Lightweight Charts from CDNs, so the browser needs internet.
"""
from __future__ import annotations


def _pause(msg: str = "Press Enter to close this window...") -> None:
    """Keep a double-clicked console window open so the user can read errors."""
    try:
        if sys.stdin is not None and sys.stdin.isatty():
            input(msg)
    except Exception:
        pass


def _bootstrap() -> None:
    """Install missing third-party packages on first double-click run (runs only when executed as a script)."""
    import importlib.util, subprocess
    if sys.version_info < (3, 10):
        print(f"Python 3.10+ is required (found {sys.version.split()[0]}). Install Python 3.12 from python.org.")
        _pause(); sys.exit(1)
    need = {"numpy": "numpy", "pandas": "pandas", "fastapi": "fastapi", "uvicorn": "uvicorn[standard]", "httpx": "httpx"}
    if sys.platform == "win32":
        need["MetaTrader5"] = "MetaTrader5"
    missing = [pip for mod, pip in need.items() if importlib.util.find_spec(mod) is None]
    if missing:
        print("First run: installing required packages:", ", ".join(missing), "(this can take a minute)")
        if subprocess.call([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", *missing]) != 0:
            print("Package installation failed. Check your internet connection and run again.")
            _pause(); sys.exit(1)


import sys  # noqa: E402
if __name__ == "__main__":
    _bootstrap()

import asyncio, contextvars, hmac, json, logging, math, os, re, secrets, socket, sqlite3, threading, time, uuid, webbrowser
from pathlib import Path
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone, timedelta
from enum import Enum
from typing import Any, Optional, Protocol
import numpy as np
import pandas as pd

log = logging.getLogger("apex")


# ======== (ported, tested) app/mt5/provider.py ========
"""Market data provider interface. The MT5 implementation is the only production source."""
from dataclasses import dataclass
from enum import Enum
from typing import Protocol
import pandas as pd


class ConnectionState(str, Enum):
    LIVE = "LIVE"
    DISCONNECTED = "DISCONNECTED"
    DATA_STALE = "DATA STALE"


TIMEFRAMES = ("H4", "H1", "M30", "M15", "M5")


@dataclass(frozen=True)
class Tick:
    symbol: str
    bid: float
    ask: float
    time: int  # unix seconds, server clock

    @property
    def spread(self) -> float:
        return self.ask - self.bid


@dataclass(frozen=True)
class SymbolSpec:
    name: str
    digits: int
    point: float
    tick_size: float
    tick_value: float
    contract_size: float
    volume_min: float
    volume_step: float
    path: str = ""


class MarketDataProvider(Protocol):
    def connect(self) -> bool: ...
    def shutdown(self) -> None: ...
    def is_connected(self) -> bool: ...
    def symbols(self) -> list[str]: ...
    def symbol_spec(self, symbol: str) -> SymbolSpec | None: ...
    def tick(self, symbol: str) -> Tick | None: ...
    def candles(self, symbol: str, timeframe: str, count: int) -> pd.DataFrame: ...

# ======== (ported, tested) app/mt5/symbols.py ========
"""Broker symbol normalisation and classification. Brokers differ, so nothing is assumed."""
import re

MAJORS = {"EURUSD", "GBPUSD", "USDJPY", "USDCHF", "USDCAD", "AUDUSD", "NZDUSD"}
CCY = {"USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD"}
EXOTIC_CCY = {"TRY", "ZAR", "MXN", "SEK", "NOK", "DKK", "PLN", "HUF", "CZK", "SGD", "HKD",
              "CNH", "CNY", "THB", "ILS", "RUB", "INR", "KES", "NGN"}
INDEX_HINTS = ("US30", "US500", "NAS100", "USTEC", "SPX", "GER40", "DE40", "DAX", "UK100",
               "JP225", "FRA40", "AUS200", "DJ30", "NDX", "WS30", "HK50", "EU50")
_CORE = re.compile(r"(XAUUSD|XAGUSD|[A-Z]{2,5}\d{2,3})")
_KNOWN_PAIR = re.compile(r"(?:^|[^A-Z])((?:" + "|".join(sorted(CCY | EXOTIC_CCY)) + r")(?:" + "|".join(sorted(CCY | EXOTIC_CCY)) + r"))(?:[^A-Z]|$)")
_ANY_PAIR = re.compile(r"([A-Z]{6})")


def core_name(broker_symbol: str) -> str:
    """Extract the canonical instrument name from a broker symbol (e.g. 'm.XAUUSD.pro', 'EUR/USD', 'MICROEURUSD')."""
    s = broker_symbol.upper().replace("/", "").replace("_", "").replace("-", "")
    m = _CORE.search(s)
    if m:
        return m.group(1)
    # Prefer known FX currency pairs inside prefixed/suffixed broker names (e.g. MICROEURUSD -> EURUSD)
    ccys = CCY | EXOTIC_CCY
    for i in range(max(0, len(s) - 5)):
        cand = s[i:i + 6]
        if cand.isalpha() and cand[:3] in ccys and cand[3:] in ccys and cand[:3] != cand[3:]:
            return cand
    m_sep = _ANY_PAIR.search(broker_symbol.upper())
    if m_sep:
        return m_sep.group(1)
    return s


def classify(broker_symbol: str) -> str:
    name = core_name(broker_symbol)
    if name == "XAUUSD":
        return "gold"
    if name == "XAGUSD":
        return "silver"
    if any(name.startswith(h) or h in name for h in INDEX_HINTS):
        return "index"
    if len(name) == 6 and name[:3].isalpha() and name[3:].isalpha():
        base, quote = name[:3], name[3:]
        if name in MAJORS:
            return "major"
        if base in EXOTIC_CCY or quote in EXOTIC_CCY:
            return "exotic"
        if base in CCY and quote in CCY:
            return "minor"
    return "other"


def find_symbol(available: list[str], wanted: str) -> str | None:
    """Resolve e.g. 'XAUUSD' to the broker's actual name ('XAUUSD.m', 'GOLD' is NOT guessed)."""
    wanted = wanted.upper()
    exact = [s for s in available if s.upper() == wanted]
    if exact:
        return exact[0]
    matches = [s for s in available if core_name(s) == wanted]
    return min(matches, key=len) if matches else None

# ======== (ported, tested) app/mt5/client.py ========
"""MetaTrader 5 provider. Requires Windows + a running terminal. Never fabricates data."""
import logging
import pandas as pd

log = logging.getLogger("apex.mt5")

TF_SECONDS = {"M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400}
COLUMNS = ["time", "open", "high", "low", "close", "tick_volume", "spread"]


class MT5Provider:
    def __init__(self, path: str = "", login: int | None = None, password: str = "", server: str = ""):
        self._path, self._login, self._password, self._server = path, login, password, server
        self._mt5 = None
        self._lock = threading.RLock()

    def _lib(self):
        if self._mt5 is None:
            try:
                import MetaTrader5 as mt5  # only available on Windows
            except ImportError as exc:
                raise RuntimeError("MetaTrader5 package unavailable (Windows + MT5 terminal required)") from exc
            self._mt5 = mt5
        return self._mt5

    def connect(self) -> bool:
        with self._lock:
            mt5 = self._lib()
            kwargs = {}
            if self._path:
                kwargs["path"] = self._path
            if self._login and self._password and self._server:
                kwargs.update(login=self._login, password=self._password, server=self._server)
            ok = mt5.initialize(**kwargs)
            if not ok:
                err = mt5.last_error()
                hint = {
                    -10004: "No IPC connection: make sure MetaTrader 5 terminal is open and logged in.",
                    -10003: "IPC initialize failed: run Python and MT5 with the same Administrator privilege level.",
                    -10005: "IPC timeout: wait for MT5 to finish loading and retry.",
                    -6: "Authorization failed: check MT5_LOGIN, MT5_PASSWORD, and MT5_SERVER in .env.",
                }.get(err[0] if isinstance(err, tuple) and err else None, "Check MT5 terminal status and .env MT5_PATH.")
                log.error("mt5 initialize failed: %s (%s)", err, hint)
            return bool(ok)

    def shutdown(self) -> None:
        with self._lock:
            if self._mt5 is not None:
                self._mt5.shutdown()

    def is_connected(self) -> bool:
        with self._lock:
            info = self._lib().terminal_info()
            return bool(info and info.connected)

    def symbols(self) -> list[str]:
        with self._lock:
            res = self._lib().symbols_get()
            return [s.name for s in res] if res else []

    def symbol_spec(self, symbol: str) -> SymbolSpec | None:
        with self._lock:
            mt5 = self._lib()
            if not mt5.symbol_select(symbol, True):
                return None
            i = mt5.symbol_info(symbol)
            if i is None or not (i.point > 0 and i.trade_tick_size > 0 and i.volume_min > 0):
                return None
            return SymbolSpec(symbol, int(i.digits), float(i.point), float(i.trade_tick_size),
                              float(i.trade_tick_value), float(i.trade_contract_size),
                              float(i.volume_min), float(i.volume_step or i.volume_min), str(i.path))

    def select_symbol(self, symbol: str) -> bool:
        with self._lock:
            return bool(self._lib().symbol_select(symbol, True))

    def tick(self, symbol: str) -> Tick | None:
        with self._lock:
            mt5 = self._lib()
            t = mt5.symbol_info_tick(symbol)
            if t is None:
                mt5.symbol_select(symbol, True)
                t = mt5.symbol_info_tick(symbol)
            if t is None:
                return None
            bid, ask = float(t.bid), float(t.ask)
            if not (math.isfinite(bid) and math.isfinite(ask) and bid > 0 and ask >= bid):
                return None
            return Tick(symbol, bid, ask, int(t.time))

    def candles(self, symbol: str, timeframe: str, count: int) -> pd.DataFrame:
        if timeframe not in TF_SECONDS or count <= 0:
            raise ValueError(f"invalid timeframe {timeframe} or count {count}")
        with self._lock:
            mt5 = self._lib()
            mt5.symbol_select(symbol, True)
            tf = getattr(mt5, f"TIMEFRAME_{timeframe}")
            rates = mt5.copy_rates_from_pos(symbol, tf, 0, int(count))
            if rates is None or len(rates) == 0:
                return pd.DataFrame(columns=COLUMNS)
            df = pd.DataFrame(rates)[COLUMNS]
            return df.drop_duplicates(subset=["time"], keep="last").sort_values("time").reset_index(drop=True)

    def account_info(self) -> Optional[dict]:
        with self._lock:
            i = self._lib().account_info()
            return {"balance": float(i.balance), "equity": float(i.equity), "currency": str(i.currency),
                    "leverage": int(i.leverage)} if i else None

# ======== (ported, tested) app/mt5/health.py ========
import time


def connection_state(provider: MarketDataProvider, probe_symbol: str | None,
                     stale_seconds: int, now: float | None = None,
                     server_offset: int = 0) -> ConnectionState:
    """DISCONNECTED if terminal is offline; DATA STALE if the probe tick is older than stale_seconds."""
    try:
        if not provider.is_connected():
            return ConnectionState.DISCONNECTED
        if probe_symbol is None:
            return ConnectionState.DATA_STALE
        tick = provider.tick(probe_symbol)
    except Exception:
        return ConnectionState.DISCONNECTED
    if tick is None:
        return ConnectionState.DATA_STALE
    age = (now if now is not None else time.time()) - (tick.time - server_offset)
    return ConnectionState.LIVE if age <= stale_seconds else ConnectionState.DATA_STALE

# ======== (ported, tested) app/data/candles.py ========
import pandas as pd


def closed_only(df: pd.DataFrame, timeframe: str, server_now: int) -> pd.DataFrame:
    """Drop the still-forming candle. A candle is closed only once open_time + tf_seconds <= server_now."""
    if df.empty:
        return df
    return df[df["time"] + TF_SECONDS[timeframe] <= server_now].reset_index(drop=True)


def validate(df: pd.DataFrame) -> list[str]:
    """Return a list of data problems (empty list = clean)."""
    problems: list[str] = []
    if df.empty:
        return ["no candles"]
    if df["time"].duplicated().any():
        problems.append("duplicate timestamps")
    if not df["time"].is_monotonic_increasing:
        problems.append("timestamps not ascending")
    if df[["open", "high", "low", "close"]].isna().any().any():
        problems.append("NaN prices")
    bad = (df["high"] < df[["open", "close", "low"]].max(axis=1)) | (df["low"] > df[["open", "close", "high"]].min(axis=1))
    if bad.any():
        problems.append("inconsistent OHLC")
    return problems


class CandleTracker:
    """Prevents the same closed candle being processed twice per (symbol, timeframe)."""

    def __init__(self) -> None:
        self._last: dict[tuple[str, str], int] = {}

    def peek(self, symbol: str, timeframe: str, closed: pd.DataFrame) -> pd.DataFrame:
        """Unprocessed candles WITHOUT marking them processed."""
        return closed[closed["time"] > self._last.get((symbol, timeframe), -1)]

    def mark(self, symbol: str, timeframe: str, last_time: int) -> None:
        self._last[(symbol, timeframe)] = max(last_time, self._last.get((symbol, timeframe), -1))

    def new_candles(self, symbol: str, timeframe: str, closed: pd.DataFrame) -> pd.DataFrame:
        key = (symbol, timeframe)
        last = self._last.get(key, -1)
        fresh = closed[closed["time"] > last]
        if not fresh.empty:
            self._last[key] = int(fresh["time"].iloc[-1])
        return fresh

# ======== (ported, tested) app/data/service.py ========
import time
import pandas as pd


def estimate_server_offset(server_tick_time: int, utc_now: float | None = None, step: int = 1800) -> int:
    """MT5 tick/bar times are broker-server time encoded as epoch. Offset = server - UTC, rounded to
    `step` seconds (broker zones are multiples of 30 min). Only valid when the tick is fresh
    (market open); a stale tick would yield a wrong offset."""
    utc_now = time.time() if utc_now is None else utc_now
    return int(round((server_tick_time - utc_now) / step) * step)


class MarketData:
    """Closed, validated candles for a symbol. Raises on bad data so the signal engine returns NO TRADE."""

    def __init__(self, provider: MarketDataProvider, server_offset: int = 0):
        self.provider = provider
        self.server_offset = server_offset

    def closed_candles(self, symbol: str, timeframe: str, count: int = 500) -> pd.DataFrame:
        tick = self.provider.tick(symbol)
        if tick is None:
            raise ValueError(f"{symbol}: no tick available")
        df = self.provider.candles(symbol, timeframe, count)
        df = closed_only(df, timeframe, server_now=tick.time)
        problems = validate(df)
        if problems:
            raise ValueError(f"{symbol} {timeframe}: {', '.join(problems)}")
        return df

# ======== (ported, tested) app/analysis/indicators.py ========
"""Deterministic indicators (pure pandas/numpy, Wilder smoothing where standard). No look-ahead."""
import numpy as np
import pandas as pd


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def _wilder(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    gain, loss = _wilder(d.clip(lower=0), n), _wilder((-d).clip(lower=0), n)
    rs = gain / loss.replace(0.0, np.nan)
    out = 100.0 - 100.0 / (1.0 + rs)
    out = out.where(loss != 0, 100.0)
    out = out.where(~((gain == 0) & (loss == 0)), 50.0)
    return out.where(gain.notna() & loss.notna())


def true_range(df: pd.DataFrame) -> pd.Series:
    pc = df["close"].shift()
    return pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()],
                     axis=1).max(axis=1)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    return _wilder(true_range(df), n)


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    line = ema(close, fast) - ema(close, slow)
    sig = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return pd.DataFrame({"macd": line, "signal": sig, "hist": line - sig})


def adx(df: pd.DataFrame, n: int = 14) -> pd.DataFrame:
    up, down = df["high"].diff(), -df["low"].diff()
    plus = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=df.index)
    minus = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=df.index)
    a = atr(df, n)
    safe_a = a.replace(0.0, np.nan)
    pdi = (100.0 * _wilder(plus, n) / safe_a).where(a != 0, 0.0)
    mdi = (100.0 * _wilder(minus, n) / safe_a).where(a != 0, 0.0)
    di_sum = pdi + mdi
    dx = (100.0 * (pdi - mdi).abs() / di_sum.replace(0.0, np.nan)).where(di_sum != 0, 0.0)
    dx = dx.where(a.notna())
    return pd.DataFrame({"adx": _wilder(dx.dropna(), n).reindex(df.index), "plus_di": pdi, "minus_di": mdi})


def bollinger(close: pd.Series, n: int = 20, k: float = 2.0) -> pd.DataFrame:
    mid = close.rolling(n).mean()
    sd = close.rolling(n).std(ddof=0)
    return pd.DataFrame({"mid": mid, "upper": mid + k * sd, "lower": mid - k * sd})

# ======== (ported, tested) app/analysis/structure.py ========
"""Market structure: swings, BOS/CHoCH, equal highs/lows, liquidity sweeps.
No look-ahead: a swing at bar i (fractal, n bars each side) is only *known* at bar i+n (`confirmed_idx`);
every event records the bar that triggered it and that bar's timestamp."""
from dataclasses import dataclass
import pandas as pd


@dataclass(frozen=True)
class Swing:
    idx: int
    time: int
    kind: str            # "high" | "low"
    price: float
    confirmed_idx: int


@dataclass(frozen=True)
class StructureEvent:
    kind: str            # "BOS" | "CHoCH"
    direction: str       # "bullish" | "bearish"
    idx: int             # bar whose CLOSE broke the level
    time: int
    level: float
    swing_time: int


@dataclass(frozen=True)
class Sweep:
    direction: str       # "bearish" = buy-side liquidity swept above a high; "bullish" = sell-side swept below a low
    idx: int
    time: int
    level: float
    swing_time: int


def find_swings(df: pd.DataFrame, n: int = 2) -> list[Swing]:
    out: list[Swing] = []
    h, l, t = df["high"].to_numpy(), df["low"].to_numpy(), df["time"].to_numpy()
    for i in range(n, len(df) - n):
        win_h, win_l = h[i - n:i + n + 1], l[i - n:i + n + 1]
        if h[i] == win_h.max() and (win_h == h[i]).sum() == 1:
            out.append(Swing(i, int(t[i]), "high", float(h[i]), i + n))
        if l[i] == win_l.min() and (win_l == l[i]).sum() == 1:
            out.append(Swing(i, int(t[i]), "low", float(l[i]), i + n))
    return sorted(out, key=lambda s: (s.idx, s.kind))


def structure_events(df: pd.DataFrame, swings: list[Swing]) -> tuple[list[StructureEvent], str]:
    """Returns (events, current_trend). Trend: 'bullish' | 'bearish' | 'none'. Breaks are by CLOSE."""
    events: list[StructureEvent] = []
    trend = "none"
    last_high = last_low = None  # most recent confirmed, unbroken swing
    closes, times = df["close"].to_numpy(), df["time"].to_numpy()
    by_confirm: dict[int, list[Swing]] = {}
    for s in swings:
        by_confirm.setdefault(s.confirmed_idx, []).append(s)
    for i in range(len(df)):
        for s in by_confirm.get(i, []):
            if s.kind == "high":
                last_high = s
            else:
                last_low = s
        c = float(closes[i])
        if last_high is not None and c > last_high.price:
            kind = "CHoCH" if trend == "bearish" else "BOS"
            events.append(StructureEvent(kind, "bullish", i, int(times[i]), last_high.price, last_high.time))
            trend, last_high = "bullish", None
        elif last_low is not None and c < last_low.price:
            kind = "CHoCH" if trend == "bullish" else "BOS"
            events.append(StructureEvent(kind, "bearish", i, int(times[i]), last_low.price, last_low.time))
            trend, last_low = "bearish", None
    return events, trend


def swing_sequence(swings: list[Swing]) -> list[str]:
    """Label each swing HH/LH (highs) or HL/LL (lows) versus the previous swing of the same kind."""
    labels, prev = [], {"high": None, "low": None}
    for s in swings:
        p = prev[s.kind]
        if p is not None:
            if s.kind == "high":
                labels.append("HH" if s.price > p else "LH" if s.price < p else "EH")
            else:
                labels.append("HL" if s.price > p else "LL" if s.price < p else "EL")
        prev[s.kind] = s.price
    return labels


def equal_levels(swings: list[Swing], kind: str, tolerance: float) -> list[tuple[Swing, Swing]]:
    """Consecutive same-kind swings within `tolerance` (absolute price, e.g. 0.1*ATR) = equal highs/lows."""
    same = [s for s in swings if s.kind == kind]
    return [(a, b) for a, b in zip(same, same[1:]) if abs(a.price - b.price) <= tolerance]


def liquidity_sweeps(df: pd.DataFrame, swings: list[Swing]) -> list[Sweep]:
    """Wick beyond a confirmed swing level with the CLOSE back inside. Each swing is swept at most once."""
    out: list[Sweep] = []
    h, l, c, t = (df[k].to_numpy() for k in ("high", "low", "close", "time"))
    for s in swings:
        for i in range(s.confirmed_idx + 1, len(df)):
            if s.kind == "high":
                if c[i] > s.price:          # closed through it: a break, not a sweep
                    break
                if h[i] > s.price:
                    out.append(Sweep("bearish", i, int(t[i]), s.price, s.time)); break
            else:
                if c[i] < s.price:
                    break
                if l[i] < s.price:
                    out.append(Sweep("bullish", i, int(t[i]), s.price, s.time)); break
    return sorted(out, key=lambda x: x.idx)


# =====================================================================
# CONFIG & SETTINGS
# =====================================================================
def load_dotenv(path: str = ".env") -> None:
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            if k.startswith("export "):
                k = k[7:].strip()
            if not k:
                continue
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
                v = v[1:-1].strip()
            os.environ.setdefault(k, v)


@dataclass
class Config:
    env: str = "production"            # "production" | "dev"; production requires API_KEY
    mt5_path: str = ""
    mt5_login: Optional[int] = None
    mt5_password: str = ""
    mt5_server: str = ""
    api_key: str = ""
    db_path: str = "apex.db"
    stale_seconds: int = 30
    scan_interval: int = 15
    server_utc_offset_hours: Optional[float] = None   # strongly recommended; else auto-detected
    mt5_share_account: bool = False                   # MT5_SHARE_ACCOUNT=1 authorises showing balance/equity
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    calendar_url: str = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"  # replaceable provider
    host: str = "127.0.0.1"
    port: int = 8000

    @classmethod
    def from_env(cls) -> "Config":
        e = os.environ.get

        def _env_int(name: str, default: int, lo: int, hi: int) -> int:
            raw = e(name)
            if raw in (None, ""):
                return default
            try:
                val = int(raw)
            except ValueError as exc:
                raise ValueError(f"environment variable {name} must be an integer, got {raw!r}") from exc
            if not (lo <= val <= hi):
                raise ValueError(f"environment variable {name} must be in [{lo}, {hi}], got {val}")
            return val

        def _env_opt_float(name: str, lo: float, hi: float) -> Optional[float]:
            raw = e(name)
            if raw in (None, ""):
                return None
            try:
                val = float(raw)
            except ValueError as exc:
                raise ValueError(f"environment variable {name} must be a number, got {raw!r}") from exc
            if not (math.isfinite(val) and lo <= val <= hi):
                raise ValueError(f"environment variable {name} must be finite in [{lo}, {hi}], got {val}")
            return val

        raw_login = e("MT5_LOGIN")
        login = None
        if raw_login:
            try:
                login = int(raw_login)
            except ValueError as exc:
                raise ValueError(f"environment variable MT5_LOGIN must be an integer, got {raw_login!r}") from exc

        return cls(env=e("APEX_ENV", "production"), mt5_path=e("MT5_PATH", ""),
                   mt5_login=login,
                   mt5_password=e("MT5_PASSWORD", ""), mt5_server=e("MT5_SERVER", ""),
                   api_key=e("API_KEY", ""), db_path=e("DB_PATH", "apex.db"),
                   stale_seconds=_env_int("STALE_SECONDS", 30, 5, 600),
                   scan_interval=_env_int("SCAN_INTERVAL", 15, 1, 3600),
                   server_utc_offset_hours=_env_opt_float("SERVER_UTC_OFFSET_HOURS", -14.0, 14.0),
                   mt5_share_account=e("MT5_SHARE_ACCOUNT", "").lower() in ("1", "true", "yes"),
                   telegram_bot_token=e("TELEGRAM_BOT_TOKEN", "").strip(), telegram_chat_id=e("TELEGRAM_CHAT_ID", "").strip(),
                   calendar_url=e("CALENDAR_URL", cls.calendar_url), host=e("HOST", "127.0.0.1"),
                   port=_env_int("PORT", 8000, 1, 65535))


def utc_day_start_server_ts(server_now: int, utc_offset: int) -> int:
    """UTC midnight expressed in broker server clock (server_ts = utc_ts + utc_offset)."""
    utc_now = int(server_now) - int(utc_offset)
    utc_day0 = utc_now - (utc_now % 86400)
    return utc_day0 + int(utc_offset)


def _is_num(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(float(x))


ALL_STRATEGIES = ("liquidity_sweep_reversal", "trend_continuation", "fvg_retest", "order_block_reaction", "breakout_retest",
                  "range_reversal", "momentum_expansion", "volatility_expansion", "vwap_pullback", "reversal_confirmation")

DEFAULT_SETTINGS: dict[str, Any] = {
    "balance": 10000.0, "risk_pct": 0.5, "max_daily_risk_pct": 2.0, "min_rr": 1.5,
    "max_correlated": 2,                 # max open signals sharing the same net currency exposure
    "min_confidence": 65.0,              # transparent weighted score, NOT a win probability
    "conflict_penalty": 8.0,             # extra threshold points per opposing H4/H1 bias
    "min_confirmations": 3,              # independent categories with value >= 0.5
    "sessions": ["london", "new_york"],  # asia | london | new_york (UTC hours below)
    "news_pre_min": 30, "news_post_min": 15, "news_unavailable": "warn",   # warn | block
    "filters": {"major": True, "minor": True, "exotic": False, "gold": True, "silver": True, "index": True},
    "max_symbols": 60, "expiry_bars": 12, "max_hold_bars": 200,
    "notify": {"browser": True, "telegram": True},
    "weights": {"htf": 0.25, "structure": 0.15, "liquidity": 0.15, "zone": 0.15, "candle": 0.15, "momentum": 0.15},
    "strategies_enabled": {n: True for n in ALL_STRATEGIES},
    "strategy_params": {"sweep_lookback_bars": 3, "trend_adx_min": 20, "range_adx_max": 18, "retest_atr": 0.3,
                          "breakout_lookback": 12, "squeeze_bb_pctile": 20, "squeeze_lookback": 100,
                          "expansion_atr_mult": 1.2, "donchian_bars": 20, "vwap_dev_atr": 0.25, "vwap_min_bars": 12,
                          "reversal_lookback": 15},
    "profiles": {
        "default": {"exec_tf": "M15", "max_spread_atr": 0.25, "sl_atr_min": 0.8, "sl_atr_max": 3.0,
                    "sl_buffer_atr": 0.25, "vol_ratio_max": 2.5},
        "gold": {"exec_tf": "M5", "max_spread_atr": 0.15, "sl_atr_min": 1.0, "sl_atr_max": 3.0,
                 "sl_buffer_atr": 0.25, "vol_ratio_max": 2.0,
                 "weights": {"htf": 0.25, "structure": 0.15, "liquidity": 0.20, "zone": 0.15,
                             "candle": 0.15, "momentum": 0.10}},
    },
}
SESSIONS_UTC = {"asia": (0, 8), "london": (7, 16), "new_york": (12, 21)}
_SP = contextvars.ContextVar("strategy_params", default=None)


def sp(key: str) -> float:
    """Configurable strategy parameter (set per analysis from settings; defaults when used standalone)."""
    base = DEFAULT_SETTINGS["strategy_params"]
    return (_SP.get() or base).get(key, base[key])


def merge_settings(base: dict, over: dict) -> dict:
    out = json.loads(json.dumps(base))
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge_settings(out[k], v)
        else:
            out[k] = v
    return out


def profile_for(settings: dict, category: str) -> dict:
    p = dict(settings["profiles"]["default"])
    if category == "gold":
        p.update(settings["profiles"]["gold"])
    p["weights"] = p.get("weights") or settings["weights"]
    return p


def session_of(utc: datetime, sessions: list[str]) -> Optional[str]:
    for s in sessions:
        lo, hi = SESSIONS_UTC[s]
        if lo <= utc.hour < hi:
            return s
    return None


def jsonable(o: Any) -> Any:
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if isinstance(o, (np.floating, float)):
        fv = float(o)
        if math.isnan(fv) or math.isinf(fv):
            return None
        if 0 < abs(fv) < 1e-4:
            return float(f"{fv:.8g}")
        return round(fv, 6)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


_PX = contextvars.ContextVar("px_digits", default=5)


def px(x: float) -> str:
    """Format a price with the instrument's broker digits (set per analysis)."""
    return f"{x:.{_PX.get()}f}"


def fmt_t(ts: int) -> str:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d %H:%M")


# =====================================================================
# ZONES, LEVELS & CANDLESTICK PATTERNS (deterministic, closed candles only)
# =====================================================================
@dataclass(frozen=True)
class Zone:
    kind: str            # "FVG" | "OB" | "SD"
    direction: str       # "bullish" | "bearish"
    low: float
    high: float
    idx: int
    time: int
    status: str          # "fresh" | "touched" | "mitigated"


def _zone_status(df: pd.DataFrame, start: int, low: float, high: float, direction: str) -> str:
    status = "fresh"
    h, l, c = df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy()
    for j in range(start, len(df)):
        if direction == "bullish":
            if c[j] < low:
                return "mitigated"
            if l[j] <= high:
                status = "touched"
        else:
            if c[j] > high:
                return "mitigated"
            if h[j] >= low:
                status = "touched"
    return status


def find_fvgs(df: pd.DataFrame, atr: pd.Series, min_atr: float = 0.1) -> list[Zone]:
    h, l, t, a = df["high"].to_numpy(), df["low"].to_numpy(), df["time"].to_numpy(), atr.to_numpy()
    out = []
    for i in range(2, len(df)):
        if math.isnan(a[i]):
            continue
        if l[i] > h[i - 2] and (l[i] - h[i - 2]) >= min_atr * a[i]:
            lo, hi, d = float(h[i - 2]), float(l[i]), "bullish"
        elif h[i] < l[i - 2] and (l[i - 2] - h[i]) >= min_atr * a[i]:
            lo, hi, d = float(h[i]), float(l[i - 2]), "bearish"
        else:
            continue
        out.append(Zone("FVG", d, lo, hi, i, int(t[i]), _zone_status(df, i + 1, lo, hi, d)))
    return out


def find_order_blocks(df: pd.DataFrame, events: list, lookback: int = 15) -> list[Zone]:
    """OB = last opposite-colour candle before the impulse that produced a BOS/CHoCH."""
    o, c, h, l, t = (df[k].to_numpy() for k in ("open", "close", "high", "low", "time"))
    out = []
    for e in events:
        for j in range(e.idx - 1, max(-1, e.idx - 1 - lookback), -1):
            if (e.direction == "bullish" and c[j] < o[j]) or (e.direction == "bearish" and c[j] > o[j]):
                lo, hi = float(l[j]), float(h[j])
                out.append(Zone("OB", e.direction, lo, hi, j, int(t[j]),
                                _zone_status(df, e.idx + 1, lo, hi, e.direction)))
                break
    return out


def find_sd_zones(df: pd.DataFrame, atr: pd.Series, mult: float = 1.5) -> list[Zone]:
    """Supply/demand = base candle before a strong momentum candle (body >= mult*ATR)."""
    o, c, h, l, t = (df[k].to_numpy() for k in ("open", "close", "high", "low", "time"))
    a = atr.to_numpy()
    out = []
    for i in range(1, len(df)):
        if math.isnan(a[i]) or abs(c[i] - o[i]) < mult * a[i]:
            continue
        if c[i] > o[i]:
            lo, hi, d = float(l[i - 1]), float(max(o[i - 1], c[i - 1])), "bullish"
        else:
            lo, hi, d = float(min(o[i - 1], c[i - 1])), float(h[i - 1]), "bearish"
        if hi > lo:
            out.append(Zone("SD", d, lo, hi, i - 1, int(t[i - 1]), _zone_status(df, i + 1, lo, hi, d)))
    return out


def premium_discount(df: pd.DataFrame, swings: list) -> Optional[dict]:
    highs = [s for s in swings if s.kind == "high"]
    lows = [s for s in swings if s.kind == "low"]
    if not highs or not lows:
        return None
    hi, lo = highs[-1].price, lows[-1].price
    if hi <= lo:
        return None
    eq, c = (hi + lo) / 2, float(df["close"].iloc[-1])
    return {"high": hi, "low": lo, "equilibrium": eq, "position": "premium" if c > eq else "discount"}


def previous_levels(df_h1: pd.DataFrame) -> dict:
    """PDH/PDL/PWH/PWL from closed H1 candles (server-time day/week boundaries)."""
    if df_h1.empty:
        return {}
    df_h1 = df_h1.sort_values("time").reset_index(drop=True)
    dt = pd.to_datetime(df_h1["time"], unit="s")
    out: dict = {}
    day = dt.dt.normalize()
    prior = day[day < day.iloc[-1]]
    if not prior.empty:
        m = day == prior.iloc[-1]
        out["PDH"], out["PDL"] = float(df_h1.loc[m, "high"].max()), float(df_h1.loc[m, "low"].min())
    wk = dt.dt.to_period("W")
    prior_w = wk[wk < wk.iloc[-1]]
    if not prior_w.empty:
        m = wk == prior_w.iloc[-1]
        out["PWH"], out["PWL"] = float(df_h1.loc[m, "high"].max()), float(df_h1.loc[m, "low"].min())
    return out


def candle_patterns(df: pd.DataFrame, i: int, atr_i: float) -> list[tuple[str, str]]:
    """Patterns completed by closed candle i. Returns [(name, direction)] direction: bullish|bearish|neutral."""
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    out: list[tuple[str, str]] = []
    rng = h[i] - l[i]
    if rng <= 0 or i < 2:
        return out
    body, up, lo = abs(c[i] - o[i]), h[i] - max(o[i], c[i]), min(o[i], c[i]) - l[i]
    pb = abs(c[i - 1] - o[i - 1])
    if c[i - 1] < o[i - 1] and c[i] > o[i] and o[i] <= c[i - 1] and c[i] >= o[i - 1] and body > pb:
        out.append(("bullish_engulfing", "bullish"))
    if c[i - 1] > o[i - 1] and c[i] < o[i] and o[i] >= c[i - 1] and c[i] <= o[i - 1] and body > pb:
        out.append(("bearish_engulfing", "bearish"))
    if lo >= 2 * body and lo >= 0.6 * rng and up <= 0.25 * rng:
        out.append(("pin_bar", "bullish"))
    if up >= 2 * body and up >= 0.6 * rng and lo <= 0.25 * rng:
        out.append(("pin_bar", "bearish"))
    if h[i] < h[i - 1] and l[i] > l[i - 1]:
        out.append(("inside_bar", "neutral"))
    if body <= 0.1 * rng:
        if lo >= 0.6 * rng:
            out.append(("doji_rejection", "bullish"))
        elif up >= 0.6 * rng:
            out.append(("doji_rejection", "bearish"))
    r2 = h[i - 1] - l[i - 1]
    small = abs(c[i - 1] - o[i - 1]) <= 0.3 * max(r2, 1e-12) or abs(c[i - 1] - o[i - 1]) <= 0.3 * atr_i
    first_body = abs(c[i - 2] - o[i - 2])
    if (c[i - 2] < o[i - 2] and first_body >= 0.5 * (h[i - 2] - l[i - 2]) and small and c[i] > o[i]
            and c[i] > (o[i - 2] + c[i - 2]) / 2):
        out.append(("morning_star", "bullish"))
    if (c[i - 2] > o[i - 2] and first_body >= 0.5 * (h[i - 2] - l[i - 2]) and small and c[i] < o[i]
            and c[i] < (o[i - 2] + c[i - 2]) / 2):
        out.append(("evening_star", "bearish"))
    if atr_i > 0 and body >= 1.2 * atr_i and body >= 0.7 * rng:
        out.append(("momentum_candle", "bullish" if c[i] > o[i] else "bearish"))
    return out


# =====================================================================
# PER-TIMEFRAME ANALYSIS & BIAS
# =====================================================================
def session_vwap(df: pd.DataFrame, min_bars: int = 12) -> Optional[dict]:
    """VWAP anchored at the start of the last candle's server day, weighted by TICK volume (FX has no central volume).
    volume_valid is False when tick volume is constant (VWAP would just be a plain average)."""
    if df.empty:
        return None
    day0 = int(df["time"].iloc[-1]) // 86400 * 86400
    s = df[df["time"] >= day0]
    vol = s["tick_volume"].astype(float)
    if len(s) < min_bars or vol.sum() <= 0:
        return None
    tp = (s["high"] + s["low"] + s["close"]) / 3
    return {"value": float((tp * vol).sum() / vol.sum()), "anchor_time": int(s["time"].iloc[0]), "bars": int(len(s)),
            "volume_valid": bool(vol.nunique() > 1)}


def bandwidth_rank(close: pd.Series, n: int = 20, k: float = 2.0, lookback: int = 100, prior: int = 5) -> Optional[float]:
    """Lowest percentile rank (0-1) of Bollinger bandwidth over the `prior` candles BEFORE the last candle, relative to
    the previous `lookback` values. Small = volatility was contracted (squeeze)."""
    bb = bollinger(close, n, k)
    bw = ((bb["upper"] - bb["lower"]) / bb["mid"].replace(0.0, np.nan)).replace([np.inf, -np.inf], np.nan).dropna()
    if len(bw) < lookback + prior + 1:
        return None
    ref, recent = bw.iloc[-(lookback + 1):-1], bw.iloc[-(prior + 1):-1]
    return float(min((ref <= v).mean() for v in recent))


def _donchian(df: pd.DataFrame, n: int) -> Optional[dict]:
    """High/low of the `n` candles BEFORE the last candle."""
    if len(df) < n + 1:
        return None
    prior = df.iloc[-(n + 1):-1]
    return {"hi": float(prior["high"].max()), "lo": float(prior["low"].min()), "bars": n}


@dataclass
class TFAnalysis:
    tf: str
    df: pd.DataFrame
    atr: pd.Series
    ind_last: dict
    swings: list
    events: list
    trend: str
    sweeps: list
    fvgs: list
    obs: list
    sds: list
    patterns: list
    bias: str
    bias_score: float
    bias_parts: dict
    pd_range: Optional[dict]
    last: dict
    vwap: Optional[dict] = None
    bw_rank5: Optional[float] = None
    donchian: Optional[dict] = None


def _sign(x: float) -> int:
    return 1 if x > 0 else -1 if x < 0 else 0


def analyze_tf(df: pd.DataFrame, tf: str, window: int = 300) -> TFAnalysis:
    if len(df) < 220:
        raise ValueError(f"{tf}: need >=220 closed candles for EMA200, have {len(df)}")
    close = df["close"]
    atr14, rs, mc, ad, bb = atr(df), rsi(close), macd(close), adx(df), bollinger(close)
    emas = {n: ema(close, n) for n in (20, 50, 100, 200)}
    cut = lambda s: s.iloc[-window:].reset_index(drop=True)
    w, atrw = cut(df), cut(atr14)
    iv = {f"ema{n}": float(cut(s).iloc[-1]) for n, s in emas.items()}
    iv.update(rsi=float(cut(rs).iloc[-1]), macd=float(cut(mc["macd"]).iloc[-1]),
              macd_signal=float(cut(mc["signal"]).iloc[-1]), macd_hist=float(cut(mc["hist"]).iloc[-1]),
              adx=float(cut(ad["adx"]).iloc[-1]), plus_di=float(cut(ad["plus_di"]).iloc[-1]),
              minus_di=float(cut(ad["minus_di"]).iloc[-1]), atr=float(atrw.iloc[-1]),
              bb_upper=float(cut(bb["upper"]).iloc[-1]), bb_mid=float(cut(bb["mid"]).iloc[-1]),
              bb_lower=float(cut(bb["lower"]).iloc[-1]))
    if any(math.isnan(v) for v in iv.values()):
        raise ValueError(f"{tf}: indicator NaN on last closed candle")
    swings = find_swings(w, 2)
    events, trend = structure_events(w, swings)
    last = len(w) - 1
    c = float(w["close"].iloc[-1])
    parts = {"structure": {"bullish": 1, "bearish": -1, "none": 0}[trend] * 0.5,
             "price_vs_ema50": _sign(c - iv["ema50"]) * 0.25, "ema50_vs_ema200": _sign(iv["ema50"] - iv["ema200"]) * 0.25}
    score = sum(parts.values())
    bias = "bullish" if score >= 0.5 else "bearish" if score <= -0.5 else "ranging"
    row = w.iloc[-1]
    return TFAnalysis(tf, w, atrw, iv, swings, events, trend, liquidity_sweeps(w, swings), find_fvgs(w, atrw),
                      find_order_blocks(w, events), find_sd_zones(w, atrw), candle_patterns(w, last, iv["atr"]),
                      bias, score, parts, premium_discount(w, swings),
                      {"time": int(row["time"]), "open": float(row["open"]), "high": float(row["high"]),
                       "low": float(row["low"]), "close": c},
                      vwap=session_vwap(w, int(sp("vwap_min_bars"))),
                      bw_rank5=bandwidth_rank(w["close"], lookback=int(sp("squeeze_lookback"))),
                      donchian=_donchian(w, int(sp("donchian_bars"))))


# =====================================================================
# STRATEGIES (each independent, explicit rules)
# =====================================================================
@dataclass
class Candidate:
    strategy: str
    direction: str            # buy | sell
    protective: float
    notes: list
    reversal: bool = False
    zone: Optional[Zone] = None
    sweep: Any = None


def _bull(d: str) -> str:
    return "bullish" if d == "buy" else "bearish"


def _pats(ex: TFAnalysis, db: str, momentum_ok: bool = True) -> list[str]:
    return [n for n, dr in ex.patterns if dr == db and n != "inside_bar" and (momentum_ok or n != "momentum_candle")]


def _ct(ex: TFAnalysis) -> str:
    return f"{ex.tf} candle {fmt_t(ex.last['time'])}"


def strat_liquidity_sweep(ex, tfs) -> list[Candidate]:
    out, last = [], len(ex.df) - 1
    for sw in ex.sweeps:
        if sw.idx < last - int(sp("sweep_lookback_bars")):
            continue
        d = "buy" if sw.direction == "bullish" else "sell"
        names = _pats(ex, sw.direction, momentum_ok=False)
        if not names:
            continue
        prot = float(ex.df["low"].iloc[sw.idx]) if d == "buy" else float(ex.df["high"].iloc[sw.idx])
        side = "sell-side (below swing low)" if d == "buy" else "buy-side (above swing high)"
        out.append(Candidate("liquidity_sweep_reversal", d, prot,
                             [f"{ex.tf} {side} liquidity swept at {px(sw.level)} (swing {fmt_t(sw.swing_time)}) by candle {fmt_t(sw.time)}, close back inside",
                              f"{_ct(ex)} confirmation pattern: {', '.join(names)}"], True, None, sw))
    return out


def strat_trend_continuation(ex, tfs) -> list[Candidate]:
    out, iv, d_ = [], ex.ind_last, ex.df.iloc[-1]
    for d in ("buy", "sell"):
        db = _bull(d)
        if ex.trend != db or tfs["H1"].bias != db or iv["adx"] < sp("trend_adx_min"):
            continue
        pull = (d_["low"] <= iv["ema20"] and d_["close"] >= iv["ema50"]) if d == "buy" else \
               (d_["high"] >= iv["ema20"] and d_["close"] <= iv["ema50"])
        names = _pats(ex, db)
        if pull and names:
            prot = float(ex.df["low"].iloc[-5:].min()) if d == "buy" else float(ex.df["high"].iloc[-5:].max())
            out.append(Candidate("trend_continuation", d, prot,
                                 [f"{ex.tf} structure {db}, H1 bias {db}, ADX {iv['adx']:.1f} >= {sp('trend_adx_min'):g}",
                                  f"{_ct(ex)} pullback to EMA20 {px(iv['ema20'])} held above EMA50 {px(iv['ema50'])}" if d == "buy"
                                  else f"{_ct(ex)} pullback to EMA20 {px(iv['ema20'])} held below EMA50 {px(iv['ema50'])}",
                                  f"{_ct(ex)} resumption pattern: {', '.join(names)}"]))
    return out


def _zone_retest(ex, zones, label, strategy) -> list[Candidate]:
    out, last, d_ = [], len(ex.df) - 1, ex.df.iloc[-1]
    for z in zones:
        if z.status == "mitigated" or z.idx > last - 2:
            continue
        d = "buy" if z.direction == "bullish" else "sell"
        if ex.trend == _bull("sell" if d == "buy" else "buy"):
            continue
        if not (d_["low"] <= z.high and d_["high"] >= z.low):
            continue
        names = _pats(ex, z.direction, momentum_ok=False)
        inside = d_["close"] >= z.low if d == "buy" else d_["close"] <= z.high
        if names and inside:
            prot = z.low if d == "buy" else z.high
            out.append(Candidate(strategy, d, float(prot),
                                 [f"{ex.tf} {z.direction} {label} {px(z.low)}-{px(z.high)} formed {fmt_t(z.time)} ({z.status})",
                                  f"{_ct(ex)} retested the zone and printed: {', '.join(names)}"], False, z))
    return out


def strat_fvg_retest(ex, tfs): return _zone_retest(ex, ex.fvgs, "Fair Value Gap", "fvg_retest")
def strat_order_block(ex, tfs): return _zone_retest(ex, ex.obs, "order block", "order_block_reaction")


def strat_breakout_retest(ex, tfs) -> list[Candidate]:
    out, last, a, d_ = [], len(ex.df) - 1, ex.ind_last["atr"], ex.df.iloc[-1]
    for e in ex.events:
        if not (last - int(sp("breakout_lookback")) <= e.idx <= last - 2) or e.kind != "BOS":
            continue
        d = "buy" if e.direction == "bullish" else "sell"
        names = _pats(ex, e.direction)
        ok = (d_["low"] <= e.level + sp("retest_atr") * a and d_["close"] > e.level) if d == "buy" else \
             (d_["high"] >= e.level - sp("retest_atr") * a and d_["close"] < e.level)
        if ok and names:
            prot = min(float(ex.df["low"].iloc[-3:].min()), e.level - 0.5 * a) if d == "buy" else \
                   max(float(ex.df["high"].iloc[-3:].max()), e.level + 0.5 * a)
            out.append(Candidate("breakout_retest", d, prot,
                                 [f"{ex.tf} BOS {e.direction} through {px(e.level)} on candle {fmt_t(e.time)} (swing {fmt_t(e.swing_time)})",
                                  f"{_ct(ex)} retested the broken level and held; pattern: {', '.join(names)}"]))
    return out


def strat_range_reversal(ex, tfs) -> list[Candidate]:
    iv, d_, out = ex.ind_last, ex.df.iloc[-1], []
    if iv["adx"] >= sp("range_adx_max"):
        return out
    for d, db in (("buy", "bullish"), ("sell", "bearish")):
        touched = d_["low"] <= iv["bb_lower"] if d == "buy" else d_["high"] >= iv["bb_upper"]
        names = _pats(ex, db, momentum_ok=False)
        if touched and names:
            prot = float(d_["low"]) if d == "buy" else float(d_["high"])
            out.append(Candidate("range_reversal", d, prot,
                                 [f"{ex.tf} ADX {iv['adx']:.1f} < {sp('range_adx_max'):g} (range), price touched Bollinger {'lower' if d == 'buy' else 'upper'} band",
                                  f"{_ct(ex)} rejection pattern: {', '.join(names)}"], True))
    return out


def _h1_ok(tfs, db: str) -> bool:
    return tfs["H1"].bias != ("bearish" if db == "bullish" else "bullish")


def strat_momentum_expansion(ex, tfs) -> list[Candidate]:
    """Momentum candle (body >= mult x ATR and >= 70% of range) closing beyond the prior N-bar extreme; H1 not opposed."""
    out, d_, a = [], ex.df.iloc[-1], ex.ind_last["atr"]
    body, rng = abs(d_["close"] - d_["open"]), d_["high"] - d_["low"]
    if ex.donchian is None or rng <= 0 or body < sp("expansion_atr_mult") * a or body < 0.7 * rng:
        return out
    for d in ("buy", "sell"):
        db = _bull(d)
        broke = d_["close"] > ex.donchian["hi"] if d == "buy" else d_["close"] < ex.donchian["lo"]
        right = (d_["close"] > d_["open"]) == (d == "buy")
        if broke and right and _h1_ok(tfs, db):
            lvl = ex.donchian["hi"] if d == "buy" else ex.donchian["lo"]
            out.append(Candidate("momentum_expansion", d, float(d_["low"] if d == "buy" else d_["high"]),
                                 [f"{_ct(ex)} momentum candle: body {body / a:.2f} ATR (>= {sp('expansion_atr_mult')}), {body / rng:.0%} of range",
                                  f"closed beyond the prior {ex.donchian['bars']}-candle {'high' if d == 'buy' else 'low'} {px(lvl)}; H1 bias {tfs['H1'].bias} (not opposed)"]))
    return out


def strat_volatility_expansion(ex, tfs) -> list[Candidate]:
    """Volatility contraction (Bollinger bandwidth in the lowest X% of its recent history within the 5 candles before)
    followed by an expansion candle closing outside the band."""
    iv, out = ex.ind_last, []
    if ex.bw_rank5 is None or ex.bw_rank5 * 100 > sp("squeeze_bb_pctile") or len(ex.df) < 2:
        return out
    d_, p_ = ex.df.iloc[-1], ex.df.iloc[-2]
    tr = max(d_["high"] - d_["low"], abs(d_["high"] - p_["close"]), abs(d_["low"] - p_["close"]))
    if tr < sp("expansion_atr_mult") * iv["atr"]:
        return out
    for d in ("buy", "sell"):
        db = _bull(d)
        outside = d_["close"] > iv["bb_upper"] if d == "buy" else d_["close"] < iv["bb_lower"]
        if outside and _h1_ok(tfs, db):
            out.append(Candidate("volatility_expansion", d, float(d_["low"] if d == "buy" else d_["high"]),
                                 [f"{ex.tf} volatility contraction: Bollinger bandwidth rank {ex.bw_rank5:.0%} (<= {sp('squeeze_bb_pctile')}%) in the 5 candles before the break",
                                  f"{_ct(ex)} expansion: true range {tr / iv['atr']:.2f} ATR, closed outside the {'upper' if d == 'buy' else 'lower'} band {px(iv['bb_upper'] if d == 'buy' else iv['bb_lower'])}"]))
    return out


def strat_vwap_pullback(ex, tfs) -> list[Candidate]:
    """Pullback to the session VWAP in the direction of the H1 bias, rejected by a confirmation candle.
    Only used when tick volume varies (otherwise VWAP is not meaningful)."""
    v, out = ex.vwap, []
    if not v or not v["volume_valid"]:
        return out
    d_, a = ex.df.iloc[-1], ex.ind_last["atr"]
    for d in ("buy", "sell"):
        db = _bull(d)
        if tfs["H1"].bias != db:
            continue
        near = (d_["low"] <= v["value"] + sp("vwap_dev_atr") * a and d_["close"] > v["value"]) if d == "buy" else \
               (d_["high"] >= v["value"] - sp("vwap_dev_atr") * a and d_["close"] < v["value"])
        names = _pats(ex, db, momentum_ok=False)
        if near and names:
            prot = float(ex.df["low"].iloc[-3:].min()) if d == "buy" else float(ex.df["high"].iloc[-3:].max())
            out.append(Candidate("vwap_pullback", d, prot,
                                 [f"{ex.tf} session VWAP {px(v['value'])} (anchored {fmt_t(v['anchor_time'])}, {v['bars']} candles, tick-volume weighted); H1 bias {db}",
                                  f"{_ct(ex)} tested VWAP and closed {'above' if d == 'buy' else 'below'} it; pattern: {', '.join(names)}"]))
    return out


def strat_reversal_confirmation(ex, tfs) -> list[Candidate]:
    """Standalone reversal: a CHoCH within N candles, then a retest of an unmitigated same-direction zone formed around
    the break, confirmed by a rejection pattern."""
    out, last, d_ = [], len(ex.df) - 1, ex.df.iloc[-1]
    for e in ex.events:
        if e.kind != "CHoCH" or not (last - int(sp("reversal_lookback")) <= e.idx < last):
            continue
        d = "buy" if e.direction == "bullish" else "sell"
        names = _pats(ex, e.direction, momentum_ok=False)
        for z in ex.fvgs + ex.obs + ex.sds:
            if z.direction != e.direction or z.status == "mitigated" or not (e.idx - 6 <= z.idx <= last - 1):
                continue
            inside = d_["close"] >= z.low if d == "buy" else d_["close"] <= z.high
            if names and inside and d_["low"] <= z.high and d_["high"] >= z.low:
                out.append(Candidate("reversal_confirmation", d, float(z.low if d == "buy" else z.high),
                                     [f"{ex.tf} CHoCH {e.direction} through {px(e.level)} on candle {fmt_t(e.time)} (swing {fmt_t(e.swing_time)})",
                                      f"retest of {z.kind} {px(z.low)}-{px(z.high)} formed {fmt_t(z.time)}; {_ct(ex)} pattern: {', '.join(names)}"], True, z))
                break
    return out


STRATEGIES = {"liquidity_sweep_reversal": strat_liquidity_sweep, "trend_continuation": strat_trend_continuation,
              "fvg_retest": strat_fvg_retest, "order_block_reaction": strat_order_block,
              "breakout_retest": strat_breakout_retest, "range_reversal": strat_range_reversal,
              "momentum_expansion": strat_momentum_expansion, "volatility_expansion": strat_volatility_expansion,
              "vwap_pullback": strat_vwap_pullback, "reversal_confirmation": strat_reversal_confirmation}
NOT_IMPLEMENTED: list[str] = []


# =====================================================================
# SCORING (transparent weighted categories; independent categories, not indicator counts)
# =====================================================================
def score_candidate(c: Candidate, ex: TFAnalysis, tfs: dict, weights: dict) -> dict:
    d, db = c.direction, _bull(c.direction)
    opp = "bearish" if db == "bullish" else "bullish"
    iv, price = ex.ind_last, ex.last["close"]
    last = len(ex.df) - 1
    f: dict[str, dict] = {}
    htf_v = (0.5 if tfs["H4"].bias == db else 0.0) + (0.5 if tfs["H1"].bias == db else 0.0)
    f["htf"] = {"value": htf_v, "note": f"H4 {tfs['H4'].bias}, H1 {tfs['H1'].bias}"}
    recent = any(e.direction == db and e.idx >= last - 15 for e in ex.events)
    s_v = 1.0 if (ex.trend == db and tfs["M30"].trend == db) else 0.6 if (ex.trend == db or tfs["M30"].trend == db or recent) else 0.0
    f["structure"] = {"value": s_v, "note": f"{ex.tf} {ex.trend}, M30 {tfs['M30'].trend}, recent {db} BOS/CHoCH on {ex.tf}: {recent}"}
    sw = c.sweep is not None or any(s.direction == db and s.idx >= last - 10 for s in ex.sweeps)
    f["liquidity"] = {"value": 1.0 if sw else 0.0, "note": f"{db} liquidity sweep within last 10 {ex.tf} candles: {sw}"}
    zone_hit = None
    for tf in ("M5", "M15", "M30", "H1", "H4"):
        for z in tfs[tf].fvgs + tfs[tf].obs + tfs[tf].sds:
            if z.direction == db and z.status != "mitigated" and z.low <= price <= z.high:
                zone_hit = f"{tf} {z.kind} {px(z.low)}-{px(z.high)} ({fmt_t(z.time)})"
                break
        if zone_hit:
            break
    pdr = ex.pd_range
    pd_ok = pdr is not None and ((d == "buy" and pdr["position"] == "discount") or (d == "sell" and pdr["position"] == "premium"))
    f["zone"] = {"value": 1.0 if (zone_hit or c.zone) else 0.5 if pd_ok else 0.0,
                 "note": zone_hit or (f"{ex.tf} {pdr['position']} of range {px(pdr['low'])}-{px(pdr['high'])}" if pdr else "no zone")}
    names = [n for n, dr in ex.patterns if dr == db and n != "inside_bar"]
    rev = [n for n in names if n != "momentum_candle"]
    f["candle"] = {"value": 1.0 if rev else 0.6 if names else 0.0, "note": f"{_ct(ex)}: {names or 'none'}"}
    is_buy = d == "buy"
    agree = [
        (iv["rsi"] > 50) if is_buy else (iv["rsi"] < 50),
        (iv["macd_hist"] > 0) if is_buy else (iv["macd_hist"] < 0),
        iv["adx"] >= sp("trend_adx_min") and ((iv["plus_di"] > iv["minus_di"]) if is_buy else (iv["minus_di"] > iv["plus_di"])),
    ]
    f["momentum"] = {"value": sum(agree) / 3, "note": f"RSI {iv['rsi']:.1f}, MACD hist {iv['macd_hist']:.5g}, ADX {iv['adx']:.1f} (+DI {iv['plus_di']:.1f}/-DI {iv['minus_di']:.1f}); single combined category"}
    for k in f:
        f[k]["weight"] = weights[k]
    base = 100 * sum(f[k]["value"] * weights[k] for k in f)
    pen, contra = 0.0, []
    conflicts = [tf for tf in ("H4", "H1") if tfs[tf].bias == opp]
    for tf in conflicts:
        contra.append(f"{tf} bias is {opp} (conflict: required confidence raised)")
    for tf in ("M30", "M15"):
        if tfs[tf].bias == opp:
            pen += 3; contra.append(f"{tf} bias is {opp} (-3)")
    if (d == "buy" and iv["rsi"] > 70) or (d == "sell" and iv["rsi"] < 30):
        pen += 5; contra.append(f"{ex.tf} RSI {iv['rsi']:.1f} extreme against direction (-5)")
    if iv["adx"] < 15 and c.strategy != "range_reversal":
        pen += 5; contra.append(f"{ex.tf} ADX {iv['adx']:.1f} < 15, weak trend (-5)")
    if ex.trend == opp and not c.reversal:
        pen += 5; contra.append(f"{ex.tf} structure is {opp} against a non-reversal setup (-5)")
    confirmations = sum(1 for k in f if f[k]["value"] >= 0.5)
    return {"factors": f, "base": base, "penalty": pen, "confidence": max(0.0, min(100.0, base - pen)),
            "contradictions": contra, "conflicts": conflicts, "confirmations": confirmations,
            "failed": [f"{k}: {f[k]['note']}" for k in f if f[k]["value"] < 0.5]}


# =====================================================================
# TARGETS, RISK, CURRENCIES
# =====================================================================
def liquidity_targets(d: str, entry: float, tfs: dict, prev: dict) -> list[tuple[float, str]]:
    out = []
    for tf in ("M5", "M15", "M30", "H1", "H4"):
        for s in tfs[tf].swings:
            if d == "buy" and s.kind == "high" and s.price > entry:
                out.append((s.price, f"{tf} swing high {px(s.price)} ({fmt_t(s.time)})"))
            if d == "sell" and s.kind == "low" and s.price < entry:
                out.append((s.price, f"{tf} swing low {px(s.price)} ({fmt_t(s.time)})"))
    for k, v in prev.items():
        if (d == "buy" and k in ("PDH", "PWH") and v > entry) or (d == "sell" and k in ("PDL", "PWL") and v < entry):
            out.append((v, f"{k} {px(v)}"))
    dedup: dict[float, str] = {}
    for price, label in sorted(out, key=lambda x: abs(x[0] - entry)):
        key = round(price, _PX.get())
        if key not in dedup:
            dedup[key] = label
    return [(p, lab) for p, lab in dedup.items()]


def symbol_currencies(core: str) -> tuple[str, str]:
    if core in ("XAUUSD", "XAGUSD"):
        return core[:3], "USD"
    if len(core) == 6 and core.isalpha():
        return core[:3], core[3:]
    return core, "USD"


def news_currencies(core: str) -> list[str]:
    core_u = core.upper()
    base, quote = symbol_currencies(core_u)
    if base in ("XAU", "XAG") or classify(core_u) == "index":
        if core_u.startswith(("GER", "DE", "DAX", "EU", "FRA")):
            return ["EUR"]
        if core_u.startswith("UK"):
            return ["GBP"]
        if core_u.startswith("JP"):
            return ["JPY"]
        if core_u.startswith("AUS"):
            return ["AUD"]
        return ["USD"]
    return [base, quote]


def exposure(core: str, direction: str) -> dict[str, int]:
    base, quote = symbol_currencies(core)
    s = 1 if direction == "buy" else -1
    return {base: s, quote: -s}


def position_size(settings: dict, spec: SymbolSpec, entry: float, sl: float) -> dict:
    risk_amt = settings["balance"] * settings["risk_pct"] / 100
    dist = abs(entry - sl)
    loss_per_lot = dist / spec.tick_size * spec.tick_value if spec.tick_size > 0 else 0.0
    if loss_per_lot <= 0:
        return {"lots": 0.0, "risk_amount": 0.0, "note": "invalid contract specification"}
    raw = risk_amt / loss_per_lot
    step = spec.volume_step or 0.01
    lots = math.floor(raw / step + 1e-9) * step
    if lots < spec.volume_min:
        return {"lots": 0.0, "risk_amount": 0.0, "loss_per_lot": loss_per_lot,
                "note": f"minimum lot {spec.volume_min} would risk more than {settings['risk_pct']}% - signal not sizeable"}
    return {"lots": round(lots, 8), "risk_amount": round(lots * loss_per_lot, 2), "loss_per_lot": loss_per_lot,
            "risk_pct_actual": round(lots * loss_per_lot / settings["balance"] * 100, 4), "note": ""}


# =====================================================================
# SIGNAL GENERATION
# =====================================================================
@dataclass
class SignalResult:
    symbol: str
    signal: Optional[dict]
    no_trade: list
    scanner: dict
    levels: dict


def _noresult(symbol, category, reasons, row_extra=None, levels=None) -> SignalResult:
    row = {"symbol": symbol, "category": category, "status": "NO TRADE", "quality": 0.0, "reasons": reasons}
    row.update(row_extra or {})
    return SignalResult(symbol, None, reasons, row, levels or {})


def tf_evidence(a: TFAnalysis) -> dict:
    price = a.last["close"]
    live = [z for z in a.fvgs + a.obs + a.sds if z.status != "mitigated"]
    live.sort(key=lambda z: min(abs(price - z.low), abs(price - z.high)))
    return {"last_closed": a.last, "indicators": a.ind_last, "bias": a.bias, "bias_score": a.bias_score,
            "bias_parts": a.bias_parts, "trend": a.trend, "swing_labels": swing_sequence(a.swings)[-4:],
            "events": [asdict(e) for e in a.events[-3:]], "sweeps": [asdict(s) for s in a.sweeps[-2:]],
            "zones": [asdict(z) for z in live[:6]], "patterns": a.patterns, "dealing_range": a.pd_range,
            "vwap": a.vwap, "bandwidth_rank_prior5": a.bw_rank5, "donchian": a.donchian}


def analyze_symbol(symbol: str, category: str, spec: Optional[SymbolSpec], candles: dict, spread: float, server_now: int,
                   utc_offset: int, settings: dict, news: dict, open_signals: list, day_risk_pct: float = 0.0) -> SignalResult:
    """Public entry point. Per-analysis context (price digits, strategy parameters) is scoped and always reset."""
    t_px, t_sp = _PX.set(spec.digits if spec else 5), _SP.set(settings["strategy_params"])
    try:
        return _analyze_symbol(symbol, category, spec, candles, spread, server_now, utc_offset, settings, news, open_signals, day_risk_pct)
    finally:
        _SP.reset(t_sp)
        _PX.reset(t_px)


def _analyze_symbol(symbol: str, category: str, spec: Optional[SymbolSpec], candles: dict, spread: float,
                   server_now: int, utc_offset: int, settings: dict, news: dict,
                   open_signals: list, day_risk_pct: float = 0.0) -> SignalResult:
    core = core_name(symbol)
    prof = profile_for(settings, category)
    ex_tf = prof["exec_tf"]
    try:
        tfs = {tf: analyze_tf(candles[tf], tf) for tf in TIMEFRAMES}
    except (KeyError, ValueError) as exc:
        return _noresult(symbol, category, [f"insufficient/invalid data: {exc}"], {"status": "DATA ERROR"})
    ex = tfs[ex_tf]
    price, atr_v = ex.last["close"], ex.ind_last["atr"]
    prev = previous_levels(candles["H1"])
    levels = {"previous": prev, "tf": {tf: {"zones": [asdict(z) for z in (a.fvgs + a.obs + a.sds) if z.status != "mitigated"][-6:],
                                            "swings": [asdict(s) for s in a.swings[-6:]]} for tf, a in tfs.items()}}
    iv = ex.ind_last
    row = {"symbol": symbol, "category": category, "price": price, "spread": spread,
           "volatility_pct": round(atr_v / price * 100, 4) if price else None,
           "bias": {tf: a.bias for tf, a in tfs.items()}, "structure": ex.trend,
           "momentum": "bullish" if iv["rsi"] > 55 and iv["macd_hist"] > 0 else "bearish" if iv["rsi"] < 45 and iv["macd_hist"] < 0 else "neutral",
           "exec_tf": ex_tf, "status": "NO TRADE", "quality": 0.0, "reasons": []}
    reasons: list[str] = []
    utc = datetime.fromtimestamp(server_now - utc_offset, tz=timezone.utc)
    sess = session_of(utc, settings["sessions"])
    if sess is None:
        reasons.append(f"outside allowed sessions {settings['sessions']} (UTC hour {utc.hour})")
    if spread > prof["max_spread_atr"] * atr_v:
        reasons.append(f"spread {spread:.5g} > {prof['max_spread_atr']} x ATR({ex_tf}) {atr_v:.5g}")
    atr_hist = ex.atr.iloc[-100:]
    ratio = atr_v / float(atr_hist.median()) if float(atr_hist.median()) > 0 else 1.0
    if ratio > prof["vol_ratio_max"] or ratio < 0.4:
        reasons.append(f"unusual volatility: ATR/median ATR = {ratio:.2f}")
    if news.get("blocked"):
        reasons.append(f"news filter: {news['blocked']}")
    if news.get("status") != "OK" and settings["news_unavailable"] == "block":
        reasons.append("economic calendar unavailable (policy: block)")
    if reasons:
        row["reasons"] = reasons
        return SignalResult(symbol, None, reasons, row, levels)

    enabled = settings["strategies_enabled"]
    cands = [c for name, fn in STRATEGIES.items() if enabled.get(name, True) for c in fn(ex, tfs)]
    if not cands:
        row["reasons"] = ["no strategy produced a confirmed setup on the last closed candle"]
        return SignalResult(symbol, None, row["reasons"], row, levels)

    best, best_reasons, scored_all = None, [], []
    for c in cands:
        sc = score_candidate(c, ex, tfs, prof["weights"])
        thr = settings["min_confidence"] + settings["conflict_penalty"] * len(sc["conflicts"])
        scored_all.append({"strategy": c.strategy, "direction": c.direction, "confidence": sc["confidence"], "threshold": thr})
        why = []
        if sc["confidence"] < thr:
            why.append(f"{c.strategy} {c.direction}: confidence {sc['confidence']:.1f} < required {thr:.1f}")
        if sc["confirmations"] < settings["min_confirmations"]:
            why.append(f"{c.strategy} {c.direction}: only {sc['confirmations']} independent confirmations (< {settings['min_confirmations']})")
        entry = ex.last["close"]
        buf = prof["sl_buffer_atr"] * atr_v
        sl = c.protective - buf if c.direction == "buy" else c.protective + buf
        dist = abs(entry - sl)
        if dist < prof["sl_atr_min"] * atr_v:
            sl = entry - prof["sl_atr_min"] * atr_v if c.direction == "buy" else entry + prof["sl_atr_min"] * atr_v
            dist = abs(entry - sl)
        if (c.direction == "buy" and sl >= entry) or (c.direction == "sell" and sl <= entry):
            why.append(f"{c.strategy}: invalid stop side")
        if dist > prof["sl_atr_max"] * atr_v:
            why.append(f"{c.strategy} {c.direction}: stop {dist / atr_v:.2f} ATR too wide (entry would be chased)")
        ext = abs(entry - iv["ema20"]) / atr_v
        if ext > 2.0:
            why.append(f"{c.strategy} {c.direction}: entry {ext:.2f} ATR from EMA20 (extended / chasing)")
        tg = liquidity_targets(c.direction, entry, tfs, prev)
        sgn = 1 if c.direction == "buy" else -1
        if tg and abs(tg[0][0] - entry) / dist < settings["min_rr"]:
            why.append(f"{c.strategy} {c.direction}: nearest liquidity target {tg[0][1]} gives RR {abs(tg[0][0] - entry) / dist:.2f} < {settings['min_rr']}")
        if why:
            best_reasons += why
            continue
        pool = [t for t in tg if abs(t[0] - entry) / dist >= settings["min_rr"]]
        def pick(minr, fallback_r):
            for p, lab in pool:
                if abs(p - entry) / dist >= minr:
                    return p, lab
            return entry + sgn * fallback_r * dist, f"R-multiple {fallback_r:.2f}R (no further liquidity target found)"
        tp1 = pick(settings["min_rr"], max(2.0, settings["min_rr"]))
        r1 = abs(tp1[0] - entry) / dist
        tp2 = pick(r1 + 0.5, r1 + 1.0)
        r2 = abs(tp2[0] - entry) / dist
        tp3 = pick(r2 + 0.5, r2 + 1.0)
        if not (best is None or sc["confidence"] > best["sc"]["confidence"]):
            continue
        best = {"c": c, "sc": sc, "entry": entry, "sl": sl, "dist": dist, "tps": [tp1, tp2, tp3], "thr": thr, "ext": ext}
    if best is None:
        row["reasons"] = best_reasons[:8]
        row["quality"] = max((s["confidence"] for s in scored_all), default=0.0)
        row["status"] = "SETUP BELOW THRESHOLD"
        return SignalResult(symbol, None, row["reasons"], row, levels)

    c, sc, entry, sl, dist = best["c"], best["sc"], best["entry"], best["sl"], best["dist"]
    tps = best["tps"]
    rr = abs(tps[0][0] - entry) / dist
    sig_risk = position_size(settings, spec, entry, sl) if spec else {"lots": 0.0, "risk_amount": 0.0, "note": "no contract spec"}
    risk_block = []
    if sig_risk["lots"] <= 0:
        risk_block.append(sig_risk["note"] or "position not sizeable")
    if day_risk_pct + sig_risk.get("risk_pct_actual", 0) > settings["max_daily_risk_pct"]:
        risk_block.append(f"daily risk cap {settings['max_daily_risk_pct']}% would be exceeded (used {day_risk_pct:.2f}%)")
    exp: dict[str, int] = {}
    for s in open_signals:
        for k, v in exposure(core_name(s["symbol"]), s["direction"]).items():
            exp[k] = exp.get(k, 0) + v
    for k, v in exposure(core, c.direction).items():
        if abs(exp.get(k, 0) + v) > settings["max_correlated"]:
            risk_block.append(f"correlated exposure on {k} would reach {exp.get(k, 0) + v} (max {settings['max_correlated']})")
    if any(s["symbol"] == symbol and s["direction"] == c.direction for s in open_signals):
        risk_block.append("duplicate: an open signal for this symbol and direction already exists")
    if risk_block:
        row["reasons"], row["status"], row["quality"] = risk_block, "BLOCKED BY RISK RULES", sc["confidence"]
        return SignalResult(symbol, None, risk_block, row, levels)

    contra = list(sc["contradictions"])
    if news.get("status") != "OK":
        contra.append("economic calendar unavailable: news risk not assessed")
    expiry = ex.last["time"] + TF_SECONDS[ex_tf] * (1 + settings["expiry_bars"])
    inval = [f"{ex_tf} close beyond {px(sl)} (structural/ATR stop) invalidates the idea",
             f"price reaches TP1 {px(tps[0][0])} before entry is filled",
             f"no fill within {settings['expiry_bars']} {ex_tf} candles (expires {fmt_t(expiry)})"]
    evidence = {"symbol": symbol, "category": category, "exec_tf": ex_tf, "session": sess, "server_time_note": "all timestamps are broker server time",
                "generated_utc": utc.isoformat(), "timeframes": {tf: tf_evidence(a) for tf, a in tfs.items()},
                "strategy": {"name": c.strategy, "notes": c.notes, "zone": asdict(c.zone) if c.zone else None, "protective_level": c.protective},
                "factors": sc["factors"], "base_score": sc["base"], "penalty": sc["penalty"], "confidence": sc["confidence"],
                "threshold": best["thr"], "contradictions": contra, "failed_confirmations": sc["failed"],
                "other_candidates": scored_all,
                "calculations": {"entry": entry, "sl": sl, "risk_distance": dist, "atr": atr_v, "ema20_extension_atr": best["ext"],
                                 "tps": [{"price": p, "basis": b, "rr": abs(p - entry) / dist} for p, b in tps],
                                 "spread": spread, "spread_atr": spread / atr_v, "vol_ratio": ratio, "previous_levels": prev},
                "news": news, "risk": sig_risk}
    sid = uuid.uuid4().hex[:12]
    signal = {"id": sid, "symbol": symbol, "category": category, "direction": c.direction, "timeframe": ex_tf,
              "strategy": c.strategy, "entry": entry, "sl": sl, "tp1": tps[0][0], "tp2": tps[1][0], "tp3": tps[2][0],
              "rr": rr, "confidence": sc["confidence"], "status": "WAITING", "created_ts": server_now,
              "trigger_ts": ex.last["time"], "expires_ts": expiry, "invalidation": inval, "risk": sig_risk,
              "supporting": c.notes + [f"{k}: {v['note']}" for k, v in sc["factors"].items() if v["value"] >= 0.5],
              "contradicting": contra + sc["failed"],
              "dedup_key": f"{symbol}|{c.direction}|{c.strategy}|{ex_tf}|{ex.last['time']}"}
    signal["evidence"] = jsonable(evidence)
    problems = verify_signal(signal)
    if problems:
        return _noresult(symbol, category, ["evidence verification failed: " + "; ".join(problems)], {"status": "NO TRADE"}, levels)
    expl = explain(signal)
    signal["quick"], signal["professional"] = expl["quick"], expl["professional"]
    row.update(status="SIGNAL", quality=sc["confidence"], signal_id=sid, direction=c.direction, strategy=c.strategy)
    return SignalResult(symbol, signal, [], row, levels)


# =====================================================================
# EVIDENCE VERIFICATION & EXPLANATION ENGINE (deterministic; no model-written evidence)
# =====================================================================
def verify_signal(sig: dict) -> list[str]:
    p, ev = [], sig.get("evidence") or {}
    e, sl, t = sig["entry"], sig["sl"], [sig["tp1"], sig["tp2"], sig["tp3"]]
    vals = [e, sl] + t
    if any(not _is_num(v) for v in vals):
        return ["non-finite price level"]
    buy = sig["direction"] == "buy"
    if buy and not (sl < e < t[0] < t[1] < t[2]):
        p.append("BUY levels not ordered SL < entry < TP1 < TP2 < TP3")
    if not buy and not (sl > e > t[0] > t[1] > t[2]):
        p.append("SELL levels not ordered SL > entry > TP1 > TP2 > TP3")
    dist = abs(e - sl)
    if dist <= 0 or abs(abs(t[0] - e) / dist - sig["rr"]) > 1e-6:
        p.append("risk-to-reward does not match calculated levels")
    calc = ev.get("calculations", {})
    if abs(calc.get("entry", math.nan) - e) > 1e-5 or abs(calc.get("sl", math.nan) - sl) > 1e-5:
        p.append("signal levels differ from evidence calculations")
    tfs = ev.get("timeframes", {})
    if set(tfs) != set(TIMEFRAMES):
        p.append("evidence missing timeframes")
    for tf, d in tfs.items():
        lc = d["last_closed"]
        if lc["time"] + TF_SECONDS[tf] > sig["created_ts"]:
            p.append(f"{tf}: evidence candle {fmt_t(lc['time'])} was not closed at signal time")
    if tfs.get(sig["timeframe"], {}).get("last_closed", {}).get("time") != sig["trigger_ts"]:
        p.append("trigger candle does not match execution timeframe evidence")
    if not ev.get("strategy", {}).get("notes"):
        p.append("no strategy confirmation notes")
    return p


def _tf_line(tf: str, d: dict) -> str:
    lc, iv = d["last_closed"], d["indicators"]
    return (f"{tf} [{fmt_t(lc['time'])}]: bias {d['bias']} (score {d['bias_score']:+.2f}), structure {d['trend']}, "
            f"close {px(lc['close'])} vs EMA50 {px(iv['ema50'])}/EMA200 {px(iv['ema200'])}")


def explain(sig: dict) -> dict:
    ev, f = sig["evidence"], sig["evidence"]["factors"]
    tfs, calc, d = ev["timeframes"], ev["calculations"], sig["direction"].upper()
    ex = tfs[sig["timeframe"]]
    head = (f"{sig['symbol']} {d} | {sig['timeframe']} | {sig['strategy']} | confidence {sig['confidence']:.0f}/100 "
            f"(weighted evidence score - NOT a probability of winning)")
    quick = [f"WHY THIS SIGNAL? (QUICK ANALYSIS)", head,
             f"- Higher timeframes: H4 {tfs['H4']['bias']} [{fmt_t(tfs['H4']['last_closed']['time'])}], H1 {tfs['H1']['bias']} [{fmt_t(tfs['H1']['last_closed']['time'])}]."]
    quick += [f"- {n}" for n in ev["strategy"]["notes"]]
    quick += [f"- Entry {px(sig['entry'])} | SL {px(sig['sl'])} | TP1 {px(sig['tp1'])} (RR 1:{sig['rr']:.2f}).",
              f"- Main conflict: {ev['contradictions'][0]}" if ev["contradictions"] else "- No conflicting evidence flagged.",
              f"- Invalid if: {sig['invalidation'][0]}."]
    pro = ["WHY THIS SIGNAL? (PROFESSIONAL ANALYSIS)", head, "(all timestamps are broker server time of the candle OPEN)", "",
           "1. HIGHER-TIMEFRAME DIRECTION"] + [f"   {_tf_line(tf, tfs[tf])}" for tf in ("H4", "H1")]
    pro += ["", "2. MARKET STRUCTURE (BOS / CHoCH)"]
    for tf in ("H1", "M30", sig["timeframe"]):
        evs = tfs[tf]["events"]
        pro.append(f"   {tf}: swings {tfs[tf]['swing_labels'] or 'n/a'}; " + (", ".join(
            f"{e['kind']} {e['direction']} through {px(e['level'])} on candle {fmt_t(e['time'])}" for e in evs) if evs else "no recent BOS/CHoCH"))
    pro += ["", "3. LIQUIDITY"]
    for tf in ("M30", "M15", sig["timeframe"]):
        sw = tfs[tf]["sweeps"]
        pro.append(f"   {tf}: " + ("; ".join(f"{s['direction']} sweep of {px(s['level'])} on candle {fmt_t(s['time'])}" for s in sw) if sw else "no recent sweep"))
    pro += [f"   {f['liquidity']['note']}", "", "4. SUPPLY / DEMAND, ORDER BLOCKS, FVG"]
    for tf in ("H4", "H1", "M30", "M15", "M5"):
        zs = tfs[tf]["zones"][:2]
        pro.append(f"   {tf}: " + ("; ".join(f"{z['kind']} {z['direction']} {px(z['low'])}-{px(z['high'])} ({z['status']}, {fmt_t(z['time'])})" for z in zs) if zs else "no unmitigated zones"))
    pro += [f"   Zone factor: {f['zone']['note']}", "", "5. CANDLESTICK CONFIRMATION",
            f"   {f['candle']['note']} (closed candle, so the pattern is confirmed)", "", "6. INDICATORS (execution timeframe, last closed candle)"]
    iv = ex["indicators"]
    pro += [f"   EMA20/50/100/200: {px(iv['ema20'])}/{px(iv['ema50'])}/{px(iv['ema100'])}/{px(iv['ema200'])}",
            f"   RSI14 {iv['rsi']:.1f} ({'above' if iv['rsi'] > 50 else 'below'} the 50 midline); MACD hist {iv['macd_hist']:.5g} ({'positive' if iv['macd_hist'] > 0 else 'negative'} momentum)",
            f"   ADX14 {iv['adx']:.1f} (+DI {iv['plus_di']:.1f} / -DI {iv['minus_di']:.1f}): trend strength {'adequate' if iv['adx'] >= 20 else 'weak'}; ATR14 {iv['atr']:.5g} sets stop scale",
            *([f"   Session VWAP {px(ex['vwap']['value'])} (anchored {fmt_t(ex['vwap']['anchor_time'])}, {ex['vwap']['bars']} candles, tick-volume weighted; FX has no central volume)"] if ex.get("vwap") and ex["vwap"]["volume_valid"] else []),
            "", "7. ENTRY JUSTIFICATION"] + [f"   {n}" for n in ev["strategy"]["notes"]]
    atr_denom = calc["atr"] if calc.get("atr") else 0.0
    sl_atr_txt = f"{calc['risk_distance'] / atr_denom:.2f} ATR" if atr_denom > 0 else "n/a (ATR=0)"
    pro += [f"   Entry {px(sig['entry'])} = close of {sig['timeframe']} candle {fmt_t(sig['trigger_ts'])}; not chased: {calc['ema20_extension_atr']:.2f} ATR from EMA20 (limit 2.0), spread {calc['spread_atr']:.2f} ATR, volatility ratio {calc['vol_ratio']:.2f}.",
            "", "8. STOP LOSS AND TAKE PROFIT",
            f"   SL {px(sig['sl'])}: protective level {px(ev['strategy']['protective_level'])} plus ATR buffer; risk distance {calc['risk_distance']:.5g} = {sl_atr_txt}."]
    for i, tp in enumerate(calc["tps"], 1):
        pro.append(f"   TP{i} {px(tp['price'])}: {tp['basis']} - RR 1:{tp['rr']:.2f}")
    pro += ["", "9. MULTI-TIMEFRAME AGREEMENT"]
    pro += [f"   {_tf_line(tf, tfs[tf])}" for tf in TIMEFRAMES]
    want = "bullish" if sig["direction"] == "buy" else "bearish"
    agree = [tf for tf in TIMEFRAMES if tfs[tf]["bias"] == want]
    conflict = [tf for tf in TIMEFRAMES if tfs[tf]["bias"] not in (want, "ranging")]
    pro.append(f"   Agree: {agree or 'none'} | Conflict: {conflict or 'none'} | Ranging: {[t for t in TIMEFRAMES if tfs[t]['bias'] == 'ranging'] or 'none'}")
    pro += ["   " + c for c in ev["contradictions"]] or []
    pro += ["", "10. INVALIDATION"] + [f"   - {x}" for x in sig["invalidation"]]
    pro += ["", f"CONFIRMATION SCORE: {sig['confidence']:.1f}/100 (base {ev['base_score']:.1f} - penalties {ev['penalty']:.1f}; required {ev['threshold']:.1f})"]
    for k, v in f.items():
        pro.append(f"   [{'+' if v['value'] >= 0.5 else '-'}] {k} value {v['value']:.2f} x weight {v['weight']:.2f}: {v['note']}")
    if ev["failed_confirmations"]:
        pro.append("   Failed/weak confirmations: " + " | ".join(ev["failed_confirmations"]))
    pro.append(f"   Calendar: {ev['news'].get('status', 'UNKNOWN')}")
    return {"quick": "\n".join(quick), "professional": "\n".join(pro)}


# =====================================================================
# SERVER-TIME OFFSET DETECTION
# =====================================================================
def detect_server_offset(tick_times: list[int], utc_now: float, tol: int = 20, step: int = 1800) -> Optional[int]:
    """Offset (server - UTC) from FRESH ticks only: a fresh tick lies within `tol` seconds of a multiple of
    `step`. Stale ticks (market closed) almost never do. Needs >=2 symbols to agree when >=2 are given."""
    cands = []
    for t in tick_times:
        diff = t - utc_now
        off = round(diff / step) * step
        if abs(diff - off) <= tol and abs(off) <= 14 * 3600:
            cands.append(int(off))
    if not cands:
        return None
    best = max(set(cands), key=cands.count)
    need = 2 if len(tick_times) >= 2 else 1
    return best if cands.count(best) >= need else None


# =====================================================================
# SIGNAL LIFECYCLE (single source of truth for live tracking AND backtesting)
# =====================================================================
TERMINAL = {"TP3 HIT", "STOP LOSS HIT", "INVALIDATED", "EXPIRED"}
OPEN_STATES = ("WAITING", "ENTRY TRIGGERED", "TP1 HIT", "TP2 HIT")   # "ACTIVE" = any of these


def realized_r(sig: dict, hits: int, mtm_r: Optional[float] = None) -> float:
    """Equal-thirds scale-out at TP1/TP2/TP3; the remainder exits at -1R (stop, no break-even move) or at mark-to-market."""
    dist = abs(sig["entry"] - sig["sl"])
    if dist <= 0:
        return 0.0
    rs = [abs(sig[k] - sig["entry"]) / dist for k in ("tp1", "tp2", "tp3")]
    rest = -1.0 if mtm_r is None else mtm_r
    return (sum(rs[:hits]) + (3 - hits) * rest) / 3


def advance(sig: dict, candles: pd.DataFrame, settings: dict) -> tuple[dict, list]:
    """Apply closed execution-TF candles (time ascending) to a signal. Same-candle SL+TP ambiguity resolves
    to the stop (conservative). Returns (field updates, [(ts, status, price, note)])."""
    buy = sig["direction"] == "buy"
    sec = TF_SECONDS[sig["timeframe"]]
    e, sl = sig["entry"], sig["sl"]
    tps = [sig["tp1"], sig["tp2"], sig["tp3"]]
    dist = abs(e - sl)
    st, hits, entry_ts = sig["status"], int(sig.get("tp_hits") or 0), sig.get("entry_ts")
    upd: dict = {}
    events: list = []
    for r in candles.itertuples(index=False):
        t, o, h, l, c = int(r.time), r.open, r.high, r.low, r.close
        close_ts = t + sec
        if st in TERMINAL:
            break
        if st == "WAITING":
            if l <= e <= h:
                st, entry_ts = "ENTRY TRIGGERED", t
                events.append((close_ts, st, e, f"price touched entry on candle {fmt_t(t)}"))
            else:
                missed = (buy and l > e and h >= tps[0]) or (not buy and h < e and l <= tps[0])
                broke = (buy and h < e and l <= sl) or (not buy and l > e and h >= sl)
                if missed or broke:
                    st = "INVALIDATED"
                    events.append((close_ts, st, c, "target reached before entry" if missed else "stop level breached before entry"))
                    upd.update(closed_ts=close_ts)
                    break
                if close_ts >= sig["expires_ts"]:
                    st = "EXPIRED"
                    events.append((close_ts, st, c, "entry not filled within expiry window"))
                    upd.update(closed_ts=close_ts)
                    break
                continue
        sl_hit = (l <= sl) if buy else (h >= sl)
        if sl_hit:
            st = "STOP LOSS HIT"
            upd.update(closed_ts=close_ts, outcome_r=realized_r(sig, hits))
            events.append((close_ts, st, sl, f"stop hit on candle {fmt_t(t)} after {hits} TP(s)"))
            break
        while hits < 3 and ((h >= tps[hits]) if buy else (l <= tps[hits])):
            hits += 1
            st = f"TP{hits} HIT"
            events.append((close_ts, st, tps[hits - 1], f"TP{hits} reached on candle {fmt_t(t)}"))
        if hits == 3:
            upd.update(closed_ts=close_ts, outcome_r=realized_r(sig, 3))
            break
        if entry_ts is not None and (t - entry_ts) // sec >= settings["max_hold_bars"]:
            mtm = ((c - e) if buy else (e - c)) / dist
            st = "EXPIRED"
            upd.update(closed_ts=close_ts, outcome_r=realized_r(sig, hits, mtm))
            events.append((close_ts, st, c, f"max hold of {settings['max_hold_bars']} candles reached; marked to market"))
            break
    if len(candles):
        upd["last_check_ts"] = int(candles["time"].iloc[-1])
    upd.update(status=st, tp_hits=hits, entry_ts=entry_ts)
    return upd, events


# =====================================================================
# DATABASE (plain SQL, SQLite now / PostgreSQL-compatible schema)
# =====================================================================
SCHEMA = """
CREATE TABLE IF NOT EXISTS signals (
  id TEXT PRIMARY KEY, symbol TEXT NOT NULL, category TEXT, direction TEXT NOT NULL, timeframe TEXT NOT NULL,
  strategy TEXT NOT NULL, entry REAL NOT NULL, sl REAL NOT NULL, tp1 REAL NOT NULL, tp2 REAL NOT NULL, tp3 REAL NOT NULL,
  rr REAL, confidence REAL, status TEXT NOT NULL, created_ts INTEGER, trigger_ts INTEGER, expires_ts INTEGER,
  last_check_ts INTEGER, entry_ts INTEGER, tp_hits INTEGER DEFAULT 0, outcome_r REAL, closed_ts INTEGER,
  invalidation TEXT, risk TEXT, supporting TEXT, contradicting TEXT, quick TEXT, professional TEXT,
  session TEXT, dedup_key TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS evidence (signal_id TEXT PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS status_events (id INTEGER PRIMARY KEY AUTOINCREMENT, signal_id TEXT NOT NULL,
  ts INTEGER, status TEXT, price REAL, note TEXT);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_signals_status ON signals(status);
CREATE INDEX IF NOT EXISTS ix_signals_symbol ON signals(symbol);
CREATE INDEX IF NOT EXISTS ix_signals_closed_ts ON signals(closed_ts);
CREATE INDEX IF NOT EXISTS ix_signals_created_ts ON signals(created_ts);
CREATE INDEX IF NOT EXISTS ix_events_signal_id ON status_events(signal_id);
"""
_JSON_COLS = ("invalidation", "risk", "supporting", "contradicting")


class Database:
    def __init__(self, path: str = ":memory:"):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.conn.execute("PRAGMA busy_timeout=5000")
            if path != ":memory:":
                self.conn.execute("PRAGMA journal_mode=WAL")
                self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.executescript(SCHEMA)
            self.conn.commit()

    def _signal(self, row) -> Optional[dict]:
        if row is None:
            return None
        d = dict(row)
        for k in _JSON_COLS:
            d[k] = json.loads(d[k]) if d.get(k) else None
        return d

    def save_signal(self, sig: dict) -> bool:
        """Returns False when a signal with the same dedup_key already exists (duplicate prevention)."""
        cols = ["id", "symbol", "category", "direction", "timeframe", "strategy", "entry", "sl", "tp1", "tp2", "tp3", "rr",
                "confidence", "status", "created_ts", "trigger_ts", "expires_ts", "last_check_ts", "quick", "professional",
                "dedup_key", "session"]
        vals = [sig.get(c) for c in cols]
        vals[cols.index("last_check_ts")] = sig.get("last_check_ts", sig["trigger_ts"])
        vals[cols.index("session")] = (sig.get("evidence") or {}).get("session")
        extra = {k: json.dumps(jsonable(sig.get(k))) for k in _JSON_COLS}
        with self.lock:
            try:
                self.conn.execute(f"INSERT INTO signals ({','.join(cols + list(extra))}) VALUES ({','.join('?' * (len(cols) + len(extra)))})",
                                  vals + list(extra.values()))
            except sqlite3.IntegrityError:
                return False
            try:
                self.conn.execute("INSERT INTO evidence(signal_id, body) VALUES (?,?)", (sig["id"], json.dumps(sig["evidence"])))
                self.conn.execute("INSERT INTO status_events(signal_id, ts, status, price, note) VALUES (?,?,?,?,?)",
                                  (sig["id"], sig["created_ts"], "WAITING", sig["entry"], "signal generated"))
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
        return True

    def get_signal(self, sid: str) -> Optional[dict]:
        with self.lock:
            return self._signal(self.conn.execute("SELECT * FROM signals WHERE id=?", (sid,)).fetchone())

    def get_evidence(self, sid: str) -> Optional[dict]:
        with self.lock:
            r = self.conn.execute("SELECT body FROM evidence WHERE signal_id=?", (sid,)).fetchone()
        return json.loads(r["body"]) if r else None

    def events(self, sid: str) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute("SELECT ts,status,price,note FROM status_events WHERE signal_id=? ORDER BY id", (sid,))]

    def list_signals(self, open_only: bool = False, limit: int = 200, symbol: Optional[str] = None) -> list[dict]:
        q, args = "SELECT * FROM signals", []
        cond = []
        if open_only:
            cond.append(f"status IN ({','.join('?' * len(OPEN_STATES))})"); args += list(OPEN_STATES)
        if symbol:
            cond.append("symbol=?"); args.append(symbol)
        if cond:
            q += " WHERE " + " AND ".join(cond)
        q += " ORDER BY created_ts DESC LIMIT ?"
        with self.lock:
            return [self._signal(r) for r in self.conn.execute(q, args + [limit])]

    def open_signals(self) -> list[dict]:
        return self.list_signals(open_only=True, limit=1000)

    def apply_update(self, sid: str, upd: dict, events: list) -> None:
        if not upd and not events:
            return
        with self.lock:
            if upd:
                cols = list(upd)
                self.conn.execute(f"UPDATE signals SET {','.join(c + '=?' for c in cols)} WHERE id=?", [upd[c] for c in cols] + [sid])
            for ts, status, price, note in events:
                self.conn.execute("INSERT INTO status_events(signal_id, ts, status, price, note) VALUES (?,?,?,?,?)", (sid, ts, status, price, note))
            self.conn.commit()

    def day_risk_pct(self, day_start_ts: int) -> float:
        with self.lock:
            rows = self.conn.execute("SELECT risk FROM signals WHERE created_ts>=? AND status NOT IN ('INVALIDATED','EXPIRED')", (day_start_ts,)).fetchall()
        return sum((json.loads(r["risk"]) or {}).get("risk_pct_actual", 0) for r in rows if r["risk"])

    def get_settings(self) -> dict:
        with self.lock:
            rows = self.conn.execute("SELECT key,value FROM settings").fetchall()
        return merge_settings(DEFAULT_SETTINGS, {r["key"]: json.loads(r["value"]) for r in rows})

    def set_settings(self, patch: dict) -> dict:
        with self.lock:
            current = self.get_settings()
            merged = merge_settings(current, patch)
            for k in patch:
                if k in merged:
                    self.conn.execute(
                        "INSERT INTO settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (k, json.dumps(merged[k])),
                    )
            self.conn.commit()
        return self.get_settings()

    def count_signals_since(self, since_ts: int) -> int:
        with self.lock:
            r = self.conn.execute("SELECT COUNT(*) AS c FROM signals WHERE created_ts>=?", (since_ts,)).fetchone()
            return int(r["c"]) if r else 0

    def closed_trade_rows(self) -> list[dict]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT outcome_r AS r, closed_ts AS ts, rr, symbol, strategy, timeframe, session "
                "FROM signals WHERE outcome_r IS NOT NULL ORDER BY closed_ts ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def signal_counts(self) -> tuple[int, int]:
        with self.lock:
            total = self.conn.execute("SELECT COUNT(*) AS c FROM signals").fetchone()["c"]
            q = f"SELECT COUNT(*) AS c FROM signals WHERE status IN ({','.join('?' * len(OPEN_STATES))})"
            active = self.conn.execute(q, list(OPEN_STATES)).fetchone()["c"]
            return int(total), int(active)

    def meta_get(self, key: str) -> Optional[Any]:
        with self.lock:
            r = self.conn.execute("SELECT value FROM settings WHERE key=?", ("_meta_" + key,)).fetchone()
        return json.loads(r["value"]) if r else None

    def meta_set(self, key: str, value: Any) -> None:
        with self.lock:
            self.conn.execute("INSERT INTO settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", ("_meta_" + key, json.dumps(value)))
            self.conn.commit()


# =====================================================================
# PERFORMANCE METRICS, WALK-FORWARD, MONTE CARLO (no invented numbers: computed from trades only)
# =====================================================================
def metrics(trades: list[dict]) -> dict:
    rs = [t["r"] for t in trades]
    if not rs:
        return {"trades": 0}
    wins, losses = [r for r in rs if r > 0], [r for r in rs if r <= 0]
    eq = np.cumsum(rs)
    dd = float(np.max(np.maximum.accumulate(np.r_[0.0, eq]) - np.r_[0.0, eq]))
    streak = best = 0
    for r in rs:
        streak = streak + 1 if r <= 0 else 0
        best = max(best, streak)
    gl = abs(sum(losses))
    return {"trades": len(rs), "win_rate": len(wins) / len(rs), "profit_factor": (sum(wins) / gl) if gl > 0 else None,
            "expectancy_r": float(np.mean(rs)), "total_r": float(sum(rs)), "max_drawdown_r": dd,
            "avg_rr_planned": float(np.mean([t.get("rr", 0) for t in trades])), "max_consecutive_losses": best}


def breakdown(trades: list[dict], key: str) -> dict:
    groups: dict[str, list] = {}
    for t in trades:
        groups.setdefault(str(t.get(key)), []).append(t)
    return {k: metrics(v) for k, v in groups.items()}


def walk_forward(trades: list[dict], folds: int = 4, oos_frac: float = 0.3) -> dict:
    """Chronological stability test. Rules/parameters are FIXED (nothing is optimised), so this shows consistency
    across time and an untouched out-of-sample tail; it is not parameter-optimising walk-forward."""
    ts = sorted(trades, key=lambda t: t["ts"])
    if len(ts) < folds * 2:
        return {"note": "too few trades for walk-forward", "trades": len(ts)}
    size = len(ts) // folds
    cut = int(len(ts) * (1 - oos_frac))
    return {"folds": [metrics(ts[i * size:(i + 1) * size if i < folds - 1 else len(ts)]) for i in range(folds)],
            "in_sample": metrics(ts[:cut]), "out_of_sample": metrics(ts[cut:])}


def monte_carlo(rs: list[float], n: int = 1000, seed: int = 1) -> dict:
    if len(rs) < 5:
        return {"note": "too few trades for Monte Carlo", "trades": len(rs)}
    rng = np.random.default_rng(seed)
    arr, finals, dds = np.asarray(rs), [], []
    for _ in range(n):
        s = rng.choice(arr, size=len(arr), replace=True)
        eq = np.r_[0.0, np.cumsum(s)]
        finals.append(eq[-1]); dds.append(float(np.max(np.maximum.accumulate(eq) - eq)))
    return {"runs": n, "final_r_p05": float(np.percentile(finals, 5)), "final_r_p50": float(np.percentile(finals, 50)),
            "final_r_p95": float(np.percentile(finals, 95)), "max_dd_r_p95": float(np.percentile(dds, 95)),
            "prob_negative": float(np.mean(np.asarray(finals) < 0))}


# =====================================================================
# BACKTESTING (replays closed candles through the SAME analyze_symbol and advance() used live)
# =====================================================================
def slice_closed(candles: dict, t_end: int, keep: int = 500) -> dict:
    """Candles of every TF that were CLOSED by t_end (no look-ahead)."""
    return {tf: df[df["time"] + TF_SECONDS[tf] <= t_end].tail(keep).reset_index(drop=True) for tf, df in candles.items()}


def run_backtest(symbol: str, spec: Optional[SymbolSpec], candles: dict, settings: dict, costs: Optional[dict] = None,
                 step: int = 1, max_signals: int = 10_000) -> dict:
    if spec is None:
        raise ValueError(f"{symbol}: missing symbol specification")
    if not isinstance(step, int) or isinstance(step, bool) or step < 1:
        raise ValueError("step must be a positive integer >= 1")
    costs = {"commission_per_lot": 0.0, "slippage_points": 0.0, "utc_offset": 0, **(costs or {})}
    if not _is_num(costs["commission_per_lot"]) or costs["commission_per_lot"] < 0:
        raise ValueError("commission_per_lot must be a finite number >= 0")
    if not _is_num(costs["slippage_points"]) or costs["slippage_points"] < 0:
        raise ValueError("slippage_points must be a finite number >= 0")
    category = classify(symbol)
    ex_tf = profile_for(settings, category)["exec_tf"]
    clean_cands = {tf: df.drop_duplicates(subset=["time"], keep="last").sort_values("time").reset_index(drop=True)
                   for tf, df in candles.items()}
    candles = clean_cands
    ex = candles[ex_tf]
    news = {"status": "UNAVAILABLE", "blocked": None}
    trades, i, n_sig, skipped = [], 0, 0, 0
    while i < len(ex) and n_sig < max_signals:
        bar = ex.iloc[i]
        t_end = int(bar["time"]) + TF_SECONDS[ex_tf]
        i_next = i + step
        sl_c = slice_closed(candles, t_end)
        if min(len(d) for d in sl_c.values()) < 220:
            i = i_next; continue
        spread = float(bar["spread"]) * spec.point
        res = analyze_symbol(symbol, category, spec, sl_c, spread, t_end, costs["utc_offset"], settings, news, [], 0.0)
        if res.signal is None:
            i = i_next; continue
        sig = res.signal
        n_sig += 1
        fut = ex.iloc[i + 1:]
        upd, events = advance({**sig, "tp_hits": 0, "entry_ts": None}, fut, settings)
        triggered = any(ev[1] == "ENTRY TRIGGERED" for ev in events)
        closed = upd.get("closed_ts")
        if triggered and "outcome_r" in upd:
            dist = abs(sig["entry"] - sig["sl"])
            lot_price = spec.tick_value / spec.tick_size if spec.tick_size else 0
            comm_px = costs["commission_per_lot"] / lot_price if lot_price else 0.0
            cost_r = ((spread + comm_px + 2 * costs["slippage_points"] * spec.point) / dist) if dist > 0 else 0.0
            trades.append({"ts": sig["trigger_ts"], "symbol": symbol, "strategy": sig["strategy"], "timeframe": ex_tf,
                           "session": session_of(datetime.fromtimestamp(sig["trigger_ts"] - costs["utc_offset"], tz=timezone.utc), list(SESSIONS_UTC)) or "off",
                           "r": upd["outcome_r"] - cost_r, "r_gross": upd["outcome_r"], "rr": sig["rr"], "direction": sig["direction"]})
        else:
            skipped += 1
        if closed is not None:           # one open idea per symbol at a time
            i = max(int(np.searchsorted(ex["time"].to_numpy(), closed - TF_SECONDS[ex_tf], side="right")), i_next)
        else:
            i = len(ex)                  # signal still unresolved at end of data
    rs = [t["r"] for t in trades]
    return {"symbol": symbol, "signals": n_sig, "unfilled_or_invalidated": skipped, "overall": metrics(trades),
            "by_strategy": breakdown(trades, "strategy"), "by_timeframe": breakdown(trades, "timeframe"),
            "by_session": breakdown(trades, "session"), "by_symbol": breakdown(trades, "symbol"),
            "walk_forward": walk_forward(trades), "monte_carlo": monte_carlo(rs),
            "assumptions": {"costs": costs, "scale_out": "equal thirds at TP1/TP2/TP3, no break-even move",
                            "same_candle_sl_tp": "stop assumed first", "spread": "per-candle spread column x point",
                            "news_filter": "not applied (no historical calendar)", "signal_gen": "same code path as live"},
            "trades": trades}


# =====================================================================
# ECONOMIC CALENDAR (provider URL is configurable; reports UNAVAILABLE honestly)
# =====================================================================
@dataclass
class NewsEvent:
    time: int          # UTC epoch seconds
    currency: str
    impact: str
    title: str


def parse_events(data: Any) -> list[NewsEvent]:
    out = []
    for it in data if isinstance(data, list) else []:
        try:
            dt = datetime.fromisoformat(str(it["date"]).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            out.append(NewsEvent(int(dt.timestamp()), str(it["country"]).upper(), str(it.get("impact", "")).title(), str(it.get("title", ""))))
        except (KeyError, ValueError, TypeError):
            continue
    return out


class EconomicCalendar:
    def __init__(self, url: str, fetcher=None, ttl: int = 900, fail_ttl: int = 120):
        self.url, self.ttl, self.fail_ttl = url, ttl, fail_ttl
        self.events, self.status, self.error, self._at, self._fail_at = [], "UNAVAILABLE", "not fetched", 0.0, 0.0
        self.fetcher = fetcher or self._http

    @staticmethod
    def _http(url: str):
        import httpx
        with httpx.Client(timeout=10, follow_redirects=True) as client:
            r = client.get(url)
            r.raise_for_status()
            return r.json()

    def refresh(self, now: Optional[float] = None, force: bool = False) -> str:
        now = time.time() if now is None else now
        if not force and self.status == "OK" and now - self._at < self.ttl:
            return self.status
        if not force and self.status != "OK" and self._fail_at > 0 and now - self._fail_at < self.fail_ttl:
            return self.status
        try:
            self.events = parse_events(self.fetcher(self.url))
            self.status = "OK" if self.events else "UNAVAILABLE"
            self.error = "" if self.events else "provider returned no events"
            self._at = now
            self._fail_at = 0.0 if self.events else now
        except Exception as exc:                       # network, HTTP or parse failure
            self.status, self.error, self._at, self._fail_at = "UNAVAILABLE", str(exc)[:200], now, now
        return self.status

    def blocked(self, core: str, utc_ts: float, pre_min: int, post_min: int) -> Optional[str]:
        ccys = set(news_currencies(core))
        for e in self.events:
            if e.impact == "High" and e.currency in ccys and e.time - pre_min * 60 <= utc_ts <= e.time + post_min * 60:
                return f"high-impact {e.currency} '{e.title}' at {datetime.fromtimestamp(e.time, tz=timezone.utc):%H:%M} UTC (window -{pre_min}/+{post_min} min)"
        return None


# =====================================================================
# NOTIFICATIONS (Telegram via backend env credentials; browser notifications are pushed over WebSocket)
# =====================================================================
class Notifier:
    def __init__(self, token: str = "", chat_id: str = "", client=None):
        self.token, self.chat_id, self._client = token, chat_id, client

    def telegram_result(self, text: str) -> dict:
        token, chat_id = (self.token or "").strip(), (self.chat_id or "").strip()
        if not (token and chat_id):
            return {"configured": False, "sent": False, "error": "Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env"}
        if not text:
            return {"configured": True, "sent": False, "error": "empty message"}
        try:
            url = f"https://api.telegram.org/bot{token}/sendMessage"
            payload = {"chat_id": chat_id, "text": text[:4096]}
            if self._client is not None:
                r = self._client.post(url, json=payload)
            else:
                import httpx
                with httpx.Client(timeout=10) as client:
                    r = client.post(url, json=payload)
            if r.status_code == 200:
                return {"configured": True, "sent": True, "error": ""}
            desc = ""
            try:
                body = r.json()
                if isinstance(body, dict) and isinstance(body.get("description"), str):
                    desc = body["description"].replace(token, "[redacted]").replace("\n", " ").strip()[:140]
            except Exception:
                desc = ""
            msg = f"Telegram HTTP {r.status_code}: {desc}" if desc else f"Telegram HTTP {r.status_code}"
            return {"configured": True, "sent": False, "error": msg}
        except Exception as exc:
            log.warning("telegram failed: %s", type(exc).__name__)     # never log the token
            return {"configured": True, "sent": False, "error": type(exc).__name__}

    def telegram(self, text: str) -> bool:
        return bool(self.telegram_result(text)["sent"])

    @staticmethod
    def signal_text(s: dict) -> str:
        action = s["direction"].upper()
        risk = s.get("risk") or {}
        lot_line = f"\nSuggested size: {risk['lots']} lots (${risk['risk_amount']} risk)" if risk.get("lots") else ""
        return (f"NEW SIGNAL {s['symbol']} {action} ({s['timeframe']}, {s['strategy']})\n"
                f"Action: {action} {s['symbol']}\n"
                f"Entry: {s['entry']}\n"
                f"Stop Loss: {s['sl']}\n"
                f"TP1: {s['tp1']} | TP2: {s['tp2']} | TP3: {s['tp3']}\n"
                f"RR 1:{s['rr']:.2f} | confidence {s['confidence']:.0f}/100 (score, not a win probability)"
                f"{lot_line}")

    @staticmethod
    def status_text(s: dict, status: str, price: float, note: str) -> str:
        return f"{s['symbol']} {s['direction'].upper()}: {status} @ {price}\n{note}"


# =====================================================================
# LIVE ENGINE (scan loop, signal tracking, reconnection, stale-data protection)
# =====================================================================
class Engine:
    def __init__(self, cfg: Config, provider, db: Database, calendar: EconomicCalendar, notifier: Notifier, emit=None):
        self.cfg, self.provider, self.db, self.calendar, self.notifier, self.emit = cfg, provider, db, calendar, notifier, emit
        self.state = ConnectionState.DISCONNECTED
        self.offset: Optional[int] = None
        self.rows: dict[str, dict] = {}
        self.levels: dict[str, dict] = {}
        self.symbols: list[str] = []
        self.specs: dict[str, SymbolSpec] = {}
        self.tracker = CandleTracker()
        self.last_scan: Optional[float] = None
        self.error: str = ""
        self._disc_at = 0.0

    def _emit(self, kind: str, **payload) -> None:
        if self.emit:
            try:
                self.emit({"type": kind, **jsonable(payload)})
            except Exception:
                log.exception("emit failed")

    def discover(self, settings: dict) -> None:
        priority = {"gold": 0, "major": 1, "silver": 2, "index": 3, "minor": 4, "exotic": 5}
        allowed = {k for k, v in settings["filters"].items() if v}
        picked = [s for s in self.provider.symbols() if classify(s) in allowed]
        picked.sort(key=lambda s: (priority.get(classify(s), 9), len(s), s))
        self.symbols = picked[: settings["max_symbols"]]
        sel = getattr(self.provider, "select_symbol", None)
        if callable(sel):
            for s in self.symbols[:15]:
                try:
                    sel(s)
                except Exception:
                    continue
        keep = set(self.symbols)
        self.rows = {k: v for k, v in self.rows.items() if k in keep}
        self.levels = {k: v for k, v in self.levels.items() if k in keep}
        self._disc_at = time.time()

    def resolve_offset(self) -> None:
        if self.cfg.server_utc_offset_hours is not None:
            self.offset = int(self.cfg.server_utc_offset_hours * 3600); return
        ticks = []
        for s in self.symbols[:10]:
            try:
                t = self.provider.tick(s)
            except Exception:
                continue
            if t:
                ticks.append(t.time)
        found = detect_server_offset(ticks, time.time())
        if found is not None:
            self.offset = found; self.db.meta_set("server_offset", found)
        elif self.offset is None:
            self.offset = self.db.meta_get("server_offset")

    def _probe_connection(self) -> tuple[ConnectionState, str]:
        if not self.symbols:
            return ConnectionState.DATA_STALE, "no matching symbols enabled (check instrument filters & MT5 Market Watch)"
        candidates = self.symbols[:8]
        best = ConnectionState.DATA_STALE
        for sym in candidates:
            st = connection_state(self.provider, sym, self.cfg.stale_seconds, server_offset=self.offset or 0)
            if st == ConnectionState.LIVE:
                return ConnectionState.LIVE, ""
            if st == ConnectionState.DISCONNECTED:
                best = ConnectionState.DISCONNECTED
        if best == ConnectionState.DISCONNECTED:
            return ConnectionState.DISCONNECTED, "MT5 terminal disconnected"
        return ConnectionState.DATA_STALE, "no fresh tick across probed symbols (market closed or weekend?)"

    def preflight(self) -> dict:
        settings = self.db.get_settings()
        try:
            connected = bool(self.provider.is_connected())
        except Exception as exc:
            connected = False
            conn_err = str(exc)[:120]
        else:
            conn_err = ""
        utc_now = datetime.now(timezone.utc)
        active_session = session_of(utc_now, settings["sessions"])
        return {
            "mt5_connected": connected,
            "connection_state": self.state.value,
            "connection_error": conn_err or self.error,
            "symbols_selected": len(self.symbols),
            "server_offset_hours": (self.offset / 3600) if self.offset is not None else None,
            "server_offset_source": "env" if self.cfg.server_utc_offset_hours is not None else ("auto/cache" if self.offset is not None else "unknown"),
            "active_session_utc": active_session,
            "allowed_sessions": settings["sessions"],
            "calendar_status": self.calendar.status,
            "telegram_configured": bool(self.cfg.telegram_bot_token and self.cfg.telegram_chat_id),
            "ready_to_signal": bool(connected and self.state == ConnectionState.LIVE and len(self.symbols) > 0 and active_session is not None),
        }

    def account(self) -> dict:
        """MT5 balance/equity, only when the user authorised it (MT5_SHARE_ACCOUNT=1). Login/server are never exposed."""
        if not self.cfg.mt5_share_account:
            return {"authorised": False, "note": "Account data is off. Set MT5_SHARE_ACCOUNT=1 in .env to show MT5 balance and equity."}
        fn = getattr(self.provider, "account_info", None)
        try:
            info = fn() if fn else None
        except Exception as exc:
            return {"authorised": True, "available": False, "error": str(exc)[:120]}
        return {"authorised": True, "available": info is not None, **(info or {})}

    def status(self) -> dict:
        return {"connection": self.state.value, "server_offset_s": self.offset, "symbols": len(self.symbols),
                "scanned": len(self.rows), "last_scan_ts": self.last_scan, "calendar": self.calendar.status,
                "calendar_error": self.calendar.error, "error": self.error,
                "open_signals": len(self.db.open_signals())}

    def _notify(self, text: str, settings: dict) -> None:
        if settings["notify"].get("telegram"):
            self.notifier.telegram(text)

    def track_open(self, settings: dict) -> None:
        md = MarketData(self.provider, self.offset or 0)
        for sig in self.db.open_signals():
            try:
                df = md.closed_candles(sig["symbol"], sig["timeframe"], 300)
            except Exception as exc:
                log.warning("tracking %s: %s", sig["symbol"], exc); continue
            new = df[df["time"] > (sig["last_check_ts"] or sig["trigger_ts"])]
            if new.empty:
                continue
            upd, events = advance(sig, new, settings)
            self.db.apply_update(sig["id"], upd, events)
            for ts, status, price, note in events:
                self._emit("status", id=sig["id"], symbol=sig["symbol"], status=status, price=price, note=note)
                self._notify(self.notifier.status_text(sig, status, price, note), settings)

    def scan_once(self) -> None:
        settings = self.db.get_settings()
        if not self.provider.is_connected() and not self.provider.connect():
            self.state = ConnectionState.DISCONNECTED
            self._emit("connection", **self.status()); return
        if not self.symbols or time.time() - self._disc_at > 3600:
            self.discover(settings)
        self.resolve_offset()
        if self.offset is None:
            self.state, self.error = ConnectionState.DATA_STALE, "server time offset unknown (market closed?) - set SERVER_UTC_OFFSET_HOURS"
        else:
            self.state, self.error = self._probe_connection()
        self._emit("connection", **self.status())
        if self.state != ConnectionState.LIVE:
            return
        self.calendar.refresh()
        self.track_open(settings)
        md = MarketData(self.provider, self.offset)
        open_sigs = self.db.open_signals()
        for sym in self.symbols:
            try:
                tick = self.provider.tick(sym)
                if tick is None:
                    continue
                cat = classify(sym)
                ex_tf = profile_for(settings, cat)["exec_tf"]
                ex_df = md.closed_candles(sym, ex_tf, 500)
                if self.tracker.peek(sym, ex_tf, ex_df).empty and sym in self.rows:
                    continue                                   # no new closed candle: nothing new to analyse
                candles = {tf: (ex_df if tf == ex_tf else md.closed_candles(sym, tf, 500)) for tf in TIMEFRAMES}
                spec = self.specs.get(sym) or self.provider.symbol_spec(sym)
                if spec:
                    self.specs[sym] = spec
                utc_ts = tick.time - self.offset
                news = {"status": self.calendar.status,
                        "blocked": self.calendar.blocked(core_name(sym), utc_ts, settings["news_pre_min"], settings["news_post_min"])}
                res = analyze_symbol(sym, cat, spec, candles, tick.ask - tick.bid, tick.time, self.offset, settings, news,
                                     open_sigs, self.db.day_risk_pct(utc_day_start_server_ts(tick.time, self.offset)))
                self.rows[sym], self.levels[sym] = res.scanner, res.levels
                if res.scanner.get("status") != "DATA ERROR":
                    self.tracker.mark(sym, ex_tf, int(ex_df["time"].iloc[-1]))
                if res.signal and self.db.save_signal(res.signal):
                    open_sigs.append(res.signal)
                    self._emit("signal", signal={k: v for k, v in res.signal.items() if k != "evidence"})
                    self._notify(self.notifier.signal_text(res.signal), settings)
            except Exception as exc:
                log.warning("scan %s failed: %s", sym, exc)
                self.rows[sym] = {"symbol": sym, "category": classify(sym), "status": "DATA ERROR", "quality": 0.0, "reasons": [str(exc)[:160]]}
        self.last_scan = time.time()
        self._emit("scanner", rows=list(self.rows.values()))

    def run_forever(self, stop: threading.Event) -> None:
        fails = 0
        while not stop.is_set():
            try:
                self.scan_once(); fails = 0
                stop.wait(self.cfg.scan_interval)
            except Exception:
                fails += 1
                log.exception("scan loop error (attempt %s)", fails)
                self.state = ConnectionState.DISCONNECTED
                self._emit("connection", **self.status())
                stop.wait(min(60, 2 ** fails))


# =====================================================================
# API (FastAPI) - auth, REST, WebSocket
# =====================================================================
try:
    from fastapi import FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
    from fastapi.responses import HTMLResponse
except ImportError:          # core engine stays importable without the web stack
    FastAPI = None


def _validate_weights(w: Any, label: str = "weights") -> None:
    if (not isinstance(w, dict) or set(w) != set(DEFAULT_SETTINGS["weights"])
            or not all(_is_num(x) and 0 <= float(x) <= 1 for x in w.values())
            or abs(sum(float(x) for x in w.values()) - 1.0) > 1e-6):
        raise ValueError(f"{label} must contain exactly the default categories, each a finite number in [0,1], summing to 1")


def validate_settings(patch: dict) -> dict:
    """Strict whitelist + range checks (rejects booleans, NaN/Inf, malformed profiles). Risk can never be unlimited."""
    if not isinstance(patch, dict):
        raise ValueError("settings payload must be a JSON object")
    bad = [k for k in patch if k not in DEFAULT_SETTINGS]
    if bad:
        raise ValueError(f"unknown settings: {bad}")
    num = {"balance": (1, 1e9), "risk_pct": (0.01, 5), "max_daily_risk_pct": (0.01, 20), "min_rr": (1.0, 20),
           "min_confidence": (0, 100), "conflict_penalty": (0, 50), "min_confirmations": (1, 6), "max_correlated": (1, 10),
           "news_pre_min": (0, 240), "news_post_min": (0, 240), "max_symbols": (1, 300), "expiry_bars": (1, 200), "max_hold_bars": (1, 2000)}
    for k, (lo, hi) in num.items():
        if k in patch:
            v = patch[k]
            if not _is_num(v) or not (lo <= float(v) <= hi):
                raise ValueError(f"{k} must be a finite number in [{lo}, {hi}]")
    if "sessions" in patch and (not isinstance(patch["sessions"], list) or not set(patch["sessions"]) <= set(SESSIONS_UTC)):
        raise ValueError(f"sessions must be a subset of {list(SESSIONS_UTC)}")
    if "news_unavailable" in patch and patch["news_unavailable"] not in ("warn", "block"):
        raise ValueError("news_unavailable must be 'warn' or 'block'")
    for k, keys in (("filters", set(DEFAULT_SETTINGS["filters"])), ("notify", set(DEFAULT_SETTINGS["notify"]))):
        if k in patch and (not isinstance(patch[k], dict) or not set(patch[k]) <= keys or not all(isinstance(x, bool) for x in patch[k].values())):
            raise ValueError(f"{k} must map {sorted(keys)} to booleans")
    if "weights" in patch:
        _validate_weights(patch["weights"], "weights")
    if "strategies_enabled" in patch:
        se = patch["strategies_enabled"]
        if not isinstance(se, dict) or not set(se) <= set(ALL_STRATEGIES) or not all(isinstance(x, bool) for x in se.values()):
            raise ValueError(f"strategies_enabled must map {list(ALL_STRATEGIES)} to booleans")
    if "strategy_params" in patch:
        ranges = {"sweep_lookback_bars": (0, 10), "trend_adx_min": (5, 60), "range_adx_max": (5, 40), "retest_atr": (0.05, 2),
                  "breakout_lookback": (3, 50), "squeeze_bb_pctile": (1, 50), "squeeze_lookback": (50, 250),
                  "expansion_atr_mult": (0.5, 4), "donchian_bars": (5, 100), "vwap_dev_atr": (0.05, 2),
                  "vwap_min_bars": (3, 100), "reversal_lookback": (3, 50)}
        spp = patch["strategy_params"]
        if not isinstance(spp, dict) or not set(spp) <= set(ranges):
            raise ValueError(f"strategy_params keys must be within {sorted(ranges)}")
        for k, v in spp.items():
            lo, hi = ranges[k]
            if not _is_num(v) or not (lo <= float(v) <= hi):
                raise ValueError(f"strategy_params.{k} must be a finite number in [{lo}, {hi}]")
    if "profiles" in patch:
        pr = patch["profiles"]
        if not isinstance(pr, dict) or not set(pr) <= {"default", "gold"}:
            raise ValueError("profiles must be an object with keys within ['default', 'gold']")
        p_ranges = {"max_spread_atr": (0.01, 2.0), "sl_atr_min": (0.1, 10.0), "sl_atr_max": (0.5, 20.0),
                    "sl_buffer_atr": (0.0, 5.0), "vol_ratio_max": (1.0, 10.0)}
        for pname, pval in pr.items():
            if not isinstance(pval, dict) or not set(pval) <= (set(p_ranges) | {"exec_tf", "weights"}):
                raise ValueError(f"profiles.{pname} contains unknown keys")
            if "exec_tf" in pval and pval["exec_tf"] not in TIMEFRAMES:
                raise ValueError(f"profiles.{pname}.exec_tf must be one of {list(TIMEFRAMES)}")
            if "weights" in pval:
                _validate_weights(pval["weights"], f"profiles.{pname}.weights")
            for pk, (lo, hi) in p_ranges.items():
                if pk in pval and (not _is_num(pval[pk]) or not (lo <= float(pval[pk]) <= hi)):
                    raise ValueError(f"profiles.{pname}.{pk} must be a finite number in [{lo}, {hi}]")
            if "sl_atr_min" in pval and "sl_atr_max" in pval and float(pval["sl_atr_min"]) >= float(pval["sl_atr_max"]):
                raise ValueError(f"profiles.{pname}.sl_atr_min must be < sl_atr_max")
    return patch


def db_stats(db: Database) -> dict:
    trades = db.closed_trade_rows()
    total, active = db.signal_counts()
    return {"overall": metrics(trades), "by_symbol": breakdown(trades, "symbol"), "by_strategy": breakdown(trades, "strategy"),
            "by_session": breakdown(trades, "session"), "total_signals": total, "active": active}


class _Hub:
    def __init__(self):
        self.clients: set = set()

    async def broadcast(self, msg: dict) -> None:
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_json(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


def create_app(cfg: Config, db: Database, engine: Engine, start_engine: bool = True):
    if FastAPI is None:
        raise RuntimeError("fastapi not installed")
    if not cfg.api_key and cfg.env != "dev":
        raise RuntimeError("API_KEY must be set (or APEX_ENV=dev for local testing only)")
    import hmac
    from contextlib import asynccontextmanager
    hub, stop, state = _Hub(), threading.Event(), {"loop": None}

    @asynccontextmanager
    async def lifespan(_app):
        state["loop"] = asyncio.get_running_loop()
        if start_engine:
            threading.Thread(target=engine.run_forever, args=(stop,), daemon=True, name="apex-engine").start()
        try:
            yield
        finally:
            stop.set()

    app = FastAPI(title="APEX FX Intelligence", lifespan=lifespan)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def ok(key: str) -> bool:
        return cfg.env == "dev" and not cfg.api_key or (bool(cfg.api_key) and hmac.compare_digest(key or "", cfg.api_key))

    def need(key: str) -> None:
        if not ok(key):
            raise HTTPException(status_code=401, detail="invalid or missing API key")

    def emit(msg: dict) -> None:
        loop = state["loop"]
        if loop is not None and loop.is_running():
            asyncio.run_coroutine_threadsafe(hub.broadcast(msg), loop)
    engine.emit = emit

    @app.get("/", response_class=HTMLResponse)
    async def index():
        return DASHBOARD_HTML

    @app.get("/api/status")
    async def status(x_api_key: str = Header(default="")):
        need(x_api_key)
        return jsonable(engine.status())

    @app.get("/api/preflight")
    async def preflight(x_api_key: str = Header(default="")):
        need(x_api_key)
        return jsonable(await asyncio.to_thread(engine.preflight))

    @app.get("/api/latest-signal")
    async def latest_signal(x_api_key: str = Header(default="")):
        need(x_api_key)
        rows = db.list_signals(open_only=True, limit=1)
        if not rows:
            return jsonable({"status": "NO TRADE", "signal": None, "message": "No active BUY/SELL signal right now."})
        s = rows[0]
        return jsonable({
            "status": "SIGNAL",
            "message": f"{s['direction'].upper()} {s['symbol']} @ {s['entry']} | SL {s['sl']} | TP1 {s['tp1']}",
            "signal": {k: v for k, v in s.items() if k not in ("professional", "quick")},
        })

    @app.post("/api/notify/test")
    async def notify_test(x_api_key: str = Header(default="")):
        need(x_api_key)
        msg = ("APEX FX TEST ALERT (not a live trade signal)\n"
               "Telegram and dashboard signal notifications are wired correctly.")
        res = await asyncio.to_thread(engine.notifier.telegram_result, msg)
        await hub.broadcast({"type": "test_alert", "message": "Test alert delivered to dashboard."})
        return jsonable(res)

    @app.get("/api/account")
    async def account(x_api_key: str = Header(default="")):
        need(x_api_key)
        return jsonable(await asyncio.to_thread(engine.account))

    @app.get("/api/overview")
    async def overview(x_api_key: str = Header(default="")):
        need(x_api_key)
        st, s = engine.status(), db.get_settings()
        now_utc = int(time.time())
        day0_server = utc_day_start_server_ts(now_utc + (engine.offset or 0), engine.offset or 0)
        gen_today = db.count_signals_since(day0_server)
        return jsonable({"status": st, "stats": db_stats(db), "signals_today": gen_today,
                         "configured_balance": s["balance"], "risk_pct": s["risk_pct"],
                         "account": engine.account()})

    @app.get("/api/signals")
    async def signals(x_api_key: str = Header(default=""), history: bool = False, symbol: Optional[str] = None):
        need(x_api_key)
        rows = db.list_signals(open_only=not history, limit=500, symbol=symbol)
        return jsonable([{k: v for k, v in r.items() if k not in ("professional", "quick")} for r in rows])

    @app.get("/api/signals/{sid}")
    async def signal(sid: str, x_api_key: str = Header(default="")):
        need(x_api_key)
        s = db.get_signal(sid)
        if not s:
            raise HTTPException(404, "signal not found")
        return jsonable({**s, "events": db.events(sid), "evidence": db.get_evidence(sid)})

    @app.get("/api/scanner")
    async def scanner(x_api_key: str = Header(default=""), category: Optional[str] = None):
        need(x_api_key)
        rows = [r for r in list(engine.rows.values()) if not category or r.get("category") == category]
        return jsonable(sorted(rows, key=lambda r: -(r.get("quality") or 0)))

    @app.get("/api/xauusd")
    async def xauusd(x_api_key: str = Header(default="")):
        need(x_api_key)
        sym = next((s for s, r in list(engine.rows.items()) if r.get("category") == "gold"), None)
        sigs = [r for r in db.list_signals(open_only=True) if r["category"] == "gold"]
        return jsonable({"symbol": sym, "row": engine.rows.get(sym), "levels": engine.levels.get(sym), "signals": sigs})

    @app.get("/api/candles/{symbol:path}/{tf}")
    async def candles(symbol: str, tf: str, x_api_key: str = Header(default="")):
        need(x_api_key)
        if tf not in TIMEFRAMES or symbol not in engine.symbols:
            raise HTTPException(404, "unknown symbol/timeframe")
        try:
            df = await asyncio.to_thread(MarketData(engine.provider, engine.offset or 0).closed_candles, symbol, tf, 300)
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(503, f"candles unavailable: {exc}")
        return jsonable(df.tail(300)[["time", "open", "high", "low", "close"]].to_dict("records"))

    @app.get("/api/settings")
    async def get_settings(x_api_key: str = Header(default="")):
        need(x_api_key)
        return jsonable(db.get_settings())

    @app.put("/api/settings")
    async def put_settings(request: Request, x_api_key: str = Header(default="")):
        need(x_api_key)
        try:
            raw = await request.json()
        except Exception:
            raise HTTPException(400, "invalid JSON payload")
        try:
            patch = validate_settings(raw)
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, str(exc))
        return jsonable(db.set_settings(patch))

    @app.get("/api/risk/size")
    async def risk_size(symbol: str, entry: float, sl: float, x_api_key: str = Header(default="")):
        need(x_api_key)
        if not (_is_num(entry) and _is_num(sl)) or entry == sl:
            raise HTTPException(422, "entry and sl must be finite and distinct")
        spec = engine.specs.get(symbol) or await asyncio.to_thread(engine.provider.symbol_spec, symbol)
        if spec is None:
            raise HTTPException(422, "unknown symbol")
        return jsonable(position_size(db.get_settings(), spec, float(entry), float(sl)))

    @app.post("/api/backtest")
    async def backtest(request: Request, x_api_key: str = Header(default="")):
        need(x_api_key)
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(400, "invalid JSON payload")
        if not isinstance(body, dict):
            raise HTTPException(422, "backtest payload must be a JSON object")
        sym = str(body.get("symbol", ""))
        raw_bars = body.get("bars", 5000)
        raw_step = body.get("step", 3)
        costs = body.get("costs")
        if isinstance(raw_bars, bool) or not isinstance(raw_bars, (int, float)) or int(raw_bars) != raw_bars:
            raise HTTPException(422, "bars must be an integer in [500, 50000]")
        if isinstance(raw_step, bool) or not isinstance(raw_step, (int, float)) or int(raw_step) != raw_step:
            raise HTTPException(422, "step must be an integer in [1, 1000]")
        bars, step = int(raw_bars), int(raw_step)
        if sym not in engine.symbols or not (500 <= bars <= 50000) or not (1 <= step <= 1000):
            raise HTTPException(422, "symbol must be a scanned symbol; bars in [500, 50000]; step in [1, 1000]")
        if costs is not None and not isinstance(costs, dict):
            raise HTTPException(422, "costs must be a JSON object")

        def job():
            cands = {tf: engine.provider.candles(sym, tf, bars if tf == "M5" else bars // {"M15": 3, "M30": 6, "H1": 12, "H4": 48}[tf] + 260) for tf in TIMEFRAMES}
            spec = engine.provider.symbol_spec(sym)
            return run_backtest(sym, spec, cands, db.get_settings(), costs, step=step)

        try:
            res = await asyncio.to_thread(job)
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(422, str(exc))
        res.pop("trades", None)
        return jsonable(res)

    @app.websocket("/ws")
    async def ws(websocket: WebSocket, key: str = Query(default="")):
        if not ok(key):
            await websocket.close(code=4401); return
        await websocket.accept()
        hub.clients.add(websocket)
        await websocket.send_json(jsonable({"type": "connection", **engine.status()}))
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            hub.clients.discard(websocket)

    app.state.hub = hub
    return app


# =====================================================================
# DASHBOARD (single embedded page; Tailwind + Lightweight Charts loaded from CDN in the browser)
# =====================================================================
DASHBOARD_HTML = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>APEX FX Intelligence</title>
<script src="https://cdn.tailwindcss.com"></script>
<script src="https://unpkg.com/lightweight-charts@4.1.3/dist/lightweight-charts.standalone.production.js"></script>
<style>body{background:#0f1115;color:#d8dde6;font-family:system-ui,-apple-system,sans-serif}.card{background:#161920;border:1px solid #252a34;border-radius:10px}
.buy{color:#22c55e}.sell{color:#ef4444}.nav a{display:block;padding:.55rem .9rem;border-radius:8px;color:#9aa3b2;font-size:14px}.nav a.on,.nav a:hover{background:#202530;color:#f8fafc}
th{color:#8b95a5;font-weight:500;text-align:left;padding:.55rem .65rem;font-size:12px;border-bottom:1px solid #252a34}td{padding:.55rem .65rem;border-top:1px solid #1e232d;font-variant-numeric:tabular-nums}pre{white-space:pre-wrap;font-family:ui-monospace,SFMono-Regular,monospace;font-size:12px;line-height:1.55}
.chip{display:inline-block;padding:0 .35rem;border-radius:4px;font-size:11px;margin-right:3px}.bullish{background:#0f3923;color:#86efac}.bearish{background:#4c1515;color:#fca5a5}.ranging{background:#2b303a;color:#cbd5e1}</style></head>
<body class="min-h-screen"><div class="flex flex-col md:flex-row min-h-screen">
<aside class="md:w-56 p-4 border-b md:border-b-0 md:border-r border-slate-800 shrink-0"><div class="text-lg font-semibold tracking-wide mb-4">APEX <span class="text-emerald-400">FX</span></div>
<nav class="nav flex md:block gap-1 overflow-x-auto" id="nav"></nav>
<div class="mt-6 text-xs text-slate-500 hidden md:block leading-relaxed">Signals only. No trade execution. Scores are weighted evidence, not win probabilities.</div></aside>
<main class="flex-1 p-4 md:p-6 min-w-0"><div class="flex flex-wrap gap-2 items-center mb-5"><span id="conn" class="px-2 py-1 rounded text-xs bg-slate-800">MT5: ...</span>
<span id="cal" class="px-2 py-1 rounded text-xs bg-slate-800">Calendar: ...</span>
<span id="wsstat" class="text-xs text-slate-500">Stream: idle</span>
<button id="soundbtn" class="ml-auto text-xs px-2.5 py-1 rounded border border-slate-700 hover:bg-slate-800">Sound: on</button>
<button id="testbtn" class="text-xs px-2.5 py-1 rounded border border-slate-700 hover:bg-slate-800">Test alert</button>
<button id="notifbtn" class="text-xs px-2.5 py-1 rounded border border-slate-700 hover:bg-slate-800">Desktop alerts</button>
<button id="keybtn" class="text-xs px-2.5 py-1 rounded border border-slate-700 hover:bg-slate-800">API key</button></div>
<div id="toasts" class="space-y-2 mb-4"></div>
<div id="view"></div></main></div>
<div id="modal" class="hidden fixed inset-0 bg-black/75 z-50 p-4 overflow-auto"><div class="card max-w-4xl mx-auto p-4"><div class="flex flex-wrap gap-2 mb-3"><button class="tab px-3 py-1 rounded bg-slate-700 text-xs" data-t="quick">Quick analysis</button><button class="tab px-3 py-1 rounded bg-slate-800 text-xs" data-t="professional">Professional</button><button class="tab px-3 py-1 rounded bg-slate-800 text-xs" data-t="events">Lifecycle</button><button class="tab px-3 py-1 rounded bg-slate-800 text-xs" data-t="evidence">Evidence JSON</button><button id="mx" class="ml-auto px-3 py-1 text-xs border border-slate-700 rounded hover:bg-slate-800">Close</button></div><pre id="mbody" class="text-slate-200 max-h-[75vh] overflow-auto"></pre></div></div>
<div id="keymodal" class="hidden fixed inset-0 bg-black/75 z-50 flex items-center justify-center p-4"><form id="keyform" class="card p-5 w-full max-w-sm space-y-3"><div class="text-base font-semibold">Enter APEX API Key</div><p class="text-xs text-slate-400">Stored in this browser as <code>apexKey</code> and sent via the <code>X-API-Key</code> header.</p><input id="keyinput" type="password" autocomplete="off" class="w-full bg-slate-900 border border-slate-700 rounded px-3 py-2 text-sm" placeholder="API_KEY from .env"><div class="flex gap-2 justify-end"><button type="button" id="keycancel" class="px-3 py-1.5 text-xs border border-slate-700 rounded">Cancel</button><button type="submit" class="px-3 py-1.5 text-xs bg-emerald-700 text-white rounded">Save & connect</button></div></form></div>
<script>
const $=s=>document.querySelector(s),esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
(()=>{const q=new URLSearchParams(location.search).get('k');if(q){localStorage.setItem('apexKey',q);history.replaceState(null,'',location.pathname+location.hash)}})();
const S={key:localStorage.getItem('apexKey')||'',page:(location.hash||'#overview').slice(1),settings:null,chart:null,ro:null,sig:null,ws:null,wsRetry:0,wsTimer:null,renderSeq:0,cat:'',xtf:'M5',sound:localStorage.getItem('apexSound')!=='off'};
const PAGES=[['overview','Overview'],['signals','Live signals'],['scanner','Market scanner'],['xauusd','XAUUSD terminal'],['history','Signal history'],['backtest','Backtest & risk'],['settings','Settings']];
function destroyChart(){if(S.ro){S.ro.disconnect();S.ro=null}if(S.chart){S.chart.remove();S.chart=null}}
function askKey(){$('#keyinput').value=S.key;$('#keymodal').classList.remove('hidden');setTimeout(()=>$('#keyinput').focus(),30)}
$('#keycancel').onclick=()=>$('#keymodal').classList.add('hidden');
$('#keyform').onsubmit=e=>{e.preventDefault();S.key=$('#keyinput').value.trim();localStorage.setItem('apexKey',S.key);$('#keymodal').classList.add('hidden');S.wsRetry=0;connect();go()};
$('#keybtn').onclick=askKey;
function playChime(){if(!S.sound)return;try{const AC=window.AudioContext||window.webkitAudioContext;if(!AC)return;const ctx=new AC();[523.25,659.25].forEach((freq,i)=>{const o=ctx.createOscillator(),g=ctx.createGain();o.type='sine';o.frequency.value=freq;g.gain.setValueAtTime(0.08,ctx.currentTime+i*0.14);g.gain.exponentialRampToValueAtTime(0.001,ctx.currentTime+i*0.14+0.3);o.connect(g);g.connect(ctx.destination);o.start(ctx.currentTime+i*0.14);o.stop(ctx.currentTime+i*0.14+0.32)})}catch{}}
function showToast(title,body,cls,sigId){const box=$('#toasts');if(!box)return;const d=document.createElement('div');d.className='card p-3 flex flex-wrap items-center justify-between gap-2 text-xs '+cls;const left=document.createElement('div');left.innerHTML='<b>'+esc(title)+'</b> <span class="text-slate-300 ml-1">'+esc(body)+'</span>';const right=document.createElement('div');right.className='flex gap-2';if(sigId){const b=document.createElement('button');b.className='px-2 py-1 rounded bg-emerald-800 text-white';b.textContent='WHY?';b.dataset.showId=sigId;right.appendChild(b)}const x=document.createElement('button');x.className='px-2 py-1 rounded border border-slate-700';x.textContent='Dismiss';x.onclick=()=>d.remove();right.appendChild(x);d.appendChild(left);d.appendChild(right);box.prepend(d);setTimeout(()=>d.remove(),20000)}
function updateSoundBtn(){$('#soundbtn').textContent='Sound: '+(S.sound?'on':'off')}
updateSoundBtn();
$('#soundbtn').onclick=()=>{S.sound=!S.sound;localStorage.setItem('apexSound',S.sound?'on':'off');updateSoundBtn();if(S.sound)playChime()};
$('#testbtn').onclick=async()=>{playChime();try{const r=await api('/api/notify/test',{method:'POST'});showToast(r.sent?'TEST ALERT SENT (Telegram + Dashboard)':'DASHBOARD TEST ALERT ONLY',r.sent?'Telegram received your test signal.':(r.error||'Telegram not configured in .env.'),'border-emerald-700/70')}catch(e){showToast('TEST ALERT FAILED',e.message,'border-red-800/70')}};
$('#notifbtn').onclick=()=>{if(window.Notification)Notification.requestPermission().then(p=>{$('#notifbtn').textContent='Alerts: '+p})};
async function api(p,o={}){const hdr={'X-API-Key':S.key,...(o.headers||{})};if(o.body&&!hdr['Content-Type'])hdr['Content-Type']='application/json';const r=await fetch(p,{...o,headers:hdr});if(r.status===401){askKey();throw new Error('Unauthorised — enter your API key.')}if(!r.ok){let d='';try{const j=await r.json();d=j.detail||JSON.stringify(j)}catch{d=await r.text().catch(()=>'')}throw new Error(d||('HTTP '+r.status))}return r.json()}
$('#nav').innerHTML=PAGES.map(([id,t])=>`<a href="#${id}" data-p="${id}">${t}</a>`).join('');
const fx=(v,d=2)=>v==null||Number.isNaN(Number(v))?'-':Number(v).toFixed(d), pc=v=>v==null?'-':(v*100).toFixed(1)+'%';
const chips=b=>Object.entries(b||{}).map(([t,v])=>`<span class="chip ${esc(v)}" title="${esc(t+' '+v)}">${esc(t)}</span>`).join('');
const dirc=d=>`<b class="${esc(d)}">${esc(String(d).toUpperCase())}</b>`;
const fmtTs=t=>t?new Date(t*1000).toISOString().replace('T',' ').slice(0,16):'-';
function setConn(s){const e=$('#conn');e.textContent='MT5: '+s.connection;e.className='px-2 py-1 rounded text-xs '+({LIVE:'bg-emerald-800','DATA STALE':'bg-amber-800',DISCONNECTED:'bg-red-900'}[s.connection]||'bg-slate-800');
const c=$('#cal');c.textContent='Calendar: '+(s.calendar||'?');c.className='px-2 py-1 rounded text-xs '+(s.calendar==='OK'?'bg-emerald-900':'bg-amber-800')}
function show(id,tab='quick'){api('/api/signals/'+encodeURIComponent(id)).then(s=>{S.sig=s;$('#modal').classList.remove('hidden');tab_(tab)}).catch(e=>alert(e.message))}
function tab_(t){if(!S.sig)return;let txt='';if(t==='events')txt=(S.sig.events||[]).map(ev=>`${fmtTs(ev.ts)}  [${ev.status}]  @ ${ev.price}  —  ${ev.note}`).join('\n')||'No lifecycle events yet.';else if(t==='evidence')txt=JSON.stringify(S.sig.evidence||{},null,2);else txt=S.sig[t]||'';$('#mbody').textContent=txt;document.querySelectorAll('.tab').forEach(b=>b.className='tab px-3 py-1 rounded text-xs '+(b.dataset.t===t?'bg-slate-600 text-white':'bg-slate-800 text-slate-300'))}
document.querySelectorAll('.tab').forEach(b=>b.onclick=()=>tab_(b.dataset.t));$('#mx').onclick=()=>$('#modal').classList.add('hidden');
document.addEventListener('click',e=>{const btn=e.target.closest('[data-show-id]');if(btn)show(btn.dataset.showId)});
const sigTable=rows=>`<div class="card overflow-x-auto"><table class="w-full text-sm"><thead><tr><th>Pair<th>Dir<th>TF<th>Entry<th>SL<th>TP1<th>TP2<th>TP3<th>RR<th>Score<th>Status<th>Outcome R<th>Action</tr></thead><tbody>${rows.map(r=>`<tr><td>${esc(r.symbol)}<td>${dirc(r.direction)}<td>${esc(r.timeframe)}<td>${fx(r.entry,5)}<td>${fx(r.sl,5)}<td>${fx(r.tp1,5)}<td>${fx(r.tp2,5)}<td>${fx(r.tp3,5)}<td>${fx(r.rr)}<td>${fx(r.confidence,0)}<td>${esc(r.status)}<td>${fx(r.outcome_r)}<td><button class="px-2 py-1 rounded bg-emerald-800 hover:bg-emerald-700 text-xs whitespace-nowrap" data-show-id="${esc(r.id)}">WHY THIS SIGNAL?</button></tr>`).join('')||'<tr><td colspan="13" class="text-slate-500 p-4">No signals. NO TRADE is a valid output.</td></tr>'}</tbody></table></div>`;
const stat=(t,v)=>`<div class="card p-4"><div class="text-xs text-slate-500">${esc(t)}</div><div class="text-xl mt-1 font-medium tabular-nums">${v}</div></div>`;
const V={
async overview(seq){const [o,lat]=await Promise.all([api('/api/overview'),api('/api/latest-signal')]);if(seq!==S.renderSeq)return;const s=o.stats.overall;const callout=lat.signal?`<div class="card p-4 mb-4 flex flex-wrap items-center justify-between gap-3 border-emerald-700/60"><div><div class="text-xs text-slate-400">Latest active call</div><div class="text-lg font-semibold mt-0.5">${dirc(lat.signal.direction)} ${esc(lat.signal.symbol)} <span class="text-xs font-normal text-slate-400">(${esc(lat.signal.timeframe)} · ${esc(lat.signal.strategy)})</span></div><div class="text-xs text-slate-300 mt-1 tabular-nums">Entry ${fx(lat.signal.entry,5)} · SL ${fx(lat.signal.sl,5)} · TP1 ${fx(lat.signal.tp1,5)} · RR 1:${fx(lat.signal.rr)} · Score ${fx(lat.signal.confidence,0)}/100</div></div><button class="px-3 py-1.5 rounded bg-emerald-700 hover:bg-emerald-600 text-xs text-white" data-show-id="${esc(lat.signal.id)}">WHY THIS SIGNAL?</button></div>`:`<div class="card p-4 mb-4 text-xs text-slate-400">Current action: <b class="text-slate-200">NO TRADE</b> — waiting for a confirmed BUY or SELL setup that passes all risk gates.</div>`;$('#view').innerHTML=callout+`<div class="grid grid-cols-2 lg:grid-cols-4 gap-3">${stat('MT5 connection',esc(o.status.connection))}${stat('Instruments scanned',o.status.scanned+' / '+o.status.symbols)}${stat('Active signals',o.stats.active)}${stat('Signals today',o.signals_today)}
${stat('Historical win rate',s.trades?pc(s.win_rate):'No closed signals')}${stat('Profit factor',s.profit_factor==null?'-':fx(s.profit_factor))}${stat('Avg planned R:R',s.trades?fx(s.avg_rr_planned):'-')}${stat('Max drawdown (R)',s.trades?fx(s.max_drawdown_r):'-')}${o.account.authorised&&o.account.available?stat('MT5 balance ('+esc(o.account.currency)+')',fx(o.account.balance))+stat('MT5 equity',fx(o.account.equity)):stat('Configured balance',fx(o.configured_balance))}${stat('Risk per trade',fx(o.risk_pct,2)+'%')}${stat('Closed signals',s.trades||0)}${stat('Calendar',esc(o.status.calendar))}</div>
<p class="text-xs text-slate-500 mt-3">${esc(o.account.authorised?'Account figures come from MT5 (authorised in .env).':(o.account.note||''))} Statistics come only from this platform's recorded signals.</p>`},
async signals(seq){const rows=await api('/api/signals');if(seq!==S.renderSeq)return;$('#view').innerHTML=sigTable(rows)},
async scanner(seq){const c=S.cat||'';const rows=await api('/api/scanner'+(c?'?category='+encodeURIComponent(c):''));if(seq!==S.renderSeq)return;$('#view').innerHTML=`<div class="flex gap-2 items-center mb-3"><select id="cat" class="bg-slate-900 border border-slate-700 p-1.5 rounded text-sm">${['','major','minor','exotic','gold','silver','index'].map(x=>`<option value="${x}" ${x===c?'selected':''}>${x||'all categories'}</option>`).join('')}</select><span class="text-xs text-slate-500">Click any row to inspect reasons.</span></div>
<div class="card overflow-x-auto"><table class="w-full text-sm"><thead><tr><th>Symbol<th>TF<th>Price<th>Spread<th>Vol %<th>Bias H4/H1/M30/M15/M5<th>Structure<th>Momentum<th>Quality<th>Status</tr></thead><tbody>${rows.map((r,i)=>`<tr class="cursor-pointer hover:bg-slate-800/50" data-ri="${i}"><td>${esc(r.symbol)}<td>${esc(r.exec_tf||'-')}<td>${r.price??'-'}<td>${r.spread??'-'}<td>${r.volatility_pct??'-'}<td>${chips(r.bias)}<td>${esc(r.structure||'-')}<td>${esc(r.momentum||'-')}<td>${fx(r.quality,0)}<td>${esc(r.status)}${r.direction?' '+dirc(r.direction):''}</tr>`).join('')||'<tr><td colspan="10" class="p-4 text-slate-500">No scan data yet.</td></tr>'}</tbody></table></div><div id="scandetail" class="hidden card p-3 mt-3 text-xs text-slate-300"></div>`;
$('#cat').onchange=e=>{S.cat=e.target.value;go()};$('#view').querySelectorAll('tr[data-ri]').forEach(tr=>tr.onclick=()=>{const r=rows[Number(tr.dataset.ri)];const box=$('#scandetail');box.classList.remove('hidden');box.textContent=r.symbol+' ('+r.status+'): '+((r.reasons&&r.reasons.length)?r.reasons.join(' | '):'Active signal candidate')})},
async xauusd(seq){const g=await api('/api/xauusd');if(seq!==S.renderSeq)return;if(!g.symbol){$('#view').innerHTML='<p class="text-slate-500">No gold symbol scanned yet (enable the Gold filter and wait for the first scan).</p>';return}
const r=g.row||{};$('#view').innerHTML=`<div class="flex flex-wrap gap-3 items-center mb-3"><b class="text-xl">${esc(g.symbol)}</b><span class="text-xl tabular-nums">${r.price??'-'}</span><span>${chips(r.bias)}</span><span class="text-xs text-slate-500">spread ${r.spread??'-'} | ${esc(r.status||'')}</span>
<div class="ml-auto flex gap-1"><button class="px-2.5 py-1 text-xs rounded ${S.xtf==='M5'?'bg-slate-600 text-white':'bg-slate-800'}" data-xtf="M5">M5</button><button class="px-2.5 py-1 text-xs rounded ${S.xtf==='M15'?'bg-slate-600 text-white':'bg-slate-800'}" data-xtf="M15">M15</button></div></div>
<div id="chart" class="card" style="height:380px"></div><div class="grid md:grid-cols-2 gap-3 mt-3"><div><h3 class="mb-2 text-sm text-slate-400">Active gold setups</h3>${sigTable(g.signals)}</div><div class="card p-3 text-xs"><h3 class="mb-2 text-sm text-slate-400">Why no trade / status</h3>${esc((r.reasons||[]).join(' | ')||'-')}<h3 class="mt-3 mb-1 text-sm text-slate-400">Reference levels</h3>${esc(JSON.stringify((g.levels||{}).previous||{}))}</div></div>`;
$('#view').querySelectorAll('[data-xtf]').forEach(b=>b.onclick=()=>{S.xtf=b.dataset.xtf;go()});
const cs=await api('/api/candles/'+encodeURIComponent(g.symbol)+'/'+encodeURIComponent(S.xtf));if(seq!==S.renderSeq)return;
destroyChart();const el=$('#chart');if(!window.LightweightCharts){el.innerHTML='<div class="p-6 text-xs text-amber-400">Chart library failed to load (check internet connection).</div>';return}
if(!cs.length){el.innerHTML='<div class="p-6 text-xs text-slate-500">No closed candles available yet.</div>';return}
S.chart=LightweightCharts.createChart(el,{width:el.clientWidth,height:380,layout:{background:{color:'#161920'},textColor:'#cbd5e1'},grid:{vertLines:{color:'#1e232d'},horzLines:{color:'#1e232d'}},timeScale:{timeVisible:true}});
const ser=S.chart.addCandlestickSeries({upColor:'#22c55e',downColor:'#ef4444',borderVisible:false,wickUpColor:'#22c55e',wickDownColor:'#ef4444'});ser.setData(cs);
Object.entries((g.levels||{}).previous||{}).forEach(([k,v])=>ser.createPriceLine({price:v,color:'#8b95a5',lineStyle:2,title:k}));
const z=((g.levels||{}).tf||{})[r.exec_tf||'M5'];(z?z.zones:[]).slice(-4).forEach(q=>{[q.low,q.high].forEach(p=>ser.createPriceLine({price:p,color:q.direction==='bullish'?'#22c55e':'#ef4444',lineStyle:1,lineWidth:1,title:q.kind}))});
S.chart.timeScale().fitContent();S.ro=new ResizeObserver(()=>{if(S.chart&&el.clientWidth>0)S.chart.applyOptions({width:el.clientWidth})});S.ro.observe(el)},
async history(seq){const [rows,o]=await Promise.all([api('/api/signals?history=true'),api('/api/overview')]);if(seq!==S.renderSeq)return;const tb=(t,d)=>`<div class="card p-3 overflow-x-auto"><h3 class="text-sm text-slate-400 mb-2">${t}</h3><table class="w-full text-xs"><thead><tr><th>Name<th>Trades<th>Win rate<th>PF<th>Expectancy R</tr></thead><tbody>${Object.entries(d).map(([k,m])=>`<tr><td>${esc(k)}<td>${m.trades}<td>${pc(m.win_rate)}<td>${m.profit_factor==null?'-':fx(m.profit_factor)}<td>${fx(m.expectancy_r)}</tr>`).join('')||'<tr><td colspan="5" class="text-slate-500 p-2">No closed signals</td></tr>'}</tbody></table></div>`;
$('#view').innerHTML=`<div class="grid md:grid-cols-2 gap-3 mb-3">${tb('By pair',o.stats.by_symbol)}${tb('By strategy',o.stats.by_strategy)}</div>${sigTable(rows)}`},
async backtest(seq){const rows=await api('/api/scanner');if(seq!==S.renderSeq)return;const syms=rows.map(r=>r.symbol);const opts=syms.map(s=>`<option value="${esc(s)}">${esc(s)}</option>`).join('')||'<option value="XAUUSD">XAUUSD</option>';
$('#view').innerHTML=`<div class="grid lg:grid-cols-2 gap-4"><div class="card p-4 space-y-3"><h2 class="text-sm font-semibold">Run Historical Backtest</h2><div class="grid grid-cols-3 gap-2"><label class="text-xs">Symbol<select id="btsym" class="w-full bg-slate-900 border border-slate-700 rounded p-1.5 mt-1">${opts}</select></label><label class="text-xs">Bars (500-50000)<input id="btbars" type="number" value="5000" min="500" max="50000" class="w-full bg-slate-900 border border-slate-700 rounded p-1.5 mt-1"></label><label class="text-xs">Step (1-1000)<input id="btstep" type="number" value="3" min="1" max="1000" class="w-full bg-slate-900 border border-slate-700 rounded p-1.5 mt-1"></label></div><button id="btrun" class="px-3 py-1.5 text-xs bg-emerald-700 hover:bg-emerald-600 rounded">Run backtest</button><pre id="btout" class="text-xs text-slate-300 max-h-96 overflow-auto bg-slate-950 p-3 rounded border border-slate-800">Select a scanned symbol to replay closed candles using the live signal engine.</pre></div>
<div class="card p-4 space-y-3"><h2 class="text-sm font-semibold">Position Size Calculator</h2><div class="grid grid-cols-3 gap-2"><label class="text-xs">Symbol<select id="rsym" class="w-full bg-slate-900 border border-slate-700 rounded p-1.5 mt-1">${opts}</select></label><label class="text-xs">Entry<input id="rentry" type="number" step="any" class="w-full bg-slate-900 border border-slate-700 rounded p-1.5 mt-1" placeholder="2000.00"></label><label class="text-xs">Stop Loss<input id="rsl" type="number" step="any" class="w-full bg-slate-900 border border-slate-700 rounded p-1.5 mt-1" placeholder="1995.00"></label></div><button id="rcalc" class="px-3 py-1.5 text-xs bg-emerald-700 hover:bg-emerald-600 rounded">Calculate lots</button><pre id="rout" class="text-xs text-slate-300 bg-slate-950 p-3 rounded border border-slate-800">Enter symbol, entry price, and stop loss to compute broker-spec lots.</pre></div></div>`;
$('#btrun').onclick=async()=>{$('#btout').textContent='Running...';try{const res=await api('/api/backtest',{method:'POST',body:JSON.stringify({symbol:$('#btsym').value,bars:parseInt($('#btbars').value,10),step:parseInt($('#btstep').value,10)})});$('#btout').textContent=JSON.stringify(res,null,2)}catch(e){$('#btout').textContent='Error: '+e.message}};
$('#rcalc').onclick=async()=>{try{const q=new URLSearchParams({symbol:$('#rsym').value,entry:$('#rentry').value,sl:$('#rsl').value});const res=await api('/api/risk/size?'+q.toString());$('#rout').textContent=JSON.stringify(res,null,2)}catch(e){$('#rout').textContent='Error: '+e.message}}},
async settings(seq){const s=await api('/api/settings');if(seq!==S.renderSeq)return;S.settings=s;const n=(k,l,st='any')=>`<label class="block text-xs">${l}<input data-k="${k}" type="number" step="${st}" value="${s[k]}" class="block bg-slate-900 border border-slate-700 p-1.5 rounded w-full mt-1"></label>`;
const cb=(grp,k)=>`<label class="mr-3 text-sm inline-flex items-center gap-1"><input type="checkbox" data-g="${grp}" data-k="${k}" ${s[grp][k]?'checked':''}> ${esc(k)}</label>`;
$('#view').innerHTML=`<div class="card p-5 max-w-3xl space-y-4"><div class="grid grid-cols-2 md:grid-cols-4 gap-3">${n('balance','Account balance')}${n('risk_pct','Risk % per trade (max 5)')}${n('max_daily_risk_pct','Max daily risk %')}${n('min_rr','Minimum risk:reward')}${n('min_confidence','Confidence threshold')}${n('max_correlated','Max correlated exposure')}${n('conflict_penalty','HTF conflict penalty')}${n('min_confirmations','Min confirmations (1-6)')}${n('news_pre_min','News mins before')}${n('news_post_min','News mins after')}${n('expiry_bars','Expiry bars')}${n('max_hold_bars','Max hold bars')}${n('max_symbols','Max symbols')}
<label class="block text-xs">Calendar unavailable<select id="newsunavail" class="block bg-slate-900 border border-slate-700 p-1.5 rounded w-full mt-1"><option value="warn" ${s.news_unavailable==='warn'?'selected':''}>warn</option><option value="block" ${s.news_unavailable==='block'?'selected':''}>block</option></select></label></div>
<div><b class="text-sm block mb-1">Sessions (UTC)</b>${['asia','london','new_york'].map(x=>`<label class="mr-3 text-sm"><input type="checkbox" data-sess="${x}" ${s.sessions.includes(x)?'checked':''}> ${x}</label>`).join('')}</div>
<div><b class="text-sm block mb-1">Instrument filters</b>${Object.keys(s.filters).map(k=>cb('filters',k)).join('')}</div><div><b class="text-sm block mb-1">Notifications</b>${Object.keys(s.notify).map(k=>cb('notify',k)).join('')}<span class="text-xs text-slate-500 block mt-1">Telegram token/chat id and MT5 credentials stay in backend environment variables.</span></div>
<div><b class="text-sm block mb-1">Strategies</b><div class="flex flex-wrap gap-y-1">${Object.keys(s.strategies_enabled).map(k=>cb('strategies_enabled',k)).join('')}</div></div><div class="grid grid-cols-2 md:grid-cols-4 gap-3"><b class="col-span-2 md:col-span-4 text-sm">Strategy parameters</b>${Object.keys(s.strategy_params).map(k=>`<label class="block text-xs">${esc(k)}<input data-sp="${k}" type="number" step="any" value="${s.strategy_params[k]}" class="block bg-slate-900 border border-slate-700 p-1.5 rounded w-full mt-1"></label>`).join('')}</div><div class="flex items-center gap-3"><button id="save" class="px-4 py-1.5 rounded bg-emerald-700 hover:bg-emerald-600 text-sm">Save settings</button> <span id="msg" class="text-xs"></span></div></div>`;
$('#save').onclick=async()=>{const p={news_unavailable:$('#newsunavail').value};let bad=null;document.querySelectorAll('input[type=number][data-k]').forEach(i=>{const v=parseFloat(i.value);if(Number.isNaN(v))bad=i.dataset.k;p[i.dataset.k]=v});p.strategy_params={};document.querySelectorAll('input[data-sp]').forEach(i=>{const v=parseFloat(i.value);if(Number.isNaN(v))bad='strategy_params.'+i.dataset.sp;p.strategy_params[i.dataset.sp]=v});if(bad){$('#msg').textContent='Invalid number: '+bad;return}['filters','notify','strategies_enabled'].forEach(g=>{p[g]={};document.querySelectorAll(`input[data-g=${g}]`).forEach(i=>p[g][i.dataset.k]=i.checked)});p.sessions=[...document.querySelectorAll('input[data-sess]')].filter(i=>i.checked).map(i=>i.dataset.sess);
try{await api('/api/settings',{method:'PUT',body:JSON.stringify(p)});$('#msg').textContent='Saved'}catch(e){$('#msg').textContent='Rejected: '+e.message}}}};
async function go(){const seq=++S.renderSeq;if(S.page!=='xauusd')destroyChart();document.querySelectorAll('#nav a').forEach(a=>a.classList.toggle('on',a.dataset.p===S.page));try{await (V[S.page]||V.overview)(seq)}catch(e){if(seq===S.renderSeq)$('#view').innerHTML='<p class="text-red-400 text-sm">'+esc(e.message)+'</p>'}}
window.onhashchange=()=>{S.page=(location.hash||'#overview').slice(1);go()};
function connect(){if(!S.key)return;if(S.wsTimer){clearTimeout(S.wsTimer);S.wsTimer=null}if(S.ws){try{S.ws.close()}catch{}}
const ws=new WebSocket((location.protocol==='https:'?'wss':'ws')+'://'+location.host+'/ws?key='+encodeURIComponent(S.key));S.ws=ws;
ws.onopen=()=>{S.wsRetry=0;$('#wsstat').textContent='Stream: connected'};
ws.onmessage=ev=>{const m=JSON.parse(ev.data);if(m.type==='connection')setConn(m);
if(m.type==='signal'){const s=m.signal;playChime();showToast(`${s.direction.toUpperCase()} ${s.symbol} (${s.timeframe})`,`Entry ${s.entry} · SL ${s.sl} · TP1 ${s.tp1} · Score ${fx(s.confidence,0)}`,s.direction==='buy'?'border-emerald-700/80':'border-red-700/80',s.id);if(window.Notification&&Notification.permission==='granted'&&(!S.settings||S.settings.notify.browser))new Notification(`${s.direction.toUpperCase()} ${s.symbol}`,{body:`Entry ${s.entry} SL ${s.sl} TP1 ${s.tp1}`});if(['signals','overview'].includes(S.page))go()}
if(m.type==='status'){showToast(`${m.symbol}: ${m.status}`,m.note,'border-slate-700',m.id);if(window.Notification&&Notification.permission==='granted')new Notification(`${m.symbol}: ${m.status}`,{body:m.note});if(['signals','history','overview'].includes(S.page))go()}
if(m.type==='scanner'&&S.page==='scanner')go()};
ws.onclose=ev=>{if(ev.code===4401){$('#wsstat').textContent='Stream: auth failed';return}const wait=Math.min(30000,1500*Math.pow(2,S.wsRetry++));$('#wsstat').textContent='Stream: reconnecting in '+Math.round(wait/1000)+'s';S.wsTimer=setTimeout(connect,wait)}}
if(!S.key)askKey();else{api('/api/status').then(setConn).catch(()=>{});go();connect();setInterval(()=>{if(S.key)api('/api/status').then(setConn).catch(()=>{});if(S.page==='xauusd'&&S.key)go()},20000)}
</script></body></html>"""


# =====================================================================
# ENTRY POINT (double-click friendly)
# =====================================================================
def prepare(base: Path) -> tuple[Config, bool]:
    """Create .env with a random access key on first run, then load configuration. Returns (cfg, created)."""
    env_path, created = base / ".env", False
    if not env_path.exists() and not os.environ.get("API_KEY"):
        env_path.write_text(
            "# APEX FX Intelligence - created on first run. Keep this file private.\n"
            f"API_KEY={secrets.token_urlsafe(24)}\n"
            "APEX_ENV=production\n"
            "# Broker server time minus UTC in hours (e.g. 2 or 3). Recommended; otherwise auto-detected while the market is open.\n"
            "# SERVER_UTC_OFFSET_HOURS=2\n"
            "# TELEGRAM_BOT_TOKEN=\n# TELEGRAM_CHAT_ID=\n# TELEGRAM_STARTUP_PING=1\n# CALENDAR_URL=\n"
            "# MT5_PATH=\n# MT5_LOGIN=\n# MT5_PASSWORD=\n# MT5_SERVER=\n"
            "# Set to 1 to show your MT5 balance/equity on the dashboard (off by default).\n# MT5_SHARE_ACCOUNT=0\n", encoding="utf-8")
        try:
            os.chmod(env_path, 0o600)
        except OSError:
            pass
        created = True
    load_dotenv(str(env_path))
    cfg = Config.from_env()
    if not os.environ.get("DB_PATH"):
        cfg.db_path = str(base / "apex.db")
    return cfg, created


def find_free_port(host: str, start: int, tries: int = 20) -> int:
    for p in range(start, start + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, p)); return p
            except OSError:
                continue
    raise RuntimeError(f"no free port in {start}-{start + tries - 1}")


def main(provider=None, open_browser: bool = True, serve: bool = True, base: Optional[Path] = None):
    logging.basicConfig(level=logging.INFO,
                        format='{"t":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}')
    base = base or Path(__file__).resolve().parent
    cfg, created = prepare(base)
    if not cfg.api_key and cfg.env != "dev":
        sys.exit("API_KEY is empty in .env. Add API_KEY=<long random secret> or delete .env to regenerate it.")
    if provider is None:
        provider = MT5Provider(cfg.mt5_path, cfg.mt5_login, cfg.mt5_password, cfg.mt5_server)
        try:
            ok = provider.connect()
        except RuntimeError as exc:
            sys.exit(str(exc))
        print("MetaTrader 5: connected." if ok else
              "MetaTrader 5 not detected yet. Open MT5 and log in; APEX will keep retrying and connect automatically.")
    db = Database(cfg.db_path)
    engine = Engine(cfg, provider, db, EconomicCalendar(cfg.calendar_url), Notifier(cfg.telegram_bot_token, cfg.telegram_chat_id))
    app = create_app(cfg, db, engine)
    if not serve:
        return app, engine, cfg, created
    cfg.port = find_free_port(cfg.host, cfg.port)
    url = f"http://{cfg.host}:{cfg.port}/"
    pf = engine.preflight()
    print(f"\nAPEX FX Intelligence is starting at {url}")
    print(f"  MT5 connected : {'YES' if pf['mt5_connected'] else 'NO (waiting to reconnect)'}")
    print(f"  UTC offset    : {pf['server_offset_hours'] if pf['server_offset_hours'] is not None else 'auto-detect on live tick'} ({pf['server_offset_source']})")
    print(f"  Active session: {pf['active_session_utc'] or 'OUTSIDE ' + str(pf['allowed_sessions'])}")
    if pf["telegram_configured"]:
        ping_enabled = os.environ.get("TELEGRAM_STARTUP_PING", "1").strip().lower() not in ("0", "false", "no")
        if ping_enabled:
            tg = engine.notifier.telegram_result("APEX FX started — live BUY/SELL Telegram alerts are active.")
            tg_line = "connected (startup ping sent)" if tg["sent"] else f"ERROR — {tg['error']}"
        else:
            tg_line = "configured (startup ping disabled)"
    else:
        tg_line = "off (optional in .env)"
    print(f"  Telegram      : {tg_line}")
    print("  Access key    : stored in .env next to this script." + (" (created now)" if created else ""))
    print("Close this window to stop APEX.\n")
    if open_browser:
        threading.Timer(2.0, lambda: webbrowser.open(f"{url}?k={cfg.api_key}")).start()
    import uvicorn
    uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="warning")


def run() -> None:
    """Script entry: show any failure in the console and wait, so a double-clicked window never vanishes."""
    try:
        main()
    except SystemExit as exc:
        if exc.code not in (None, 0):
            print("\nAPEX could not start:", exc.code)
            _pause()
        raise
    except KeyboardInterrupt:
        pass
    except Exception:
        import traceback
        traceback.print_exc()
        _pause("\nAPEX stopped because of the error above. Press Enter to close...")
        raise


# ======== ported Phase 3-5 tests ========

try:
    import pytest
except ImportError:      # the platform itself must run without pytest installed; tests need it
    import types
    pytest = types.SimpleNamespace(fixture=lambda *a, **k: (a[0] if (len(a) == 1 and callable(a[0])) else (lambda f: f)))
ind = sys.modules[__name__]

# ======== (ported tests) tests/test_phase3.py ========


class FakeProvider:  # test-only fixture; not importable from app code
    def __init__(self, connected=True, tick=None):
        self.connected, self._tick = connected, tick
    def is_connected(self): return self.connected
    def tick(self, s): return self._tick


def df(times, tf=300):
    return pd.DataFrame({"time": times, "open": 1.0, "high": 1.2, "low": 0.9, "close": 1.1,
                         "tick_volume": 1, "spread": 1})


def test_core_name_and_classify():
    assert core_name("m.XAUUSD.pro") == "XAUUSD"
    assert core_name("EURUSD.r") == "EURUSD"
    assert classify("XAUUSDm") == "gold"
    assert classify("XAGUSD") == "silver"
    assert classify("EURUSD") == "major"
    assert classify("EURGBP") == "minor"
    assert classify("USDTRY") == "exotic"
    assert classify("US30") == "index"


def test_find_symbol_prefers_exact_then_shortest():
    assert find_symbol(["XAUUSD.m", "XAUUSD"], "XAUUSD") == "XAUUSD"
    assert find_symbol(["XAUUSD.pro", "XAUUSD.proX"], "XAUUSD") == "XAUUSD.pro"
    assert find_symbol(["EURUSD"], "XAUUSD") is None


def test_closed_only_drops_forming_candle():
    d = df([0, 300, 600])
    assert list(closed_only(d, "M5", server_now=700)["time"]) == [0, 300]   # 600 closes at 900
    assert list(closed_only(d, "M5", server_now=900)["time"]) == [0, 300, 600]


def test_validate_detects_problems():
    assert validate(df([0, 300])) == []
    assert "duplicate timestamps" in validate(df([0, 0]))
    bad = df([0, 300]); bad.loc[0, "high"] = 0.5
    assert "inconsistent OHLC" in validate(bad)
    assert validate(df([])) == ["no candles"]


def test_candle_tracker_no_duplicates():
    t = CandleTracker()
    assert len(t.new_candles("X", "M5", df([0, 300]))) == 2
    assert len(t.new_candles("X", "M5", df([0, 300]))) == 0
    assert list(t.new_candles("X", "M5", df([0, 300, 600]))["time"]) == [600]
    assert len(t.new_candles("X", "M15", df([0, 300]))) == 2   # separate key


def test_connection_states():
    now = 1_000_000
    assert connection_state(FakeProvider(False), "X", 30, now) == ConnectionState.DISCONNECTED
    live = FakeProvider(True, Tick("X", 1.0, 1.1, now - 5))
    assert connection_state(live, "X", 30, now) == ConnectionState.LIVE
    stale = FakeProvider(True, Tick("X", 1.0, 1.1, now - 120))
    assert connection_state(stale, "X", 30, now) == ConnectionState.DATA_STALE
    assert connection_state(FakeProvider(True, None), "X", 30, now) == ConnectionState.DATA_STALE

# ======== (ported tests) tests/test_phase45.py ========


def mk(close, spread=0.1, step=300):
    close = np.asarray(close, float)
    return pd.DataFrame({"time": np.arange(len(close)) * step, "open": close, "high": close + spread,
                         "low": close - spread, "close": close, "tick_volume": 1, "spread": 1})


def zigzag(points, per=6):
    out = []
    for a, b in zip(points, points[1:]):
        out += list(np.linspace(a, b, per, endpoint=False))
    return out + [points[-1]]


# ---- reference (classic Wilder, SMA seed) ----
def ref_rsi(close, n=14):
    c = np.asarray(close, float); d = np.diff(c)
    g, l = np.clip(d, 0, None), np.clip(-d, 0, None)
    ag, al = g[:n].mean(), l[:n].mean()
    for i in range(n, len(d)):
        ag, al = (ag * (n - 1) + g[i]) / n, (al * (n - 1) + l[i]) / n
    return 100.0 if al == 0 else 100 - 100 / (1 + ag / al)


def ref_atr(df, n=14):
    h, l, c = df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy()
    tr = np.maximum.reduce([h[1:] - l[1:], abs(h[1:] - c[:-1]), abs(l[1:] - c[:-1])])
    a = tr[:n].mean()
    for x in tr[n:]:
        a = (a * (n - 1) + x) / n
    return a


@pytest.fixture
def rw():
    rng = np.random.default_rng(7)
    close = 100 + np.cumsum(rng.normal(0, 0.5, 600))
    df = mk(close)
    df["high"] = close + rng.uniform(0.05, 0.6, 600)
    df["low"] = close - rng.uniform(0.05, 0.6, 600)
    return df


def test_rsi_matches_reference_after_convergence(rw):
    assert ind.rsi(rw["close"]).iloc[-1] == pytest.approx(ref_rsi(rw["close"]), abs=0.01)


def test_atr_matches_reference_after_convergence(rw):
    assert ind.atr(rw).iloc[-1] == pytest.approx(ref_atr(rw), rel=1e-3)


def test_simple_known_values():
    flat = mk([10.0] * 60)
    assert ind.ema(flat["close"], 20).iloc[-1] == pytest.approx(10.0)
    assert ind.macd(flat["close"])["macd"].iloc[-1] == pytest.approx(0.0)
    assert ind.atr(flat).iloc[-1] == pytest.approx(0.2)          # high-low = 0.2 every bar
    up = mk(np.arange(100, 200, 1.0))
    assert ind.rsi(up["close"]).iloc[-1] == pytest.approx(100.0)
    a = ind.adx(up)
    assert a["adx"].iloc[-1] > 25 and a["plus_di"].iloc[-1] > a["minus_di"].iloc[-1]
    b = ind.bollinger(flat["close"])
    assert b["upper"].iloc[-1] == pytest.approx(10.0)


def test_indicators_have_no_lookahead(rw):
    full = ind.rsi(rw["close"]).iloc[299]
    cut = ind.rsi(rw["close"].iloc[:300]).iloc[299]
    assert full == pytest.approx(cut)
    assert ind.adx(rw)["adx"].iloc[299] == pytest.approx(ind.adx(rw.iloc[:300])["adx"].iloc[299])


def test_swings_and_sequence():
    df = mk(zigzag([10, 20, 14, 24, 17, 30, 12]))
    sw = find_swings(df, 2)
    assert [(s.kind, round(s.price - 0.1 if s.kind == "high" else s.price + 0.1)) for s in sw] == [
        ("high", 20), ("low", 14), ("high", 24), ("low", 17), ("high", 30)]
    assert all(s.confirmed_idx == s.idx + 2 for s in sw)
    assert swing_sequence(sw) == ["HH", "HL", "HH"]


def test_bos_then_choch():
    df = mk(zigzag([10, 20, 14, 24, 17, 30, 12]))
    ev, trend = structure_events(df, find_swings(df, 2))
    assert [(e.kind, e.direction) for e in ev] == [("BOS", "bullish"), ("BOS", "bullish"), ("CHoCH", "bearish")]
    assert trend == "bearish"
    assert ev[0].level == pytest.approx(20.1) and ev[2].level == pytest.approx(16.9)
    # each event fires on a bar whose close is beyond the level
    for e in ev:
        c = df["close"].iloc[e.idx]
        assert (c > e.level) if e.direction == "bullish" else (c < e.level)


def test_structure_has_no_lookahead():
    df = mk(zigzag([10, 20, 14, 24, 17, 30, 12]))
    full, _ = structure_events(df, find_swings(df, 2))
    cut_df = df.iloc[:full[1].idx + 1].reset_index(drop=True)
    cut, _ = structure_events(cut_df, find_swings(cut_df, 2))
    assert [(e.kind, e.idx) for e in cut] == [(e.kind, e.idx) for e in full[:2]]


def test_equal_highs_and_sweep():
    df = mk(zigzag([10, 20, 14, 20.02, 14, 16]))
    sw = find_swings(df, 2)
    eq = equal_levels(sw, "high", tolerance=0.05)
    assert len(eq) == 1 and abs(eq[0][0].price - eq[0][1].price) < 0.05
    # add a candle that wicks above the equal high but closes back below it
    last = df["close"].iloc[-1]
    extra = pd.DataFrame({"time": [df["time"].iloc[-1] + 300], "open": [last], "high": [21.0], "low": [last - .1],
                          "close": [19.0], "tick_volume": [1], "spread": [1]})
    df2 = pd.concat([df, extra], ignore_index=True)
    sweeps = liquidity_sweeps(df2, find_swings(df2, 2))
    assert any(s.direction == "bearish" and s.idx == len(df2) - 1 for s in sweeps)


def test_close_through_is_a_break_not_a_sweep():
    df = mk(zigzag([10, 20, 14, 16]))
    last = df["close"].iloc[-1]
    extra = pd.DataFrame({"time": [df["time"].iloc[-1] + 300], "open": [last], "high": [22.0], "low": [last],
                          "close": [21.5], "tick_volume": [1], "spread": [1]})
    df2 = pd.concat([df, extra], ignore_index=True)
    assert liquidity_sweeps(df2, find_swings(df2, 2)) == []


class _P:
    def __init__(self, tick, candles): self._t, self._c = tick, candles
    def tick(self, s): return self._t
    def candles(self, s, tf, n): return self._c


def test_marketdata_drops_forming_and_rejects_bad():
    df = mk([1, 2, 3])                                   # bars at 0,300,600
    md = MarketData(_P(Tick("X", 1, 1.1, 900), df))      # server now=900 -> bar 600 just closed
    assert len(md.closed_candles("X", "M5")) == 3
    md = MarketData(_P(Tick("X", 1, 1.1, 700), df))      # bar 600 still forming
    assert len(md.closed_candles("X", "M5")) == 2
    with pytest.raises(ValueError):
        MarketData(_P(None, df)).closed_candles("X", "M5")
    dup = pd.concat([df, df.iloc[[0]]], ignore_index=True)
    with pytest.raises(ValueError):
        MarketData(_P(Tick("X", 1, 1.1, 900), dup)).closed_candles("X", "M5")


def _prov(tick_time):
    class P:
        def is_connected(self): return True
        def tick(self, s): return Tick("X", 1, 1.1, tick_time)
    return P()


def test_server_offset_broker_behind_utc_false_stale():
    utc = 1_000_000.0
    t = int(utc - 18000 - 3)                              # broker UTC-5, tick 3s old
    off = estimate_server_offset(t, utc)
    assert off == -18000
    assert connection_state(_prov(t), "X", 30, utc) == ConnectionState.DATA_STALE            # wrong without fix
    assert connection_state(_prov(t), "X", 30, utc, server_offset=off) == ConnectionState.LIVE


def test_server_offset_broker_ahead_of_utc_false_live():
    utc = 1_000_000.0
    off = 7200                                            # broker UTC+2, offset learned earlier
    stale = int(utc + off - 120)                          # tick really is 120s old
    assert connection_state(_prov(stale), "X", 30, utc) == ConnectionState.LIVE              # wrong without fix
    assert connection_state(_prov(stale), "X", 30, utc, server_offset=off) == ConnectionState.DATA_STALE


# =====================================================================
# TESTS (run: pytest apex_fx.py -q). All market data below is SYNTHETIC test fixture data.
# =====================================================================


def _w(n, tfsec, last_open, end_price, drift, amp, period, w):
    i = np.arange(n)
    close = end_price - drift * (n - 1 - i) + amp * np.sin(2 * np.pi * (i - (n - 1)) / period)
    op = np.r_[close[0], close[:-1]]
    jit, jit2 = 1 + 0.6 * (((i * 7919) % 13) / 13), 1 + 0.6 * (((i * 104729) % 11) / 11)
    t = last_open - (n - 1 - i) * tfsec
    return pd.DataFrame({"time": t.astype(np.int64), "open": op, "high": np.maximum(op, close) + w * jit,
                         "low": np.minimum(op, close) - w * jit2, "close": close, "tick_volume": 1, "spread": 2})


_BASE_NOW = 1_700_000_000 - 1_700_000_000 % 86400 + 10 * 3600 + 900     # 10:15 UTC


def _scenario(direction="buy", server_now=_BASE_NOW):
    d = 1 if direction == "buy" else -1
    params = {"H4": (0.8, 6, 30, 0.5), "H1": (0.5, 4, 24, 0.3), "M30": (0.35, 3, 20, 0.2), "M15": (0.25, 2.2, 16, 0.15), "M5": (0.12, 1.2, 14, 0.08)}
    return {tf: _w(400, TF_SECONDS[tf], (server_now // TF_SECONDS[tf]) * TF_SECONDS[tf] - TF_SECONDS[tf] - (600 if tf == "M5" else 0),
                   2000.0, d * dr, am, per, wk) for tf, (dr, am, per, wk) in params.items()}


_GOLD = SymbolSpec("XAUUSD", 2, 0.01, 0.01, 1.0, 100.0, 0.01, 0.01)
_NEWS_OK = {"status": "OK", "blocked": None}


def _sweep_scenario(direction="buy", server_now=_BASE_NOW):
    """Trend on all TFs; M5 tail = pullback to last swing, liquidity sweep wick, confirming engulfing candle."""
    c = _scenario(direction, server_now)
    m5 = c["M5"]
    atr_v = analyze_tf(m5, "M5").ind_last["atr"]
    sg, kind = (1, "low") if direction == "buy" else (-1, "high")
    S = [s for s in find_swings(m5.iloc[-300:].reset_index(drop=True), 2) if s.kind == kind][-1].price
    last = float(m5["close"].iloc[-1])
    k = max(2, int(abs(last - S) / (0.8 * atr_v)) + 1)
    rows, prev = [], last
    for j, cl in enumerate(np.linspace(last, S + sg * 0.4 * atr_v, k + 1)[1:], 1):
        rows.append((prev, max(prev, cl) + 0.04, min(prev, cl) - 0.04, cl)); prev = cl
    oA, cA = S + sg * 0.4 * atr_v, S + sg * 0.1 * atr_v
    if direction == "buy":
        rows.append((oA, oA + 0.05, S - 0.6 * atr_v, cA)); oB, cB = cA - 0.02, oA + 0.3 * atr_v; rows.append((oB, cB + 0.05, oB - 0.05, cB))
    else:
        rows.append((oA, S + 0.6 * atr_v, oA - 0.05, cA)); oB, cB = cA + 0.02, oA - 0.3 * atr_v; rows.append((oB, oB + 0.05, cB - 0.05, cB))
    tail = pd.DataFrame(rows, columns=["open", "high", "low", "close"]); tail["tick_volume"] = 1; tail["spread"] = 2
    full = pd.concat([m5.drop(columns=["time"]), tail], ignore_index=True)
    last_open = (server_now // 300) * 300 - 300
    full.insert(0, "time", (last_open - (len(full) - 1 - np.arange(len(full))) * 300).astype(np.int64))
    c["M5"] = full
    return c


def _run(c, now=_BASE_NOW, spread=0.03, news=None, open_sigs=None, day=0.0, spec=_GOLD, **over):
    return analyze_symbol("XAUUSD", "gold", spec, c, spread, now, 0, merge_settings(DEFAULT_SETTINGS, over), news or _NEWS_OK, open_sigs or [], day)


# ---------- zones, levels, patterns ----------
def _ohlc(rows, t0=0, step=300):
    d = pd.DataFrame(rows, columns=["open", "high", "low", "close"])
    d.insert(0, "time", t0 + np.arange(len(d)) * step); d["tick_volume"] = 1; d["spread"] = 1
    return d


def test_patterns_each_detected():
    atr = 1.0
    def has(rows, name, direction, atr_i=atr):
        return (name, direction) in candle_patterns(_ohlc(rows), len(rows) - 1, atr_i)
    assert has([(10, 10.5, 9.5, 10), (10, 10.1, 8.9, 9), (8.9, 10.3, 8.8, 10.2)], "bullish_engulfing", "bullish")
    assert has([(10, 10.5, 9.5, 10), (10, 11.1, 9.9, 11), (11.2, 11.3, 9.0, 9.9)], "bearish_engulfing", "bearish")
    assert has([(10, 10.5, 9.5, 10)] * 2 + [(10, 10.1, 8, 10.05)], "pin_bar", "bullish")
    assert has([(10, 10.5, 9.5, 10)] * 2 + [(10, 12, 9.95, 9.98)], "pin_bar", "bearish")
    assert has([(10, 10.5, 9.5, 10), (10, 12, 8, 11), (10.5, 11, 9, 10.2)], "inside_bar", "neutral")
    assert has([(10, 10.5, 9.5, 10)] * 2 + [(10, 10.05, 8, 10.0)], "doji_rejection", "bullish")
    assert has([(12, 12.1, 9.9, 10), (9.9, 10.0, 9.7, 9.85), (9.9, 11.5, 9.85, 11.2)], "morning_star", "bullish")
    assert has([(10, 12.1, 9.9, 12), (12.1, 12.3, 12.0, 12.15), (12.1, 12.15, 9.5, 10.5)], "evening_star", "bearish")
    assert has([(10, 10.5, 9.5, 10)] * 2 + [(10, 12.05, 9.98, 12.0)], "momentum_candle", "bullish", atr_i=1.5)


def test_patterns_need_closed_context_and_no_false_positive():
    flat = _ohlc([(10, 10.2, 9.8, 10.05)] * 4)
    assert [p for p in candle_patterns(flat, 3, 1.0) if p[0] in ("bullish_engulfing", "bearish_engulfing", "morning_star", "evening_star")] == []
    assert candle_patterns(_ohlc([(10, 10.2, 9.8, 10)] * 2), 1, 1.0) == []      # needs i >= 2


def test_fvg_detection_and_status():
    atr_s = pd.Series([0.5] * 6)
    base = [(9.5, 10.0, 9.0, 9.8), (10, 12.0, 9.9, 11.9), (11.9, 12.5, 11.0, 12.4)]      # gap 10.0 -> 11.0
    z = find_fvgs(_ohlc(base + [(12.4, 12.6, 12.0, 12.5)] * 3), atr_s)
    assert len(z) == 1 and (z[0].direction, z[0].low, z[0].high, z[0].status) == ("bullish", 10.0, 11.0, "fresh")
    assert find_fvgs(_ohlc(base + [(12.4, 12.6, 10.5, 12.5)] * 3), atr_s)[0].status == "touched"
    assert find_fvgs(_ohlc(base + [(12.4, 12.6, 9.0, 9.5)] + [(9.5, 9.6, 9.4, 9.5)] * 2), atr_s)[0].status == "mitigated"
    assert find_fvgs(_ohlc([(10, 10.5, 9.5, 10)] * 6), atr_s) == []


def test_order_block_and_supply_demand_and_dealing_range():
    rows = [(10, 10.5, 9.8, 10.4), (10.4, 10.5, 9.4, 9.6), (9.6, 11.9, 9.5, 11.8), (11.8, 12.2, 11.7, 12.1), (12.1, 12.3, 11.0, 12.2)]
    df_ = _ohlc(rows)
    ev = StructureEvent("BOS", "bullish", 3, int(df_["time"].iloc[3]), 11.0, 0)
    ob = find_order_blocks(df_, [ev])
    assert len(ob) == 1 and (ob[0].low, ob[0].high, ob[0].status) == (9.4, 10.5, "fresh")
    sd = find_sd_zones(df_, pd.Series([1.0] * 5))
    assert any(z.direction == "bullish" and z.low == 9.4 for z in sd)
    sw = find_swings(mk(zigzag([10, 20, 14, 24, 17, 30, 12])), 2)
    pdr = premium_discount(mk(zigzag([10, 20, 14, 24, 17, 30, 12])), sw)
    assert pdr["position"] == "discount" and pdr["equilibrium"] == pytest.approx((pdr["high"] + pdr["low"]) / 2)
    assert premium_discount(mk([1, 2, 3]), []) is None


def test_previous_day_and_week_levels():
    n = 24 * 10
    h1 = pd.DataFrame({"time": 1699228800 + np.arange(n) * 3600, "open": 1.0, "high": 1.0 + np.arange(n) * 0.01,
                       "low": 0.5, "close": 1.0, "tick_volume": 1, "spread": 1})
    h1.loc[30, "high"], h1.loc[200, "low"] = 9.0, 0.1                     # Nov 7 (prior week); Nov 14 (prior day when last is Nov 15)
    p = previous_levels(h1)
    last_day_start = (h1["time"].iloc[-1] // 86400) * 86400
    prior = h1[(h1["time"] >= last_day_start - 86400) & (h1["time"] < last_day_start)]
    assert p["PDH"] == prior["high"].max() and p["PDL"] == prior["low"].min()
    assert p["PWH"] == 9.0 and p["PWL"] == 0.5
    assert previous_levels(h1.iloc[:10]) == {} or "PDH" not in previous_levels(h1.iloc[:10])


# ---------- analysis + signal generation ----------
def test_timeframe_bias_bullish_and_bearish():
    for direction, want in (("buy", "bullish"), ("sell", "bearish")):
        c = _scenario(direction)
        assert all(analyze_tf(c[tf], tf).bias == want for tf in TIMEFRAMES)
    with pytest.raises(ValueError):
        analyze_tf(_scenario()["H4"].tail(100), "H4")


def test_min_rr_gate_blocks_poor_reward_to_risk():
    r = _run(_sweep_scenario())
    assert r.signal is None and any("RR" in x and "< 1.5" in x for x in r.no_trade)


@pytest.fixture(scope="module")
def buy_sig():
    r = _run(_sweep_scenario("buy"), min_rr=0.9)
    assert r.signal is not None, r.no_trade
    return r.signal


def test_signal_has_all_required_fields(buy_sig):
    s = buy_sig
    for k in ("symbol", "direction", "entry", "sl", "tp1", "tp2", "tp3", "rr", "timeframe", "strategy", "confidence", "supporting",
              "contradicting", "created_ts", "invalidation", "status", "quick", "professional"):
        assert s[k] not in (None, ""), k
    assert (s["symbol"], s["direction"], s["timeframe"], s["status"]) == ("XAUUSD", "buy", "M5", "WAITING")
    assert s["sl"] < s["entry"] < s["tp1"] < s["tp2"] < s["tp3"]
    assert s["rr"] == pytest.approx((s["tp1"] - s["entry"]) / (s["entry"] - s["sl"]))
    assert 0 <= s["confidence"] <= 100 and verify_signal(s) == []


def test_sell_signal_mirrors():
    r = _run(_sweep_scenario("sell"), min_rr=0.9)
    s = r.signal
    assert s and s["direction"] == "sell" and s["sl"] > s["entry"] > s["tp1"] > s["tp2"] > s["tp3"] and verify_signal(s) == []


def test_explanation_structure_and_traceability(buy_sig):
    q, p = buy_sig["quick"], buy_sig["professional"]
    assert q.startswith("WHY THIS SIGNAL? (QUICK ANALYSIS)") and p.startswith("WHY THIS SIGNAL? (PROFESSIONAL ANALYSIS)")
    for h in ("1. HIGHER-TIMEFRAME", "2. MARKET STRUCTURE", "3. LIQUIDITY", "4. SUPPLY", "5. CANDLESTICK", "6. INDICATORS", "7. ENTRY",
              "8. STOP LOSS", "9. MULTI-TIMEFRAME", "10. INVALIDATION", "CONFIRMATION SCORE"):
        assert h in p, h
    ev = buy_sig["evidence"]
    for tf in TIMEFRAMES:                                  # every TF line carries the exact candle timestamp from evidence
        assert f"{tf} [{fmt_t(ev['timeframes'][tf]['last_closed']['time'])}]" in p
    assert "NOT a probability" in q and "Calendar: OK" in p
    # evidence record completeness
    for k in ("timeframes", "strategy", "factors", "failed_confirmations", "calculations", "contradictions"):
        assert k in ev
    assert {"open", "high", "low", "close", "time"} <= set(ev["timeframes"]["M5"]["last_closed"])
    assert {"ema20", "rsi", "macd_hist", "adx", "atr"} <= set(ev["timeframes"]["M5"]["indicators"])


def test_explanation_numbers_come_from_evidence(buy_sig):
    px_re = re.findall(r"\b\d{4}\.\d{2}\b", buy_sig["professional"])
    allowed = set()
    def walk(o):
        if isinstance(o, dict): [walk(v) for v in o.values()]
        elif isinstance(o, list): [walk(v) for v in o]
        elif isinstance(o, float): allowed.add(f"{o:.2f}")
    walk(buy_sig["evidence"]); allowed |= {f"{buy_sig[k]:.2f}" for k in ("entry", "sl", "tp1", "tp2", "tp3")}
    assert px_re and all(x in allowed for x in px_re), [x for x in px_re if x not in allowed]


def test_verify_signal_rejects_tampering(buy_sig):
    import copy
    bad = copy.deepcopy(buy_sig); bad["sl"] = bad["entry"] + 1
    assert verify_signal(bad)
    bad = copy.deepcopy(buy_sig); bad["tp2"] = bad["tp1"] - 0.1
    assert verify_signal(bad)
    bad = copy.deepcopy(buy_sig); bad["created_ts"] = bad["evidence"]["timeframes"]["H4"]["last_closed"]["time"] + 10
    assert any("not closed" in p for p in verify_signal(bad))
    bad = copy.deepcopy(buy_sig); bad["rr"] = 5.0
    assert any("risk-to-reward" in p for p in verify_signal(bad))
    bad = copy.deepcopy(buy_sig); bad["evidence"]["calculations"]["sl"] += 1
    assert any("differ" in p for p in verify_signal(bad))


def test_gates_session_spread_volatility_news():
    c = _sweep_scenario()
    assert any("outside allowed sessions" in x for x in _run(c, now=_BASE_NOW - 10 * 3600, min_rr=0.9).no_trade)
    assert any("spread" in x for x in _run(c, spread=5.0, min_rr=0.9).no_trade)
    r = _run(c, news={"status": "OK", "blocked": "high-impact USD 'CPI'"}, min_rr=0.9)
    assert r.signal is None and any("news filter" in x for x in r.no_trade)
    r = _run(c, news={"status": "UNAVAILABLE", "blocked": None}, news_unavailable="block", min_rr=0.9)
    assert r.signal is None and any("calendar unavailable" in x for x in r.no_trade)
    r = _run(c, news={"status": "UNAVAILABLE", "blocked": None}, min_rr=0.9)        # warn policy: signal, flagged clearly
    assert r.signal and any("calendar unavailable" in x for x in r.signal["contradicting"]) and "Calendar: UNAVAILABLE" in r.signal["professional"]
    vol = _sweep_scenario(); d_ = vol["M5"]; d_.loc[d_.index[-20:-1], "high"] += 4.0; d_.loc[d_.index[-20:-1], "low"] -= 4.0
    assert any("volatility" in x for x in _run(vol, min_rr=0.9).no_trade)


def test_threshold_and_confirmations_gates():
    c = _sweep_scenario()
    r = _run(c, min_rr=0.9, min_confidence=99.0)
    assert r.signal is None and r.scanner["status"] == "SETUP BELOW THRESHOLD" and any("required" in x for x in r.no_trade)
    r = _run(c, min_rr=0.9, min_confirmations=6)
    assert r.signal is None and any("independent confirmations" in x for x in r.no_trade)


def test_htf_conflict_raises_required_confidence():
    c = _sweep_scenario(); opp = _scenario("sell")
    c["H4"], c["H1"] = opp["H4"], opp["H1"]
    r = _run(c, min_rr=0.9)
    assert r.signal is None or r.signal["evidence"]["threshold"] >= 65 + 16
    if r.signal:
        assert any("H4 bias is bearish" in x for x in r.signal["contradicting"])


def test_no_candidate_returns_no_trade():
    r = _run(_scenario("buy"), min_rr=0.9)
    assert r.signal is None and r.scanner["status"] == "NO TRADE" and r.no_trade


def test_insufficient_data_is_data_error():
    c = _sweep_scenario(); c["H4"] = c["H4"].tail(50)
    r = _run(c)
    assert r.signal is None and r.scanner["status"] == "DATA ERROR"


# ---------- risk ----------
def test_position_size_math_and_minimum_lot():
    st = merge_settings(DEFAULT_SETTINGS, {"balance": 10000, "risk_pct": 0.5})
    p = position_size(st, _GOLD, 2000.0, 1999.0)       # $50 risk / ($1.00 dist -> 100 ticks x $1 = $100 per lot) = 0.50 lots
    assert p["lots"] == 0.5 and p["risk_amount"] == 50.0
    assert position_size(st, _GOLD, 2000.0, 1998.70)["lots"] == 0.38                 # 0.3846 rounded DOWN to the lot step
    tiny = position_size(merge_settings(DEFAULT_SETTINGS, {"balance": 100, "risk_pct": 0.5}), _GOLD, 2000.0, 1990.0)
    assert tiny["lots"] == 0.0 and "minimum lot" in tiny["note"]
    assert position_size(st, SymbolSpec("X", 2, .01, 0.0, 1, 1, .01, .01), 1, 0.5)["lots"] == 0.0


def test_risk_rules_block_signal():
    c = _sweep_scenario()
    assert any("daily risk cap" in x for x in _run(c, min_rr=0.9, day=1.9).no_trade)
    open_ = [{"symbol": "EURUSD", "direction": "buy"}, {"symbol": "GBPUSD", "direction": "buy"}]   # USD exposure -2 already
    r = _run(c, min_rr=0.9, open_sigs=open_)
    assert r.signal is None and any("correlated exposure on USD" in x for x in r.no_trade)
    r = _run(c, min_rr=0.9, open_sigs=[{"symbol": "XAUUSD", "direction": "buy"}])
    assert r.signal is None and any("duplicate" in x for x in r.no_trade)
    r = _run(c, min_rr=0.9, balance=50.0)
    assert r.signal is None and r.scanner["status"] == "BLOCKED BY RISK RULES"


# ---------- lifecycle ----------
def _lsig(direction="buy", **kw):
    s = {"direction": direction, "timeframe": "M5", "entry": 100.0, "sl": 99.0 if direction == "buy" else 101.0,
         "tp1": 101.0 if direction == "buy" else 99.0, "tp2": 102.0 if direction == "buy" else 98.0,
         "tp3": 103.0 if direction == "buy" else 97.0, "status": "WAITING", "tp_hits": 0, "entry_ts": None, "expires_ts": 10_000_000}
    s.update(kw); return s


def _bars(rows, t0=1000):
    return _ohlc(rows, t0=t0)


_ST = merge_settings(DEFAULT_SETTINGS, {})


def test_lifecycle_full_win_outcome():
    up, ev = advance(_lsig(), _bars([(100, 100.5, 99.9, 100.2), (100.2, 101.2, 100.1, 101), (101, 102.1, 100.9, 102), (102, 103.1, 101.9, 103)]), _ST)
    assert [e[1] for e in ev] == ["ENTRY TRIGGERED", "TP1 HIT", "TP2 HIT", "TP3 HIT"]
    assert up["status"] == "TP3 HIT" and up["outcome_r"] == pytest.approx((1 + 2 + 3) / 3) and up["tp_hits"] == 3 and up["closed_ts"]


def test_lifecycle_stop_after_tp1_and_conservative_same_candle():
    up, ev = advance(_lsig(), _bars([(100, 100.4, 99.9, 100.2), (100.2, 101.3, 100.1, 101), (101, 101.2, 98.9, 99)]), _ST)
    assert up["status"] == "STOP LOSS HIT" and up["tp_hits"] == 1 and up["outcome_r"] == pytest.approx((1 - 2) / 3)
    up, _ = advance(_lsig(), _bars([(100, 101.2, 98.9, 100)]), _ST)                         # entry+SL+TP1 in one candle -> stop first
    assert up["status"] == "STOP LOSS HIT" and up["tp_hits"] == 0 and up["outcome_r"] == -1.0


def test_lifecycle_invalidated_expired_and_sell():
    up, ev = advance(_lsig(), _bars([(100.6, 101.5, 100.5, 101.4)]), _ST)                  # TP1 reached without ever filling entry
    assert up["status"] == "INVALIDATED" and "outcome_r" not in up and "target reached" in ev[-1][3]
    up, _ = advance(_lsig(), _bars([(98.2, 98.6, 97.9, 98.0)]), _ST)                       # stop level breached before fill
    assert up["status"] == "INVALIDATED"
    up, _ = advance(_lsig(expires_ts=1300), _bars([(100.3, 100.4, 100.2, 100.3)]), _ST)
    assert up["status"] == "EXPIRED" and "outcome_r" not in up
    up, ev = advance(_lsig("sell"), _bars([(100, 100.2, 99.8, 99.9), (99.9, 100.0, 98.9, 99.0), (99, 99.1, 97.9, 98), (98, 98.1, 96.9, 97)]), _ST)
    assert up["status"] == "TP3 HIT" and up["outcome_r"] == pytest.approx(2.0)


def test_lifecycle_max_hold_marks_to_market_and_is_incremental():
    st = merge_settings(DEFAULT_SETTINGS, {"max_hold_bars": 2})
    up, _ = advance(_lsig(), _bars([(100, 100.3, 99.9, 100.1), (100.1, 100.6, 100.0, 100.5), (100.5, 100.7, 100.2, 100.5), (100.5, 100.6, 100.3, 100.5)]), st)
    assert up["status"] == "EXPIRED" and up["outcome_r"] == pytest.approx(-1 * 0 + (3 * 0.5) / 3)   # 3 thirds at +0.5R MTM
    bars = _bars([(100, 100.5, 99.9, 100.2), (100.2, 101.2, 100.1, 101), (101, 102.1, 100.9, 102)])
    a, _ = advance(_lsig(), bars.iloc[:2], _ST)
    b, _ = advance({**_lsig(), **a}, bars.iloc[2:], _ST)                                    # feeding candles in two batches == one batch
    assert b["status"] == "TP2 HIT" and b["tp_hits"] == 2 and b["last_check_ts"] == int(bars["time"].iloc[-1])


# ---------- database ----------
def test_database_persistence_dedup_and_settings(buy_sig, tmp_path):
    p = str(tmp_path / "a.db")
    db = Database(p)
    assert db.save_signal(buy_sig) is True and db.save_signal({**buy_sig, "id": "other"}) is False      # same dedup_key
    db.set_settings({"risk_pct": 1.0, "filters": {"exotic": True}})
    db.apply_update(buy_sig["id"], {"status": "ENTRY TRIGGERED", "entry_ts": 5}, [(6, "ENTRY TRIGGERED", 1.0, "x")])
    db2 = Database(p)                                                                                  # "restart"
    got = db2.get_signal(buy_sig["id"])
    assert got["status"] == "ENTRY TRIGGERED" and got["quick"] == buy_sig["quick"] and got["invalidation"] == buy_sig["invalidation"]
    assert db2.get_evidence(buy_sig["id"])["strategy"]["name"] == buy_sig["strategy"]
    assert [e["status"] for e in db2.events(buy_sig["id"])] == ["WAITING", "ENTRY TRIGGERED"]
    st = db2.get_settings()
    assert st["risk_pct"] == 1.0 and st["filters"]["exotic"] is True and st["filters"]["major"] is True and len(db2.open_signals()) == 1
    assert db2.day_risk_pct(0) == pytest.approx(buy_sig["risk"]["risk_pct_actual"])
    db2.meta_set("server_offset", 7200); assert db2.meta_get("server_offset") == 7200


# ---------- calendar & notifications ----------
_FEED = [{"title": "CPI", "country": "USD", "date": "2023-11-14T08:30:00-05:00", "impact": "High"},
         {"title": "Minor", "country": "USD", "date": "2023-11-14T09:00:00-05:00", "impact": "Low"},
         {"title": "BoE", "country": "GBP", "date": "2023-11-14T12:00:00+00:00", "impact": "High"}, {"title": "bad"}]


def test_calendar_parse_block_and_unavailable():
    cal = EconomicCalendar("http://x", fetcher=lambda u: _FEED)
    assert cal.refresh(now=0) == "OK" and len(cal.events) == 3
    t = int(datetime(2023, 11, 14, 13, 30, tzinfo=timezone.utc).timestamp())      # CPI = 13:30 UTC
    assert "CPI" in cal.blocked("XAUUSD", t - 20 * 60, 30, 15) and cal.blocked("XAUUSD", t - 40 * 60, 30, 15) is None
    assert cal.blocked("XAUUSD", t + 10 * 60, 30, 15) and cal.blocked("XAUUSD", t + 20 * 60, 30, 15) is None
    assert cal.blocked("EURGBP", int(datetime(2023, 11, 14, 11, 50, tzinfo=timezone.utc).timestamp()), 30, 15)
    assert cal.blocked("EURJPY", t, 30, 15) is None                                   # unaffected currencies
    def boom(u): raise OSError("network down")
    bad = EconomicCalendar("http://x", fetcher=boom)
    assert bad.refresh() == "UNAVAILABLE" and "network down" in bad.error and bad.blocked("XAUUSD", t, 30, 15) is None


def test_notifier_requests_and_failure_safety():
    import httpx
    seen = []
    def handler(req):
        seen.append(req); return httpx.Response(200, json={"ok": True})
    n = Notifier("TOKEN123", "42", httpx.Client(transport=httpx.MockTransport(handler)))
    assert n.telegram("hello") is True
    assert str(seen[0].url) == "https://api.telegram.org/botTOKEN123/sendMessage" and json.loads(seen[0].content) == {"chat_id": "42", "text": "hello"}
    assert Notifier("", "").telegram("x") is False
    fail = Notifier("T", "1", httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))))
    assert fail.telegram("x") is False
    def raiser(r): raise httpx.ConnectError("no network")
    assert Notifier("T", "1", httpx.Client(transport=httpx.MockTransport(raiser))).telegram("x") is False
    s = {"symbol": "XAUUSD", "direction": "buy", "timeframe": "M5", "strategy": "s", "entry": 1, "sl": 0, "tp1": 2, "tp2": 3, "tp3": 4, "rr": 1.5, "confidence": 80}
    assert "NEW SIGNAL XAUUSD BUY" in Notifier.signal_text(s) and "not a win probability" in Notifier.signal_text(s)


def test_server_offset_detection():
    now = 1_700_000_000.0
    assert detect_server_offset([int(now + 7200 - 3), int(now + 7200 - 8)], now) == 7200
    assert detect_server_offset([int(now - 18000 - 2)], now) == -18000
    assert detect_server_offset([int(now + 7200 - 4000), int(now + 7200 - 9000)], now) is None     # stale ticks (market closed)
    assert detect_server_offset([int(now + 7200 - 3), int(now + 10800 - 3)], now) is None           # disagreeing symbols
    assert detect_server_offset([], now) is None


# ---------- live engine against a fake provider ----------
class _EngProvider:
    def __init__(self, candles, now):
        self.c, self.now, self.connected, self.fail_connect = candles, now, True, False
    def connect(self): self.connected = not self.fail_connect; return self.connected
    def shutdown(self): pass
    def is_connected(self): return self.connected
    def symbols(self): return ["XAUUSD", "EURUSD"] if "EURUSD" in self.c else ["XAUUSD"]
    def symbol_spec(self, s): return _GOLD
    def tick(self, s):
        px_ = float(self.c[s]["M5"]["close"].iloc[-1]) if s in self.c else 1.0
        return Tick(s, px_, px_ + 0.03, self.now)
    def candles(self, s, tf, n): return self.c[s][tf].copy()


class _RecNotifier(Notifier):
    def __init__(self): super().__init__(); self.sent = []
    def telegram(self, text): self.sent.append(text); return True


def _engine(monkeypatch, now=None, fetcher=lambda u: []):
    monkeypatch.setitem(SESSIONS_UTC, "asia", (0, 24))
    now = now or int(time.time())
    prov = _EngProvider({"XAUUSD": _sweep_scenario("buy", now)}, now)
    db = Database(":memory:"); db.set_settings({"sessions": ["asia"], "min_rr": 0.9})
    cfg = Config(env="dev", server_utc_offset_hours=0.0, stale_seconds=30)
    ev: list = []
    eng = Engine(cfg, prov, db, EconomicCalendar("x", fetcher=fetcher), _RecNotifier(), emit=ev.append)
    return eng, prov, db, ev


def test_engine_scan_generates_persists_notifies_and_dedups(monkeypatch):
    eng, prov, db, ev = _engine(monkeypatch)
    eng.scan_once()
    assert eng.state == ConnectionState.LIVE
    sigs = db.list_signals()
    assert len(sigs) == 1 and sigs[0]["symbol"] == "XAUUSD" and sigs[0]["status"] == "WAITING" and eng.rows["XAUUSD"]["status"] == "SIGNAL"
    assert any(e["type"] == "signal" for e in ev) and any(e["type"] == "scanner" for e in ev) and "NEW SIGNAL" in eng.notifier.sent[0]
    eng.scan_once()                                         # same closed candle: no reprocessing, no duplicate
    assert len(db.list_signals()) == 1 and len([e for e in ev if e["type"] == "signal"]) == 1
    assert db.get_signal(sigs[0]["id"])["professional"].startswith("WHY THIS SIGNAL?") and "Calendar: UNAVAILABLE" in sigs[0]["professional"]


def test_engine_tracks_signal_through_to_tp3(monkeypatch):
    eng, prov, db, ev = _engine(monkeypatch)
    eng.scan_once()
    s = db.list_signals()[0]
    m5, last = prov.c["XAUUSD"]["M5"], int(prov.c["XAUUSD"]["M5"]["time"].iloc[-1])
    e_, sl_ = s["entry"], s["sl"]
    new = [(e_, e_ + .1, e_ - .1, e_), (e_, s["tp1"] + .05, e_ - .02, s["tp1"]), (s["tp1"], s["tp2"] + .05, s["tp1"] - .1, s["tp2"]), (s["tp2"], s["tp3"] + .05, s["tp2"] - .1, s["tp3"])]
    add = pd.DataFrame(new, columns=["open", "high", "low", "close"]); add["tick_volume"] = 1; add["spread"] = 2
    add.insert(0, "time", last + 300 * (1 + np.arange(4)))
    prov.c["XAUUSD"]["M5"] = pd.concat([m5, add], ignore_index=True); prov.now += 1500
    eng.scan_once()
    got = db.get_signal(s["id"])
    assert got["status"] == "TP3 HIT" and got["outcome_r"] > 0 and got["tp_hits"] == 3
    assert [e["status"] for e in db.events(s["id"])][:5] == ["WAITING", "ENTRY TRIGGERED", "TP1 HIT", "TP2 HIT", "TP3 HIT"]
    assert [e["status"] for e in ev if e["type"] == "status"] == ["ENTRY TRIGGERED", "TP1 HIT", "TP2 HIT", "TP3 HIT"]
    assert sum("TP3 HIT" in t for t in eng.notifier.sent) == 1
    assert db_stats(db)["overall"]["trades"] == 1 and db_stats(db)["overall"]["win_rate"] == 1.0


def test_engine_stale_and_disconnected_never_signal(monkeypatch):
    eng, prov, db, ev = _engine(monkeypatch)
    prov.now -= 3600                                        # tick one hour old
    eng.scan_once()
    assert eng.state == ConnectionState.DATA_STALE and db.list_signals() == [] and eng.rows == {}
    prov.now += 3600; prov.connected = False; prov.fail_connect = True
    eng.scan_once()
    assert eng.state == ConnectionState.DISCONNECTED and db.list_signals() == []
    prov.fail_connect = False                               # safe reconnection
    eng.scan_once()
    assert eng.state == ConnectionState.LIVE and len(db.list_signals()) == 1


def test_engine_unknown_offset_is_stale_not_live(monkeypatch):
    eng, prov, db, ev = _engine(monkeypatch)
    eng.cfg.server_utc_offset_hours = None
    prov.now -= 4000                                        # stale-looking ticks: offset cannot be learned
    eng.scan_once()
    assert eng.state == ConnectionState.DATA_STALE and "offset" in eng.error and db.list_signals() == []


def test_engine_isolates_per_symbol_errors(monkeypatch):
    eng, prov, db, ev = _engine(monkeypatch)
    prov.c["EURUSD"] = {tf: df_.tail(50) for tf, df_ in prov.c["XAUUSD"].items()}      # too little history
    eng.scan_once()
    assert eng.rows["EURUSD"]["status"] in ("DATA ERROR", "NO TRADE") and eng.rows["XAUUSD"]["status"] == "SIGNAL"


# ---------- API ----------
def _client(monkeypatch, key="secret"):
    from fastapi.testclient import TestClient
    eng, prov, db, ev = _engine(monkeypatch)
    eng.emit = None
    app = create_app(Config(env="production", api_key=key), db, eng, start_engine=False)
    eng.scan_once = eng.scan_once                         # engine not started; scan manually where needed
    return TestClient(app), eng, db


def test_api_requires_key_and_serves_dashboard(monkeypatch):
    c, eng, db = _client(monkeypatch)
    assert "WHY THIS SIGNAL?" in c.get("/").text and "MT5_PASSWORD" not in c.get("/").text
    for path in ("/api/status", "/api/overview", "/api/signals", "/api/scanner", "/api/settings", "/api/xauusd"):
        assert c.get(path).status_code == 401 and c.get(path, headers={"X-API-Key": "wrong"}).status_code == 401
        assert c.get(path, headers={"X-API-Key": "secret"}).status_code == 200
    assert c.put("/api/settings", json={"risk_pct": 1}).status_code == 401


def test_api_refuses_to_start_without_key_in_production(monkeypatch):
    eng, prov, db, ev = _engine(monkeypatch)
    with pytest.raises(RuntimeError):
        create_app(Config(env="production", api_key=""), db, eng, start_engine=False)
    create_app(Config(env="dev", api_key=""), db, eng, start_engine=False)            # explicit dev mode is allowed


def test_api_settings_validation_and_roundtrip(monkeypatch):
    c, eng, db = _client(monkeypatch); H = {"X-API-Key": "secret"}
    for bad in ({"risk_pct": 50}, {"risk_pct": -1}, {"unknown": 1}, {"sessions": ["mars"]}, {"min_rr": "x"}, {"filters": {"major": "yes"}},
                {"weights": {"htf": 1.0}}, {"news_unavailable": "ignore"}, {"balance": True}, {"strategy_params": {"nope": 1}},
                {"strategy_params": {"retest_atr": 99}}, {"strategy_params": {"retest_atr": True}}, {"strategies_enabled": {"nope": True}},
                {"strategies_enabled": {"fvg_retest": "yes"}}):
        assert c.put("/api/settings", json=bad, headers=H).status_code == 422, bad
    r = c.put("/api/settings", json={"risk_pct": 1.0, "min_confidence": 70, "sessions": ["london"]}, headers=H)
    assert r.status_code == 200 and c.get("/api/settings", headers=H).json()["risk_pct"] == 1.0
    assert c.get("/api/settings", headers=H).json()["filters"]["major"] is True
    r = c.put("/api/settings", json={"strategy_params": {"retest_atr": 0.4}, "strategies_enabled": {"range_reversal": False}}, headers=H)
    got = c.get("/api/settings", headers=H).json()
    assert r.status_code == 200 and got["strategy_params"]["retest_atr"] == 0.4 and got["strategy_params"]["trend_adx_min"] == 20
    assert got["strategies_enabled"]["range_reversal"] is False and got["strategies_enabled"]["fvg_retest"] is True


def test_api_signal_endpoints_and_scanner(monkeypatch):
    c, eng, db = _client(monkeypatch); H = {"X-API-Key": "secret"}
    eng.scan_once()
    sigs = c.get("/api/signals", headers=H).json()
    assert len(sigs) == 1 and "professional" not in sigs[0]
    full = c.get(f"/api/signals/{sigs[0]['id']}", headers=H).json()
    assert full["professional"].startswith("WHY THIS SIGNAL?") and full["evidence"]["exec_tf"] == "M5" and full["events"][0]["status"] == "WAITING"
    assert c.get("/api/signals/nope", headers=H).status_code == 404
    sc = c.get("/api/scanner", headers=H).json()
    assert sc[0]["symbol"] == "XAUUSD" and set(sc[0]["bias"]) == set(TIMEFRAMES) and c.get("/api/scanner?category=major", headers=H).json() == []
    g = c.get("/api/xauusd", headers=H).json()
    assert g["symbol"] == "XAUUSD" and len(g["signals"]) == 1
    cs = c.get("/api/candles/XAUUSD/M5", headers=H).json()
    assert len(cs) == 300 and {"time", "open", "high", "low", "close"} == set(cs[0]) and c.get("/api/candles/XAUUSD/H2", headers=H).status_code == 404
    rs = c.get("/api/risk/size?symbol=XAUUSD&entry=2000&sl=1999", headers=H).json()
    assert rs["lots"] == 0.5 and c.get("/api/risk/size?symbol=XAUUSD&entry=2000&sl=2000", headers=H).status_code == 422
    ov = c.get("/api/overview", headers=H).json()
    assert ov["stats"]["active"] == 1 and ov["signals_today"] >= 0 and ov["account"]["authorised"] is False
    assert c.get("/api/account").status_code == 401 and c.get("/api/account", headers=H).json()["authorised"] is False


def test_websocket_auth_and_live_push(monkeypatch):
    from fastapi.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect as WSD
    eng, prov, db, ev = _engine(monkeypatch)
    app = create_app(Config(env="production", api_key="k"), db, eng, start_engine=False)
    with TestClient(app) as c:
        with pytest.raises(WSD):
            with c.websocket_connect("/ws?key=bad") as ws:
                ws.receive_json()
        with c.websocket_connect("/ws?key=k") as ws:
            assert ws.receive_json()["type"] == "connection"
            eng.scan_once()                                 # engine thread-equivalent: emit() is called off the event loop
            seen = set()
            for _ in range(6):
                seen.add(ws.receive_json()["type"])
                if {"signal", "scanner"} <= seen:
                    break
            assert {"signal", "scanner"} <= seen


def test_first_run_creates_private_env_with_random_key(tmp_path, monkeypatch):
    for k in ("API_KEY", "APEX_ENV", "DB_PATH", "SERVER_UTC_OFFSET_HOURS"):
        monkeypatch.delenv(k, raising=False)
    cfg, created = prepare(tmp_path)
    key = cfg.api_key
    assert created and len(key) >= 24 and cfg.env == "production" and cfg.db_path == str(tmp_path / "apex.db")
    assert f"API_KEY={key}" in (tmp_path / ".env").read_text()
    monkeypatch.delenv("API_KEY", raising=False)
    cfg2, created2 = prepare(tmp_path)                       # second launch reuses the same key and does not rewrite the file
    assert not created2 and cfg2.api_key == key
    other = tmp_path / "b"; other.mkdir(); monkeypatch.delenv("API_KEY", raising=False)
    assert prepare(other)[0].api_key != key                  # each install gets its own random key


def test_find_free_port_skips_busy_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); busy = s.getsockname()[1]
        assert find_free_port("127.0.0.1", busy) != busy


def test_main_wires_everything_with_provider(tmp_path, monkeypatch):
    for k in ("API_KEY", "APEX_ENV", "DB_PATH"):
        monkeypatch.delenv(k, raising=False)
    prov = _EngProvider({"XAUUSD": _sweep_scenario("buy", int(time.time()))}, int(time.time()))
    app, eng, cfg, created = main(provider=prov, serve=False, open_browser=False, base=tmp_path)
    assert created and (tmp_path / "apex.db").exists() and eng.provider is prov
    from fastapi.testclient import TestClient
    c = TestClient(app)
    assert c.get("/api/status").status_code == 401 and c.get("/api/status", headers={"X-API-Key": cfg.api_key}).status_code == 200


def test_dashboard_accepts_key_from_launcher_url():
    assert "URLSearchParams(location.search).get('k')" in DASHBOARD_HTML and "history.replaceState" in DASHBOARD_HTML


def test_main_exits_cleanly_when_key_missing_in_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("API_KEY", raising=False); monkeypatch.delenv("APEX_ENV", raising=False)
    (tmp_path / ".env").write_text("APEX_ENV=production\nAPI_KEY=\n")
    with pytest.raises(SystemExit):
        main(provider=_EngProvider({}, 0), serve=False, open_browser=False, base=tmp_path)


def test_mt5_provider_unavailable_fails_loudly():
    if sys.platform != "win32":
        with pytest.raises(RuntimeError):
            MT5Provider().connect()


# ---------- backtesting ----------
def _rw_m5(n=12000, seed=3):
    rng = np.random.default_rng(seed)
    close = 2000 + np.cumsum(rng.normal(0.01, 0.6, n)); op = np.r_[close[0], close[:-1]]
    return pd.DataFrame({"time": 1699833600 + np.arange(n) * 300, "open": op, "high": np.maximum(op, close) + rng.uniform(0, .3, n),
                         "low": np.minimum(op, close) - rng.uniform(0, .3, n), "close": close, "tick_volume": 1, "spread": 3})


def _resample(m5, sec):
    g = (m5["time"] // sec) * sec
    out = m5.groupby(g).agg(open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last"), tick_volume=("tick_volume", "sum"), spread=("spread", "mean"))
    return out.reset_index().rename(columns={"time": "time"})


def test_slice_closed_has_no_lookahead():
    m5 = _rw_m5(3000); cands = {"M5": m5, "H1": _resample(m5, 3600)}
    t = int(m5["time"].iloc[1000]) + 300
    sl = slice_closed(cands, t)
    assert (sl["M5"]["time"] + 300 <= t).all() and (sl["H1"]["time"] + 3600 <= t).all()
    assert sl["M5"]["time"].iloc[-1] == m5["time"].iloc[1000]                     # exactly the last closed bar
    cut = {k: v[v["time"] < t] for k, v in cands.items()}
    assert slice_closed(cut, t)["M5"].equals(sl["M5"])                            # future data does not change the past view


def test_backtest_runs_end_to_end_and_reports_assumptions():
    m5 = _rw_m5(12000)
    cands = {"M5": m5, **{tf: _resample(m5, TF_SECONDS[tf]) for tf in ("M15", "M30", "H1", "H4")}}
    res = run_backtest("XAUUSD", _GOLD, cands, merge_settings(DEFAULT_SETTINGS, {"sessions": ["asia", "london", "new_york"], "min_confidence": 40, "min_rr": 1.0}),
                       costs={"commission_per_lot": 7, "slippage_points": 2}, step=12)
    assert res["signals"] >= 0 and "overall" in res and "monte_carlo" in res and "walk_forward" in res
    assert res["assumptions"]["same_candle_sl_tp"].startswith("stop") and res["assumptions"]["costs"]["commission_per_lot"] == 7
    for t in res["trades"]:
        assert t["r"] <= t["r_gross"] + 1e-12                                      # costs only ever reduce R


def test_metrics_walkforward_montecarlo_exact_values():
    tr = [{"r": r, "ts": i, "rr": 2.0, "strategy": "a" if i % 2 else "b"} for i, r in enumerate([1, -1, 2, -1, -1, 3, -1, 1])]
    m = metrics(tr)
    assert m["trades"] == 8 and m["win_rate"] == 0.5 and m["profit_factor"] == pytest.approx(7 / 4) and m["expectancy_r"] == pytest.approx(3 / 8)
    assert m["max_drawdown_r"] == pytest.approx(2.0) and m["max_consecutive_losses"] == 2 and m["total_r"] == 3
    assert metrics([]) == {"trades": 0} and metrics([{"r": 1}])["profit_factor"] is None
    assert set(breakdown(tr, "strategy")) == {"a", "b"}
    wf = walk_forward(tr, folds=2)
    assert len(wf["folds"]) == 2 and wf["in_sample"]["trades"] + wf["out_of_sample"]["trades"] == 8 and "note" in walk_forward(tr[:3])
    mc1, mc2 = monte_carlo([t["r"] for t in tr], 200, seed=5), monte_carlo([t["r"] for t in tr], 200, seed=5)
    assert mc1 == mc2 and 0 <= mc1["prob_negative"] <= 1 and mc1["final_r_p05"] <= mc1["final_r_p50"] <= mc1["final_r_p95"]
    assert "note" in monte_carlo([1, 2])


def test_all_spec_strategies_are_implemented():
    assert NOT_IMPLEMENTED == [] and set(ALL_STRATEGIES) == set(STRATEGIES) == set(DEFAULT_SETTINGS["strategies_enabled"])
    for name in ("breakout_retest", "liquidity_sweep_reversal", "trend_continuation", "reversal_confirmation", "range_reversal",
                 "momentum_expansion", "volatility_expansion", "vwap_pullback"):
        assert name in STRATEGIES


def test_api_backtest_endpoint(monkeypatch):
    from fastapi.testclient import TestClient
    m5 = _rw_m5(12000); data = {"M5": m5, **{tf: _resample(m5, TF_SECONDS[tf]) for tf in ("M15", "M30", "H1", "H4")}}
    now = int(time.time()); shift = now - (int(m5["time"].iloc[-1]) + 300 + 5)
    for v in data.values(): v["time"] = v["time"] + shift
    monkeypatch.setitem(SESSIONS_UTC, "asia", (0, 24))
    prov = _EngProvider({"XAUUSD": data}, now)
    db = Database(":memory:"); db.set_settings({"sessions": ["asia"], "min_confidence": 40, "min_rr": 1.0})
    eng = Engine(Config(env="dev", server_utc_offset_hours=0.0), prov, db, EconomicCalendar("x", fetcher=lambda u: []), Notifier())
    eng.scan_once()
    c = TestClient(create_app(Config(env="production", api_key="k"), db, eng, start_engine=False)); H = {"X-API-Key": "k"}
    assert c.post("/api/backtest", json={"symbol": "XAUUSD", "bars": 12000}).status_code == 401
    assert c.post("/api/backtest", json={"symbol": "NOPE", "bars": 12000}, headers=H).status_code == 422
    assert c.post("/api/backtest", json={"symbol": "XAUUSD", "bars": 10}, headers=H).status_code == 422
    r = c.post("/api/backtest", json={"symbol": "XAUUSD", "bars": 12000, "step": 400}, headers=H)
    assert r.status_code == 200 and "trades" not in r.json() and r.json()["assumptions"]["signal_gen"].startswith("same code path")


# ---------- new strategies: exact rules on stub analyses (positive cases + boundary negatives) ----------
from types import SimpleNamespace as _NS  # noqa: E402


def _stub(rows, **kw):
    d = _ohlc(rows)
    base = dict(tf="M5", df=d, ind_last={"atr": 1.0, "adx": 25.0, "bb_upper": 11.0, "bb_lower": 9.0}, last={"time": int(d["time"].iloc[-1])},
                trend="none", events=[], fvgs=[], obs=[], sds=[], sweeps=[], patterns=[], vwap=None, bw_rank5=None, donchian=None)
    base.update(kw); return _NS(**base)


def _h1(bias): return {"H1": _NS(bias=bias)}


_FLAT = [(10, 10.5, 9.5, 10)] * 3


def test_momentum_expansion_rules():
    don = {"hi": 11.5, "lo": 8.0, "bars": 20}
    c = strat_momentum_expansion(_stub(_FLAT + [(10, 12.05, 9.98, 12.0)], donchian=don), _h1("ranging"))
    assert len(c) == 1 and (c[0].strategy, c[0].direction, c[0].protective) == ("momentum_expansion", "buy", 9.98) and "momentum candle" in c[0].notes[0]
    assert strat_momentum_expansion(_stub(_FLAT + [(10, 12.05, 9.98, 12.0)], donchian={**don, "hi": 12.5}), _h1("ranging")) == []   # no break
    assert strat_momentum_expansion(_stub(_FLAT + [(10, 12.05, 9.98, 12.0)], donchian=don), _h1("bearish")) == []                # H1 opposed
    assert strat_momentum_expansion(_stub(_FLAT + [(10, 10.6, 9.9, 10.5)], donchian={**don, "hi": 10.2}), _h1("bullish")) == []   # body < 1.2 ATR
    assert strat_momentum_expansion(_stub(_FLAT + [(10, 12.5, 9.9, 11.0)], donchian=don), _h1("bullish")) == []                  # body < 70% of range
    assert strat_momentum_expansion(_stub(_FLAT + [(10, 12.05, 9.98, 12.0)], donchian=None), _h1("bullish")) == []
    s = strat_momentum_expansion(_stub(_FLAT + [(12, 12.02, 9.95, 10.0)], donchian={"hi": 14, "lo": 10.5, "bars": 20}), _h1("bearish"))
    assert [(x.direction, x.protective) for x in s] == [("sell", 12.02)]


def test_volatility_expansion_rules():
    rows = _FLAT + [(10, 12, 9.95, 11.8)]
    c = strat_volatility_expansion(_stub(rows, bw_rank5=0.1), _h1("bullish"))
    assert len(c) == 1 and c[0].direction == "buy" and "contraction" in c[0].notes[0] and c[0].protective == 9.95
    assert strat_volatility_expansion(_stub(rows, bw_rank5=0.5), _h1("bullish")) == []              # no squeeze before the break
    assert strat_volatility_expansion(_stub(rows, bw_rank5=None), _h1("bullish")) == []
    assert strat_volatility_expansion(_stub(rows, bw_rank5=0.1, ind_last={"atr": 1.0, "bb_upper": 12.5, "bb_lower": 9.0}), _h1("bullish")) == []   # closed inside band
    assert strat_volatility_expansion(_stub(_FLAT + [(10, 10.9, 9.95, 10.8)], bw_rank5=0.1, ind_last={"atr": 1.0, "bb_upper": 10.5, "bb_lower": 9.0}), _h1("bullish")) == []  # TR < 1.2 ATR
    assert strat_volatility_expansion(_stub(rows, bw_rank5=0.1), _h1("bearish")) == []
    sell = strat_volatility_expansion(_stub(_FLAT + [(10, 10.05, 8.0, 8.2)], bw_rank5=0.1), _h1("ranging"))
    assert [x.direction for x in sell] == ["sell"]


def test_vwap_pullback_rules():
    vw = {"value": 10.0, "anchor_time": 0, "bars": 50, "volume_valid": True}
    pats = [("bullish_engulfing", "bullish")]
    rows = _FLAT + [(9.95, 10.5, 9.9, 10.4)]
    c = strat_vwap_pullback(_stub(rows, vwap=vw, patterns=pats), _h1("bullish"))
    assert len(c) == 1 and c[0].direction == "buy" and "VWAP" in c[0].notes[0] and "tick-volume" in c[0].notes[0]
    assert strat_vwap_pullback(_stub(rows, vwap={**vw, "volume_valid": False}, patterns=pats), _h1("bullish")) == []   # constant volume: VWAP meaningless
    assert strat_vwap_pullback(_stub(rows, vwap=None, patterns=pats), _h1("bullish")) == []
    assert strat_vwap_pullback(_stub(rows, vwap=vw, patterns=pats), _h1("ranging")) == []                              # needs H1 bias
    assert strat_vwap_pullback(_stub(rows, vwap=vw, patterns=[]), _h1("bullish")) == []                                # needs rejection candle
    assert strat_vwap_pullback(_stub(_FLAT + [(10, 10.1, 9.5, 9.7)], vwap=vw, patterns=pats), _h1("bullish")) == []    # closed below VWAP
    assert strat_vwap_pullback(_stub(_FLAT + [(10.3, 10.6, 10.28, 10.5)], vwap=vw, patterns=pats), _h1("bullish")) == []  # never reached VWAP (0.28 ATR away > 0.25)
    sell = strat_vwap_pullback(_stub(_FLAT + [(10.1, 10.2, 9.5, 9.6)], vwap=vw, patterns=[("bearish_engulfing", "bearish")]), _h1("bearish"))
    assert [x.direction for x in sell] == ["sell"]


def test_reversal_confirmation_rules():
    rows = [(10, 10.5, 9.5, 10)] * 29 + [(10.3, 10.9, 9.9, 10.6)]
    ev = StructureEvent("CHoCH", "bullish", 24, int(_ohlc(rows)["time"].iloc[24]), 10.8, 0)
    z = Zone("FVG", "bullish", 9.5, 10.0, 24, 0, "fresh")
    pats = [("bullish_engulfing", "bullish")]
    c = strat_reversal_confirmation(_stub(rows, events=[ev], fvgs=[z], patterns=pats), _h1("ranging"))
    assert len(c) == 1 and (c[0].direction, c[0].protective, c[0].reversal) == ("buy", 9.5, True) and "CHoCH" in c[0].notes[0]
    assert strat_reversal_confirmation(_stub(rows, events=[StructureEvent("BOS", "bullish", 24, 0, 10.8, 0)], fvgs=[z], patterns=pats), _h1("x")) == []
    assert strat_reversal_confirmation(_stub(rows, events=[ev], fvgs=[Zone("FVG", "bullish", 9.5, 10.0, 24, 0, "mitigated")], patterns=pats), _h1("x")) == []
    assert strat_reversal_confirmation(_stub(rows, events=[StructureEvent("CHoCH", "bullish", 5, 0, 10.8, 0)], fvgs=[z], patterns=pats), _h1("x")) == []   # too old
    assert strat_reversal_confirmation(_stub(rows, events=[ev], fvgs=[z], patterns=[]), _h1("x")) == []
    assert strat_reversal_confirmation(_stub(rows, events=[ev], fvgs=[Zone("FVG", "bearish", 9.5, 10.0, 24, 0, "fresh")], patterns=pats), _h1("x")) == []
    assert strat_reversal_confirmation(_stub(rows, events=[ev], fvgs=[Zone("FVG", "bullish", 12.0, 13.0, 24, 0, "fresh")], patterns=pats), _h1("x")) == []   # price not in zone


def test_session_vwap_exact_and_validity():
    rows = [(10, 10.5, 9.5, 10), (11, 11.5, 10.5, 11), (12, 12.5, 11.5, 12)]
    d = _ohlc(rows); d["tick_volume"] = [100, 200, 100]
    v = session_vwap(d, 3)
    assert v["value"] == pytest.approx(11.0) and v["bars"] == 3 and v["anchor_time"] == 0 and v["volume_valid"] is True
    d["tick_volume"] = 50
    assert session_vwap(d, 3)["volume_valid"] is False
    assert session_vwap(d, 4) is None and session_vwap(d.iloc[:0], 1) is None
    d["time"] = [86100, 86400, 86700]; d["tick_volume"] = [100, 200, 100]                       # day boundary: only the last day counts
    v2 = session_vwap(d, 2)
    assert v2["bars"] == 2 and v2["anchor_time"] == 86400 and v2["value"] == pytest.approx((11 * 200 + 12 * 100) / 300)


def test_bandwidth_rank_and_donchian():
    rng = np.random.default_rng(1)
    squeeze = pd.Series(np.r_[100 + np.cumsum(rng.normal(0, 1, 130)), np.full(30, 100.0)])
    assert bandwidth_rank(squeeze) is not None and bandwidth_rank(squeeze) < 0.2
    i = np.arange(200)
    assert bandwidth_rank(pd.Series(100 + (i / 10) * np.sin(i))) > 0.8                          # steadily widening bands
    assert bandwidth_rank(pd.Series(np.arange(50.0))) is None                                    # not enough history
    d = _ohlc([(1, 1, 1, 1), (2, 2, 2, 2), (3, 3, 0.5, 3), (2, 2, 2, 2), (9, 9, 9, 9)])
    assert _donchian(d, 3) == {"hi": 3.0, "lo": 0.5, "bars": 3} and _donchian(d, 5) is None     # last candle excluded


def test_new_analysis_fields_computed_on_real_pipeline_data():
    m5 = _scenario()["M5"].copy()
    a = analyze_tf(m5, "M5")
    assert a.donchian and a.donchian["hi"] >= a.donchian["lo"] and 0 <= a.bw_rank5 <= 1
    assert a.vwap and a.vwap["volume_valid"] is False                                              # fixture tick volume is constant
    m5["tick_volume"] = np.random.default_rng(2).integers(50, 150, len(m5))
    assert analyze_tf(m5, "M5").vwap["volume_valid"] is True


def test_strategy_flags_and_params_change_behaviour():
    c = _sweep_scenario()
    base = _run(c, min_rr=0.9)
    assert base.signal and base.signal["strategy"] == "liquidity_sweep_reversal"
    off = _run(c, min_rr=0.9, strategies_enabled={"liquidity_sweep_reversal": False})
    assert off.signal is None or off.signal["strategy"] != "liquidity_sweep_reversal"
    tight = _run(c, min_rr=0.9, strategy_params={"sweep_lookback_bars": 0})
    assert tight.signal is None or tight.signal["strategy"] != "liquidity_sweep_reversal"
    assert sp("sweep_lookback_bars") == 3                                                          # defaults restored outside an analysis run


# ---------- account information (only when authorised) ----------
def test_mt5_account_info_mapping_hides_login():
    p = MT5Provider()
    p._mt5 = _NS(account_info=lambda: _NS(balance=100.0, equity=101.5, currency="USD", leverage=500, login=123456, server="Broker-Live"))
    assert p.account_info() == {"balance": 100.0, "equity": 101.5, "currency": "USD", "leverage": 500}
    p._mt5 = _NS(account_info=lambda: None)
    assert p.account_info() is None


def test_account_requires_authorisation(monkeypatch):
    eng, prov, db, ev = _engine(monkeypatch)
    prov.account_info = lambda: {"balance": 5000.0, "equity": 5010.0, "currency": "USD", "leverage": 100}
    a = eng.account()
    assert a["authorised"] is False and "MT5_SHARE_ACCOUNT" in a["note"] and "balance" not in a      # provider ready, but NOT shared
    eng.cfg.mt5_share_account = True
    assert eng.account() == {"authorised": True, "available": True, "balance": 5000.0, "equity": 5010.0, "currency": "USD", "leverage": 100}
    def boom(): raise RuntimeError("terminal busy")
    prov.account_info = boom
    r = eng.account()
    assert r["available"] is False and "terminal busy" in r["error"]
    del prov.account_info
    assert eng.account()["available"] is False
    monkeypatch.setenv("MT5_SHARE_ACCOUNT", "1"); assert Config.from_env().mt5_share_account is True
    monkeypatch.delenv("MT5_SHARE_ACCOUNT"); assert Config.from_env().mt5_share_account is False


def test_overview_shows_account_only_when_authorised(monkeypatch):
    c, eng, db = _client(monkeypatch); H = {"X-API-Key": "secret"}
    eng.provider.account_info = lambda: {"balance": 777.0, "equity": 778.0, "currency": "USD", "leverage": 100}
    assert "777" not in c.get("/api/overview", headers=H).text
    eng.cfg.mt5_share_account = True
    assert c.get("/api/account", headers=H).json()["balance"] == 777.0 and c.get("/api/overview", headers=H).json()["account"]["equity"] == 778.0


def test_settings_ui_exposes_strategy_controls():
    assert "data-sp" in DASHBOARD_HTML and "input[type=number][data-k]" in DASHBOARD_HTML and "strategies_enabled" in DASHBOARD_HTML


def test_lifespan_starts_and_stops_engine_thread(monkeypatch):
    from fastapi.testclient import TestClient
    eng, prov, db, ev = _engine(monkeypatch); eng.cfg.scan_interval = 1
    alive = lambda: any(t.name == "apex-engine" and t.is_alive() for t in threading.enumerate())
    with TestClient(create_app(Config(env="production", api_key="k"), db, eng, start_engine=True)):
        for _ in range(60):
            if eng.rows:
                break
            time.sleep(0.1)
        assert eng.rows and alive()
    for _ in range(50):
        if not alive():
            break
        time.sleep(0.1)
    assert not alive()


def test_settings_page_payload_is_accepted_by_validation(monkeypatch):
    """The Save button sends exactly these keys; the server must accept the defaults it renders."""
    c, eng, db = _client(monkeypatch); H = {"X-API-Key": "secret"}
    shown = c.get("/api/settings", headers=H).json()
    payload = {k: float(shown[k]) for k in ("balance", "risk_pct", "max_daily_risk_pct", "min_rr", "min_confidence", "max_correlated", "news_pre_min", "news_post_min")}
    payload.update(filters=shown["filters"], notify=shown["notify"], strategies_enabled=shown["strategies_enabled"], sessions=shown["sessions"],
                   strategy_params={k: float(v) for k, v in shown["strategy_params"].items()})
    payload["min_rr"] = 1.5                                      # fixture stored 0.9 directly in the DB; validation floor is 1.0
    r = c.put("/api/settings", json=payload, headers=H)
    assert r.status_code == 200, r.text
    again = c.get("/api/settings", headers=H).json()
    assert again["strategy_params"] == {k: float(v) for k, v in shown["strategy_params"].items()} and again["min_rr"] == 1.5
    assert len(shown["strategies_enabled"]) == 10


# ---------- regression tests added during full system debug & audit ----------
def test_news_currencies_us_indices_not_gbp():
    assert news_currencies("US30") == ["USD"]
    assert news_currencies("US500") == ["USD"]
    assert news_currencies("USTEC") == ["USD"]
    assert news_currencies("NAS100") == ["USD"]
    assert news_currencies("UK100") == ["GBP"]
    assert news_currencies("GER40") == ["EUR"]
    assert news_currencies("DE40") == ["EUR"]
    assert news_currencies("JP225") == ["JPY"]
    assert news_currencies("AUS200") == ["AUD"]
    assert news_currencies("XAUUSD") == ["USD"]


def test_utc_day_start_server_ts_sign():
    utc_midnight = 1_700_006_400  # divisible by 86400
    assert utc_day_start_server_ts(utc_midnight + 10800 + 3600, 10800) == utc_midnight + 10800
    assert utc_day_start_server_ts(utc_midnight - 18000 + 3600, -18000) == utc_midnight - 18000


def test_rsi_and_adx_flat_market_no_nan_or_100():
    flat = pd.DataFrame({
        "time": np.arange(80) * 300, "open": 1.1, "high": 1.1, "low": 1.1, "close": 1.1,
        "tick_volume": 10, "spread": 1
    })
    assert rsi(flat["close"]).iloc[-1] == pytest.approx(50.0)
    a = adx(flat)
    assert a["adx"].iloc[-1] == pytest.approx(0.0)
    assert a["plus_di"].iloc[-1] == pytest.approx(0.0)
    assert a["minus_di"].iloc[-1] == pytest.approx(0.0)


def test_jsonable_preserves_tiny_floats():
    tiny = 4.2e-7
    assert jsonable(tiny) == pytest.approx(tiny)
    assert jsonable(float("nan")) is None
    assert jsonable(float("inf")) is None


def test_core_name_separators_and_prefixes():
    assert core_name("EUR/USD") == "EURUSD"
    assert core_name("XAU_USD") == "XAUUSD"
    assert core_name("MICROEURUSD") == "EURUSD"
    assert core_name("m.GBPUSD.pro") == "GBPUSD"


def test_validate_settings_rejects_booleans_and_bad_profiles():
    with pytest.raises(ValueError):
        validate_settings({"weights": {"htf": True, "structure": 0.0, "liquidity": 0.0, "zone": 0.0, "candle": 0.0, "momentum": 0.0}})
    with pytest.raises(ValueError):
        validate_settings({"profiles": {"default": {"exec_tf": "H99"}}})
    with pytest.raises(ValueError):
        validate_settings({"profiles": {"default": {"sl_atr_min": 5.0, "sl_atr_max": 2.0}}})
    with pytest.raises(ValueError):
        validate_settings({"profiles": {"rogue": {}}})
    assert validate_settings({"profiles": {"gold": {"exec_tf": "M5", "max_spread_atr": 0.2}}})


def test_database_set_settings_deep_merges(tmp_path):
    db = Database(str(tmp_path / "deep.db"))
    db.set_settings({"filters": {"major": False}})
    db.set_settings({"filters": {"exotic": True}})
    got = db.get_settings()
    assert got["filters"]["major"] is False and got["filters"]["exotic"] is True


def test_backtest_rejects_invalid_step_and_missing_spec():
    m5 = _rw_m5(100)
    with pytest.raises(ValueError):
        run_backtest("XAUUSD", None, {"M5": m5}, DEFAULT_SETTINGS)
    with pytest.raises(ValueError):
        run_backtest("XAUUSD", _GOLD, {"M5": m5}, DEFAULT_SETTINGS, step=0)


def test_calendar_failure_backoff():
    calls = {"n": 0}
    def boom(u):
        calls["n"] += 1
        raise OSError("down")
    cal = EconomicCalendar("http://x", fetcher=boom, fail_ttl=120)
    assert cal.refresh(now=1000) == "UNAVAILABLE" and calls["n"] == 1
    assert cal.refresh(now=1030) == "UNAVAILABLE" and calls["n"] == 1  # backed off
    assert cal.refresh(now=1200) == "UNAVAILABLE" and calls["n"] == 2  # retried after backoff


def test_verify_signal_guards_bad_types():
    bad = {"entry": "100", "sl": 99.0, "tp1": 101.0, "tp2": 102.0, "tp3": 103.0}
    assert verify_signal(bad) == ["non-finite price level"]
    bad2 = {"entry": True, "sl": 99.0, "tp1": 101.0, "tp2": 102.0, "tp3": 103.0}
    assert verify_signal(bad2) == ["non-finite price level"]


def test_dashboard_uses_encodeURIComponent_and_colspan_13():
    assert "encodeURIComponent(g.symbol)" in DASHBOARD_HTML
    assert 'colspan="13"' in DASHBOARD_HTML
    assert "ev.code===4401" in DASHBOARD_HTML


def test_engine_multi_symbol_probe_skips_stale_first_symbol():
    now = int(time.time())
    class MixedProv:
        def is_connected(self): return True
        def symbols(self): return ["XAUUSD", "EURUSD"]
        def select_symbol(self, s): return True
        def tick(self, s):
            if s == "XAUUSD":
                return Tick(s, 2000.0, 2000.2, now - 3600)  # paused/stale
            return Tick(s, 1.08, 1.0801, now - 2)           # live
    db = Database(":memory:")
    eng = Engine(Config(env="dev", server_utc_offset_hours=0.0, stale_seconds=30), MixedProv(), db, EconomicCalendar("http://x"), Notifier())
    eng.discover(db.get_settings())
    eng.resolve_offset()
    st, err = eng._probe_connection()
    assert st == ConnectionState.LIVE and err == ""
    pf = eng.preflight()
    assert pf["mt5_connected"] is True and pf["symbols_selected"] == 2


def test_notifier_telegram_result_and_clear_action_text():
    res = Notifier("", "").telegram_result("hello")
    assert res["configured"] is False and res["sent"] is False
    txt = Notifier.signal_text({
        "symbol": "EURUSD", "direction": "sell", "timeframe": "M15", "strategy": "fvg_retest",
        "entry": 1.0842, "sl": 1.0865, "tp1": 1.0805, "tp2": 1.078, "tp3": 1.075,
        "rr": 1.61, "confidence": 79, "risk": {"lots": 0.21, "risk_amount": 48.3},
    })
    assert "NEW SIGNAL EURUSD SELL" in txt and "Action: SELL EURUSD" in txt and "0.21 lots" in txt


def test_load_dotenv_handles_utf8_bom_and_quotes(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_bytes('\ufeffTELEGRAM_BOT_TOKEN="  123:abc  "\nexport TELEGRAM_CHAT_ID=\'987654\'\n=ignored\n'.encode("utf-8"))
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    load_dotenv(str(env))
    assert os.environ["TELEGRAM_BOT_TOKEN"] == "123:abc"
    assert os.environ["TELEGRAM_CHAT_ID"] == "987654"


def test_notifier_telegram_surfaces_api_error_description():
    class FakeResp:
        status_code = 400
        def json(self):
            return {"ok": False, "description": "Bad Request: chat not found for 123:secret"}
    class FakeClient:
        def post(self, url, json):
            return FakeResp()
    res = Notifier("123:secret", "999", client=FakeClient()).telegram_result("ping")
    assert res["configured"] is True and res["sent"] is False
    assert "chat not found" in res["error"] and "123:secret" not in res["error"]


if __name__ == "__main__":
    run()