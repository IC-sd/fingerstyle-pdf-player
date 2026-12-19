// Explicit, reversible repair of an existing cache using a freshly verified
// recognition. Does not touch PDFs, initial recognition or edited measures.
import { readFile, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';
import { recordRevision, restoreRevision } from '../src/history.ts';
const { Library } = createRequire(import.meta.url)('../electron/library.cjs');
const [id, freshFile, baselineFile] = process.argv.slice(2);
const version = JSON.parse(await readFile(path.join(process.cwd(), 'package.json'), 'utf8')).version;
assert.match(id || '', /^[a-f0-9]{64}$/);
assert.ok(freshFile, 'Pass the verified recognition JSON');
const directory = path.join(process.env.APPDATA, '弦间/library');
const file = path.join(directory, `${id}.json`);
const pdf = path.join(directory, `${id}.pdf`), initial = path.join(directory, `${id}.recognition.json`);
const hash = async p => crypto.createHash('sha256').update(await readFile(p)).digest('hex');
const hashes = [await hash(pdf), await hash(initial)];
assert.equal(hashes[0], id);
const before = JSON.parse(await readFile(file, 'utf8'));
const snapshot = JSON.parse(await readFile(baselineFile || initial, 'utf8'));
assert.equal(snapshot.id, id);
const fresh = JSON.parse(await readFile(freshFile, 'utf8'));
assert.equal(fresh.id, id); assert.equal(fresh.recognizer, 'tab-omr-1.18');
assert.equal(fresh.measures.length, before.measures.length, 'Layout changes need individual review');
const after = structuredClone(before), replaced = [], protectedBars = [];
for (let i = 0; i < before.measures.length; i++) {
  if (!before.measures[i].confirmed && JSON.stringify(before.measures[i]) === JSON.stringify(snapshot.measures[i])) {
    assert.equal(before.measures[i].id, fresh.measures[i].id);
    after.measures[i] = fresh.measures[i]; replaced.push(i + 1);
  } else protectedBars.push(i + 1);
}
const updatedSettings = [];
for (const field of ['bpm', 'capo', 'tuning']) {
  if (before.settingsEvidence?.[field]?.state !== 'manual' && JSON.stringify(before[field]) === JSON.stringify(snapshot[field]) && JSON.stringify(fresh[field]) !== JSON.stringify(before[field])) {
    after[field] = fresh[field];
    after.settingsEvidence = { ...after.settingsEvidence, [field]: fresh.settingsEvidence[field] };
    after.settingsConfirmed = false;
    updatedSettings.push(field);
  }
}
if (updatedSettings.length) after.settingsIssues = [...new Set([...fresh.settingsIssues, '识谱更新了速度或调弦，请重新核对设置'])];
after.recognizer = fresh.recognizer;
const revised = recordRevision(before, after, `更新识谱 ${version}，保留人工校正`);
if (revised.history.head !== before.history?.head) {
  const restored = restoreRevision(revised, before.history?.head || null);
  const { history: _h, ...originalContent } = before;
  const { history: _r, ...restoredContent } = restored;
  assert.deepEqual(restoredContent, originalContent, 'Repair must be fully reversible');
  const library = new Library(process.cwd(), directory);
  await library.save(revised);
}
assert.deepEqual([await hash(pdf), await hash(initial)], hashes);
const result = { id, version, replaced, protectedBars, updatedSettings, bpm: revised.bpm,
  baselineFile: baselineFile || initial,
  historyEntriesBefore: before.history?.entries.length || 0, historyEntriesAfter: revised.history?.entries.length || 0,
  pdfAndInitialRecognitionUnchanged: true, undoVerified: true };
await writeFile(path.join(process.cwd(), `test-results/playback-corpus/user-cache-repair-${id.slice(0,8)}.json`), JSON.stringify(result, null, 2));
console.log(JSON.stringify(result));
