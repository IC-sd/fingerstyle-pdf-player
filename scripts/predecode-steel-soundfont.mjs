// Decode recordings at build time: the player should not spend ~37 seconds
// decoding 375 Vorbis files on every launch. Keep original sample rate/pitch.
import { readFile, writeFile, mkdir, copyFile, unlink } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import assert from 'node:assert/strict';
import path from 'node:path';

const root = process.cwd(), folder = path.join(root, 'public/soundfont');
const source = await readFile(path.join(root, 'node_modules/@coderline/alphatab/dist/alphaTab.core.mjs'), 'utf8');
const { BuildHydra, BuildBuffer } = await import('data:text/javascript;base64,' + Buffer.from(source + '\nexport {Hydra as BuildHydra, ByteBuffer as BuildBuffer};').toString('base64'));
const manifest = JSON.parse(await readFile(path.join(folder, 'meta-steel-manifest.json'), 'utf8'));
assert.equal(manifest.format, 'SF3', 'First run build-steel-soundfont.py to rebuild the source SF3');
const compressed = await readFile(path.join(folder, manifest.file));
const hash = b => createHash('sha256').update(b).digest('hex');
assert.equal(hash(compressed), manifest.sha256);
const reference = path.join(root, '.cache/reference/Meta-open-sound');
await mkdir(reference, { recursive: true });
await copyFile(path.join(folder, manifest.file), path.join(reference, 'meta-steel-original.sf3'));
await writeFile(path.join(reference, 'sf3-manifest.json'), JSON.stringify(manifest, null, 2));
const chunks = (b, start = 12, end = b.length) => {
  const result = new Map();
  for (let p = start; p + 8 <= end;) {
    const tag = b.toString('ascii', p, p + 4), size = b.readUInt32LE(p + 4), data = b.subarray(p + 8, p + 8 + size);
    result.set(tag, data); p += 8 + size + (size & 1);
  }
  return result;
};
const chunk = (tag, data) => { const h = Buffer.alloc(8); h.write(tag); h.writeUInt32LE(data.length, 4); return Buffer.concat([h, data, Buffer.alloc(data.length & 1)]); };
const lists = new Map();
for (let p = 12; p + 8 <= compressed.length;) {
  const size = compressed.readUInt32LE(p + 4), data = compressed.subarray(p + 8, p + 8 + size);
  if (compressed.toString('ascii', p, p + 4) === 'LIST') lists.set(data.toString('ascii', 0, 4), chunks(data, 4));
  p += 8 + size + (size & 1);
}
const hydra = new BuildHydra(); hydra.load(BuildBuffer.fromBuffer(new Uint8Array(compressed)));
const headers = Buffer.from(lists.get('pdta').get('shdr'));
const pcmChunks = [], entries = [...manifest.samples, ...manifest.percussion.samples];
let offset = 0, maxQuantizationError = 0, clippedSamples = 0;
const pcmGain = .5; // Fixed headroom for Vorbis overshoots; compensated by player mix.
const started = performance.now();
for (let i = 0; i < hydra.sHdrs.length - 1; i++) {
  const h = hydra.sHdrs[i], samples = hydra.decodeSamples(h.start, h.end, true);
  const pcm = Buffer.alloc(samples.length * 2);
  for (let j = 0; j < samples.length; j++) {
    assert.ok(Number.isFinite(samples[j]));
    if (Math.abs(samples[j] * pcmGain) > 1) clippedSamples++;
    const value = Math.round(Math.max(-1, Math.min(1, samples[j] * pcmGain)) * 32767);
    pcm.writeInt16LE(value, j * 2);
    maxQuantizationError = Math.max(maxQuantizationError, Math.abs(samples[j] * pcmGain - value / 32767));
  }
  const p = i * 46;
  headers.writeUInt32LE(offset, p + 20); headers.writeUInt32LE(offset + samples.length, p + 24);
  headers.writeUInt32LE(offset, p + 28); headers.writeUInt32LE(offset, p + 32);
  headers.writeUInt16LE(1, p + 44);
  const entry = entries.find(e => e.sampleId === i);
  Object.assign(entry, { pcmStart: offset, pcmFrames: samples.length, pcmSha256: hash(pcm) });
  pcmChunks.push(pcm, Buffer.alloc(92)); offset += samples.length + 46;
  if ((i + 1) % 75 === 0) console.log(`Predecoded ${i + 1}/407`);
}
headers.writeUInt32LE(offset, headers.length - 26); headers.writeUInt32LE(offset, headers.length - 22);
const infos = lists.get('INFO'); infos.set('ifil', Buffer.from([2, 0, 1, 0]));
lists.get('pdta').set('shdr', headers);
const body = Buffer.concat([Buffer.from('sfbk'),
  chunk('LIST', Buffer.concat([Buffer.from('INFO'), ...Array.from(infos, ([k, v]) => chunk(k, v))])),
  chunk('LIST', Buffer.concat([Buffer.from('sdta'), chunk('smpl', Buffer.concat(pcmChunks))])),
  chunk('LIST', Buffer.concat([Buffer.from('pdta'), ...Array.from(lists.get('pdta'), ([k, v]) => chunk(k, v))])),
]);
const file = chunk('RIFF', body), fileName = 'meta-steel-guitar.sf2';
Object.assign(manifest, { file: fileName, format: 'SF2', bytes: file.length, sha256: hash(file),
  compressedSourceSha256: hash(compressed),
  sourceFormat: 'Original mono OGG decoded once at build time to 48 kHz signed 16-bit PCM; fixed 6 dB conversion headroom, no resampling, per-note normalization or sample loops',
  predecode: { decoder: '@coderline/alphatab 1.8.4 Vorbis', seconds: (performance.now() - started) / 1000, pcmGain, maxQuantizationError, clippedSamples },
});
assert.equal(clippedSamples, 0);
assert.ok(maxQuantizationError <= 1 / 32767);
await writeFile(path.join(folder, fileName), file);
await writeFile(path.join(folder, 'meta-steel-manifest.json'), JSON.stringify(manifest, null, 2) + '\n');
await unlink(path.join(folder, 'meta-steel-guitar.sf3'));
console.log(JSON.stringify({ file: fileName, bytes: file.length, sha256: manifest.sha256, predecode: manifest.predecode }));
