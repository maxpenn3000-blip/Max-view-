import { useState } from "react";
import type { IndicatorConf, IndicatorType } from "../api/types";
import { DEFAULT_PERIOD, INDICATOR_LABEL, indicatorColor, indicatorLabel } from "./indicators";

const TYPES: IndicatorType[] = ["sma", "ema", "rsi", "macd", "atr", "rvol"];
export const MAX_INDICATORS = 12;

export function IndicatorMenu({ list, onChange, onClose }: {
  list: IndicatorConf[]; onChange: (l: IndicatorConf[]) => void; onClose: () => void;
}) {
  const [type, setType] = useState<IndicatorType>("ema");
  const [period, setPeriod] = useState("50");
  const hasPeriod = DEFAULT_PERIOD[type] !== null;
  const p = Number(period);
  const valid = !hasPeriod || (Number.isInteger(p) && p >= 1 && p <= 500);
  const add = () => {
    const conf: IndicatorConf = hasPeriod ? { type, period: p } : { type };
    onChange([...list, conf]);
  };
  return (
    <div className="ind-menu" role="dialog" aria-label="Indicators">
      <ul>
        {list.length === 0 && <li className="muted small">No indicators on this pane.</li>}
        {list.map((c, i) => (
          <li key={`${c.type}${c.period}${i}`}>
            <span className="swatch" style={{ background: indicatorColor(c, i) }} />
            {indicatorLabel(c)}
            <button className="secondary sm" aria-label={`Remove ${indicatorLabel(c)}`}
                    onClick={() => onChange(list.filter((_, j) => j !== i))}>✕</button>
          </li>
        ))}
      </ul>
      <form onSubmit={(e) => { e.preventDefault(); if (valid) add(); }}>
        <select aria-label="Indicator type" value={type} onChange={(e) => {
          const t = e.target.value as IndicatorType;
          setType(t);
          setPeriod(String(DEFAULT_PERIOD[t] ?? ""));
        }}>
          {TYPES.map((t) => <option key={t} value={t}>{INDICATOR_LABEL[t]}</option>)}
        </select>
        {hasPeriod && (
          <input aria-label="Period" inputMode="numeric" value={period} size={4}
                 onChange={(e) => setPeriod(e.target.value)} />
        )}
        <button className="sm" type="submit" disabled={!valid || list.length >= MAX_INDICATORS}>Add</button>
        <button type="button" className="secondary sm" onClick={onClose}>Done</button>
      </form>
      <p className="muted small">Computed on the server from closed bars of the pane&apos;s source.</p>
    </div>
  );
}
