import { packagedWorkerHash } from './desktop-provenance.mjs';
import { expandDesktopControls } from './desktop-panels.mjs';
import { _electron as electron } from 'playwright';
import { createRequire } from 'node:module';
import { mkdir, mkdtemp, readFile, writeFile, readdir } from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';
import { expectDraftConsent } from './draft-check.mjs';

const root = process.cwd(), output = path.join(root, 'test-results');
const packaged = process.env.GUITAR_TEST_PACKAGE === '1';
await mkdir(output, { recursive: true });
const run = await mkdtemp(path.join(output, 'gaps-desktop-'));
const corpus = 'D:\\yingyong\\吉他', names = await readdir(corpus);
const sourceFor = key => path.join(corpus, names.find(n => n.includes(key) && n.endsWith('.pdf')));
const data = process.env.GUITAR_TEST_LIBRARY || path.join(run, 'library');
const env = { ...process.env, GUITAR_DATA_DIR: path.join(run, 'settings'), GUITAR_LIBRARY_DIR: data };
if (packaged) env.GUITAR_PYTHON = 'Z:\\missing-python\\python.exe';
delete env.ELECTRON_RUN_AS_NODE; delete env.GUITAR_DEV_URL;
const result = { packaged, version: JSON.parse(await readFile(path.join(root, 'package.json'), 'utf8')).version, checks: {}, sources: [], consoleErrors: [] };
const hash = async file => crypto.createHash('sha256').update(await readFile(file)).digest('hex');
if (packaged) result.frontendSha256 = await hash(path.join(root, 'release/弦间/resources/app/dist/index.html'));
if (packaged) result.workerSha256 = await packagedWorkerHash();
let app, page;
const settings = () => page.getByRole('dialog', { name: '乐谱设置', exact: true });
const ready = () => page.waitForFunction(() => {
  const play = document.querySelector('[aria-label="播放"]');
  return play && !play.disabled;
}, null, { timeout: 30000 });
async function importScore(source) {
  const id = await hash(source);
  await app.evaluate(({ dialog }, source) => { dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [source] }); }, source);
  await page.getByRole('button', { name: '导入 PDF 乐谱', exact: true }).click();
  await page.getByRole('heading', { name: path.basename(source, '.pdf'), exact: true }).waitFor({ timeout: 180000 });
  assert.equal(await hash(source), id);
  result.sources.push({ source, sha256: id, sourceUnchanged: true });
  console.log(`已导入验证：${path.basename(source)}`);
  return { id, document: JSON.parse(await readFile(path.join(data, `${id}.json`), 'utf8')) };
}
async function range(bar) {
  for (const name of ['练习终点', '练习起点', '练习终点']) {
    const input = page.getByRole('spinbutton', { name, exact: true });
    await input.fill(String(bar)); await input.blur();
  }
  await page.locator(`[data-measure="${bar - 1}"]`).click();
}
async function playBar(bar) {
  await range(bar); await ready();
  await page.getByRole('button', { name: '播放', exact: true }).click();
  await page.waitForFunction(index => document.querySelector('.measure-overlay.playing')?.getAttribute('data-measure') === String(index), bar - 1);
  let audible = false;
  for (let attempt = 0; attempt < 15 && !audible; attempt++) {
    audible = await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.isCurrentlyAudible());
    if (!audible) await page.waitForTimeout(100);
  }
  assert.equal(audible, true);
  await page.getByRole('button', { name: '停止', exact: true }).click();
}
try {
  app = await electron.launch({ executablePath: packaged ? path.join(root, 'release/弦间/弦间.exe') : createRequire(import.meta.url)('electron'), args: packaged ? [] : [root], env, timeout: 30000 });
  page = await app.firstWindow(); await expandDesktopControls(page);
  page.on('pageerror', error => result.consoleErrors.push(error.message));
  page.on('console', entry => { if (entry.type() === 'error') result.consoleErrors.push(entry.text()); });
  await page.locator('.version').waitFor();
  assert.equal(await page.locator('.version').innerText(), result.version);
  if (packaged) assert.equal(await app.evaluate(({ app }) => app.isPackaged), true);

  const refrain = await importScore(sourceFor('Refrain'));
  for (const bar of [9, 17, 45]) {
    const measure = refrain.document.measures[bar - 1];
    assert.equal(measure.status, 'ready');
    assert.ok(measure.beats[0].notes.some(n => n.string === 3 && n.fret === 2 && n.tie));
    assert.equal(measure.unresolved.length, 0);
  }
  result.checks.actualCrossStaffAndPageTies = true;
  await playBar(9);
  result.checks.crossStaffDestinationAlonePlaysAndHighlights = true;
  await playBar(45);
  assert.equal(refrain.document.measures[44].page, 3);
  result.checks.crossPageDestinationAlonePlaysAndHighlights = true;
  await page.screenshot({ path: path.join(output, 'gaps-cross-page.png') });

  const amnesia = await importScore(sourceFor('Amnesia'));
  await settings().waitFor();
  assert.equal(amnesia.document.capo, 1);
  assert.match(await settings().innerText(), /罗马数字或相似字母/);
  await page.screenshot({ path: path.join(output, 'gaps-settings.png') });
  await settings().getByRole('button', { name: '确认设置', exact: true }).click();
  result.checks.romanCapoSuggestionRequiresConfirmation = true;
  await range(1);
  const draft = amnesia.document.measures[0];
  assert.equal(draft.status, 'review'); assert.equal(draft.confirmed, false);
  assert.ok(draft.scaleCheck.scales.length >= 2);
  assert.equal(draft.scaleCheck.agreement, false);
  assert.ok(draft.scaleCheck.alternatives.length >= 2);
  await expectDraftConsent(page);
  assert.match(await page.getByLabel('清晰度核对', { exact: true }).innerText(), /存在分歧/);
  const candidates = page.locator('.measure-editor details').filter({ has: page.locator('summary', { hasText: '核对候选差异' }) });
  await candidates.locator('summary').click();
  assert.match(await candidates.innerText(), /人工泛音触点12/);
  assert.match(await candidates.innerText(), /人工泛音触点14/);
  await page.screenshot({ path: path.join(output, 'gaps-candidates.png') });
  result.checks.actualHarmonicCandidatesVisibleAndReviewRetained = true;

  const notes = page.locator('.measure-editor details').first();
  if (await notes.getAttribute('open') === null) await notes.locator('summary').click();
  assert.match(await page.getByRole('textbox', { name: '小节音符校正', exact: true }).inputValue(), /1:2@A12/);
  await page.getByRole('button', { name: '应用并确认这一小节', exact: true }).click();
  await ready();
  const save = page.getByRole('button', { name: '保存校正', exact: true });
  if (await save.isEnabled()) await save.click();
  await page.waitForFunction(() => !document.querySelector('.unsaved'));
  const stored = JSON.parse(await readFile(path.join(data, `${amnesia.id}.json`), 'utf8'));
  assert.equal(stored.measures[0].confirmed, true);
  assert.equal(stored.measures[0].scaleCheck, undefined);
  assert.deepEqual(stored.measures[0].unresolved, []);
  result.checks.manualConfirmationClearsScaleConflictAndPersists = true;
  await playBar(1);
  result.checks.confirmedImageDraftProducesAudio = true;
  const rejected = await page.evaluate(async id => {
    const { document } = await window.guitar.open(id);
    try { await window.guitar.rerecognize(document, [document.measures[0].id], 'optical'); return ''; }
    catch (error) { return error.message; }
  }, amnesia.id);
  assert.match(rejected, /已确认校正会保留/);
  assert.equal((await readFile(path.join(data, `${amnesia.id}.json`), 'utf8')), JSON.stringify(stored));
  result.checks.rerecognitionPreservesConfirmedEdits = true;

  const silence = await importScore(sourceFor('Call+of+Silence'));
  await settings().waitFor();
  assert.equal(silence.document.capo, 2);
  await settings().getByRole('button', { name: '确认设置', exact: true }).click();
  await range(2);
  assert.equal(silence.document.bpm, 70);
  assert.ok(silence.document.measures[1].beats.some(b => b.grace && b.duration === 0));
  await expectDraftConsent(page, { estimated: false });
  result.checks.actualGraceAndTempoRecoveredWithoutAutoConfirming = true;
  for (const source of result.sources) assert.equal(await hash(source.source), source.sha256);
  assert.deepEqual(result.consoleErrors, []);
} catch (error) {
  result.failure = error.message;
  await page?.screenshot({ path: path.join(output, 'gaps-failure.png') }).catch(() => {});
  throw error;
} finally {
  await writeFile(path.join(output, packaged ? 'gaps-package.json' : 'gaps-desktop.json'), JSON.stringify(result, null, 2));
  await app?.close();
}
console.log(JSON.stringify(result, null, 2));
