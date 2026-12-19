import assert from 'node:assert/strict';
import { test } from 'node:test';
import { editLayout } from '../src/geometry';
import { measurePlayable } from '../src/music';
import type { Measure, ScoreDocument } from '../src/types';

function fixture(): ScoreDocument {
  const measures: Measure[] = [[10, 20, 110, 90], [110, 20, 210, 90], [10, 120, 210, 200]].map((bbox, index) => ({
    id: `original-${index}`, index, number: index + 1, page: 0, staff: index === 2 ? 1 : 0,
    bbox: bbox as Measure['bbox'], meter: [4, 4], status: 'ready', confirmed: false, issues: [],
    beats: [0, 1, 2, 3].map(offset => ({ offset, duration: 1, denominator: 4, dotted: false,
      notes: [{ string: 1, fret: 3, bbox: [20, 30, 25, 40] }], x: 20, hammerToNext: false })),
  }));
  return { version: 1, recognizer: 'test', id: 'a'.repeat(64), name: 'test', fileName: 'test.pdf', bpm: 100, capo: 0,
    tuning: [64, 59, 55, 50, 45, 40], settingsConfirmed: true, settingsIssues: [], navigationNotice: false,
    pages: [{ index: 0, width: 500, height: 700, kind: 'image', measureIds: measures.map(m => m.id) }], measures };
}

test('split and merge reset only affected music while preserving other corrections and IDs', () => {
  const original = fixture();
  const split = editLayout(original, { type: 'split', index: 0, x: 60 }).document;
  assert.equal(split.measures.length, 4);
  assert.equal(split.measures[0].beats.length, 0);
  assert.equal(measurePlayable(split.measures[0]), false);
  assert.equal(split.measures[2].id, original.measures[1].id);
  assert.equal(measurePlayable(split.measures[2]), true);
  assert.deepEqual(original.measures.map(m => m.number), [1, 2, 3]);
  assert.equal(original.measures[0].beats.length, 4);
  const merged = editLayout(split, { type: 'merge', index: 0 }).document;
  assert.deepEqual(merged.measures[0].bbox, original.measures[0].bbox);
  assert.deepEqual(merged.pages[0].measureIds, merged.measures.map(m => m.id));
});

test('manual rectangles reject overlap and tiny ranges, and sort by row instead of top edge', () => {
  const original = fixture();
  assert.throws(() => editLayout(original, { type: 'add', page: 0, box: [20, 30, 80, 80] }), /重叠/);
  assert.throws(() => editLayout(original, { type: 'add', page: 0, box: [300, 30, 302, 32] }), /太小/);
  const added = editLayout(original, { type: 'add', page: 0, box: [310, 85, 210, 25] });
  assert.equal(added.focus, 2);
  assert.deepEqual(added.document.measures[2].bbox, [210, 25, 310, 85]);
  assert.equal(added.document.measures[3].id, 'original-2');
});

test('deletion maintains page references and empty documents; invalid merges are rejected', () => {
  const original = fixture();
  assert.throws(() => editLayout(original, { type: 'merge', index: 1 }), /同一行/);
  assert.throws(() => editLayout(original, { type: 'split', index: 0, x: 11 }), /边缘/);
  let updated = original;
  for (let i = 0; i < 3; i++) updated = editLayout(updated, { type: 'remove', index: 0 }).document;
  assert.equal(updated.measures.length, 0);
  assert.deepEqual(updated.pages[0].measureIds, []);
  assert.equal(editLayout(original, { type: 'remove', index: 2 }).focus, 1);
});
