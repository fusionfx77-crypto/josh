import { useEffect, useMemo, useState } from 'react';
import { Check, Copy, Download, Search } from 'lucide-react';
import { PATCH_METRICS } from '../data/auditData';

type FileTab = 'patch' | 'source';

export function SourceDiffView() {
  const [activeTab, setActiveTab] = useState<FileTab>('patch');
  const [patchText, setPatchText] = useState<string>('');
  const [sourceText, setSourceText] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    Promise.all([
      fetch('/apex_fx.patch').then((r) => {
        if (!r.ok) throw new Error(`Failed to load patch (${r.status})`);
        return r.text();
      }),
      fetch('/apex_fx_improved.py').then((r) => {
        if (!r.ok) throw new Error(`Failed to load improved source (${r.status})`);
        return r.text();
      }),
    ])
      .then(([patch, source]) => {
        if (!cancelled) {
          setPatchText(patch);
          setSourceText(source);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : 'Unable to load generated files');
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const currentText = activeTab === 'patch' ? patchText : sourceText;

  const filteredLines = useMemo(() => {
    const lines = currentText.split('\n');
    const q = search.trim().toLowerCase();
    if (!q) return lines.slice(0, activeTab === 'source' ? 400 : 1200);
    return lines.filter((line) => line.toLowerCase().includes(q)).slice(0, 400);
  }, [currentText, search, activeTab]);

  const totalMatches = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return currentText ? currentText.split('\n').length : 0;
    return currentText.split('\n').filter((line) => line.toLowerCase().includes(q)).length;
  }, [currentText, search]);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(currentText);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="space-y-1">
          <h1 className="text-xl font-semibold text-slate-100">Patched Source &amp; Unified Diff</h1>
          <p className="text-xs text-slate-400 font-mono tabular-nums">
            {PATCH_METRICS.originalLines} → {PATCH_METRICS.improvedLines} lines · +{PATCH_METRICS.linesAdded} / -{PATCH_METRICS.linesRemoved} · {PATCH_METRICS.diffHunks} hunks
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <a
            href="/apex_fx.patch"
            download="apex_fx.patch"
            className="px-3.5 py-2 text-xs font-medium rounded-md border border-[#2a3344] text-slate-200 hover:bg-[#161c26] inline-flex items-center gap-1.5 whitespace-nowrap shrink-0"
          >
            <Download className="w-3.5 h-3.5" />
            Download .patch
          </a>
          <a
            href="/apex_fx_improved.py"
            download="apex_fx_improved.py"
            className="px-3.5 py-2 text-xs font-medium rounded-md bg-emerald-600 hover:bg-emerald-500 text-white inline-flex items-center gap-1.5 whitespace-nowrap shrink-0"
          >
            <Download className="w-3.5 h-3.5" />
            Download apex_fx_improved.py
          </a>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <div className="flex items-center gap-1 p-1 bg-[#10141b] border border-[#1f2633] rounded-md">
          <button
            onClick={() => setActiveTab('patch')}
            className={`px-3 py-1.5 text-xs font-medium rounded whitespace-nowrap shrink-0 ${
              activeTab === 'patch' ? 'bg-[#202735] text-slate-100' : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Unified Diff ({PATCH_METRICS.diffLines} lines)
          </button>
          <button
            onClick={() => setActiveTab('source')}
            className={`px-3 py-1.5 text-xs font-medium rounded whitespace-nowrap shrink-0 ${
              activeTab === 'source' ? 'bg-[#202735] text-slate-100' : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Full Source ({PATCH_METRICS.improvedLines} lines)
          </button>
        </div>

        <div className="relative flex-1 min-w-[200px] max-w-sm">
          <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter lines (e.g. news_currencies, RLock)..."
            className="w-full bg-[#10141b] border border-[#1f2633] rounded-md pl-8 pr-3 py-1.5 text-xs font-mono text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-emerald-500"
          />
        </div>

        <button
          onClick={handleCopy}
          disabled={!currentText}
          className="px-3 py-1.5 text-xs font-medium rounded-md border border-[#2a3344] text-slate-200 hover:bg-[#161c26] inline-flex items-center gap-1.5 disabled:opacity-50 ml-auto whitespace-nowrap shrink-0"
        >
          {copied ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
          {copied ? 'Copied' : 'Copy full file'}
        </button>
      </div>

      <div className="bg-[#0d1117] border border-[#1f2633] rounded-lg overflow-hidden">
        <div className="px-4 py-2 border-b border-[#1f2633] flex items-center justify-between text-xs font-mono text-slate-500">
          <span>{activeTab === 'patch' ? 'public/apex_fx.patch' : 'public/apex_fx_improved.py'}</span>
          <span className="tabular-nums">
            Showing {filteredLines.length} of {totalMatches} lines
          </span>
        </div>

        {loading ? (
          <div className="p-8 text-xs text-slate-400">Loading generated artifact...</div>
        ) : error ? (
          <div className="p-8 text-xs text-red-400">{error}</div>
        ) : (
          <pre className="p-4 text-[12px] font-mono leading-5 overflow-auto max-h-[65vh]">
            {filteredLines.map((line, idx) => {
              let cls = 'text-slate-300';
              if (activeTab === 'patch') {
                if (line.startsWith('+') && !line.startsWith('+++')) cls = 'text-emerald-300 bg-emerald-950/35';
                else if (line.startsWith('-') && !line.startsWith('---')) cls = 'text-red-300 bg-red-950/35';
                else if (line.startsWith('@@')) cls = 'text-sky-400';
                else if (line.startsWith('---') || line.startsWith('+++')) cls = 'text-slate-100 font-semibold';
              }
              return (
                <div key={idx} className={`px-2 -mx-2 whitespace-pre ${cls}`}>
                  {line || ' '}
                </div>
              );
            })}
          </pre>
        )}
      </div>
    </div>
  );
}
