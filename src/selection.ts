import type { ScoreDocument } from './types';
export interface ScorePoint { page: number; x: number; y: number }
export function gestureRange(document: ScoreDocument, start: ScorePoint, end: ScorePoint): [number, number] | null {
  if (start.page === end.page) {
    const x0 = Math.min(start.x, end.x), x1 = Math.max(start.x, end.x);
    const y0 = Math.min(start.y, end.y), y1 = Math.max(start.y, end.y);
    const hits = document.measures.filter(m => m.page === start.page && m.bbox[0] <= x1 && m.bbox[2] >= x0 && m.bbox[1] <= y1 && m.bbox[3] >= y0);
    return hits.length ? [hits[0].index, hits.at(-1)!.index] : null;
  }
  const closest = (point: ScorePoint) => document.measures.filter(m => m.page === point.page).map(m => ({
    index: m.index,
    distance: Math.max(m.bbox[1] - point.y, point.y - m.bbox[3], 0) * 10 + Math.max(m.bbox[0] - point.x, point.x - m.bbox[2], 0),
  })).sort((a, b) => a.distance - b.distance)[0]?.index;
  const a = closest(start), b = closest(end);
  return a === undefined || b === undefined ? null : [Math.min(a, b), Math.max(a, b)];
}
