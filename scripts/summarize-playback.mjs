import { readFile, writeFile, readdir } from 'node:fs/promises';
import path from 'node:path';
import assert from 'node:assert/strict';
import { prepareAudition } from '../src/audition.ts';
const root = process.cwd(), output = path.join(root, 'test-results/playback-corpus');
const report = JSON.parse(await readFile(path.join(output, 'report.json'), 'utf8'));
assert.equal(report.files.length, 26); assert.ok(report.files.every(file => file.pass));
const records = [];
for (const file of (await readdir(path.join(output, 'scores'))).filter(f => /^score-\d+\.json$/.test(f)).sort()) {
  const current = JSON.parse(await readFile(path.join(output, 'scores', file), 'utf8'));
  const baseline = JSON.parse(await readFile(path.join(root, 'test-results/baseline-1.7/playback-corpus/scores', file), 'utf8'));
  const count = document => document.measures.filter(m => prepareAudition(document, [m]).estimated.length).length;
  const actual = report.files.find(f => f.name === current.fileName);
  assert.equal(actual.estimatedBars, count(current));
  records.push({ file: current.fileName, pages: current.pages.length, measures: current.measures.length,
    before: count(baseline), after: count(current), printedRhythmRecovered: current.measures.filter(m => m.rhythmRecovery).length,
    graceBars: current.measures.filter(m => [m.beats, ...(m.voices || [])].flat().some(b => b.grace)).length,
    individuallyPlayableCopies: actual.individuallyAuditionable, audiblePassages: actual.passages.filter(p => p.audible).length });
}
const sum = field => records.reduce((n, row) => n + row[field], 0);
const result = { version: report.version, files: records.length, pages: sum('pages'), measures: sum('measures'),
  baselineEstimated: sum('before'), currentEstimated: sum('after'), fewerEstimated: sum('before')-sum('after'),
  printedRhythmRecovered: sum('printedRhythmRecovered'), audiblePassages: sum('audiblePassages'),
  scope: 'Estimated timing reduction and sampled audible playback, not a whole-library transcription accuracy estimate.', records };
await writeFile(path.join(output, 'rhythm-improvement.json'), JSON.stringify(result, null, 2));
const table = [`# ${report.version} 逐谱验证`, '', `${result.files} 份、${result.pages} 页、${result.measures} 小节；估计节奏 ${result.baselineEstimated} → ${result.currentEstimated}。${result.audiblePassages} 个抽查段落实际发声并高亮。`,
  '', '每个识别小节均能生成播放副本；未逐音验收全曲。拍数完整、两次读取一致和实际发声均不等于识谱正确。待核对状态不因播放而改变。', '',
  '| PDF | 小节 | 1.7 估计节奏 | 当前估计节奏 | 实际发声抽查 |', '| --- | ---: | ---: | ---: | ---: |',
  ...records.map(row => `| ${row.file} | ${row.measures} | ${row.before} | ${row.after} | ${row.audiblePassages} |`)];
await writeFile(path.join(output, '逐谱验证.md'), table.join('\n')+'\n');
console.log(JSON.stringify(Object.fromEntries(Object.entries(result).filter(([key]) => key !== 'records'))));
