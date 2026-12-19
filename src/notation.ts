import type { Beat, Measure, Note } from './types';

export function beatDuration(beat: Pick<Beat, 'denominator' | 'dotted' | 'dots' | 'tuplet' | 'grace'>): number {
  if (beat.grace) return 0;
  const dots = beat.dots ?? (beat.dotted ? 1 : 0);
  const ratio = beat.tuplet ? beat.tuplet[1] / beat.tuplet[0] : 1;
  return 4 / beat.denominator * (2 - 1 / 2 ** dots) * ratio;
}

function formatVoice(measure: Measure): string {
  return measure.beats.map(b => {
    const duration = `${b.denominator}${'.'.repeat(b.dots ?? (b.dotted ? 1 : 0))}`;
    const notes = b.notes.length ? b.notes.map(n => {
      const harmonic = n.harmonic ? `@${{ natural: 'N', artificial: 'A', tap: 'T' }[n.harmonic.type]}${n.harmonic.touch}` : '';
      return `${n.string}:${n.slideIn ? '/' : ''}${n.dead ? 'x' : n.fret}${harmonic}${n.tie ? '~' : ''}${n.slide ? '/' : n.slideDown ? 'v' : ''}${n.palmMute ? 'm' : ''}${n.bendRelease ? 'b' : ''}`;
    }).join(',') : b.percussion || 'r';
    const flags = [b.hammerToNext ? 'H' : '', b.palmMute ? 'PM' : '', b.stroke === 'down' ? 'DS' : b.stroke === 'up' ? 'US' : '',
      b.arpeggio ? 'AR' : '', b.tapping ? 'TAP' : '', b.notes.length ? b.percussion : '', b.letRing ? 'LR' : '', b.tuplet ? `T${b.tuplet.join(':')}` : '', b.grace ? 'G' : ''].filter(Boolean);
    return [duration, notes, ...flags].join(' ');
  }).join('\n');
}

export function formatBeats(measure: Measure): string {
  if (!measure.voices?.length) return formatVoice(measure);
  return [measure.beats, ...measure.voices].map((beats, i) => `[声部 ${i + 1}]\n${formatVoice({ ...measure, beats })}`).join('\n\n');
}
export function parseVoices(text: string, measure: Measure): Beat[][] {
  if (!/^\s*\[声部\s+\d\]/m.test(text)) return [parseBeats(text, measure)];
  const blocks = text.trim().split(/(?=\[声部\s+\d\])/).filter(s => s.trim());
  if (blocks.length > 4) throw new Error('最多支持四个独立声部');
  return blocks.map((block, index) => {
    const match = block.match(/^\[声部\s+(\d)\]\s*\n([\s\S]+)$/);
    if (!match || Number(match[1]) !== index + 1) throw new Error('声部请按 [声部 1]、[声部 2] 连续编号');
    return parseBeats(match[2], { ...measure, beats: index ? measure.voices?.[index - 1] || [] : measure.beats });
  });
}

export function parseBeats(text: string, measure: Measure): Beat[] {
  const lines = text.trim().split('\n').filter(s => s.trim());
  if (!lines.length) throw new Error('请填写音符或休止符');
  let offset = 0;
  return lines.map((line, index) => {
    const [value, content, ...flags] = line.trim().split(/\s+/);
    const match = value.match(/^(1|2|4|8|16|32|64)(\.{0,3})$/);
    if (!match || !content) throw new Error(`第 ${index + 1} 行时值或音符格式不正确`);
    const existing = measure.beats[index];
    const notes: Note[] = ['r', 'tap', 'slap'].includes(content) ? [] : content.split(',').map(token => {
      const m = token.match(/^([1-6]):(\/)?(\d{1,2}|x)(?:@([NAT])(\d+(?:\.\d+)?))?(~)?(\/|v)?(m)?(b)?$/);
      if (!m || Number(m[3]) > 24) throw new Error(`第 ${index + 1} 行弦、品位或技巧格式不正确`);
      const [, stringText, slideIn, fret, kind, touch, tie, slide, mute, bend] = m;
      if (bend && (kind || slide || slideIn || tie || !Number(fret))) throw new Error('推弦回落需要独立的按弦音');
      if (fret === 'x' && kind) throw new Error('制音与泛音不能同时设置');
      if (slideIn && (fret === 'x' || tie)) throw new Error('死音或延音不能同时设置滑入');
      const string = Number(stringText);
      const harmonic = kind ? { type: ({ N: 'natural', A: 'artificial', T: 'tap' } as const)[kind as 'N' | 'A' | 'T'], touch: Number(touch) } : undefined;
      if (harmonic && (harmonic.touch < 2.4 || harmonic.touch > 24)) throw new Error('泛音触点应在 2.4–24 品之间');
      return { string, fret: fret === 'x' ? 0 : Number(fret), dead: fret === 'x', harmonic, tie: Boolean(tie), slide: slide === '/',
        ...(bend ? { bendRelease:true } : {}), ...(slideIn ? { slideIn:true } : {}), ...(slide === 'v' ? { slideDown:true } : {}), ...(mute ? { palmMute:true } : {}),
        bbox: existing?.notes.find(n => n.string === string)?.bbox || existing?.notes[0]?.bbox || measure.bbox };
    });
    const hits = flags.filter(flag => flag === 'tap' || flag === 'slap');
    if (hits.length > 1 || (hits.length && !notes.length)) throw new Error('打板标记只能附加在音符后，每拍最多一次');
    let tuplet: [number, number] | undefined;
    for (const flag of flags) {
      const m = flag.match(/^T(\d{1,2}):(\d{1,2})$/);
      if (m) {
        tuplet = [Number(m[1]), Number(m[2])];
        if (tuplet[0] < 2 || tuplet[0] > 32 || tuplet[1] < 1 || tuplet[1] > 32) throw new Error('连音比例应在 2–32 : 1–32 之间');
      }
      else if (!['H', 'PM', 'DS', 'US', 'LR', 'G', 'AR', 'TAP', 'tap', 'slap'].includes(flag)) throw new Error(`第 ${index + 1} 行未知技巧：${flag}`);
    }
    if (flags.includes('DS') && flags.includes('US')) throw new Error('同一拍不能同时向上和向下扫弦');
    const dots = match[2].length;
    const beat: Beat = { offset, denominator: Number(match[1]), dotted: dots > 0, dots, tuplet, duration: 0, notes,
      x: existing?.x || measure.bbox[0] + (index + 1) * (measure.bbox[2] - measure.bbox[0]) / (lines.length + 1),
      hammerToNext: flags.includes('H'), palmMute: flags.includes('PM'), stroke: flags.includes('US') ? 'up' : flags.includes('DS') || flags.includes('AR') ? 'down' : undefined,
      arpeggio: flags.includes('AR'), tapping: flags.includes('TAP'), percussion: content === 'tap' || content === 'slap' ? content : hits[0], letRing: flags.includes('LR'), grace: flags.includes('G') };
    beat.duration = beatDuration(beat);
    offset += beat.duration;
    return beat;
  });
}
