import { useEffect, useState } from 'react';
import { Check, Copy, Download, Search } from 'lucide-react';

const CHECKLIST_STORAGE = 'apex_mt5_golive_checks_v1';

const CHECKLIST_ITEMS = [
  {
    id: 'python',
    title: 'Install Python 3.10+ (3.12 recommended) on Windows',
    detail: 'Tick "Add python.exe to PATH" during installation so start_apex_mt5.bat can launch it.',
  },
  {
    id: 'mt5',
    title: 'Open MetaTrader 5 and log in to your broker account',
    detail: 'Keep the MT5 terminal running on the same Windows PC. Confirm live ticking prices in Market Watch.',
  },
  {
    id: 'files',
    title: 'Place all 3 launch files in the same folder',
    detail: 'Put apex_fx_improved.py, start_apex_mt5.bat, and your existing .env file together (e.g. Desktop\\APEX_FX). Keep your existing .env so Telegram tokens stay intact.',
  },
  {
    id: 'offset',
    title: 'Set your broker SERVER_UTC_OFFSET_HOURS in .env',
    detail: 'Match Market Watch server clock minus UTC (e.g. 2 in winter / 3 in summer for most EET brokers).',
  },
  {
    id: 'launch',
    title: 'Double-click start_apex_mt5.bat',
    detail: 'First run installs numpy, pandas, fastapi, uvicorn, httpx, and MetaTrader5 automatically and opens the dashboard.',
  },
  {
    id: 'verify',
    title: 'Confirm MT5: LIVE and active session',
    detail: 'Check console pre-flight output or GET /api/preflight to verify connected status, active UTC session, and symbols count.',
  },
];

const ERROR_GUIDE = [
  {
    code: '-10004',
    issue: 'No IPC connection',
    fix: 'Open MetaTrader 5, log in to your broker, and keep the terminal window open before launching.',
  },
  {
    code: '-10003',
    issue: 'IPC initialize failed',
    fix: 'Run Python/start_apex_mt5.bat and MetaTrader 5 at the exact same privilege level (both standard or both Administrator).',
  },
  {
    code: '-10005',
    issue: 'IPC timeout',
    fix: 'Wait for MT5 to finish loading charts and connecting to the broker server, then let APEX auto-retry.',
  },
  {
    code: '-6',
    issue: 'Authorization failed',
    fix: 'Leave MT5_LOGIN/PASSWORD/SERVER blank in .env to attach to the already logged-in MT5 window, or verify credentials locally.',
  },
  {
    code: 'DATA STALE',
    issue: 'No fresh tick across probed symbols',
    fix: 'Usually weekend/market close or wrong SERVER_UTC_OFFSET_HOURS. Verify Market Watch shows moving quotes and check offset.',
  },
  {
    code: 'NO TRADE',
    issue: 'outside allowed sessions',
    fix: 'Default sessions are London (07-16 UTC) and New York (12-21 UTC). Enable Asia in Settings if scanning overnight.',
  },
  {
    code: 'NO TRADE',
    issue: 'spread > max_spread_atr',
    fix: 'Spread widened during rollover or news. Wait for normal liquidity or adjust max_spread_atr carefully in Settings.',
  },
  {
    code: 'UNAVAILABLE',
    issue: 'calendar feed unavailable',
    fix: 'External calendar feed timed out; engine backs off for 120s and warns (or blocks if news_unavailable=block).',
  },
];

export function Mt5SetupView() {
  const [checked, setChecked] = useState<Record<string, boolean>>(() => {
    try {
      const raw = localStorage.getItem(CHECKLIST_STORAGE);
      return raw ? (JSON.parse(raw) as Record<string, boolean>) : {};
    } catch {
      return {};
    }
  });

  const [utcOffset, setUtcOffset] = useState('2');
  const [staleSeconds, setStaleSeconds] = useState('30');
  const [scanInterval, setScanInterval] = useState('15');
  const [port, setPort] = useState('8000');
  const [mt5Path, setMt5Path] = useState('');
  const [shareAccount, setShareAccount] = useState(false);
  const [copiedEnv, setCopiedEnv] = useState(false);
  const [errorQuery, setErrorQuery] = useState('');
  const [previewAlert, setPreviewAlert] = useState<'buy' | 'sell' | null>(null);

  const playPreviewChime = () => {
    try {
      const AC = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      if (!AC) return;
      const ctx = new AC();
      [523.25, 659.25].forEach((freq, i) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'sine';
        osc.frequency.value = freq;
        gain.gain.setValueAtTime(0.08, ctx.currentTime + i * 0.14);
        gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + i * 0.14 + 0.3);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(ctx.currentTime + i * 0.14);
        osc.stop(ctx.currentTime + i * 0.14 + 0.32);
      });
    } catch {
      // Ignore blocked audio contexts
    }
  };

  const triggerPreviewAlert = (dir: 'buy' | 'sell') => {
    playPreviewChime();
    setPreviewAlert(dir);
  };

  useEffect(() => {
    try {
      localStorage.setItem(CHECKLIST_STORAGE, JSON.stringify(checked));
    } catch {
      // Ignore storage quota errors
    }
  }, [checked]);

  const toggle = (id: string) => setChecked((prev) => ({ ...prev, [id]: !prev[id] }));
  const doneCount = CHECKLIST_ITEMS.filter((item) => checked[item.id]).length;

  const envContent = [
    '# APEX FX Intelligence - Local Windows MT5 Configuration',
    '# Generated locally in your browser. Fill optional private fields yourself.',
    'API_KEY=',
    'APEX_ENV=production',
    `SERVER_UTC_OFFSET_HOURS=${utcOffset}`,
    `MT5_PATH=${mt5Path.trim()}`,
    '# Leave MT5_LOGIN/PASSWORD/SERVER blank when MT5 is already logged in:',
    'MT5_LOGIN=',
    'MT5_PASSWORD=',
    'MT5_SERVER=',
    `STALE_SECONDS=${staleSeconds}`,
    `SCAN_INTERVAL=${scanInterval}`,
    `MT5_SHARE_ACCOUNT=${shareAccount ? '1' : '0'}`,
    '# Optional Telegram alerts (keep private):',
    'TELEGRAM_BOT_TOKEN=',
    'TELEGRAM_CHAT_ID=',
    'TELEGRAM_STARTUP_PING=1',
    'CALENDAR_URL=https://nfs.faireconomy.media/ff_calendar_thisweek.json',
    'HOST=127.0.0.1',
    `PORT=${port}`,
    '',
  ].join('\n');

  const downloadEnv = () => {
    const blob = new Blob([envContent], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = '.env';
    a.click();
    URL.revokeObjectURL(url);
  };

  const copyEnv = async () => {
    try {
      await navigator.clipboard.writeText(envContent);
      setCopiedEnv(true);
      setTimeout(() => setCopiedEnv(false), 1800);
    } catch {
      setCopiedEnv(false);
    }
  };

  const filteredErrors = ERROR_GUIDE.filter((e) => {
    const q = errorQuery.trim().toLowerCase();
    if (!q) return true;
    return (
      e.code.toLowerCase().includes(q) ||
      e.issue.toLowerCase().includes(q) ||
      e.fix.toLowerCase().includes(q)
    );
  });

  return (
    <div className="space-y-7">
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2 text-xs text-slate-400">
          <span>Windows local terminal</span>
          <span aria-hidden="true">·</span>
          <span>Auto Market Watch selection</span>
          <span aria-hidden="true">·</span>
          <span>Multi-symbol health probe</span>
        </div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-100 [text-wrap:balance]">
          Ready to Connect MetaTrader 5 &amp; Go Live
        </h1>
        <p className="text-sm text-slate-400 max-w-3xl leading-relaxed">
          MetaTrader 5’s Python bridge runs locally on Windows alongside your open{' '}
          <span className="font-mono text-slate-200">terminal64.exe</span> (it cannot connect directly from a
          browser tab). The patched script now auto-selects discovered symbols in Market Watch, probes up to
          8 instruments before declaring stale data, prints a live pre-flight summary at launch, and exposes{' '}
          <span className="font-mono text-slate-200">GET /api/preflight</span>.
        </p>
      </div>

      {/* Download Launch Kit */}
      <section className="grid md:grid-cols-3 gap-4">
        <div className="bg-[#10141b] border border-[#1f2633] rounded-lg p-5 flex flex-col justify-between gap-4">
          <div className="space-y-1.5">
            <div className="text-xs font-mono text-emerald-400">1. Signal Engine</div>
            <div className="text-sm font-semibold text-slate-100">apex_fx_improved.py</div>
            <p className="text-xs text-slate-400 leading-relaxed">
              Full patched platform with MT5 auto-selection, thread lock, multi-symbol health probe, and upgraded dashboard.
            </p>
          </div>
          <a
            href="/apex_fx_improved.py"
            download="apex_fx_improved.py"
            className="px-3.5 py-2 text-xs font-medium rounded-md bg-emerald-600 hover:bg-emerald-500 text-white inline-flex items-center justify-center gap-1.5 transition-colors whitespace-nowrap"
          >
            <Download className="w-3.5 h-3.5" />
            Download apex_fx_improved.py
          </a>
        </div>

        <div className="bg-[#10141b] border border-[#1f2633] rounded-lg p-5 flex flex-col justify-between gap-4">
          <div className="space-y-1.5">
            <div className="text-xs font-mono text-sky-400">2. One-Click Launcher</div>
            <div className="text-sm font-semibold text-slate-100">start_apex_mt5.bat</div>
            <p className="text-xs text-slate-400 leading-relaxed">
              Verifies Python 3.10+, installs dependencies if missing, starts APEX next to MT5, and keeps errors visible.
            </p>
          </div>
          <a
            href="/start_apex_mt5.bat"
            download="start_apex_mt5.bat"
            className="px-3.5 py-2 text-xs font-medium rounded-md border border-[#2a3344] text-slate-100 hover:bg-[#19202d] inline-flex items-center justify-center gap-1.5 transition-colors whitespace-nowrap"
          >
            <Download className="w-3.5 h-3.5" />
            Download start_apex_mt5.bat
          </a>
        </div>

        <div className="bg-[#10141b] border border-[#1f2633] rounded-lg p-5 flex flex-col justify-between gap-4">
          <div className="space-y-1.5">
            <div className="text-xs font-mono text-amber-400">3. Config Template</div>
            <div className="text-sm font-semibold text-slate-100">apex.env.example</div>
            <p className="text-xs text-slate-400 leading-relaxed">
              Pre-formatted template for broker UTC offset, MT5 path, Telegram alerts, and calendar feed — zero secrets included.
            </p>
          </div>
          <a
            href="/apex.env.example"
            download="apex.env.example"
            className="px-3.5 py-2 text-xs font-medium rounded-md border border-[#2a3344] text-slate-100 hover:bg-[#19202d] inline-flex items-center justify-center gap-1.5 transition-colors whitespace-nowrap"
          >
            <Download className="w-3.5 h-3.5" />
            Download apex.env.example
          </a>
        </div>
      </section>

      <div className="grid lg:grid-cols-12 gap-6 items-start">
        {/* Local .env Builder */}
        <section className="lg:col-span-7 bg-[#10141b] border border-[#1f2633] rounded-lg p-5 space-y-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="text-sm font-semibold text-slate-100">Local .env Config Builder</h2>
            <span className="text-xs text-slate-500">Generated in-browser · passwords left blank</span>
          </div>

          <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
            <label className="space-y-1">
              <span className="text-slate-400">Broker UTC offset (h)</span>
              <input
                type="number"
                step="0.5"
                min={-14}
                max={14}
                value={utcOffset}
                onChange={(e) => setUtcOffset(e.target.value)}
                className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100 tabular-nums focus:outline-none focus:border-emerald-500"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">Stale limit (sec)</span>
              <input
                type="number"
                min={5}
                max={600}
                value={staleSeconds}
                onChange={(e) => setStaleSeconds(e.target.value)}
                className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100 tabular-nums focus:outline-none focus:border-emerald-500"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">Scan interval (sec)</span>
              <input
                type="number"
                min={1}
                max={3600}
                value={scanInterval}
                onChange={(e) => setScanInterval(e.target.value)}
                className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100 tabular-nums focus:outline-none focus:border-emerald-500"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">Dashboard port</span>
              <input
                type="number"
                min={1}
                max={65535}
                value={port}
                onChange={(e) => setPort(e.target.value)}
                className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100 tabular-nums focus:outline-none focus:border-emerald-500"
              />
            </label>
          </div>

          <div className="grid sm:grid-cols-12 gap-3 text-xs items-end">
            <label className="sm:col-span-8 space-y-1">
              <span className="text-slate-400">Optional MT5 terminal64.exe path</span>
              <input
                type="text"
                value={mt5Path}
                onChange={(e) => setMt5Path(e.target.value)}
                placeholder="C:\Program Files\MetaTrader 5\terminal64.exe"
                className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100 placeholder:text-slate-600 focus:outline-none focus:border-emerald-500"
              />
            </label>
            <label className="sm:col-span-4 inline-flex items-center gap-2 py-2 text-slate-300 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={shareAccount}
                onChange={(e) => setShareAccount(e.target.checked)}
                className="accent-emerald-500"
              />
              Show MT5 balance/equity
            </label>
          </div>

          <pre className="bg-[#0b0e13] border border-[#1f2633] rounded-md p-3.5 text-[11px] font-mono text-slate-300 overflow-x-auto leading-relaxed">
            {envContent}
          </pre>

          <div className="flex flex-wrap items-center gap-2.5">
            <button
              onClick={downloadEnv}
              className="px-3.5 py-2 text-xs font-medium rounded-md bg-emerald-600 hover:bg-emerald-500 text-white inline-flex items-center gap-1.5 whitespace-nowrap"
            >
              <Download className="w-3.5 h-3.5" />
              Download .env
            </button>
            <button
              onClick={copyEnv}
              className="px-3.5 py-2 text-xs font-medium rounded-md border border-[#2a3344] text-slate-200 hover:bg-[#19202d] inline-flex items-center gap-1.5 whitespace-nowrap"
            >
              {copiedEnv ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
              {copiedEnv ? 'Copied' : 'Copy .env'}
            </button>
          </div>
        </section>

        {/* Interactive Go-Live Checklist */}
        <section className="lg:col-span-5 bg-[#10141b] border border-[#1f2633] rounded-lg overflow-hidden">
          <div className="px-5 py-3.5 border-b border-[#1f2633] flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-100">Go-Live Checklist</h2>
            <span className="text-xs font-mono text-slate-400 tabular-nums">
              {doneCount}/{CHECKLIST_ITEMS.length}
            </span>
          </div>
          <div className="divide-y divide-[#1a202c]">
            {CHECKLIST_ITEMS.map((item, idx) => {
              const isDone = Boolean(checked[item.id]);
              return (
                <button
                  key={item.id}
                  onClick={() => toggle(item.id)}
                  className="w-full text-left px-5 py-3.5 hover:bg-[#141923] transition-colors flex items-start gap-3"
                >
                  <span
                    className={`mt-0.5 w-4 h-4 rounded border flex items-center justify-center shrink-0 ${
                      isDone
                        ? 'bg-emerald-600 border-emerald-500 text-white'
                        : 'border-[#334055] bg-[#0b0e13]'
                    }`}
                  >
                    {isDone && <Check className="w-3 h-3" />}
                  </span>
                  <div className="space-y-0.5 min-w-0">
                    <div className={`text-xs font-medium ${isDone ? 'text-slate-400 line-through' : 'text-slate-100'}`}>
                      {idx + 1}. {item.title}
                    </div>
                    <p className="text-xs text-slate-500 leading-relaxed">{item.detail}</p>
                  </div>
                </button>
              );
            })}
          </div>
        </section>
      </div>

      {/* Instant BUY / SELL Alerts & Telegram Setup */}
      <section className="bg-[#10141b] border border-[#1f2633] rounded-lg p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-1">
            <h2 className="text-sm font-semibold text-slate-100">Instant BUY / SELL Signal Alerts &amp; Telegram Delivery</h2>
            <p className="text-xs text-slate-400">
              When a confirmed setup passes all rules, the patched system plays a chime, pins an in-page BUY/SELL banner, fires a desktop notification, and sends the exact entry/SL/TP/lot message to Telegram.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={() => triggerPreviewAlert('buy')}
              className="px-3 py-1.5 text-xs font-medium rounded-md border border-emerald-700/70 text-emerald-300 hover:bg-emerald-950/40 whitespace-nowrap"
            >
              Preview BUY alert
            </button>
            <button
              onClick={() => triggerPreviewAlert('sell')}
              className="px-3 py-1.5 text-xs font-medium rounded-md border border-red-800/70 text-red-300 hover:bg-red-950/40 whitespace-nowrap"
            >
              Preview SELL alert
            </button>
          </div>
        </div>

        {previewAlert && (
          <div
            className={`rounded-md p-3.5 border text-xs flex flex-wrap items-center justify-between gap-3 ${
              previewAlert === 'buy'
                ? 'bg-[#0d1714] border-emerald-800/70 text-emerald-100'
                : 'bg-[#180f12] border-red-800/70 text-red-100'
            }`}
          >
            <div className="font-mono tabular-nums space-y-0.5">
              <div className="font-semibold">
                {previewAlert === 'buy' ? 'BUY XAUUSD (M5)' : 'SELL EURUSD (M15)'} — preview alert (not live)
              </div>
              <div className="text-slate-300">
                {previewAlert === 'buy'
                  ? 'Entry: 2014.32 · SL: 2010.85 · TP1: 2019.95 · TP2: 2023.40 · TP3: 2027.15 · RR 1:1.62 · 0.14 lots'
                  : 'Entry: 1.08420 · SL: 1.08650 · TP1: 1.08050 · TP2: 1.07800 · TP3: 1.07500 · RR 1:1.61 · 0.21 lots'}
              </div>
            </div>
            <button
              onClick={() => setPreviewAlert(null)}
              className="px-2.5 py-1 rounded border border-[#2a3344] text-slate-300 hover:bg-[#19202d]"
            >
              Dismiss
            </button>
          </div>
        )}

        <div className="grid md:grid-cols-3 gap-4 pt-1 text-xs">
          <div className="p-3.5 rounded-md bg-[#0b0e13] border border-[#1f2633] space-y-1">
            <div className="font-medium text-slate-200">1. Create a Telegram bot</div>
            <p className="text-slate-400 leading-relaxed">
              Open <span className="font-mono text-slate-200">@BotFather</span> in Telegram, run <span className="font-mono text-slate-200">/newbot</span>, and paste the token into <span className="font-mono text-slate-200">TELEGRAM_BOT_TOKEN</span> in your local <span className="font-mono text-slate-200">.env</span>.
            </p>
          </div>
          <div className="p-3.5 rounded-md bg-[#0b0e13] border border-[#1f2633] space-y-1">
            <div className="font-medium text-slate-200">2. Add your chat ID</div>
            <p className="text-slate-400 leading-relaxed">
              Send one message to your bot, then put your numeric chat ID into <span className="font-mono text-slate-200">TELEGRAM_CHAT_ID</span> inside the same local <span className="font-mono text-slate-200">.env</span> file.
            </p>
          </div>
          <div className="p-3.5 rounded-md bg-[#0b0e13] border border-[#1f2633] space-y-1">
            <div className="font-medium text-slate-200">3. Auto-tested on launch</div>
            <p className="text-slate-400 leading-relaxed">
              Keep your existing <span className="font-mono text-slate-200">.env</span> next to <span className="font-mono text-slate-200">apex_fx_improved.py</span> — startup sends one Telegram ping (set <span className="font-mono text-slate-200">TELEGRAM_STARTUP_PING=0</span> to mute) and shows exact API error details if anything fails. You can also click <span className="font-mono text-slate-200">Test alert</span> anytime.
            </p>
          </div>
        </div>
      </section>

      {/* MT5 Error Lookup */}
      <section className="bg-[#10141b] border border-[#1f2633] rounded-lg overflow-hidden">
        <div className="px-5 py-3.5 border-b border-[#1f2633] flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-semibold text-slate-100">MT5 Error &amp; Signal Diagnostics</h2>
          <div className="relative w-full sm:w-64">
            <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="text"
              value={errorQuery}
              onChange={(e) => setErrorQuery(e.target.value)}
              placeholder="Search code (e.g. -10004, STALE)..."
              className="w-full bg-[#0b0e13] border border-[#263042] rounded-md pl-8 pr-3 py-1.5 text-xs font-mono text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-emerald-500"
            />
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-[#1f2633] text-slate-500">
                <th className="text-left font-medium px-5 py-2.5">Code / State</th>
                <th className="text-left font-medium px-4 py-2.5">Meaning</th>
                <th className="text-left font-medium px-5 py-2.5">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#1a202c]">
              {filteredErrors.map((row) => (
                <tr key={row.code + row.issue} className="hover:bg-[#141923]">
                  <td className="px-5 py-3 font-mono text-amber-300 whitespace-nowrap">{row.code}</td>
                  <td className="px-4 py-3 text-slate-200 whitespace-nowrap">{row.issue}</td>
                  <td className="px-5 py-3 text-slate-400 leading-relaxed">{row.fix}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
