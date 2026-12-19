import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdir, mkdtemp, readFile, readdir, writeFile } from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';

const require = createRequire(import.meta.url);
const { Library } = require('../electron/library.cjs');

test('saved corrections survive reimport while source and original recognition remain unchanged', async context => {
  const corpus = 'D:\\yingyong\\吉他';
  let files: string[];
  try { files = await readdir(corpus); } catch { context.skip('Local PDF corpus unavailable'); return; }
  const name = files.find(n => n.startsWith('晴天') && n.endsWith('.pdf'));
  if (!name) { context.skip('Local PDF corpus unavailable'); return; }
  const source = path.join(corpus, name);
  const hash = async () => crypto.createHash('sha256').update(await readFile(source)).digest('hex');
  const before = await hash();
  const output = path.resolve('test-results');
  await mkdir(output, { recursive: true });
  const data = await mkdtemp(path.join(output, 'library-test-'));
  const library = new Library(process.cwd(), data);
  const result = await library.importPdf(source);
  assert.equal(result.document.storageRevision, 1);
  assert.equal(result.document.capo, 0);
  result.document.capo = 2;
  await library.save(result.document);
  assert.equal((await library.open(result.document.id)).document.capo, 2);
  assert.equal((await library.importPdf(source)).document.capo, 2);
  const original = JSON.parse(await readFile(path.join(data, `${result.document.id}.recognition.json`), 'utf8'));
  assert.equal(original.capo, 0);
  assert.equal(original.storageRevision, undefined, 'The initial recognition snapshot stays independent of persistence metadata');
  assert.equal((await library.list()).length, 1);
  await assert.rejects(() => library.open('../source'), /无效/);
  assert.equal(await hash(), before);
});

test('legacy image cache gains layout while retaining settings, source and initial snapshot', async context => {
  const corpus = 'D:\\yingyong\\吉他';
  let names: string[];
  try { names = await readdir(corpus); } catch { context.skip('Local PDF corpus unavailable'); return; }
  const name = names.find(n => n.includes('Amnesia') && n.endsWith('.pdf'));
  if (!name) { context.skip('Local PDF corpus unavailable'); return; }
  const source = path.join(corpus, name);
  const before = await readFile(source);
  await mkdir(path.resolve('test-results'), { recursive: true });
  const data = await mkdtemp(path.resolve('test-results/library-upgrade-'));
  const library = new Library(process.cwd(), data);
  const imported = await library.importPdf(source);
  const snapshotFile = path.join(data, `${imported.document.id}.recognition.json`);
  const snapshot = await readFile(snapshotFile);
  const legacy = imported.document;
  legacy.recognizer = 'vector-tab-0.1';
  legacy.measures = [];
  legacy.pages.forEach((p: { measureIds: string[] }) => { p.measureIds = []; });
  legacy.capo = 2;
  legacy.bpm = 88;
  legacy.settingsConfirmed = true;
  await library.save(legacy);
  const updated = await library.open(legacy.id);
  assert.equal(updated.document.recognizer, 'tab-omr-1.15');
  assert.equal(updated.document.storageRevision, 3);
  assert.equal(updated.document.measures.filter((m: { page: number }) => m.page === 0).length, 16);
  assert.equal(updated.document.capo, 2);
  assert.equal(updated.document.bpm, 88);
  assert.equal(updated.document.settingsConfirmed, true);
  assert.deepEqual(await readFile(snapshotFile), snapshot);
  assert.deepEqual(await readFile(source), before);
  // Subsequent opens must preserve edits without rerunning recognition.
  updated.document.measures[0].issues = ['saved user correction'];
  await library.save(updated.document);
  library.recognize = () => { throw new Error('Unexpected recognition'); };
  assert.deepEqual((await library.open(legacy.id)).document.measures[0].issues, ['saved user correction']);
});

test('damaged existing cache is preserved during reimport and save', async () => {
  const data = await mkdtemp(path.resolve('test-results/library-integrity-'));
  const library = new Library(process.cwd(), data);
  const source = path.join(data, 'fixture.pdf');
  await writeFile(source, '%PDF-test-fixture');
  const id = crypto.createHash('sha256').update(await readFile(source)).digest('hex');
  await writeFile(path.join(data, `${id}.pdf`), await readFile(source));
  const cache = path.join(data, `${id}.json`);
  await writeFile(cache, '{broken user cache');
  library.recognize = () => { throw new Error('Must never replace existing cache'); };
  await assert.rejects(() => library.importPdf(source), SyntaxError);
  assert.equal(await readFile(cache, 'utf8'), '{broken user cache');
  const base = { id, name: 'first', pages: [], measures: [] };
  await assert.rejects(library.save(base), SyntaxError);
  assert.equal(await readFile(cache, 'utf8'), '{broken user cache');
});

test('legacy records start at revision zero and stale windows cannot replace newer corrections', async () => {
  const data = await mkdtemp(path.resolve('test-results/library-conflict-'));
  const a = new Library(process.cwd(), data), b = new Library(process.cwd(), data);
  const id = 'd'.repeat(64), file = path.join(data, `${id}.json`);
  const legacy = { id, name: 'legacy', capo: 0, pages: [], measures: [], history: { head: null, entries: [] } };
  await writeFile(path.join(data, `${id}.pdf`), 'fixture');
  await writeFile(file, JSON.stringify(legacy));
  const first = (await a.open(id)).document, stale = (await b.open(id)).document;
  assert.equal(first.storageRevision, 0);
  assert.deepEqual(JSON.parse(await readFile(file, 'utf8')), legacy, 'Opening does not rewrite legacy data');
  first.capo = 2;
  first.history = { head: 'manual', entries: [{ id: 'manual' }] };
  assert.deepEqual(await a.save(first), { ok: true, storageRevision: 1 });
  assert.equal(first.storageRevision, 1);
  stale.name = 'stale note edit';
  await assert.rejects(b.save(stale), { code: 'STORAGE_CONFLICT', currentRevision: 1 });
  const stored = JSON.parse(await readFile(file, 'utf8'));
  assert.equal(stored.capo, 2);
  assert.deepEqual(stored.history, first.history);
  assert.equal(stale.storageRevision, 0);
  const fresh = (await b.open(id)).document;
  fresh.name = 'fresh edit';
  assert.deepEqual(await b.save(fresh), { ok: true, storageRevision: 2 });
  assert.equal((await a.open(id)).document.storageRevision, 2);
  await assert.rejects(a.save(legacy), { code: 'STORAGE_CONFLICT', currentRevision: 2 });
});

test('save captures content while returning a revision without replacing edits made during the write', async () => {
  const data = await mkdtemp(path.resolve('test-results/library-save-snapshot-'));
  const library = new Library(process.cwd(), data), id = 'e'.repeat(64);
  await writeFile(path.join(data, `${id}.pdf`), 'fixture');
  const document = { id, name: 'saved snapshot', pages: [], measures: [], storageRevision: 0 };
  const pending = library.save(document);
  document.name = 'new unsaved edit';
  assert.deepEqual(await pending, { ok: true, storageRevision: 1 });
  assert.equal(document.name, 'new unsaved edit');
  assert.equal(document.storageRevision, 1);
  assert.equal((await library.open(id)).document.name, 'saved snapshot');
  await library.save(document);
  assert.equal((await library.open(id)).document.name, 'new unsaved edit');
});

test('recognizer upgrade refreshes untouched notes but preserves confirmed corrections and the initial snapshot', async () => {
  const data = await mkdtemp(path.resolve('test-results/library-migration-'));
  const library = new Library(process.cwd(), data);
  const id = 'b'.repeat(64);
  const original = { id, recognizer: 'tab-omr-1.8', capo: 0, tuning: [64, 59, 55, 50, 45, 40], pages: [], measures: [{ id: 'm0', status: 'ready', confirmed: false, issues: [] }] };
  await writeFile(path.join(data, `${id}.pdf`), 'fixture');
  const snapshotFile = path.join(data, `${id}.recognition.json`);
  const initialSnapshot = JSON.stringify(original);
  await writeFile(snapshotFile, initialSnapshot);
  await library.save(original);
  library.recognize = async () => ({ ...original, recognizer: 'tab-omr-1.15', tuning: [62, 60, 55, 48, 40, 33], measures: [{ ...original.measures[0], id: 'corrected-layout' }] });
  const updated = (await library.open(id)).document;
  assert.equal(updated.measures[0].id, 'corrected-layout');
  assert.equal(updated.tuning[5], 33);
  assert.equal(updated.storageRevision, 2);
  assert.equal(await readFile(snapshotFile, 'utf8'), initialSnapshot);
  const edited = { ...updated, recognizer: 'tab-omr-1.9', measures: [{ ...original.measures[0], confirmed: true }, { ...original.measures[0], id: 'm1' }] };
  await library.save(edited);
  library.recognize = () => { throw new Error('Must not replace confirmed notes'); };
  const retained = (await library.open(id)).document;
  assert.equal(retained.measures[0].confirmed, true);
  assert.equal(retained.measures[1].status, 'review');
  assert.equal(retained.measures[1].id, 'm1');
  assert.equal(retained.storageRevision, 4);
  assert.equal(await readFile(snapshotFile, 'utf8'), initialSnapshot);
});

test('1.3 upgrade preserves the revision tree and confirmed 1.2 notes without rerunning OCR', async () => {
  const data = await mkdtemp(path.resolve('test-results/research-migration-'));
  const library = new Library(process.cwd(), data);
  const id = 'c'.repeat(64);
  const document = { id, recognizer: 'tab-omr-1.2', capo: 5, tuning: [61, 56, 52, 47, 42, 35], settingsConfirmed: true, pages: [],
    measures: [{ id: 'confirmed', status: 'ready', confirmed: true, issues: [] }, { id: 'draft', status: 'ready', confirmed: false, issues: [] }],
    history: { head: 'r1', entries: [{ id: 'r1', parent: null, time: '2026-10-16', label: '调弦校正', changes: [] }] } };
  await writeFile(path.join(data, `${id}.pdf`), 'fixture');
  await library.save(document);
  library.recognize = () => { throw new Error('Must preserve corrections'); };
  const updated = (await library.open(id)).document;
  assert.equal(updated.recognizer, 'tab-omr-1.15-preserved');
  assert.equal(updated.measures[0].confirmed, true);
  assert.equal(updated.measures[1].status, 'review');
  assert.deepEqual(updated.history, document.history);
  assert.deepEqual(updated.tuning, document.tuning);
  assert.equal(updated.settingsConfirmed, true);
  assert.equal((await library.open(id)).document.recognizer, 'tab-omr-1.15-preserved');
});

test('1.9-preserved migration retains confirmed notes, history and the initial recognition without OCR', async () => {
  const data = await mkdtemp(path.resolve('test-results/library-19-preserved-'));
  const library = new Library(process.cwd(), data), id = 'f'.repeat(64);
  const initial = { id, recognizer: 'tab-omr-1.9', name: 'initial', pages: [], measures: [{ id: 'm0', confirmed: false, status: 'ready', issues: [] }] };
  const corrected = { ...initial, recognizer: 'tab-omr-1.9-preserved', measures: [{ ...initial.measures[0], confirmed: true, notes: [7] }], history: { head: 'r1', entries: [{ id: 'r1' }] } };
  await writeFile(path.join(data, `${id}.pdf`), 'fixture');
  await writeFile(path.join(data, `${id}.recognition.json`), JSON.stringify(initial));
  await writeFile(path.join(data, `${id}.json`), JSON.stringify(corrected));
  library.recognize = () => { throw new Error('Must preserve confirmed corrections'); };
  const migrated = (await library.open(id)).document;
  assert.equal(migrated.recognizer, 'tab-omr-1.15-preserved');
  assert.equal(migrated.storageRevision, 1);
  assert.deepEqual(migrated.measures, corrected.measures);
  assert.deepEqual(migrated.history, corrected.history);
  assert.equal(await readFile(path.join(data, `${id}.recognition.json`), 'utf8'), JSON.stringify(initial));
  assert.equal((await library.open(id)).document.storageRevision, 1);
});

test('1.14 migration refreshes untouched bars without resetting confirmed playback settings', async () => {
  const data = await mkdtemp(path.resolve('test-results/library-114-'));
  const library = new Library(process.cwd(), data), id = '8'.repeat(64);
  const original = { id, recognizer:'tab-omr-1.14', pages:[], measures:[{id:'m1',confirmed:false,status:'review',issues:[]}],
    bpm:100, capo:1, tuning:[64,59,55,50,45,40], settingsConfirmed:false };
  await writeFile(path.join(data,id+'.pdf'),'fixture');
  await writeFile(path.join(data,id+'.recognition.json'),JSON.stringify(original));
  await library.save({...original,settingsConfirmed:true});
  library.recognize = async () => ({ ...original,recognizer:'tab-omr-1.15',bpm:120,capo:3,
    measures:[{ ...original.measures[0], beats:[1,2,3,4] }] });
  const { document: updated } = await library.open(id);
  assert.equal(updated.settingsConfirmed,true);
  assert.equal(updated.bpm,100);
  assert.equal(updated.capo,1);
  assert.deepEqual(updated.measures[0].beats,[1,2,3,4]);
  assert.equal(updated.recognizer,'tab-omr-1.15');
});

test('1.12 upgrade refreshes only untouched recognition and preserves edited scores and the original snapshot', async () => {
  const data = await mkdtemp(path.resolve('test-results/library-110-upgrade-'));
  const library = new Library(process.cwd(), data), id = '7'.repeat(64);
  const initial = { id, recognizer: 'tab-omr-1.12', name: 'legacy', storageRevision: 0, pages: [],
    measures: [{ id: 'm0', status: 'review', confirmed: false, issues: [], notes: [7, 1] }] };
  const raw = JSON.stringify(initial), snapshot = path.join(data, `${id}.recognition.json`);
  await writeFile(path.join(data, `${id}.pdf`), 'isolated-fixture');
  await writeFile(snapshot, raw); await library.save(initial);
  library.recognize = async () => ({ ...initial, recognizer: 'tab-omr-1.15', measures: [{ ...initial.measures[0], notes: [7] }] });
  const updated = (await library.open(id)).document;
  assert.equal(updated.recognizer, 'tab-omr-1.15');
  assert.deepEqual(updated.measures[0].notes, [7]);
  assert.equal(updated.storageRevision, 2);
  assert.equal(await readFile(snapshot, 'utf8'), raw);
  const edited = { ...updated, recognizer: 'tab-omr-1.12-preserved', capo: 2,
    measures: [{ ...updated.measures[0], confirmed: true, notes: [9] }],
    history: { head: 'r1', entries: [{ id: 'r1', label: 'manual correction' }] } };
  await library.save(edited);
  library.recognize = () => { throw new Error('Confirmed notes must never be reinterpreted'); };
  const retained = (await library.open(id)).document;
  assert.equal(retained.recognizer, 'tab-omr-1.15-preserved');
  assert.deepEqual(retained.measures, edited.measures);
  assert.deepEqual(retained.history, edited.history);
  assert.equal(retained.capo, 2); assert.equal(retained.storageRevision, 4);
  assert.equal((await library.open(id)).document.storageRevision, 4);
  assert.equal(await readFile(snapshot, 'utf8'), raw);
});
