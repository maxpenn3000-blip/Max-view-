import type { RiskCheck } from "../api/types";

const LABEL: Record<string, string> = {
  not_locked_out: "Lockout", tradable: "Tradable", live_quote: "Live quote", quantity: "Quantity",
  fx_conversion: "USD conversion", equity_positive: "Equity", stop_loss: "Stop-loss",
  take_profit: "Take-profit", risk_per_trade: "Risk per trade", exposure: "Exposure",
  daily_loss: "Daily loss", open_positions: "Open positions",
};

/** Every risk check the server ran, with the measured value and the limit applied. */
export function Checks({ checks }: { checks: RiskCheck[] }) {
  if (!checks.length) return null;
  return (
    <ul className="checks" aria-label="Risk checks">
      {checks.map((c) => (
        <li key={c.name} className={c.passed ? "pass" : "fail"} data-check={c.name}>
          <span className="check-mark" aria-hidden>{c.passed ? "✓" : "✕"}</span>
          <span className="check-name">{LABEL[c.name] ?? c.name}</span>
          <span className="check-msg">{c.message}</span>
          {(c.value || c.limit) && (
            <span className="check-val">{c.value ?? "—"}{c.limit ? ` / limit ${c.limit}` : ""}</span>
          )}
        </li>
      ))}
    </ul>
  );
}
