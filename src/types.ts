export type Box = [number, number, number, number];
export interface RecognitionEvidence { state: 'explicit' | 'inferred' | 'missing' | 'manual'; detail: string; raw?: string; checked?: boolean }
export type MarkTool = 'select' | 'add' | 'split' | 'remove';
export type LayoutEdit = { type: 'add'; page: number; box: Box }
  | { type: 'split'; index: number; x: number }
  | { type: 'remove' | 'merge'; index: number };
export interface Note {
  string: number; fret: number; bbox: Box; dead?: boolean; tie?: boolean; slide?: boolean; slideIn?: boolean; slideDown?: boolean; palmMute?: boolean; bendRelease?: boolean;
  harmonic?: { type: 'natural' | 'artificial' | 'tap'; touch: number };
  raw?: string; parenthesized?: boolean; linkEvidence?: RecognitionEvidence;
  inferredContinuation?: boolean;
}
export interface Beat {
  offset: number; duration: number; denominator: number; dotted: boolean;
  notes: Note[]; x: number; hammerToNext: boolean;
  dots?: number; tuplet?: [number, number]; palmMute?: boolean; stroke?: 'down' | 'up'; arpeggio?: boolean; tapping?: boolean;
  percussion?: 'tap' | 'slap'; letRing?: boolean;
  rhythmEvidence?: RecognitionEvidence;
  grace?: boolean;
  sourceBeat?: number;
}
export interface Measure {
  id: string; index: number; number: number; page: number; staff: number; bbox: Box;
  meter: [number, number]; beats: Beat[]; status: 'ready' | 'review'; issues: string[]; confirmed: boolean;
  voices?: Beat[][];
  source?: 'vector' | 'raster' | 'manual' | 'optical' | 'neural';
  evidence?: { pitch: RecognitionEvidence; rhythm: RecognitionEvidence };
  unresolved?: { raw: string; bbox: Box; string?: number; detail: string; category?: string }[];
  scaleCheck?: { scales: number[]; selectedScale: number; agreement: boolean; alternatives: string[] };
  staffGeometry?: { lines: number[]; left: number; right: number };
  rhythmRecovery?: { method: string; upstream: string; scales: number[]; before: number[][] };
  tempo?: number; capo?: number; repeatStart?: boolean; repeatEnd?: number; endings?: number[]; pickup?: boolean; shortEnding?: boolean;
  segno?: boolean; coda?: boolean; fine?: boolean; toCoda?: boolean;
  navigation?: { kind: 'ds' | 'dc'; ending: 'fine' | 'coda' | 'end' };
}
export interface RevisionChange { path: (string | number)[]; before?: unknown; after?: unknown; hadBefore: boolean; hadAfter: boolean }
export interface Revision { id: string; parent: string | null; time: string; label: string; changes: RevisionChange[] }
export interface ScoreDocument {
  storageRevision?: number;
  version: number; recognizer: string; id: string; name: string; fileName: string;
  bpm: number; capo: number; tuning: number[]; settingsIssues: string[]; letRing?: boolean;
  settingsConfirmed: boolean; navigationNotice: boolean;
  settingsEvidence?: Partial<Record<'bpm' | 'capo' | 'tuning' | 'meter', RecognitionEvidence>>;
  jumps?: { id: string; fromId: string; toId: string; times: number }[];
  pages: { index: number; width: number; height: number; kind: string; measureIds: string[] }[];
  measures: Measure[];
  history?: { head: string | null; entries: Revision[] };
}
export interface LibraryItem { id: string; name: string; fileName: string; pages: number; ready: number; total: number }
export interface OpenResult { document: ScoreDocument; pdf: Uint8Array }
export interface SaveResult { ok: true; storageRevision: number }
declare global {
  interface Window {
    guitar?: { list(): Promise<LibraryItem[]>; open(id: string): Promise<OpenResult>; importPdf(): Promise<OpenResult | null>; save(document: ScoreDocument): Promise<SaveResult>;
      rerecognize(document: ScoreDocument, ids: string[], mode: 'optical' | 'neural'): Promise<ScoreDocument>;
      cancel(): Promise<void>; close(): Promise<void>; onClosing(callback: () => void): void;
      onProgress(callback: (progress: {completed: number; total: number; message: string}) => void): () => void };
  }
}
