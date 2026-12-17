/** Crosshair sync between panes of one layout (time only; each pane finds its own bar). */
export type SyncListener = (from: number, time: number | null) => void;

export class CrosshairSync {
  private listeners = new Set<SyncListener>();
  publish(from: number, time: number | null) {
    for (const l of this.listeners) l(from, time);
  }
  subscribe(l: SyncListener) {
    this.listeners.add(l);
    return () => {
      this.listeners.delete(l);
    };
  }
}
