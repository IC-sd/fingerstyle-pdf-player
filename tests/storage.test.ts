import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import * as fs from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';

const require = createRequire(import.meta.url);
const { JsonStore } = require('../electron/json-store.cjs');
const { Library } = require('../electron/library.cjs');
const exdev = async () => { throw Object.assign(new Error('same-directory rename rejected'), { code: 'EXDEV' }); };
const setup = async () => {
  await fs.mkdir(path.resolve('test-results'), { recursive: true });
  const folder = await fs.mkdtemp(path.resolve('test-results/storage-'));
  return { folder, file: path.join(folder, 'score.json') };
};

test('EXDEV saves revisions, preserves the previous correction and rejects stale queued snapshots', async () => {
  const { folder } = await setup(), id = 'a'.repeat(64);
  const library = new Library(process.cwd(), folder);
  library.storage = new JsonStore({ ...fs, rename: exdev });
  await fs.writeFile(path.join(folder, `${id}.pdf`), 'fixture');
  const first = { id, name: 'first', pages: [], measures: [], history: { head: 'manual', entries: [{ id: 'manual' }] } };
  assert.deepEqual(await library.save(first), { ok: true, storageRevision: 1 });
  const second = { ...first, name: 'second' };
  assert.deepEqual(await library.save(second), { ok: true, storageRevision: 2 });
  assert.deepEqual(JSON.parse(await fs.readFile(path.join(folder, `${id}.json.bak`), 'utf8')), first);
  const results = await Promise.allSettled([library.save({ ...second, name: 'third' }), library.save({ ...second, name: 'stale latest' })]);
  assert.equal(results[0].status, 'fulfilled');
  assert.equal(results[1].status, 'rejected');
  if (results[1].status === 'rejected') assert.equal(results[1].reason.code, 'STORAGE_CONFLICT');
  const reopened = new Library(process.cwd(), folder);
  const fresh = (await reopened.open(id)).document;
  assert.equal(fresh.name, 'third');
  fresh.name = 'latest';
  assert.deepEqual(await reopened.save(fresh), { ok: true, storageRevision: 4 });
  assert.equal((await reopened.open(id)).document.name, 'latest');
  assert.deepEqual((await reopened.open(id)).document.history, first.history);
  assert.equal((await reopened.list()).length, 1);
});

test('a failed replacement restores the previous record and a later queued save can succeed', async () => {
  const { folder } = await setup(), id = 'b'.repeat(64), file = path.join(folder, `${id}.json`);
  const library = new Library(process.cwd(), folder);
  await fs.writeFile(path.join(folder, `${id}.pdf`), 'fixture');
  const old = { id, name: 'saved correction', pages: [], measures: [] };
  await library.save(old);
  let fail = true;
  library.storage = new JsonStore({ ...fs, rename: exdev, copyFile: async (from: string, to: string) => {
    if (to === file && from.endsWith('.tmp') && fail) {
      fail = false;
      await fs.writeFile(to, '{partial');
      throw Object.assign(new Error('interrupted'), { code: 'EIO' });
    }
    return fs.copyFile(from, to);
  } });
  await assert.rejects(library.save({ ...old, name: 'unsaved correction' }), /已保留校正备份/);
  assert.deepEqual(JSON.parse(await fs.readFile(file, 'utf8')), old);
  const temp = (await fs.readdir(folder)).find(name => name.endsWith('.tmp'))!;
  assert.equal(JSON.parse(await fs.readFile(path.join(folder, temp), 'utf8')).name, 'unsaved correction');
  await library.save({ ...old, name: 'retry succeeded' });
  assert.equal((await library.open(id)).document.name, 'retry succeeded');
});

test('restart recovers interrupted JSON from a good backup while retaining the damaged bytes', async () => {
  const { file } = await setup(), store = new JsonStore({ ...fs, rename: exdev });
  const prior = JSON.stringify({ name: 'saved', history: { head: 'r2' } });
  await fs.writeFile(`${file}.bak`, prior);
  await fs.writeFile(file, '{interrupted');
  assert.deepEqual(await store.read(file), JSON.parse(prior));
  const preserved = (await fs.readdir(path.dirname(file))).find(name => name.includes('.corrupt-'))!;
  assert.equal(await fs.readFile(path.join(path.dirname(file), preserved), 'utf8'), '{interrupted');
  assert.equal(await fs.readFile(`${file}.bak`, 'utf8'), prior);
  await fs.unlink(file);
  assert.deepEqual(await store.read(file), JSON.parse(prior));
});

test('permission errors are reported without bypassing them or modifying the previous record', async () => {
  const { file } = await setup();
  await fs.writeFile(file, '{"saved":true}');
  const store = new JsonStore({ ...fs, rename: async () => { throw Object.assign(new Error('denied'), { code: 'EACCES' }); },
    copyFile: async () => { throw new Error('Copy must not bypass a permission error'); } });
  await assert.rejects(store.write(file, '{"new":true}'), { code: 'EACCES' });
  assert.equal(await fs.readFile(file, 'utf8'), '{"saved":true}');
  assert.deepEqual(await fs.readdir(path.dirname(file)), ['score.json']);
});

test('backup failure leaves the previous primary intact', async () => {
  const { file } = await setup();
  await fs.writeFile(file, '{"saved":true}');
  const store = new JsonStore({ ...fs, rename: exdev, copyFile: async (_from: string, to: string) => {
    assert.equal(to, `${file}.bak`);
    throw Object.assign(new Error('backup disk full'), { code: 'ENOSPC' });
  } });
  await assert.rejects(store.write(file, '{"new":true}'), { code: 'ENOSPC' });
  assert.equal(await fs.readFile(file, 'utf8'), '{"saved":true}');
});

test('independent JsonStore objects serialize CAS and only one writer accepts the same legacy revision', async () => {
  const { file } = await setup();
  await fs.writeFile(file, JSON.stringify({ name: 'legacy record' }));
  const stores = [new JsonStore(), new JsonStore()];
  const results = await Promise.allSettled(stores.map((store, index) => store.compareAndSwap(file, JSON.stringify({ name: `writer ${index}` }), 0)));
  assert.equal(results[0].status, 'fulfilled');
  assert.equal(results[1].status, 'rejected');
  if (results[0].status === 'fulfilled') assert.equal(results[0].value, 1);
  if (results[1].status === 'rejected') {
    assert.equal(results[1].reason.code, 'STORAGE_CONFLICT');
    assert.equal(results[1].reason.currentRevision, 1);
  }
  assert.deepEqual(await stores[1].read(file), { name: 'writer 0', storageRevision: 1 });
  assert.equal(await stores[1].compareAndSwap(file, JSON.stringify({ name: 'fresh writer' }), 1), 2);
  assert.deepEqual(await stores[0].read(file), { name: 'fresh writer', storageRevision: 2 });
});

test('CAS recovers the authoritative backup before checking revisions and refuses stale replacement', async () => {
  const { file } = await setup();
  const store = new JsonStore({ ...fs, rename: exdev });
  const corrected = { name: 'corrected backup', storageRevision: 3, history: { head: 'manual' } };
  await fs.writeFile(`${file}.bak`, JSON.stringify(corrected));
  await fs.writeFile(file, '{interrupted');
  await assert.rejects(store.compareAndSwap(file, JSON.stringify({ name: 'stale' }), 2), { code: 'STORAGE_CONFLICT', currentRevision: 3 });
  assert.deepEqual(await store.read(file), corrected);
  assert.equal((await fs.readdir(path.dirname(file))).filter(name => name.includes('.corrupt-')).length, 1);
  assert.equal(await store.compareAndSwap(file, JSON.stringify({ ...corrected, name: 'next correction' }), 3), 4);
  assert.deepEqual(JSON.parse(await fs.readFile(`${file}.bak`, 'utf8')), corrected);
});

test('invalid revisions and a corrupt backup cannot be treated as a new record', async () => {
  const { file } = await setup(), store = new JsonStore();
  for (const revision of [-1, 0.5, '1', Number.MAX_SAFE_INTEGER + 1]) {
    await assert.rejects(store.compareAndSwap(file, '{}', revision), /修订号无效/);
  }
  await fs.writeFile(`${file}.bak`, '{broken backup');
  await assert.rejects(store.compareAndSwap(file, '{"new":true}', 0));
  assert.equal(await fs.readFile(`${file}.bak`, 'utf8'), '{broken backup');
  await assert.rejects(fs.access(file), { code: 'ENOENT' });
});

async function orphan() {
  const { folder } = await setup(), source = path.join(folder, 'source.pdf');
  const pdf = Buffer.from('%PDF-test-recovery');
  const id = crypto.createHash('sha256').update(pdf).digest('hex');
  const document = { id, name: 'recognition finished', recognizer: 'tab-omr-1.20', capo: 0, pages: [], measures: [] };
  await fs.writeFile(source, pdf);
  await fs.writeFile(path.join(folder, `${id}.pdf`), pdf);
  await fs.writeFile(path.join(folder, `${id}.recognition.json`), JSON.stringify(document));
  const library = new Library(process.cwd(), folder);
  library.storage = new JsonStore({ ...fs, rename: exdev });
  library.recognize = () => { throw new Error('Recovery must not rerun recognition'); };
  return { folder, source, id, document, library };
}

test('reimport recovers a completed first recognition after its first save failed', async () => {
  const { folder, source, id, document, library } = await orphan();
  const initial = await fs.readFile(path.join(folder, `${id}.recognition.json`));
  assert.deepEqual((await library.importPdf(source)).document, { ...document, storageRevision: 1 });
  assert.deepEqual((await new Library(process.cwd(), folder).open(id)).document, { ...document, storageRevision: 1 });
  assert.deepEqual(await fs.readFile(path.join(folder, `${id}.recognition.json`)), initial);
  assert.deepEqual(await fs.readFile(path.join(folder, `${id}.pdf`)), await fs.readFile(source));
});

test('reimport uses the correction backup ahead of the initial recognition', async () => {
  const { folder, source, id, document, library } = await orphan();
  const corrected = { ...document, capo: 5, history: { head: 'manual-correction', entries: [] } };
  await fs.writeFile(path.join(folder, `${id}.json.bak`), JSON.stringify(corrected));
  assert.deepEqual((await library.importPdf(source)).document, { ...corrected, storageRevision: 0 });
  assert.equal(JSON.parse(await fs.readFile(path.join(folder, `${id}.recognition.json`), 'utf8')).capo, 0);
});

test('mismatched orphan caches remain untouched and are never recognized over', async () => {
  const { folder, source, id, document, library } = await orphan();
  const wrong = JSON.stringify({ ...document, id: 'f'.repeat(64) });
  await fs.writeFile(path.join(folder, `${id}.recognition.json`), wrong);
  await assert.rejects(library.importPdf(source), /缓存不完整/);
  assert.equal(await fs.readFile(path.join(folder, `${id}.recognition.json`), 'utf8'), wrong);
  await assert.rejects(fs.access(path.join(folder, `${id}.json`)), { code: 'ENOENT' });
  assert.deepEqual(await fs.readFile(path.join(folder, `${id}.pdf`)), await fs.readFile(source));
});
