import { spawn } from 'node:child_process';
import { createRequire } from 'node:module';
import { createServer } from 'vite';

const require = createRequire(import.meta.url);
const server = await createServer();
await server.listen();
server.printUrls();
const env = { ...process.env, GUITAR_DEV_URL: 'http://127.0.0.1:5173' };
delete env.ELECTRON_RUN_AS_NODE;
const child = spawn(require('electron'), ['.'], { env, stdio: 'inherit', windowsHide: true });
child.on('close', async code => { await server.close(); process.exit(code || 0); });
process.on('SIGINT', () => child.kill());
