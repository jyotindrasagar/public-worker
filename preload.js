// Gives the shared Studio panel its DaVinci side before the page starts.
const path = require('path'), fs = require('fs'), WI = require('./WorkflowIntegration.node'), { create, APP } = require('./resolve.js');
const root = JSON.parse(fs.readFileSync(path.join(__dirname, 'config.json'), 'utf8')).root;
let link = null, work = ''; // the work folder from config/workspace.local.yaml, else workspace.yaml
for (const f of ['workspace.yaml', 'workspace.local.yaml']) try { const m = /^folder:\s*["']?([^"'#\r\n]+)/m.exec(fs.readFileSync(path.join(root, 'config', f), 'utf8')); if (m) work = m[1].trim(); } catch (e) {}
const getResolve = () => link = link || (async () => { if (!await WI.InitializePromise('com.workermodule.studio')) throw new Error('DaVinci did not accept the plugin'); const r = await WI.GetResolvePromise(); if (!r) throw new Error('DaVinci did not answer'); return r; })().catch(e => { link = null; throw e; });
window.STUDIO_APP = APP; window.STUDIO_REQUIRE = require; window.STUDIO_DIR = __dirname;
window.STUDIO_HOST = create({ getResolve, store: path.join(root, 'logs', 'studio', 'davinci-folders.json'), work });
window.addEventListener('unload', () => { try { WI.CleanUp(); } catch (e) {} });
