import type { TrailingStop } from "../api/types";
import { num } from "./usePaper";

export type StopMode = "fixed" | "trailing";
export type TrailKind = TrailingStop["kind"];

/** "trails 1,000" / "trails 1.5%": how far behind the best price the stop follows. */
export function trailText(t: Pick<TrailingStop, "kind" | "value">): string {
  return t.kind === "percent" ? `trails ${num(t.value, 4)}%` : `trails ${num(t.value)}`;
}

/** Request body for a trailing stop, or null when the input is empty. */
export function trailBody(kind: TrailKind, value: string): { kind: TrailKind; value: string } | null {
  const v = value.trim();
  return v === "" ? null : { kind, value: v };
}

/** Fixed or trailing stop-loss input. The server computes where a trailing stop starts and
 * moves it; the browser only sends the distance. */
export function StopInput({ id, mode, onMode, fixed, onFixed, kind, onKind, value, onValue }: {
  id: string; mode: StopMode; onMode: (m: StopMode) => void;
  fixed: string; onFixed: (v: string) => void;
  kind: TrailKind; onKind: (k: TrailKind) => void;
  value: string; onValue: (v: string) => void;
}) {
  return (
    <div className="field stop-input">
      <span className="stop-input-head">
        Stop-loss
        <span className="seg mini" role="group" aria-label={`${id} stop type`}>
          <button type="button" className={mode === "fixed" ? "on" : ""} aria-pressed={mode === "fixed"}
                  onClick={() => onMode("fixed")}>Fixed</button>
          <button type="button" className={mode === "trailing" ? "on" : ""} aria-pressed={mode === "trailing"}
                  onClick={() => onMode("trailing")}>Trailing</button>
        </span>
      </span>
      {mode === "fixed" ? (
        <input aria-label={id} inputMode="decimal" value={fixed} onChange={(e) => onFixed(e.target.value)} />
      ) : (
        <span className="trail-row">
          <input aria-label={`${id} trail distance`} inputMode="decimal" placeholder="distance"
                 value={value} onChange={(e) => onValue(e.target.value)} />
          <select aria-label={`${id} trail unit`} value={kind} onChange={(e) => onKind(e.target.value as TrailKind)}>
            <option value="amount">price</option>
            <option value="percent">%</option>
          </select>
        </span>
      )}
    </div>
  );
}
