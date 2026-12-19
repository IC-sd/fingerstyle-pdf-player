const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('guitar', {
  list: () => ipcRenderer.invoke('library:list'),
  open: id => ipcRenderer.invoke('library:open', id),
  importPdf: () => ipcRenderer.invoke('library:import'),
  save: document => ipcRenderer.invoke('library:save', document),
  rerecognize: (document, ids, mode) => ipcRenderer.invoke('library:rerecognize', document, ids, mode),
  cancel: () => ipcRenderer.invoke('library:cancel'),
  close: () => ipcRenderer.invoke('app:close'),
  onClosing: callback => { ipcRenderer.on('app:closing', callback); },
  onProgress: callback => { const listener = (_event, progress) => callback(progress); ipcRenderer.on('recognition:progress', listener); return () => ipcRenderer.removeListener('recognition:progress', listener); },
});
