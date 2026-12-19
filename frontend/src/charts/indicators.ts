import type { IndicatorConf, IndicatorType } from "../api/types";

export const DEFAULT_PERIOD: Record<IndicatorType, number | null> = {
  sma: 20, ema: 20, rsi: 14, macd: null, atr: 14, rvol: 20,
};
export const INDICATOR_LABEL: Record<IndicatorType, string> = {
  sma: "SMA", ema: "EMA", rsi: "RSI", macd: "MACD (12, 26, 9)", atr: "ATR", rvol: "Relative volume",
};
const PALETTE = ["#f0b429", "#b388ff", "#4dd0e1", "#ff8a65", "#aed581", "#f48fb1"];

/** Key the server uses for this indicator in /api/analysis (e.g. "sma:20", "macd"). */
export function indicatorKey(c: IndicatorConf): string {
  if (c.type === "macd") return "macd";
  return `${c.type}:${c.period ?? DEFAULT_PERIOD[c.type]}`;
}

export function indicatorLabel(c: IndicatorConf): string {
  return c.type === "macd" ? "MACD" : `${c.type.toUpperCase()} ${c.period ?? DEFAULT_PERIOD[c.type]}`;
}

export const isOverlay = (c: IndicatorConf) => c.type === "sma" || c.type === "ema";

export function indicatorColor(c: IndicatorConf, i: number): string {
  return c.color ?? PALETTE[i % PALETTE.length]!;
}

/** Deduplicated query parameter for /api/analysis. */
export function indicatorParam(list: IndicatorConf[]): string {
  return [...new Set(list.map(indicatorKey))].join(",");
}
