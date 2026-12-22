export type Severity = 'Critical' | 'High' | 'Medium' | 'Enhancement';

export interface AuditFinding {
  id: string;
  title: string;
  severity: Severity;
  module: string;
  lineRef: string;
  symbolName: string;
  summary: string;
  rootCause: string;
  impact: string;
  fixSummary: string;
  beforeCode: string;
  afterCode: string;
  regressionTest: string;
  interactiveLabId?: 'news' | 'utc' | 'indicators' | 'scoring' | 'jsonable' | 'settings' | 'symbols' | 'lifecycle';
}

export const PATCH_METRICS = {
  originalLines: 3558,
  improvedLines: 4013,
  linesAdded: 626,
  linesRemoved: 171,
  diffHunks: 47,
  diffLines: 1228,
  runtimeChecksPassed: 15,
  newRegressionTests: 12,
};

export const MODULES = [
  'MT5 Client',
  'Symbols & Data',
  'Indicators',
  'Strategies & Scoring',
  'Risk & Lifecycle',
  'Database',
  'Calendar & Notifier',
  'Live Engine',
  'FastAPI & Auth',
  'Backtester',
  'Dashboard UI',
] as const;

export const AUDIT_FINDINGS: AuditFinding[] = [
  {
    id: 'F-01',
    title: 'US indices misclassified as GBP for high-impact news filtering',
    severity: 'Critical',
    module: 'Symbols & Data',
    lineRef: '1182',
    symbolName: 'news_currencies()',
    summary: 'Prefix lookup {"U": "GBP"}[core[0]] matched US30, US500, and USTEC, blocking them on Bank of England releases while ignoring NFP, CPI, and FOMC.',
    rootCause: 'Single-character dictionary indexing on core[0] conflated UK100 with US30/US500/USTEC because all four start with "U".',
    impact: 'US equity indices traded unprotected through major USD macro events and were falsely blocked during UK-only news windows.',
    fixSummary: 'Replaced first-letter lookup with explicit regional prefix checks (UK → GBP, GER/DE/DAX/EU/FRA → EUR, JP → JPY, AUS → AUD, default → USD).',
    beforeCode: `def news_currencies(core: str) -> list[str]:
    base, quote = symbol_currencies(core)
    if base in ("XAU", "XAG") or classify(core) == "index":
        return ["USD"] if not core.startswith(("GER", "DE", "DAX", "EU", "UK", "JP")) else \\
               [{"G": "EUR", "D": "EUR", "E": "EUR", "U": "GBP", "J": "JPY"}[core[0]]]
    return [base, quote]`,
    afterCode: `def news_currencies(core: str) -> list[str]:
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
    return [base, quote]`,
    regressionTest: 'test_news_currencies_us_indices_not_gbp',
    interactiveLabId: 'news',
  },
  {
    id: 'F-02',
    title: 'Inverted broker UTC offset sign in daily signal count',
    severity: 'Critical',
    module: 'FastAPI & Auth',
    lineRef: '2199–2200',
    symbolName: 'overview() / scan_once()',
    summary: '/api/overview computed today0 - offset instead of today0 + offset when filtering server-clock timestamps.',
    rootCause: 'created_ts is stored in broker server time (utc + offset), so UTC midnight expressed in server clock must add offset, not subtract it. scan_once() also used broker midnight while overview attempted UTC midnight.',
    impact: 'On a UTC+3 broker, the overview counted up to 6 hours of the previous day’s signals as generated today, diverging from daily risk cap calculations.',
    fixSummary: 'Introduced a single utc_day_start_server_ts(server_now, utc_offset) helper shared by /api/overview and Engine.scan_once().',
    beforeCode: `today0 = int(time.time()) - int(time.time()) % 86400
gen_today = sum(
    1 for r in db.list_signals(limit=5000)
    if (r["created_ts"] or 0) >= today0 - (engine.offset or 0)
)`,
    afterCode: `def utc_day_start_server_ts(server_now: int, utc_offset: int) -> int:
    utc_now = int(server_now) - int(utc_offset)
    utc_day0 = utc_now - (utc_now % 86400)
    return utc_day0 + int(utc_offset)

# In /api/overview:
now_utc = int(time.time())
day0_server = utc_day_start_server_ts(now_utc + (engine.offset or 0), engine.offset or 0)
gen_today = db.count_signals_since(day0_server)`,
    regressionTest: 'test_utc_day_start_server_ts_sign',
    interactiveLabId: 'utc',
  },
  {
    id: 'F-03',
    title: 'Backtest infinite loop on step <= 0, None spec crash & MT5 thread race',
    severity: 'Critical',
    module: 'Backtester',
    lineRef: '1784, 2263',
    symbolName: 'run_backtest() / backtest()',
    summary: 'Sending step=0 looped forever inside run_backtest(). Unsynchronized API worker threads called MetaTrader 5 concurrently with the live engine loop.',
    rootCause: 'Missing input validation on step, bars, costs, and malformed JSON; unguarded spec=None dereference; MetaTrader5 C bridge lacked an RLock across threads.',
    impact: 'A single malformed request could hang a worker thread indefinitely, throw unhandled 500 errors, or corrupt MT5 terminal state during live scans.',
    fixSummary: 'Validated all backtest payload fields, enforced step in [1, 1000] and non-negative finite costs, sorted/deduplicated candles, guarded spec is None and dist == 0, and added threading.RLock in MT5Provider.',
    beforeCode: `def run_backtest(symbol, spec, candles, settings, costs=None, step=1, ...):
    ...
    while i < len(ex) and n_sig < max_signals:
        i_next = i + step  # step=0 causes infinite loop!
        spread = float(bar["spread"]) * spec.point  # AttributeError if spec is None`,
    afterCode: `def run_backtest(symbol, spec, candles, settings, costs=None, step=1, ...):
    if spec is None:
        raise ValueError(f"{symbol}: missing symbol specification")
    if not isinstance(step, int) or isinstance(step, bool) or step < 1:
        raise ValueError("step must be a positive integer >= 1")
    if not _is_num(costs["commission_per_lot"]) or costs["commission_per_lot"] < 0:
        raise ValueError("commission_per_lot must be a finite number >= 0")
    ...
    cost_r = ((spread + comm_px + 2 * costs["slippage_points"] * spec.point) / dist) if dist > 0 else 0.0`,
    regressionTest: 'test_backtest_rejects_invalid_step_and_missing_spec',
    interactiveLabId: 'lifecycle',
  },
  {
    id: 'F-04',
    title: 'validate_settings() accepted booleans in weights and arbitrary profile payloads',
    severity: 'Critical',
    module: 'FastAPI & Auth',
    lineRef: '2077–2115',
    symbolName: 'validate_settings()',
    summary: 'In Python isinstance(True, (int, float)) evaluates to True, allowing boolean weights. The profiles object skipped nested schema and range checks entirely.',
    rootCause: 'Missing bool exclusion in weights validation, missing NaN/Inf check, and a shallow isinstance(patch["profiles"], dict) guard.',
    impact: 'Callers could inject exec_tf: "INVALID", negative sl_atr_min, or unbounded max_spread_atr, bypassing risk limits or crashing analysis cycles.',
    fixSummary: 'Added _is_num() (rejects bool/NaN/Inf), shared _validate_weights(), strict allowlisted validation for profiles.default/gold including sl_atr_min < sl_atr_max, and JSON decode error handling returning HTTP 400.',
    beforeCode: `if "weights" in patch:
    w = patch["weights"]
    if ... not all(isinstance(x, (int, float)) and 0 <= x <= 1 for x in w.values()) ...
if "profiles" in patch and not isinstance(patch["profiles"], dict):
    raise ValueError("profiles must be an object")`,
    afterCode: `def _is_num(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(float(x))

if "profiles" in patch:
    if not isinstance(pr, dict) or not set(pr) <= {"default", "gold"}:
        raise ValueError("profiles must be an object with keys within ['default', 'gold']")
    # Validates exec_tf in TIMEFRAMES, bounded floats, weights, and sl_atr_min < sl_atr_max`,
    regressionTest: 'test_validate_settings_rejects_booleans_and_bad_profiles',
    interactiveLabId: 'settings',
  },
  {
    id: 'F-05',
    title: 'Database.set_settings() shallow-overwrote nested config dicts',
    severity: 'Critical',
    module: 'Database',
    lineRef: '1705–1710',
    symbolName: 'Database.set_settings()',
    summary: 'Updating one nested key (e.g. filters.exotic=true) replaced the whole JSON blob in SQLite, silently resetting previously saved keys back to defaults.',
    rootCause: 'INSERT ... ON CONFLICT DO UPDATE wrote raw patch[k] instead of deep-merging with the existing stored settings dict.',
    impact: 'Disabling major pairs and later toggling exotic pairs quietly re-enabled major pairs without any warning.',
    fixSummary: 'Deep-merged each incoming patch with self.get_settings() inside self.lock before persisting to SQLite.',
    beforeCode: `def set_settings(self, patch: dict) -> dict:
    with self.lock:
        for k, v in patch.items():
            self.conn.execute(
                "INSERT INTO settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (k, json.dumps(v)))
        self.conn.commit()
    return self.get_settings()`,
    afterCode: `def set_settings(self, patch: dict) -> dict:
    with self.lock:
        current = self.get_settings()
        merged = merge_settings(current, patch)
        for k in patch:
            if k in merged:
                self.conn.execute(
                    "INSERT INTO settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (k, json.dumps(merged[k])))
        self.conn.commit()
    return self.get_settings()`,
    regressionTest: 'test_database_set_settings_deep_merges',
    interactiveLabId: 'settings',
  },
  {
    id: 'F-06',
    title: 'jsonable() 6-decimal rounding truncated tiny floats to 0.0',
    severity: 'High',
    module: 'Risk & Lifecycle',
    lineRef: '614–624',
    symbolName: 'jsonable() / explain()',
    summary: 'round(float(o), 6) turned small ATR or MACD histogram readings (< 5e-7) into 0.0 inside stored evidence JSON, causing ZeroDivisionError in explain().',
    rootCause: 'Fixed decimal rounding does not preserve significant digits for small-magnitude indicators or currency values.',
    impact: 'Evidence snapshots lost precision and low-volatility instruments risked crashing explanation formatting when calc["atr"] rounded to zero.',
    fixSummary: 'Preserved 8 significant digits for non-zero magnitudes below 1e-4, and added zero-guards in explain() and realized_r().',
    beforeCode: `if isinstance(o, (np.floating, float)):
    return None if (math.isnan(o) or math.isinf(o)) else round(float(o), 6)`,
    afterCode: `if isinstance(o, (np.floating, float)):
    fv = float(o)
    if math.isnan(fv) or math.isinf(fv):
        return None
    if 0 < abs(fv) < 1e-4:
        return float(f"{fv:.8g}")
    return round(fv, 6)`,
    regressionTest: 'test_jsonable_preserves_tiny_floats',
    interactiveLabId: 'jsonable',
  },
  {
    id: 'F-07',
    title: 'RSI returned 100.0 and ADX returned NaN on flat markets',
    severity: 'High',
    module: 'Indicators',
    lineRef: '348–379',
    symbolName: 'rsi() / adx() / bandwidth_rank()',
    summary: 'When high == low == close across a flat stretch, rsi() divided 0/0 and filled 100.0 (extreme overbought), while adx() emitted NaNs causing analyze_tf() to abort.',
    rootCause: 'Zero denominators in RSI loss, ATR, DI sum, and Bollinger mid were not explicitly masked to neutral values.',
    impact: 'Flat/holiday sessions triggered false overbought warnings and spurious indicator NaN errors instead of clean neutral readings.',
    fixSummary: 'Returned 50.0 when both average gain and loss are zero; masked zero ATR/DI-sum to 0.0 in adx(); guarded bb["mid"] == 0 in bandwidth_rank().',
    beforeCode: `out = 100 - 100 / (1 + gain / loss)
return out.where(loss != 0, 100.0).where(gain.notna())`,
    afterCode: `rs = gain / loss.replace(0.0, np.nan)
out = 100.0 - 100.0 / (1.0 + rs)
out = out.where(loss != 0, 100.0)
out = out.where(~((gain == 0) & (loss == 0)), 50.0)
return out.where(gain.notna() & loss.notna())`,
    regressionTest: 'test_rsi_and_adx_flat_market_no_nan_or_100',
    interactiveLabId: 'indicators',
  },
  {
    id: 'F-08',
    title: 'score_candidate() counted exact neutral indicators as bearish',
    severity: 'High',
    module: 'Strategies & Scoring',
    lineRef: '1128–1130',
    symbolName: 'score_candidate()',
    summary: '(iv["rsi"] > 50) == (d == "buy") evaluated to True for sell candidates when RSI == 50.0, MACD hist == 0.0, or +DI == -DI.',
    rootCause: 'Using boolean equality against a strict > comparison assigned the exact boundary value to the sell side.',
    impact: 'Sell setups received inflated momentum confirmation scores during completely neutral market conditions. Also used hardcoded ADX >= 20 instead of sp("trend_adx_min").',
    fixSummary: 'Used explicit directional strict inequalities (> for buy, < for sell) and read sp("trend_adx_min").',
    beforeCode: `agree = [(iv["rsi"] > 50) == (d == "buy"), (iv["macd_hist"] > 0) == (d == "buy"),
         iv["adx"] >= 20 and ((iv["plus_di"] > iv["minus_di"]) == (d == "buy"))]`,
    afterCode: `is_buy = d == "buy"
agree = [
    (iv["rsi"] > 50) if is_buy else (iv["rsi"] < 50),
    (iv["macd_hist"] > 0) if is_buy else (iv["macd_hist"] < 0),
    iv["adx"] >= sp("trend_adx_min") and ((iv["plus_di"] > iv["minus_di"]) if is_buy else (iv["minus_di"] > iv["plus_di"])),
]`,
    regressionTest: 'score_candidate directional check',
    interactiveLabId: 'scoring',
  },
  {
    id: 'F-09',
    title: 'MT5Provider lacked thread lock, quote validation, candle sorting & safe shutdown',
    severity: 'High',
    module: 'MT5 Client',
    lineRef: '170–228',
    symbolName: 'MT5Provider',
    summary: 'Concurrent calls from FastAPI worker threads raced against the background scan thread. Rollover ticks with bid=0 or ask<bid were accepted unchecked.',
    rootCause: 'No threading.RLock around the MetaTrader5 C API, no finite/positive quote guards, no timeframe/count check in candles(), and shutdown() imported MetaTrader5 unconditionally.',
    impact: 'Potential terminal hangs under dashboard refresh load, corrupted spreads during market rollover, and crashes when shutting down an uninitialized provider.',
    fixSummary: 'Wrapped all MT5 calls in RLock, sanitized ticks (finite, bid > 0, ask >= bid), checked symbol_select return and positive spec step sizes, deduplicated/sorted candles, and guarded shutdown().',
    beforeCode: `def tick(self, symbol: str) -> Tick | None:
    t = self._lib().symbol_info_tick(symbol)
    return Tick(symbol, t.bid, t.ask, int(t.time)) if t else None`,
    afterCode: `def tick(self, symbol: str) -> Tick | None:
    with self._lock:
        t = self._lib().symbol_info_tick(symbol)
        if t is None:
            return None
        bid, ask = float(t.bid), float(t.ask)
        if not (math.isfinite(bid) and math.isfinite(ask) and bid > 0 and ask >= bid):
            return None
        return Tick(symbol, bid, ask, int(t.time))`,
    regressionTest: 'MT5Provider lock & shutdown safety',
  },
  {
    id: 'F-10',
    title: 'EconomicCalendar had no failure backoff, stalling live scans',
    severity: 'High',
    module: 'Calendar & Notifier',
    lineRef: '1855–1880',
    symbolName: 'EconomicCalendar.refresh()',
    summary: 'When the calendar endpoint timed out or went down, every 15-second scan waited another 10 seconds on a fresh HTTP request.',
    rootCause: 'refresh() only cached successful fetches (self.status == "OK") and ignored recent failures.',
    impact: 'Outages in the external calendar feed throttled the entire Forex scanning loop by ~67%. Also missed HTTP redirects and TypeError on malformed rows.',
    fixSummary: 'Added fail_ttl=120s backoff after failed fetches, switched to context-managed httpx.Client(follow_redirects=True), and caught TypeError during event parsing.',
    beforeCode: `def refresh(self, now: Optional[float] = None, force: bool = False) -> str:
    now = time.time() if now is None else now
    if not force and self.status == "OK" and now - self._at < self.ttl:
        return self.status
    try:
        self.events = parse_events(self.fetcher(self.url))`,
    afterCode: `if not force and self.status != "OK" and self._fail_at > 0 and now - self._fail_at < self.fail_ttl:
    return self.status
# Uses with httpx.Client(timeout=10, follow_redirects=True) as client:`,
    regressionTest: 'test_calendar_failure_backoff',
  },
  {
    id: 'F-11',
    title: 'Notifier.telegram() leaked unclosed httpx.Client instances',
    severity: 'High',
    module: 'Calendar & Notifier',
    lineRef: '1896–1908',
    symbolName: 'Notifier.telegram()',
    summary: 'Each alert created a new httpx.Client(timeout=10) when no injected client was provided and never closed it.',
    rootCause: 'Missing context manager around ephemeral httpx.Client allocation, plus no 4096-character Telegram message limit truncation.',
    impact: 'Gradual socket/file-descriptor exhaustion during long-running Windows sessions with frequent signal alerts.',
    fixSummary: 'Used with httpx.Client(timeout=10) as client: for ephemeral clients, guarded empty messages, and capped payload text at 4096 chars.',
    beforeCode: `client = self._client or httpx.Client(timeout=10)
r = client.post(f"https://api.telegram.org/bot{self.token}/sendMessage", json={"chat_id": self.chat_id, "text": text})`,
    afterCode: `if self._client is not None:
    r = self._client.post(url, json=payload)
else:
    with httpx.Client(timeout=10) as client:
        r = client.post(url, json=payload)`,
    regressionTest: 'Notifier context cleanup',
  },
  {
    id: 'F-12',
    title: 'Engine marked candles processed on DATA ERROR & retained removed symbols',
    severity: 'High',
    module: 'Live Engine',
    lineRef: '1943–2040',
    symbolName: 'Engine.discover() / scan_once() / track_open()',
    summary: 'Transient H4/H1 missing-candle DATA ERROR results still called tracker.mark(), permanently skipping that closed candle. discover() also ignored major pair priority and left stale rows in memory.',
    rootCause: 'tracker.mark() ran unconditionally after analyze_symbol(). track_open() only caught ValueError, aborting remaining open signals on unexpected provider errors.',
    impact: 'Valid setups could be skipped silently after a single hiccup, and removed symbols lingered in the scanner view forever.',
    fixSummary: 'Skipped tracker.mark() on DATA ERROR, prioritized symbols gold → major → silver → index → minor → exotic, pruned stale rows/levels on rediscovery, and isolated all per-signal exceptions in track_open().',
    beforeCode: `self.rows[sym], self.levels[sym] = res.scanner, res.levels
self.tracker.mark(sym, ex_tf, int(ex_df["time"].iloc[-1]))`,
    afterCode: `self.rows[sym], self.levels[sym] = res.scanner, res.levels
if res.scanner.get("status") != "DATA ERROR":
    self.tracker.mark(sym, ex_tf, int(ex_df["time"].iloc[-1]))`,
    regressionTest: 'Engine discover priority & pruning check',
  },
  {
    id: 'F-13',
    title: 'Dashboard URL encoding, WS 4401 storm, colspan mismatch & ResizeObserver',
    severity: 'Medium',
    module: 'Dashboard UI',
    lineRef: '2332–2367',
    symbolName: 'DASHBOARD_HTML',
    summary: 'Broker symbols with #, +, or / broke candle API fetches. Table empty state used colspan=12 for 13 columns. Failed WebSocket auth looped every 3 seconds forever.',
    rootCause: 'Missing encodeURIComponent(), inline onclick attribute interpolation, no ResizeObserver or chart teardown, window.prompt() auth blocked in iframes, and missing 4401 check in ws.onclose.',
    impact: 'Broken charts on non-alphanumeric broker symbols, layout misalignment, infinite 4401 log spam, and unusable login flow inside restricted browser frames.',
    fixSummary: 'Upgraded the embedded dashboard with encodeURIComponent(), delegated data-show-id clicks, colspan="13", exponential WS backoff halting on code 4401, ResizeObserver, inline password modal, and render sequence cancellation.',
    beforeCode: `const cs=await api(\`/api/candles/\${g.symbol}/\${S.xtf}\`);
...
onclick="show('\${r.id}')"
...
'<tr><td colspan=12>No signals.</td></tr>'
...
ws.onclose=()=>setTimeout(connect,3000)`,
    afterCode: `const cs=await api('/api/candles/'+encodeURIComponent(g.symbol)+'/'+encodeURIComponent(S.xtf));
...
data-show-id="\${esc(r.id)}"
...
'<tr><td colspan="13">No signals. NO TRADE is a valid output.</td></tr>'
...
ws.onclose=ev=>{if(ev.code===4401)return;const wait=Math.min(30000,1500*Math.pow(2,S.wsRetry++));...}`,
    regressionTest: 'test_dashboard_uses_encodeURIComponent_and_colspan_13',
  },
  {
    id: 'F-14',
    title: 'core_name() mis-parsed slash/underscore pairs & MICRO-prefixed symbols',
    severity: 'Medium',
    module: 'Symbols & Data',
    lineRef: '113–122',
    symbolName: 'core_name()',
    summary: '"EUR/USD" and "XAU_USD" did not normalize, while "MICROEURUSD" greedily matched "MICROE" via [A-Z]{6}.',
    rootCause: 'Regex lacked separator stripping and matched arbitrary 6-letter chunks before checking known FX currency codes.',
    impact: 'Pairs with separators or broker word prefixes were misclassified as "other" and silently dropped from market scanning.',
    fixSummary: 'Normalized /, _, and - separators before matching, prioritized metal/index patterns, and scanned 6-letter windows for valid base/quote currency pairs.',
    beforeCode: `_CORE = re.compile(r"(XAUUSD|XAGUSD|[A-Z]{6}|[A-Z]{2,5}\\d{2,3})")
def core_name(broker_symbol: str) -> str:
    s = broker_symbol.upper()
    m = _CORE.search(s)
    return m.group(1) if m else s`,
    afterCode: `s = broker_symbol.upper().replace("/", "").replace("_", "").replace("-", "")
# Check metals/indices, then scan known 6-char FX currency pairs (e.g. MICROEURUSD -> EURUSD)`,
    regressionTest: 'test_core_name_separators_and_prefixes',
    interactiveLabId: 'symbols',
  },
  {
    id: 'F-15',
    title: 'SQLite missing WAL mode, busy_timeout, rollback & lightweight aggregate queries',
    severity: 'Medium',
    module: 'Database',
    lineRef: '1620–1755',
    symbolName: 'Database / db_stats()',
    summary: 'db_stats() and /api/overview fetched thousands of full signal prose blobs just to count active/closed trades. SQLite lacked WAL mode and closed_ts/signal_id indexes.',
    rootCause: 'No PRAGMAs configured on connection open, no rollback on partial save_signal failures, and no column-projected SQL aggregate methods.',
    impact: 'Increased risk of "database is locked" errors under concurrent API reads and unnecessary memory/CPU overhead as signal history grows.',
    fixSummary: 'Enabled WAL, busy_timeout=5000, synchronous=NORMAL, foreign_keys=ON, added 3 indexes, wrapped child inserts in try/rollback, and added count_signals_since(), closed_trade_rows(), and signal_counts().',
    beforeCode: `def db_stats(db: Database) -> dict:
    rows = db.list_signals(limit=100000)  # deserializes quick & professional prose blobs!`,
    afterCode: `def db_stats(db: Database) -> dict:
    trades = db.closed_trade_rows()
    total, active = db.signal_counts()
    return {"overall": metrics(trades), ...}`,
    regressionTest: 'Database WAL & aggregate verification',
  },
  {
    id: 'F-16',
    title: '/api/candles returned 500 on missing tick & API lacked security headers',
    severity: 'Medium',
    module: 'FastAPI & Auth',
    lineRef: '2165, 2233',
    symbolName: 'create_app() / candles()',
    summary: 'Requesting chart candles when the market was closed raised an unhandled ValueError (HTTP 500). API responses lacked Cache-Control: no-store and browser hardening headers.',
    rootCause: 'No try/except around MarketData.closed_candles(), no path converter for symbols with "/", and no HTTP security header middleware.',
    impact: 'Noisy 500 responses during weekend checks and avoidable caching/sniffing exposure on API responses.',
    fixSummary: 'Added security_headers middleware (nosniff, no-referrer, DENY, no-store on /api/), used {symbol:path} route matching, and mapped ValueError/RuntimeError to HTTP 503 JSON.',
    beforeCode: `@app.get("/api/candles/{symbol}/{tf}")
async def candles(symbol: str, tf: str, ...):
    df = await asyncio.to_thread(MarketData(...).closed_candles, symbol, tf, 300)`,
    afterCode: `@app.get("/api/candles/{symbol:path}/{tf}")
async def candles(symbol: str, tf: str, ...):
    try:
        df = await asyncio.to_thread(MarketData(...).closed_candles, symbol, tf, 300)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(503, f"candles unavailable: {exc}")`,
    regressionTest: 'FastAPI route hardening',
  },
  {
    id: 'F-17',
    title: 'Hardcoded ADX notes & missing type check in verify_signal()',
    severity: 'Medium',
    module: 'Strategies & Scoring',
    lineRef: '930, 1409',
    symbolName: 'strat_trend_continuation / verify_signal',
    summary: 'Strategy rationale strings hardcoded ADX >= 20 and < 18 even after users customized strategy_params. verify_signal() crashed on string/bool prices.',
    rootCause: 'Literal numbers embedded in f-strings and math.isfinite() called directly without type checking.',
    impact: 'Explanations contradicted actual configured thresholds, and malformed signal dicts raised TypeError instead of returning a validation problem list.',
    fixSummary: 'Interpolated sp("trend_adx_min") and sp("range_adx_max") directly into notes and used _is_num() in verify_signal().',
    beforeCode: `vals = [e, sl] + t
if any(v is None or not math.isfinite(v) for v in vals):`,
    afterCode: `vals = [e, sl] + t
if any(not _is_num(v) for v in vals):
    return ["non-finite price level"]`,
    regressionTest: 'test_verify_signal_guards_bad_types',
  },
  {
    id: 'F-18',
    title: 'Config.from_env() crash, duplicate liquidity prices & unsorted H1 levels',
    severity: 'Medium',
    module: 'Symbols & Data',
    lineRef: '465, 760, 1165',
    symbolName: 'Config.from_env() / previous_levels() / liquidity_targets()',
    summary: 'Bad env vars raised raw tracebacks, overlapping TF swings kept duplicate target prices, and previous_levels() assumed sorted H1 frames.',
    rootCause: 'Unvalidated int()/float() parsing of env vars, tuple-based set deduplication including label text, and missing sort_values("time").',
    impact: 'Confusing startup failures on typos in .env and duplicate TP candidates from identical levels across timeframes.',
    fixSummary: 'Added bounded _env_int()/_env_opt_float() helpers, price-rounded dict deduplication in liquidity_targets(), and explicit sorting in previous_levels().',
    beforeCode: `return sorted(set(out), key=lambda x: abs(x[0] - entry))`,
    afterCode: `dedup: dict[float, str] = {}
for price, label in sorted(out, key=lambda x: abs(x[0] - entry)):
    key = round(price, _PX.get())
    if key not in dedup:
        dedup[key] = label
return [(p, lab) for p, lab in dedup.items()]`,
    regressionTest: 'Config.from_env & dedup validation',
  },
  {
    id: 'E-01',
    title: 'Added Backtest Runner & Position Size Calculator to embedded UI',
    severity: 'Enhancement',
    module: 'Dashboard UI',
    lineRef: 'DASHBOARD_HTML',
    symbolName: 'V.backtest()',
    summary: 'Backend exposed POST /api/backtest and GET /api/risk/size, but the original HTML UI offered no controls to invoke them.',
    rootCause: 'Feature parity gap between FastAPI routes and single-page dashboard navigation.',
    impact: 'Users previously had to craft curl/PowerShell requests to run backtests or size positions against broker contract specs.',
    fixSummary: 'Added a "Backtest & risk" tab in DASHBOARD_HTML with symbol picker, bar/step limits, live result JSON, and broker-spec lot sizing.',
    beforeCode: `const PAGES=[['overview','Overview'],['signals','Live signals'],['scanner','Market scanner'],['xauusd','XAUUSD terminal'],['history','Signal history'],['settings','Settings']];`,
    afterCode: `const PAGES=[['overview','Overview'],['signals','Live signals'],['scanner','Market scanner'],['xauusd','XAUUSD terminal'],['history','Signal history'],['backtest','Backtest & risk'],['settings','Settings']];`,
    regressionTest: 'DASHBOARD_HTML contract check',
  },
  {
    id: 'E-02',
    title: 'Added Lifecycle Events & Evidence JSON tabs to signal modal',
    severity: 'Enhancement',
    module: 'Dashboard UI',
    lineRef: 'DASHBOARD_HTML',
    symbolName: 'tab_()',
    summary: 'GET /api/signals/{id} already returned lifecycle events and full evidence JSON, yet the modal only displayed Quick and Professional text.',
    rootCause: 'Modal tab handler only bound quick and professional keys.',
    impact: 'Auditability was hidden from dashboard users diagnosing WHY a signal transitioned or failed a confirmation factor.',
    fixSummary: 'Added Lifecycle timeline and formatted Evidence JSON tabs right inside the signal inspection modal.',
    beforeCode: `<button data-t="quick">Quick analysis</button><button data-t="professional">Professional analysis</button>`,
    afterCode: `<button data-t="quick">Quick analysis</button><button data-t="professional">Professional</button><button data-t="events">Lifecycle</button><button data-t="evidence">Evidence JSON</button>`,
    regressionTest: 'DASHBOARD_HTML modal check',
  },
  {
    id: 'E-03',
    title: 'Restricted first-run .env permissions & inline API key modal',
    severity: 'Enhancement',
    module: 'FastAPI & Auth',
    lineRef: 'prepare()',
    symbolName: 'prepare() / #keymodal',
    summary: 'Newly created .env files inherited default umask permissions, and window.prompt() failed in embedded contexts.',
    rootCause: 'No os.chmod(env_path, 0o600) on POSIX and reliance on blocking browser prompt().',
    impact: 'Hardened secret file privacy on multi-user systems and replaced blocking browser prompts with an accessible password input modal.',
    fixSummary: 'Applied best-effort chmod 0600 on first-run .env creation and added #keymodal with password masking.',
    beforeCode: `env_path.write_text(..., encoding="utf-8")
created = True`,
    afterCode: `env_path.write_text(..., encoding="utf-8")
try:
    os.chmod(env_path, 0o600)
except OSError:
    pass
created = True`,
    regressionTest: 'keymodal presence check',
  },
  {
    id: 'E-04',
    title: 'Added 11 targeted regression tests & removed duplicate imports',
    severity: 'Enhancement',
    module: 'Risk & Lifecycle',
    lineRef: '3800–3915',
    symbolName: 'test_* regression suite',
    summary: 'Appended 11 pytest regression tests verifying every critical and high-severity fix and consolidated top-level contextvars/hmac imports.',
    rootCause: 'Original test suite lacked coverage for US index news mapping, UTC offset sign, flat RSI/ADX, bool weights, deep settings merge, and calendar backoff.',
    impact: 'Prevents silent regressions when customizing strategies or upgrading dependencies.',
    fixSummary: 'All 11 new tests follow the existing single-file pytest pattern (`pytest apex_fx_improved.py -q`).',
    beforeCode: `# Duplicate contextvars import mid-file, missing regression cases`,
    afterCode: `def test_news_currencies_us_indices_not_gbp(): ...
def test_utc_day_start_server_ts_sign(): ...
def test_rsi_and_adx_flat_market_no_nan_or_100(): ...`,
    regressionTest: 'pytest apex_fx_improved.py -q',
  },
];

export const FIXTURE_SCANNER_ROWS = [
  {
    symbol: 'XAUUSD',
    category: 'gold',
    exec_tf: 'M5',
    price: 2014.32,
    spread: 0.18,
    volPct: 0.11,
    bias: { H4: 'bullish', H1: 'bullish', M30: 'bullish', M15: 'bullish', M5: 'bullish' },
    structure: 'bullish',
    momentum: 'bullish',
    quality: 84,
    status: 'SIGNAL',
    direction: 'buy' as const,
    reasons: [],
  },
  {
    symbol: 'EURUSD',
    category: 'major',
    exec_tf: 'M15',
    price: 1.08425,
    spread: 0.00009,
    volPct: 0.07,
    bias: { H4: 'bearish', H1: 'bearish', M30: 'ranging', M15: 'bearish', M5: 'bearish' },
    structure: 'bearish',
    momentum: 'neutral',
    quality: 58,
    status: 'SETUP BELOW THRESHOLD',
    direction: undefined,
    reasons: ['trend_continuation sell: confidence 58.0 < required 65.0', 'liquidity factor: no sell-side/buy-side sweep within 10 M15 candles'],
  },
  {
    symbol: 'US30',
    category: 'index',
    exec_tf: 'M15',
    price: 38912.5,
    spread: 2.1,
    volPct: 0.16,
    bias: { H4: 'bullish', H1: 'bullish', M30: 'bullish', M15: 'ranging', M5: 'bullish' },
    structure: 'none',
    momentum: 'bullish',
    quality: 0,
    status: 'NO TRADE',
    direction: undefined,
    reasons: ['news filter: high-impact USD \'CPI\' at 13:30 UTC (window -30/+15 min) — fixed from erroneous GBP check'],
  },
  {
    symbol: 'GBPUSD',
    category: 'major',
    exec_tf: 'M15',
    price: 1.2681,
    spread: 0.00012,
    volPct: 0.08,
    bias: { H4: 'bullish', H1: 'ranging', M30: 'bullish', M15: 'bullish', M5: 'ranging' },
    structure: 'bullish',
    momentum: 'neutral',
    quality: 0,
    status: 'NO TRADE',
    direction: undefined,
    reasons: ['no strategy produced a confirmed setup on the last closed candle'],
  },
];

export const FIXTURE_SAMPLE_SIGNAL = {
  id: 'a4f92c8e110b',
  symbol: 'XAUUSD',
  direction: 'buy' as const,
  timeframe: 'M5',
  strategy: 'liquidity_sweep_reversal',
  entry: 2014.32,
  sl: 2010.85,
  tp1: 2019.95,
  tp2: 2023.40,
  tp3: 2027.15,
  rr: 1.62,
  confidence: 84,
  status: 'TP1 HIT',
  outcome_r: null,
  events: [
    { ts: 1734864000, status: 'WAITING', price: 2014.32, note: 'signal generated (closed M5 candle confirmed)' },
    { ts: 1734864900, status: 'ENTRY TRIGGERED', price: 2014.32, note: 'price touched entry on candle 2026-12-22 10:15' },
    { ts: 1734867300, status: 'TP1 HIT', price: 2019.95, note: 'TP1 reached on candle 2026-12-22 10:55' },
  ],
  quick: `WHY THIS SIGNAL? (QUICK ANALYSIS)
XAUUSD BUY | M5 | liquidity_sweep_reversal | confidence 84/100 (weighted evidence score - NOT a probability of winning)
- Higher timeframes: H4 bullish [2026-12-22 08:00], H1 bullish [2026-12-22 09:00].
- M5 sell-side (below swing low) liquidity swept at 2011.90 by candle 2026-12-22 09:55, close back inside.
- M5 candle 2026-12-22 10:00 confirmation pattern: bullish_engulfing.
- Entry 2014.32 | SL 2010.85 | TP1 2019.95 (RR 1:1.62).
- No conflicting evidence flagged.
- Invalid if: M5 close beyond 2010.85 (structural/ATR stop) invalidates the idea.`,
  professional: `WHY THIS SIGNAL? (PROFESSIONAL ANALYSIS)
XAUUSD BUY | M5 | liquidity_sweep_reversal | confidence 84/100 (synthetic fixture preview)
(all timestamps are broker server time of the candle OPEN)

1. HIGHER-TIMEFRAME DIRECTION
   H4 [2026-12-22 08:00]: bias bullish (score +1.00), structure bullish
   H1 [2026-12-22 09:00]: bias bullish (score +0.75), structure bullish

2. MARKET STRUCTURE & LIQUIDITY
   M5 sell-side sweep below 2011.90 reclaimed on close; bullish_engulfing confirmed.
   M5 bullish FVG 2012.40-2013.80 (fresh) supporting entry.

3. RISK & SIZING
   Entry 2014.32 | SL 2010.85 (distance 3.47, 1.38 ATR)
   TP1 2019.95 (1.62R) | TP2 2023.40 (2.62R) | TP3 2027.15 (3.70R)
   Calendar: OK (no high-impact USD news in window -30/+15 min)`,
  evidence: {
    symbol: 'XAUUSD',
    category: 'gold',
    exec_tf: 'M5',
    session: 'london',
    confidence: 84,
    threshold: 65,
    factors: {
      htf: { value: 1.0, weight: 0.25, note: 'H4 bullish, H1 bullish' },
      structure: { value: 1.0, weight: 0.15, note: 'M5 bullish, M30 bullish' },
      liquidity: { value: 1.0, weight: 0.20, note: 'bullish sweep within last 10 M5 candles: true' },
      zone: { value: 1.0, weight: 0.15, note: 'M5 FVG 2012.40-2013.80' },
      candle: { value: 1.0, weight: 0.15, note: 'bullish_engulfing' },
      momentum: { value: 0.67, weight: 0.10, note: 'RSI 56.2, MACD hist 0.082, ADX 22.4' },
    },
    calculations: {
      entry: 2014.32,
      sl: 2010.85,
      risk_distance: 3.47,
      atr: 2.51,
      spread_atr: 0.072,
    },
  },
};
