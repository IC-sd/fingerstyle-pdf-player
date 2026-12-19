// Read-only engine audit. Re-export alphaTab internals in memory for validation;
// the shipped dependency and application are never patched.
import assert from 'node:assert/strict';
import { readFile, writeFile, mkdir } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import path from 'node:path';

const root = process.cwd();
const source = await readFile(path.join(root, 'node_modules/@coderline/alphatab/dist/alphaTab.core.mjs'), 'utf8');
const debugModule = source + '\nexport { Hydra as AuditHydra, TinySoundFont as AuditSynth, ByteBuffer as AuditBuffer };\n';
const { AuditHydra, AuditSynth, AuditBuffer } = await import('data:text/javascript;base64,' + Buffer.from(debugModule).toString('base64'));
const manifest = JSON.parse(await readFile(path.join(root, 'public/soundfont/meta-steel-manifest.json'), 'utf8'));
const bytes = await readFile(path.join(root, 'public/soundfont', manifest.file));
const hash = value => createHash('sha256').update(value).digest('hex');
assert.equal(hash(bytes), manifest.sha256);
const start = performance.now();
const hydra = new AuditHydra();
hydra.load(AuditBuffer.fromBuffer(new Uint8Array(bytes)));
const synth = new AuditSynth(48000);
synth.setOutput(0, 48000, 0);
synth.loadPresets(hydra, new Set([25, 26, 27, 28, 29, 30]), new Set([38, 43, 76, 77]), false);
const loadSeconds = (performance.now() - start) / 1000;
const guitarRegions = synth.presets.filter(p => p.bank === 0).flatMap(p => p.regions);
assert.equal(guitarRegions.length, 375);
for (const region of guitarRegions) {
  assert.ok(region.samples.length > 48000, 'A real recorded note must decode beyond one second');
  assert.ok(region.samples.every(Number.isFinite), 'Decoded OGG contains invalid samples');
  assert.equal(region.loopMode, 0);
  assert.ok(Math.abs(region.ampEnv.release - .05) < .0001);
}
const decodedFrames = guitarRegions.reduce((sum, region) => sum + region.samples.length, 0);
// Vorbis decoder output can include the final padded block; the Ogg granule
// counts in the source manifest specify the trimmed recording duration.
assert.ok(decodedFrames >= manifest.guitarDecodedFrames);
const render = frames => {
  const output = new Float32Array(frames * 2);
  synth.synthesize(output, 0, frames);
  assert.ok(output.every(Number.isFinite));
  return output;
};
const clips = [], observations = [];
const roots = [64, 59, 55, 50, 45, 40];
for (let string = 1; string <= 6; string++) {
  for (const velocity of [40, 80, 115]) {
    const presetIndex = synth.presets.findIndex(p => p.bank === 0 && p.presetNumber === 24 + string);
    synth.channelSetPresetIndex(string - 1, presetIndex);
    synth.channelSetMixVolume(string - 1, 1);
    synth.channelNoteOn(string - 1, roots[string - 1], velocity / 127);
    const held = render(24000);
    synth.channelNoteOff(string - 1, roots[string - 1]);
    const released = render(7200);
    const peak = Math.max(...held.subarray(0, 65536).map(Math.abs));
    const rms = Math.sqrt(held.reduce((sum, n) => sum + n * n, 0) / held.length);
    assert.ok(peak > .001 && rms > .0001, `No recorded pluck on string ${string}, velocity ${velocity}`);
    observations.push({ string, program: 24 + string, key: roots[string - 1], velocity, peak, rms });
    clips.push(held, released);
  }
}
// Same MIDI pitch on two strings must select different physical recordings.
const highE64 = synth.presets[0].regions.find(r => r.loKey <= 64 && r.hiKey >= 64 && r.loVel <= 80 && r.hiVel >= 80);
const b64 = synth.presets[1].regions.find(r => r.loKey <= 64 && r.hiKey >= 64 && r.loVel <= 80 && r.hiVel >= 80);
assert.notEqual(highE64.samples, b64.samples);
assert.notEqual(hash(Buffer.from(highE64.samples.buffer)), hash(Buffer.from(b64.samples.buffer)));
const frameCount = clips.reduce((sum, samples) => sum + samples.length / 2, 0);
const wav = Buffer.alloc(44 + frameCount * 4);
wav.write('RIFF'); wav.writeUInt32LE(wav.length - 8, 4); wav.write('WAVEfmt ', 8);
wav.writeUInt32LE(16, 16); wav.writeUInt16LE(1, 20); wav.writeUInt16LE(2, 22);
wav.writeUInt32LE(48000, 24); wav.writeUInt32LE(192000, 28); wav.writeUInt16LE(4, 32); wav.writeUInt16LE(16, 34);
wav.write('data', 36); wav.writeUInt32LE(wav.length - 44, 40);
let cursor = 44;
for (const clip of clips) for (const sample of clip) {
  wav.writeInt16LE(Math.round(Math.max(-1, Math.min(1, sample)) * 32767), cursor);
  cursor += 2;
}
const outputDir = path.join(root, 'test-results/guitar-audio');
await mkdir(outputDir, { recursive: true });
await writeFile(path.join(outputDir, 'meta-steel-strings-direct.wav'), wav);
const report = { scope: 'Offline alphaTab 1.8.4 native synth; separate from actual application playback recording',
  soundfontSha256: manifest.sha256, originalGuitarSamplesDecoded: guitarRegions.length, decodedFrames,
  loadSeconds, samePitchDifferentStringsVerified: true, observations,
  wavFile: 'meta-steel-strings-direct.wav', wavSha256: hash(wav) };
await writeFile(path.join(outputDir, 'meta-steel-synth-audit.json'), JSON.stringify(report, null, 2));
console.log(JSON.stringify({ ...report, observations: `${observations.length} plucks all audible in offline waveform` }));
