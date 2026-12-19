import { _electron as electron } from 'playwright';
import { createRequire } from 'node:module';
import { mkdir, mkdtemp, readdir, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';
import { expectDraftConsent } from './draft-check.mjs';

const root = process.cwd(), corpus = 'D:\\yingyong\\吉他';
const output = path.join(root, 'test-results/audit');
await mkdir(output, { recursive: true });
const run = await mkdtemp(path.join(output, 'desktop-'));
const names = await readdir(corpus);
const packaged = process.env.GUITAR_TEST_PACKAGE === '1';
const env = { ...process.env, GUITAR_DATA_DIR: path.join(run, 'settings'), GUITAR_LIBRARY_DIR: path.join(run, 'library') };
if (packaged) env.GUITAR_PYTHON = 'Z:\\missing-python\\python.exe';
delete env.ELECTRON_RUN_AS_NODE; delete env.GUITAR_DEV_URL;
const hash = async file => crypto.createHash('sha256').update(await readFile(file)).digest('hex');
const results = { packaged, imported: [], checks: {}, consoleErrors: [] };
let app, page;
async function importPdf(key) {
  const source = path.join(corpus, names.find(n => n.includes(key) && n.endsWith('.pdf')));
  const before = await hash(source);
  await app.evaluate(({ dialog }, source) => { dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [source] }); }, source);
  await page.getByRole('button', { name: /导入.*乐谱/ }).first().click();
  await page.getByRole('heading', { name: path.basename(source, '.pdf'), exact: true }).waitFor({ timeout: 120000 });
  const document = JSON.parse(await readFile(path.join(run, 'library', `${before}.json`), 'utf8'));
  assert.equal(before, await hash(source));
  results.imported.push({ name: path.basename(source), pages: document.pages.length, measures: document.measures.length, sourceUnchanged: true });
  return { source, document };
}
async function range(start, end) {
  for (const [name, value] of [['练习起点', start], ['练习终点', end]]) {
    const input = page.getByRole('spinbutton', { name, exact: true });
    await input.fill(String(value)); await input.blur();
  }
}
async function ready() { await page.waitForFunction(() => !document.querySelector('[aria-label="播放"]')?.disabled, null, { timeout: 30000 }); }
async function audible() {
  for (let i = 0; i < 25; i++) {
    if (await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.isCurrentlyAudible())) return;
    await page.waitForTimeout(150);
  }
  throw new Error('No active audio output');
}
async function structure() {
  const detail = page.locator('.measure-editor details').nth(1);
  if (await detail.getAttribute('open') === null) await page.getByText('速度 / 反复 / 跳转', { exact: true }).click();
}
try {
  app = await electron.launch({ executablePath: packaged ? path.join(root, 'release/弦间/弦间.exe') : createRequire(import.meta.url)('electron'), args: packaged ? [] : [root], env, timeout: 30000 });
  page = await app.firstWindow();
  page.on('pageerror', e => results.consoleErrors.push(e.stack || e.message));
  page.on('console', e => { if (e.type() === 'error') results.consoleErrors.push(e.text()); });
  await page.getByRole('heading', { name: /让陌生的谱子/ }).waitFor();
  await importPdf('Sacred');
  await range(1, 3); await ready();
  await page.getByRole('button', { name: '播放', exact: true }).click(); await audible();
  await page.waitForFunction(() => document.querySelector('.note-highlight'));
  results.checks.sacredRecognizedChordsPlay = true;
  await page.getByRole('button', { name: '停止', exact: true }).click();
  await importPdf('House');
  const last = page.locator('[data-page="0"] .measure-overlay').last();
  const next = page.locator('[data-page="1"] .measure-overlay').first();
  const a = Number(await last.getAttribute('data-measure')), b = Number(await next.getAttribute('data-measure'));
  await last.click(); await next.click({ modifiers: ['Shift'] });
  assert.equal(await page.getByRole('spinbutton', { name: '练习起点', exact: true }).inputValue(), String(a + 1));
  assert.equal(await page.getByRole('spinbutton', { name: '练习终点', exact: true }).inputValue(), String(b + 1));
  assert.equal(await page.locator('.measure-overlay.selected').count(), b - a + 1);
  results.checks.crossPageShiftSelection = true;
  await range(1, 2); await ready();
  assert.equal(await page.locator('.transport-position small').innerText(), '00:00 / 00:03');
  await page.getByRole('button', { name: '播放', exact: true }).click(); await audible();
  results.checks.houseIndependentRecognitionPlays = true;
  await page.getByRole('button', { name: '停止', exact: true }).click();
  await importPdf('Sincerely');
  await page.getByRole('button', { name: '确认设置', exact: true }).click();
  await range(7, 8);
  await ready();
  await page.locator('.practice-panel .section-capos').filter({ hasText: '第 8 小节' }).waitFor();
  await range(8, 9); await ready();
  await page.getByRole('button', { name: '播放', exact: true }).click(); await audible();
  results.checks.capoChangePlaysAcrossPassages = true;
  await page.getByRole('button', { name: '停止', exact: true }).click();
  await importPdf('老人');
  await page.getByRole('button', { name: '确认设置', exact: true }).click();
  assert.equal(await page.locator('[data-page="0"] .measure-overlay').count(), 15);
  assert.equal(await page.locator('.measure-overlay:not(.review)').count(), 0);
  await page.locator('[data-measure="0"]').click();
  if (await page.locator('.measure-editor details').first().getAttribute('open') === null) await page.getByText('核对 / 修改音符', { exact: true }).click();
  const text = page.getByRole('textbox', { name: '小节音符校正', exact: true });
  const notes = await text.inputValue();
  assert.equal(notes.split('\n').length, 8); assert.match(notes, /3:11/);
  // The original row has a PM continuation; confirm it explicitly, preserving
  // the automatically recovered notes, rather than entering a substitute tune.
  await text.fill(notes.split('\n').map(line => `${line} PM`).join('\n'));
  await page.getByRole('button', { name: '应用并确认这一小节', exact: true }).click();
  await ready(); await page.getByRole('button', { name: '播放', exact: true }).click(); await audible();
  results.checks.denseStaffRecoveredAndConfirmed = true;
  await page.getByRole('button', { name: '停止', exact: true }).click();
  for (const key of ['拼凑', '撒野']) {
    await importPdf(key);
    await page.getByRole('button', { name: '关闭设置', exact: true }).click();
    assert.equal(await page.locator('.measure-overlay:not(.review)').count(), 0);
    await expectDraftConsent(page);
  }
  results.checks.complexDraftsRequireDraftConsent = true;
  await importPdf('诀别');
  const tuning = await page.locator('.tuning-grid input').evaluateAll(inputs => inputs.map(i => Number(i.value)));
  assert.deepEqual(tuning, [62, 60, 55, 48, 40, 33]);
  await page.getByRole('button', { name: '关闭设置', exact: true }).click();
  await expectDraftConsent(page);
  results.checks.specialTuningRecoveredAndGated = true;
  const refrain = await importPdf('Refrain');
  await range(2, 2); await structure();
  // A tempo-change fixture in the isolated library tests the two speed modes.
  // The recognized notes are unchanged; the source PDF remains read-only.
  await page.getByRole('spinbutton', { name: '段落 BPM', exact: true }).fill('120');
  await page.getByRole('button', { name: '保存小节结构', exact: true }).click();
  await range(1, 1); await range(2, 2);
  await range(1, 2); await ready();
  assert.equal(await page.locator('.transport-position small').innerText(), '00:00 / 00:05');
  results.checks.latestSelectionOwnsPlaybackData = true;
  await page.getByRole('button', { name: '50%', exact: true }).click();
  await page.getByRole('button', { name: '循环播放', exact: true }).click();
  const started = performance.now();
  await page.getByRole('button', { name: '播放', exact: true }).click();
  await page.waitForFunction(() => document.querySelector('.measure-overlay.playing')?.dataset.measure === '1', null, { timeout: 10000 });
  const elapsed = performance.now() - started;
  // Four quarter beats at 39 BPM should take 6.15 s, rather than the >25 s
  // observed with the failing output. Allow startup/device scheduling margin.
  assert.ok(elapsed > 5000 && elapsed < 9000, `Half-speed first bar took ${elapsed} ms`);
  results.checks.audioClockTracksWallTime = { elapsedMs: Math.round(elapsed), expectedMs: 8 * 60000 / refrain.document.bpm };
  assert.equal(await page.getByRole('spinbutton', { name: '播放 BPM', exact: true }).inputValue(), '60');
  await page.getByRole('spinbutton', { name: '播放 BPM', exact: true }).fill('75');
  await page.getByRole('spinbutton', { name: '播放 BPM', exact: true }).blur();
  await page.getByRole('button', { name: '暂停', exact: true }).waitFor({ timeout: 30000 });
  await page.waitForFunction(() => document.querySelector('.measure-overlay.playing')?.dataset.measure === '1', null, { timeout: 10000 });
  await page.waitForFunction(() => document.querySelector('.measure-overlay.playing')?.dataset.measure === '0', null, { timeout: 10000 });
  assert.equal(await page.getByRole('spinbutton', { name: '播放 BPM', exact: true }).inputValue(), '75');
  await page.getByRole('button', { name: '暂停', exact: true }).click();
  const paused = await page.locator('.transport-position small').innerText();
  await page.waitForTimeout(800); assert.equal(await page.locator('.transport-position small').innerText(), paused);
  await page.getByRole('button', { name: '播放', exact: true }).click(); await audible();
  results.checks.tempoChangeFixedBpmDuringLoopAndPauseResume = true;
  await page.getByRole('button', { name: '停止', exact: true }).click();
  await range(2, 2); await structure();
  await app.evaluate(({ ipcMain }) => {
    const original = ipcMain._invokeHandlers.get('library:save');
    ipcMain.removeHandler('library:save');
    ipcMain.handle('library:save', async (event, ...args) => { await new Promise(r => setTimeout(r, 900)); return original(event, ...args); });
  });
  await page.getByRole('button', { name: '保存校正', exact: true }).click();
  await page.getByRole('button', { name: '保存中', exact: true }).waitFor();
  await page.getByRole('spinbutton', { name: '段落 BPM', exact: true }).fill('110');
  await page.getByRole('button', { name: '保存小节结构', exact: true }).click();
  const closed = page.waitForEvent('close');
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close());
  await closed;
  const saved = JSON.parse(await readFile(path.join(run, 'library', `${refrain.document.id}.json`), 'utf8'));
  assert.equal(saved.measures[1].tempo, 110);
  results.checks.closeDuringSaveIncludesLatestEdit = true;
  assert.deepEqual(results.consoleErrors, []);
  await writeFile(path.join(output, packaged ? 'desktop-package.json' : 'desktop.json'), JSON.stringify(results, null, 2));
  console.log(JSON.stringify(results, null, 2));
} catch (e) {
  await writeFile(path.join(run, 'failure.json'), JSON.stringify({ ...results, failure: e.message }, null, 2));
  if (page && !page.isClosed()) await page.screenshot({ path: path.join(output, 'desktop-failure.png') }).catch(() => {});
  console.error(e.message); throw e;
} finally { if (app) await app.close(); }
