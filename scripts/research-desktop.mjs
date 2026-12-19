import { packagedWorkerHash } from './desktop-provenance.mjs';
import { expandDesktopControls } from './desktop-panels.mjs';
import { _electron as electron } from 'playwright';
import { createRequire } from 'node:module';
import { mkdir, mkdtemp, readFile, writeFile, readdir } from 'node:fs/promises';
import path from 'node:path';
import { homedir } from 'node:os';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';
import { expectDraftConsent } from './draft-check.mjs';

const root = process.cwd(), output = path.join(root, 'test-results');
const packaged = process.env.GUITAR_TEST_PACKAGE === '1';
await mkdir(output, { recursive: true });
const run = await mkdtemp(path.join(output, 'research-desktop-'));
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
async function launch() {
  app = await electron.launch({ executablePath: packaged ? path.join(root, 'release/弦间/弦间.exe') : createRequire(import.meta.url)('electron'), args: packaged ? [] : [root], env, timeout: 30000 });
  page = await app.firstWindow(); await expandDesktopControls(page);
  page.on('pageerror', e => result.consoleErrors.push(e.message));
  page.on('console', e => { if (e.type() === 'error') result.consoleErrors.push(e.text()); });
  await page.locator('.version').waitFor();
  assert.equal(await page.locator('.version').innerText(), result.version);
}
const ready = () => page.waitForFunction(() => {
  const play = document.querySelector('[aria-label="播放"]');
  return play && !play.disabled;
}, null, { timeout: 30000 });
async function importScore(source) {
  const id = await hash(source);
  await app.evaluate(({ dialog }, source) => { dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [source] }); }, source);
  await page.getByRole('button', { name: '导入 PDF 乐谱', exact: true }).click();
  await page.getByRole('heading', { name: path.basename(source, '.pdf'), exact: true }).waitFor({ timeout: 120000 });
  assert.equal(await hash(source), id);
  result.sources.push({ source, sha256: id, sourceUnchanged: true });
  return { id, document: JSON.parse(await readFile(path.join(data, `${id}.json`), 'utf8')) };
}
async function save() {
  const button = page.getByRole('button', { name: '保存校正', exact: true });
  if (await button.isEnabled()) await button.click();
  await page.waitForFunction(() => !document.querySelector('.unsaved'));
}
async function selectFirst() {
  for (const name of ['练习起点', '练习终点']) {
    const input = page.getByRole('spinbutton', { name, exact: true });
    await input.fill('1'); await input.blur();
  }
}
try {
  await launch();
  const qing = await importScore(sourceFor('晴天'));
  await ready();
  await page.locator('[data-measure="0"]').click();
  assert.match(await page.getByLabel('识别依据', { exact: true }).innerText(), /音符 · 原谱标记/);
  result.checks.vectorEvidenceVisible = true;

  const special = await importScore(sourceFor('诀别书'));
  assert.deepEqual(special.document.tuning, [62, 60, 55, 48, 40, 33]);
  assert.equal(special.document.settingsConfirmed, false);
  const settings = () => page.getByRole('dialog', { name: '乐谱设置', exact: true });
  await settings().waitFor();
  assert.match(await settings().getByLabel('乐谱设置依据').innerText(), /调弦 · 推测待核对/);
  assert.deepEqual(await settings().locator('.tuning-grid input').evaluateAll(inputs => inputs.map(i => Number(i.value))), special.document.tuning);
  await page.screenshot({ path: path.join(output, 'research-tuning.png') });
  await settings().getByRole('button', { name: '确认设置', exact: true }).click();
  result.checks.specialTuningNeedsConfirmation = true;

  await page.locator('.library-item').filter({ hasText: '晴天' }).click();
  await ready();
  await page.getByRole('button', { name: '调弦与乐谱设置', exact: true }).click();
  await settings().locator('.tuning-grid input').nth(5).fill('35');
  await settings().locator('.tuning-grid input').nth(5).blur();
  assert.match(await settings().getByLabel('乐谱设置依据').innerText(), /调弦 · 人工校正/);
  await settings().getByRole('button', { name: '确认设置', exact: true }).click();
  await ready(); await save();
  result.checks.manualTuningEvidenceSaved = true;

  // Seed one ambiguous OCR result into the isolated library. The four correct
  // beat durations and confirmed flag must not bypass an unresolved digit.
  await page.evaluate(async id => {
    const { document: score } = await window.guitar.open(id);
    const measure = score.measures[0];
    measure.confirmed = true; measure.status = 'ready';
    measure.unresolved = [{ raw: '30', bbox: measure.beats[0].notes[0].bbox, string: 4, detail: '数字超界或粘连，请核对' }];
    measure.issues = ['数字 30 超界或粘连，请核对'];
    measure.evidence.pitch = { state: 'inferred', detail: '存在歧义数字' };
    await window.guitar.save(score);
  }, qing.id);
  await page.reload();
  await page.locator('.library-item').filter({ hasText: '晴天' }).click();
  await page.getByRole('heading', { name: qing.document.name, exact: true }).waitFor();
  await selectFirst(); await page.locator('[data-measure="0"]').click();
  await expectDraftConsent(page);
  assert.match(await page.getByLabel('识别依据', { exact: true }).innerText(), /「30」/);
  assert.equal(await page.evaluate(async id => (await window.guitar.list()).find(item => item.id === id).ready, qing.id), qing.document.measures.filter(m => m.status === 'ready' || m.confirmed).length - 1);
  result.checks.libraryCountExcludesAmbiguity = true;
  await page.screenshot({ path: path.join(output, 'research-unresolved.png') });
  result.checks.unresolvedDigitsRemainVisibleDuringPlayback = true;
  const editor = page.locator('.measure-editor details').first();
  if (await editor.getAttribute('open') === null) await editor.locator('summary').click();
  await page.getByRole('button', { name: '应用并确认这一小节', exact: true }).click();
  await ready(); await save();
  assert.match(await page.getByLabel('识别依据', { exact: true }).innerText(), /音符 · 人工校正/);
  result.checks.correctionClearsUncertainty = true;

  await app.close(); app = undefined;
  await launch(); await page.locator('.library-item').filter({ hasText: '晴天' }).click();
  await selectFirst(); await ready();
  const stored = JSON.parse(await readFile(path.join(data, `${qing.id}.json`), 'utf8'));
  assert.deepEqual(stored.measures[0].unresolved, []);
  assert.equal(stored.measures[0].evidence.pitch.state, 'manual');
  assert.equal(stored.settingsEvidence.tuning.state, 'manual');
  assert.equal(stored.settingsEvidence.tuning.checked, true);
  assert.equal(stored.tuning[5], 35);
  await page.getByRole('button', { name: '撤销修改', exact: true }).click();
  await expectDraftConsent(page);
  assert.match(await page.getByLabel('识别依据', { exact: true }).innerText(), /「30」/);
  await page.getByRole('button', { name: '重做修改', exact: true }).click(); await ready();
  result.checks.evidenceSurvivesRestartUndoRedo = true;

  const study = await importScore(path.join(homedir(), 'Desktop/识谱调音播放-研究资料-20261016/tab-pdf-research/samples/vector-frets-no-rhythm.pdf'));
  await settings().waitFor();
  await settings().getByRole('button', { name: '确认设置', exact: true }).click();
  await selectFirst(); await page.locator('[data-measure="0"]').click();
  assert.equal(study.document.measures[0].evidence.rhythm.state, 'missing');
  await expectDraftConsent(page, { estimated: true });
  assert.match(await page.getByLabel('识别依据', { exact: true }).innerText(), /节奏 · 信息不足/);
  result.checks.studyPdfMissingRhythmRequiresEstimatedDraftConsent = true;
  assert.deepEqual(result.consoleErrors, []);
  for (const source of result.sources) assert.equal(await hash(source.source), source.sha256);
} catch (error) {
  result.failure = error.stack;
  await page?.screenshot({ path: path.join(output, 'research-failure.png') }).catch(() => {});
  throw error;
} finally {
  await writeFile(path.join(output, packaged ? 'research-package.json' : 'research-desktop.json'), JSON.stringify(result, null, 2));
  await app?.close();
}
console.log(JSON.stringify(result, null, 2));
