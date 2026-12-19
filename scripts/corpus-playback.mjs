import { expandDesktopControls } from './desktop-panels.mjs';
import { _electron as electron } from 'playwright';
import { mkdir, mkdtemp, readFile, writeFile, readdir } from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';
import { prepareAudition } from '../src/audition.ts';
import { measurePlayable } from '../src/music.ts';

const root = process.cwd(), output = path.join(root, 'test-results/playback-corpus');
const corpus = 'D:\\yingyong\\吉他';
await mkdir(path.join(output, 'scores'), { recursive: true });
const run = process.env.GUITAR_PLAYBACK_RUN || await mkdtemp(path.join(output, 'run-'));
await mkdir(run, { recursive: true });
const data = process.env.GUITAR_PLAYBACK_LIBRARY || await mkdtemp(path.join(process.env.APPDATA, '弦间/library/.playback-validation-'));
const version = JSON.parse(await readFile(path.join(root, 'package.json'), 'utf8')).version;
const names = (await readdir(corpus)).filter(n => n.endsWith('.pdf')).sort();
const keys = process.env.GUITAR_PLAYBACK_KEYS?.split('|');
const result = { version, packaged: true, run, library: data, scope: 'Actual imports/reopens and first/middle/last passage audio; not whole-song transcription accuracy.', files: [], checks: {}, consoleErrors: [] };
const env = { ...process.env, GUITAR_DATA_DIR: path.join(run, 'settings'), GUITAR_LIBRARY_DIR: data, GUITAR_PYTHON: 'Z:\\missing-python\\python.exe' };
delete env.ELECTRON_RUN_AS_NODE; delete env.GUITAR_DEV_URL;
const hash = async file => crypto.createHash('sha256').update(await readFile(file)).digest('hex');
result.workerSha256 = await hash(path.join(root, 'release/弦间/resources/app/backend/recognizer/recognizer.exe'));
result.frontendSha256 = await hash(path.join(root, 'release/弦间/resources/app/dist/index.html'));
const persist = () => writeFile(path.join(output, keys ? 'probe.json' : 'report.json'), JSON.stringify(result, null, 2));
let app, page;
async function range(start, end = start) {
  for (const [name, value] of [['练习终点', end], ['练习起点', start], ['练习终点', end]]) {
    const input = page.getByRole('spinbutton', { name, exact: true });
    await input.fill(String(value)); await input.blur();
  }
  assert.equal(await page.getByRole('spinbutton', { name: '练习起点', exact: true }).inputValue(), String(start));
  assert.equal(await page.getByRole('spinbutton', { name: '练习终点', exact: true }).inputValue(), String(end));
}
async function audible(timeout = 8000) {
  const until = Date.now() + timeout;
  while (Date.now() < until) {
    if (await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.isCurrentlyAudible())) return true;
    await page.waitForTimeout(150);
  }
  return false;
}
async function play(document, start, end = start) {
  await range(start, end);
  const prepared = prepareAudition(document, document.measures.slice(start - 1, end));
  assert.ok(prepared.document, prepared.error);
  await page.waitForFunction(() => document.querySelector('.play-button')?.disabled === false, null, { timeout: 45000 });
  await page.getByRole('button', { name: '播放', exact: true }).click();
  const strict = document.settingsConfirmed && document.measures.slice(start - 1, end).every(measurePlayable);
  if (!strict && prepared.estimated.length) {
    const dialog = page.getByRole('dialog', { name: '节奏待核对', exact: true });
    await dialog.waitFor();
    assert.match(await dialog.innerText(), /待核对/);
    assert.equal(await dialog.getByLabel('估计节奏提示', { exact: true }).count(), prepared.estimated.length ? 1 : 0);
    assert.equal(await page.getByRole('button', { name: '暂停', exact: true }).count(), 0, 'No audio starts before explicit draft consent');
    await dialog.getByRole('button', { name: '按估计节奏播放', exact: true }).click();
  } else {
    assert.equal(await page.getByRole('dialog', { name: '节奏待核对', exact: true }).count(), 0, 'Printed complete timing plays directly');
  }
  await page.waitForFunction(index => document.querySelector(`.measure-overlay.playing[data-measure="${index}"]`), start - 1, { timeout: 15000 });
  const notes = prepared.measures.flatMap(m => [m.beats, ...(m.voices || [])]).flatMap(v => v).flatMap(b => b.notes);
  const sounded = notes.length ? await audible() : false;
  if (notes.length) assert.equal(sounded, true, 'Expected notes did not reach the native audio output');
  const passage = { start, end, mode: strict ? 'practice' : 'draft', estimated: prepared.estimated, notes: notes.length, audible: sounded, highlighted: true, restOnly: notes.length === 0 };
  await page.getByRole('button', { name: '停止', exact: true }).click();
  return passage;
}
try {
  app = await electron.launch({ executablePath: path.join(root, 'release/弦间/弦间.exe'), env, timeout: 30000 });
  page = await app.firstWindow(); await expandDesktopControls(page);
  page.on('pageerror', error => result.consoleErrors.push(error.message));
  page.on('console', entry => { if (entry.type() === 'error') result.consoleErrors.push(entry.text()); });
  await page.locator('.version').waitFor();
  assert.equal(await page.locator('.version').innerText(), version);
  assert.equal(await app.evaluate(({ app }) => app.isPackaged), true);
  result.checks.frozenWorkerWithoutSystemPython = true;
  for (const [index, name] of names.entries()) {
    if (keys && !keys.some(key => name.includes(key))) continue;
    const source = path.join(corpus, name), id = await hash(source);
    const record = { name, source, sha256: id, passages: [] };
    record.existingCache = await readFile(path.join(data, `${id}.json`)).then(() => true, () => false);
    result.files.push(record);
    console.log(`IMPORT ${index + 1}/${names.length} ${name}`);
    try {
      await app.evaluate(({ dialog }, file) => { dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [file] }); }, source);
      await page.getByRole('button', { name: '导入 PDF 乐谱', exact: true }).click();
      await page.getByRole('heading', { name: path.basename(name, '.pdf'), exact: true }).waitFor({ timeout: 240000 });
      await page.getByRole('dialog', { name: '正在识谱', exact: true }).waitFor({ state: 'hidden' });
      console.log(`IMPORTED ${index + 1}`);
      const settings = page.getByRole('dialog', { name: '乐谱设置', exact: true });
      if (await settings.count()) await settings.getByRole('button', { name: '关闭设置', exact: true }).click();
      await page.waitForFunction(id => document.querySelector('[data-canvas="0"]')?.dataset.renderedDocument === id, id, { timeout: 45000 });
      // inputValue() is read-only and does not invoke Playwright's locator
      // handler. Trigger its actionability check after each load closes panels.
      await page.locator('.app-shell.has-score').hover();
      const file = path.join(data, `${id}.json`), stored = await readFile(file, 'utf8'), document = JSON.parse(stored);
      await page.waitForFunction(({ id, pages }) => {
        const canvases = [...window.document.querySelectorAll('canvas[data-canvas]')];
        return canvases.length === pages && canvases.every(canvas => canvas.dataset.renderedDocument === id);
      }, { id, pages: document.pages.length }, { timeout: 60000 });
      record.allPagesRendered = true;
      assert.equal(document.recognizer, 'tab-omr-1.18');
      record.pages = document.pages.length; record.measures = document.measures.length; record.bpm = document.bpm;
      record.initialRange = await Promise.all(['练习起点', '练习终点'].map(async name =>
        Number(await page.getByRole('spinbutton', { name, exact: true }).inputValue()) - 1));
      assert.deepEqual(record.initialRange, [0, document.measures.length - 1]);
      record.strictReady = document.measures.filter(measurePlayable).length;
      record.individuallyAuditionable = document.measures.filter(m => prepareAudition(document, [m]).document).length;
      record.estimatedBars = document.measures.filter(m => prepareAudition(document, [m]).estimated.length).length;
      record.printedRhythmRecoveredBars = document.measures.filter(m => m.rhythmRecovery).length;
      record.graceBars = document.measures.filter(m => [m.beats, ...(m.voices || [])].flat().some(b => b.grace)).length;
      record.wholeSelectionProblem = prepareAudition(document, document.measures).error;
      await writeFile(path.join(output, 'scores', `score-${String(index + 1).padStart(2, '0')}.json`), stored);
      const loop = page.getByRole('button', { name: '循环播放', exact: true });
      if (await loop.getAttribute('aria-pressed') !== 'true') await loop.click();
      for (const bar of [...new Set([1, Math.ceil(document.measures.length / 2), document.measures.length])]) {
        console.log(`PLAY ${index + 1} bar=${bar}`);
        try { record.passages.push(await play(document, bar)); }
        catch (error) { record.passages.push({ start: bar, end: bar, failure: error.stack }); await page.getByRole('button', { name: '停止', exact: true }).click(); }
      }
      if (name.includes('Amnesia')) {
        const bar = document.measures[3];
        assert.equal(bar.beats.flatMap(b => b.notes).length, 11, 'Dense harmonic touch digits must not drop a repeated attack');
        assert.ok(!bar.unresolved.some(u => ['7<1', '>'].includes(u.raw)));
        const passage = await play(document, 4);
        assert.deepEqual(passage.estimated, [4], 'The unread empty stem must still require explicit estimated-rhythm consent');
        assert.equal(bar.confirmed, false);
        record.passages.push(passage);
        result.checks.denseHarmonicDigitsAudibleWithoutInventingRhythm = true;
      }
      if (name.includes('撒野') || name.includes('打上花火')) {
        record.passages.push(await play(document, 2));
        if (name.includes('撒野')) {
          assert.deepEqual(document.measures[0].beats.map(b => b.duration), [1, 1, 1, .25, .25, .5]);
          assert.ok(document.measures[0].beats.slice(0, 3).every(b => b.notes.length === 0));
          assert.equal(document.measures[0].beats[3].offset, 3);
          const last = document.measures[1].beats.at(-1).notes;
          assert.ok(last.some(n => n.string === 2 && n.fret === 2) && last.some(n => n.string === 3 && n.fret === 2));
          result.checks.sayeLeadingRestsAndDoubleStopPlay = true;
        } else {
          assert.ok(document.measures.slice(0, 2).every(m => m.beats.length === 8 && m.beats.every(b => b.duration === .5)));
          result.checks.fireworksEightGroupsPlay = true;
        }
      }
      if (name.includes('I+Really+Want')) {
        for (const bar of [11, 19, 22, 28, 30, 31, 51, 52, 85, 86, 87, 88, 89, 91, 92, 108, 109, 126]) {
          const passage = await play(document, bar);
          assert.equal(passage.estimated.length, 0, 'Printed half/whole notes and hidden tied stems must play without estimated rhythm');
          record.passages.push(passage);
        }
        result.checks.housePrintedGracesAndAllRemainingTiesPlayDirectly = true;
      }
      if (name.includes('Call+of+Silence')) {
        assert.equal(document.bpm, 70);
        assert.equal(document.measures[0].beats.reduce((s, b) => s + b.duration, 0), 4);
        assert.equal(document.measures[0].beats.flatMap(b => b.notes).filter(n => n.inferredContinuation && n.tie).length, 2);
        assert.ok(document.measures[1].beats.some(b => b.grace && b.notes.some(n => n.fret === 7)));
        record.passages.push(await play(document, 1, 2));
        await range(1, 2);
        await page.getByRole('spinbutton', { name: '播放速度百分比', exact: true }).fill('200');
        await page.getByRole('spinbutton', { name: '播放速度百分比', exact: true }).blur();
        assert.equal(await page.getByRole('spinbutton', { name: '播放 BPM', exact: true }).inputValue(), '140');
        await page.waitForFunction(() => document.querySelector('.play-button')?.disabled === false);
        await page.getByRole('button', { name: '播放', exact: true }).click();
        const consent = page.getByRole('dialog', { name: '节奏待核对', exact: true });
        if (await consent.count()) await consent.getByRole('button', { name: '按估计节奏播放', exact: true }).click();
        assert.equal(await audible(), true);
        await page.waitForFunction(() => document.querySelector('.measure-overlay.playing[data-measure="1"]'), null, { timeout: 18000 });
        await page.waitForFunction(() => document.querySelector('.measure-overlay.playing[data-measure="0"]'), null, { timeout: 18000 });
        await page.getByRole('button', { name: '暂停', exact: true }).click();
        await page.getByRole('combobox', { name: '速度模式', exact: true }).selectOption('fixed');
        await page.getByRole('spinbutton', { name: '播放 BPM', exact: true }).fill('53');
        await page.getByRole('spinbutton', { name: '播放 BPM', exact: true }).blur();
        await page.waitForFunction(() => document.querySelector('.play-button')?.disabled === false);
        await page.getByRole('button', { name: '播放', exact: true }).click();
        assert.equal(await audible(), true);
        const liveBpm = page.getByRole('spinbutton', { name: '播放 BPM', exact: true });
        await liveBpm.fill('');
        await liveBpm.pressSequentially('67', { delay: 180 });
        await page.waitForTimeout(400);
        assert.equal(await liveBpm.inputValue(), '67', 'Playback rerenders must not erase a BPM being typed');
        await liveBpm.blur();
        assert.equal(await audible(), true);
        await liveBpm.fill('53'); await liveBpm.blur();
        await page.screenshot({ path: path.join(output, 'call-silence-playing.png') });
        await page.getByRole('button', { name: '停止', exact: true }).click();
        result.checks.callSilence70BpmTiesGraceLoopPauseFixedSpeed = true;
      }
      assert.equal(await readFile(file, 'utf8'), stored, 'Listening must not confirm or rewrite recognized notes');
      record.rawRecognitionUnchangedByListening = true;
      record.sourceUnchanged = await hash(source) === id;
      assert.equal(record.sourceUnchanged, true);
      assert.ok(record.passages.some(p => p.audible), 'Every song must have actual audio');
      record.pass = !record.passages.some(p => p.failure);
    } catch (error) {
      record.failure = error.stack; record.pass = false;
      await page.screenshot({ path: path.join(output, `failure-${index + 1}.png`) }).catch(() => {});
      const dialog = page.getByRole('dialog', { name: '节奏待核对', exact: true });
      if (await dialog.count()) await dialog.getByRole('button', { name: '返回校正', exact: true }).click();
    }
    await persist(); console.log(`RESULT ${index + 1} pass=${record.pass} ${record.passages.map(p => p.failure ? 'FAIL' : p.audible ? 'audio' : 'rest').join(',')}`);
  }
  result.checks.allSelectedFilesPass = result.files.every(f => f.pass);
  result.checks.originalFilesUnchanged = (await Promise.all(result.files.map(async f => await hash(f.source) === f.sha256))).every(Boolean);
  result.checks.noRendererErrors = result.consoleErrors.length === 0;
  await persist();
  assert.ok(Object.values(result.checks).every(Boolean), 'See per-file failures in playback-corpus/report.json');
} finally { await app?.close(); await persist(); }
console.log(JSON.stringify({ files: result.files.length, passages: result.files.reduce((n, f) => n + f.passages.length, 0), checks: result.checks }));
