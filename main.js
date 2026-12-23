// The window. Only local files are ever loaded in it.
const { app, BrowserWindow } = require('electron'), path = require('path');
app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required');
app.on('ready', () => {
  const w = new BrowserWindow({ width: 1280, height: 820, minWidth: 360, minHeight: 420, useContentSize: true, title: 'Claude Studio',
    webPreferences: { preload: path.join(__dirname, 'preload.js'), nodeIntegration: true, contextIsolation: false, sandbox: false, backgroundThrottling: false } }); // Resolve's compatibility mode: the panel's engine needs Node
  w.setMenu(null); w.webContents.setWindowOpenHandler(() => ({ action: 'deny' })); w.webContents.on('will-navigate', e => e.preventDefault()); // no reloads either: Resolve gives each launch its link once
  w.on('close', () => app.quit()); w.loadFile('index.html');
});
app.on('window-all-closed', () => app.quit());
