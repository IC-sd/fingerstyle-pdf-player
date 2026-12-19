// Read-only checks against the source corpus. No recognition result is accepted as a label.
import { createHash } from 'node:crypto';
import { readFile, writeFile, readdir, mkdir } from 'node:fs/promises';
import path from 'node:path';
import assert from 'node:assert/strict';
import { midi, model } from '@coderline/alphatab';
import { prepareAudition } from '../src/audition.ts';
import { buildScore, measureVoices, playbackTimeline } from '../src/music.ts';
import { buildGuitarMidi } from '../src/guitar-audio.ts';

const option = (key, fallback) => process.argv.includes(key) ? process.argv[process.argv.indexOf(key) + 1] : fallback;
const source = option('--source', 'D:/yingyong/吉他');
const scores = option('--scores', 'test-results/playback-corpus/scores');
const baseline = option('--baseline');
const read = async file => JSON.parse(await readFile(file, 'utf8'));
const headers = await read('tests/fixtures/score-headers.json');
const performanceChecks = await read('tests/fixtures/performance-checks.json');
const version = (await read('package.json')).version;
const lookup = async folder => {
  const docs = new Map();
  for (const filename of await readdir(folder)) {
    if (!/^(?:score-\d+|[a-f0-9]{64})\.json$/.test(filename)) continue;
    const raw = await readFile(path.join(folder,filename));
    const doc = JSON.parse(raw.toString('utf8'));
    assert.ok(!docs.has(doc.id), 'More than one recognition for ' + doc.fileName);
    docs.set(doc.id, {doc, sha256:createHash('sha256').update(raw).digest('hex')});
  }
  return docs;
};
const current = await lookup(scores);
const previous = baseline && await lookup(baseline);
function inspect(doc, expected) {
  assert.ok(doc, 'Missing recognition for ' + (expected?.fileName ?? 'additional score'));
  const audition = prepareAudition(doc, doc.measures);
  const bars = audition.document ? [] : doc.measures.map(m => prepareAudition(doc,[m]));
  const missing = bars.flatMap((a,i) => a.document ? [] : [i+1]);
  const estimated = audition.document ? audition.estimated : bars.flatMap(a => a.estimated);
  const reasons = audition.document ? audition.reasons : Object.assign({}, ...bars.map(a => a.reasons));
  const fields = expected ? ['bpm','capo','tuning'].filter(k => JSON.stringify(doc[k]) !== JSON.stringify(expected[k])) : null;
  return { measures:doc.measures.length, headerDifferences:fields, missing, estimated, reasons, error:audition.error, audition };
}
function count(items) {
  const sum = fn => items.reduce((n, r) => n+fn(r), 0);
  return { scores:items.length, measures:sum(r => r.measures), bpmMatches:sum(r => +!r.headerDifferences.includes('bpm')),
    capoMatches:sum(r => +!r.headerDifferences.includes('capo')), tuningMatches:sum(r => +!r.headerDifferences.includes('tuning')),
    estimated:sum(r => r.estimated.length), unavailable:sum(r => r.missing.length),
    completeTiming:sum(r => r.measures-r.estimated.length-r.missing.length) };
}
// Hand-read anchor groups use quarter-note offsets, including ties but
// excluding grace notes at the same offset. Require the complete chord.
function checkPrintedGroups(doc) {
  const checks = performanceChecks.filter(([title]) => doc.fileName.includes(title));
  for (const [title, number, offset, chord, marks] of checks) {
    const label = [title, number, offset].join(' / ');
    const beats = doc.measures[number-1].beats.filter(b => !b.grace && b.offset === offset);
    assert.equal(beats.length, 1, label);
    const [beat] = beats;
    const actual = beat.notes.map(n => n.string + ':' + (n.dead ? 'x' : n.fret)).sort();
    assert.deepEqual(actual, chord.split(' '), label);
    const found = new Set([beat.percussion, beat.stroke]);
    if (beat.arpeggio) found.add('arpeggio');
    if (beat.tapping) found.add('tapping');
    if (beat.notes.every(n => n.harmonic?.type === 'tap')) found.add('TH');
    for (const n of beat.notes) {
      if (n.bendRelease) found.add('bendRelease');
      if (n.slide) found.add('slide');
    }
    for (const mark of marks.split(' ').filter(Boolean)) assert.ok(found.has(mark), label+' '+mark);
  }
  return checks.length;
}

// Check each physical string independently. A tie sustains the previous
// pluck, and a brush staggers strings without changing their note order.
function verifyGuitar(score, doc, file) {
  const expected = Array.from({length:6}, () => []);
  for (const bar of score.tracks[0].staves[0].bars) {
    for (const voice of bar.voices) for (const beat of voice.beats) for (const note of beat.notes) {
      if (note.isTieDestination) continue;
      const track = 6 - note.string;
      const fret = note.harmonicType === model.HarmonicType.Natural ? 0 : note.fret;
      const key = doc.tuning[track] + bar.staff.capo + fret + note.harmonicPitch;
      expected[track].push({ tick:bar.masterBar.start + beat.playbackStart, key });
    }
  }
  let verified = 0;
  for (const [track, notes] of expected.entries()) {
    const on = file.events.filter(e => e instanceof midi.NoteOnEvent && e.track === track);
    notes.sort((a,b) => a.tick-b.tick);
    assert.equal(on.length, notes.length, 'Attack count on string '+(track+1));
    for (const [i, attack] of on.entries()) {
      assert.equal(attack.noteKey, notes[i].key, 'Pitch on string '+(track+1)+' at tick '+attack.tick);
      verified++;
    }
  }
  const plain = buildGuitarMidi(score);
  const gates = f => f.events.filter(e => e instanceof midi.NoteOnEvent || e instanceof midi.NoteOffEvent)
    .map(e => [e instanceof midi.NoteOnEvent, e.tick, e.track, e.channel, e.noteKey]);
  assert.deepEqual(gates(file), gates(plain), 'Dynamics changed a note, attack or release');
  return verified;
}

const files = [], additional = [];
const labelled = new Set(headers.map(label => label.sourceSha256));
const extras = Array.from(current).filter(([sha]) => !labelled.has(sha))
  .map(([sourceSha256,{doc}]) => ({sourceSha256,fileName:doc.fileName}));
for (const label of [...headers,...extras]) {
  assert.equal(path.basename(label.fileName),label.fileName);
  const sha = createHash('sha256').update(await readFile(path.join(source,label.fileName))).digest('hex');
  assert.equal(sha,label.sourceSha256,label.fileName);
  const doc = current.get(sha)?.doc;
  const reference = labelled.has(sha);
  const {audition,...result} = inspect(doc,reference ? label : null);
  assert.equal(doc.recognizer,'tab-omr-1.21');
  if (previous && (reference || previous.has(sha))) {
    const prior = previous.get(sha)?.doc;
    const {audition:unused,...before} = inspect(prior,reference ? label : null);
    result.before=before;
    // Removing a spurious barline renumbers every later bar. Compare source
    // regions so that this cannot count as either a fix or a regression.
    const oldGaps = [...before.estimated,...before.missing].map(n => prior.measures[n-1]);
    result.newGaps = [...result.estimated,...result.missing].filter(n => {
      const m = doc.measures[n-1];
      return !oldGaps.some(p => p.page===m.page && p.staff===m.staff &&
        Math.min(p.bbox[2],m.bbox[2])-Math.max(p.bbox[0],m.bbox[0]) >
          .5*Math.min(p.bbox[2]-p.bbox[0],m.bbox[2]-m.bbox[0]));
    });
  }
  try {
    assert.ok(audition.document, audition.error);
    result.printedGroups = checkPrintedGroups(doc);
    const score = buildScore(audition.document, audition.measures);
    const positions = playbackTimeline(score,doc,audition.measures);
    assert.equal(new Set(positions.map(p => p.measure)).size, doc.measures.length);
    const file = buildGuitarMidi(score, undefined, true);
    result.verifiedGuitarAttacks = verifyGuitar(score, doc, file);
    const attacks = file.events.filter(e => e instanceof midi.NoteOnEvent);
    assert.ok(attacks.length && attacks.every(e => Number.isFinite(e.tick) && e.noteKey>=0 && e.noteKey<128 && e.noteVelocity > 0 && e.noteVelocity <= 127));
    // A drum hit cannot stand in for a missing guitar track. Compare each
    // written hit to the guitar clock, including grace time and tied beats.
    const hits = attacks.filter(e => e.channel === 9);
    assert.ok(attacks.length > hits.length, 'No guitar attacks');
    const expected = positions.flatMap(p => {
      const beat = measureVoices(audition.measures[p.measure])[p.voice]?.[p.renderedBeat];
      return beat?.percussion ? [[p.start + file.tickShift, beat.percussion === 'tap' ? 43 : 38]] : [];
    });
    const byTime = (a,b) => a[0]-b[0] || a[1]-b[1];
    assert.deepEqual(hits.map(e=>[e.tick,e.noteKey]).sort(byTime), expected.sort(byTime), label.fileName);
    result.percussionAttacks=hits.length;
    result.midiAttacks=attacks.length;
    result.lastTick=positions.at(-1).end;
  } catch (error) { result.error=error.message; }
  (reference ? files : additional).push({ name:label.fileName, sha256:sha, recognitionSha256:current.get(sha).sha256,
    bpm:doc.bpm, capo:doc.capo, tuning:doc.tuning, ...result });
  console.log(label.fileName.slice(0,22), result.estimated.length, result.midiAttacks ?? result.error, result.headerDifferences);
}
const summary={ ...count(files), wholeSongMidi:files.filter(r=>r.midiAttacks).length };
const before=previous ? count(files.map(r=>r.before)) : undefined;
const report={ version, scope:'Linear playback, visible header values, complete written timing and MIDI generation. No claim of whole-song note accuracy. Additional scores have no header reference and are excluded from the comparison.', summary, before, files, additional };
await mkdir('test-results',{recursive:true});
await writeFile('test-results/transcription.json',JSON.stringify(report,null,2));
const ranges = numbers => {
  const spans = [];
  for (const n of numbers) {
    if (spans.at(-1)?.[1] === n-1) spans.at(-1)[1]=n;
    else spans.push([n,n]);
  }
  return spans.map(([a,b])=>a===b ? String(a) : a+'–'+b).join('、') || '—';
};
function reviewDetails(file) {
  const groups = new Map();
  for (const n of file.estimated) {
    const reason = file.reasons[n];
    if (!groups.has(reason)) groups.set(reason, []);
    groups.get(reason).push(n);
  }
  return Array.from(groups, ([reason, numbers]) => ranges(numbers)+'（'+reason+'）').join('<br>') || '—';
}
const review = [
  '# 弦间 · 识谱核对清单',
  '',
  '版本 '+version+'，共 '+summary.scores+' 首、'+summary.measures+' 个小节。'+summary.wholeSongMidi+' 首已生成整首 MIDI，其中 '+summary.estimated+' 个小节使用估计节奏，'+summary.unavailable+' 个小节无法试听。',
  '',
  '按需估拍的小节数由多到少排列。编号与播放器一致，弱起小节也计入编号。打开「练习设置」，悬停查看原因，点击小节号即可定位。拍组按编辑框中对应声部的行数编号，包含装饰音。横线代表时值完整，仍需核对音高、技巧和反复记号。',
  '',
  '| 歌曲 | BPM | 起始夹位 | 总小节 | 需估拍 | 估拍小节号与原因 | 无法试听 |',
  '| --- | ---: | ---: | ---: | ---: | --- | --- |',
  ...files.slice().sort((a,b)=>b.estimated.length-a.estimated.length).map(f=>
    '| '+[path.parse(f.name).name.replaceAll('|','／'),f.bpm,f.capo,f.measures,f.estimated.length,reviewDetails(f),ranges(f.missing)].join(' | ')+' |'),
  ...(additional.length ? ['', '## 新增乐谱', '', '以下乐谱单独检查，不计入上面的前后对比。', '',
    ...additional.map(f=>'- '+path.parse(f.name).name+' 共 '+f.measures+' 小节，'+
      (f.before ? '旧版需估拍 '+f.before.estimated.length+' 小节，' : '')+'本版需估拍 '+f.estimated.length+' 小节（'+reviewDetails(f)+'），无法试听的小节为 '+ranges(f.missing)+'。')] : []),
  ''
];
await writeFile('test-results/识谱核对清单.md',review.join('\n'));
console.log(JSON.stringify({summary,before}));
assert.equal(summary.wholeSongMidi,headers.length);
assert.deepEqual(additional.filter(f=>!f.midiAttacks).map(f=>f.name),[]);
assert.deepEqual(files.filter(f=>f.headerDifferences.length).map(f=>f.name),[]);
