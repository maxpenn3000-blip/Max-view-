import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { fmtPrice } from "../charts/data";
import { type AlertTriggeredEvent, onEvent } from "../realtime/bus";

/** Shows alert triggers pushed by the worker. */
export function Toasts() {
  const [items, setItems] = useState<AlertTriggeredEvent[]>([]);
  const qc = useQueryClient();
  useEffect(() => onEvent((e) => {
    if (e.type !== "alert.triggered") return;
    const ev = e as AlertTriggeredEvent;
    setItems((xs) => [...xs.filter((x) => x.id !== ev.id), ev].slice(-5));
    qc.invalidateQueries({ queryKey: ["alerts"] });
  }), [qc]);
  if (!items.length) return null;
  return (
    <div className="toasts" aria-live="polite">
      {items.map((t) => (
        <div key={t.id} className="toast" role="status">
          <b>{t.symbol}</b> crossed {t.direction} {fmtPrice(t.level)}
          <div className="muted small">
            at {fmtPrice(t.price)} via {t.source} ({t.feed_class}) · {new Date(t.as_of).toLocaleTimeString()}
          </div>
          <button className="secondary sm" aria-label="Dismiss"
                  onClick={() => setItems((xs) => xs.filter((x) => x.id !== t.id))}>×</button>
        </div>
      ))}
    </div>
  );
}
