import { useMemo, useState } from 'react';
import { Check, FlaskConical, Search } from 'lucide-react';
import { AUDIT_FINDINGS, MODULES, type Severity } from '../data/auditData';

interface InspectorViewProps {
  selectedId: string;
  onSelectId: (id: string) => void;
  reviewedIds: Record<string, boolean>;
  onToggleReviewed: (id: string) => void;
  onOpenLab: (labId: string) => void;
}

const SEVERITIES: Array<'All' | Severity> = ['All', 'Critical', 'High', 'Medium', 'Enhancement'];

const SEV_COLOR: Record<Severity, string> = {
  Critical: 'text-red-400',
  High: 'text-amber-400',
  Medium: 'text-sky-400',
  Enhancement: 'text-emerald-400',
};

export function InspectorView({
  selectedId,
  onSelectId,
  reviewedIds,
  onToggleReviewed,
  onOpenLab,
}: InspectorViewProps) {
  const [severityFilter, setSeverityFilter] = useState<'All' | Severity>('All');
  const [moduleFilter, setModuleFilter] = useState<string>('All');
  const [query, setQuery] = useState('');

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return AUDIT_FINDINGS.filter((item) => {
      if (severityFilter !== 'All' && item.severity !== severityFilter) return false;
      if (moduleFilter !== 'All' && item.module !== moduleFilter) return false;
      if (!q) return true;
      return (
        item.id.toLowerCase().includes(q) ||
        item.title.toLowerCase().includes(q) ||
        item.symbolName.toLowerCase().includes(q) ||
        item.module.toLowerCase().includes(q) ||
        item.summary.toLowerCase().includes(q)
      );
    });
  }, [severityFilter, moduleFilter, query]);

  const active = useMemo(
    () => filtered.find((f) => f.id === selectedId) ?? filtered[0] ?? null,
    [filtered, selectedId],
  );

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[220px] max-w-sm">
          <Search className="w-4 h-4 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search ID, symbol, function, or issue..."
            className="w-full bg-[#10141b] border border-[#1f2633] rounded-md pl-9 pr-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-emerald-500"
          />
        </div>

        <div className="flex items-center gap-1 p-1 bg-[#10141b] border border-[#1f2633] rounded-md overflow-x-auto">
          {SEVERITIES.map((sev) => (
            <button
              key={sev}
              onClick={() => setSeverityFilter(sev)}
              className={`px-2.5 py-1 text-xs font-medium rounded transition-colors whitespace-nowrap shrink-0 ${
                severityFilter === sev
                  ? 'bg-[#202735] text-slate-100'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              {sev}
            </button>
          ))}
        </div>

        <select
          aria-label="Filter by module"
          value={moduleFilter}
          onChange={(e) => setModuleFilter(e.target.value)}
          className="bg-[#10141b] border border-[#1f2633] rounded-md px-3 py-2 text-xs text-slate-200 focus:outline-none focus:border-emerald-500"
        >
          <option value="All">All modules</option>
          {MODULES.map((m) => (
            <option key={m} value={m}>
              {m}
            </option>
          ))}
        </select>

        <span className="text-xs text-slate-500 font-mono tabular-nums ml-auto">
          {filtered.length} shown
        </span>
      </div>

      <div className="grid lg:grid-cols-12 gap-5 items-start">
        <div className="lg:col-span-5 bg-[#10141b] border border-[#1f2633] rounded-lg divide-y divide-[#1a202c] max-h-[calc(100vh-220px)] overflow-y-auto">
          {filtered.length === 0 ? (
            <div className="p-8 text-center space-y-2">
              <div className="text-sm text-slate-300">No findings match the current filters.</div>
              <button
                onClick={() => {
                  setSeverityFilter('All');
                  setModuleFilter('All');
                  setQuery('');
                }}
                className="text-xs text-emerald-400 hover:text-emerald-300"
              >
                Reset filters
              </button>
            </div>
          ) : (
            filtered.map((item) => {
              const isSelected = active?.id === item.id;
              const isDone = Boolean(reviewedIds[item.id]);
              return (
                <button
                  key={item.id}
                  onClick={() => onSelectId(item.id)}
                  className={`w-full text-left px-4 py-3.5 transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-emerald-500 ${
                    isSelected ? 'bg-[#171e2b]' : 'hover:bg-[#141923]'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 text-xs font-mono">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className={SEV_COLOR[item.severity]}>{item.severity}</span>
                      <span aria-hidden="true" className="text-slate-600">·</span>
                      <span className="text-slate-400">{item.id}</span>
                      <span aria-hidden="true" className="text-slate-600">·</span>
                      <span className="text-slate-500 truncate">L{item.lineRef}</span>
                    </div>
                    {isDone && (
                      <span className="text-emerald-400 inline-flex items-center gap-1 shrink-0 font-sans">
                        <Check className="w-3 h-3" />
                        Reviewed
                      </span>
                    )}
                  </div>
                  <div className="mt-1.5 text-sm font-medium text-slate-100 leading-snug">
                    {item.title}
                  </div>
                  <div className="mt-1 text-xs text-slate-500 font-mono truncate">
                    {item.module} · {item.symbolName}
                  </div>
                </button>
              );
            })
          )}
        </div>

        <div className="lg:col-span-7">
          {!active ? (
            <div className="bg-[#10141b] border border-[#1f2633] rounded-lg p-10 text-center text-sm text-slate-500">
              Select a finding to inspect its root cause and exact patch diff.
            </div>
          ) : (
            <article className="bg-[#10141b] border border-[#1f2633] rounded-lg overflow-hidden">
              <div className="px-6 py-5 border-b border-[#1f2633] space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-2 text-xs font-mono">
                    <span className={`font-semibold ${SEV_COLOR[active.severity]}`}>{active.severity}</span>
                    <span aria-hidden="true" className="text-slate-600">·</span>
                    <span className="text-slate-300">{active.id}</span>
                    <span aria-hidden="true" className="text-slate-600">·</span>
                    <span className="text-slate-400">{active.module}</span>
                    <span aria-hidden="true" className="text-slate-600">·</span>
                    <span className="text-slate-400">line {active.lineRef}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    {active.interactiveLabId && (
                      <button
                        onClick={() => onOpenLab(active.interactiveLabId!)}
                        className="px-3 py-1.5 text-xs font-medium rounded-md border border-[#2a3344] text-slate-200 hover:bg-[#19202d] inline-flex items-center gap-1.5 whitespace-nowrap shrink-0"
                      >
                        <FlaskConical className="w-3.5 h-3.5 text-emerald-400" />
                        Test in Lab
                      </button>
                    )}
                    <button
                      onClick={() => onToggleReviewed(active.id)}
                      className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors whitespace-nowrap shrink-0 inline-flex items-center gap-1.5 ${
                        reviewedIds[active.id]
                          ? 'bg-emerald-900/60 text-emerald-200 border border-emerald-700/70'
                          : 'bg-[#1a212e] text-slate-200 border border-[#2a3344] hover:bg-[#222b3b]'
                      }`}
                    >
                      <Check className="w-3.5 h-3.5" />
                      {reviewedIds[active.id] ? 'Reviewed' : 'Mark reviewed'}
                    </button>
                  </div>
                </div>

                <div>
                  <h2 className="text-lg font-semibold text-slate-100 leading-snug">{active.title}</h2>
                  <p className="mt-1.5 text-sm text-slate-300 leading-relaxed">{active.summary}</p>
                </div>
              </div>

              <div className="px-6 py-5 grid sm:grid-cols-2 gap-5 border-b border-[#1f2633]">
                <div className="space-y-1.5">
                  <div className="text-xs font-medium text-slate-400">Root cause</div>
                  <p className="text-xs text-slate-300 leading-relaxed">{active.rootCause}</p>
                </div>
                <div className="space-y-1.5">
                  <div className="text-xs font-medium text-slate-400">System impact</div>
                  <p className="text-xs text-slate-300 leading-relaxed">{active.impact}</p>
                </div>
              </div>

              <div className="px-6 py-5 space-y-3 border-b border-[#1f2633]">
                <div className="flex items-center justify-between gap-2">
                  <div className="text-xs font-medium text-slate-300">Before vs. after patch</div>
                  <span className="text-xs font-mono text-slate-500">{active.symbolName}</span>
                </div>

                <div className="space-y-3">
                  <div>
                    <div className="text-xs text-red-400 font-mono mb-1">Original (apex_fx.py)</div>
                    <pre className="bg-[#180f12] border border-red-900/40 rounded-md p-3.5 text-xs text-red-100/90 overflow-x-auto leading-relaxed">
                      {active.beforeCode}
                    </pre>
                  </div>
                  <div>
                    <div className="text-xs text-emerald-400 font-mono mb-1">Patched (apex_fx_improved.py)</div>
                    <pre className="bg-[#0d1714] border border-emerald-900/40 rounded-md p-3.5 text-xs text-emerald-100/90 overflow-x-auto leading-relaxed">
                      {active.afterCode}
                    </pre>
                  </div>
                </div>
              </div>

              <div className="px-6 py-4 flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="text-slate-400">
                  Fix: <span className="text-slate-200">{active.fixSummary}</span>
                </div>
                <div className="font-mono text-slate-500 shrink-0">
                  Check: <span className="text-emerald-400">{active.regressionTest}</span>
                </div>
              </div>
            </article>
          )}
        </div>
      </div>
    </div>
  );
}
