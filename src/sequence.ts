import type { Measure, ScoreDocument } from './types';

/** Expand score navigation within the selected range, with a bounded runtime. */
export function playbackOrder(document: ScoreDocument, measures: Measure[], follow: boolean): Measure[] {
  if (!follow || !measures.length) return measures;
  const out: Measure[] = [];
  const repeats: { start: number; pass: number; count: number }[] = [];
  const fired = new Map<string, number>();
  let returning: 'fine' | 'coda' | 'end' | undefined;
  let reachedFine = false;
  let index = 0, lastPass = 1, guard = 0;
  while (index < measures.length && guard++ < 16384) {
    const current = measures[index];
    if (!returning && current.repeatStart && repeats.at(-1)?.start !== index) repeats.push({ start: index, pass: 1, count: 2 });
    if (!returning && current.repeatEnd && !repeats.length) repeats.push({ start: 0, pass: 1, count: current.repeatEnd });
    const repeat = repeats.at(-1);
    const pass = repeat?.pass ?? lastPass;
    const played = !current.endings?.length || current.endings.includes(pass);
    if (played) out.push(current);
    if (played && returning === 'fine' && current.fine) { reachedFine = true; break; }
    if (played && returning === 'coda' && current.toCoda) {
      const target = measures.findIndex((m, i) => i > index && m.coda);
      if (target < 0) throw new Error('未找到选区内的 Coda 终点，请核对标记或扩大范围');
      returning = 'end'; repeats.length = 0; lastPass = 1; index = target; continue;
    }
    if (current.repeatEnd && repeat && !returning) {
      repeat.count = Math.min(8, Math.max(2, current.repeatEnd));
      if (repeat.pass < repeat.count) { repeat.pass++; index = repeat.start; continue; }
      lastPass = repeat.pass;
      repeats.pop();
    }
    if (played && current.navigation && !fired.has(`nav-${current.id}`)) {
      const targetId = current.navigation.kind === 'dc' ? document.measures[0]?.id : document.measures.find(m => m.segno)?.id;
      const target = measures.findIndex(m => m.id === targetId);
      if (target < 0) throw new Error('D.S./D.C. 起点在选区外或 Segno 缺失，请核对标记或扩大范围');
      fired.set(`nav-${current.id}`, 1); returning = current.navigation.ending;
      repeats.length = 0; lastPass = 2; index = target; continue;
    }
    const jump = played ? document.jumps?.find(j => j.fromId === current.id && (fired.get(j.id) ?? 0) < Math.min(8, j.times)) : undefined;
    if (jump) {
      const target = measures.findIndex(m => m.id === jump.toId);
      if (target < 0) throw new Error('跳转终点在选区外，请扩大练习范围或关闭反复跳转');
      fired.set(jump.id, (fired.get(jump.id) ?? 0) + 1);
      repeats.length = 0;
      lastPass = 1;
      index = target;
      continue;
    }
    index++;
  }
  if (guard >= 16384) throw new Error('反复或跳转过多，请检查乐谱设置');
  if (returning === 'fine' && !reachedFine) throw new Error('返回后未遇到选区内的 Fine，请核对标记');
  if (returning === 'coda') throw new Error('返回后未遇到选区内的 To Coda，请核对标记');
  if (!out.length) throw new Error('选区被结尾标记全部跳过，请核对反复设置');
  return out;
}
