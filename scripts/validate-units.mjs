import { spawn } from 'node:child_process';
import { writeFile, readFile, readdir } from 'node:fs/promises';
import crypto from 'node:crypto';
import path from 'node:path';
import assert from 'node:assert/strict';
const root = process.cwd(), output = path.join(root, 'test-results/playback-corpus');
const version = JSON.parse(await readFile(path.join(root, 'package.json'), 'utf8')).version;
async function sourceHashes() {
  const files = ['backend', 'src', 'electron', 'tests'];
  const entries = (await Promise.all(files.map(folder => readdir(path.join(root, folder), { recursive: true })
    .then(names => names.filter(name => /\.(?:py|ts|vue|cjs|mjs|json)$/.test(name)).map(name => path.join(folder, name)))))).flat();
  entries.push('scripts/alphatab-worklet-patch.mjs','vite.config.ts','backend/licenses/alphaTab-worklet-source.txt','backend/licenses/alphaTab-pause-source.txt');
  entries.sort();
  return Object.fromEntries(await Promise.all(entries.map(async name => [name, crypto.createHash('sha256').update(await readFile(path.join(root, name))).digest('hex')])));
}
const before = await sourceHashes();
async function run(exe, args, filename, language) {
  const result = await new Promise((resolve, reject) => {
    const child = spawn(exe, args, { cwd: root, windowsHide: true, shell: false, env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' } });
    let log = '';
    child.stdout.on('data', b => { log += b.toString(); });
    child.stderr.on('data', b => { log += b.toString(); });
    child.on('error', reject); child.on('close', code => resolve({ code, log }));
  });
  await writeFile(path.join(output, filename), result.log);
  if (result.code) console.log(result.log.slice(-10000));
  assert.equal(result.code, 0, `${language} regression failed: ${filename}`);
  const passed = Number(language === 'typescript' ? /# pass (\d+)/.exec(result.log)?.[1] : /Ran (\d+) tests/.exec(result.log)?.[1]);
  assert.ok(passed > 0);
  console.log(`${language}: ${passed} passed`);
  return { passed, failed: 0 };
}
const [typescript, python] = await Promise.all([
  run(process.execPath, ['--import', 'tsx', '--test', ...['audition','features','geometry','guitar-audio','library','main','music','notation','recognition-job','storage','worklet'].map(name => `tests/${name}.test.ts`)], 'typescript-tests.tap', 'typescript'),
  run(process.env.GUITAR_PYTHON || 'python', ['-B','-m','unittest','discover','-s','tests','-p','test_*.py'], 'python-tests.txt','python'),
]);
assert.deepEqual(await sourceHashes(), before, 'Sources changed while regressions were running; rerun against the final sources');
await writeFile(path.join(output, 'unit-tests.json'), JSON.stringify({ version, typescript, python, sourceHashes: before }, null, 2));
