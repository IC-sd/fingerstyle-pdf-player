import { expandDesktopControls } from './desktop-panels.mjs';
// Verify whole-song defaults using the delivered desktop app and real score caches.
import { _electron as electron } from 'playwright';
import { cp, mkdir, mkdtemp, readFile, readdir, writeFile } from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';

const root = process.cwd(), output = path.join(root, 'test-results');
const corpus = 'D:\\yingyong\\吉他';
const appRoot = path.join(root, 'release/弦间/resources/app');
const executablePath = path.join(root, 'release/弦间/弦间.exe');
const cachedLibrary = JSON.parse(await readFile(path.join(output, 'playback-corpus/current-run.json'), 'utf8')).library;
const version = JSON.parse(await readFile(path.join(root, 'package.json'), 'utf8')).version;
const hash = async file => crypto.createHash('sha256').update(await readFile(file)).digest('hex');
await mkdir(output, { recursive: true });
const run = await mkdtemp(path.join(output, 'default-range-'));
const scoreFiles = (await readdir(path.join(output, 'playback-corpus/scores'))).filter(file => /^score-\d+\.json$/.test(file)).sort();
const scores = await Promise.all(scoreFiles.map(async file => JSON.parse(await readFile(path.join(output, 'playback-corpus/scores', file), 'utf8'))));
assert.equal(scores.length, 26);
const house = scores.find(score => score.fileName.includes('I+Really+Want'));
assert.ok(house);
const preservedFiles = scores.flatMap(score => [path.join(corpus, score.fileName), ...['json', 'pdf', 'recognition.json'].map(extension => path.join(cachedLibrary, `${score.id}.${extension}`))]);
const before = await Promise.all(preservedFiles.map(hash));
for (const [index, score] of scores.entries()) assert.equal(before[index * 4], score.id, 'Canonical score must match its source PDF');
const result = { version, packaged: true, frontendSha256: await hash(path.join(appRoot, 'dist/index.html')), workerSha256: await hash(path.join(appRoot, 'backend/recognizer/recognizer.exe')), checks: {}, files: [], consoleErrors: [] };
let app, page;
const button = name => page.getByRole('button', { name, exact: true });
const input = name => page.getByRole('spinbutton', { name, exact: true });
const ready = () => page.waitForFunction(() => document.querySelector('.play-button')?.disabled === false, null, { timeout: 45000 });

async function launch(library, settingsName) {
  const env = { ...process.env, GUITAR_DATA_DIR: path.join(run, settingsName), GUITAR_LIBRARY_DIR: library, GUITAR_PYTHON: 'Z:\\missing-python\\python.exe' };
  delete env.ELECTRON_RUN_AS_NODE; delete env.GUITAR_DEV_URL;
  app = await electron.launch({ executablePath, env, timeout: 30000 });
  page = await app.firstWindow(); await expandDesktopControls(page);
  page.on('pageerror', error => result.consoleErrors.push(error.message));
  page.on('console', entry => { if (entry.type() === 'error') result.consoleErrors.push(entry.text()); });
  await page.locator('.version').waitFor();
  assert.equal(await app.evaluate(({ app }) => app.isPackaged), true);
  const visibleVersion = await page.locator('.version').innerText();
  assert.equal(visibleVersion, version);
  assert.match(version, /^0\./);
  assert.match(version, /demo/i);
  assert.match(visibleVersion, /0\./);
  assert.match(visibleVersion, /demo/i);
  result.checks.versionMarkedDemo = true;
}

async function close() {
  const active = app;
  app = undefined; page = undefined;
  await active?.close();
}

async function dismissSettings() {
  const settings = page.getByRole('dialog', { name: '乐谱设置', exact: true });
  if (await settings.count()) await settings.getByRole('button', { name: '关闭设置', exact: true }).click();
}

async function checkRange(start, end, total) {
  await page.waitForFunction(({ start, end, total }) => {
    const a = document.querySelector('[aria-label="练习起点"]'), b = document.querySelector('[aria-label="练习终点"]');
    return a?.value === String(start) && b?.value === String(end)
      && document.querySelectorAll('.measure-overlay').length === total
      && document.querySelectorAll('.measure-overlay.selected').length === end - start + 1;
  }, { start, end, total }, { timeout: 45000 });
  assert.equal(await input('练习起点').inputValue(), String(start));
  assert.equal(await input('练习终点').inputValue(), String(end));
  assert.match(await page.locator('.range-card strong').innerText(), new RegExp(`第 ${start}[–-]${end} 小节`));
  assert.match(await page.locator('.range-card small').innerText(), new RegExp(`^${end - start + 1} 个小节`));
  assert.equal(await page.locator(`.measure-overlay.selected[data-measure="${start - 1}"]`).count(), 1);
  assert.equal(await page.locator(`.measure-overlay.selected[data-measure="${end - 1}"]`).count(), 1);
}

async function openScore(score) {
  await page.locator('.library-item').filter({ hasText: score.name }).click();
  await page.getByRole('heading', { name: score.name, exact: true }).waitFor();
  await dismissSettings();
  await page.waitForFunction(id => document.querySelector('[data-canvas="0"]')?.dataset.renderedDocument === id, score.id, { timeout: 45000 });
  await checkRange(1, score.measures.length, score.measures.length);
}

async function manualRange(start, end) {
  for (const [name, value] of [['练习终点', end], ['练习起点', start]]) {
    await input(name).fill(String(value)); await input(name).blur();
  }
}

async function audible() {
  const until = Date.now() + 8000;
  while (Date.now() < until) {
    if (await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.isCurrentlyAudible())) return true;
    await page.waitForTimeout(150);
  }
  return false;
}

try {
  await launch(cachedLibrary, 'cached-settings');
  for (const [index, score] of scores.entries()) {
    await openScore(score);
    result.files.push({ id: score.id, name: score.fileName, measures: score.measures.length, start: 1, end: score.measures.length });
    console.log(`DEFAULT ${index + 1}/${scores.length} 1-${score.measures.length} ${score.fileName}`);
  }
  result.checks.allCachedScoresDefaultWholeSong = true;

  // House is last in the canonical corpus. Its complete printed timing should
  // prepare a complete score directly, without manually changing either input.
  assert.equal(scores.at(-1).id, house.id);
  await ready();
  await button('播放').click();
  assert.equal(await page.getByRole('dialog', { name: '节奏待核对', exact: true }).count(), 0);
  await page.waitForFunction(() => document.querySelector('.measure-overlay.playing[data-measure="0"]'), null, { timeout: 15000 });
  assert.equal(await audible(), true, 'Default whole-song playback must reach native audio output');
  await checkRange(1, house.measures.length, house.measures.length);
  await page.screenshot({ path: path.join(output, 'default-range-whole-song.png') });
  await button('停止').click();
  result.checks.audibleAndHighlighted = true;

  await manualRange(2, 4); await ready();
  const speed = input('播放速度百分比'); await speed.fill('75'); await speed.blur();
  await button('练习段数字谱').click();
  await page.waitForFunction(() => document.querySelector('.digital-score:not(.hidden) svg'));
  await checkRange(2, 4, house.measures.length);
  await button('原谱').click(); await button('停止').click();
  await checkRange(2, 4, house.measures.length);
  result.checks.manualRangePreserved = true;
  await button('选择整首歌曲').click();
  await checkRange(1, house.measures.length, house.measures.length);
  result.checks.resetWholeSong = true;

  await manualRange(2, 4);
  await openScore(scores[0]); await openScore(house);
  result.checks.switchResetsWholeSong = true;
  await manualRange(2, 4);
  await close();
  await launch(cachedLibrary, 'cached-settings');
  await openScore(house);
  result.checks.restartDefaultsWholeSong = true;
  await close();

  // Reuse only OCR text, never the recognized score JSON. Invalid Python proves
  // this fresh import uses the delivered frozen recognizer.
  const freshLibrary = path.join(run, 'fresh-library');
  await mkdir(freshLibrary, { recursive: true });
  await cp(path.join(output, 'playback-corpus/final-cache/.ocr'), path.join(freshLibrary, '.ocr'), { recursive: true });
  assert.equal((await readdir(freshLibrary)).filter(file => file.endsWith('.json')).length, 0);
  await launch(freshLibrary, 'fresh-settings');
  assert.equal(await page.locator('.library-item').count(), 0);
  const source = path.join(corpus, house.fileName);
  await app.evaluate(({ dialog }, file) => { dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [file] }); }, source);
  await button('导入第一份乐谱').click();
  await page.getByRole('heading', { name: house.name, exact: true }).waitFor({ timeout: 240000 });
  await dismissSettings();
  await checkRange(1, house.measures.length, house.measures.length);
  const imported = JSON.parse(await readFile(path.join(freshLibrary, `${house.id}.json`), 'utf8'));
  assert.equal(imported.id, house.id);
  assert.equal(imported.recognizer, house.recognizer);
  assert.equal(imported.measures.length, house.measures.length);
  result.checks.importDefaultsWholeSong = true;
  await close();

  assert.deepEqual(await Promise.all(preservedFiles.map(hash)), before, 'Source PDFs and cached score/PDF/initial recognition must remain unchanged');
  result.checks.sourceAndCacheUnchanged = true;
  assert.deepEqual(result.consoleErrors, []);
  assert.ok(Object.values(result.checks).every(Boolean));
} catch (error) {
  result.failure = error.stack;
  await page?.screenshot({ path: path.join(output, 'default-range-failure.png') }).catch(() => {});
  throw error;
} finally {
  await close();
  await writeFile(path.join(output, 'default-range-package.json'), JSON.stringify(result, null, 2));
}
console.log(JSON.stringify({ version, files: result.files.length, checks: result.checks }));
