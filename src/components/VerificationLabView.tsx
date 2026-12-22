import { useMemo, useState } from 'react';
import {
  calcPositionSize,
  classifySymbol,
  coreNameFixed,
  coreNameOriginal,
  jsonableFixed,
  jsonableOriginal,
  newsCurrenciesFixed,
  newsCurrenciesOriginal,
  scoreMomentumCheck,
  simulateFlatRsiAdx,
  simulateUtcDayBoundary,
  validateSettingsComparison,
} from '../utils/verificationEngine';

type LabId = 'news' | 'utc' | 'indicators' | 'scoring' | 'jsonable' | 'settings' | 'symbols' | 'lifecycle';

interface VerificationLabViewProps {
  initialLab?: LabId;
}

const LAB_TABS: Array<{ id: LabId; label: string }> = [
  { id: 'news', label: 'News Currencies' },
  { id: 'utc', label: 'UTC Offset Sign' },
  { id: 'indicators', label: 'Flat RSI / ADX' },
  { id: 'scoring', label: 'Neutral Scoring' },
  { id: 'jsonable', label: 'Float Precision' },
  { id: 'settings', label: 'Validator Fuzz' },
  { id: 'symbols', label: 'Symbol Parser' },
  { id: 'lifecycle', label: 'Position Sizing' },
];

const FUZZ_PRESETS: Array<{ label: string; payload: string }> = [
  {
    label: 'Boolean weight bypass',
    payload: JSON.stringify(
      { weights: { htf: true, structure: 0, liquidity: 0, zone: 0, candle: 0, momentum: 0 } },
      null,
      2,
    ),
  },
  {
    label: 'Invalid profile exec_tf',
    payload: JSON.stringify({ profiles: { default: { exec_tf: 'H99', sl_atr_min: 5, sl_atr_max: 2 } } }, null, 2),
  },
  {
    label: 'Backtest step = 0 hang',
    payload: JSON.stringify({ symbol: 'XAUUSD', bars: 5000, step: 0 }, null, 2),
  },
  {
    label: 'Malformed JSON',
    payload: '{"risk_pct": 1.0, bad json',
  },
  {
    label: 'Valid gold profile',
    payload: JSON.stringify({ profiles: { gold: { exec_tf: 'M5', max_spread_atr: 0.2, sl_atr_min: 1.0, sl_atr_max: 3.0 } } }, null, 2),
  },
];

export function VerificationLabView({ initialLab = 'news' }: VerificationLabViewProps) {
  const [tab, setTab] = useState<LabId>(initialLab);

  // News currencies state
  const [newsInput, setNewsInput] = useState('US30');
  // UTC offset state
  const [utcHour, setUtcHour] = useState(14);
  const [offsetHours, setOffsetHours] = useState(3);
  // Indicator state
  const [marketMode, setMarketMode] = useState<'flat' | 'uptrend' | 'downtrend'>('flat');
  // Scoring state
  const [scoreDir, setScoreDir] = useState<'buy' | 'sell'>('sell');
  const [scoreRsi, setScoreRsi] = useState(50);
  const [scoreMacd, setScoreMacd] = useState(0);
  const [scoreAdx, setScoreAdx] = useState(22);
  const [scorePlusDi, setScorePlusDi] = useState(18);
  const [scoreMinusDi, setScoreMinusDi] = useState(18);
  // Float precision state
  const [tinyVal, setTinyVal] = useState('0.00000042');
  // Validator state
  const [fuzzJson, setFuzzJson] = useState(FUZZ_PRESETS[0].payload);
  // Symbol parser state
  const [rawSymbol, setRawSymbol] = useState('MICROEURUSD');
  // Position size state
  const [balance, setBalance] = useState(10000);
  const [riskPct, setRiskPct] = useState(0.5);
  const [entryPx, setEntryPx] = useState(2014.32);
  const [slPx, setSlPx] = useState(2010.85);
  const [tickSize, setTickSize] = useState(0.01);
  const [tickValue, setTickValue] = useState(1.0);
  const [volMin, setVolMin] = useState(0.01);
  const [volStep, setVolStep] = useState(0.01);

  const newsOrig = newsCurrenciesOriginal(newsInput);
  const newsFix = newsCurrenciesFixed(newsInput);
  const utcSim = simulateUtcDayBoundary(utcHour, offsetHours);
  const indSim = simulateFlatRsiAdx(marketMode);
  const scoreSim = scoreMomentumCheck(scoreDir, scoreRsi, scoreMacd, scoreAdx, scorePlusDi, scoreMinusDi);
  const parsedFloat = Number(tinyVal);
  const jOrig = jsonableOriginal(parsedFloat);
  const jFix = jsonableFixed(parsedFloat);
  const fuzzOut = useMemo(() => validateSettingsComparison(fuzzJson), [fuzzJson]);
  const symOrig = coreNameOriginal(rawSymbol);
  const symFix = coreNameFixed(rawSymbol);
  const posOut = calcPositionSize({
    balance,
    riskPct,
    entry: entryPx,
    sl: slPx,
    tickSize,
    tickValue,
    volumeMin: volMin,
    volumeStep: volStep,
  });

  return (
    <div className="space-y-6">
      <div className="space-y-1.5">
        <h1 className="text-xl font-semibold text-slate-100">Interactive Verification Lab</h1>
        <p className="text-sm text-slate-400">
          Direct TypeScript ports of the original and patched APEX FX functions. Reproduce each bug and confirm the exact fix in real time.
        </p>
      </div>

      <div className="flex flex-wrap gap-1 p-1 bg-[#10141b] border border-[#1f2633] rounded-md">
        {LAB_TABS.map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={`px-3 py-1.5 text-xs font-medium rounded transition-colors whitespace-nowrap shrink-0 ${
              tab === t.id ? 'bg-[#202735] text-slate-100' : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === 'news' && (
        <div className="bg-[#10141b] border border-[#1f2633] rounded-lg p-6 space-y-5">
          <div className="space-y-2">
            <label className="block text-xs font-medium text-slate-300">Instrument symbol</label>
            <div className="flex flex-wrap gap-2">
              <input
                type="text"
                value={newsInput}
                onChange={(e) => setNewsInput(e.target.value)}
                className="bg-[#0b0e13] border border-[#263042] rounded-md px-3 py-2 text-sm font-mono text-slate-100 w-56 focus:outline-none focus:border-emerald-500"
              />
              {['US30', 'US500', 'USTEC', 'UK100', 'GER40', 'JP225', 'AUS200', 'XAUUSD', 'EURGBP'].map((sym) => (
                <button
                  key={sym}
                  onClick={() => setNewsInput(sym)}
                  className="px-2.5 py-1.5 text-xs font-mono rounded border border-[#263042] text-slate-300 hover:bg-[#19202d]"
                >
                  {sym}
                </button>
              ))}
            </div>
          </div>

          <div className="grid sm:grid-cols-2 gap-4">
            <div className="p-4 rounded-md bg-[#180f12] border border-red-900/40 space-y-1">
              <div className="text-xs font-mono text-red-400">Original news_currencies()</div>
              <div className="text-lg font-mono text-slate-100">[{newsOrig.map((c) => `"${c}"`).join(', ')}]</div>
              <div className="text-xs text-slate-400">
                {JSON.stringify(newsOrig) !== JSON.stringify(newsFix)
                  ? 'Mismatch: single-letter "U" lookup misclassified this instrument as GBP news.'
                  : 'Matches patched result for this symbol.'}
              </div>
            </div>
            <div className="p-4 rounded-md bg-[#0d1714] border border-emerald-900/40 space-y-1">
              <div className="text-xs font-mono text-emerald-400">Patched news_currencies()</div>
              <div className="text-lg font-mono text-slate-100">[{newsFix.map((c) => `"${c}"`).join(', ')}]</div>
              <div className="text-xs text-slate-400">Uses explicit regional prefixes (UK → GBP, US* → USD, AUS → AUD).</div>
            </div>
          </div>
        </div>
      )}

      {tab === 'utc' && (
        <div className="bg-[#10141b] border border-[#1f2633] rounded-lg p-6 space-y-5">
          <div className="grid sm:grid-cols-2 gap-6">
            <div className="space-y-2">
              <div className="flex justify-between text-xs">
                <span className="text-slate-300">Broker UTC offset (hours)</span>
                <span className="font-mono text-slate-100 tabular-nums">{offsetHours >= 0 ? `+${offsetHours}` : offsetHours}h</span>
              </div>
              <input
                type="range"
                min={-5}
                max={9}
                step={1}
                value={offsetHours}
                onChange={(e) => setOffsetHours(Number(e.target.value))}
                className="w-full accent-emerald-500"
              />
            </div>
            <div className="space-y-2">
              <div className="flex justify-between text-xs">
                <span className="text-slate-300">Current UTC hour</span>
                <span className="font-mono text-slate-100 tabular-nums">{String(utcHour).padStart(2, '0')}:00 UTC</span>
              </div>
              <input
                type="range"
                min={0}
                max={23}
                step={1}
                value={utcHour}
                onChange={(e) => setUtcHour(Number(e.target.value))}
                className="w-full accent-emerald-500"
              />
            </div>
          </div>

          <div className="grid sm:grid-cols-3 gap-4 text-xs font-mono tabular-nums">
            <div className="p-4 rounded-md bg-[#0b0e13] border border-[#1f2633] space-y-1">
              <div className="text-slate-500 font-sans">True UTC midnight</div>
              <div className="text-sm text-slate-100">{utcSim.utcDay0Iso}</div>
            </div>
            <div className="p-4 rounded-md bg-[#180f12] border border-red-900/40 space-y-1">
              <div className="text-red-400 font-sans">Original query floor (today0 - offset)</div>
              <div className="text-sm text-slate-100">{utcSim.originalServerStart}</div>
            </div>
            <div className="p-4 rounded-md bg-[#0d1714] border border-emerald-900/40 space-y-1">
              <div className="text-emerald-400 font-sans">Patched query floor (today0 + offset)</div>
              <div className="text-sm text-slate-100">{utcSim.fixedServerStart}</div>
            </div>
          </div>

          <div className="text-xs text-slate-300">
            Error window between original and patched server-clock boundary:{' '}
            <span className={`font-mono font-semibold ${utcSim.miscounted ? 'text-red-400' : 'text-emerald-400'}`}>
              {utcSim.driftHours > 0 ? `+${utcSim.driftHours}` : utcSim.driftHours} hours
            </span>
          </div>
        </div>
      )}

      {tab === 'indicators' && (
        <div className="bg-[#10141b] border border-[#1f2633] rounded-lg p-6 space-y-5">
          <div className="flex gap-2">
            {(['flat', 'uptrend', 'downtrend'] as const).map((m) => (
              <button
                key={m}
                onClick={() => setMarketMode(m)}
                className={`px-3 py-1.5 text-xs font-medium rounded border capitalize ${
                  marketMode === m
                    ? 'bg-[#202735] border-emerald-600/60 text-slate-100'
                    : 'bg-[#0b0e13] border-[#263042] text-slate-400'
                }`}
              >
                {m} market
              </button>
            ))}
          </div>

          <div className="grid sm:grid-cols-2 gap-4">
            <div className="p-4 rounded-md bg-[#180f12] border border-red-900/40 space-y-2 text-xs font-mono tabular-nums">
              <div className="text-red-400 font-sans font-medium">Original indicators</div>
              <div className="text-slate-100">RSI(14): <span className="text-base">{indSim.originalRsi.toFixed(1)}</span></div>
              <div className="text-slate-100">ADX(14): {indSim.originalAdx}</div>
            </div>
            <div className="p-4 rounded-md bg-[#0d1714] border border-emerald-900/40 space-y-2 text-xs font-mono tabular-nums">
              <div className="text-emerald-400 font-sans font-medium">Patched indicators</div>
              <div className="text-slate-100">RSI(14): <span className="text-base">{indSim.fixedRsi.toFixed(1)}</span></div>
              <div className="text-slate-100">ADX(14): {indSim.fixedAdx}</div>
            </div>
          </div>
          <p className="text-xs text-slate-400">{indSim.note}</p>
        </div>
      )}

      {tab === 'scoring' && (
        <div className="bg-[#10141b] border border-[#1f2633] rounded-lg p-6 space-y-5">
          <div className="grid sm:grid-cols-3 lg:grid-cols-6 gap-3 text-xs">
            <label className="space-y-1">
              <span className="text-slate-400">Direction</span>
              <select
                value={scoreDir}
                onChange={(e) => setScoreDir(e.target.value as 'buy' | 'sell')}
                className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100"
              >
                <option value="sell">sell</option>
                <option value="buy">buy</option>
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">RSI(14)</span>
              <input type="number" value={scoreRsi} onChange={(e) => setScoreRsi(Number(e.target.value))} className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100" />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">MACD hist</span>
              <input type="number" step="0.01" value={scoreMacd} onChange={(e) => setScoreMacd(Number(e.target.value))} className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100" />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">ADX(14)</span>
              <input type="number" value={scoreAdx} onChange={(e) => setScoreAdx(Number(e.target.value))} className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100" />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">+DI</span>
              <input type="number" value={scorePlusDi} onChange={(e) => setScorePlusDi(Number(e.target.value))} className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100" />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">-DI</span>
              <input type="number" value={scoreMinusDi} onChange={(e) => setScoreMinusDi(Number(e.target.value))} className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100" />
            </label>
          </div>

          <div className="grid sm:grid-cols-2 gap-4 text-xs font-mono tabular-nums">
            <div className="p-4 rounded-md bg-[#180f12] border border-red-900/40 space-y-1">
              <div className="text-red-400 font-sans font-medium">Original momentum factor</div>
              <div className="text-lg text-slate-100">{scoreSim.origCount} / 3 agreed ({((scoreSim.origCount / 3) * 100).toFixed(1)}%)</div>
              <div className="text-slate-400">Flags: [{scoreSim.origAgree.map(String).join(', ')}]</div>
            </div>
            <div className="p-4 rounded-md bg-[#0d1714] border border-emerald-900/40 space-y-1">
              <div className="text-emerald-400 font-sans font-medium">Patched momentum factor</div>
              <div className="text-lg text-slate-100">{scoreSim.fixedCount} / 3 agreed ({((scoreSim.fixedCount / 3) * 100).toFixed(1)}%)</div>
              <div className="text-slate-400">Flags: [{scoreSim.fixedAgree.map(String).join(', ')}]</div>
            </div>
          </div>
          <p className="text-xs text-slate-400">
            Notice that at exact neutrality (RSI=50, MACD=0, +DI=-DI) on a SELL setup, the original logic falsely awarded 3 / 3 momentum agreement.
          </p>
        </div>
      )}

      {tab === 'jsonable' && (
        <div className="bg-[#10141b] border border-[#1f2633] rounded-lg p-6 space-y-5">
          <div className="flex flex-wrap gap-2 items-center">
            <input
              type="text"
              value={tinyVal}
              onChange={(e) => setTinyVal(e.target.value)}
              className="bg-[#0b0e13] border border-[#263042] rounded-md px-3 py-2 text-sm font-mono text-slate-100 w-56 focus:outline-none focus:border-emerald-500"
            />
            {['0.00000042', '0.00000008', '0.0002543', 'NaN', 'Infinity'].map((preset) => (
              <button
                key={preset}
                onClick={() => setTinyVal(preset)}
                className="px-2.5 py-1.5 text-xs font-mono rounded border border-[#263042] text-slate-300 hover:bg-[#19202d]"
              >
                {preset}
              </button>
            ))}
          </div>
          <div className="grid sm:grid-cols-2 gap-4 text-xs font-mono tabular-nums">
            <div className="p-4 rounded-md bg-[#180f12] border border-red-900/40 space-y-1">
              <div className="text-red-400 font-sans font-medium">Original jsonable() (round 6)</div>
              <div className="text-lg text-slate-100">{jOrig}</div>
              <div className="text-slate-400">
                {jOrig === '0' && parsedFloat !== 0 ? 'Truncated to zero — risks ZeroDivisionError in explain().' : 'No zero-truncation on this input.'}
              </div>
            </div>
            <div className="p-4 rounded-md bg-[#0d1714] border border-emerald-900/40 space-y-1">
              <div className="text-emerald-400 font-sans font-medium">Patched jsonable() (8 sig digits &lt; 1e-4)</div>
              <div className="text-lg text-slate-100">{jFix}</div>
              <div className="text-slate-400">Preserves meaningful indicator precision for small FX values.</div>
            </div>
          </div>
        </div>
      )}

      {tab === 'settings' && (
        <div className="bg-[#10141b] border border-[#1f2633] rounded-lg p-6 space-y-4">
          <div className="flex flex-wrap gap-2">
            {FUZZ_PRESETS.map((p) => (
              <button
                key={p.label}
                onClick={() => setFuzzJson(p.payload)}
                className="px-2.5 py-1.5 text-xs rounded border border-[#263042] text-slate-300 hover:bg-[#19202d]"
              >
                {p.label}
              </button>
            ))}
          </div>
          <textarea
            rows={8}
            value={fuzzJson}
            onChange={(e) => setFuzzJson(e.target.value)}
            className="w-full bg-[#0b0e13] border border-[#263042] rounded-md p-3 text-xs font-mono text-slate-100 focus:outline-none focus:border-emerald-500"
          />
          <div className="grid sm:grid-cols-2 gap-4 text-xs">
            <div className="p-4 rounded-md bg-[#180f12] border border-red-900/40 space-y-1">
              <div className="text-red-400 font-medium">Original validator</div>
              <div className="font-mono text-slate-100 break-words">{fuzzOut.originalResult}</div>
            </div>
            <div className="p-4 rounded-md bg-[#0d1714] border border-emerald-900/40 space-y-1">
              <div className="text-emerald-400 font-medium">Patched validator</div>
              <div className="font-mono text-slate-100 break-words">{fuzzOut.fixedResult}</div>
            </div>
          </div>
        </div>
      )}

      {tab === 'symbols' && (
        <div className="bg-[#10141b] border border-[#1f2633] rounded-lg p-6 space-y-5">
          <div className="flex flex-wrap gap-2 items-center">
            <input
              type="text"
              value={rawSymbol}
              onChange={(e) => setRawSymbol(e.target.value)}
              className="bg-[#0b0e13] border border-[#263042] rounded-md px-3 py-2 text-sm font-mono text-slate-100 w-56 focus:outline-none focus:border-emerald-500"
            />
            {['MICROEURUSD', 'EUR/USD', 'XAU_USD', 'm.GBPUSD.pro', 'DE40Cash', 'US30'].map((s) => (
              <button
                key={s}
                onClick={() => setRawSymbol(s)}
                className="px-2.5 py-1.5 text-xs font-mono rounded border border-[#263042] text-slate-300 hover:bg-[#19202d]"
              >
                {s}
              </button>
            ))}
          </div>
          <div className="grid sm:grid-cols-2 gap-4 text-xs font-mono">
            <div className="p-4 rounded-md bg-[#180f12] border border-red-900/40 space-y-1">
              <div className="text-red-400 font-sans font-medium">Original core_name() / classify()</div>
              <div className="text-lg text-slate-100">{symOrig}</div>
              <div className="text-slate-400">category: {classifySymbol(symOrig)}</div>
            </div>
            <div className="p-4 rounded-md bg-[#0d1714] border border-emerald-900/40 space-y-1">
              <div className="text-emerald-400 font-sans font-medium">Patched core_name() / classify()</div>
              <div className="text-lg text-slate-100">{symFix}</div>
              <div className="text-slate-400">category: {classifySymbol(symFix)}</div>
            </div>
          </div>
        </div>
      )}

      {tab === 'lifecycle' && (
        <div className="bg-[#10141b] border border-[#1f2633] rounded-lg p-6 space-y-5">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
            <label className="space-y-1">
              <span className="text-slate-400">Balance ($)</span>
              <input type="number" value={balance} onChange={(e) => setBalance(Number(e.target.value))} className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100 tabular-nums" />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">Risk (%)</span>
              <input type="number" step="0.1" value={riskPct} onChange={(e) => setRiskPct(Number(e.target.value))} className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100 tabular-nums" />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">Entry</span>
              <input type="number" step="0.01" value={entryPx} onChange={(e) => setEntryPx(Number(e.target.value))} className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100 tabular-nums" />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">Stop Loss</span>
              <input type="number" step="0.01" value={slPx} onChange={(e) => setSlPx(Number(e.target.value))} className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100 tabular-nums" />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">Tick size</span>
              <input type="number" step="0.001" value={tickSize} onChange={(e) => setTickSize(Number(e.target.value))} className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100 tabular-nums" />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">Tick value ($)</span>
              <input type="number" step="0.1" value={tickValue} onChange={(e) => setTickValue(Number(e.target.value))} className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100 tabular-nums" />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">Volume min</span>
              <input type="number" step="0.01" value={volMin} onChange={(e) => setVolMin(Number(e.target.value))} className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100 tabular-nums" />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">Volume step</span>
              <input type="number" step="0.01" value={volStep} onChange={(e) => setVolStep(Number(e.target.value))} className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100 tabular-nums" />
            </label>
          </div>

          <div className="grid sm:grid-cols-4 gap-3 text-xs font-mono tabular-nums pt-1">
            <div className="p-3.5 rounded-md bg-[#0b0e13] border border-[#1f2633]">
              <div className="text-slate-500 font-sans">Sized lots</div>
              <div className="text-xl text-emerald-400 mt-1">{posOut.lots}</div>
            </div>
            <div className="p-3.5 rounded-md bg-[#0b0e13] border border-[#1f2633]">
              <div className="text-slate-500 font-sans">Risk amount</div>
              <div className="text-xl text-slate-100 mt-1">${posOut.riskAmount.toFixed(2)}</div>
            </div>
            <div className="p-3.5 rounded-md bg-[#0b0e13] border border-[#1f2633]">
              <div className="text-slate-500 font-sans">Actual risk %</div>
              <div className="text-xl text-slate-100 mt-1">{posOut.riskPctActual}%</div>
            </div>
            <div className="p-3.5 rounded-md bg-[#0b0e13] border border-[#1f2633]">
              <div className="text-slate-500 font-sans">Loss per lot</div>
              <div className="text-xl text-slate-100 mt-1">${posOut.lossPerLot.toFixed(2)}</div>
            </div>
          </div>
          {posOut.note && <div className="text-xs text-amber-400">{posOut.note}</div>}
        </div>
      )}
    </div>
  );
}
