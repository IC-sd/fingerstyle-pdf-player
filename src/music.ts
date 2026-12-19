import { model, Settings } from '@coderline/alphatab';
import type { Beat, Measure, ScoreDocument } from './types';
import { beatDuration } from './notation';

export function measureVoices(measure: Measure): Beat[][] { return [measure.beats, ...(measure.voices || [])]; }

export function measurePlayable(measure: Measure): boolean {
  if (measure.unresolved?.length) return false;
  if ((measure.voices?.length || 0) > 3) return false;
  return (measure.status === 'ready' || measure.confirmed) && measureVoices(measure).every(beats => voicePlayable(measure, beats))
    && !measureVoices(measure).flatMap((voice, index) => voice.flatMap(b => b.notes.map(n => ({ voice: index, offset: b.offset, string: n.string })))).some((n, index, notes) => notes.slice(index + 1).some(other => n.voice !== other.voice && n.offset === other.offset && n.string === other.string));
}
function voicePlayable(measure: Measure, beats: Beat[]): boolean {
  const expected = measure.meter[0] * 4 / measure.meter[1];
  const total = beats.reduce((sum, b) => sum + b.duration, 0);
  // alphaTab groups consecutive graces before a single main attack. They
  // share the written offset and borrow playback time as a group.
  let graces = 0;
  for (const beat of beats) {
    if (beat.grace) {
      if (!beat.notes.length || ++graces > 3) return false;
    } else {
      if (graces && !beat.notes.length) return false;
      graces = 0;
    }
  }
  if (graces) return false;
  return beats.length > 0
    && (measure.pickup || measure.shortEnding ? total > 0 && total <= expected : Math.abs(total - expected) < 0.001)
    && Number.isInteger(measure.meter[0]) && measure.meter[0] > 0 && [1, 2, 4, 8, 16, 32, 64].includes(measure.meter[1])
    && beats.every((b, index) => Math.abs(b.offset - beats.slice(0, index).reduce((sum, beat) => sum + beat.duration, 0)) < .000001
      && [1, 2, 4, 8, 16, 32, 64].includes(b.denominator)
      && Number.isInteger(b.dots ?? (b.dotted ? 1 : 0)) && (b.dots ?? 0) >= 0 && (b.dots ?? 0) <= 3
      && (!b.tuplet || b.tuplet.every(v => Number.isInteger(v) && v >= 1 && v <= 32))
      && Math.abs(b.duration - beatDuration(b)) < 0.000001
      && new Set(b.notes.map(n => n.string)).size === b.notes.length
      && b.notes.every(n => Number.isInteger(n.string) && n.string >= 1 && n.string <= 6 && Number.isInteger(n.fret) && n.fret >= 0 && n.fret <= 24
        && (!n.harmonic || n.harmonic.touch >= 2.4 && n.harmonic.touch <= 24)));
}

export function firstPlayableRange(document: ScoreDocument): [number, number] | null {
  const start = document.measures.findIndex(measurePlayable);
  if (start < 0) return null;
  let end = start;
  while (end + 1 < document.measures.length && measurePlayable(document.measures[end + 1])) end++;
  return [start, end];
}

export function normalizeRange(a: number, b: number): [number, number] {
  return [Math.min(a, b), Math.max(a, b)];
}

export function effectiveCapo(document: ScoreDocument, measure: Measure): number {
  const index = document.measures[measure.index]?.id === measure.id ? measure.index : document.measures.findIndex(m => m.id === measure.id);
  for (let i = index; i >= 0; i--) {
    const capo = document.measures[i].capo;
    if (capo !== undefined) return capo;
  }
  return document.capo;
}

/** alphaTab models capo on a staff. Give each section its capo while
 * sharing the staff's tuning, track, bar list and notation fret numbers. */
export function applySectionCapos(staff: model.Staff, capos: number[]) {
  const sections = new Map<number, model.Staff>([[staff.capo, staff]]);
  staff.bars.forEach((bar, index) => {
    const capo = capos[index];
    if (!sections.has(capo)) sections.set(capo, Object.assign(Object.create(staff), { capo }));
    bar.staff = sections.get(capo)!;
  });
}

export function playbackTimeline(score: model.Score, document: ScoreDocument, measures: Measure[]) {
  const indices = new Map(document.measures.map((bar, index) => [bar.id, index]));
  return score.tracks[0].staves[0].bars.flatMap((bar, index) => bar.voices.flatMap(voice => voice.beats.map(beat => ({
    start: beat.absolutePlaybackStart,
    end: beat.absolutePlaybackStart + beat.playbackDuration,
    measure: indices.get(measures[index].id) ?? -1,
    beat: measureVoices(measures[index])[voice.index]?.[beat.index]?.sourceBeat ?? beat.index,
    renderedBeat: beat.index,
    voice: voice.index,
    hasNotes: beat.notes.length > 0,
  }))));
}

export function buildScore(document: ScoreDocument, measures: Measure[], options: { fixedBpm?: number } = {}): model.Score {
  if (!document.settingsConfirmed) throw new Error('请先确认调弦与拍号');
  if (!measures.length || !measures.every(measurePlayable)) throw new Error('选区包含待校正的小节');
  const capos = measures.map(m => effectiveCapo(document, m));
  if (capos.some(c => !Number.isInteger(c) || c < 0 || c > 12)) throw new Error('变调夹品位应为 0–12');
  const score = new model.Score();
  score.title = document.name;
  score.subTitle = `第 ${measures[0].number}–${measures.at(-1)!.number} 小节`;
  const track = new model.Track();
  track.name = '民谣吉他';
  track.shortName = 'Gt.';
  track.playbackInfo.program = 25; // General MIDI acoustic steel-string guitar, zero-based.
  track.playbackInfo.primaryChannel = 0;
  track.playbackInfo.secondaryChannel = 1;
  score.addTrack(track);
  const staff = new model.Staff();
  staff.stringTuning = new model.Tuning('自定义调弦', [...document.tuning], false);
  staff.capo = capos[0];
  staff.showStandardNotation = false;
  staff.showTablature = true;
  track.addStaff(staff);
  let percussion: model.Staff | undefined;
  if (measures.some(m => measureVoices(m).some(v => v.some(b => b.percussion)))) {
    const percussionTrack = new model.Track();
    percussionTrack.name = '琴体节奏';
    percussionTrack.playbackInfo.primaryChannel = 9;
    percussionTrack.playbackInfo.secondaryChannel = 9;
    score.addTrack(percussionTrack);
    percussion = new model.Staff();
    percussion.isPercussion = true;
    percussionTrack.addStaff(percussion);
  }
  let lastTempo = 0;
  // alphaTab chains a voice to the same index in the following bar. Keep
  // absent voices as silent beats so mixed single/multiple-voice bars work.
  const voiceCount = Math.max(...measures.map(m => measureVoices(m).length));
  measures.forEach((measure, index) => {
    const master = new model.MasterBar();
    master.timeSignatureNumerator = measure.meter[0];
    master.timeSignatureDenominator = measure.meter[1];
    master.isAnacrusis = Boolean(measure.pickup || measure.shortEnding);
    const originalIndex = document.measures.findIndex(m => m.id === measure.id);
    const tempo = options.fixedBpm ?? (document.measures.slice(0, originalIndex + 1).filter(m => m.tempo).at(-1)?.tempo || measure.tempo || document.bpm);
    if (tempo !== lastTempo) master.tempoAutomations.push(model.Automation.buildTempoAutomation(false, 0, tempo, 2));
    lastTempo = tempo;
    score.addMasterBar(master);
    const bar = new model.Bar();
    staff.addBar(bar);
    const sourceVoices = measureVoices(measure);
    Array.from({ length: voiceCount }, (_, voiceIndex) => {
    const padded = voiceIndex >= sourceVoices.length;
    const sources = sourceVoices[voiceIndex] || measure.beats.map(b => ({ ...b, notes: [], stroke: undefined, percussion: undefined, hammerToNext: false }));
    const voice = new model.Voice(); bar.addVoice(voice);
    let percussionVoice: model.Voice | undefined;
    if (percussion) {
      let percussionBar = percussion.bars[index];
      if (!percussionBar) { percussionBar = new model.Bar(); percussion.addBar(percussionBar); }
      percussionVoice = new model.Voice();
      percussionBar.addVoice(percussionVoice);
    }
    sources.forEach((source, beatIndex) => {
      const beat = new model.Beat();
      beat.duration = source.denominator as model.Duration;
      if (source.grace) beat.graceType = model.GraceType.BeforeBeat;
      beat.dots = source.dots ?? (source.dotted ? 1 : 0);
      if (source.tuplet) { beat.tupletNumerator = source.tuplet[0]; beat.tupletDenominator = source.tuplet[1]; }
      if (source.stroke) {
        const down = source.stroke === 'down';
        beat.brushType = source.arpeggio
          ? (down ? model.BrushType.ArpeggioDown : model.BrushType.ArpeggioUp)
          : (down ? model.BrushType.BrushDown : model.BrushType.BrushUp);
        beat.brushDuration = Math.min(source.arpeggio ? 120 : 40, Math.max(1, Math.floor(source.duration * 480)));
      }
      if (source.tapping) {
        beat.tap = true;
        beat.dynamics = model.DynamicValue.MP;
      }
      beat.isEmpty = padded;
      voice.addBeat(beat);
      source.notes.forEach(n => {
        const note = new model.Note();
        note.string = 7 - n.string; // alphaTab numbers strings from the bottom line.
        note.fret = n.fret;
        // A chord can contain a bass pluck underneath a single H/P pair.
        // Don't let a search along the bass string latch onto a later beat.
        const next = sources[beatIndex + 1] ?? (measures[index + 1]?.index === measure.index + 1
          && capos[index + 1] === capos[index] ? measureVoices(measures[index + 1])[voiceIndex]?.[0] : undefined);
        note.isHammerPullOrigin = Boolean(source.hammerToNext && !n.dead && !n.slide &&
          next?.notes.some(d => d.string === n.string && d.fret !== n.fret && !d.dead && !d.tie));
        note.isLetRing = Boolean(source.letRing || document.letRing);
        note.isDead = Boolean(n.dead);
        note.isPalmMute = Boolean(source.palmMute || n.palmMute);
        // A selected passage, repeat jump or new capo cannot sustain the
        // unplayed previous bar. Re-attack the written note at that boundary.
        if (n.tie && !n.dead) {
          const connected = index > 0 && measures[index - 1].index + 1 === measure.index && capos[index - 1] === capos[index];
          const previous = beatIndex > 0 ? sources[beatIndex - 1]
            : connected ? measureVoices(measures[index - 1])[voiceIndex]?.at(-1) : undefined;
          // A stale link after OCR or a fret edit must not let alphaTab
          // replace the written pitch with the last note on this string.
          note.isTieDestination = Boolean(previous?.notes.some(p => !p.dead && p.string === n.string
            && p.fret === n.fret && p.harmonic?.type === n.harmonic?.type && p.harmonic?.touch === n.harmonic?.touch));
        }
        if (n.bendRelease && !n.dead && !n.tie && !n.harmonic && !n.slide && !n.slideDown && n.fret > 0) {
          // alphaTab offsets span 0..60 and bend amounts use quarter tones.
          note.addBendPoint(new model.BendPoint(0, 0));
          note.addBendPoint(new model.BendPoint(27, 2));
          note.addBendPoint(new model.BendPoint(33, 2));
          note.addBendPoint(new model.BendPoint(60, 0));
        }
        if (n.slideIn) note.slideInType = model.SlideInType.IntoFromBelow;
        if (n.slide) note.slideOutType = model.SlideOutType.Shift;
        else if (n.slideDown) note.slideOutType = model.SlideOutType.OutDown;
        if (n.harmonic) {
          note.harmonicType = { natural: model.HarmonicType.Natural, artificial: model.HarmonicType.Artificial, tap: model.HarmonicType.Tap }[n.harmonic.type];
          note.harmonicValue = n.harmonic.touch;
        }
        beat.addNote(note);
      });
      if (percussionVoice) {
        const tap = new model.Beat();
        tap.duration = beat.duration;
        tap.graceType = beat.graceType;
        tap.dots = beat.dots;
        tap.tupletNumerator = beat.tupletNumerator;
        tap.tupletDenominator = beat.tupletDenominator;
        tap.isEmpty = false;
        percussionVoice.addBeat(tap);
        if (source.percussion) {
          const note = new model.Note();
          tap.dynamics = model.DynamicValue.MP;
          note.percussionArticulation = source.percussion === 'tap' ? 43 : 38;
          tap.addNote(note);
        }
      }
    });
    });
  });
  score.finish(new Settings());
  if (capos.some(c => c !== staff.capo)) applySectionCapos(staff, capos);
  return score;
}

export function formatTime(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(total / 60).toString().padStart(2, '0')}:${(total % 60).toString().padStart(2, '0')}`;
}

export function noteName(midi: number): string {
  return ['C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B'][midi % 12] + (Math.floor(midi / 12) - 1);
}
