import { cp, mkdir, readFile, writeFile, rename, stat, realpath, rm } from 'node:fs/promises';
import { execFileSync } from 'node:child_process';
import path from 'node:path';

const root = process.cwd();
const dest = path.join(root, 'release', '弦间');
const app = path.join(dest, 'resources', 'app');
await stat(path.join(root, '.cache/frozen/recognizer/recognizer.exe')).catch(() => { throw new Error('先构建 Python worker：见 docs/design.md 中的打包命令'); });
await mkdir(app, { recursive: true });
// The runtime's default demo archive is unused once resources/app exists.
// Do not overwrite it: Windows can keep this archive open during local tests.
await cp(path.join(root, 'node_modules/electron/dist'), dest, { recursive: true, filter: file => path.basename(file) !== 'default_app.asar' });
await rename(path.join(dest, 'electron.exe'), path.join(dest, '弦间.exe'));
// Vite filenames change between builds. Remove only the verified generated
// output inside this package so old bundles do not accumulate in the release.
const generated = path.join(app, 'dist');
const actual = await realpath(generated).catch(error => { if (error.code !== 'ENOENT') throw error; });
if (actual) {
  const expected = path.join(await realpath(app), 'dist');
  if (actual !== expected || !actual.startsWith(path.join(await realpath(root), 'release') + path.sep)) throw new Error('Unexpected generated output location');
  await rm(actual, { recursive: true });
}
for (const folder of ['dist', 'electron', 'backend', 'src', 'docs']) await cp(path.join(root, folder), path.join(app, folder), { recursive: true, filter: file => !file.includes('__pycache__') });
const frozen = path.join(root, '.cache/frozen/recognizer');
await cp(frozen, path.join(app, 'backend/recognizer'), { recursive: true, filter: async source => {
  const sourceInfo = await stat(source);
  if (!sourceInfo.isFile()) return true;
  const target = path.join(app, 'backend/recognizer', path.relative(frozen, source));
  const targetInfo = await stat(target).catch(error => { if (error.code !== 'ENOENT') throw error; });
  // Windows holds running worker binaries open. Identical bytes need no write;
  // changed binaries still fail normally rather than replacing a live worker.
  if (targetInfo?.size === sourceInfo.size && (await readFile(source)).equals(await readFile(target))) return false;
  return true;
} });
for (const name of ['package.json', 'package-lock.json', 'README.md', 'THIRD_PARTY.md', 'requirements.txt', 'vite.config.ts', 'tsconfig.json', 'index.html']) await cp(path.join(root, name), path.join(app, name));
await cp(path.join(root, 'scripts'), path.join(app, 'scripts'), { recursive: true });
const python = execFileSync(process.env.GUITAR_PYTHON || 'python', ['-c', 'import sys;print(sys.executable)'], { encoding: 'utf8', windowsHide: true }).trim();
await writeFile(path.join(app, 'runtime.json'), JSON.stringify({ python, pythonPath: path.join(root, '.cache/python'), modelDir: path.join(root, '.cache/models/guitar-tab-omr') }, null, 2));
const licenses = path.join(app, 'licenses');
await mkdir(licenses, { recursive: true });
await cp(path.join(root, 'node_modules/@coderline/alphatab/LICENSE'), path.join(licenses, 'alphaTab-MPL-2.0.txt'));
for (const name of ['Meta-open-sound-CC0-LICENSE.txt', 'Sonivox-LICENSE.txt']) await cp(path.join(root, 'public/soundfont', name), path.join(licenses, name));
await cp(path.join(root, 'backend/licenses/PDF-to-GP5-MIT.txt'), path.join(licenses, 'PDF-to-GP5-MIT.txt'));
const pymupdf = execFileSync(python, ['-c', "import importlib.metadata as m;p=m.distribution('PyMuPDF');print(p.locate_file(next(f for f in p.files if str(f).endswith('/COPYING'))))"], { encoding: 'utf8', windowsHide: true }).trim();
await cp(pymupdf, path.join(licenses, 'PyMuPDF-AGPL.txt'));
await writeFile(path.join(dest, '使用说明.txt'), '双击「弦间.exe」启动。基础识谱与播放不需要 Node.js 或 Python。\r\n导入 PDF 后核对调弦、变调夹；时值完整的段落直接播放，估计节奏有明确提示。使用钢弦吉他采样音源。核对后用于循环、变速跟弹。\r\n模型识谱使用这台电脑已有的可选 Python 与模型缓存，不随基础包分发。\r\n乐谱与校正存放于 %APPDATA%\\弦间；源 PDF 不会修改。\r\n');
console.log(`已生成 ${dest}\\弦间.exe`);
