import assert from 'node:assert/strict';
import { test } from 'node:test';
import { buildScore, firstPlayableRange, measurePlayable, playbackTimeline } from '../src/music.ts';
import type { Measure, ScoreDocument } from '../src/types.ts';
import { reactive } from 'vue';
import { midi } from '@coderline/alphatab';
import { buildGuitarMidi } from '../src/guitar-audio.ts';

test('actual generated MIDI initializes both guitar channels as steel-string, without piano fallback', () => {
  const measure = bar(0), score = buildScore(document([measure]), [measure]);
  const file = new midi.MidiFile();
  new midi.MidiFileGenerator(score, null, new midi.AlphaSynthMidiFileHandler(file)).generate();
  const programs = file.events.filter(event => event instanceof midi.ProgramChangeEvent) as midi.ProgramChangeEvent[];
  assert.deepEqual(programs.map(event => [event.channel, event.program]), [[0,25],[1,25]]);
});

function bar(index: number): Measure {
  return { id: `m${index}`, index, number: index + 1, page: 0, staff: 0, bbox: [0, 0, 100, 100], meter: [4, 4], status: 'ready', issues: [], confirmed: false,
    beats: [0, 1, 2, 3].map(offset => ({ offset, duration: 1, denominator: 4, dotted: false, notes: [{ string: 4, fret: 2, bbox: [10, 10, 20, 20] }], x: offset * 20, hammerToNext: false })) };
}

function document(measures: Measure[]): ScoreDocument {
  return { version: 1, recognizer: 'test', id: 'a'.repeat(64), name: 'test', fileName: 'test.pdf', bpm: 140, capo: 0, tuning: [64, 59, 55, 50, 45, 40], settingsIssues: [], settingsConfirmed: true, navigationNotice: false, pages: [], measures };
}

test('unknown or incomplete measures cannot become playable merely by confirmation', () => {
  const measure = bar(0);
  measure.confirmed = true;
  measure.beats.pop();
  assert.equal(measurePlayable(measure), false);
  const d = document([measure]);
  assert.throws(() => buildScore(d, d.measures), /待校正/);
});

test('a full bar with unresolved notation is blocked even if marked confirmed', () => {
  const measure = bar(0);
  measure.confirmed = true;
  measure.unresolved = [{ raw: '30', bbox: [10, 10, 20, 20], string: 4, detail: '数字粘连' }];
  assert.equal(measurePlayable(measure), false);
  assert.throws(() => buildScore(document([measure]), [measure]), /待校正/);
});

test('Drop B and capo use physical string order and transpose exactly once', () => {
  const m = bar(0);
  m.beats.forEach(b => { b.notes = [{ string: 6, fret: 0, bbox: [0, 0, 10, 10] }]; });
  const d = document([m]);
  d.tuning = [61, 56, 52, 47, 42, 35];
  const pitch = () => buildScore(d, [m]).tracks[0].staves[0].bars[0].voices[0].beats[0].notes[0].realValue;
  assert.equal(pitch(), 35);
  d.capo = 5;
  assert.equal(pitch(), 40);
  m.beats[0].notes[0].string = 1;
  assert.equal(pitch(), 66);
});

test('a tie across source staves sustains in a complete selection and rearticulates when practice starts at its destination', () => {
  const a = bar(0), b = bar(1);
  for (const measure of [a, b]) for (const beat of measure.beats) beat.notes = [{ string: 3, fret: 2, bbox: [10, 10, 20, 20] }];
  b.staff = 1; b.beats[0].notes[0].tie = true;
  const d = document([a, b]);
  const together = buildScore(d, [a, b]).tracks[0].staves[0].bars[1].voices[0].beats[0].notes[0];
  assert.equal(together.isTieDestination, true);
  assert.ok(together.tieOrigin);
  const alone = buildScore(d, [b]).tracks[0].staves[0].bars[0].voices[0].beats[0].notes[0];
  assert.equal(alone.isTieDestination, false);
  assert.equal(alone.realValue, 57);
});

test('a stale tie after a fret change or a rest preserves the new MIDI attack', () => {
  const measure = bar(0);
  measure.beats[1].notes[0].fret = 5;
  measure.beats[1].notes[0].tie = true;
  measure.beats[2].notes = [];
  measure.beats[3].notes[0].tie = true;
  const score = buildScore(document([measure]), [measure]);
  const attacks = buildGuitarMidi(score).events.filter(e => e instanceof midi.NoteOnEvent);
  assert.deepEqual(attacks.map(e => [e.tick, e.noteKey]), [[0, 52], [960, 55], [2880, 52]]);
});

test('practice range stops at an unresolved measure instead of silently skipping it', () => {
  const invalid = bar(2);
  invalid.status = 'review';
  assert.deepEqual(firstPlayableRange(document([bar(0), bar(1), invalid, bar(3)])), [0, 1]);
});

test('guitar string mapping, tuning and capo produce the expected sounding pitches', () => {
  const d = document([bar(0)]);
  const normal = buildScore(d, d.measures);
  assert.equal(normal.tracks[0].staves[0].bars[0].voices[0].beats[0].notes[0].realValue, 52);
  d.capo = 3;
  assert.equal(buildScore(d, d.measures).tracks[0].staves[0].bars[0].voices[0].beats[0].notes[0].realValue, 55);
  d.tuning[3] = 48;
  assert.equal(buildScore(d, d.measures).tracks[0].staves[0].bars[0].voices[0].beats[0].notes[0].realValue, 53);
});

test('eighth note and chord are kept as one beat with simultaneous notes', () => {
  const m = bar(0);
  m.beats[1].duration = 0.5;
  m.beats[1].denominator = 8;
  const next = structuredClone(m.beats[1]);
  next.notes = [{ string: 1, fret: 3, bbox: [10, 10, 20, 20] }, { string: 5, fret: 0, bbox: [10, 30, 20, 40] }];
  m.beats.splice(2, 0, next);
  let offset = 0; m.beats.forEach(beat => { beat.offset = offset; offset += beat.duration; });
  const s = buildScore(document([m]), [m]);
  const beats = s.tracks[0].staves[0].bars[0].voices[0].beats;
  assert.equal(beats[1].playbackDuration, 480);
  assert.deepEqual(beats[2].notes.map(n => n.realValue).sort(), [45, 67]);
  assert.equal(s.masterBars[0].calculateDuration(), 3840);
});

test('same-string chords and unconfirmed tuning are rejected', () => {
  const m = bar(0);
  m.beats[0].notes.push({ string: 4, fret: 3, bbox: [0, 0, 0, 0] });
  assert.equal(measurePlayable(m), false);
  const d = document([bar(0)]);
  d.settingsConfirmed = false;
  assert.throws(() => buildScore(d, d.measures), /调弦/);
});

test('Vue reactive input produces data that can be sent to the rendering worker', () => {
  const d = reactive(document([bar(0)]));
  assert.doesNotThrow(() => structuredClone(buildScore(d, d.measures)));
});

test('overlapping or displaced beat offsets cannot silently change the intended timing', () => {
  const m = bar(0);
  m.beats[1].offset = 0;
  assert.equal(measurePlayable(m), false);
});

test('fixed BPM overrides source tempo changes, including repeated passages', () => {
  const bars = [bar(0), bar(1), bar(2)];
  bars[1].tempo = 80;
  const d = document(bars);
  const score = buildScore(d, [bars[2], bars[0], bars[1]], { fixedBpm: 105 });
  assert.deepEqual(score.masterBars.map(b => b.tempoAutomations.map(a => a.value)), [[105], [], []]);
});

test('section capos survive audio track splitting, a repeat visit and a mid-song start without changing written frets', () => {
  const bars = [bar(0), bar(1), bar(2)];
  bars[1].capo = 2;
  const d = document(bars); d.capo = 5;
  assert.equal(buildScore(d, [bars[2]]).tracks[0].staves[0].bars[0].voices[0].beats[0].notes[0].realValue, 54);
  const score = buildScore(d, [...bars, bars[0]]);
  assert.deepEqual(score.tracks[0].staves[0].bars.map(b => b.voices[0].beats[0].notes[0].fret), [2, 2, 2, 2]);
  const attacks = buildGuitarMidi(score).events.filter((e): e is midi.NoteOnEvent => e instanceof midi.NoteOnEvent);
  assert.deepEqual(attacks.filter(e => e.tick % 3840 === 0).map(e => e.noteKey), [57, 54, 54, 57]);
  assert.deepEqual(firstPlayableRange(d), [0, 2]);
});

test('audio tick timeline crosses bars and repeated visits map to the original PDF', () => {
  const d = document([bar(0), bar(1)]);
  const order = [d.measures[1], d.measures[0], d.measures[1]];
  const timeline = playbackTimeline(buildScore(d, order), d, order);
  assert.deepEqual(timeline.filter(p => p.beat === 0).map(p => [p.start, p.measure]), [[0, 1], [3840, 0], [7680, 1]]);
  assert.equal(timeline.find(p => 4100 >= p.start && 4100 < p.end)?.measure, 0);
});
