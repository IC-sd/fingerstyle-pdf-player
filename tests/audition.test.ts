import assert from 'node:assert/strict';
import { test } from 'node:test';
import { prepareAudition, firstAuditionRange } from '../src/audition.ts';
import { buildScore, measurePlayable, playbackTimeline } from '../src/music.ts';
import { formatBeats, parseBeats } from '../src/notation.ts';
import type { Measure, ScoreDocument } from '../src/types.ts';
import { buildGuitarMidi } from '../src/guitar-audio.ts';
import { midi } from '@coderline/alphatab';

function fixture() {
  const m: Measure = { id:'m0', index:0, number:1, page:0, staff:0, bbox:[0,0,100,100], meter:[4,4], status:'review', confirmed:false, issues:['图片草稿'], unresolved:[{raw:'候选分歧',bbox:[0,0,100,100],detail:'需核对'}],
    beats:[0,1,2].map(i=>({offset:i,duration:1,denominator:4,dotted:false,notes:[{string:3,fret:2,bbox:[10+i*20,10,20+i*20,20]}],x:20+i*20,hammerToNext:false})) };
  const d: ScoreDocument = {version:1,recognizer:'test',id:'a'.repeat(64),name:'draft',fileName:'draft.pdf',bpm:70,capo:2,tuning:[64,59,55,50,45,40],settingsConfirmed:false,settingsIssues:['需确认'],navigationNotice:false,pages:[],measures:[m]};
  return {d,m};
}

test('draft audition uses an estimated listening copy without confirming or changing the source',()=>{
  const {d,m}=fixture(), before=JSON.stringify(d);
  const a=prepareAudition(d,[m]);
  assert.ok(a.document);assert.deepEqual(a.estimated,[1]);assert.deepEqual(a.uncertain,[1]);
  assert.equal(JSON.stringify(d),before);assert.equal(measurePlayable(m),false);
  assert.equal(a.measures[0].beats.reduce((n,b)=>n+b.duration,0),4);
  const score=buildScore(a.document!,a.measures);
  assert.ok(score.tracks[0].staves[0].bars[0].voices[0].beats.some(b=>b.notes.length));
  const positions=playbackTimeline(score,d,a.measures);
  assert.ok(positions.every(p=>p.beat<3));
});

test('review explains the original voice and keeps grace rows in the editor numbering',()=>{
  const {d,m}=fixture();
  assert.equal(prepareAudition(d,[m]).reasons[1], '比拍号要求少 1 拍');
  m.beats=parseBeats('2 1:2\n2 1:0\n8 3:0',m);
  assert.equal(prepareAudition(d,[m]).reasons[1], '比拍号要求多 0.5 拍');
  m.beats=parseBeats('1 1:3',m);
  m.voices=[parseBeats('16 2:2 G\n4 2:3\n2 2:0',m)];
  m.voices[0][1].duration=0;
  assert.equal(prepareAudition(d,[m]).reasons[1], '声部 2 第 2 个拍组时值不明');
});

test('a gap uses only the remaining time and preserves dotted notes and triplet timing',()=>{
  const {d,m}=fixture();
  m.beats=parseBeats('4. 1:3\n8 2:0 T3:2\n8 2:1 T3:2\n8 2:3 T3:2\n8 3:0\n4 4:0',m);
  m.beats[4].duration=0; m.beats[4].denominator=0;
  const before=JSON.stringify(d);
  const result=prepareAudition(d,[m]);
  assert.ok(result.document,result.error);
  const beats=result.measures[0].beats;
  assert.deepEqual(beats.map(b=>b.duration),[1.5,1/3,1/3,1/3,.5,1]);
  assert.deepEqual(beats[2].tuplet,[3,2]);
  assert.ok(Math.abs(beats[5].offset-3)<1e-6);
  assert.equal(JSON.stringify(d),before);
});

test('estimated sustain splits do not repeat a stroke or body tap',()=>{
  const {d,m}=fixture();
  m.beats[0].percussion='tap';m.beats[0].stroke='down';m.beats[0].hammerToNext=true;
  const a=prepareAudition(d,[m]);
  assert.ok(a.document);
  const parts=a.measures[0].beats.filter(b=>b.sourceBeat===0);
  assert.ok(parts.length>1);
  assert.equal(parts.filter(b=>b.percussion).length,1);
  assert.equal(parts.filter(b=>b.stroke).length,1);
  assert.deepEqual(parts.map(b=>b.hammerToNext),parts.map((_,i)=>i===parts.length-1));
});

test('an estimated tie has one slide entry and one exit without a repeated bend',()=>{
  for (const exit of ['slide', 'slideDown'] as const) {
    const {d,m}=fixture();
    Object.assign(m.beats[0].notes[0],{slideIn:true, [exit]:true});
    m.beats[1].notes[0].fret=6;
    const a=prepareAudition(d,[m]);
    assert.ok(a.document);
    const parts=a.measures[0].beats.filter(b=>b.sourceBeat===0);
    assert.ok(parts.length>1);
    assert.deepEqual(parts.map(b=>!!b.notes[0].slideIn),parts.map((_,i)=>i===0));
    assert.deepEqual(parts.map(b=>!!b.notes[0][exit]),parts.map((_,i)=>i===parts.length-1));
    const file=buildGuitarMidi(buildScore(a.document,a.measures));
    const bends=file.events.filter((e):e is midi.NoteBendEvent=>e instanceof midi.NoteBendEvent);
    assert.ok(bends.some(e=>e.tick<240 && e.value<0x80000000));
    assert.ok(bends.some(e=>e.tick>960 && (exit==='slide' ? e.value>0x80000000 : e.value<0x80000000)));
    assert.deepEqual(file.events.filter(e=>e instanceof midi.NoteOnEvent).map(e=>e.tick),[0,1440,2880]);
  }
});

test('complete inferred timing is retained and does not get labeled as estimated',()=>{
  const {d,m}=fixture();m.beats.push({...m.beats[2],offset:3});
  const a=prepareAudition(d,[m]);
  assert.ok(a.document);assert.deepEqual(a.estimated,[]);
  assert.deepEqual(a.measures[0].beats.map(b=>b.duration),[1,1,1,1]);
  assert.deepEqual(firstAuditionRange(d),[0,0]);
});

test('audition never drops a conflicting fret or an empty unrecognized bar',()=>{
  const {d,m}=fixture();m.beats[0].notes.push({...m.beats[0].notes[0],fret:9});
  assert.equal(prepareAudition(d,[m]).document,undefined);
  m.beats=[];assert.equal(prepareAudition(d,[m]).document,undefined);
  assert.equal(firstAuditionRange(d),null);
});

test('two grace notes before one attack play in order and leave the main beat in place',()=>{
  const {d,m}=fixture();
  m.beats=parseBeats('4 1:1\n16 1:0 G\n16 1:1 G\n4 1:0\n2 2:3',m);
  const a=prepareAudition(d,[m]);
  assert.ok(a.document,a.error);
  assert.deepEqual(a.estimated,[]);
  const score=buildScore(a.document,a.measures);
  const on=buildGuitarMidi(score).events.filter((e): e is midi.NoteOnEvent=>e instanceof midi.NoteOnEvent);
  assert.deepEqual(on.map(e=>e.noteKey),[67,66,67,66,64]);
  assert.ok(on[1].tick>0 && on[1].tick<on[2].tick && on[2].tick<960);
  assert.equal(on[3].tick,960);
  assert.equal(on[4].tick,1920);
  m.beats.push({...m.beats[1],offset:4});
  assert.equal(prepareAudition(d,[m]).document,undefined);
});

test('before-beat grace notes roundtrip, keep the four-beat bar and reach alphaTab',()=>{
  const {d,m}=fixture();m.unresolved=[];m.confirmed=true;d.settingsConfirmed=true;
  m.beats=parseBeats('16 1:7 G\n4 1:8\n4 1:7\n4 1:5\n4 1:3',m);
  assert.equal(m.beats[0].duration,0);assert.equal(m.beats[1].offset,0);
  assert.equal(measurePlayable(m),true);
  assert.equal(parseBeats(formatBeats(m),m)[0].grace,true);
  const score=buildScore(d,[m]), voice=score.tracks[0].staves[0].bars[0].voices[0];
  assert.equal(voice.beats[0].graceType,2);
  assert.ok(voice.beats[0].playbackDuration>0);
  assert.equal(voice.beats[0].notes[0].realValue,73);
});
