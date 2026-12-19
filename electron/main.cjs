const { app, BrowserWindow, ipcMain, dialog, protocol, net } = require('electron');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { Library } = require('./library.cjs');

const root = path.resolve(__dirname, '..');
const devUrl = process.env.GUITAR_DEV_URL;
protocol.registerSchemesAsPrivileged([{ scheme: 'guitar', privileges: { standard: true, secure: true, supportFetchAPI: true, corsEnabled: true, stream: true } }]);
const dataRoot = app.isPackaged ? path.join(app.getPath('appData'), '弦间') : path.join(root, '.local-data');
app.setPath('userData', process.env.GUITAR_DATA_DIR || path.join(dataRoot, 'settings'));
const isPrimary = app.requestSingleInstanceLock();
if (!isPrimary) app.quit();
const library = new Library(root, process.env.GUITAR_LIBRARY_DIR || path.join(dataRoot, 'library'));
let window;
let mayClose = false;

function handler(name, callback) {
  ipcMain.handle(name, (event, ...args) => {
    const url = event.senderFrame?.url || '';
    if (event.sender !== window?.webContents || !(url.startsWith('guitar://app/') || (devUrl && new URL(url).origin === new URL(devUrl).origin))) throw new Error('无效的应用请求');
    return callback(...args);
  });
}

async function createWindow() {
  protocol.handle('guitar', request => {
    const url = new URL(request.url);
    const file = path.resolve(root, 'dist', `.${decodeURIComponent(url.pathname === '/' ? '/index.html' : url.pathname)}`);
    const dist = path.join(root, 'dist');
    if (url.host !== 'app' || !file.startsWith(`${dist}${path.sep}`)) return new Response('Not found', { status: 404 });
    return net.fetch(pathToFileURL(file).toString());
  });
  await library.init();
  window = new BrowserWindow({
    width: 1440, height: 960, minWidth: 1050, minHeight: 720,
    backgroundColor: '#f6f4ee', title: '弦间 · 指弹练习', show: false,
    webPreferences: { preload: path.join(__dirname, 'preload.cjs'), contextIsolation: true, nodeIntegration: false, sandbox: true, backgroundThrottling: false },
  });
  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  window.webContents.on('will-navigate', (event, url) => {
    if (url !== window.webContents.getURL()) event.preventDefault();
  });
  window.webContents.session.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  handler('library:list', () => library.list());
  handler('library:open', id => library.open(id));
  handler('library:save', document => library.save(document));
  handler('library:rerecognize', (document, ids, mode) => library.rerecognize(document, ids, mode));
  handler('library:cancel', () => library.cancel());
  handler('app:close', () => { library.cancel(); mayClose = true; window.close(); });
  window.on('close', event => { if (!mayClose && !window.webContents.isDestroyed()) { event.preventDefault(); window.webContents.send('app:closing'); } });
  library.onProgress = progress => { if (!window.isDestroyed()) window.webContents.send('recognition:progress', progress); };
  handler('library:import', async () => {
    const result = await dialog.showOpenDialog(window, { title: '导入吉他谱', properties: ['openFile'], filters: [{ name: 'PDF 乐谱', extensions: ['pdf'] }] });
    return result.canceled ? null : library.importPdf(result.filePaths[0]);
  });
  window.once('ready-to-show', () => window.show());
  await window.loadURL(devUrl || 'guitar://app/');
}

if (isPrimary) {
  app.on('second-instance', () => {
    if (!window || window.isDestroyed()) return;
    if (window.isMinimized()) window.restore();
    window.show();
    window.focus();
  });
  app.whenReady().then(createWindow);
  app.on('window-all-closed', () => app.quit());
}
