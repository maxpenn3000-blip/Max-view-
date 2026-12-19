/** Squarified treemap (Bruls, Huizing & van Wijk, 2000). Pure: no DOM. */
export interface Rect { x: number; y: number; w: number; h: number }
export interface Placed<T> extends Rect { item: T }

function worst(row: number[], side: number): number {
  const s = row.reduce((a, b) => a + b, 0);
  const max = Math.max(...row), min = Math.min(...row);
  return Math.max((side * side * max) / (s * s), (s * s) / (side * side * min));
}

/** Lays out items (any order) so each rectangle's area is proportional to its weight. */
export function squarify<T>(items: T[], weight: (t: T) => number, box: Rect): Placed<T>[] {
  const valid = items.map((item) => ({ item, w: weight(item) }))
    .filter((d) => Number.isFinite(d.w) && d.w > 0)
    .sort((a, b) => b.w - a.w);
  const total = valid.reduce((a, d) => a + d.w, 0);
  if (!valid.length || box.w <= 0 || box.h <= 0) return [];
  const scale = (box.w * box.h) / total;
  const areas = valid.map((d) => d.w * scale);
  const out: Placed<T>[] = [];
  let { x, y, w, h } = box;
  let i = 0;
  while (i < areas.length) {
    const side = Math.min(w, h);
    const row = [areas[i]!];
    let j = i + 1;
    while (j < areas.length && worst([...row, areas[j]!], side) <= worst(row, side)) row.push(areas[j++]!);
    const sum = row.reduce((a, b) => a + b, 0);
    if (w >= h) { // vertical strip on the left
      const sw = sum / h;
      let cy = y;
      row.forEach((a, k) => { const rh = a / sw; out.push({ x, y: cy, w: sw, h: rh, item: valid[i + k]!.item }); cy += rh; });
      x += sw; w -= sw;
    } else { // horizontal strip on top
      const sh = sum / w;
      let cx = x;
      row.forEach((a, k) => { const rw = a / sh; out.push({ x: cx, y, w: rw, h: sh, item: valid[i + k]!.item }); cx += rw; });
      y += sh; h -= sh;
    }
    i = j;
  }
  return out;
}
