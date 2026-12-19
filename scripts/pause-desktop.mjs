// Validate native Worklet pause against worker positions, MIDI and rendered PCM.
// The supplied PDF is read only; every document and setting uses an isolated copy.
import { _electron as electron } from 'playwright';
import { createRequire } from 'node:module';
import { readFile, writeFile, mkdir, mkdtemp } from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';

const root = process.cwd(), output = path.join(root, 'test-results/pause-fix');
await mkdir(output, { recursive: true });
const run = await mkdtemp(path.join(output, 'verified-')), library = path.join(run, 'library');
await mkdir(library);
const sourceDoc = JSON.parse(await readFile(path.join(root, 'test-results/playback-corpus/scores/score-25.json'), 'utf8'));
assert.ok(sourceDoc.fileName.startsWith('晴天'));
const source = path.join('D:\\yingyong\\吉他', sourceDoc.fileName), pdf = await readFile(source);
const hash = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const sourceHash = hash(pdf);
// Library IDs are SHA-256 keys; descriptive filenames are intentionally ignored
// by its cache inventory and cannot serve as an end-to-end playback fixture.
const recognizer = (await readFile(path.join(root, 'backend/recognizer.py'), 'utf8')).match(/VERSION = "([^"]+)"/)[1];
sourceDoc.recognizer = recognizer;
sourceDoc.settingsConfirmed = true;
const sustain = structuredClone(sourceDoc);
sustain.id = hash('pause-sustain-4'); sustain.name = '暂停恢复长延音验证'; sustain.bpm = 60;
sustain.jumps = []; sustain.navigationNotice = false;
sustain.measures = sustain.measures.slice(0, 2).map((m, i) => ({
  ...m, id: `sustain-${i}`, index: i, number: i + 1, meter: [4, 4],
  repeatStart: false, repeatEnd: undefined, endings: [], status: 'ready', confirmed: true, issues: [], unresolved: [],
  beats: [{ offset: 0, duration: 4, denominator: 1, dotted: false,
    notes: [{ string: 1, fret: i ? 3 : 0, bbox: m.bbox }], x: m.bbox[0], hammerToNext: false }],
}));
sustain.pages = sustain.pages.map(p => ({ ...p, measureIds: sustain.measures.filter(m => m.page === p.index).map(m => m.id) }));
const triple = structuredClone(sustain);
triple.id = hash('pause-sustain-3'); triple.name = '三拍预备与暂停验证';
triple.measures = triple.measures.map(m => ({ ...m, meter: [3, 4],
  beats: [{ ...m.beats[0], duration: 3, denominator: 2, dotted: true }] }));
const late = structuredClone(sustain);
late.id = hash('pause-long-4'); late.name = '三分钟后暂停与持音验证';
late.measures = Array.from({ length: 61 }, (_, i) => ({ ...structuredClone(sustain.measures[i % 2]),
  id: `late-${i}`, index: i, number: i + 1 }));
late.pages = late.pages.map(p => ({ ...p, measureIds: late.measures.filter(m => m.page === p.index).map(m => m.id) }));
for (const doc of [sourceDoc, sustain, triple, late]) {
  await writeFile(path.join(library, `${doc.id}.json`), JSON.stringify(doc));
  await writeFile(path.join(library, `${doc.id}.pdf`), pdf);
}

const packaged = process.env.GUITAR_TEST_PACKAGE === '1';
const env = { ...process.env, GUITAR_DATA_DIR: path.join(run, 'settings'), GUITAR_LIBRARY_DIR: library };
delete env.ELECTRON_RUN_AS_NODE; delete env.GUITAR_DEV_URL;
let server;
if (process.env.GUITAR_TEST_DIST) {
  assert.equal(packaged, false, 'Use GUITAR_TEST_DIST only for a local build');
  const { preview } = await import('vite');
  server = await preview({ build: { outDir: process.env.GUITAR_TEST_DIST }, preview: { host: '127.0.0.1', port: 5176, strictPort: true } });
  env.GUITAR_DEV_URL = server.resolvedUrls.local[0];
}
const appRoot = packaged ? path.join(root, 'release/弦间/resources/app') : root;
const frontend = path.join(appRoot, process.env.GUITAR_TEST_DIST || 'dist', 'index.html');
const worker = path.join(appRoot, 'backend/recognizer/recognizer.exe');
const result = { version: JSON.parse(await readFile(path.join(appRoot, 'package.json'), 'utf8')).version,
  packaged, run, sourceHash, frontendSha256: hash(await readFile(frontend)),
  workerSha256: await readFile(worker).then(hash, () => null),
  soundfontSha256: hash(await readFile(path.join(appRoot, process.env.GUITAR_TEST_DIST || 'dist', 'soundfont/meta-steel-guitar.sf2'))),
  checks: {}, trials: [], errors: [] };
const button = name => page.getByRole('button', { name, exact: true });
const readProbe = () => page.evaluate(() => {
  const p = window.__pauseProbe;
  let rms = 0;
  if (p.analyser) {
    const samples = new Float32Array(p.analyser.fftSize);
    p.analyser.getFloatTimeDomainData(samples);
    rms = Math.sqrt(samples.reduce((sum, n) => sum + n * n, 0) / samples.length);
  }
  return { position: p.position, pauseBefore: p.pauseBefore,
    events: p.events, rms, worklets: p.worklets, mainThreadLongTasks: p.mainThreadLongTasks,
    countInPcm: p.countInPcm };
});
const resetEvents = () => page.evaluate(() => { window.__pauseProbe.events = []; });
const playAndPauseAt = async time => {
  await page.evaluate(time => { const p = window.__pauseProbe; p.pauseAt = time; p.pauseBefore = null; }, time);
  await button('播放').click();
  await page.waitForFunction(() => window.__pauseProbe.pauseBefore !== null);
  await button('播放').waitFor();
  return readProbe();
};
const ready = () => page.waitForFunction(() => document.querySelector('.play-button')?.disabled === false, null, { timeout: 30000 });
const open = async name => {
  const item = page.locator('.library-item').filter({ hasText: name });
  if (!await item.isVisible()) await button('乐谱库').click();
  await item.click(); await page.getByRole('heading', { name, exact: true }).waitFor(); await ready();
};
let app, page;
try {
  app = await electron.launch({ executablePath: packaged ? path.join(root, 'release/弦间/弦间.exe') : createRequire(import.meta.url)('electron'),
    args: packaged ? [] : [root], env, timeout: 30000 });
  page = await app.firstWindow();
  // Wait for the first load before reloading. Otherwise Electron's initial
  // navigation can supersede this navigation and close a premature probe.
  await page.locator('.version').waitFor();
  await page.addInitScript(() => {
    const probe = window.__pauseProbe = { events: [], worklets: 0, analyser: null, position: null,
      pauseAt: null, pauseBefore: null, mainThreadLongTasks: [], countInPcm: null };
    const sampleAudio = () => {
      const measurement = probe.countInPcm;
      if (measurement?.startedAt !== null && measurement && !measurement.endedAt && probe.analyser) {
        const samples = new Float32Array(probe.analyser.fftSize);
        probe.analyser.getFloatTimeDomainData(samples);
        const rms = Math.sqrt(samples.reduce((sum, n) => sum + n * n, 0) / samples.length);
        measurement.peakRms = Math.max(measurement.peakRms, rms);
        measurement.observations++;
      }
      requestAnimationFrame(sampleAudio);
    };
    requestAnimationFrame(sampleAudio);
    new PerformanceObserver(list => {
      probe.mainThreadLongTasks.push(...list.getEntries().map(entry => ({ at: entry.startTime, duration: entry.duration })));
    }).observe({ entryTypes: ['longtask'] });
    const log = (direction, data) => {
      if (data?.cmd === 'alphaSynth.midiEventsPlayed') data = { ...data, events: data.events.map(event => event instanceof Map ? Object.fromEntries(event) : event) };
      if (data?.cmd?.startsWith('alphaSynth.') && !/addSamples|sampleRequest|samplesPlayed|setChannelVolume/.test(data.cmd))
        probe.events.push({ at: performance.now(), direction, data });
      if (direction === 'receive' && data?.cmd === 'alphaSynth.positionChanged') {
        probe.position = data.args;
        if (probe.countInPcm?.startedAt !== null && probe.countInPcm && !probe.countInPcm.endedAt && !data.args.isSeek)
          probe.countInPcm.endedAt = performance.now();
        if (probe.pauseAt !== null && data.args.currentTime >= probe.pauseAt && !data.args.isSeek) {
          probe.pauseAt = null;
          const samples = new Float32Array(probe.analyser?.fftSize || 0);
          probe.analyser?.getFloatTimeDomainData(samples);
          probe.pauseBefore = { position: data.args,
            rms: Math.sqrt(samples.reduce((sum, n) => sum + n * n, 0) / samples.length) };
          // Use the real UI action in the same renderer task as the target PCM
          // observation. A round trip through Playwright can exceed one beat
          // under PDF load and would make a fixed 00:01 assertion meaningless.
          document.querySelector('.play-button').click();
        }
      }
    };
    const NativeWorker = window.Worker;
    window.Worker = class extends NativeWorker {
      constructor(...args) { super(...args); this.addEventListener('message', e => log('receive', e.data)); }
      postMessage(data, ...args) {
        log('send', data);
        if (data?.cmd === 'alphaSynth.play') {
          probe.synthWorker = this;
          if (probe.countInPcm && probe.countInPcm.startedAt === null) probe.countInPcm.startedAt = performance.now();
        }
        // Player initialization later applies the API's empty default filter.
        // Enable observations immediately before play, after that setup.
        if (data?.cmd === 'alphaSynth.play') super.postMessage({ cmd: 'alphaSynth.setMidiEventsPlayedFilter', value: [128] });
        const value = super.postMessage(data, ...args);
        return value;
      }
    };
    const connect = AudioNode.prototype.connect;
    AudioNode.prototype.connect = function(destination, ...args) {
      const result = connect.call(this, destination, ...args);
      if (this instanceof AudioWorkletNode && destination === this.context.destination) {
        probe.worklets++;
        const analyser = this.context.createAnalyser(); analyser.fftSize = 2048;
        connect.call(this, analyser); probe.analyser = analyser;
      }
      return result;
    };
  });
  await page.reload(); await page.locator('.version').waitFor();
  page.on('pageerror', e => result.errors.push(e.message));
  page.on('console', e => { if (e.type() === 'error') result.errors.push(e.text()); });
  await open(sourceDoc.name);
  await button('练习设置').click();
  const end = page.getByRole('spinbutton', { name: '练习终点', exact: true });
  await end.fill('8'); await end.blur(); await ready();
  for (let i = 0; i < 3; i++) {
    await resetEvents();
    const paused = await playAndPauseAt(1050), before = paused.pauseBefore;
    await page.waitForTimeout(450); const settled = await readProbe();
    assert.ok(paused.position.currentTime >= before.position.currentTime - 5, 'Pause must retain the audible position, including milliseconds');
    assert.equal(settled.position.currentTime, paused.position.currentTime, 'No late PCM callback may move a paused clock');
    assert.equal(settled.events.some(e => e.direction === 'send' && e.data.cmd === 'alphaSynth.setTickPosition'), false, 'Pause must not send a beat-start seek');
    assert.match(await page.locator('.transport-position small').innerText(), /^00:01/);
    const pausedPosition = settled.position;
    await resetEvents(); await button('播放').click(); await button('暂停').waitFor();
    await page.waitForTimeout(650); const resumed = await readProbe();
    const firstPosition = resumed.events.find(e => e.data.cmd === 'alphaSynth.positionChanged' && !e.data.args.isSeek)?.data.args;
    assert.ok(firstPosition && Math.abs(firstPosition.currentTime - pausedPosition.currentTime) < 20, 'The resumed PCM clock must begin at the pause point');
    const notes = resumed.events.filter(e => e.data.cmd === 'alphaSynth.midiEventsPlayed').flatMap(e => e.data.events);
    assert.ok(notes.length, 'Resume must play the subsequent guitar notes');
    assert.ok(notes.every(n => n.tick >= pausedPosition.currentTick), 'Resume must not replay notes from the snapped-back beat');
    result.trials.push({ before: before.position, paused: pausedPosition, resumedFirstPosition: firstPosition, resumedNotes: notes });
    await button('停止').click(); await button('播放').waitFor();
  }
  result.checks.precisePauseAndResume = true;

  await open(sustain.name); await resetEvents();
  const sustainPause = await playAndPauseAt(1100), sustainBefore = sustainPause.pauseBefore;
  assert.ok(sustainBefore.rms > 0.00001, 'The held guitar note must be audible before pause');
  await page.waitForTimeout(250);
  const sustainPaused = await readProbe(); assert.ok(sustainPaused.rms < 0.000001, 'Paused audio must fall silent');
  await resetEvents(); await button('播放').click(); await button('暂停').waitFor();
  await page.waitForTimeout(160); const sustainResumed = await readProbe();
  assert.ok(sustainResumed.rms > 0.00001, 'A held note must resume audibly before the next note at 4 seconds');
  assert.ok(sustainResumed.position.currentTime < 2500);
  assert.equal(sustainResumed.events.filter(e => e.data.cmd === 'alphaSynth.midiEventsPlayed').flatMap(e => e.data.events).length, 0,
    'The recovered sound must be the held note, with no new NoteOn before four seconds');
  result.sustain = { before: sustainBefore.rms, paused: sustainPaused.rms, resumed: sustainResumed.rms,
    pausedPosition: sustainPaused.position, resumedPosition: sustainResumed.position };
  result.checks.sustainedNoteRecoversBeforeNextAttack = true;
  await button('停止').click(); await button('播放').waitFor();

  await open(late.name); await resetEvents();
  await page.evaluate(() => window.__pauseProbe.synthWorker.postMessage({ cmd: 'alphaSynth.setTimePosition', value: 180000 }));
  await page.waitForFunction(() => window.__pauseProbe.position?.currentTime >= 180000);
  await page.evaluate(() => { window.__pauseProbe.mainThreadLongTasks = []; });
  const latePaused = await playAndPauseAt(181100);
  const pauseSent = latePaused.events.find(e => e.direction === 'send' && e.data.cmd === 'alphaSynth.pause');
  const pauseAcknowledged = latePaused.events.find(e => e.direction === 'receive' && e.data.cmd === 'alphaSynth.playerStateChanged' && e.data.state === 0);
  const pauseMs = pauseAcknowledged.at - pauseSent.at;
  assert.ok(latePaused.position.currentTime >= latePaused.pauseBefore.position.currentTime - 5);
  assert.ok(pauseMs < 2000, `Three-minute pause reconstruction took ${pauseMs}ms`);
  await resetEvents(); await button('播放').click(); await button('暂停').waitFor();
  await page.waitForTimeout(200); const lateResumed = await readProbe();
  assert.ok(lateResumed.rms > 0.00001, 'The held note must also resume at a late score position');
  assert.equal(lateResumed.events.filter(e => e.data.cmd === 'alphaSynth.midiEventsPlayed').flatMap(e => e.data.events).length, 0);
  const longestMainThreadTaskMs = Math.max(0, ...lateResumed.mainThreadLongTasks.map(task => task.duration));
  assert.ok(longestMainThreadTaskMs < 250, 'Worker reconstruction must not block the score UI');
  result.latePause = { targetMs: 181100, pausedPosition: latePaused.position, pauseAcknowledgementMs: pauseMs,
    resumedPosition: lateResumed.position, resumedRms: lateResumed.rms, longestMainThreadTaskMs };
  result.checks.latePauseAndSustain = true;
  await button('停止').click(); await button('播放').waitFor();

  for (const [doc, duration] of [[sustain, 4000], [triple, 3000]]) {
    await open(doc.name);
    if (!await page.locator('.practice-panel').isVisible()) await button('练习设置').click();
    if (await button('预备一小节').getAttribute('aria-pressed') !== 'true') await button('预备一小节').click();
    await resetEvents();
    await page.evaluate(() => { window.__pauseProbe.countInPcm = { startedAt: null, endedAt: null, peakRms: 0, observations: 0 }; });
    await button('播放').click();
    await page.locator('.transport-position strong').filter({ hasText: '预备拍…' }).waitFor();
    await page.locator('.transport-position strong').filter({ hasText: '正在练习' }).waitFor({ timeout: duration + 4000 });
    const countIn = (await readProbe()).countInPcm;
    assert.ok(countIn.observations > 20 && countIn.peakRms > 0.000001, 'The native count-in clicks must render continuously observed audio');
    const elapsed = countIn.endedAt - countIn.startedAt;
    assert.ok(elapsed >= duration * .8 && elapsed < duration + 1800, `Count-in duration ${elapsed}, expected ${duration}`);
    result.checks[`countIn${doc === sustain ? '4of4' : '3of4'}`] = { expectedMs: duration, elapsedMs: elapsed,
      rms: countIn.peakRms, observations: countIn.observations };
    await page.evaluate(() => { window.__pauseProbe.countInPcm = null; });
    await button('停止').click(); await button('播放').waitFor();
    await resetEvents(); await button('播放').click();
    await page.locator('.transport-position strong').filter({ hasText: '预备拍…' }).waitFor();
    await page.waitForTimeout(250); await button('暂停').click(); await button('播放').waitFor();
    assert.match(await page.locator('.transport-position small').innerText(), /^00:00/);
    await button('停止').click();
    if (await button('预备一小节').getAttribute('aria-pressed') === 'true') await button('预备一小节').click();
  }
  result.checks.pauseDuringCountIn = true;
  result.worklets = (await readProbe()).worklets; assert.ok(result.worklets > 0);
  assert.deepEqual(result.errors, []);
  assert.equal(hash(await readFile(source)), sourceHash); result.sourceUnchanged = true;
  await page.screenshot({ path: path.join(run, 'verified.png') });
} catch (error) {
  result.failure = error.stack; process.exitCode = 1;
  if (page && !page.isClosed()) await page.screenshot({ path: path.join(run, 'failure.png') });
} finally {
  if (page && !page.isClosed()) result.lastProbe = await readProbe().catch(error => ({ error: error.message }));
  await writeFile(path.join(run, 'result.json'), JSON.stringify(result, null, 2));
  result.consoleErrors = result.errors;
  if (!result.failure && packaged) await writeFile(path.join(output, 'latest.json'), JSON.stringify(result, null, 2));
  console.log(JSON.stringify({ run, checks: result.checks, sustain: result.sustain, errors: result.errors, failure: result.failure }, null, 2));
  await app?.close(); server?.httpServer.close();
}
