import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { EventEmitter } from 'node:events';
import { createRequire } from 'node:module';
import path from 'node:path';
import vm from 'node:vm';

const require = createRequire(import.meta.url);

async function launch(primary: boolean) {
  const calls: string[] = [], app = new EventEmitter() as EventEmitter & Record<string, any>;
  app.isPackaged = false;
  app.getPath = () => 'unused-test-data';
  app.setPath = () => {};
  app.requestSingleInstanceLock = () => { calls.push('lock'); return primary; };
  app.quit = () => calls.push('quit');
  let ready: (() => Promise<void>) | undefined;
  app.whenReady = () => ({ then: (callback: () => Promise<void>) => { ready = callback; } });
  const handlers = new Map<string, (...args: any[]) => any>();
  let minimized = true;
  const window = Object.assign(new EventEmitter(), {
    webContents: Object.assign(new EventEmitter(), {
      setWindowOpenHandler() {}, getURL() { return 'guitar://app/'; },
      session: { setPermissionRequestHandler() {} }, isDestroyed() { return false; }, send() {},
    }),
    isDestroyed: () => false,
    isMinimized: () => minimized,
    restore: () => { calls.push('restore'); minimized = false; },
    show: () => calls.push('show'), focus: () => calls.push('focus'),
    loadURL: async () => calls.push('load'), close: () => calls.push('close'),
  });
  const electron = {
    app, BrowserWindow: class { constructor() { calls.push('window'); return window; } },
    ipcMain: { handle(name: string, callback: (...args: any[]) => any) { handlers.set(name, callback); } },
    dialog: {}, protocol: { registerSchemesAsPrivileged() {}, handle() {} }, net: {},
  };
  const source = await readFile(path.resolve('electron/main.cjs'), 'utf8');
  vm.runInNewContext(source, {
    __dirname: path.resolve('electron'), process: { env: {} },
    require: (id: string) => id === 'electron' ? electron : id === './library.cjs' ? {
      Library: class { async init() { calls.push('init'); } },
    } : require(id),
  });
  return { calls, app, handlers, ready };
}

test('secondary Electron instances quit before library initialization or window creation', async () => {
  const instance = await launch(false);
  assert.deepEqual(instance.calls, ['lock', 'quit']);
  assert.equal(instance.ready, undefined);
  assert.equal(instance.handlers.size, 0);
});

test('primary Electron instance restores and focuses its existing window after another launch', async () => {
  const instance = await launch(true);
  await instance.ready?.();
  assert.deepEqual(instance.calls, ['lock', 'init', 'window', 'load']);
  instance.app.emit('second-instance');
  assert.deepEqual(instance.calls.slice(-3), ['restore', 'show', 'focus']);
  instance.app.emit('second-instance');
  assert.deepEqual(instance.calls.slice(-2), ['show', 'focus']);
  assert.equal(instance.calls.filter(call => call === 'window').length, 1);
});
