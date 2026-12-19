import { packagedWorkerHash } from './desktop-provenance.mjs';
// Measure rendered desktop PCM under UI pressure; probes never alter shipped files.
import { _electron as electron } from 'playwright';
import { mkdir, mkdtemp, readFile, readdir, writeFile } from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';

const root = process.cwd(), output = path.join(root, 'test-results/continuity');
const appRoot = path.join(root, 'release/弦间/resources/app');
const version = JSON.parse(await readFile(path.join(appRoot, 'package.json'), 'utf8')).version;
const baseline = process.argv.includes('--baseline'), probe = process.argv.includes('--probe-worklet');
assert.ok(!(baseline && probe));
const label = baseline ? 'baseline-demo1' : probe ? 'worklet-probe' : version;
await mkdir(output, { recursive: true });
const run = await mkdtemp(path.join(output, `${label}-`)), library = path.join(run, 'library');
await mkdir(library);
const hash = async file => crypto.createHash('sha256').update(await readFile(file)).digest('hex');
const house = JSON.parse(await readFile(path.join(root, 'test-results/playback-corpus/scores/score-26.json'), 'utf8'));
assert.ok(house.fileName.includes('I+Really+Want'));
const source = path.join('D:\\yingyong\\吉他', house.fileName), sourceSha256 = await hash(source);
const fixture = { ...house, recognizer: 'audio-continuity-fixture', name: '音频连续性验证', bpm: 120,
  capo: 0, settingsConfirmed: true, settingsIssues: [], navigationNotice: false, jumps: [], history: undefined,
  measures: house.measures.slice(0, 64).map((measure, index) => ({ id: `continuity-${index}`, index, number: index + 1,
    page: measure.page, staff: measure.staff, bbox: measure.bbox, meter: [4, 4], status: 'ready', confirmed: true, issues: [], unresolved: [], source: 'manual',
    beats: Array.from({ length: 8 }, (_, beat) => ({ offset: beat / 2, duration: .5, denominator: 8, dotted: false,
      notes: [1, 2, 3, 4, 5, 6].map(string => ({ string, fret: 0, bbox: measure.bbox })), x: measure.bbox[0] + beat,
      hammerToNext: false })) })) };
fixture.pages = fixture.pages.map(page => ({ ...page, measureIds: fixture.measures.filter(m => m.page === page.index).map(m => m.id) }));
await writeFile(path.join(library, `${fixture.id}.json`), JSON.stringify(fixture));
await writeFile(path.join(library, `${fixture.id}.pdf`), await readFile(source));
const stored = await hash(path.join(library, `${fixture.id}.json`));
const assets = path.join(appRoot, 'dist/assets');
const entryName = (await readdir(assets)).find(name => /^index-.*\.js$/.test(name));
assert.ok(entryName);
const entry = path.join(assets, entryName), entryBefore = await hash(entry);
const env = { ...process.env, GUITAR_DATA_DIR: path.join(run, 'settings'), GUITAR_LIBRARY_DIR: library };
delete env.ELECTRON_RUN_AS_NODE; delete env.GUITAR_DEV_URL;
const result = { version, label, packaged: true, routeOverride: probe, frontendSha256: await hash(path.join(appRoot, 'dist/index.html')),
  entrySha256: entryBefore, fixture: { measures: 64, bpm: 120, eighthNoteChords: true, rests: 0 }, errors: [] };
result.workerSha256 = await packagedWorkerHash();
let app, page;
try {
  app = await electron.launch({ executablePath: path.join(root, 'release/弦间/弦间.exe'), env, timeout: 30000 });
  const context = app.context();
  if (probe) {
    const original = await readFile(entry, 'utf8');
    const regex = /outputMode:([A-Za-z_$][\w$]*)\.WebAudioScriptProcessor(?=[,}])/g;
    const matches = [...original.matchAll(regex)];
    assert.equal(matches.length, 1, 'Probe must change only the application output setting');
    const body = original.replace(regex, 'outputMode:$1.WebAudioAudioWorklets,bufferTimeInMilliseconds:2000');
    result.probeEntrySha256 = crypto.createHash('sha256').update(body).digest('hex');
    await context.route(`**/assets/${entryName}`, route => route.fulfill({ status: 200, contentType: 'text/javascript', body }));
  }
  await context.addInitScript(() => {
    const metrics = window.__continuity = { contexts: [], worklets: [], callbackTimes: [], longTasks: [], pressure: [], captureErrors: [] };
    try { new PerformanceObserver(list => { for (const e of list.getEntries()) metrics.longTasks.push({ start: e.startTime, duration: e.duration }); }).observe({ type: 'longtask', buffered: true }); } catch { }
    const OriginalContext = window.AudioContext;
    window.AudioContext = class extends OriginalContext {
      constructor(...args) {
        super(...args);
        const info = { sampleRate: this.sampleRate, state: this.state };
        metrics.contexts.push(info); this.addEventListener('statechange', () => { info.state = this.state; });
        if (this.audioWorklet) {
          const add = this.audioWorklet.addModule.bind(this.audioWorklet);
          this.audioWorklet.addModule = (...params) => {
            const item = { url: String(params[0]), state: 'loading' }; metrics.worklets.push(item);
            return add(...params).then(value => { item.state = 'ready'; return value; }, error => { item.state = 'error'; item.error = String(error); throw error; });
          };
        }
        const create = this.createScriptProcessor.bind(this);
        this.createScriptProcessor = (...params) => {
          const node = create(...params);
          node.addEventListener('audioprocess', e => { metrics.callbackTimes.push({ wall: performance.now(), playbackTime: e.playbackTime, frames: e.outputBuffer.length }); });
          return node;
        };
      }
    };
    const original = AudioNode.prototype.connect, captures = new Map();
    AudioNode.prototype.connect = function(destination, ...args) {
      const value = original.call(this, destination, ...args);
      if (destination === this.context.destination) {
        let capture = captures.get(this.context);
        if (!capture) {
          capture = this.context.createMediaStreamDestination(); captures.set(this.context, capture);
          const recording = { context: this.context, stream: capture.stream, chunks: [] };
          recording.recorder = new MediaRecorder(recording.stream, { mimeType: 'audio/webm;codecs=opus', audioBitsPerSecond: 256000 });
          recording.recorder.ondataavailable = e => { if (e.data.size) recording.chunks.push(e.data); };
          recording.recorder.onerror = e => metrics.captureErrors.push(String(e.error || e));
          recording.recorder.start(); window.__audioCapture = recording;
        }
        original.call(this, capture);
      }
      return value;
    };
  });
  page = await app.firstWindow();
  page.on('pageerror', e => result.errors.push(e.message));
  page.on('console', e => { if (e.type() === 'error') result.errors.push(e.text()); });
  await page.reload();
  await page.locator('.library-item').filter({ hasText: fixture.name }).click();
  await page.getByRole('heading', { name: fixture.name, exact: true }).waitFor();
  await page.waitForFunction(() => document.querySelector('.play-button')?.disabled === false, null, { timeout: 90000 });
  await page.getByRole('button', { name: '播放', exact: true }).click();
  await page.waitForFunction(() => window.__audioCapture, null, { timeout: 15000 });
  await page.evaluate(() => {
    window.__continuity.phaseStart = performance.now();
    window.__pressureDelay = setTimeout(() => {
      window.__pressureTimer = setInterval(() => {
        const start = performance.now(); while (performance.now() - start < 180) { /* realistic long main-thread stall */ }
        window.__continuity.pressure.push({ start, duration: performance.now() - start });
      }, 650);
    }, 1000);
  });
  for (let i = 0; i < 12; i++) {
    await page.waitForTimeout(1000);
    if (i % 2 === 1) await app.evaluate(({ BrowserWindow }, width) => BrowserWindow.getAllWindows()[0].setSize(width, 960), i % 4 === 1 ? 1380 : 1440);
  }
  const recording = await page.evaluate(async () => {
    clearTimeout(window.__pressureDelay); clearInterval(window.__pressureTimer);
    const metrics = window.__continuity;
    metrics.phaseEnd = performance.now();
    const capture = window.__audioCapture;
    await new Promise(resolve => { capture.recorder.onstop = resolve; capture.recorder.stop(); });
    const decoded = await capture.context.decodeAudioData(await new Blob(capture.chunks, { type: 'audio/webm' }).arrayBuffer());
    const channels = decoded.numberOfChannels, frames = decoded.length, rate = decoded.sampleRate;
    const data = Array.from({ length: channels }, (_, c) => decoded.getChannelData(c));
    const binFrames = Math.round(rate * .01), rms = [];
    let peak = 0;
    for (let start = 0; start < frames; start += binFrames) {
      let sum = 0, count = 0;
      for (let i = start; i < Math.min(frames, start + binFrames); i++) for (const values of data) { const n = values[i]; sum += n * n; count++; peak = Math.max(peak, Math.abs(n)); }
      rms.push(Math.sqrt(sum / count));
    }
    function gaps(threshold) {
      let length = 0, worst = 0, total = 0; const runs = [];
      for (let i = 100; i < rms.length - 10; i++) {
        if (rms[i] < threshold) { length++; total++; worst = Math.max(worst, length); }
        else if (length) { if (length >= 3) runs.push({ startMs: (i - length) * 10, durationMs: length * 10 }); length = 0; }
      }
      if (length >= 3) runs.push({ startMs: (rms.length - 10 - length) * 10, durationMs: length * 10 });
      return { threshold, lowRmsMs: total * 10, worstLowRmsMs: worst * 10, runs };
    }
    const buffer = new ArrayBuffer(44 + frames * channels * 2), view = new DataView(buffer);
    const string = (p, s) => { for (let i = 0; i < s.length; i++) view.setUint8(p + i, s.charCodeAt(i)); };
    string(0, 'RIFF'); view.setUint32(4, buffer.byteLength - 8, true); string(8, 'WAVEfmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, channels, true);
    view.setUint32(24, rate, true); view.setUint32(28, rate * channels * 2, true); view.setUint16(32, channels * 2, true); view.setUint16(34, 16, true); string(36, 'data'); view.setUint32(40, buffer.byteLength - 44, true);
    for (let i = 0; i < frames; i++) for (let c = 0; c < channels; c++) view.setInt16(44 + (i * channels + c) * 2, Math.round(Math.max(-1, Math.min(1, data[c][i])) * 32767), true);
    const bytes = new Uint8Array(buffer); let binary = ''; for (let i = 0; i < bytes.length; i += 8192) binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
    const callbacks = metrics.callbackTimes.filter(c => c.wall >= metrics.phaseStart + 1000 && c.wall <= metrics.phaseEnd);
    return { base64: btoa(binary), seconds: decoded.duration, sampleRate: rate, channels, peak,
      rms: Math.sqrt(data.reduce((sum, channel) => sum + channel.reduce((n, v) => n + v * v, 0), 0) / (frames * channels)),
      silence: gaps(1e-5), relativeSilence: gaps(Math.max(1e-5, Math.max(...rms) * .001)),
      callbackCount: callbacks.length, maxCallbackIntervalMs: callbacks.length > 1 ? Math.max(...callbacks.slice(1).map((c, i) => c.wall - callbacks[i].wall)) : null,
      metrics, transport: document.querySelector('.transport-position small')?.textContent,
      highlighted: Boolean(document.querySelector('.measure-overlay.playing')) };
  });
  const { base64, ...stats } = recording;
  const wav = Buffer.from(base64, 'base64'); await writeFile(path.join(output, `${label}.wav`), wav);
  Object.assign(result, stats, { wavSha256: crypto.createHash('sha256').update(wav).digest('hex') });
  assert.ok(stats.rms > .001, 'Continuous no-rest fixture must have actual PCM energy');
  assert.ok(stats.highlighted);
  await page.getByRole('button', { name: '停止', exact: true }).click();
  assert.equal(await hash(source), sourceSha256); assert.equal(await hash(entry), entryBefore);
  assert.equal(await hash(path.join(library, `${fixture.id}.json`)), stored);
  result.shippedFilesUnchanged = true; result.sourcePdfUnchanged = true;
} catch (error) {
  result.failure = error.stack;
  if (page) result.failureMetrics = await page.evaluate(() => window.__continuity).catch(() => undefined);
  throw error;
} finally {
  await app?.close(); await writeFile(path.join(output, `${label}.json`), JSON.stringify(result, null, 2));
}
console.log(JSON.stringify({ label, version, seconds: result.seconds, silence: result.silence, relativeSilence: result.relativeSilence,
  maxCallbackIntervalMs: result.maxCallbackIntervalMs, worklets: result.metrics?.worklets, contexts: result.metrics?.contexts, errors: result.errors }));
