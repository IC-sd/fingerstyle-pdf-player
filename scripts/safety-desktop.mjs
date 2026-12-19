// Real packaged UI/storage regressions. Only recognition latency/reply is injected.
import { _electron as electron } from 'playwright';
import { mkdir, mkdtemp, readFile, writeFile } from 'node:fs/promises';
import { spawn } from 'node:child_process';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';
import { expandDesktopControls } from './desktop-panels.mjs';

const root = process.cwd(), output = path.join(root, 'test-results/safety-update');
assert.equal(process.env.GUITAR_TEST_PACKAGE, '1', 'Safety regression must explicitly target the packaged app');
const appRoot = path.join(root, 'release/弦间/resources/app');
await mkdir(output, { recursive: true });
const run = await mkdtemp(path.join(output, 'desktop-')), library = path.join(run, 'library');
await mkdir(library);
const hash = async file => crypto.createHash('sha256').update(await readFile(file)).digest('hex');
const version = JSON.parse(await readFile(path.join(root, 'package.json'), 'utf8')).version;
assert.equal(JSON.parse(await readFile(path.join(appRoot, 'package.json'), 'utf8')).version, version);
assert.equal(await hash(path.join(appRoot, 'dist/index.html')), await hash(path.join(root, 'dist/index.html')),
  'Packaged frontend must match the current build');
assert.equal(await hash(path.join(appRoot, 'backend/recognizer/recognizer.exe')),
  await hash(path.join(root, '.cache/frozen/recognizer/recognizer.exe')), 'Packaged worker must match the frozen build');
const result = {
  version, packaged: true, runDirectory: run, startedAt: new Date().toISOString(),
  method: 'Real packaged UI, isolated library, real saves and process lock; delayed recognition replies injected through IPC',
  frontendSha256: await hash(path.join(appRoot, 'dist/index.html')),
  workerSha256: await hash(path.join(appRoot, 'backend/recognizer/recognizer.exe')),
  soundfontSha256: await hash(path.join(appRoot, 'dist/soundfont/meta-steel-guitar.sf2')),
  checks: {}, details: {}, consoleErrors: [],
};
// Seed a known layout, rather than test recognition accuracy in a race test.
// The original PDF is only read, and every writable file is in this run folder.
const fixtureFile = path.join(root, 'test-results/playback-corpus/scores/score-25.json');
const fixture = JSON.parse(await readFile(fixtureFile, 'utf8'));
assert.ok(fixture.fileName.startsWith('晴天'));
const source = path.join('D:\\yingyong\\吉他', fixture.fileName);
result.sourceSha256 = await hash(source);
assert.equal(fixture.id, result.sourceSha256);
fixture.recognizer = 'safety-desktop-fixture';
fixture.settingsConfirmed = true;
fixture.storageRevision = 0;
delete fixture.history;
const file = path.join(library, `${fixture.id}.json`);
await writeFile(file, JSON.stringify(fixture));
await writeFile(path.join(library, `${fixture.id}.pdf`), await readFile(source));
const env = { ...process.env, GUITAR_DATA_DIR: path.join(run, 'settings'), GUITAR_LIBRARY_DIR: library };
delete env.ELECTRON_RUN_AS_NODE; delete env.GUITAR_DEV_URL;
const executablePath = path.join(root, 'release/弦间/弦间.exe');
let app, page;
const button = name => page.getByRole('button', { name, exact: true });
const stored = async () => JSON.parse(await readFile(file, 'utf8'));
const frets = measure => measure.beats.flatMap(beat => beat.notes.map(note => note.fret));
const loading = () => page.getByRole('dialog', { name: '正在识谱', exact: true });
async function save() {
  await button('保存校正').click();
  await page.waitForFunction(() => !document.querySelector('.unsaved'));
}
async function setRange(start, end) {
  for (const [label, value] of [['练习起点', start], ['练习终点', end]]) {
    const input = page.getByRole('spinbutton', { name: label, exact: true });
    await input.fill(String(value)); await input.blur();
  }
}
async function delayedRecognition() {
  await button('识别选区未确认小节').click();
  await loading().waitFor();
  await app.evaluate(() => {
    if (!globalThis.safetyPending) throw new Error('Missing pending recognition');
  });
}
async function resolveRecognition() {
  await app.evaluate(() => {
    const pending = globalThis.safetyPending;
    if (!pending) throw new Error('Missing recognition response');
    pending.resolve(pending.result); globalThis.safetyPending = undefined;
  });
  await loading().waitFor({ state: 'hidden' });
}
try {
  app = await electron.launch({ executablePath, env, timeout: 30000 });
  page = await app.firstWindow();
  page.on('pageerror', error => result.consoleErrors.push(error.message));
  page.on('console', entry => { if (entry.type() === 'error') result.consoleErrors.push(entry.text()); });
  await expandDesktopControls(page);
  await page.locator('.version').waitFor();
  assert.equal(await page.locator('.version').innerText(), version);
  await page.locator('.library-item').filter({ hasText: fixture.name }).click();
  await page.getByRole('heading', { name: fixture.name, exact: true }).waitFor();
  await page.locator('.app-shell.has-score').hover();
  await setRange(1, 1);
  const editorDetails = page.locator('.measure-editor details').first();
  if (await editorDetails.getAttribute('open') === null) await editorDetails.locator('summary').click();
  const editor = page.getByRole('textbox', { name: '小节音符校正', exact: true });
  const manualText = '4 1:7\n4 1:5\n4 1:3\n4 1:0';
  await editor.fill(manualText);
  await button('应用并确认这一小节').click();
  await save();
  const manual = await stored();
  assert.equal(manual.measures[0].confirmed, true);
  assert.deepEqual(frets(manual.measures[0]), [7, 5, 3, 0]);
  assert.equal(manual.history.entries.length, 1);
  assert.equal(manual.storageRevision, 1);

  await app.evaluate(({ ipcMain }) => {
    ipcMain.removeHandler('library:rerecognize');
    ipcMain.handle('library:rerecognize', (_event, document, ids) => new Promise(resolve => {
      const result = JSON.parse(JSON.stringify(document));
      // A stale whole-document response deliberately changes fields the UI
      // must preserve, as well as selected and unselected measure candidates.
      result.bpm = 33; result.capo = 9; result.settingsConfirmed = false;
      result.history = { head: null, entries: [] }; result.storageRevision = 9999;
      for (let index = 0; index < 3; index++) {
        const measure = result.measures[index];
        measure.confirmed = false; measure.status = 'ready'; measure.issues = []; measure.unresolved = [];
        delete measure.voices;
        measure.beats = Array.from({ length: 4 }, (_, beat) => ({
          offset: beat, duration: 1, denominator: 4, dotted: false,
          notes: [{ string: 1, fret: 9 + index, bbox: measure.bbox }],
          x: measure.bbox[0] + beat, hammerToNext: false,
        }));
      }
      globalThis.safetyPending = { resolve, result, ids };
    }));
  });

  // Confirmed bar 1 remains in the selected range, and bar 3 remains outside.
  await setRange(1, 2);
  await delayedRecognition();
  assert.deepEqual(await app.evaluate(() => globalThis.safetyPending.ids),
    manual.measures.slice(0, 2).map(measure => measure.id));
  const focus = [];
  for (let index = 0; index < 30; index++) {
    await page.keyboard.press(index % 3 === 0 ? 'Shift+Tab' : 'Tab');
    const state = await page.evaluate(() => {
      const active = document.activeElement;
      return { tag: active?.tagName, label: active?.getAttribute('aria-label'),
        text: active?.textContent?.trim().slice(0, 40),
        underlay: Boolean(active?.closest('main.workspace, aside.sidebar')),
        inDialog: Boolean(active?.closest('[role="dialog"][aria-label="正在识谱"]')) };
    });
    focus.push(state);
    assert.equal(state.underlay, false, 'Tab must not enter the disabled workspace');
    assert.equal(state.inDialog, true, 'Tab and Shift+Tab must remain inside the active dialog');
  }
  await page.keyboard.press('Control+Z');
  const inert = await page.evaluate(() => ({
    workspace: document.querySelector('main.workspace').inert,
    sidebar: document.querySelector('aside.sidebar').inert,
  }));
  assert.deepEqual(inert, { workspace: true, sidebar: true });
  assert.equal(await page.locator('.unsaved').count(), 0, 'Ctrl+Z must not edit the score while a dialog is active');
  assert.deepEqual(await stored(), manual, 'Modal key traversal must not persist changes');
  result.details.focusTraversal = focus;
  result.details.modalGuard = { ...inert, undoCreatedDirtyEdit: false };
  result.checks.modalFocusIsolation = true;

  await loading().getByRole('button', { name: '取消识谱', exact: true }).click();
  await resolveRecognition();
  assert.equal(await page.locator('.unsaved').count(), 0);
  assert.deepEqual(await stored(), manual);
  await setRange(1, 1);
  assert.equal(await editor.inputValue(), manualText);
  result.checks.cancelDiscardsStaleRecognition = true;

  await setRange(1, 2);
  await delayedRecognition(); await resolveRecognition();
  await save();
  const merged = await stored();
  assert.deepEqual(merged.measures[0], manual.measures[0]);
  assert.deepEqual(frets(merged.measures[1]), [10, 10, 10, 10]);
  assert.deepEqual(merged.measures.slice(2), manual.measures.slice(2));
  assert.equal(merged.bpm, manual.bpm); assert.equal(merged.capo, manual.capo);
  assert.equal(merged.settingsConfirmed, true);
  assert.deepEqual(merged.tuning, manual.tuning);
  assert.deepEqual(merged.history.entries.slice(0, manual.history.entries.length), manual.history.entries);
  assert.equal(merged.history.entries.length, manual.history.entries.length + 1);
  assert.equal(merged.history.entries.at(-1).label, '重新识别选区');
  assert.equal(merged.storageRevision, 2);
  result.details.revisions = { afterManual: manual.storageRevision, afterMerge: merged.storageRevision,
    historyEntries: merged.history.entries.length };
  result.checks.selectionMergePreservesCorrections = true;

  const cas = await page.evaluate(async id => {
    const first = (await window.guitar.open(id)).document;
    const stale = (await window.guitar.open(id)).document;
    first.capo = 2;
    const saved = await window.guitar.save(first);
    stale.bpm = 51;
    let rejected = false, message = '';
    try { await window.guitar.save(stale); } catch (error) { rejected = true; message = error.message; }
    return { rejected, message, originalBpm: first.bpm, saved, after: (await window.guitar.open(id)).document };
  }, fixture.id);
  assert.equal(cas.rejected, true);
  assert.match(cas.message, /其他|更新|冲突|修订/);
  assert.equal(cas.after.capo, 2); assert.equal(cas.after.bpm, cas.originalBpm);
  assert.equal(cas.after.storageRevision, 3);
  assert.deepEqual(cas.after.history, merged.history);
  result.details.staleSave = { rejected: cas.rejected, message: cas.message, revision: cas.after.storageRevision };
  result.checks.staleSaveRejected = true;

  await app.evaluate(({ BrowserWindow, app }) => {
    const window = BrowserWindow.getAllWindows()[0]; window.minimize();
    globalThis.safetySecondInstance = 0;
    app.on('second-instance', () => globalThis.safetySecondInstance++);
  });
  await page.waitForTimeout(200);
  const second = spawn(executablePath, [], { env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
  let secondOutput = '';
  second.stdout.on('data', chunk => { secondOutput += chunk.toString(); });
  second.stderr.on('data', chunk => { secondOutput += chunk.toString(); });
  const secondExit = await new Promise((resolve, reject) => {
    const timeout = setTimeout(() => { second.kill(); reject(new Error('Second instance did not exit within 15 seconds')); }, 15000);
    second.once('error', error => { clearTimeout(timeout); reject(error); });
    second.once('exit', (code, signal) => { clearTimeout(timeout); resolve({ code, signal }); });
  });
  assert.equal(secondExit.code, 0);
  let activation;
  for (let attempt = 0; attempt < 40; attempt++) {
    activation = await app.evaluate(({ BrowserWindow }) => {
      const windows = BrowserWindow.getAllWindows(), window = windows[0];
      return { count: windows.length, events: globalThis.safetySecondInstance,
        visible: window.isVisible(), minimized: window.isMinimized(), focused: window.isFocused() };
    });
    if (activation.events > 0 && activation.focused && !activation.minimized) break;
    await page.waitForTimeout(100);
  }
  assert.deepEqual(activation, { count: 1, events: 1, visible: true, minimized: false, focused: true });
  result.details.singleInstance = { ...secondExit, activation, output: secondOutput.slice(-2000) };
  result.checks.singleInstanceActivation = true;
  assert.deepEqual(result.consoleErrors, []);
  await page.screenshot({ path: path.join(output, 'desktop.png') });
} catch (error) {
  result.failure = error.stack; process.exitCode = 1;
  await page?.screenshot({ path: path.join(output, 'desktop-failure.png') }).catch(() => {});
} finally {
  await app?.close();
  result.sourceUnchanged = await hash(source) === result.sourceSha256;
  if (!result.sourceUnchanged) { result.failure ||= 'Source PDF changed'; process.exitCode = 1; }
  result.finishedAt = new Date().toISOString();
  await writeFile(path.join(output, 'desktop.json'), JSON.stringify(result, null, 2));
}
console.log(JSON.stringify({ checks: result.checks, sourceUnchanged: result.sourceUnchanged,
  consoleErrors: result.consoleErrors, failure: result.failure }, null, 2));
