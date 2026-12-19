import { packagedWorkerHash } from './desktop-provenance.mjs';
import { _electron as electron } from 'playwright';
import { mkdtemp, mkdir, readFile, writeFile, readdir, copyFile, rename, unlink } from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';
import { expandDesktopControls } from './desktop-panels.mjs';

const root = process.cwd(), output = path.join(root, 'test-results');
assert.equal(process.env.GUITAR_TEST_PACKAGE, '1', 'Storage filesystem regression must target the packaged app');
const userLibrary = path.join(process.env.APPDATA, '弦间', 'library');
const run = await mkdtemp(path.join(output, 'storage-desktop-'));
// This is deliberately on the affected profile filesystem, rather than D:.
const data = await mkdtemp(path.join(userLibrary, '.storage-validation-'));
const version = JSON.parse(await readFile(path.join(root, 'package.json'), 'utf8')).version;
const result = { version, packaged: true, validationDirectory: data, checks: {}, consoleErrors: [] };
const sourceFolder = 'D:\\yingyong\\吉他';
const source = path.join(sourceFolder, (await readdir(sourceFolder)).find(name => name.startsWith('晴天') && name.endsWith('.pdf')));
const hash = async file => crypto.createHash('sha256').update(await readFile(file)).digest('hex');
result.frontendSha256 = await hash(path.join(root, 'release/弦间/resources/app/dist/index.html'));
const before = await hash(source), file = path.join(data, `${before}.json`);
const env = { ...process.env, GUITAR_DATA_DIR: path.join(run, 'settings'), GUITAR_LIBRARY_DIR: data, GUITAR_PYTHON: 'Z:\\missing-python\\python.exe' };
delete env.ELECTRON_RUN_AS_NODE; delete env.GUITAR_DEV_URL;
result.workerSha256 = await packagedWorkerHash();
let app, page;
async function launch() {
  app = await electron.launch({ executablePath: path.join(root, 'release/弦间/弦间.exe'), env, timeout: 30000 });
  page = await app.firstWindow();
  await expandDesktopControls(page);
  page.on('pageerror', error => result.consoleErrors.push(error.message));
  page.on('console', entry => { if (entry.type() === 'error') result.consoleErrors.push(entry.text()); });
  await page.locator('.version').waitFor();
  assert.equal(await page.locator('.version').innerText(), version);
}
async function importScore(pdf, name) {
  await app.evaluate(({ dialog }, pdf) => { dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [pdf] }); }, pdf);
  await page.getByRole('button', { name: '导入 PDF 乐谱', exact: true }).click();
  await page.getByRole('heading', { name, exact: true }).waitFor({ timeout: 180000 });
  const id = await hash(pdf);
  await page.waitForFunction(id => document.querySelector('[data-canvas="0"]')?.dataset.renderedDocument === id, id, { timeout: 30000 });
}
async function save() {
  const button = page.getByRole('button', { name: '保存校正', exact: true });
  if (await button.isEnabled()) await button.click();
  await page.waitForFunction(() => !document.querySelector('.unsaved'));
}
const stored = async () => JSON.parse(await readFile(file, 'utf8'));
try {
  const probe = path.join(data, '.rename-probe');
  await writeFile(probe, 'probe');
  let renameError;
  try { await rename(probe, `${probe}.moved`); } catch (error) { renameError = error.code; }
  await Promise.all([unlink(probe).catch(() => {}), unlink(`${probe}.moved`).catch(() => {})]);
  assert.equal(renameError, 'EXDEV', 'This check must exercise the actual failing filesystem');
  result.checks.actualSameDirectoryExdev = true;

  await launch(); await importScore(source, path.basename(source, '.pdf'));
  const initial = await stored();
  assert.equal(initial.id, before);
  assert.ok(await readFile(`${file}.bak`, 'utf8'));
  result.checks.realPdfImportedOnAffectedFilesystem = true;
  await page.getByRole('button', { name: '调弦与乐谱设置', exact: true }).click();
  const settings = page.getByRole('dialog', { name: '乐谱设置', exact: true });
  await settings.locator('.settings-grid input').nth(1).fill('2');
  await settings.getByRole('button', { name: '确认设置', exact: true }).click();
  await page.getByRole('spinbutton', { name: '练习终点', exact: true }).fill('1');
  await page.getByRole('spinbutton', { name: '练习终点', exact: true }).blur();
  await page.locator('[data-measure="0"]').click();
  const editor = page.locator('.measure-editor details').first();
  if (await editor.getAttribute('open') === null) await editor.locator('summary').click();
  await page.getByRole('button', { name: '应用并确认这一小节', exact: true }).click();
  await save();
  const corrected = await stored();
  assert.equal(corrected.capo, 2); assert.equal(corrected.measures[0].confirmed, true);
  assert.ok(corrected.history.entries.length >= 2);
  await page.waitForFunction(() => document.querySelector('[aria-label="播放"]')?.disabled === false);
  await page.getByRole('button', { name: '循环播放', exact: true }).click();
  await page.getByRole('button', { name: '播放', exact: true }).click();
  await page.waitForFunction(() => document.querySelector('.measure-overlay.playing'));
  let audible = false;
  for (let i = 0; i < 20 && !audible; i++) {
    audible = await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.isCurrentlyAudible());
    if (!audible) await page.waitForTimeout(100);
  }
  assert.equal(audible, true);
  await page.getByRole('button', { name: '停止', exact: true }).click();
  result.checks.manualCorrectionSavedAndAudioPlays = true;

  await app.close(); app = undefined; await launch();
  await page.locator('.library-item').filter({ hasText: initial.name }).click();
  await page.getByRole('heading', { name: initial.name, exact: true }).waitFor();
  assert.deepEqual(await stored(), corrected);
  await page.getByRole('button', { name: '撤销修改', exact: true }).click();
  await page.getByRole('button', { name: '重做修改', exact: true }).click(); await save();
  assert.equal((await stored()).measures[0].confirmed, true);
  assert.equal((await stored()).capo, 2);
  result.checks.restartUndoRedoKeepsCorrections = true;
  // Make the backup match a known good saved state, then interrupt only this
  // test cache. No real user correction or source PDF is altered.
  await page.evaluate(async id => { const { document } = await window.guitar.open(id); document.storageRevision = (await window.guitar.save(document)).storageRevision; await window.guitar.save(document); }, before);
  const stable = await stored();
  const backup = JSON.parse(await readFile(`${file}.bak`, 'utf8'));
  // EXDEV preserves the previous saved revision. Here its score content is
  // identical, while its CAS token intentionally precedes the primary by one.
  const scoreContent = ({ storageRevision, ...score }) => score;
  assert.deepEqual(scoreContent(backup), scoreContent(stable));
  assert.equal(backup.storageRevision, stable.storageRevision - 1);
  await app.close(); app = undefined;
  await writeFile(file, '{interrupted-copy');
  await launch();
  await page.locator('.library-item').filter({ hasText: initial.name }).click();
  await page.getByRole('heading', { name: initial.name, exact: true }).waitFor();
  assert.deepEqual(await stored(), backup);
  result.recoveredRevision = { primaryBeforeDamage: stable.storageRevision, backupRestored: backup.storageRevision };
  const damaged = (await readdir(data)).find(name => name.startsWith(`${before}.json.corrupt-`));
  assert.equal(await readFile(path.join(data, damaged), 'utf8'), '{interrupted-copy');
  result.checks.interruptedCacheRecoveredWithDamagedBytesPreserved = true;

  const userId = 'cb2d6c08a1eafad77f3f699d5fba574992b70bcd8b5f8d46adfa99eae2fb584f';
  const userPdf = path.join(userLibrary, `${userId}.pdf`), userInitial = path.join(userLibrary, `${userId}.recognition.json`);
  const userHashes = [await hash(userPdf), await hash(userInitial)];
  await copyFile(userPdf, path.join(data, `${userId}.pdf`));
  const orphan = JSON.parse(await readFile(userInitial, 'utf8'));
  orphan.recoveryProbe = 'first-recognition-recovered-without-rerunning';
  await writeFile(path.join(data, `${userId}.recognition.json`), JSON.stringify(orphan));
  await importScore(userPdf, orphan.name);
  const recovered = JSON.parse(await readFile(path.join(data, `${userId}.json`), 'utf8'));
  assert.equal(recovered.recoveryProbe, orphan.recoveryProbe);
  assert.equal(recovered.measures.length, orphan.measures.length);
  assert.equal(await page.locator('[data-canvas="0"]').getAttribute('data-rendered-document'), userId);
  assert.equal(await page.getByRole('alert').count(), 0);
  result.checks.failedFirstImportRecoveredInPackagedApp = true;
  result.checks.switchedPdfCanvasBelongsToRecoveredScore = true;
  await page.screenshot({ path: path.join(output, 'storage-recovery.png') });
  assert.deepEqual([await hash(userPdf), await hash(userInitial)], userHashes);
  assert.equal(await hash(source), before);
  result.checks.originalPdfAndUserRecognitionUnchanged = true;
  assert.deepEqual(result.consoleErrors, []);
} catch (error) {
  result.failure = error.stack;
  await page?.screenshot({ path: path.join(output, 'storage-failure.png') }).catch(() => {});
  throw error;
} finally {
  await app?.close();
  await writeFile(path.join(output, 'storage-package.json'), JSON.stringify(result, null, 2));
}
console.log(JSON.stringify(result, null, 2));
