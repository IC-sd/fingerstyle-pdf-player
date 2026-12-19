import type { ScoreDocument } from './types';

export interface RecognitionRequest {
  documentId: string;
  editRevision: number;
  measureIds: string[];
}

/** Merge only this request's drafts; saved settings, history and tokens stay current. */
export function mergeRecognitionResult(current: ScoreDocument, editRevision: number,
  result: ScoreDocument, request: RecognitionRequest): ScoreDocument {
  if (current.id !== request.documentId || result.id !== request.documentId
    || editRevision !== request.editRevision) {
    throw new Error('乐谱已修改，旧识谱结果未应用，当前校正已保留。');
  }
  const selected = new Set(request.measureIds);
  const replacements = new Map(result.measures.filter(m => selected.has(m.id)).map(m => [m.id, m]));
  const originals = new Map(current.measures.map(m => [m.id, m]));
  if ([...selected].some(id => !originals.has(id) || !replacements.has(id))) {
    throw new Error('识谱结果与选区小节未对齐，当前校正已保留。');
  }
  return { ...current, measures: current.measures.map(m =>
    selected.has(m.id) && !m.confirmed ? replacements.get(m.id)! : m) };
}
