import assert from 'node:assert/strict';
import { test } from 'node:test';
import { midi, model, Settings } from '@coderline/alphatab';
import { buildGuitarMidi, replaceGuitarMidi, GUITAR_CHANNELS } from '../src/guitar-audio.ts';
import { buildScore } from '../src/music.ts';
import { formatBeats, parseBeats } from '../src/notation.ts';
import type { Beat, Measure, ScoreDocument } from '../src/types.ts';

const note = (string: number, fret = 0) => ({ string, fret, bbox: [0, 0, 10, 10] as [number, number, number, number] });
function beat(offset: number, string = 6, fret = 0): Beat {
  return { offset, duration: 1, denominator: 4, dotted: false, notes: [note(string, fret)], x: offset * 20, hammerToNext: false };
}
function bar(index = 0): Measure {
  return { id: `guitar-${index}`, index, number: index + 1, page: 0, staff: 0, bbox: [0, 0, 100, 100], meter: [4, 4], status: 'ready', issues: [], confirmed: false,
    beats: [0, 1, 2, 3].map((t, i) => beat(t, 6 - i)) };
}
function document(measures: Measure[]): ScoreDocument {
  return { version: 1, recognizer: 'test', id: 'b'.repeat(64), name: 'guitar sampler', fileName: 'test.pdf', bpm: 140, capo: 0, tuning: [64, 59, 55, 50, 45, 40], settingsIssues: [], settingsConfirmed: true, navigationNotice: false, pages: [], measures };
}
function native(score: model.Score): midi.MidiFile {
  const file = new midi.MidiFile();
  const generator = new midi.MidiFileGenerator(score, new Settings(), new midi.AlphaSynthMidiFileHandler(file));
  generator.applyTranspositionPitches = false; generator.generate(); return file;
}
const attacks = (file: midi.MidiFile) => file.events.filter((e): e is midi.NoteOnEvent => e instanceof midi.NoteOnEvent);
const attackSignature = (file: midi.MidiFile) => attacks(file).map(e => [e.tick, e.noteKey, e.noteVelocity].join(':')).sort();
const gates = (file: midi.MidiFile) => file.events.filter(e => e instanceof midi.NoteOnEvent || e instanceof midi.NoteOffEvent).map(e => {
  const n = e as midi.NoteEvent; return [e instanceof midi.NoteOnEvent ? 'on' : 'off', e.tick, n.noteKey].join(':');
}).sort();
const bends = (file: midi.MidiFile) => file.events.filter((e): e is midi.NoteBendEvent => e instanceof midi.NoteBendEvent).map(e => [e.tick, e.noteKey, e.value].join(':')).sort();

test('an individual muted bass and unnumbered slides survive editing and reach separate MIDI strings', () => {
  const b = bar();
  const text = '4 1:/8,3:/9,5:1m\n4 4:5v,6:3v\n2 2:3';
  b.beats = parseBeats(text,b);
  assert.equal(formatBeats(b),text);
  const file = buildGuitarMidi(buildScore(document([b]),[b]));
  const gate = (track: number) => (file.events.find(e=>e instanceof midi.NoteOffEvent && e.track===track))?.tick ?? 0;
  assert.ok(gate(4)>0 && gate(4)<480 && gate(0)>=960 && gate(2)>=960);
  for (const track of [0,2,3,5]) {
    const bends = file.events.filter((e): e is midi.NoteBendEvent => e instanceof midi.NoteBendEvent && e.track===track);
    assert.ok(bends.length>2 && bends.some(e=>e.value<2147483648));
  }
  assert.throws(()=>parseBeats('4 1:/8~',b),/滑入/);
});

test('percussion, chords and ties survive editing without extra guitar attacks', () => {
  const b = bar();
  const text = '4 2:0,3:0 DS slap\n4 2:0~,3:0~ tap\n4 slap\n4 2:0,3:0 US';
  b.beats = parseBeats(text, b);
  assert.equal(formatBeats(b), text);
  assert.throws(() => parseBeats('4 3:2 tap slap', b), /打板/);
  assert.throws(() => parseBeats('4 tap tap', b), /打板/);
  const on = attacks(buildGuitarMidi(buildScore(document([b]), [b])));
  assert.deepEqual(on.filter(e => e.channel === 9).map(e => [e.tick,e.noteKey]), [[0,38],[960,43],[1920,38]]);
  assert.deepEqual(on.filter(e => e.channel !== 9).map(e => [e.tick,e.noteKey]), [[0,55],[40,59],[2880,59],[2920,55]]);
});

test('tapping retains guitar pitches and dynamics, arpeggios spread bass to treble', () => {
  const b = bar();
  const text = '4 6:3 TAP\n4 6:3\n2 2:2,3:0,4:0,5:2,6:3 DS AR';
  b.beats = parseBeats(text,b);
  assert.equal(formatBeats(b),text);
  const file = buildGuitarMidi(buildScore(document([b]), [b]));
  const on = attacks(file);
  assert.deepEqual(on.slice(0,2).map(e=>[e.tick,e.noteKey]),[[0,43],[960,43]]);
  assert.ok(on[0].noteVelocity < on[1].noteVelocity);
  assert.deepEqual(on.slice(2).map(e=>[e.tick,e.noteKey]),[[1920,43],[1950,47],[1980,50],[2010,55],[2040,61]]);
  assert.ok(on.every(e=>e.channel!==9));
});

test('hammer and pull affect only the changing string of the next chord', () => {
  const b = bar();
  b.beats = parseBeats('4 2:3,6:3 H\n4 2:1 H\n4 2:3,6:5\n4 6:0',b);
  const score = buildScore(document([b]),[b]);
  const on = attacks(buildGuitarMidi(score));
  const melody = on.filter(e=>e.track===1), bass = on.filter(e=>e.track===5);
  assert.deepEqual(melody.map(e=>e.noteKey),[62,60,62]);
  assert.ok(melody[0].noteVelocity > melody[1].noteVelocity);
  assert.equal(melody[1].noteVelocity,melody[2].noteVelocity);
  assert.equal(bass[0].noteVelocity,bass[1].noteVelocity);
});

test('a final sixteenth with explicit short ending evidence lasts just 240 ticks', () => {
  const b = bar();
  b.beats = parseBeats('16 3:2',b);
  b.shortEnding = true;
  const score = buildScore(document([b]),[b]);
  assert.equal(score.masterBars[0].calculateDuration(),240);
  const file = buildGuitarMidi(score);
  assert.deepEqual(gates(file), ['off:240:57','on:0:57']);
});

test('six physical string presets keep all attacks and exclude the drum channel', () => {
  const b = bar(); b.beats[0].notes = [1, 2, 3, 4, 5, 6].map(s => note(s));
  const score = buildScore(document([b]), [b]);
  const snapshot = model.JsonConverter.scoreToJson(score);
  const file = buildGuitarMidi(score);
  const programs = file.events.filter((e): e is midi.ProgramChangeEvent => e instanceof midi.ProgramChangeEvent);
  assert.deepEqual(programs.map(e => [e.channel, e.program]).sort((a, b) => a[0] - b[0]), GUITAR_CHANNELS.flatMap((channels, i) => channels.map(channel => [channel, 25 + i])).sort((a, b) => a[0] - b[0]));
  assert.equal(programs.some(p => p.channel === 9), false);
  assert.deepEqual(attackSignature(file), attackSignature(native(score)));
  assert.equal(model.JsonConverter.scoreToJson(score), snapshot, 'rendered/user score is immutable');
  assert.equal(file.tracks.length, 1, 'single-track MIDI retains alphaTab native event ordering');
});

test('custom tuning, capo, harmonics and same-pitch different-string attacks retain exact native pitch', () => {
  const b = bar(); b.beats[0].notes = [note(1), note(2, 5)];
  b.beats[1].notes = [{ ...note(3, 12), harmonic: { type: 'natural', touch: 12 } }];
  const d = document([b]); d.tuning = [62, 57, 54, 48, 43, 33]; d.capo = 3;
  const score = buildScore(d, [b]);
  assert.deepEqual(attackSignature(buildGuitarMidi(score)), attackSignature(native(score)));
  const equalPitch = attacks(buildGuitarMidi(score)).filter(n => n.tick === 0);
  assert.equal(equalPitch[0].noteKey, equalPitch[1].noteKey);
  assert.notEqual(equalPitch[0].channel, equalPitch[1].channel);
});

test('empty per-string grace beats preserve first grace shift and later attacks on every string', () => {
  const b = bar();
  b.beats.splice(0, 0, { ...beat(0, 2, 1), duration: 0, denominator: 8, grace: true });
  b.beats.splice(3, 0, { ...beat(2, 5, 2), duration: 0, denominator: 8, grace: true });
  const score = buildScore(document([b]), [b]);
  const before = native(score), after = buildGuitarMidi(score);
  assert.ok(before.tickShift > 0);
  assert.equal(after.tickShift, before.tickShift);
  assert.deepEqual(attackSignature(after), attackSignature(before));
  const graceKey = score.tracks[0].staves[0].bars[0].voices[0].beats[0].notes[0].realValue;
  assert.deepEqual(after.events.filter(e => e instanceof midi.NoteOffEvent && e.noteKey === graceKey).map(e => e.tick), before.events.filter(e => e instanceof midi.NoteOffEvent && e.noteKey === graceKey).map(e => e.tick));
});

test('explicit cross-bar tie keeps one attack and its full native duration', () => {
  const a = bar(0), b = bar(1);
  a.beats[3].notes = [note(6, 3)]; b.beats[0].notes = [{ ...note(6, 3), tie: true }];
  const score = buildScore(document([a, b]), [a, b]);
  const before = native(score), after = buildGuitarMidi(score);
  assert.deepEqual(attackSignature(after), attackSignature(before));
  const tiedKey = 43;
  assert.deepEqual(after.events.filter(e => e instanceof midi.NoteOffEvent && e.noteKey === tiedKey).map(e => e.tick), before.events.filter(e => e instanceof midi.NoteOffEvent && e.noteKey === tiedKey).map(e => e.tick));
});

test('original brush order, slide curve and attack timing survive string routing', () => {
  for (const stroke of ['down', 'up'] as const) {
    const b = bar(); b.beats[0].notes = [note(1), note(3, 2), { ...note(6), slide: true }]; b.beats[0].stroke = stroke;
    b.beats[1].notes = [note(6, 3)];
    const score = buildScore(document([b]), [b]);
    const before = native(score), after = buildGuitarMidi(score);
    assert.deepEqual(attackSignature(after), attackSignature(before));
    assert.deepEqual(bends(after), bends(before));
    const opening = attacks(after).filter(e => e.tick < 100);
    assert.ok(new Set(opening.map(e => e.tick)).size > 1, 'brush attacks cannot collapse to a simultaneous chord');
  }
});

test('fingerstyle bass rings across other strings, then stops at next pluck or written rest', () => {
  const b = bar(); b.beats[1].notes = [note(1)]; b.beats[2].notes = [note(6)]; b.beats[3].notes = [];
  const score = buildScore(document([b]), [b]), file = buildGuitarMidi(score);
  const bassOffs = file.events.filter((e): e is midi.NoteOffEvent => e instanceof midi.NoteOffEvent && e.noteKey === 40);
  assert.deepEqual(bassOffs.map(e => e.tick), [1920, 2880]);
  assert.ok(bassOffs[0].tick > native(score).events.filter((e): e is midi.NoteOffEvent => e instanceof midi.NoteOffEvent && e.noteKey === 40)[0].tick);
  const atNextAttack = file.events.filter(e => e.tick === 1920 && (e instanceof midi.NoteOffEvent || e instanceof midi.NoteOnEvent));
  assert.ok(atNextAttack[0] instanceof midi.NoteOffEvent, 'release old voice before plucking same pitch');
});

test('dead notes and palm damping preserve alphaTab short gates', () => {
  const b = bar(); b.beats.forEach((v, i) => { if (i % 2) v.palmMute = true; else v.notes[0].dead = true; });
  const score = buildScore(document([b]), [b]);
  assert.deepEqual(gates(buildGuitarMidi(score)), gates(native(score)));
});

test('body percussion stays on channel 9 and does not use guitar sample programs', () => {
  const b = bar(); b.beats[0].percussion = 'tap'; b.beats[2].percussion = 'slap';
  const score = buildScore(document([b]), [b]), before = native(score), after = buildGuitarMidi(score);
  const percussion = (file: midi.MidiFile) => attacks(file).filter(e => e.channel === 9).map(e => [e.tick, e.noteKey, e.noteVelocity]);
  assert.deepEqual(percussion(after), percussion(before));
  assert.equal(percussion(after).length, 2);
  assert.equal(attacks(after).filter(e => e.channel === 9).every(e => e.track === 6), true);
});

test('pickup brush and final releases preserve the native score end', () => {
  const a = bar(0), b = bar(1); a.pickup = true; a.beats = [beat(0)]; a.beats[0].notes = [note(1), note(6)]; a.beats[0].stroke = 'down';
  const score = buildScore(document([a, b]), [a, b]);
  const before = native(score), after = buildGuitarMidi(score);
  const ends = (file: midi.MidiFile) => file.events.filter(e => e instanceof midi.EndOfTrackEvent).map(e => e.tick);
  assert.deepEqual(ends(after), ends(before));
  assert.ok(after.events.every(e => e.tick <= Math.max(...ends(after))));
  assert.deepEqual(attackSignature(after), attackSignature(before));
});

test('midiLoad replacement preserves the original file identity and refuses mismatched grace time', () => {
  const b = bar(), score = buildScore(document([b]), [b]), file = native(score), identity = file;
  replaceGuitarMidi(file, score);
  assert.equal(file, identity);
  assert.deepEqual(attackSignature(file), attackSignature(native(score)));
  file.tickShift = 60;
  assert.throws(() => replaceGuitarMidi(file, score), /装饰音时间/);
});

test('half-step bend and return round-trips and changes only the fretted voice', () => {
  const m = bar();
  const text = '4 2:7b,6:0\n4 2:7\n2 r';
  m.beats = parseBeats(text, m);
  assert.equal(formatBeats(m), text);
  for (const token of ['xb', '0b', '7/b', '7~b', '/7b', '7@N7b'])
    assert.throws(() => parseBeats('1 2:' + token, m), /推弦/);
  const file = buildGuitarMidi(buildScore(document([m]), [m]), undefined, true);
  const curves = file.events.filter((e): e is midi.NoteBendEvent => e instanceof midi.NoteBendEvent);
  const values = curves.filter(e => e.track === 1 && e.tick <= 960).map(e => e.value);
  assert.equal(Math.max(...values), 0x88000000);
  assert.equal(values.at(-1), 0x80000000);
  assert.ok(curves.filter(e => e.track === 5).every(e => e.value === 0x80000000));
  assert.deepEqual(attacks(file).filter(e => e.track === 1).map(e => [e.tick, e.noteKey]), [[0,66],[960,66]]);
});

test('a tied bend returns in its written beat and sustains without re-plucking', () => {
  const a = bar(0), b = bar(1);
  a.beats = parseBeats('2 r\n4 r\n8 r\n8 2:7b', a);
  b.beats = parseBeats('8 2:7~,6:3\n8 3:0\n2 r\n4 r', b);
  const full = buildGuitarMidi(buildScore(document([a,b]), [a,b]));
  const solo = buildGuitarMidi(buildScore(document([a,b]), [a]));
  const curve = (f: midi.MidiFile) => f.events.filter((e): e is midi.NoteBendEvent =>
    e instanceof midi.NoteBendEvent && e.track === 1).map(e => [e.tick, e.value]);
  assert.deepEqual(curve(full), curve(solo));
  assert.deepEqual(curve(full).at(-1), [3840, 0x80000000]);
  assert.equal(attacks(full).filter(e => e.track === 1).length, 1);
  assert.ok(full.events.some(e => e instanceof midi.NoteOffEvent && e.track === 1 && e.tick === 4320));
});

test('fingerstyle accentuates the melody without changing timing, pitch, gates or slides', () => {
  const m = bar();
  m.beats = parseBeats('4 1:3,3:0,6:3 slap\n4 2:2/\n4 2:4\n4 4:x,5:x,6:x US', m);
  const score = buildScore(document([m]), [m]);
  const flat = buildGuitarMidi(score), played = buildGuitarMidi(score, undefined, true);
  assert.deepEqual(gates(played), gates(flat));
  assert.deepEqual(bends(played), bends(flat));
  const voices = attacks(played);
  const velocity = (track: number) => voices.find(e => e.track === track)!.noteVelocity;
  assert.ok(velocity(0) > velocity(5) && velocity(5) > velocity(2));
  assert.ok(velocity(6) < attacks(flat).find(e => e.track === 6)!.noteVelocity);
  assert.ok(voices.filter(e => e.tick >= 2880).every(e => e.noteVelocity < velocity(2)));
  assert.ok(voices.every(e => e.noteVelocity > 0 && e.noteVelocity <= 127));
  const target = native(score);
  replaceGuitarMidi(target, score, undefined, true);
  assert.deepEqual(attackSignature(target), attackSignature(played));
  assert.deepEqual(attackSignature(buildGuitarMidi(score)), attackSignature(flat));
});
