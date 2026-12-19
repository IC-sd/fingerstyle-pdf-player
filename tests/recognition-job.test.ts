import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mergeRecognitionResult } from '../src/recognition-job.ts';
import { recordRevision, restoreRevision } from '../src/history.ts';
import type { ScoreDocument } from '../src/types.ts';

function score(): ScoreDocument {
  return { version: 1, id: 'a'.repeat(64), recognizer: 'test', name: 'score', fileName: 'score.pdf',
    bpm: 100, capo: 0, tuning: [64, 59, 55, 50, 45, 40], storageRevision: 2,
    settingsIssues: [], settingsConfirmed: true, navigationNotice: false, pages: [],
    measures: [0, 1, 2].map(i => ({ id: `m${i}`, index: i, number: i + 1, page: 0, staff: 0,
      bbox: [0, 0, 100, 100], meter: [4, 4], beats: [], status: 'review', confirmed: i === 1, issues: [] })) };
}

test('recognition merges only requested drafts and keeps current saved state and confirmed edits', () => {
  const current = score(), stale = structuredClone(current);
  stale.capo = 8; stale.storageRevision = 1;
  stale.measures.forEach(m => { m.issues = ['new recognition']; m.confirmed = false; });
  current.history = { head: null, entries: [] };
  const merged = mergeRecognitionResult(current, 4, stale,
    { documentId: current.id, editRevision: 4, measureIds: ['m0', 'm1'] });
  assert.deepEqual(merged.measures[0].issues, ['new recognition']);
  assert.equal(merged.measures[1], current.measures[1]);
  assert.equal(merged.measures[2], current.measures[2]);
  assert.equal(merged.capo, 0); assert.equal(merged.storageRevision, 2);
  assert.equal(merged.history, current.history);
});

test('late results cannot replace a newer revision, another document, or missing selection', () => {
  const current = score(), result = structuredClone(current);
  const request = { documentId: current.id, editRevision: 3, measureIds: ['m0'] };
  assert.throws(() => mergeRecognitionResult(current, 4, result, request), /旧识谱结果未应用/);
  assert.throws(() => mergeRecognitionResult({ ...current, id: 'b'.repeat(64) }, 3, result, request), /旧识谱结果未应用/);
  assert.throws(() => mergeRecognitionResult(current, 3, { ...result, measures: [] }, request), /未对齐/);
  assert.deepEqual(current, score());
});

test('storage revision is not an editable history field and never rolls back on undo', () => {
  const base = score(), edited = structuredClone(base);
  edited.capo = 2; edited.storageRevision = 3;
  const recorded = recordRevision(base, edited, 'capo');
  assert.deepEqual(recorded.history!.entries[0].changes.map(c => c.path), [['capo']]);
  recorded.storageRevision = 4;
  const restored = restoreRevision(recorded, null);
  assert.equal(restored.capo, 0); assert.equal(restored.storageRevision, 4);
  assert.equal(recordRevision(base, { ...base, storageRevision: 9 }, 'save').history!.entries.length, 0);
});
