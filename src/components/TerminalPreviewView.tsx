import { useState } from 'react';
import { FIXTURE_SAMPLE_SIGNAL, FIXTURE_SCANNER_ROWS } from '../data/auditData';
import { calcPositionSize } from '../utils/verificationEngine';

type ModalTab = 'quick' | 'professional' | 'events' | 'evidence';

export function TerminalPreviewView() {
  const [selectedRow, setSelectedRow] = useState<number>(0);
  const [modalOpen, setModalOpen] = useState(false);
  const [modalTab, setModalTab] = useState<ModalTab>('quick');
  const [categoryFilter, setCategoryFilter] = useState('');
  const [calcEntry, setCalcEntry] = useState(2014.32);
  const [calcSl, setCalcSl] = useState(2010.85);
  const [calcBal, setCalcBal] = useState(10000);

  const visibleRows = categoryFilter
    ? FIXTURE_SCANNER_ROWS.filter((r) => r.category === categoryFilter)
    : FIXTURE_SCANNER_ROWS;

  const activeRow = visibleRows[selectedRow] ?? visibleRows[0] ?? null;

  const sizing = calcPositionSize({
    balance: calcBal,
    riskPct: 0.5,
    entry: calcEntry,
    sl: calcSl,
    tickSize: 0.01,
    tickValue: 1.0,
    volumeMin: 0.01,
    volumeStep: 0.01,
  });

  const modalContent =
    modalTab === 'quick'
      ? FIXTURE_SAMPLE_SIGNAL.quick
      : modalTab === 'professional'
        ? FIXTURE_SAMPLE_SIGNAL.professional
        : modalTab === 'events'
          ? FIXTURE_SAMPLE_SIGNAL.events
              .map((ev) => `${new Date(ev.ts * 1000).toISOString().replace('T', ' ').slice(0, 16)}  [${ev.status}]  @ ${ev.price}  —  ${ev.note}`)
              .join('\n')
          : JSON.stringify(FIXTURE_SAMPLE_SIGNAL.evidence, null, 2);

  return (
    <div className="space-y-6">
      <div className="space-y-1.5">
        <div className="flex flex-wrap items-center gap-2 text-xs text-slate-400">
          <span>Interactive preview</span>
          <span aria-hidden="true">·</span>
          <span>Synthetic fixture data</span>
          <span aria-hidden="true">·</span>
          <span>Mirrors upgraded DASHBOARD_HTML inside apex_fx_improved.py</span>
        </div>
        <h1 className="text-xl font-semibold text-slate-100">Upgraded Embedded Terminal Preview</h1>
        <p className="text-sm text-slate-400 max-w-3xl">
          Demonstrates the UI fixes shipped inside the patched Python file: clickable NO TRADE row reasons,
          13-column signal table alignment, 4-tab signal modal (Quick, Professional, Lifecycle, Evidence JSON),
          and the built-in Position Size Calculator &amp; Backtest view.
        </p>
      </div>

      <section className="bg-[#10141b] border border-[#1f2633] rounded-lg overflow-hidden">
        <div className="px-5 py-3.5 border-b border-[#1f2633] flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <h2 className="text-sm font-semibold text-slate-100">Market Scanner</h2>
            <span className="text-xs text-slate-500">Click any row to inspect NO TRADE / gate rationale</span>
          </div>
          <select
            aria-label="Filter category"
            value={categoryFilter}
            onChange={(e) => {
              setCategoryFilter(e.target.value);
              setSelectedRow(0);
            }}
            className="bg-[#0b0e13] border border-[#263042] rounded-md px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="">All categories</option>
            <option value="gold">gold</option>
            <option value="major">major</option>
            <option value="index">index</option>
          </select>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-[#1f2633] text-slate-500">
                <th className="text-left font-medium px-4 py-2.5">Symbol</th>
                <th className="text-left font-medium px-3 py-2.5">TF</th>
                <th className="text-right font-medium px-3 py-2.5">Price</th>
                <th className="text-right font-medium px-3 py-2.5">Spread</th>
                <th className="text-left font-medium px-3 py-2.5">Bias H4/H1/M30/M15/M5</th>
                <th className="text-left font-medium px-3 py-2.5">Structure</th>
                <th className="text-right font-medium px-3 py-2.5">Score</th>
                <th className="text-left font-medium px-4 py-2.5">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#1a202c] tabular-nums">
              {visibleRows.map((row, idx) => (
                <tr
                  key={row.symbol}
                  onClick={() => setSelectedRow(idx)}
                  className={`cursor-pointer transition-colors ${
                    activeRow?.symbol === row.symbol ? 'bg-[#171e2b]' : 'hover:bg-[#141923]'
                  }`}
                >
                  <td className="px-4 py-3 font-mono font-medium text-slate-100">{row.symbol}</td>
                  <td className="px-3 py-3 font-mono text-slate-400">{row.exec_tf}</td>
                  <td className="px-3 py-3 font-mono text-right text-slate-200">{row.price}</td>
                  <td className="px-3 py-3 font-mono text-right text-slate-400">{row.spread}</td>
                  <td className="px-3 py-3 font-mono text-slate-300">
                    {Object.entries(row.bias).map(([tf, v]) => (
                      <span
                        key={tf}
                        className={`mr-2 ${
                          v === 'bullish' ? 'text-emerald-400' : v === 'bearish' ? 'text-red-400' : 'text-slate-500'
                        }`}
                      >
                        {tf}:{v[0].toUpperCase()}
                      </span>
                    ))}
                  </td>
                  <td className="px-3 py-3 text-slate-300">{row.structure}</td>
                  <td className="px-3 py-3 font-mono text-right text-slate-200">{row.quality}</td>
                  <td className="px-4 py-3 text-slate-200">
                    {row.status}
                    {row.direction && (
                      <span className={`ml-1.5 font-semibold ${row.direction === 'buy' ? 'text-emerald-400' : 'text-red-400'}`}>
                        {row.direction.toUpperCase()}
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {activeRow && (
          <div className="px-5 py-3.5 border-t border-[#1f2633] bg-[#0c1016] text-xs text-slate-300">
            <span className="font-mono text-slate-100">{activeRow.symbol}</span> ({activeRow.status}):{' '}
            {activeRow.reasons.length ? activeRow.reasons.join(' · ') : 'Active confirmed signal setup.'}
          </div>
        )}
      </section>

      <div className="grid lg:grid-cols-12 gap-5 items-start">
        <section className="lg:col-span-7 bg-[#10141b] border border-[#1f2633] rounded-lg overflow-hidden">
          <div className="px-5 py-3.5 border-b border-[#1f2633] flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-100">Active Signal (13-column layout verified)</h2>
            <button
              onClick={() => {
                setModalTab('quick');
                setModalOpen(true);
              }}
              className="px-3 py-1.5 text-xs font-medium rounded bg-emerald-700 hover:bg-emerald-600 text-white whitespace-nowrap shrink-0"
            >
              Why this signal?
            </button>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-[#1f2633] text-slate-500">
                  <th className="text-left font-medium px-4 py-2.5">Pair</th>
                  <th className="text-left font-medium px-2 py-2.5">Dir</th>
                  <th className="text-left font-medium px-2 py-2.5">TF</th>
                  <th className="text-right font-medium px-2 py-2.5">Entry</th>
                  <th className="text-right font-medium px-2 py-2.5">SL</th>
                  <th className="text-right font-medium px-2 py-2.5">TP1</th>
                  <th className="text-right font-medium px-2 py-2.5">RR</th>
                  <th className="text-right font-medium px-2 py-2.5">Score</th>
                  <th className="text-left font-medium px-4 py-2.5">Status</th>
                </tr>
              </thead>
              <tbody className="font-mono tabular-nums">
                <tr>
                  <td className="px-4 py-3 text-slate-100">{FIXTURE_SAMPLE_SIGNAL.symbol}</td>
                  <td className="px-2 py-3 text-emerald-400 font-semibold">BUY</td>
                  <td className="px-2 py-3 text-slate-300">{FIXTURE_SAMPLE_SIGNAL.timeframe}</td>
                  <td className="px-2 py-3 text-right text-slate-200">{FIXTURE_SAMPLE_SIGNAL.entry.toFixed(2)}</td>
                  <td className="px-2 py-3 text-right text-red-400">{FIXTURE_SAMPLE_SIGNAL.sl.toFixed(2)}</td>
                  <td className="px-2 py-3 text-right text-emerald-400">{FIXTURE_SAMPLE_SIGNAL.tp1.toFixed(2)}</td>
                  <td className="px-2 py-3 text-right text-slate-200">{FIXTURE_SAMPLE_SIGNAL.rr.toFixed(2)}</td>
                  <td className="px-2 py-3 text-right text-slate-200">{FIXTURE_SAMPLE_SIGNAL.confidence}</td>
                  <td className="px-4 py-3 font-sans text-emerald-300">{FIXTURE_SAMPLE_SIGNAL.status}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <div className="px-5 py-3 border-t border-[#1f2633] text-xs text-slate-500">
            Click &ldquo;Why this signal?&rdquo; to preview the new Lifecycle and Evidence JSON modal tabs.
          </div>
        </section>

        <section className="lg:col-span-5 bg-[#10141b] border border-[#1f2633] rounded-lg p-5 space-y-4">
          <div className="space-y-1">
            <h2 className="text-sm font-semibold text-slate-100">Position Size Calculator (New UI Tab)</h2>
            <p className="text-xs text-slate-500">Wired to GET /api/risk/size inside apex_fx_improved.py.</p>
          </div>
          <div className="grid grid-cols-3 gap-2.5 text-xs">
            <label className="space-y-1">
              <span className="text-slate-400">Balance</span>
              <input
                type="number"
                value={calcBal}
                onChange={(e) => setCalcBal(Number(e.target.value))}
                className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100 tabular-nums"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">Entry</span>
              <input
                type="number"
                step="0.01"
                value={calcEntry}
                onChange={(e) => setCalcEntry(Number(e.target.value))}
                className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100 tabular-nums"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">Stop Loss</span>
              <input
                type="number"
                step="0.01"
                value={calcSl}
                onChange={(e) => setCalcSl(Number(e.target.value))}
                className="w-full bg-[#0b0e13] border border-[#263042] rounded px-2.5 py-1.5 font-mono text-slate-100 tabular-nums"
              />
            </label>
          </div>
          <div className="flex items-baseline justify-between pt-2 border-t border-[#1f2633] text-xs font-mono tabular-nums">
            <span className="text-slate-400 font-sans">XAUUSD 0.5% risk</span>
            <span className="text-emerald-400 text-base font-semibold">{sizing.lots} lots (${sizing.riskAmount.toFixed(2)})</span>
          </div>
        </section>
      </div>

      {modalOpen && (
        <div
          className="fixed inset-0 bg-black/75 z-50 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Signal evidence modal preview"
        >
          <div className="bg-[#10141b] border border-[#263042] rounded-lg w-full max-w-3xl overflow-hidden">
            <div className="px-4 py-3 border-b border-[#1f2633] flex flex-wrap items-center gap-2">
              {(['quick', 'professional', 'events', 'evidence'] as ModalTab[]).map((t) => (
                <button
                  key={t}
                  onClick={() => setModalTab(t)}
                  className={`px-3 py-1.5 text-xs font-medium rounded capitalize ${
                    modalTab === t ? 'bg-[#202735] text-slate-100' : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  {t === 'events' ? 'Lifecycle' : t === 'evidence' ? 'Evidence JSON' : `${t} analysis`}
                </button>
              ))}
              <button
                onClick={() => setModalOpen(false)}
                className="ml-auto px-3 py-1.5 text-xs rounded border border-[#2a3344] text-slate-300 hover:bg-[#1a212e]"
              >
                Close
              </button>
            </div>
            <pre className="p-5 text-xs font-mono text-slate-200 max-h-[65vh] overflow-auto whitespace-pre-wrap leading-relaxed">
              {modalContent}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
}
