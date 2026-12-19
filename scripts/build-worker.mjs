import { spawn } from 'node:child_process';
import { access, mkdir } from 'node:fs/promises';
import path from 'node:path';
const root = process.cwd(), python = process.env.GUITAR_PYTHON || 'python';
const deps = path.join(root, '.cache/build-python'), temp = path.join(root, '.cache/pip-temp');
await mkdir(temp, { recursive: true });
const env = { ...process.env, PYTHONPATH: deps, TEMP: temp, TMP: temp };
function run(args) {
  return new Promise((resolve, reject) => {
    const worker = spawn(python, args, { cwd: root, env, windowsHide: true, shell: false, stdio: 'inherit' });
    worker.on('error', reject);
    worker.on('exit', code => code === 0 ? resolve() : reject(new Error(`Python worker build exited ${code}`)));
  });
}
try { await access(path.join(deps, 'PyInstaller')); }
catch { await run(['-m', 'pip', 'install', '--target', deps, '--cache-dir', '.cache/pip', 'pyinstaller==6.22.3']); }
await run(['-m', 'PyInstaller', '--clean', '--noconfirm', '--onedir', '--console', '--distpath', '.cache/frozen', '--workpath', '.cache/build', '--specpath', '.cache', '--name', 'recognizer',
  '--add-data', `${path.join(root, 'backend/assets')}:assets`, '--add-data', `${path.join(root, 'backend/text_ocr.ps1')}:.`,
  ...['torch', 'timm', 'torchvision', 'scipy', 'matplotlib', 'pandas', 'tkinter'].flatMap(name => ['--exclude-module', name]), 'backend/entry.py']);
await run(['-B', 'scripts/verify_worker.py']);
