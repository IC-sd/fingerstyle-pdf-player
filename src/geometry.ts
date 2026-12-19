import type { Box, LayoutEdit, Measure, ScoreDocument } from './types';

function blank(measure: Measure, bbox: Box): Measure {
  return { ...measure, id: `manual-${crypto.randomUUID()}`, bbox, beats: [], voices: undefined, status: 'review', confirmed: false,
    source: 'manual', evidence: undefined, unresolved: [], scaleCheck: undefined, staffGeometry: undefined, repeatStart: undefined, repeatEnd: undefined, endings: undefined, pickup: undefined, shortEnding: undefined,
    navigation: undefined, segno: undefined, coda: undefined, fine: undefined, toCoda: undefined,
    issues: ['边界已修改，请按原谱填写音符与节奏后确认'] };
}

/** Return a new document; stable IDs keep unaffected corrections attached. */
export function editLayout(document: ScoreDocument, edit: LayoutEdit): { document: ScoreDocument; focus: number } {
  let measures = document.measures.map(m => ({ ...m, bbox: [...m.bbox] as Box }));
  let focusId: string | undefined;
  if (edit.type === 'add') {
    const page = document.pages[edit.page];
    if (!page || !edit.box.every(Number.isFinite)) throw new Error('无效的页面位置');
    const box: Box = [Math.max(0, Math.min(edit.box[0], edit.box[2])), Math.max(0, Math.min(edit.box[1], edit.box[3])),
      Math.min(page.width, Math.max(edit.box[0], edit.box[2])), Math.min(page.height, Math.max(edit.box[1], edit.box[3]))];
    if (box[2] - box[0] < 12 || box[3] - box[1] < 12) throw new Error('请框住整个小节，框选范围太小');
    if (measures.some(m => m.page === edit.page && Math.min(box[2], m.bbox[2]) - Math.max(box[0], m.bbox[0]) > 1
      && Math.min(box[3], m.bbox[3]) - Math.max(box[1], m.bbox[1]) > 1)) throw new Error('新小节不能与已有小节重叠，请先删除错误区域');
    const template: Measure = { id: '', index: 0, number: 1, page: edit.page, staff: 0, bbox: box,
      meter: [4, 4], beats: [], status: 'review', issues: [], confirmed: false };
    const added = blank(template, box);
    measures.push(added);
    focusId = added.id;
  } else {
    const current = measures[edit.index];
    if (!current) throw new Error('请先选择一个小节');
    if (edit.type === 'split') {
      if (!Number.isFinite(edit.x) || edit.x - current.bbox[0] < 12 || current.bbox[2] - edit.x < 12) throw new Error('拆分位置太靠近小节边缘');
      const left = blank(current, [current.bbox[0], current.bbox[1], edit.x, current.bbox[3]]);
      const right = blank(current, [edit.x, current.bbox[1], current.bbox[2], current.bbox[3]]);
      measures.splice(edit.index, 1, left, right);
      focusId = left.id;
    } else if (edit.type === 'merge') {
      const next = measures[edit.index + 1];
      if (!next || next.page !== current.page || next.staff !== current.staff || Math.abs(next.bbox[0] - current.bbox[2]) > 2) throw new Error('只能合并同一行中相邻的两个小节');
      const merged = blank(current, [current.bbox[0], Math.min(current.bbox[1], next.bbox[1]), next.bbox[2], Math.max(current.bbox[3], next.bbox[3])]);
      measures.splice(edit.index, 2, merged);
      focusId = merged.id;
    } else {
      measures.splice(edit.index, 1);
      focusId = measures[Math.min(edit.index, measures.length - 1)]?.id;
    }
  }
  // Row centers preserve left/right order when manual top edges differ.
  const ordered: Measure[] = [];
  for (const page of document.pages) {
    const rows: Measure[][] = [];
    const candidates = measures.filter(m => m.page === page.index).sort((a, b) => a.bbox[1] - b.bbox[1]);
    for (const m of candidates) {
      const center = (m.bbox[1] + m.bbox[3]) / 2;
      const row = rows.find(r => Math.abs(center - (r[0].bbox[1] + r[0].bbox[3]) / 2) < Math.min(m.bbox[3] - m.bbox[1], r[0].bbox[3] - r[0].bbox[1]) * .45);
      if (row) row.push(m); else rows.push([m]);
    }
    rows.forEach((row, staff) => row.sort((a, b) => a.bbox[0] - b.bbox[0]).forEach(m => { m.staff = staff; ordered.push(m); }));
  }
  measures = ordered.map((m, index) => ({ ...m, index, number: index + 1 }));
  const pages = document.pages.map(p => ({ ...p, measureIds: measures.filter(m => m.page === p.index).map(m => m.id) }));
  const ids = new Set(measures.map(m => m.id));
  const jumps = document.jumps?.filter(j => ids.has(j.fromId) && ids.has(j.toId));
  return { document: { ...document, pages, measures, jumps }, focus: Math.max(-1, measures.findIndex(m => m.id === focusId)) };
}
