import { expandDesktopControls } from './desktop-panels.mjs';
import { _electron as electron } from 'playwright';
import { readFile, writeFile, mkdtemp } from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';

const root = process.cwd(), output = path.join(root, 'test-results/playback-corpus');
const data = path.join(process.env.APPDATA, '弦间/library');
const id = 'b3c6fc44c68536b94d7fc6543792d940550e476f32d4766241c0eea5d1282698';
const file = path.join(data, `${id}.json`), before = await readFile(file, 'utf8');
const hash = async p => crypto.createHash('sha256').update(await readFile(p)).digest('hex');
const preserved = await Promise.all(['pdf', 'recognition.json'].map(ext => hash(path.join(data, `${id}.${ext}`))));
const run = await mkdtemp(path.join(output, 'user-window-'));
const env = { ...process.env, GUITAR_DATA_DIR: run, GUITAR_LIBRARY_DIR: data, GUITAR_PYTHON: 'Z:\\missing.exe' };
delete env.ELECTRON_RUN_AS_NODE; delete env.GUITAR_DEV_URL;
const result = { version: JSON.parse(await readFile(path.join(root, 'package.json'), 'utf8')).version, existingUserCache: true, checks: {}, consoleErrors: [] };
result.frontendSha256 = await hash(path.join(root, 'release/弦间/resources/app/dist/index.html'));
const houseId = 'cb2d6c08a1eafad77f3f699d5fba574992b70bcd8b5f8d46adfa99eae2fb584f';
const houseFile = path.join(data, `${houseId}.json`), houseBefore = await readFile(houseFile, 'utf8');
const housePreserved = await Promise.all(['pdf','recognition.json'].map(ext => hash(path.join(data, `${houseId}.${ext}`))));
let app, page;
try {
  app = await electron.launch({ executablePath: path.join(root, 'release/弦间/弦间.exe'), env });
  page = await app.firstWindow(); await expandDesktopControls(page);
  page.on('pageerror', e => result.consoleErrors.push(e.message));
  await page.locator('.library-item').filter({ hasText: 'Call+of+Silence' }).click();
  await page.getByRole('heading', { name: /Call\+of\+Silence/ }).waitFor();
  const settings = page.getByRole('dialog', { name: '乐谱设置', exact: true });
  if (await settings.count()) await settings.getByRole('button', { name: '关闭设置', exact: true }).click();
  await page.waitForFunction(id => document.querySelector('[data-canvas="0"]')?.dataset.renderedDocument === id, id);
  assert.match(await page.locator('main').innerText(), /70 BPM/);
  const end = page.getByRole('spinbutton', { name: '练习终点', exact: true });
  await end.fill('2'); await end.blur();
  await page.waitForFunction(() => document.querySelector('.play-button')?.disabled === false);
  await page.getByRole('button', { name: '循环播放', exact: true }).click();
  await page.getByRole('button', { name: '播放', exact: true }).click();
  assert.equal(await page.getByRole('dialog', { name: '节奏待核对', exact: true }).count(), 0);
  await page.waitForFunction(() => document.querySelector('.measure-overlay.playing[data-measure="0"]'));
  let sounded = false;
  for (let i = 0; i < 40 && !sounded; i++) {
    sounded = await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.isCurrentlyAudible());
    if (!sounded) await page.waitForTimeout(150);
  }
  assert.equal(sounded, true);
  await page.screenshot({ path: path.join(output, 'user-cache-playing.png') });
  await page.getByRole('button', { name: '停止', exact: true }).click();
  assert.equal(await readFile(file, 'utf8'), before);
  assert.deepEqual(await Promise.all(['pdf', 'recognition.json'].map(ext => hash(path.join(data, `${id}.${ext}`)))), preserved);
  result.checks = { correctPdfRendered: true, original70Bpm: true, firstTwoBarsWithoutEstimatedTiming: true,
    audibleAndHighlighted: true, listeningDidNotSaveOrConfirm: true, pdfAndInitialRecognitionUnchanged: true };
  await page.locator('.library-item').filter({ hasText: 'I+Really+Want' }).click();
  await page.getByRole('heading', { name: /I\+Really\+Want/ }).waitFor();
  if (await settings.count()) await settings.getByRole('button', { name: '关闭设置', exact: true }).click();
  result.houseBars = [];
  for (const bar of [31,52,85,86,87,88,91,92,109]) {
    for (const name of ['练习起点','练习终点']) {
      const input = page.getByRole('spinbutton', { name, exact: true }); await input.fill(String(bar)); await input.blur();
    }
    await page.waitForFunction(() => document.querySelector('.play-button')?.disabled === false);
    await page.getByRole('button', { name: '播放', exact: true }).click();
    assert.equal(await page.getByRole('dialog', { name: '节奏待核对', exact: true }).count(), 0);
    await page.waitForFunction(i => document.querySelector(`.measure-overlay.playing[data-measure="${i}"]`), bar - 1);
    let audible = false;
    for (let i=0; i<30 && !audible; i++) {
      audible = await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.isCurrentlyAudible());
      if (!audible) await page.waitForTimeout(100);
    }
    assert.equal(audible,true);
    result.houseBars.push({ bar, audible, highlighted:true, noEstimatedTiming:true });
    await page.getByRole('button', { name:'停止', exact:true }).click();
  }
  result.houseRanges = [];
  for (const endBar of [100,126]) {
    for (const [name,value] of [['练习起点',1],['练习终点',endBar]]) {
      const input=page.getByRole('spinbutton',{name,exact:true});await input.fill(String(value));await input.blur();
    }
    await page.waitForFunction(()=>document.querySelector('.play-button')?.disabled===false);
    await page.getByRole('button',{name:'播放',exact:true}).click();
    assert.equal(await page.getByRole('dialog',{name:'节奏待核对',exact:true}).count(),0);
    await page.waitForFunction(()=>document.querySelector('.measure-overlay.playing[data-measure="0"]'));
    let audible=false;
    for(let i=0;i<30&&!audible;i++){
      audible=await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].webContents.isCurrentlyAudible());
      if(!audible)await page.waitForTimeout(100);
    }
    assert.equal(audible,true);
    result.houseRanges.push({start:1,end:endBar,audible,noEstimatedTiming:true});
    if(endBar===100)await page.screenshot({path:path.join(output,'house-first100-direct-playing.png')});
    await page.getByRole('button',{name:'停止',exact:true}).click();
  }
  result.checks.existingHouseFirst100AndWholeScoreDirectPlayback=true;
  assert.equal(await readFile(houseFile,'utf8'), houseBefore);
  assert.deepEqual(await Promise.all(['pdf','recognition.json'].map(ext => hash(path.join(data, `${houseId}.${ext}`)))), housePreserved);
  result.checks.existingHouseHalfWholeAndGraceAudio = true;
  result.checks.houseListeningDidNotSaveOrConfirm = true;
  assert.deepEqual(result.consoleErrors, []);
} catch (error) { result.failure = error.stack; throw error; }
finally { await app?.close(); await writeFile(path.join(output, 'user-cache-playback.json'), JSON.stringify(result, null, 2)); }
console.log(JSON.stringify(result));
