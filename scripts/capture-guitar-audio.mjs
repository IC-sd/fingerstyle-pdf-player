// Record real desktop Web Audio, using identical notes for both sound banks.
import { _electron as electron } from 'playwright';
import { createRequire } from 'node:module';
import { mkdir, mkdtemp, readFile, writeFile, readdir } from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';

const root = process.cwd(), output = path.join(root, 'test-results/guitar-audio');
await mkdir(output, { recursive: true });
const baseline = process.argv.includes('--baseline');
const label = baseline ? 'sonivox-1.5' : 'meta-steel-1.8';
const run = await mkdtemp(path.join(output, `${label}-`)), library = path.join(run, 'library');
await mkdir(library);
const scores = path.join(root, 'test-results/baseline-1.5/playback-corpus/scores');
let score;
for (const name of await readdir(scores)) {
  const candidate = JSON.parse(await readFile(path.join(scores, name), 'utf8'));
  if (candidate.fileName.includes('晴天')) { score = candidate; break; }
}
assert.ok(score);
// This fixture deliberately bypasses recognition migration: comparison must
// compare the bank and calibrated mix gain, preserving notes, tempo, capo,
// velocity and articulation.
score.recognizer = 'audio-comparison-fixture';
await writeFile(path.join(library, `${score.id}.json`), JSON.stringify(score));
await writeFile(path.join(library, `${score.id}.pdf`), await readFile(path.join('D:\\yingyong\\吉他', score.fileName)));
const env = { ...process.env, GUITAR_DATA_DIR: path.join(run, 'settings'), GUITAR_LIBRARY_DIR: library };
delete env.ELECTRON_RUN_AS_NODE; delete env.GUITAR_DEV_URL;
const result = { label, file: score.fileName, bars: [1, 2], bpm: score.bpm, program: 25, errors: [], fontRequests: [] };
result.guitarMixGain = baseline ? 1 : 3;
const appRoot = baseline ? path.join(root, 'test-results/audio-baseline-1.5/app') : path.join(root, 'release/弦间/resources/app');
const hash = file => readFile(file).then(bytes => crypto.createHash('sha256').update(bytes).digest('hex'));
result.notesSha256 = crypto.createHash('sha256').update(JSON.stringify(score.measures.slice(0, 2))).digest('hex');
result.frontendSha256 = await hash(path.join(appRoot, 'dist/index.html'));
result.soundfontSha256 = await hash(path.join(appRoot, 'dist/soundfont', baseline ? 'sonivox.sf2' : 'meta-steel-guitar.sf2'));
let app;
try {
  app = await electron.launch({
    executablePath: baseline ? createRequire(import.meta.url)('electron') : path.join(root, 'release/弦间/弦间.exe'),
    args: baseline ? [path.join(root, 'test-results/audio-baseline-1.5/app')] : [], env,
  });
  const page = await app.firstWindow();
  page.on('pageerror', e => result.errors.push(e.message));
  page.on('requestfinished', request => { if (/\.sf[23]$/.test(request.url())) result.fontRequests.push(request.url()); });
  await app.context().addInitScript(() => {
    const original = AudioNode.prototype.connect;
    const captures = new Map();
    AudioNode.prototype.connect = function (destination, ...args) {
      const value = original.call(this, destination, ...args);
      if (destination === this.context.destination) {
        let capture = captures.get(this.context);
        if (!capture) {
          capture = this.context.createMediaStreamDestination();
          captures.set(this.context, capture);
          const recording = { context: this.context, stream: capture.stream, chunks: [] };
          recording.recorder = new MediaRecorder(recording.stream, { mimeType: 'audio/webm;codecs=opus', audioBitsPerSecond: 256000 });
          recording.recorder.ondataavailable = e => { if (e.data.size) recording.chunks.push(e.data); };
          recording.recorder.start();
          window.__audioCapture = recording;
        }
        original.call(this, capture);
      }
      return value;
    };
  });
  await page.reload();
  await page.locator('.library-item').filter({ hasText: '晴天' }).click();
  await page.getByRole('heading', { name: /晴天/ }).waitFor();
  const settings = page.getByRole('dialog', { name: '乐谱设置', exact: true });
  if (await settings.count()) await settings.getByRole('button', { name: '关闭设置', exact: true }).click();
  for (const [name, value] of [['练习起点', 1], ['练习终点', 2]]) {
    const input = page.getByRole('spinbutton', { name, exact: true }); await input.fill(String(value)); await input.blur();
  }
  const loop = page.getByRole('button', { name: '循环播放', exact: true });
  if (await loop.getAttribute('aria-pressed') !== 'true') await loop.click();
  await page.waitForFunction(() => document.querySelector('.play-button')?.disabled === false, null, { timeout: 45000 });
  await page.getByRole('button', { name: '播放', exact: true }).click();
  const consent = page.getByRole('dialog', { name: baseline ? '识谱草稿试听' : '节奏待核对', exact: true });
  if (await consent.count()) await consent.getByRole('button', { name: baseline ? '开始试听' : '按估计节奏播放', exact: true }).click();
  await page.waitForFunction(() => document.querySelector('.measure-overlay.playing'));
  await page.waitForFunction(() => window.__audioCapture);
  await page.waitForTimeout(7000);
  result.audible = await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.isCurrentlyAudible());
  assert.equal(result.audible, true);
  const recording = await page.evaluate(async () => {
    const capture = window.__audioCapture;
    await new Promise(resolve => { capture.recorder.onstop = resolve; capture.recorder.stop(); });
    const blob = new Blob(capture.chunks, { type: 'audio/webm' });
    const decoded = await capture.context.decodeAudioData(await blob.arrayBuffer());
    const channels = decoded.numberOfChannels, frames = decoded.length;
    const buffer = new ArrayBuffer(44 + frames * channels * 2), view = new DataView(buffer);
    const string = (p, s) => { for (let i = 0; i < s.length; i++) view.setUint8(p + i, s.charCodeAt(i)); };
    string(0, 'RIFF'); view.setUint32(4, buffer.byteLength - 8, true); string(8, 'WAVE'); string(12, 'fmt ');
    view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, channels, true);
    view.setUint32(24, decoded.sampleRate, true); view.setUint32(28, decoded.sampleRate * channels * 2, true);
    view.setUint16(32, channels * 2, true); view.setUint16(34, 16, true); string(36, 'data'); view.setUint32(40, buffer.byteLength - 44, true);
    const data = Array.from({ length: channels }, (_, c) => decoded.getChannelData(c));
    let peak = 0, squares = 0;
    for (let i = 0; i < frames; i++) for (let c = 0; c < channels; c++) {
      const sample = Math.max(-1, Math.min(1, data[c][i]));
      peak = Math.max(peak, Math.abs(sample)); squares += sample * sample;
      view.setInt16(44 + (i * channels + c) * 2, Math.round(sample * 32767), true);
    }
    const bytes = new Uint8Array(buffer); let binary = '';
    for (let i = 0; i < bytes.length; i += 8192) binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
    return { base64: btoa(binary), channels, sampleRate: decoded.sampleRate, seconds: decoded.duration, peak, rms: Math.sqrt(squares / (frames * channels)) };
  });
  const { base64, ...stats } = recording;
  const wav = Buffer.from(base64, 'base64');
  await writeFile(path.join(output, `${label}.wav`), wav);
  Object.assign(result, stats, { wavSha256: crypto.createHash('sha256').update(wav).digest('hex') });
  assert.ok(stats.rms > 0.001 && stats.peak > 0.01);
  if (!baseline) assert.ok(stats.rms > .02 && stats.peak < .95, `Calibrated steel samples must be audible without clipping: rms=${stats.rms}, peak=${stats.peak}`);
  assert.ok(result.fontRequests.some(url => url.endsWith(baseline ? '/sonivox.sf2' : '/meta-steel-guitar.sf2')));
  assert.deepEqual(result.errors, []);
  await page.getByRole('button', { name: '停止', exact: true }).click();
} catch (error) { result.failure = error.stack; throw error; }
finally { await app?.close(); await writeFile(path.join(output, `${label}.json`), JSON.stringify(result, null, 2)); }
console.log(JSON.stringify(result));
