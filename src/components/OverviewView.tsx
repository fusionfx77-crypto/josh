import { ArrowRight, Download } from 'lucide-react';
import { AUDIT_FINDINGS, MODULES, PATCH_METRICS, type Severity } from '../data/auditData';

interface OverviewViewProps {
  reviewedIds: Record<string, boolean>;
  onOpenFinding: (id: string) => void;
  onNavigate: (tab: 'mt5' | 'inspector' | 'lab' | 'preview' | 'source') => void;
}

const SEVERITY_ORDER: Severity[] = ['Critical', 'High', 'Medium', 'Enhancement'];

const SEVERITY_META: Record<Severity, { color: string; bar: string; desc: string }> = {
  Critical: {
    color: 'text-red-400',
    bar: 'bg-red-500',
    desc: 'Logic corruption, hangs, thread races, or validation bypass',
  },
  High: {
    color: 'text-amber-400',
    bar: 'bg-amber-500',
    desc: 'Data loss, resource leaks, flat-market NaN, or skipped signals',
  },
  Medium: {
    color: 'text-sky-400',
    bar: 'bg-sky-500',
    desc: 'UI edge cases, encoding, SQLite pragmas, and error codes',
  },
  Enhancement: {
    color: 'text-emerald-400',
    bar: 'bg-emerald-500',
    desc: 'Parity features, secret hardening, and regression coverage',
  },
};

export function OverviewView({ reviewedIds, onOpenFinding, onNavigate }: OverviewViewProps) {
  const counts = SEVERITY_ORDER.reduce<Record<Severity, number>>(
    (acc, sev) => {
      acc[sev] = AUDIT_FINDINGS.filter((f) => f.severity === sev).length;
      return acc;
    },
    { Critical: 0, High: 0, Medium: 0, Enhancement: 0 },
  );

  const total = AUDIT_FINDINGS.length;
  const reviewedCount = AUDIT_FINDINGS.filter((f) => reviewedIds[f.id]).length;

  const moduleRows = MODULES.map((mod) => {
    const items = AUDIT_FINDINGS.filter((f) => f.module === mod);
    return {
      mod,
      total: items.length,
      critical: items.filter((f) => f.severity === 'Critical').length,
      high: items.filter((f) => f.severity === 'High').length,
      medium: items.filter((f) => f.severity === 'Medium').length,
      enhancement: items.filter((f) => f.severity === 'Enhancement').length,
    };
  });

  const criticalItems = AUDIT_FINDINGS.filter((f) => f.severity === 'Critical');

  return (
    <div className="space-y-8">
      <section className="space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-4">
          <div className="space-y-1.5">
            <h1 className="text-2xl font-semibold tracking-tight text-slate-100 [text-wrap:balance]">
              APEX FX Intelligence System Audit &amp; Patch Release
            </h1>
            <p className="text-sm text-slate-400 max-w-3xl leading-relaxed">
              Full static, concurrency, security, and logic review of the 3,558-line single-file
              MetaTrader 5 signal platform. Every verified defect has been patched directly inside{' '}
              <span className="font-mono text-slate-200">apex_fx_improved.py</span> and checked with{' '}
              {PATCH_METRICS.runtimeChecksPassed} automated runtime assertions.
            </p>
          </div>
          <div className="flex items-center gap-2 text-xs text-slate-400 tabular-nums shrink-0">
            <span>{reviewedCount} / {total} reviewed</span>
            <span aria-hidden="true">·</span>
            <span>{PATCH_METRICS.diffHunks} diff hunks</span>
          </div>
        </div>
      </section>

      <section className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-[#10141b] border border-[#1f2633] rounded-lg p-4">
          <div className="text-xs text-slate-400">Critical &amp; high bugs</div>
          <div className="mt-1.5 text-2xl font-semibold text-slate-100 font-mono tabular-nums">
            {counts.Critical + counts.High}
          </div>
          <div className="mt-1 text-xs text-slate-500 tabular-nums">
            {counts.Critical} critical · {counts.High} high
          </div>
        </div>

        <div className="bg-[#10141b] border border-[#1f2633] rounded-lg p-4">
          <div className="text-xs text-slate-400">Medium &amp; enhancements</div>
          <div className="mt-1.5 text-2xl font-semibold text-slate-100 font-mono tabular-nums">
            {counts.Medium + counts.Enhancement}
          </div>
          <div className="mt-1 text-xs text-slate-500 tabular-nums">
            {counts.Medium} medium · {counts.Enhancement} upgrades
          </div>
        </div>

        <div className="bg-[#10141b] border border-[#1f2633] rounded-lg p-4">
          <div className="text-xs text-slate-400">Patch footprint</div>
          <div className="mt-1.5 text-2xl font-semibold text-slate-100 font-mono tabular-nums">
            +{PATCH_METRICS.linesAdded} / -{PATCH_METRICS.linesRemoved}
          </div>
          <div className="mt-1 text-xs text-slate-500 font-mono tabular-nums">
            {PATCH_METRICS.originalLines} → {PATCH_METRICS.improvedLines} lines
          </div>
        </div>

        <div className="bg-[#10141b] border border-[#1f2633] rounded-lg p-4">
          <div className="text-xs text-slate-400">Verification checks</div>
          <div className="mt-1.5 text-2xl font-semibold text-emerald-400 font-mono tabular-nums">
            {PATCH_METRICS.runtimeChecksPassed} / {PATCH_METRICS.runtimeChecksPassed}
          </div>
          <div className="mt-1 text-xs text-slate-500 tabular-nums">
            +{PATCH_METRICS.newRegressionTests} pytest regressions added
          </div>
        </div>
      </section>

      <section className="bg-[#10141b] border border-[#1f2633] rounded-lg p-5 space-y-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-100">Findings Distribution by Severity</h2>
          <span className="text-xs text-slate-500 font-mono tabular-nums">{total} total items resolved</span>
        </div>

        <div
          className="h-3 w-full rounded overflow-hidden flex bg-[#171d27]"
          role="img"
          aria-label="Severity distribution bar showing Critical, High, Medium, and Enhancement counts"
        >
          {SEVERITY_ORDER.map((sev) => (
            <div
              key={sev}
              style={{ width: `${(counts[sev] / total) * 100}%` }}
              className={`${SEVERITY_META[sev].bar} h-full`}
              title={`${sev}: ${counts[sev]}`}
            />
          ))}
        </div>

        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4 pt-1">
          {SEVERITY_ORDER.map((sev) => (
            <div key={sev} className="space-y-1">
              <div className="flex items-baseline justify-between gap-2 text-xs">
                <span className={`font-medium ${SEVERITY_META[sev].color}`}>{sev}</span>
                <span className="font-mono text-slate-300 tabular-nums">{counts[sev]}</span>
              </div>
              <p className="text-xs text-slate-500 leading-relaxed">{SEVERITY_META[sev].desc}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="grid lg:grid-cols-12 gap-6 items-start">
        <div className="lg:col-span-7 bg-[#10141b] border border-[#1f2633] rounded-lg overflow-hidden">
          <div className="px-5 py-3.5 border-b border-[#1f2633] flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-100">Critical Defects Fixed First</h2>
            <button
              onClick={() => onNavigate('inspector')}
              className="text-xs text-emerald-400 hover:text-emerald-300 inline-flex items-center gap-1 whitespace-nowrap shrink-0"
            >
              Inspect all {total}
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
          <div className="divide-y divide-[#1a202c]">
            {criticalItems.map((item) => (
              <button
                key={item.id}
                onClick={() => onOpenFinding(item.id)}
                className="w-full text-left px-5 py-3.5 hover:bg-[#151a24] transition-colors flex items-start justify-between gap-4 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-emerald-500"
              >
                <div className="space-y-1 min-w-0">
                  <div className="flex items-center gap-2 text-xs text-slate-500 font-mono">
                    <span className="text-red-400 font-medium">{item.id}</span>
                    <span aria-hidden="true">·</span>
                    <span>{item.module}</span>
                    <span aria-hidden="true">·</span>
                    <span>L{item.lineRef}</span>
                  </div>
                  <div className="text-sm font-medium text-slate-100 leading-snug">{item.title}</div>
                  <div className="text-xs text-slate-400 leading-relaxed">{item.fixSummary}</div>
                </div>
                <ArrowRight className="w-4 h-4 text-slate-600 shrink-0 mt-1" />
              </button>
            ))}
          </div>
        </div>

        <div className="lg:col-span-5 bg-[#10141b] border border-[#1f2633] rounded-lg overflow-hidden">
          <div className="px-5 py-3.5 border-b border-[#1f2633]">
            <h2 className="text-sm font-semibold text-slate-100">Module Coverage Matrix</h2>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-[#1f2633] text-slate-500">
                  <th className="text-left font-medium px-4 py-2.5">Module</th>
                  <th className="text-right font-medium px-2 py-2.5">Crit</th>
                  <th className="text-right font-medium px-2 py-2.5">High</th>
                  <th className="text-right font-medium px-2 py-2.5">Med</th>
                  <th className="text-right font-medium px-4 py-2.5">Enh</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#1a202c] font-mono tabular-nums">
                {moduleRows.map((row) => (
                  <tr key={row.mod} className="hover:bg-[#151a24] transition-colors">
                    <td className="px-4 py-2.5 font-sans text-slate-200">{row.mod}</td>
                    <td className={`px-2 py-2.5 text-right ${row.critical ? 'text-red-400' : 'text-slate-600'}`}>
                      {row.critical || '–'}
                    </td>
                    <td className={`px-2 py-2.5 text-right ${row.high ? 'text-amber-400' : 'text-slate-600'}`}>
                      {row.high || '–'}
                    </td>
                    <td className={`px-2 py-2.5 text-right ${row.medium ? 'text-sky-400' : 'text-slate-600'}`}>
                      {row.medium || '–'}
                    </td>
                    <td className={`px-4 py-2.5 text-right ${row.enhancement ? 'text-emerald-400' : 'text-slate-600'}`}>
                      {row.enhancement || '–'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      <section className="flex flex-wrap items-center justify-between gap-4 border-t border-[#1f2633] pt-5">
        <div className="space-y-1">
          <div className="text-sm font-medium text-slate-200">Ready to deploy the patched single-file script</div>
          <div className="text-xs text-slate-500">
            Run <span className="font-mono text-slate-300">python apex_fx_improved.py</span> on Windows with MT5 open, or verify with{' '}
            <span className="font-mono text-slate-300">pytest apex_fx_improved.py -q</span>.
          </div>
        </div>
        <div className="flex items-center gap-3">
          <button
            onClick={() => onNavigate('mt5')}
            className="px-4 py-2 text-xs font-medium rounded-md border border-[#2a3344] text-slate-200 hover:bg-[#161c26] transition-colors whitespace-nowrap shrink-0"
          >
            MT5 Go-Live Setup
          </button>
          <a
            href="/apex_fx_improved.py"
            download="apex_fx_improved.py"
            className="px-4 py-2 text-xs font-medium rounded-md bg-emerald-600 hover:bg-emerald-500 text-white inline-flex items-center gap-1.5 transition-colors whitespace-nowrap shrink-0"
          >
            <Download className="w-3.5 h-3.5" />
            Download apex_fx_improved.py
          </a>
        </div>
      </section>
    </div>
  );
}
