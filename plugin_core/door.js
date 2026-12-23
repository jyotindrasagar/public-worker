// The private local door an Adobe panel plugin (After Effects, Photoshop, Illustrator) opens for the connector.
// The panel page calls start(); commands are functions of ST in the plugin's host.jsx, listed in its commands.json.
// 127.0.0.1 only, with a fresh random token per run, written to logs/studio/<app>.json.
const http = require('http'), fs = require('fs'), path = require('path'), crypto = require('crypto');
module.exports = function start(o) { // o: app, dir (this extension), evalScript(code, callback), onState(text)
  const root = JSON.parse(fs.readFileSync(path.join(o.dir, 'config.json'), 'utf8')).root, cmds = JSON.parse(fs.readFileSync(path.join(o.dir, 'commands.json'), 'utf8'));
  const token = crypto.randomBytes(24).toString('hex'), file = path.join(root, 'logs', 'studio', o.app + '.json');
  const js = v => JSON.stringify(v).replace(/[\u007f-\uffff]/g, c => '\\u' + ('0000' + c.charCodeAt(0).toString(16)).slice(-4));
  const host = (name, args) => new Promise((ok, no) => { const late = setTimeout(() => no(new Error('The app is still busy with that. Look before trying again.')), 150000); o.evalScript('st_call(' + js(name) + ',' + js(args) + ')', r => { clearTimeout(late); let v; try { v = JSON.parse(r); } catch (e) { return no(new Error('The app did not answer: ' + String(r).slice(0, 200))); } if (v && v.error && Object.keys(v).length === 1) no(new Error(v.error)); else ok(v); }); });
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  async function exec(cmd, a) {
    if (cmd === 'help') return cmds; if (cmd === 'hello') return Object.assign({ app: o.app }, await host('hello', {}));
    const c = cmds.find(c => c.name === cmd); if (!c && cmd !== 'code') throw new Error('Unknown command ' + cmd + '. Known: ' + cmds.map(c => c.name).join(', '));
    for (const k of (c ? c.need : ['code'])) if (a[k] == null || a[k] === '') throw new Error('Missing ' + k);
    if (c && c.picture) { a.path = path.join(root, 'logs', 'studio', 'looks', o.app + '-' + Date.now() + '.' + c.picture); fs.mkdirSync(path.dirname(a.path), { recursive: true }); } // pictures stay on this PC
    const r = await host(cmd, a);
    if (c && c.picture) { let z = -1; for (let i = 0; i < 80; i++) { const n = fs.existsSync(a.path) ? fs.statSync(a.path).size : 0; if (n && n === z) return Object.assign(r || {}, { picture: a.path }); z = n; await sleep(150); } throw new Error('No picture was written'); }
    return r;
  }
  const did = [], didFile = file.replace(/\.json$/, '.did.json'); // the last steps, for the status window
  const tell = row => { try { fs.writeFileSync(didFile, JSON.stringify(did.slice(-20))); } catch (e) {} return row; };
  const step = (c, a) => { const d = new Date(), row = { time: new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 19), what: a && a.why || ({ look: 'Took a picture', markers: 'Read the markers' })[c] || 'Read: ' + c, done: false }; did.push(row); tell(); return row; };
  let chain = Promise.resolve(); const next = (c, a) => { const p = chain.then(() => { const row = c === 'hello' ? null : step(c, a); return exec(c, a || {}).finally(() => { if (row) { row.done = true; tell(); } }); }); chain = p.catch(() => {}); return p; };
  const server = http.createServer((q, r) => {
    const t = Buffer.from(String(q.headers['x-token'] || '')), k = Buffer.from(token);
    if (q.method !== 'POST' || q.headers.origin || t.length !== k.length || !crypto.timingSafeEqual(t, k)) { r.writeHead(403); return r.end('{"error":"no"}'); }
    let b = ''; q.setEncoding('utf8'); q.on('data', c => { b += c; if (b.length > 2e6) q.destroy(); }).on('end', async () => { let v; try { const m = JSON.parse(b); v = m.cmd === 'help' ? cmds : await next(String(m.cmd), m.args); } catch (e) { v = { error: e.message }; } r.writeHead(200, { 'content-type': 'application/json' }); r.end(JSON.stringify(v === undefined ? null : v)); });
  });
  server.listen(0, '127.0.0.1', () => { fs.mkdirSync(path.dirname(file), { recursive: true }); fs.writeFileSync(file, JSON.stringify({ app: o.app, port: server.address().port, token, pid: process.pid, started: new Date().toISOString() }), { mode: 0o600 }); if (o.onState) o.onState('Connected'); });
  return { exec: next, close() { try { server.close(); if (JSON.parse(fs.readFileSync(file, 'utf8')).token === token) fs.unlinkSync(file); } catch (e) {} } };
};
