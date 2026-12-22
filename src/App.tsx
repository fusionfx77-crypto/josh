import { useEffect, useState } from 'react';
import {
  Bug,
  Download,
  FileCode2,
  FlaskConical,
  LayoutDashboard,
  Menu,
  MonitorCheck,
  Radio,
  X,
} from 'lucide-react';
import { AUDIT_FINDINGS } from './data/auditData';
import { OverviewView } from './components/OverviewView';
import { Mt5SetupView } from './components/Mt5SetupView';
import { InspectorView } from './components/InspectorView';
import { VerificationLabView } from './components/VerificationLabView';
import { TerminalPreviewView } from './components/TerminalPreviewView';
import { SourceDiffView } from './components/SourceDiffView';

type NavTab = 'overview' | 'mt5' | 'inspector' | 'lab' | 'preview' | 'source';
type LabId = 'news' | 'utc' | 'indicators' | 'scoring' | 'jsonable' | 'settings' | 'symbols' | 'lifecycle';

const NAV_ITEMS: Array<{ id: NavTab; label: string; icon: typeof LayoutDashboard }> = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'mt5', label: 'MT5 Go-Live', icon: Radio },
  { id: 'inspector', label: 'Bug Inspector', icon: Bug },
  { id: 'lab', label: 'Verification Lab', icon: FlaskConical },
  { id: 'preview', label: 'Terminal Preview', icon: MonitorCheck },
  { id: 'source', label: 'Source & Patch', icon: FileCode2 },
];

const STORAGE_KEY = 'apex_audit_reviewed_v1';

export default function App() {
  const [tab, setTab] = useState<NavTab>('overview');
  const [selectedFindingId, setSelectedFindingId] = useState<string>(AUDIT_FINDINGS[0].id);
  const [labId, setLabId] = useState<LabId>('news');
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [reviewedIds, setReviewedIds] = useState<Record<string, boolean>>(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      return saved ? (JSON.parse(saved) as Record<string, boolean>) : {};
    } catch {
      return {};
    }
  });

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(reviewedIds));
    } catch {
      // Ignore storage quota errors
    }
  }, [reviewedIds]);

  const toggleReviewed = (id: string) => {
    setReviewedIds((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const openFinding = (id: string) => {
    setSelectedFindingId(id);
    setTab('inspector');
    setMobileMenuOpen(false);
  };

  const openLab = (targetLab: string) => {
    setLabId(targetLab as LabId);
    setTab('lab');
    setMobileMenuOpen(false);
  };

  const currentLabel = NAV_ITEMS.find((n) => n.id === tab)?.label ?? 'Overview';
  const reviewedCount = AUDIT_FINDINGS.filter((f) => reviewedIds[f.id]).length;

  return (
    <div className="min-h-screen bg-[#0b0e13] text-[#d8dde6] flex">
      {/* Desktop Sidebar */}
      <aside className="hidden lg:flex lg:w-60 lg:flex-col border-r border-[#1f2633] bg-[#0e1219] shrink-0">
        <div className="h-14 px-5 flex items-center border-b border-[#1f2633]">
          <span className="text-sm font-semibold tracking-tight text-slate-100 whitespace-nowrap shrink-0">
            APEX FX Audit
          </span>
        </div>

        <nav className="flex-1 p-3 space-y-1" aria-label="Main navigation">
          {NAV_ITEMS.map(({ id, label, icon: Icon }) => {
            const active = tab === id;
            return (
              <button
                key={id}
                onClick={() => setTab(id)}
                className={`w-full flex items-center gap-2.5 px-3 py-2 text-xs font-medium rounded-md transition-colors whitespace-nowrap shrink-0 ${
                  active
                    ? 'bg-[#1a212e] text-slate-100'
                    : 'text-slate-400 hover:text-slate-200 hover:bg-[#141a24]'
                }`}
              >
                <Icon className={`w-4 h-4 shrink-0 ${active ? 'text-emerald-400' : 'text-slate-500'}`} />
                {label}
              </button>
            );
          })}
        </nav>

        <div className="p-4 border-t border-[#1f2633] space-y-2 text-xs">
          <div className="flex items-center justify-between text-slate-400">
            <span>Review progress</span>
            <span className="font-mono tabular-nums text-slate-200">
              {reviewedCount}/{AUDIT_FINDINGS.length}
            </span>
          </div>
          <div className="h-1.5 rounded bg-[#1a212e] overflow-hidden">
            <div
              className="h-full bg-emerald-500 transition-transform origin-left"
              style={{ width: `${(reviewedCount / AUDIT_FINDINGS.length) * 100}%` }}
            />
          </div>
        </div>
      </aside>

      {/* Mobile Drawer */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="fixed inset-0 bg-black/70" onClick={() => setMobileMenuOpen(false)} />
          <aside className="relative w-64 max-w-[80vw] bg-[#0e1219] border-r border-[#1f2633] flex flex-col">
            <div className="h-14 px-4 flex items-center justify-between border-b border-[#1f2633]">
              <span className="text-sm font-semibold text-slate-100">APEX FX Audit</span>
              <button
                onClick={() => setMobileMenuOpen(false)}
                aria-label="Close navigation menu"
                className="p-2 text-slate-400 hover:text-slate-200"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <nav className="p-3 space-y-1">
              {NAV_ITEMS.map(({ id, label, icon: Icon }) => (
                <button
                  key={id}
                  onClick={() => {
                    setTab(id);
                    setMobileMenuOpen(false);
                  }}
                  className={`w-full flex items-center gap-2.5 px-3 py-2.5 text-sm font-medium rounded-md ${
                    tab === id ? 'bg-[#1a212e] text-slate-100' : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  <Icon className="w-4 h-4 shrink-0" />
                  {label}
                </button>
              ))}
            </nav>
          </aside>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="h-14 px-4 lg:px-8 border-b border-[#1f2633] bg-[#0b0e13] flex items-center justify-between gap-4 shrink-0">
          <div className="flex items-center gap-3 min-w-0">
            <button
              onClick={() => setMobileMenuOpen(true)}
              aria-label="Open navigation menu"
              className="lg:hidden p-2 -ml-2 text-slate-400 hover:text-slate-200"
            >
              <Menu className="w-4 h-4" />
            </button>
            <div className="flex items-center gap-2 text-xs text-slate-400 truncate">
              <span className="font-mono text-slate-500">apex_fx.py</span>
              <span aria-hidden="true">/</span>
              <span className="text-slate-100 font-medium truncate">{currentLabel}</span>
            </div>
          </div>

          <a
            href="/apex_fx_improved.py"
            download="apex_fx_improved.py"
            className="px-3.5 py-2 text-xs font-medium rounded-md bg-emerald-600 hover:bg-emerald-500 text-white inline-flex items-center gap-1.5 transition-colors whitespace-nowrap shrink-0"
          >
            <Download className="w-3.5 h-3.5" />
            Download apex_fx.py
          </a>
        </header>

        <main className="flex-1 px-4 py-6 lg:px-8 lg:py-8 max-w-[1360px] w-full mx-auto">
          {tab === 'overview' && (
            <OverviewView
              reviewedIds={reviewedIds}
              onOpenFinding={openFinding}
              onNavigate={(next) => setTab(next)}
            />
          )}
          {tab === 'mt5' && <Mt5SetupView />}
          {tab === 'inspector' && (
            <InspectorView
              selectedId={selectedFindingId}
              onSelectId={setSelectedFindingId}
              reviewedIds={reviewedIds}
              onToggleReviewed={toggleReviewed}
              onOpenLab={openLab}
            />
          )}
          {tab === 'lab' && <VerificationLabView key={labId} initialLab={labId} />}
          {tab === 'preview' && <TerminalPreviewView />}
          {tab === 'source' && <SourceDiffView />}
        </main>
      </div>
    </div>
  );
}
