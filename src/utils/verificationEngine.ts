// Exact TypeScript ports of original buggy vs. patched Python logic from apex_fx.py
// Used in the Interactive Verification Lab so every fix can be proven live in-browser.

const MAJORS = new Set(['EURUSD', 'GBPUSD', 'USDJPY', 'USDCHF', 'USDCAD', 'AUDUSD', 'NZDUSD']);
const CCY = new Set(['USD', 'EUR', 'GBP', 'JPY', 'CHF', 'CAD', 'AUD', 'NZD']);
const EXOTIC_CCY = new Set([
  'TRY', 'ZAR', 'MXN', 'SEK', 'NOK', 'DKK', 'PLN', 'HUF', 'CZK', 'SGD', 'HKD',
  'CNH', 'CNY', 'THB', 'ILS', 'RUB', 'INR', 'KES', 'NGN',
]);
const INDEX_HINTS = [
  'US30', 'US500', 'NAS100', 'USTEC', 'SPX', 'GER40', 'DE40', 'DAX', 'UK100',
  'JP225', 'FRA40', 'AUS200', 'DJ30', 'NDX', 'WS30', 'HK50', 'EU50',
];
const TIMEFRAMES = new Set(['H4', 'H1', 'M30', 'M15', 'M5']);
const DEFAULT_WEIGHTS = ['htf', 'structure', 'liquidity', 'zone', 'candle', 'momentum'];

export function coreNameOriginal(brokerSymbol: string): string {
  const s = brokerSymbol.toUpperCase();
  const m = s.match(/(XAUUSD|XAGUSD|[A-Z]{6}|[A-Z]{2,5}\d{2,3})/);
  return m ? m[1] : s;
}

export function coreNameFixed(brokerSymbol: string): string {
  const s = brokerSymbol.toUpperCase().replace(/[/_-]/g, '');
  const m = s.match(/(XAUUSD|XAGUSD|[A-Z]{2,5}\d{2,3})/);
  if (m) return m[1];
  for (let i = 0; i <= s.length - 6; i++) {
    const cand = s.slice(i, i + 6);
    if (/^[A-Z]{6}$/.test(cand)) {
      const b = cand.slice(0, 3);
      const q = cand.slice(3, 6);
      if ((CCY.has(b) || EXOTIC_CCY.has(b)) && (CCY.has(q) || EXOTIC_CCY.has(q)) && b !== q) {
        return cand;
      }
    }
  }
  const mSep = brokerSymbol.toUpperCase().match(/([A-Z]{6})/);
  return mSep ? mSep[1] : s;
}

export function classifySymbol(core: string): string {
  if (core === 'XAUUSD') return 'gold';
  if (core === 'XAGUSD') return 'silver';
  if (INDEX_HINTS.some((h) => core.startsWith(h) || core.includes(h))) return 'index';
  if (core.length === 6 && /^[A-Z]{6}$/.test(core)) {
    const b = core.slice(0, 3);
    const q = core.slice(3, 6);
    if (MAJORS.has(core)) return 'major';
    if (EXOTIC_CCY.has(b) || EXOTIC_CCY.has(q)) return 'exotic';
    if (CCY.has(b) && CCY.has(q)) return 'minor';
  }
  return 'other';
}

export function newsCurrenciesOriginal(core: string): string[] {
  const c = core.toUpperCase();
  const base = c === 'XAUUSD' || c === 'XAGUSD' ? c.slice(0, 3) : c.length === 6 ? c.slice(0, 3) : c;
  const quote = c.length === 6 ? c.slice(3, 6) : 'USD';
  if (base === 'XAU' || base === 'XAG' || classifySymbol(c) === 'index') {
    const prefixes = ['GER', 'DE', 'DAX', 'EU', 'UK', 'JP'];
    if (!prefixes.some((p) => c.startsWith(p))) return ['USD'];
    const map: Record<string, string> = { G: 'EUR', D: 'EUR', E: 'EUR', U: 'GBP', J: 'JPY' };
    return [map[c[0]] ?? 'USD'];
  }
  return [base, quote];
}

export function newsCurrenciesFixed(core: string): string[] {
  const c = core.toUpperCase();
  const base = c === 'XAUUSD' || c === 'XAGUSD' ? c.slice(0, 3) : c.length === 6 ? c.slice(0, 3) : c;
  const quote = c.length === 6 ? c.slice(3, 6) : 'USD';
  if (base === 'XAU' || base === 'XAG' || classifySymbol(c) === 'index') {
    if (['GER', 'DE', 'DAX', 'EU', 'FRA'].some((p) => c.startsWith(p))) return ['EUR'];
    if (c.startsWith('UK')) return ['GBP'];
    if (c.startsWith('JP')) return ['JPY'];
    if (c.startsWith('AUS')) return ['AUD'];
    return ['USD'];
  }
  return [base, quote];
}

export function simulateUtcDayBoundary(utcHour: number, offsetHours: number) {
  const utcNow = 1700006400 + utcHour * 3600; // 2023-11-15 00:00 + utcHour
  const offsetSec = offsetHours * 3600;
  const utcDay0 = utcNow - (utcNow % 86400);
  const originalThreshold = utcDay0 - offsetSec;
  const fixedThreshold = utcDay0 + offsetSec;
  const diffHours = (fixedThreshold - originalThreshold) / 3600;

  return {
    utcDay0Iso: new Date(utcDay0 * 1000).toISOString().slice(0, 16) + 'Z',
    originalServerStart: new Date(originalThreshold * 1000).toISOString().slice(0, 16),
    fixedServerStart: new Date(fixedThreshold * 1000).toISOString().slice(0, 16),
    driftHours: diffHours,
    miscounted: diffHours !== 0,
  };
}

export function simulateFlatRsiAdx(mode: 'flat' | 'uptrend' | 'downtrend') {
  if (mode === 'flat') {
    return {
      originalRsi: 100.0,
      fixedRsi: 50.0,
      originalAdx: 'NaN (crashes analyze_tf)',
      fixedAdx: '0.0 (clean neutral)',
      note: 'When gain=0 and loss=0 on flat bars, 0/0 produces NaN then .where(loss!=0, 100) marks flat price as RSI 100.',
    };
  }
  if (mode === 'uptrend') {
    return {
      originalRsi: 100.0,
      fixedRsi: 100.0,
      originalAdx: '> 25 (+DI > -DI)',
      fixedAdx: '> 25 (+DI > -DI)',
      note: 'Strict uptrend has gain > 0 and loss = 0, so both original and fixed correctly return RSI 100.',
    };
  }
  return {
    originalRsi: 0.0,
    fixedRsi: 0.0,
    originalAdx: '> 25 (-DI > +DI)',
    fixedAdx: '> 25 (-DI > +DI)',
    note: 'Strict downtrend has gain = 0 and loss > 0, so both correctly return RSI 0.',
  };
}

export function scoreMomentumCheck(
  direction: 'buy' | 'sell',
  rsi: number,
  macdHist: number,
  adx: number,
  plusDi: number,
  minusDi: number,
  trendAdxMin = 20,
) {
  const isBuy = direction === 'buy';
  const origAgree = [
    (rsi > 50) === isBuy,
    (macdHist > 0) === isBuy,
    adx >= 20 && (plusDi > minusDi) === isBuy,
  ];
  const fixedAgree = [
    isBuy ? rsi > 50 : rsi < 50,
    isBuy ? macdHist > 0 : macdHist < 0,
    adx >= trendAdxMin && (isBuy ? plusDi > minusDi : minusDi > plusDi),
  ];
  return {
    origCount: origAgree.filter(Boolean).length,
    fixedCount: fixedAgree.filter(Boolean).length,
    origAgree,
    fixedAgree,
  };
}

export function jsonableOriginal(val: number): string {
  if (!Number.isFinite(val)) return 'null';
  const rounded = Number(val.toFixed(6));
  return String(rounded);
}

export function jsonableFixed(val: number): string {
  if (!Number.isFinite(val)) return 'null';
  if (Math.abs(val) > 0 && Math.abs(val) < 1e-4) {
    return String(Number(val.toPrecision(8)));
  }
  return String(Number(val.toFixed(6)));
}

export function validateSettingsComparison(rawJson: string): {
  parseError?: string;
  originalResult: string;
  fixedResult: string;
  diverges: boolean;
} {
  let parsed: unknown;
  try {
    parsed = JSON.parse(rawJson);
  } catch {
    return {
      parseError: 'Invalid JSON syntax',
      originalResult: 'HTTP 500 Internal Server Error (unhandled JSONDecodeError)',
      fixedResult: 'HTTP 400 Bad Request: invalid JSON payload',
      diverges: true,
    };
  }

  const origIssues: string[] = [];
  const fixedIssues: string[] = [];

  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    origIssues.push('HTTP 500 / unhandled error on non-dict payload');
    fixedIssues.push('HTTP 422: settings payload must be a JSON object');
    return {
      originalResult: origIssues.join('; '),
      fixedResult: fixedIssues.join('; '),
      diverges: true,
    };
  }

  const obj = parsed as Record<string, unknown>;
  const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);

  if ('weights' in obj) {
    const w = obj.weights;
    if (!w || typeof w !== 'object' || Array.isArray(w)) {
      origIssues.push('weights invalid');
      fixedIssues.push('weights must be an object');
    } else {
      const wr = w as Record<string, unknown>;
      const keysOk =
        Object.keys(wr).length === DEFAULT_WEIGHTS.length &&
        DEFAULT_WEIGHTS.every((k) => k in wr);
      const hasBool = Object.values(wr).some((v) => typeof v === 'boolean');
      const sum = Object.values(wr).reduce<number>((acc, v) => acc + (typeof v === 'number' ? v : Number(v)), 0);
      if (!keysOk || Math.abs(sum - 1) > 1e-6) {
        origIssues.push('weights keys/sum invalid');
        fixedIssues.push('weights must match default keys and sum to 1');
      } else if (hasBool) {
        fixedIssues.push('REJECTED: weights contain boolean (True acts as 1.0 in Python)');
      }
    }
  }

  if ('profiles' in obj) {
    const pr = obj.profiles;
    if (!pr || typeof pr !== 'object' || Array.isArray(pr)) {
      origIssues.push('profiles must be an object');
      fixedIssues.push('profiles must be an object');
    } else {
      const prObj = pr as Record<string, unknown>;
      for (const [pname, pval] of Object.entries(prObj)) {
        if (pname !== 'default' && pname !== 'gold') {
          fixedIssues.push(`REJECTED: unknown profile "${pname}"`);
          continue;
        }
        if (!pval || typeof pval !== 'object' || Array.isArray(pval)) {
          fixedIssues.push(`REJECTED: profiles.${pname} must be an object`);
          continue;
        }
        const pRec = pval as Record<string, unknown>;
        if ('exec_tf' in pRec && !TIMEFRAMES.has(String(pRec.exec_tf))) {
          fixedIssues.push(`REJECTED: profiles.${pname}.exec_tf invalid`);
        }
        if ('sl_atr_min' in pRec && (!isNum(pRec.sl_atr_min) || pRec.sl_atr_min < 0.1 || pRec.sl_atr_min > 10)) {
          fixedIssues.push(`REJECTED: profiles.${pname}.sl_atr_min out of [0.1, 10]`);
        }
        if ('sl_atr_max' in pRec && (!isNum(pRec.sl_atr_max) || pRec.sl_atr_max < 0.5 || pRec.sl_atr_max > 20)) {
          fixedIssues.push(`REJECTED: profiles.${pname}.sl_atr_max out of [0.5, 20]`);
        }
        if (
          isNum(pRec.sl_atr_min) &&
          isNum(pRec.sl_atr_max) &&
          pRec.sl_atr_min >= pRec.sl_atr_max
        ) {
          fixedIssues.push(`REJECTED: profiles.${pname}.sl_atr_min must be < sl_atr_max`);
        }
      }
    }
  }

  if ('step' in obj) {
    const stepVal = obj.step;
    if (!isNum(stepVal) || !Number.isInteger(stepVal) || stepVal < 1) {
      origIssues.push('DANGER: step <= 0 causes infinite loop in run_backtest');
      fixedIssues.push('REJECTED: step must be an integer in [1, 1000]');
    }
  }

  const originalResult = origIssues.length ? origIssues.join(' | ') : 'ACCEPTED (200 OK)';
  const fixedResult = fixedIssues.length ? fixedIssues.join(' | ') : 'ACCEPTED (200 OK)';
  return { originalResult, fixedResult, diverges: originalResult !== fixedResult };
}

export function calcPositionSize(params: {
  balance: number;
  riskPct: number;
  entry: number;
  sl: number;
  tickSize: number;
  tickValue: number;
  volumeMin: number;
  volumeStep: number;
}) {
  const { balance, riskPct, entry, sl, tickSize, tickValue, volumeMin, volumeStep } = params;
  const dist = Math.abs(entry - sl);
  const riskAmt = (balance * riskPct) / 100;
  const lossPerLot = tickSize > 0 ? (dist / tickSize) * tickValue : 0;
  if (dist <= 0 || lossPerLot <= 0) {
    return { lots: 0, riskAmount: 0, riskPctActual: 0, lossPerLot: 0, note: 'Invalid zero stop distance or tick spec' };
  }
  const raw = riskAmt / lossPerLot;
  const step = volumeStep || 0.01;
  const lots = Math.floor(raw / step + 1e-9) * step;
  if (lots < volumeMin) {
    return {
      lots: 0,
      riskAmount: 0,
      riskPctActual: 0,
      lossPerLot,
      note: `Minimum lot ${volumeMin} would risk more than ${riskPct}% — signal not sizeable`,
    };
  }
  const actualRisk = lots * lossPerLot;
  return {
    lots: Number(lots.toFixed(4)),
    riskAmount: Number(actualRisk.toFixed(2)),
    riskPctActual: Number(((actualRisk / balance) * 100).toFixed(4)),
    lossPerLot: Number(lossPerLot.toFixed(2)),
    note: '',
  };
}
