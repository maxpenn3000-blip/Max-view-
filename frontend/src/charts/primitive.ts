/**
 * One series primitive that paints time/price-anchored shapes (detections and user drawings)
 * on the main pane and can hit-test them. Coordinates are recomputed on every paint, so the
 * shapes follow zoom, scroll and price-scale changes.
 */
import type {
  IChartApi,
  IPrimitivePaneView,
  ISeriesApi,
  ISeriesPrimitive,
  Logical,
  SeriesAttachedParameter,
  SeriesType,
  Time,
} from "lightweight-charts";
import { distToSegment, extendRight, type Shape, timeToLogical } from "./geometry";

interface MediaScope { context: CanvasRenderingContext2D; mediaSize: { width: number; height: number } }
interface Target { useMediaCoordinateSpace<T>(f: (scope: MediaScope) => T): T }

function rgba(hex: string, a: number) {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

export class ShapesPrimitive implements ISeriesPrimitive<Time> {
  private shapes: Shape[] = [];
  private times: number[] = [];
  private step = 60;
  private chart: IChartApi | null = null;
  private series: ISeriesApi<SeriesType> | null = null;
  private request: (() => void) | null = null;
  private width = 0;
  private readonly views = [{
    zOrder: () => "top" as const,
    renderer: () => ({ draw: (t: Target) => this.draw(t) }),
  }];

  setShapes(shapes: Shape[], times: number[], step: number) {
    this.shapes = shapes;
    this.times = times;
    this.step = step;
    this.request?.();
  }

  attached(p: SeriesAttachedParameter<Time>) {
    this.chart = p.chart;
    this.series = p.series;
    this.request = p.requestUpdate;
  }

  detached() {
    this.chart = this.series = this.request = null;
  }

  updateAllViews() {}

  paneViews() {
    return this.views as unknown as readonly IPrimitivePaneView[];
  }

  x(t: number | null, edge: "left" | "right" = "right"): number | null {
    if (t === null) return edge === "right" ? this.width : 0;
    const l = timeToLogical(this.times, t, this.step);
    if (l === null || !this.chart) return null;
    return this.chart.timeScale().logicalToCoordinate(l as Logical);
  }

  y(p: number): number | null {
    return this.series?.priceToCoordinate(p) ?? null;
  }

  /** id of the topmost shape within `tol` px of (x, y), if any. */
  pick(px: number, py: number, tol = 6): string | null {
    for (let i = this.shapes.length - 1; i >= 0; i--) {
      const s = this.shapes[i]!;
      if (!s.id) continue;
      if (this.hit(s, px, py, tol)) return s.id;
    }
    return null;
  }

  private hit(s: Shape, px: number, py: number, tol: number): boolean {
    switch (s.type) {
      case "hline": {
        const y = this.y(s.p);
        const x0 = this.x(s.t0, "left");
        const x1 = this.x(s.t1);
        return y !== null && x0 !== null && x1 !== null && Math.abs(py - y) <= tol
          && px >= Math.min(x0, x1) - tol && px <= Math.max(x0, x1) + tol;
      }
      case "seg": {
        const x0 = this.x(s.t0); const x1 = this.x(s.t1);
        const y0 = this.y(s.p0); const y1 = this.y(s.p1);
        if (x0 === null || x1 === null || y0 === null || y1 === null) return false;
        return distToSegment(px, py, x0, y0, x1, y1, s.extend) <= tol;
      }
      case "box": {
        const x0 = this.x(s.t0, "left"); const x1 = this.x(s.t1);
        const y0 = this.y(s.p0); const y1 = this.y(s.p1);
        if (x0 === null || x1 === null || y0 === null || y1 === null) return false;
        return px >= Math.min(x0, x1) - tol && px <= Math.max(x0, x1) + tol
          && py >= Math.min(y0, y1) - tol && py <= Math.max(y0, y1) + tol;
      }
      case "marker": {
        const x = this.x(s.t); const y = this.y(s.p);
        return x !== null && y !== null && Math.hypot(px - x, py - (y + (s.up ? 10 : -10))) <= tol + 6;
      }
      default:
        return false;
    }
  }

  private draw(target: Target) {
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      this.width = mediaSize.width;
      ctx.save();
      ctx.font = "11px system-ui, sans-serif";
      ctx.textBaseline = "middle";
      for (const s of this.shapes) this.paint(ctx, s);
      ctx.restore();
    });
  }

  private paint(ctx: CanvasRenderingContext2D, s: Shape) {
    ctx.setLineDash("dashed" in s && s.dashed ? [5, 4] : []);
    switch (s.type) {
      case "box": {
        const x0 = this.x(s.t0, "left"); const x1 = this.x(s.t1);
        const y0 = this.y(s.p0); const y1 = this.y(s.p1);
        if (x0 === null || x1 === null || y0 === null || y1 === null) return;
        const l = Math.min(x0, x1); const t = Math.min(y0, y1);
        const w = Math.max(1, Math.abs(x1 - x0)); const h = Math.max(1, Math.abs(y1 - y0));
        ctx.fillStyle = rgba(s.color, s.fill);
        ctx.fillRect(l, t, w, h);
        ctx.strokeStyle = rgba(s.color, s.selected ? 1 : Math.min(1, s.fill * 3));
        ctx.lineWidth = s.selected ? 2 : 1;
        ctx.strokeRect(l + 0.5, t + 0.5, w, h);
        if (s.label) {
          ctx.fillStyle = rgba(s.color, 0.95);
          ctx.fillText(s.label, l + 4, t + 8);
        }
        return;
      }
      case "hline": {
        const y = this.y(s.p);
        const x0 = this.x(s.t0, "left"); const x1 = this.x(s.t1);
        if (y === null || x0 === null || x1 === null) return;
        ctx.strokeStyle = rgba(s.color, s.alpha ?? 0.9);
        ctx.lineWidth = s.width ?? 1;
        ctx.beginPath();
        ctx.moveTo(x0, Math.round(y) + 0.5);
        ctx.lineTo(x1, Math.round(y) + 0.5);
        ctx.stroke();
        if (s.label) {
          ctx.fillStyle = rgba(s.color, Math.min(1, (s.alpha ?? 0.9) + 0.1));
          const w = ctx.measureText(s.label).width;
          const lx = s.labelRight ? Math.max(x0, x1) - w - 4 : (x0 + x1) / 2 - w / 2;
          ctx.fillText(s.label, lx, y - 7);
        }
        return;
      }
      case "seg": {
        const x0 = this.x(s.t0); let x1 = this.x(s.t1);
        const y0 = this.y(s.p0); let y1 = this.y(s.p1);
        if (x0 === null || x1 === null || y0 === null || y1 === null) return;
        if (s.extend) [x1, y1] = extendRight(x0, y0, x1, y1, this.width);
        ctx.strokeStyle = rgba(s.color, s.alpha ?? 1);
        ctx.lineWidth = s.width ?? 1;
        ctx.beginPath();
        ctx.moveTo(x0, y0);
        ctx.lineTo(x1, y1);
        ctx.stroke();
        if (s.selected) {
          ctx.fillStyle = s.color;
          for (const [x, y] of [[x0, y0], [this.x(s.t1)!, this.y(s.p1)!]] as const) {
            ctx.fillRect(x - 3, y - 3, 6, 6);
          }
        }
        return;
      }
      case "marker": {
        const x = this.x(s.t); const y = this.y(s.p);
        if (x === null || y === null) return;
        const dy = s.up ? 10 : -10;
        ctx.fillStyle = rgba(s.color, s.alpha ?? 0.9);
        ctx.beginPath();
        ctx.moveTo(x, y + dy * 0.4);
        ctx.lineTo(x - 5, y + dy * 1.2);
        ctx.lineTo(x + 5, y + dy * 1.2);
        ctx.closePath();
        ctx.fill();
        if (s.label) {
          const w = ctx.measureText(s.label).width;
          ctx.fillText(s.label, x - w / 2, y + dy * 2);
        }
        return;
      }
      case "text": {
        const x = this.x(s.t); const y = this.y(s.p);
        if (x === null || y === null) return;
        const w = ctx.measureText(s.text).width + 10;
        ctx.fillStyle = "rgba(11,15,20,0.85)";
        ctx.fillRect(x + 6, y - 20, w, 18);
        ctx.fillStyle = s.color;
        ctx.fillText(s.text, x + 11, y - 11);
      }
    }
  }
}
