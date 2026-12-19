// Download the licensed samples only on explicit setup, never ship audio in Git.
import { cp, mkdir, readFile, stat } from 'node:fs/promises';
import { execFileSync } from 'node:child_process';
import assert from 'node:assert/strict';
import path from 'node:path';

const output = path.resolve('public/soundfont');
const expectedPcm = 'dc652ff35dcfffce61512ef90525018d6a6fc018ceb55c8f3d8569f3dcbe474e';
await mkdir(output, { recursive: true });
await cp('node_modules/@coderline/alphatab/dist/font', 'public/font', { recursive: true, force: false });

async function ready() {
  try {
    const current = JSON.parse(await readFile(path.join(output, 'meta-steel-manifest.json'), 'utf8'));
    return current.format === 'SF2' && current.sha256 === expectedPcm
      && (await stat(path.join(output, 'meta-steel-guitar.sf2'))).size === current.bytes;
  } catch (error) {
    if (error.code === 'ENOENT' || error instanceof SyntaxError) return false;
    throw error;
  }
}

if (!(await ready())) {
  if (!process.argv.includes('--fetch')) throw new Error('缺少本地音源，请先运行 npm run setup:assets');
  execFileSync(process.env.GUITAR_PYTHON || 'python',
    ['-X', 'utf8', 'scripts/build-steel-soundfont.py', '--fetch'], { stdio: 'inherit', windowsHide: true });
  await import('./predecode-steel-soundfont.mjs');
  assert.ok(await ready(), 'Generated guitar soundfont does not match the verified release');
}
