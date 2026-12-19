import fs from 'node:fs';
import { createHash } from 'node:crypto';
import { midi, model, Settings } from '@coderline/alphatab';
import { buildScore, effectiveCapo } from '../src/music.ts';
import { buildGuitarMidi } from '../src/guitar-audio.ts';
import { prepareAudition } from '../src/audition.ts';

const rows = [], inputScoreHashes = {};
const native = score => {
  const file = new midi.MidiFile();
  const generator = new midi.MidiFileGenerator(score, new Settings(), new midi.AlphaSynthMidiFileHandler(file));
  generator.applyTranspositionPitches = false; generator.generate(); return file;
};
const attacks = file => file.events.filter(e => e instanceof midi.NoteOnEvent).map(e => [e.tick, e.noteKey, e.noteVelocity].join(':')).sort();
const bends = file => file.events.filter(e => e instanceof midi.NoteBendEvent).map(e => [e.tick, e.noteKey, e.value].join(':')).sort();
const ends = file => file.events.filter(e => e instanceof midi.EndOfTrackEvent).map(e => e.tick);
for (let i = 1; i <= 26; i++) {
  const path = `test-results/playback-corpus/scores/score-${String(i).padStart(2, '0')}.json`;
  inputScoreHashes[`score-${String(i).padStart(2, '0')}.json`] = createHash('sha256').update(fs.readFileSync(path)).digest('hex');
  const doc = JSON.parse(fs.readFileSync(path, 'utf8'));
  const groups = [];
  for (const measure of doc.measures) {
    const previous = groups.at(-1);
    if (!previous || effectiveCapo(doc, previous[0]) !== effectiveCapo(doc, measure)) groups.push([measure]);
    else previous.push(measure);
  }
  for (const group of groups) {
    const prepared = prepareAudition(doc, group);
    if (!prepared.document) throw new Error(`${doc.name}: ${prepared.error}`);
    const score = buildScore(prepared.document, prepared.measures);
    const snapshot = model.JsonConverter.scoreToJson(score);
    const before = native(score), after = buildGuitarMidi(score);
    const sourceBeats = score.tracks[0].staves[0].bars.flatMap(b => b.voices.flatMap(v => v.beats));
    const row = {
      score: i, name: doc.name, inputRecognizer: doc.recognizer, start: group[0].number, count: group.length,
      attacks: attacks(before).length, graceBeats: sourceBeats.filter(b => b.graceType !== model.GraceType.None).length,
      brushBeats: sourceBeats.filter(b => b.brushType !== model.BrushType.None).length,
      ties: sourceBeats.flatMap(b => b.notes).filter(n => n.isTieDestination).length,
      identicalAttacks: JSON.stringify(attacks(before)) === JSON.stringify(attacks(after)),
      identicalPitchCurves: JSON.stringify(bends(before)) === JSON.stringify(bends(after)),
      identicalTickShift: before.tickShift === after.tickShift,
      identicalScoreEnd: JSON.stringify(ends(before)) === JSON.stringify(ends(after)),
      sourceUnmodified: snapshot === model.JsonConverter.scoreToJson(score),
    };
    row.passed = row.identicalAttacks && row.identicalPitchCurves && row.identicalTickShift && row.identicalScoreEnd && row.sourceUnmodified;
    rows.push(row);
  }
}
const report = { version: JSON.parse(fs.readFileSync('package.json','utf8')).version, guitarAudioSourceSha256: createHash('sha256').update(fs.readFileSync('src/guitar-audio.ts')).digest('hex'), generatedAt: new Date().toISOString(), scope: 'Native alphaTab versus per-string sampler MIDI. Checks attack pitch/time/velocity, slide curves, grace shift, endpoint, source immutability; natural note release is deliberately different.', scores: 26, groups: rows.length, measures: rows.reduce((sum, r) => sum + r.count, 0), attacks: rows.reduce((sum, r) => sum + r.attacks, 0), graceBeats: rows.reduce((sum, r) => sum + r.graceBeats, 0), brushBeats: rows.reduce((sum, r) => sum + r.brushBeats, 0), ties: rows.reduce((sum, r) => sum + r.ties, 0), passed: rows.every(r => r.passed), rows };
report.inputScoreHashes = inputScoreHashes;
fs.writeFileSync('test-results/raw-midi-audit.json', JSON.stringify(report, null, 2));
console.log(JSON.stringify({ ...report, rows: rows.filter(r => !r.passed) }, null, 2));
if (!report.passed) process.exitCode = 1;
