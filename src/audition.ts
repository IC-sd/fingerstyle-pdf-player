import type { Beat, Measure, ScoreDocument } from './types';
import { measurePlayable, measureVoices } from './music';
import { beatDuration } from './notation';

export interface Audition {
  document?: ScoreDocument;
  measures: Measure[];
  estimated: number[];
  reasons: Record<number, string>;
  uncertain: number[];
  error: string;
}

// Describe the printed draft, never the re-timed audition copy. Group
// numbers include graces so they line up with the editable voice.
function timingReason(measure: Measure): string {
  const voices = measureVoices(measure);
  const expected = measure.meter[0] * 4 / measure.meter[1];
  const details = voices.flatMap((voice, i) => {
    const prefix = voices.length > 1 ? `声部 ${i + 1} ` : '';
    const unknown = voice.flatMap((b, index) => !b.grace &&
      (!b.duration || Math.abs(b.duration - beatDuration(b)) >= 1e-6) ? [index + 1] : []);
    if (unknown.length) return [prefix + `第 ${unknown.join('、')} 个拍组时值不明`];
    const delta = voice.reduce((sum, b) => sum + b.duration, 0) - expected;
    if (Math.abs(delta) < .001 || ((measure.pickup || measure.shortEnding) && delta < 0)) return [];
    const amount = Math.round(Math.abs(delta) * 1000) / 1000;
    return [prefix + `比拍号要求${delta < 0 ? '少' : '多'} ${amount} 拍`];
  });
  return details.join('，') || '请核对拍组位置和装饰音';
}

/** Allocate only the missing notes when possible. Keep the written dots
 * and tuplets intact, including groups not divisible into 64th notes. */
function listeningDurations(regular: Beat[], ticks: number): number[] {
  const known = regular.map(b => b.duration > 0 && Math.abs(b.duration - beatDuration(b)) < 1e-6 ? b.duration : 0);
  const missing = known.filter(d => !d).length;
  const spare = ticks - known.reduce((sum, d) => sum + d * 16, 0);
  const preserve = spare >= missing - 1e-6 && Math.abs(spare - Math.round(spare)) < 1e-6
    && (missing > 0 || Math.abs(spare) < 1e-6);
  const distances = regular.slice(1).map((b, i) => b.x - regular[i].x).filter(x => x > 0).sort((a, b) => a - b);
  const median = distances[Math.floor(distances.length / 2)] || 1;
  const weights = regular.flatMap((beat, i) => {
    if (preserve && known[i]) return [];
    if (known[i]) return [known[i]];
    const next = regular[i + 1];
    return [Math.max(.125, Math.min(2, (next ? next.x - beat.x : median) / median * .5))];
  });
  if (!weights.length) return known;
  const budget = preserve ? Math.round(spare) : ticks;
  const sum = weights.reduce((a, b) => a + b, 0);
  // Prefer a musical grid over 1/64-note drift on every attack. Use the
  // finest written subdivision as a bound and refine for a dense passage.
  const shortest = Math.min(8, ...known.filter(Boolean).map(d => d * 16));
  const step = [8, 4, 2, 1].find(s => s <= shortest && budget % s === 0 && budget >= s * weights.length) ?? 1;
  const units = budget / step;
  const exact = weights.map(w => units * w / sum);
  const allocated = exact.map(x => Math.max(1, Math.floor(x)));
  let delta = units - allocated.reduce((a, b) => a + b, 0);
  while (delta !== 0) {
    const direction = Math.sign(delta);
    let best = -1, score = -Infinity;
    allocated.forEach((value, i) => {
      if (value + direction < 1) return;
      const deficit = direction * (exact[i] - value);
      if (deficit > score) { best = i; score = deficit; }
    });
    if (best < 0) throw new Error('时值过于密集，无法生成试听');
    allocated[best] += direction;
    delta -= direction;
  }
  let index = 0;
  return known.map(duration => preserve && duration ? duration : allocated[index++] * step / 16);
}

function estimateVoice(voice: Beat[], measure: Measure): Beat[] {
  const ticks = Math.round(measure.meter[0] * 4 / measure.meter[1] * 16);
  const regular = voice.filter(b => !b.grace);
  if (!Number.isSafeInteger(ticks) || ticks > 768 || !regular.length || regular.length > ticks)
    throw new Error(`第 ${measure.number} 小节时值信息不足，无法生成试听`);
  const allocated = listeningDurations(regular, ticks);
  let offset = 0, regularIndex = 0;
  return voice.flatMap((beat, sourceBeat) => {
    if (beat.grace) return [{ ...beat, offset, sourceBeat }];
    const duration = allocated[regularIndex++];
    if (Math.abs(duration - beat.duration) < 1e-6 && Math.abs(duration - beatDuration(beat)) < 1e-6) {
      const kept = { ...beat, sourceBeat, offset };
      offset += duration;
      return [kept];
    }
    let remaining = Math.round(duration * 16);
    const output: Beat[] = [];
    for (const size of [64, 32, 16, 8, 4, 2, 1]) {
      while (remaining >= size) {
        output.push({ ...beat, sourceBeat, offset, denominator: 64 / size, duration: size / 16,
          dots: 0, dotted: false, tuplet: undefined,
          notes: beat.notes.map(note => ({ ...note, tie: Boolean(note.tie || output.length),
            // Only the attack slides in. A shift or fall leaves the final tied piece.
            slideIn: output.length ? undefined : note.slideIn,
            slide: remaining === size ? note.slide : undefined,
            slideDown: remaining === size ? note.slideDown : undefined })) });
        remaining -= size; offset += size / 16;
      }
    }
    output.forEach((part, index) => {
      if (index > 0) { part.stroke = undefined; part.arpeggio = undefined; part.tapping = undefined; part.percussion = undefined; }
      part.hammerToNext = Boolean(beat.hammerToNext && index === output.length - 1);
    });
    return output;
  });
}

/** An ephemeral listening copy. It never confirms or edits the stored score. */
export function prepareAudition(document: ScoreDocument, selected: Measure[]): Audition {
  const result: Audition = { measures: [], estimated: [], reasons: {}, uncertain: [], error: '' };
  try {
    if (!selected.length) throw new Error('先选择需要试听的段落');
    if (!Number.isFinite(document.bpm) || document.bpm < 20 || document.bpm > 300
      || document.tuning.length !== 6 || document.tuning.some(n => !Number.isInteger(n) || n < 28 || n > 88)) throw new Error('请先核对速度和六根弦的调弦设置');
    for (const original of selected) {
      const measure: Measure = JSON.parse(JSON.stringify(original));
      const voices = measureVoices(measure);
      if (voices.length > 4 || voices.some(v => !v.length)) throw new Error(`第 ${measure.number} 小节没有可读音符或休止，请先校正`);
      if (!voices.flat().some(b => b.notes.length) && !voices.flat().every(b => b.duration > 0)) throw new Error(`第 ${measure.number} 小节未识别到可试听内容`);
      if (voices.flat().some(b => new Set(b.notes.map(n => n.string)).size !== b.notes.length
        || b.notes.some(n => !Number.isInteger(n.string) || n.string < 1 || n.string > 6 || !Number.isInteger(n.fret) || n.fret < 0 || n.fret > 24))) throw new Error(`第 ${measure.number} 小节弦位或品位冲突，请先校正`);
      if (!measurePlayable(original)) result.uncertain.push(measure.number);
      measure.confirmed = true; measure.status = 'ready'; measure.unresolved = [];
      if (!measurePlayable(measure)) {
        const estimated = voices.map(v => estimateVoice(v, measure));
        measure.beats = estimated[0]; measure.voices = estimated.slice(1);
        result.estimated.push(measure.number);
        result.reasons[measure.number] = timingReason(original);
      } else {
        for (const voice of voices) voice.forEach((beat, i) => { beat.sourceBeat = i; });
      }
      if (!measurePlayable(measure)) throw new Error(`第 ${measure.number} 小节无法形成完整试听，请先校正`);
      result.measures.push(measure);
    }
    const replacements = new Map(result.measures.map(m => [m.id, m]));
    result.document = { ...document, settingsConfirmed: true, measures: document.measures.map(m => replacements.get(m.id) || m) };
  } catch (error) {
    result.error = (error as Error).message; result.measures = []; result.document = undefined;
  }
  return result;
}

export function firstAuditionRange(document: ScoreDocument): [number, number] | null {
  // Prefer the beginning of the piece; do not jump to a distant verified bar.
  for (let start = 0; start < document.measures.length; start++) {
    const first = prepareAudition(document, [document.measures[start]]);
    if (!first.document) continue;
    let end = start;
    while (end + 1 < Math.min(document.measures.length, start + 8)
      && prepareAudition(document, document.measures.slice(start, end + 2)).document) end++;
    return [start, end];
  }
  return null;
}
