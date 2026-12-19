import { spawn } from 'node:child_process';
import { createRequire } from 'node:module';
import { existsSync } from 'node:fs';

if (!existsSync('dist/index.html')) {
  console.error('请先运行 npm run build');
  process.exit(1);
}
const require = createRequire(import.meta.url);
const env = { ...process.env };
delete env.ELECTRON_RUN_AS_NODE;
const child = spawn(require('electron'), ['.'], { env, stdio: 'inherit', windowsHide: true });
child.on('close', code => process.exit(code || 0));
