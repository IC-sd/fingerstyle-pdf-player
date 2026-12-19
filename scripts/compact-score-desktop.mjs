import { packagedWorkerHash } from './desktop-provenance.mjs';
// Check the delivered score-first layout and its practice controls with real PDFs.
import { _electron as electron } from 'playwright';
import { mkdir, mkdtemp, readFile, readdir, writeFile } from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';

const root = process.cwd(), output = path.join(root, 'test-results');
const appRoot = path.join(root, 'release/弦间/resources/app');
const library = JSON.parse(await readFile(path.join(output, 'playback-corpus/current-run.json'), 'utf8')).library;
const version = JSON.parse(await readFile(path.join(root, 'package.json'), 'utf8')).version;
const hash = async file => crypto.createHash('sha256').update(await readFile(file)).digest('hex');
await mkdir(output, { recursive: true });
const run = await mkdtemp(path.join(output, 'compact-score-'));
const scoreRoot = path.join(output, 'playback-corpus/scores');
const candidates = await Promise.all((await readdir(scoreRoot)).filter(file => /^score-\d+\.json$/.test(file)).sort()
  .map(async file => JSON.parse(await readFile(path.join(scoreRoot, file), 'utf8'))));
const scores = ['I+Really+Want', 'Call+of+Silence', '晴天', 'Mr. Broken Heart'].map(name => {
  const score = candidates.find(item => item.fileName.includes(name));
  assert.ok(score, `Missing real-score fixture: ${name}`);
  return score;
});
const house = scores[0];
const protectedFiles = scores.flatMap(score => [path.join('D:\\yingyong\\吉他', score.fileName),
  ...['json', 'pdf', 'recognition.json'].map(extension => path.join(library, `${score.id}.${extension}`))]);
const before = await Promise.all(protectedFiles.map(hash));
for (const [index, score] of scores.entries()) assert.equal(before[index * 4], score.id);
const result = { version, packaged: true, frontendSha256: await hash(path.join(appRoot, 'dist/index.html')),
  checks: {}, files: [], viewports: [], consoleErrors: [] };
result.workerSha256 = await packagedWorkerHash();
let app, page;
const button = name => page.getByRole('button', { name, exact: true });
const input = name => page.getByRole('spinbutton', { name, exact: true });
const ready = () => page.waitForFunction(() => document.querySelector('.play-button')?.disabled === false, null, { timeout: 45000 });

async function checkRange(start, end, total) {
  await page.waitForFunction(({ start, end, total }) =>
    document.querySelector('[aria-label="练习起点"]')?.value === String(start)
    && document.querySelector('[aria-label="练习终点"]')?.value === String(end)
    && document.querySelectorAll('.measure-overlay').length === total
    && document.querySelectorAll('.measure-overlay.selected').length === end - start + 1,
  { start, end, total }, { timeout: 45000 });
}

async function openScore(score) {
  if (!await page.locator('.sidebar').isVisible()) await button('乐谱库').click();
  await page.locator('.library-item').filter({ hasText: score.name }).click();
  await page.getByRole('heading', { name: score.name, exact: true }).waitFor();
  await page.getByRole('dialog', { name: '正在识谱', exact: true }).waitFor({ state: 'hidden' });
  const settings = page.getByRole('dialog', { name: '乐谱设置', exact: true });
  if (await settings.count()) await settings.getByRole('button', { name: '关闭设置', exact: true }).click();
  await page.waitForFunction(id => document.querySelector('[data-canvas="0"]')?.dataset.renderedDocument === id,
    score.id, { timeout: 45000 });
  await checkRange(1, score.measures.length, score.measures.length);
  assert.equal(await page.locator('.sidebar').isVisible(), false, 'Opening a score should return the space to its notation');
  assert.equal(await page.locator('.practice-panel').isVisible(), false);
}

async function setContentSize(width, height) {
  await app.evaluate(({ BrowserWindow }, size) => BrowserWindow.getAllWindows()[0].setContentSize(size.width, size.height), { width, height });
  await page.waitForFunction(size => innerWidth === size.width && innerHeight === size.height, { width, height });
  // PDF rendering is debounced on resize. Wait for the current viewport's scale.
  await page.waitForTimeout(500);
  await page.waitForFunction(id => document.querySelector('[data-canvas="0"]')?.dataset.renderedDocument === id, house.id);
}

async function layout(width, height) {
  await setContentSize(width, height);
  const dimensions = await page.evaluate(() => {
    const rect = selector => {
      const node = document.querySelector(selector), box = node.getBoundingClientRect();
      return { x: box.x, y: box.y, width: box.width, height: box.height,
        clientWidth: node.clientWidth, scrollWidth: node.scrollWidth };
    };
    const title = document.querySelector('.score-header h1'), style = getComputedStyle(title);
    return { viewport: { width: innerWidth, height: innerHeight }, score: rect('.score-scroll'),
      header: rect('.score-header'), toolbar: rect('.view-toolbar'), footer: rect('.transport'),
      title: { height: title.getBoundingClientRect().height, whiteSpace: style.whiteSpace,
        overflow: style.overflow, textOverflow: style.textOverflow, fullName: title.title },
      controlsInside: [...document.querySelectorAll('.score-header button, .view-toolbar button, .transport button, .transport input, .transport select')]
        .filter(node => node.getBoundingClientRect().width > 0).every(node => {
          const box = node.getBoundingClientRect(); return box.x >= 0 && box.right <= innerWidth + 1;
        }) };
  });
  assert.equal(dimensions.viewport.width, width); assert.equal(dimensions.viewport.height, height);
  assert.ok(dimensions.score.y <= 122, `Header consumes too much height: ${dimensions.score.y}`);
  assert.ok(dimensions.footer.height <= 86);
  assert.ok(dimensions.score.height >= height * .72);
  assert.ok(dimensions.score.width >= width * .94);
  assert.equal(dimensions.title.whiteSpace, 'nowrap');
  assert.equal(dimensions.title.textOverflow, 'ellipsis');
  assert.equal(dimensions.title.fullName, house.name);
  assert.ok(dimensions.title.height <= 23);
  for (const region of ['header', 'toolbar', 'footer']) assert.ok(dimensions[region].scrollWidth <= dimensions[region].clientWidth + 1, `${region} overflows`);
  assert.equal(dimensions.controlsInside, true);
  result.viewports.push(dimensions);
  await page.screenshot({ path: path.join(output, `compact-score-${width}.png`) });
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
  const env = { ...process.env, GUITAR_DATA_DIR: path.join(run, 'settings'), GUITAR_LIBRARY_DIR: library, GUITAR_PYTHON: 'Z:\\missing-python\\python.exe' };
  delete env.ELECTRON_RUN_AS_NODE; delete env.GUITAR_DEV_URL;
  app = await electron.launch({ executablePath: path.join(root, 'release/弦间/弦间.exe'), env, timeout: 30000 });
  page = await app.firstWindow();
  page.on('pageerror', error => result.consoleErrors.push(error.message));
  page.on('console', entry => { if (entry.type() === 'error') result.consoleErrors.push(entry.text()); });
  await page.locator('.version').waitFor();
  assert.equal(await page.locator('.version').innerText(), version);
  assert.equal(await app.evaluate(({ app }) => app.isPackaged), true);
  assert.match(version, /^0\..*-demo\./);
  result.checks.versionMarkedDemo = true;
  for (const score of scores) {
    await openScore(score);
    result.files.push({ id: score.id, name: score.fileName, sourceSha256: score.id, measures: score.measures.length, start: 1, end: score.measures.length });
    console.log(`COMPACT DEFAULT 1-${score.measures.length} ${score.fileName}`);
  }
  result.checks.wholeSongDefaultsOnFourScores = true;
  await openScore(house);
  await layout(1440, 960); await layout(1200, 800);
  result.checks.compactAt1440And1200 = true;

  await ready();
  await button('播放').click();
  assert.equal(await page.getByRole('dialog', { name: '节奏待核对', exact: true }).count(), 0);
  await page.waitForFunction(() => document.querySelector('.measure-overlay.playing[data-measure="0"]'));
  assert.equal(await audible(), true);
  result.checks.nativeAudioAndHighlight = true;
  for (const value of [75, 100]) {
    await input('播放速度百分比').fill(String(value)); await input('播放速度百分比').blur();
    assert.equal(await input('播放速度百分比').inputValue(), String(value));
    assert.equal(await audible(), true);
  }
  await button('暂停').click();
  await button('播放').waitFor();
  await button('停止').click();
  result.checks.speedPauseStop = true;

  await button('练习设置').click();
  assert.equal(await page.locator('.practice-panel').isVisible(), true);
  for (const [name, value] of [['练习终点', 4], ['练习起点', 2]]) {
    await input(name).fill(String(value)); await input(name).blur();
  }
  await checkRange(2, 4, house.measures.length); await ready();
  await button('练习段数字谱').click();
  await page.waitForFunction(() => document.querySelector('.digital-score:not(.hidden) svg'));
  await checkRange(2, 4, house.measures.length);
  await button('原谱').click();
  await checkRange(2, 4, house.measures.length);
  result.checks.manualRangePreservedAcrossViews = true;
  await button('选择整首歌曲').click(); await checkRange(1, house.measures.length, house.measures.length);
  result.checks.resetWholeSong = true;
  await button('练习设置').click();
  assert.equal(await page.locator('.practice-panel').isVisible(), false);
  await button('乐谱库').click(); assert.equal(await page.locator('.sidebar').isVisible(), true);
  await button('乐谱库').click(); assert.equal(await page.locator('.sidebar').isVisible(), false);
  await button('校正工具').click(); assert.equal(await page.locator('.mark-toolbar').isVisible(), true);
  assert.equal(await button('框建小节').isVisible(), true);
  await button('校正工具').click(); assert.equal(await page.locator('.mark-toolbar').isVisible(), false);
  result.checks.panelsAndCorrectionControlsAccessible = true;
  const restored = await page.locator('.score-scroll').boundingBox();
  assert.ok(restored.y <= 122 && restored.height >= 800 * .72 && restored.width >= 1200 * .94);

  assert.deepEqual(await Promise.all(protectedFiles.map(hash)), before, 'Source PDFs, cached PDF/JSON and initial snapshots must remain unchanged');
  result.checks.sourceAndCacheUnchanged = true;
  assert.deepEqual(result.consoleErrors, []);
  result.checks.noRendererErrors = true;
} catch (error) {
  result.failure = error.stack;
  await page?.screenshot({ path: path.join(output, 'compact-score-failure.png') }).catch(() => {});
  throw error;
} finally {
  await app?.close();
  await writeFile(path.join(output, 'compact-score-package.json'), JSON.stringify(result, null, 2));
}
console.log(JSON.stringify({ version, files: result.files.length, checks: result.checks, viewports: result.viewports }));
