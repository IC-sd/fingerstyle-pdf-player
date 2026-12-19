import { test } from 'node:test';
import assert from 'node:assert/strict';
import { formatBeats, parseBeats } from '../src/notation.ts';
import { buildScore, measurePlayable } from '../src/music.ts';
import { playbackOrder } from '../src/sequence.ts';
import type { Measure, ScoreDocument } from '../src/types.ts';

const m = (index: number): Measure => ({ id: `m${index}`, index, number: index + 1, page: 0, staff: 0, bbox: [0, 0, 100, 100], meter: [4, 4], beats: [], status: 'review', confirmed: true, issues: [] });
const d = (measures: Measure[]): ScoreDocument => ({ id: 'a'.repeat(64), version: 1, recognizer: 'test', name: 'test', fileName: 'test.pdf', bpm: 100, capo: 0, tuning: [64, 59, 55, 50, 45, 40], settingsIssues: [], settingsConfirmed: true, navigationNotice: false, pages: [], measures });

test('tuplets, dots and techniques roundtrip and render their sounding pitches', () => {
  const bar = m(0);
  const text = '8 1:12@N12 T3:2\n8 2:7@A12 T3:2\n8 3:x T3:2\n4 4:2 PM\n4 tap\n4 2:3,3:0 DS';
  bar.beats = parseBeats(text, bar);
  assert.equal(formatBeats(bar), text);
  assert.equal(measurePlayable(bar), true);
  const score = buildScore(d([bar]), [bar]);
  const beats = score.tracks[0].staves[0].bars[0].voices[0].beats;
  assert.equal(beats[0].playbackDuration, 320);
  assert.equal(beats[0].notes[0].realValue, 76);
  assert.equal(beats[1].notes[0].realValue, 78);
  assert.equal(beats[2].notes[0].isDead, true);
  assert.equal(beats[3].notes[0].isPalmMute, true);
  assert.equal(score.tracks[1].staves[0].bars[0].voices[0].beats[4].notes[0].realValue, 43);
  assert.equal(score.masterBars[0].calculateDuration(), 3840);
});

test('malformed techniques and mismatched durations cannot enable playback', () => {
  assert.throws(() => parseBeats('4 1:3 PM UNKNOWN', m(0)), /未知/);
  assert.throws(() => parseBeats('4 1:3 DS US', m(0)), /同时/);
  const bar = m(0); bar.beats = parseBeats('1 1:3', bar); bar.beats[0].duration = 3;
  assert.equal(measurePlayable(bar), false);
});

test('first/second endings and selected-range jumps preserve original IDs', () => {
  const bars = [m(0), m(1), m(2)];
  bars[0].repeatStart = true; bars[1].endings = [1]; bars[1].repeatEnd = 2; bars[2].endings = [2];
  assert.deepEqual(playbackOrder(d(bars), bars, true).map(b => b.number), [1, 2, 1, 3]);
  assert.deepEqual(playbackOrder(d(bars), bars, false), bars);
  const doc = d([m(0), m(1), m(2)]);
  doc.jumps = [{ id: 'dc', fromId: 'm2', toId: 'm0', times: 1 }];
  assert.deepEqual(playbackOrder(doc, doc.measures, true).map(b => b.number), [1, 2, 3, 1, 2, 3]);
  assert.throws(() => playbackOrder(doc, [doc.measures[2]], true), /选区外/);
});

test('tempo changes carry forward and survive a jump back to earlier bars', () => {
  const bars = [m(0), m(1), m(2)];
  bars.forEach(b => { b.beats = parseBeats('1 1:0', b); });
  bars[1].tempo = 80;
  const doc = d(bars);
  const score = buildScore(doc, [bars[2], bars[0], bars[1], bars[2]]);
  assert.deepEqual(score.masterBars.map(b => b.tempoAutomations.map(a => a.value)), [[80], [100], [80], []]);
});

test('a navigation mark inside a skipped ending never fires', () => {
  const bars = [m(0), m(1), m(2), m(3)];
  bars[0].repeatStart = true;
  bars[1].repeatEnd = 2;
  bars[2].endings = [1];
  const doc = d(bars);
  doc.jumps = [{ id: 'skipped', fromId: 'm2', toId: 'm0', times: 1 }];
  assert.deepEqual(playbackOrder(doc, bars, true).map(b => b.number), [1, 2, 1, 2, 4]);
});
