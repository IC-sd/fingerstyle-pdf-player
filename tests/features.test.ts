import { test } from 'node:test';
import assert from 'node:assert/strict';
import { recordRevision, restoreRevision, undoTarget, redoTarget } from '../src/history.ts';
import { parseVoices, formatBeats } from '../src/notation.ts';
import { buildScore, measurePlayable, playbackTimeline } from '../src/music.ts';
import { playbackOrder } from '../src/sequence.ts';
import { gestureRange } from '../src/selection.ts';
import type { Measure, ScoreDocument } from '../src/types.ts';

function document(): ScoreDocument {
  const measures: Measure[] = Array.from({ length: 6 }, (_, i) => ({id:`m${i}`,index:i,number:i+1,page:Math.floor(i/2),staff:0,bbox:[10+i%2*110,10,100+i%2*110,100],meter:[4,4],beats:[],status:'review',confirmed:true,issues:[]}));
  return {version:1,recognizer:'test',id:'a'.repeat(64),name:'test',fileName:'test.pdf',bpm:100,capo:0,tuning:[64,59,55,50,45,40],settingsIssues:[],settingsConfirmed:true,navigationNotice:false,pages:[],measures};
}
test('persistent revisions restore branches, notes, deleted bars and settings after serialization', () => {
  const original=document(); const edit=structuredClone(original); edit.bpm=80; edit.measures[0].segno=true;
  const first=recordRevision(original,edit,'settings');
  const next=structuredClone(first); next.measures.splice(1,1); next.jumps=[{id:'jump',fromId:'m0',toId:'m5',times:1}];
  const second=recordRevision(first,next,'layout');
  const undo=restoreRevision(JSON.parse(JSON.stringify(second)),undoTarget(second)!);
  assert.equal(undo.measures.length,6); assert.equal(undo.bpm,80); assert.equal(undo.jumps,undefined);
  assert.deepEqual(restoreRevision(undo,redoTarget(undo)!).measures,second.measures);
  const branchEdit=structuredClone(undo); branchEdit.capo=3;
  const branch=recordRevision(undo,branchEdit,'capo');
  assert.equal(branch.history!.entries.length,3);
  assert.equal(restoreRevision(branch,second.history!.head).capo,0);
  const baseline=restoreRevision(branch,null); assert.deepEqual(baseline.measures,original.measures); assert.equal(baseline.bpm,100);
  assert.equal(recordRevision(branch,branch,'no change').history!.entries.length,3);
});
test('independent melody and sustained bass produce parallel MIDI timing and survive editor roundtrip', () => {
  const doc=document(), bar=doc.measures[0];
  const text='[声部 1]\n4 1:0\n4 1:2\n4 1:3\n4 1:2\n\n[声部 2]\n1 6:3';
  [bar.beats,...bar.voices]=parseVoices(text,bar);
  assert.equal(formatBeats(bar),text); assert.equal(measurePlayable(bar),true);
  const score=buildScore(doc,[bar]); const voices=score.tracks[0].staves[0].bars[0].voices;
  assert.equal(voices.length,2); assert.equal(voices[1].beats[0].playbackDuration,3840);
  assert.equal(voices[1].beats[0].absolutePlaybackStart,voices[0].beats[0].absolutePlaybackStart);
  assert.equal(playbackTimeline(score,doc,[bar]).filter(p=>p.start<=960&&p.end>960).length,2);
  const plain=doc.measures[1]; plain.beats=parseVoices('1 4:0',plain)[0];
  assert.doesNotThrow(()=>buildScore(doc,[bar,plain,bar]));
  bar.voices![0][0].notes[0].string=1; assert.equal(measurePlayable(bar),false);
  assert.throws(()=>parseVoices('[声部 2]\n1 6:0',bar),/连续编号/);
});
test('cross-page gestures include intervening pages and work in both directions', () => {
  const doc=document();
  const a={page:0,x:150,y:50}, b={page:2,x:50,y:50};
  assert.deepEqual(gestureRange(doc,a,b),[1,4]); assert.deepEqual(gestureRange(doc,b,a),[1,4]);
  assert.deepEqual(gestureRange(doc,{page:1,x:0,y:0},{page:1,x:230,y:110}),[2,3]);
});
test('D.S. al Coda returns once, ignores repeats after return and enters the explicit Coda', () => {
  const doc=document(), bars=doc.measures;
  bars[1].segno=true; bars[2].toCoda=true; bars[3].navigation={kind:'ds',ending:'coda'}; bars[4].coda=true;
  bars[1].repeatStart=true; bars[2].repeatEnd=2;
  assert.deepEqual(playbackOrder(doc,bars,true).map(b=>b.number),[1,2,3,2,3,4,2,3,5,6]);
  assert.throws(()=>playbackOrder(doc,bars.slice(2),true),/起点/);
  delete bars[4].coda; assert.throws(()=>playbackOrder(doc,bars,true),/Coda 终点/);
});
test('D.C. al Fine stops only on the returned pass; disabled navigation is linear', () => {
  const doc=document(), bars=doc.measures;
  bars[1].fine=true; bars[3].navigation={kind:'dc',ending:'fine'};
  assert.deepEqual(playbackOrder(doc,bars,true).map(b=>b.number),[1,2,3,4,1,2]);
  assert.equal(playbackOrder(doc,bars,false).length,6);
  bars[0].repeatStart=true; bars[3].repeatEnd=2;
  assert.deepEqual(playbackOrder(doc,bars,true).map(b=>b.number),[1,2,3,4,1,2,3,4,1,2]);
});
