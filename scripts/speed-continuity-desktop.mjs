// Actual steel-guitar samples, native output, and independent per-128-frame
// energy observations. Only test data and a silent observation worklet are added.
import { _electron as electron } from 'playwright';
import { createRequire } from 'node:module';
import { readFile, writeFile, mkdir, mkdtemp, unlink } from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';

const root = process.cwd(), output = path.join(root, 'test-results/defect-fixes-2026-11-01');
await mkdir(path.join(output, 'audio'), { recursive: true });
const run = await mkdtemp(path.join(output, 'audio/speed-')), library = path.join(run, 'library');
await mkdir(library);
const hash = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const hashFile = async file => hash(await readFile(file));
const version = JSON.parse(await readFile(path.join(root, 'package.json'), 'utf8')).version;
const sourceDoc = JSON.parse(await readFile('test-results/playback-corpus/scores/score-25.json', 'utf8'));
assert.ok(sourceDoc.fileName.startsWith('晴天'));
const source = path.join('D:\\yingyong\\吉他', sourceDoc.fileName), pdf = await readFile(source), sourceHash = hash(pdf);
function fixture(id, name, count = 2, bpm = 60) {
  const document = { ...sourceDoc, id: hash(id), name, recognizer: 'speed-continuity-fixture', bpm, capo: 0,
    settingsConfirmed: true, settingsIssues: [], jumps: [], navigationNotice: false, history: undefined };
  document.measures = Array.from({ length: count }, (_, i) => {
    const m = sourceDoc.measures[i % Math.min(sourceDoc.measures.length, count)];
    return { ...m, id: `${id}-${i}`, index: i, number: i + 1, meter: [4, 4],
      confirmed: true, status: 'ready', issues: [], unresolved: [], voices: undefined,
      tempo: undefined, capo: undefined, repeatStart: false, repeatEnd: undefined, endings: [],
      beats: [{ offset: 0, duration: 4, denominator: 1, dotted: false,
        notes: [{ string: 1, fret: 0, bbox: m.bbox }], x: m.bbox[0], hammerToNext: false }] };
  });
  document.pages = document.pages.map(p => ({ ...p,
    measureIds: document.measures.filter(m => m.page === p.index).map(m => m.id) }));
  return document;
}
const short = fixture('speed-continuity-short', '持续音变速验证');
const late = fixture('speed-continuity-late', '晚段持续音变速验证', 64);
const loop = fixture('speed-continuity-loop', '循环边界变速验证', 2, 120);
for (const doc of [short, late, loop]) {
  await writeFile(path.join(library, `${doc.id}.json`), JSON.stringify(doc));
  await writeFile(path.join(library, `${doc.id}.pdf`), pdf);
}
const packaged = process.env.GUITAR_TEST_PACKAGE === '1';
const appRoot = path.join(root, 'release/弦间/resources/app');
const result = { version, packaged, run, sourceHash, trials: [], checks: {}, consoleErrors: [],
  method: 'Native synth output is unmodified. A separate silent worklet measures every 128-frame block of that output.',
  threshold: 1e-6, maximumLowRmsMs: 30, fixture: 'Whole-note E4 steel-guitar samples, no rests; no new attack within each hold observation.' };
if (packaged) Object.assign(result, {
  frontendSha256: await hashFile(path.join(appRoot, 'dist/index.html')),
  workerSha256: await hashFile(path.join(appRoot, 'backend/recognizer/recognizer.exe')),
  soundfontSha256: await hashFile(path.join(appRoot, 'dist/soundfont/meta-steel-guitar.sf2')),
});
const env = { ...process.env, GUITAR_DATA_DIR: path.join(run, 'settings'), GUITAR_LIBRARY_DIR: library };
delete env.ELECTRON_RUN_AS_NODE; delete env.GUITAR_DEV_URL;
let server, app, page;
let meterFile;
if (!packaged) {
  assert.ok(process.env.GUITAR_TEST_DIST, 'Local validation needs an isolated GUITAR_TEST_DIST build');
  const { preview } = await import('vite');
  server = await preview({ build: { outDir: process.env.GUITAR_TEST_DIST }, preview: { host: '127.0.0.1', port: 5176, strictPort: true } });
  env.GUITAR_DEV_URL = server.resolvedUrls.local[0];
}
const meterSource = `class EnergyProbe extends AudioWorkletProcessor {
  process(inputs) {
    const data = inputs[0];
    if (data?.length && data[0].length) {
      let ss = 0;
      for (const channel of data) for (const sample of channel) ss += sample * sample;
      this.port.postMessage({ audioTime: currentFrame / sampleRate,
        frames: data[0].length, sampleRate, rms: Math.sqrt(ss / (data.length * data[0].length)) });
    }
    return true;
  }
} registerProcessor('speed-energy-probe', EnergyProbe);`;
const button = name => page.getByRole('button', { name, exact: true });
const ready = () => page.waitForFunction(() => document.querySelector('.play-button')?.disabled === false, null, { timeout: 45000 });
async function open(doc) {
  if (!await page.locator('.sidebar').isVisible()) await button('乐谱库').click();
  await page.locator('.library-item').filter({ has: page.getByText(doc.name, { exact: true }) }).click();
  await page.getByRole('heading', { name: doc.name, exact: true }).waitFor();
  await page.getByRole('dialog', { name: '正在识谱', exact: true }).waitFor({ state: 'hidden' });
  await ready();
}
const snapshot = () => page.evaluate(() => {
  const p = window.__speedProbe;
  return { position: p.position, energy: p.energy, actions: p.actions, events: p.events,
    firstAudioTime: p.firstAudioTime, captureStart: p.captureStart, captureEnd: p.context?.currentTime,
    paused: p.paused, errors: p.errors, sampleRate: p.context?.sampleRate,
    mainThreadLongTasks: p.longTasks, worklets: p.worklets };
});
function analyze(record, allowPaused = false) {
  let duration = 0, worst = 0;
  const gaps = [];
  let gapStart;
  const lastAction = record.actions.at(-1)?.audioTime ?? record.firstAudioTime;
  // Analysis starts at the actual control action, after initial sample startup.
  const firstAction = record.actions[0]?.audioTime ?? record.firstAudioTime + .1;
  const frames = record.energy.filter(f => f.audioTime >= firstAction && f.audioTime < record.captureEnd);
  assert.ok(frames.length > 80, 'The continuity observation must contain real PCM blocks');
  const inactive = frame => allowPaused && record.paused?.end !== undefined
    && frame.audioTime >= record.paused.start && frame.audioTime < record.paused.end;
  let previousEnd = firstAction, maximumUnobservedMs = 0;
  for (const frame of frames) {
    const excluded = allowPaused && record.paused?.end !== undefined
      ? Math.max(0, Math.min(frame.audioTime, record.paused.end) - Math.max(previousEnd, record.paused.start)) : 0;
    maximumUnobservedMs = Math.max(maximumUnobservedMs, (frame.audioTime - previousEnd - excluded) * 1000);
    previousEnd = frame.audioTime + frame.frames / frame.sampleRate;
    if (inactive(frame)) { duration = 0; gapStart = undefined; continue; }
    if (frame.rms < result.threshold) {
      gapStart ??= frame.audioTime; duration += frame.frames / frame.sampleRate * 1000;
      worst = Math.max(worst, duration);
    } else if (gapStart !== undefined) {
      gaps.push({ from: gapStart, to: frame.audioTime, milliseconds: duration }); duration = 0; gapStart = undefined;
    }
  }
  const endExcluded = allowPaused && record.paused?.end !== undefined
    ? Math.max(0, Math.min(record.captureEnd, record.paused.end) - Math.max(previousEnd, record.paused.start)) : 0;
  maximumUnobservedMs = Math.max(maximumUnobservedMs, (record.captureEnd - previousEnd - endExcluded) * 1000);
  if (gapStart !== undefined) gaps.push({ from: gapStart, to: record.captureEnd, milliseconds: duration });
  const positions = record.events.filter(e => e.direction === 'receive' && e.data.cmd === 'alphaSynth.positionChanged').map(e => e.data.args);
  const monotonic = positions.every((position, i) => i === 0 || position.currentTick >= positions[i - 1].currentTick - 2);
  const positive = frames.filter(frame => !inactive(frame)).map(frame => frame.rms);
  return { worstLowRmsMs: worst, maximumUnobservedMs, observationStart: firstAction, observationEnd: record.captureEnd,
    minimumRms: Math.min(...positive), maximumRms: Math.max(...positive),
    observations: frames.length, scoreTickMonotonic: monotonic, gaps, observationSeconds: record.captureEnd - firstAction,
    postActionObservations: frames.filter(f => f.audioTime > lastAction + .1 && !inactive(f)).length };
}
async function setRate(value) {
  const input = page.getByRole('spinbutton', { name: '播放速度百分比', exact: true });
  await input.fill(String(value)); await input.blur();
}
async function stopAndReset() {
  await button('停止').click(); await button('100%').click();
  if (await button('预备一小节').getAttribute('aria-pressed') === 'true') await button('预备一小节').click();
  if (await button('循环播放').getAttribute('aria-pressed') === 'true') await button('循环播放').click();
  await ready();
}
async function runTrial(config) {
  console.log(`SPEED ${config.id}`);
  await stopAndReset();
  if (config.mode === 'fixed') {
    await page.getByRole('combobox', { name: '速度模式', exact: true }).selectOption('fixed'); await ready();
  }
  if (config.late) {
    await page.evaluate(() => window.__speedProbe.worker.postMessage({ cmd: 'alphaSynth.setTimePosition', value: 180000 }));
    await page.waitForFunction(() => window.__speedProbe.position?.currentTime >= 180000);
  }
  await page.evaluate(config => {
    const p = window.__speedProbe;
    Object.assign(p, { energy: [], actions: [], events: [], firstAudioTime: undefined, captureStart: performance.now(),
      pending: config.actions, paused: undefined, stopAfter: config.stopAfter, observationDone: false, longTasks: [] });
  }, config);
  await button('播放').click();
  if (config.pause) {
    await page.waitForFunction(() => window.__speedProbe.paused?.start !== undefined);
    await button('播放').waitFor();
    await setRate(125);
    if (config.countIn) await button('预备一小节').click();
    await button('播放').click();
    if (config.countIn) {
      await page.locator('.transport-position strong').filter({ hasText: '预备拍…' }).waitFor();
      await page.locator('.transport-position strong').filter({ hasText: '正在练习' }).waitFor({ timeout: 7000 });
      await page.evaluate(() => { window.__speedProbe.paused.end = window.__speedProbe.context.currentTime; });
    }
  }
  await page.waitForFunction(() => window.__speedProbe.observationDone, null, { timeout: 15000 });
  const record = await snapshot(), analysis = analyze(record, Boolean(config.pause));
  assert.deepEqual(record.errors, []);
  assert.ok(analysis.worstLowRmsMs < result.maximumLowRmsMs,
    `${config.id}: ${analysis.worstLowRmsMs} ms of silent PCM before the next attack`);
  assert.ok(analysis.maximumUnobservedMs < 30, `${config.id}: missing PCM observation for ${analysis.maximumUnobservedMs}ms`);
  assert.ok(analysis.scoreTickMonotonic, `${config.id}: speed must keep the current musical tick`);
  assert.ok(analysis.postActionObservations > 50, 'The final intervention needs continued PCM observations');
  assert.ok(record.actions.length >= config.actions.length);
  const attacks = record.events.filter(e => e.direction === 'receive' && e.data.cmd === 'alphaSynth.midiEventsPlayed')
    .flatMap(e => e.data.events);
  const firstTick = config.late ? 172800 : 0;
  assert.ok(attacks.every(event => event.tick === firstTick), `${config.id}: no next note may mask the held-voice test`);
  let nextAttack;
  if (config.id === 'percent50' || config.id === 'fixed30') {
    await page.waitForFunction(() => window.__speedProbe.position?.currentTick >= 4020, null, { timeout: 9000 });
    const after = await snapshot();
    const noteEvents = after.events.filter(e => e.data.cmd === 'alphaSynth.midiEventsPlayed')
      .flatMap(e => e.data.events.map(note => ({ ...note, audioTime: e.audioTime })));
    const first = noteEvents.find(n => n.tick === 0), next = noteEvents.find(n => n.tick === 3840);
    assert.ok(first && next && Number.isFinite(first.noteKey) && first.noteKey === next.noteKey);
    const action = record.actions[0];
    const expectedMs = (next.tick - action.scoreTick) * 60000 / (960 * 30);
    // Worker events can arrive during synthesis lookahead. Measure the audible
    // transient on the PCM clock, using MIDI only for note identity and tick.
    const envelope = after.energy.filter(f => f.audioTime > action.audioTime + .1);
    const onset = envelope.find(f => f.rms >= .008);
    assert.ok(onset, 'Second steel-string attack is absent from PCM');
    const elapsedMs = (onset.audioTime - action.audioTime) * 1000;
    assert.ok(Math.abs(expectedMs - elapsedMs) < 120, 'Following attack must use the selected tempo');
    nextAttack = { first, next, expectedMs, elapsedMs, envelope };
  }
  result.trials.push({ id: config.id, mode: config.mode || 'percent', late: Boolean(config.late), pausedOrLive: config.pause ? 'pause/resume' : 'live',
    actions: record.actions, beforeRms: record.actions[0]?.beforeRms ?? analysis.maximumRms,
    ...analysis, attacks, nextAttack, noNewAttackBeforeEnd: true, unitSampleAgeVerified: true,
    paused: record.paused, captureEnd: record.captureEnd, firstAudioTime: record.firstAudioTime,
    sampleAgeEvidence: 'Exact historical sample age is checked by pinned-method unit regressions. Native observations check musical tick and PCM continuity, not sub-sample phase equivalence.',
    positions: record.events.filter(e => e.direction === 'receive' && e.data.cmd === 'alphaSynth.positionChanged').map(e => e.data.args),
    energy: record.energy, mainThreadLongestTaskMs: Math.max(0, ...record.mainThreadLongTasks.map(task => task.duration)) });
  result.checks[config.id] = true;
  await button('停止').click();
}

try {
  app = await electron.launch({ executablePath: packaged ? path.join(root, 'release/弦间/弦间.exe') : createRequire(import.meta.url)('electron'),
    args: packaged ? [] : [root], env, timeout: 30000 });
  assert.equal(await app.evaluate(({ app }) => app.isPackaged), packaged);
  // Chromium fetches worklet modules outside Playwright's page routes. Serve
  // this observer from the same origin as the real player without changing CSP.
  const meterName = '__speed-meter-' + crypto.randomUUID() + '.js';
  const probePath = path.join(packaged ? path.join(appRoot, 'dist') : process.env.GUITAR_TEST_DIST, meterName);
  await writeFile(probePath, meterSource, { flag: 'wx' });
  meterFile = probePath;
  page = await app.firstWindow(); await page.locator('.version').waitFor();
  await page.addInitScript(meterName => {
    const p = window.__speedProbe = { energy: [], events: [], actions: [], errors: [], pending: [], longTasks: [], worklets: 0 };
    new PerformanceObserver(list => p.longTasks.push(...list.getEntries().map(entry => ({ start: entry.startTime, duration: entry.duration }))))
      .observe({ type: 'longtask', buffered: false });
    const connect = AudioNode.prototype.connect;
    AudioNode.prototype.connect = function(destination, ...rest) {
      const result = connect.call(this, destination, ...rest);
      if (this instanceof AudioWorkletNode && destination === this.context.destination) {
        const synth = this, context = this.context, generation = p.worklets = p.worklets + 1;
        p.context = context;
        context.audioWorklet.addModule(new URL(meterName, location.href).href).then(() => {
          if (generation !== p.worklets) return;
          p.tap?.disconnect(); p.silentGain?.disconnect();
          const tap = p.tap = new AudioWorkletNode(context, 'speed-energy-probe', { outputChannelCount: [2] });
          const silentGain = p.silentGain = context.createGain(); silentGain.gain.value = 0;
          connect.call(synth, tap); connect.call(tap, silentGain); connect.call(silentGain, context.destination);
          tap.port.onmessage = event => {
            if (generation !== p.worklets) return;
            const data = event.data;
            if (p.firstAudioTime === undefined && data.rms > 1e-5) p.firstAudioTime = data.audioTime;
            p.energy.push(data);
          };
        }).catch(error => p.errors.push(error.message));
      }
      return result;
    };
    const inputValue = (label, value) => {
      const input = document.querySelector(`[aria-label="${label}"]`);
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, String(value));
      input.dispatchEvent(new Event('input', { bubbles: true })); input.dispatchEvent(new Event('change', { bubbles: true }));
    };
    const NativeWorker = window.Worker;
    window.Worker = class extends NativeWorker {
      constructor(...args) {
        super(...args);
        this.addEventListener('message', event => {
          let data = event.data;
          if (!data?.cmd?.startsWith('alphaSynth.')) return;
          if (data.cmd === 'alphaSynth.midiEventsPlayed') data = { ...data,
            events: data.events.map(event => event instanceof Map ? Object.fromEntries(event) : event) };
          if (!/addSamples|sampleRequest|samplesPlayed/.test(data.cmd)) p.events.push({ at: performance.now(), audioTime: p.context?.currentTime, direction: 'receive', data });
          if (data.cmd !== 'alphaSynth.positionChanged') return;
          p.position = data.args;
          if (data.args.isSeek) return;
          const action = p.pending[0];
          if (action && data.args.currentTick >= action.tick) {
            p.pending.shift();
            const before = p.energy.at(-1);
            p.actions.push({ ...action, at: performance.now(), audioTime: p.context.currentTime,
              scoreTick: data.args.currentTick, beforeRms: before?.rms });
            if (action.kind === 'pause') {
              p.paused = { start: p.context.currentTime };
              document.querySelector('.play-button').click();
            } else if (action.kind === 'fixed') inputValue('播放 BPM', action.value);
            else if ([50, 75, 100].includes(action.value)) {
              [...document.querySelectorAll('.speed-presets button')].find(button => button.textContent === `${action.value}%`).click();
            } else inputValue('播放速度百分比', action.value);
          }
          if (!p.pending.length && p.actions.length && data.args.currentTick >= p.stopAfter) p.observationDone = true;
        });
      }
      postMessage(data, ...rest) {
        if (data?.cmd?.startsWith('alphaSynth.')) {
          p.worker = this;
          // Mark the actual resume dispatch, not the separate Playwright
          // command that precedes button actionability checks.
          if (data.cmd === 'alphaSynth.play' && p.paused && p.paused.end === undefined)
            p.paused.end = p.context.currentTime;
          if (!/addSamples|sampleRequest|samplesPlayed/.test(data.cmd)) p.events.push({ at: performance.now(), direction: 'send', data });
          if (data.cmd === 'alphaSynth.play') super.postMessage({ cmd: 'alphaSynth.setMidiEventsPlayedFilter', value: [128] });
        }
        return super.postMessage(data, ...rest);
      }
    };
  }, meterName);
  await page.reload(); await page.locator('.version').waitFor();
  page.on('pageerror', error => result.consoleErrors.push(error.message));
  page.on('console', entry => { if (entry.type() === 'error') result.consoleErrors.push(entry.text()); });
  await open(short);
  for (const [id, value, stopAfter] of [['percent50',50,1600], ['percent75',75,1700], ['percent83',83,1800], ['percent125',125,2100]]) {
    await runTrial({ id, actions: [{ tick: 1056, kind: 'percent', value }], stopAfter });
  }
  await runTrial({ id: 'fixed30', mode: 'fixed', actions: [{ tick: 1056, kind: 'fixed', value: 30 }], stopAfter: 1600 });
  await runTrial({ id: 'mixedRates', actions: [{ tick: 672, kind: 'percent', value: 50 },
    { tick: 960, kind: 'percent', value: 125 }, { tick: 1320, kind: 'percent', value: 75 }], stopAfter: 1900 });
  await runTrial({ id: 'pauseMixedRates', pause: true, actions: [{ tick: 672, kind: 'percent', value: 50 },
    { tick: 960, kind: 'pause' }, { tick: 1320, kind: 'percent', value: 75 }], stopAfter: 1900 });
  await runTrial({ id: 'countInResumesHeldNote', pause: true, countIn: true, actions: [{ tick: 672, kind: 'percent', value: 50 },
    { tick: 960, kind: 'pause' }, { tick: 1320, kind: 'percent', value: 75 }], stopAfter: 1900 });
  await open(late);
  await runTrial({ id: 'lateSpeedChange', late: true, actions: [{ tick: 173856, kind: 'percent', value: 50 }], stopAfter: 174400 });
  await open(loop); await stopAndReset(); await button('循环播放').click();
  await page.evaluate(() => { Object.assign(window.__speedProbe, { events: [], energy: [], pending: [{ tick: 528, kind: 'percent', value: 75 }],
    actions: [], paused: undefined, observationDone: false, stopAfter: 1000000 }); });
  await button('播放').click();
  await page.waitForFunction(() => {
    const p = window.__speedProbe, positions = p.events.filter(e => e.direction === 'receive' && e.data.cmd === 'alphaSynth.positionChanged').map(e => e.data.args);
    return positions.some((value, i) => i > 0 && positions[i - 1].currentTick > 7000 && value.currentTick < 500);
  }, null, { timeout: 12000 });
  assert.ok((await snapshot()).energy.some(f => f.rms > 1e-5)); result.checks.loopAfterSpeedChange = true;
  await button('停止').click();
  assert.deepEqual(result.consoleErrors, []);
  assert.equal(await hashFile(source), sourceHash); result.sourceUnchanged = true;
  await page.screenshot({ path: path.join(run, 'verified.png') });
} catch (error) {
  result.failure = error.stack; process.exitCode = 1;
  if (page && !page.isClosed()) { result.lastProbe = await snapshot().catch(e => ({ error: e.message }));
    await page.screenshot({ path: path.join(run, 'failure.png') }).catch(() => {}); }
} finally {
  await writeFile(path.join(run, 'result.json'), JSON.stringify(result, null, 2));
  if (!result.failure && packaged) await writeFile(path.join(output, 'speed-continuity-desktop.json'), JSON.stringify(result, null, 2));
  console.log(JSON.stringify({ run, checks: result.checks,
    trials: result.trials.map(t => ({ id: t.id, worstLowRmsMs: t.worstLowRmsMs, observations: t.observations })),
    failure: result.failure, errors: result.consoleErrors }, null, 2));
  try { await app?.close(); } finally {
    server?.httpServer.close();
    if (meterFile) await unlink(meterFile);
  }
}
