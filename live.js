// Claude Studio engine (Node side of the panel). Shared by Premiere and DaVinci Resolve; o.app says which one it is in.
// Everything for a project lives next to it, in "<project folder>/Claude":
//   studio.json         settings: timelines with work in them, the pinned one (none: Studio follows the app), render preset, Frame.io folder
//   project.json        what the connector knows: linked chat, style, skill, notes (written by the connector)
//   timelines/<id>.json markers (comments), bookmarks and versions of one timeline
//   changes.jsonl       every edit: when, what, where, why, before, after
//   logs/<date>.jsonl   the session log (and logs/<date>.md, the same in plain words)
//   exports/            a rendered video per version          versions/  project copy per version
//   frames/             marked-up stills from comments         cache/     scratch frames, voice
const http = require('http'), https = require('https'), fs = require('fs'), path = require('path'), cp = require('child_process'), crypto = require('crypto');
const CMD = require('./commands.cjs'); // what this app can do: T (the list), prepare, EDITS (changes, logged with a reason), READS
const { EDITS, READS } = CMD;
const PREMIERE = { id: 'premiere', name: 'Premiere', ext: 'prproj', def: 3, colors: ['green', 'red', 'purple', 'orange', 'yellow', 'white', 'blue', 'cyan'] };
const plain = p => String(p || '').replace(/^\\\\\?\\/, ''), now = () => new Date().toISOString(), wait = ms => new Promise(r => setTimeout(r, ms));
const readJ = (f, d) => { try { return JSON.parse(fs.readFileSync(f, 'utf8').replace(/^\uFEFF/, '')); } catch { return d; } };
const writeJ = (f, v) => { fs.mkdirSync(path.dirname(f), { recursive: true }); fs.writeFileSync(f + '.tmp', JSON.stringify(v, null, 1)); fs.renameSync(f + '.tmp', f); };
const uid = p => p + Date.now().toString(36) + crypto.randomBytes(2).toString('hex');

module.exports = function create(o) { // o: root (worker module), host(fn, ...args) -> Promise, state() -> {project, path, seqId, seq, fps, t, tin, tout, end}, RN (time helpers)
  const APP = o.app || PREMIERE, COLORS = APP.colors, color = c => { if (c == null) return undefined; const i = typeof c === 'number' ? c : COLORS.indexOf(String(c).toLowerCase()); if (!(i >= 0 && i < COLORS.length)) throw new Error('Color is one of ' + COLORS.join(', ')); return i; };
  const L = {}, token = crypto.randomBytes(24).toString('hex'), ses = o.session || path.join(o.root, 'logs', 'studio', APP.id + '.json'), keyFile = path.join(process.env.APPDATA || o.root, 'ClaudeStudio', 'frameio.json');
  let chain = Promise.resolve(), server = null, voice = null, rec = null; const listeners = [];
  const st = () => o.state() || {};
  L.dir = () => { const s = st(); if (!s.path) throw new Error('Open and save a project first'); return path.join(path.dirname(plain(s.path)), 'Claude'); };
  const P = (...a) => { const f = path.join(L.dir(), ...a); fs.mkdirSync(path.dirname(f), { recursive: true }); return f; };
  L.on = f => listeners.push(f); const emit = (k, v) => listeners.forEach(f => { try { f(k, v); } catch {} });

  // ---- settings and per-timeline data ----
  const DEF = { preset: '', frameio: { account: '', folder: '' } };
  L.settings = () => ({ ...DEF, ...readJ(P('studio.json'), {}) });
  L.set = ch => { const s = { ...L.settings(), ...ch }; writeJ(P('studio.json'), s); L.log('settings', 'Changed ' + Object.keys(ch).join(', ')); return s; };
  L.tl = sid => readJ(P('timelines', (sid || st().seqId) + '.json'), { comments: [], bookmarks: [], versions: [] });
  L.edit = (sid, f) => { const d = L.tl(sid), r = f(d); writeJ(P('timelines', sid + '.json'), d); emit('data', sid); return r; };
  L.migrate = () => { // notes from the first Review Notes panel are copied in once and kept where they were
    try { const s = st(), old = path.join(path.dirname(plain(s.path)), 'review', s.project.replace(/\.prproj$/i, '') + '.review.json'), mark = P('migrated.txt');
      if (fs.existsSync(mark)) return; const ch = old.replace(/\.review\.json$/, '.changes.jsonl'); if (fs.existsSync(ch) && !fs.existsSync(P('changes.jsonl'))) fs.copyFileSync(ch, P('changes.jsonl'));
      if (fs.existsSync(old)) { const db = readJ(old, { notes: [] }), by = {};
        for (const n of db.notes) (by[n.seqId] = by[n.seqId] || []).push({ id: n.id, start: n.start, end: n.end, text: n.text, why: '', status: n.status === 'done' ? 'done' : 'draft', version: 0, source: 'you', author: 'You', at: n.created, replies: n.replies || [] });
        for (const sid in by) L.edit(sid, d => { d.comments.push(...by[sid].filter(c => !d.comments.some(x => x.id === c.id))); }); }
      fs.writeFileSync(mark, 'Old notes and change log copied in on ' + now()); } catch (e) { L.log('error', 'Could not copy the old notes: ' + e.message); }
  };

  // ---- session log: what was done, where, and by whom ----
  L.log = (kind, text, where) => {
    const s = st(), row = { time: now(), kind, text, where: where != null ? where : s.seq ? s.seq + (s.fps ? ' @ ' + o.RN.tc(s.t || 0, s.fps) : '') : '' };
    try { const day = row.time.slice(0, 10); fs.appendFileSync(P('logs', day + '.jsonl'), JSON.stringify(row) + '\n'); fs.appendFileSync(P('logs', day + '.md'), `- ${row.time.slice(11, 19)} **${kind}** ${text}${row.where ? ' _(' + row.where + ')_' : ''}\n`); } catch {}
    emit('log', row); return row;
  };
  L.logs = (n = 300) => { try { const d = path.join(L.dir(), 'logs'), f = fs.readdirSync(d).filter(x => x.endsWith('.jsonl')).sort().pop(); return f ? fs.readFileSync(path.join(d, f), 'utf8').split('\n').filter(Boolean).slice(-n).map(l => JSON.parse(l)) : []; } catch { return []; } };
  L.changes = sid => { const f = P('changes.jsonl'); return fs.existsSync(f) ? fs.readFileSync(f, 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l)).filter(c => !sid || c.seqId === sid) : []; };

  // ---- Claude's tools, reached through a private local door ----
  const run = (exe, a) => new Promise((ok, no) => cp.execFile(exe, a, { windowsHide: true, timeout: 120000, maxBuffer: 1 << 24 }, (e, so, se) => e ? no(new Error((se || e.message).slice(-300))) : ok(so)));
  // Studio follows the timeline the user has open, unless they pinned one. Claude's changes only go to the timeline Claude last read.
  const AWAY = ['notes', 'markers', 'marker_add', 'marker_edit', 'marker_delete', 'versions', 'answer_note', 'bookmarks', 'timeline', 'bins', 'look_source'], READ = ['timeline', 'selection', 'notes', 'markers'], TOUCH = ['marker_add', 'marker_edit', 'marker_delete', 'answer_note', 'render', 'code', 'look']; let on = null;
  async function exec(cmd, a) {
    const s = st(); if (cmd === 'hello') return L.hello(); if (cmd === 'help') return CMD.T.map(([name, about, args, need]) => ({ name, about, args, need }));
    if (!s.seqId) throw new Error('No timeline is open in ' + APP.name + '. The user opens one.');
    if (s.onPr === false && !AWAY.includes(cmd)) throw new Error(`Studio is pinned to "${s.seq}" but ${APP.name} is showing "${s.prSeq || 'nothing'}". Markers and reading work from here; for this, ask the user to switch ${APP.name} to it, or to unpin it.`);
    if (READ.includes(cmd) || !on) on = { id: s.seqId, name: s.seq };
    else if (on.id !== s.seqId && (EDITS.includes(cmd) || TOUCH.includes(cmd))) throw new Error(`Nothing was changed: the user went from "${on.name}" to "${s.seq}". If this belongs on "${s.seq}", read that timeline first. To go on with "${on.name}", ask the user to go back to it or pin it in Studio.`);
    a = await CMD.prepare(cmd, a, (c, x) => o.host('lv_call', c, { ...x, __seq: s.seqId })); if (a.__cmd) { cmd = a.__cmd; delete a.__cmd; } const zoomed = a.__zoomed; delete a.__zoomed;
    const g = { ...a, __seq: s.seqId };
    if (READS.includes(cmd)) return o.host('lv_call', cmd, g);
    if (EDITS.includes(cmd)) {
      if (!a.why) throw new Error('Say why'); delete g.why;
      const r = await o.host('lv_call', cmd, g), b = Array.isArray(r.before) ? r.before[0] : r.before, x = r.after && r.after.start != null ? r.after : b || {};
      const at = x.start != null ? x.start : r.at != null ? r.at : null, row = { time: now(), seqId: g.__seq, version: L.tl(g.__seq).versions.length + 1, asked: a.asked || 'from Claude Code', did: cmd, why: a.why, at, args: a, before: r.before, after: r.after };
      fs.appendFileSync(P('changes.jsonl'), JSON.stringify(row) + '\n');
      L.log('edit', `${cmd}: ${a.why}`, `${s.seq}${at != null ? ' @ ' + o.RN.tc(at, s.fps) : ''}${x.track ? ' ' + x.track : ''}`); emit('change', row); if (zoomed) r.zoomedIn = zoomed; return r;
    }
    if (cmd === 'look') {
      const base = P('cache', 'frame-' + Date.now()), out = base + '.jpg'; await o.host('lv_call', 'frame', { at: a.at, path: base + '.png', __seq: g.__seq });
      let f, z = -1; for (let i = 0; i < 60; i++) { f = [base + '.png', base + '.png.png', base].find(p => fs.existsSync(p)); if (f) { const n = fs.statSync(f).size; if (n && n === z) break; z = n; } await wait(150); }
      if (!f) throw new Error(APP.name + ' did not write the frame'); await run('ffmpeg', ['-v', 'error', '-y', '-i', f, '-vf', 'scale=540:-2', out]); fs.unlinkSync(f); return { picture: out };
    }
    if (cmd === 'look_source') {
      const want = plain(a.media).toLowerCase(), hit = (await o.host('lv_call', 'bins', { query: path.basename(want), limit: 500, __seq: g.__seq })).items.find(i => plain(i.media).toLowerCase() === want);
      if (!hit) throw new Error('That file is not in the project bins'); const f = plain(hit.media), out = P('cache', 'source-' + Date.now() + '.jpg');
      if (/\.(jpe?g|png|tiff?|psd|webp)$/i.test(f)) { await run('ffmpeg', ['-v', 'error', '-y', '-i', f, '-vf', 'scale=900:-2', '-frames:v', '1', out]); return { picture: out }; }
      const total = parseFloat(await run('ffprobe', ['-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', f])) || 1, from = Math.max(0, Math.min(a.from || 0, total - .5)), to = Math.min(total, a.to || total), d = Math.max(.5, to - from);
      const inputs = [], ch = []; for (let i = 0; i < 12; i++) { const t = from + d * (i + .5) / 12; inputs.push('-ss', t.toFixed(3), '-i', f); ch.push(`[${i}:v]trim=end_frame=1,setpts=0,scale=320:-2,drawtext=fontfile='C\\:/Windows/Fonts/arial.ttf':text='${t.toFixed(2)}':x=6:y=6:fontsize=22:fontcolor=white:box=1:boxcolor=black@0.6[a${i}]`); }
      const lay = Array.from({ length: 12 }, (_, i) => (Array(i % 4).fill('w0').join('+') || '0') + '_' + (Array(i / 4 | 0).fill('h0').join('+') || '0')).join('|');
      await run('ffmpeg', ['-v', 'error', '-y', ...inputs, '-filter_complex', ch.join(';') + ';' + ch.map((_, i) => `[a${i}]`).join('') + `xstack=inputs=12:layout=${lay}`, '-frames:v', '1', out]); return { picture: out, seconds: [from, from + d], length: total };
    }
    if (cmd === 'notes' || cmd === 'markers') { await L.syncMarkers(g.__seq, true); const T = x => o.RN.tc(x, s.fps); return L.tl(g.__seq).comments.filter(c => a.all || c.status !== 'done').sort((x, y) => x.start - y.start).map(c => ({ id: c.id, at: T(c.start) + (c.end > c.start ? ' to ' + T(c.end) : ''), start: c.start, end: c.end, name: c.title || '', text: c.text, why: c.why, color: COLORS[c.color != null ? c.color : APP.def], chapter: c.type === 'Chapter' || undefined, picture: c.frame || undefined, madeOn: c.version ? 'render v' + c.version : 'timeline', problem: c.lost ? 'That shot is not in the current cut' : c.pend ? 'Not placed yet' : undefined, from: c.source, replies: c.replies.length ? c.replies : undefined })); }
    if (cmd === 'marker_add') { const c = L.comment({ start: a.start, end: a.end, title: a.name || '', text: a.text || '', why: a.why || '', color: color(a.color), type: a.chapter ? 'Chapter' : undefined, version: 0, source: 'Claude', author: 'Claude' }, g.__seq); await L.syncMarkers(g.__seq, true); return { id: c.id, start: c.start, end: c.end }; }
    if (cmd === 'marker_edit') { const p = {}; if (a.name != null) p.title = a.name; for (const k of ['text', 'why', 'start', 'end']) if (a[k] != null) p[k] = a[k]; if (a.color != null) p.color = color(a.color); if (a.chapter != null) p.type = a.chapter ? 'Chapter' : 'Comment'; if (!L.update(a.id, p, g.__seq)) throw new Error('No marker ' + a.id); await L.syncMarkers(g.__seq, true); return { ok: true }; }
    if (cmd === 'marker_delete') { if (!L.tl(g.__seq).comments.some(c => c.id === a.id)) throw new Error('No marker ' + a.id); L.uncomment(a.id, g.__seq); await L.syncMarkers(g.__seq, true); return { ok: true }; }
    if (cmd === 'versions') return L.tl(g.__seq).versions.map(v => ({ n: v.n, status: v.status, why: v.why, created: v.created, video: v.video }));
    if (cmd === 'render') { L.exportVersion(a.why || '').catch(e => L.log('error', 'Render failed: ' + e.message)); return { started: true, note: (APP.renderer || 'Media Encoder renders in the background') + '; see versions' }; }
    if (cmd === 'code') { if (!a.why) throw new Error('Say why'); const r = await o.host('lv_call', 'code', { code: a.code, __seq: g.__seq }); L.log('script', a.why); return r; }
    if (cmd === 'bookmarks') return L.tl(g.__seq).bookmarks;
    if (cmd === 'answer_note') { L.edit(g.__seq, d => { const c = d.comments.find(c => c.id === a.id); if (!c) throw new Error('No comment ' + a.id); c.replies.push({ by: 'Claude', text: a.text, at: now() }); if (a.done) c.status = 'done'; }); L.log('reply', `Comment ${a.id}: ${a.text}`); return { ok: true }; }
    throw new Error('Unknown command ' + cmd);
  }
  L.exec = (cmd, a) => { const p = chain.then(() => exec(cmd, a || {})); chain = p.catch(() => {}); return p; };
  L.open = () => new Promise(ok => {
    server = http.createServer((q, r) => {
      const t = Buffer.from(String(q.headers['x-token'] || '')), k = Buffer.from(token);
      if (q.method !== 'POST' || q.headers.origin || t.length !== k.length || !crypto.timingSafeEqual(t, k)) { r.writeHead(403); return r.end('{"error":"no"}'); }
      let b = ''; q.setEncoding('utf8'); q.on('data', c => { b += c; if (b.length > 1e6) q.destroy(); }).on('end', async () => { let v; try { const m = JSON.parse(b); v = await L.exec(String(m.cmd), m.args); } catch (e) { v = { error: e.message }; } r.writeHead(200, { 'content-type': 'application/json' }); r.end(JSON.stringify(v === undefined ? null : v)); });
    });
    server.listen(0, '127.0.0.1', () => { fs.mkdirSync(path.dirname(ses), { recursive: true }); fs.writeFileSync(ses, JSON.stringify({ app: APP.id, port: server.address().port, token, pid: process.pid, started: now() }), { mode: 0o600 }); ok(server.address().port); });
  });

  L.hello = () => { const s = st(); return { app: APP.id, project: s.path ? plain(s.path) : null, dir: s.path ? L.dir() : null, timeline: s.seqId ? { id: s.seqId, name: s.seq, fps: s.fps, w: s.w, h: s.h, seconds: s.end } : null, pinned: !!s.pinned, appIsOn: s.prSeq || null, playhead: s.onPr ? s.t : null, inOut: s.onPr && s.tout > s.tin && (s.tin > 0 || s.tout < s.end - .01) ? [s.tin, s.tout] : null, openMarkers: s.seqId ? L.tl(s.seqId).comments.filter(c => c.status !== 'done').length : 0 }; };

  // ---- markers (comments) and bookmarks. Times are always timeline times, on whole frames ----
  const fr = t => o.RN.snap(+t || 0, st().fps || 25);
  // vs/ve: where it was put in the render it was made on. Until the cut is compared, pend holds it back from Premiere.
  L.comment = (c, sid) => L.edit(sid || st().seqId, d => {
    const x = { id: uid('c'), version: c.version != null ? c.version : d.versions.length, start: fr(c.start), end: fr(c.end == null ? c.start : c.end), text: String(c.text || '').trim(), why: String(c.why || '').trim(), frame: c.frame || null, status: 'draft', source: c.source || 'you', author: c.author || 'You', at: now(), replies: [], ext: c.ext || null };
    x.title = c.title != null ? String(c.title) : undefined; if (c.color != null) x.color = +c.color; if (!x.text && x.title == null) throw new Error('Write the comment first'); if (x.end < x.start) [x.start, x.end] = [x.end, x.start];
    if (c.type) x.type = c.type; if (x.version) { x.vs = x.start; x.ve = x.end; x.vlen = c.vlen || null; x.pend = true; }
    d.comments.push(x); L.log('comment', x.text + (x.why ? ' | why: ' + x.why : ''), (st().seq || '') + ' v' + x.version + ' @ ' + o.RN.tc(x.start, st().fps || 25) + (x.end > x.start ? ' to ' + o.RN.tc(x.end, st().fps || 25) : '')); return x; });
  L.uncomment = (cid, sid) => L.edit(sid || st().seqId, d => { d.comments = d.comments.filter(c => c.id !== cid); });
  L.update = (cid, patch, sid) => L.edit(sid || st().seqId, d => { const c = d.comments.find(c => c.id === cid); if (!c) return;
    for (const k of ['title', 'text', 'why', 'color']) if (k in patch) c[k] = k === 'color' ? (patch[k] == null ? null : +patch[k]) : String(patch[k] || '').trim();
    if (patch.type) c.type = patch.type; if (patch.start != null || patch.end != null) { const len = c.end - c.start; c.start = fr(patch.start != null ? patch.start : c.start); c.end = Math.max(c.start, fr(patch.end != null ? patch.end : c.start + len)); delete c.vs; delete c.ve; delete c.pend; delete c.lost; }
    L.log('comment', 'Edited: ' + (c.title || c.text), c.id); return c; });
  L.setStatus = (cid, status, sid) => L.edit(sid || st().seqId, d => { const c = d.comments.find(c => c.id === cid); if (c) c.status = status; });
  L.bookmark = (b, sid) => L.edit(sid || st().seqId, d => { const x = { id: uid('b'), at: +b.at, end: b.end == null ? +b.at : +b.end, label: String(b.label || '').trim() || 'Bookmark', kind: b.kind || 'keep', version: d.versions.length, created: now() }; d.bookmarks.push(x); L.log('bookmark', `${x.kind}: ${x.label}`, o.RN.tc(x.at, st().fps || 25)); return x; });
  L.unbookmark = (bid, sid) => L.edit(sid || st().seqId, d => { d.bookmarks = d.bookmarks.filter(b => b.id !== bid); });
  L.annotate = async (video, at, drawingPng) => { // the exported frame with the drawing on top
    const out = P('frames', 'frame-' + Date.now() + '.png');
    await run('ffmpeg', ['-v', 'error', '-y', '-ss', String(at), '-i', video, '-i', drawingPng, '-filter_complex', '[1:v][0:v]scale2ref[d][v];[v][d]overlay', '-frames:v', '1', out]);
    try { fs.unlinkSync(drawingPng); } catch {} L.log('frame', 'Marked up a frame', path.basename(out)); return out;
  };
  L.tmp = name => P('cache', name);

  // ---- comments and bookmarks as Premiere markers; a marker dragged in Premiere moves the comment too ----
  let syncing = null; const cutsAt = {};
  L.cuts = async (sid, age) => { const c = cutsAt[sid]; if (c && Date.now() - c.at < (age || 0)) return c.cuts; const cuts = await o.host('lv_call', 'cuts', { __seq: sid }); cutsAt[sid] = { at: Date.now(), cuts, end: st().end }; return cuts; };
  L.compare = async (sid, n) => { // is this render still the current cut? and the two-way time map between them
    const v = L.tl(sid).versions.find(x => x.n === n), fps = st().fps || 25; if (!v) return null;
    const cur = await L.cuts(sid, 3000); if (!v.cuts) return { known: false };
    return { known: true, same: o.RN.sameCut(v.cuts, cur), toLive: t => o.RN.mapTime(v.cuts, cur, t, fps), toRender: t => o.RN.mapTime(cur, v.cuts, t, fps) };
  };
  async function place(sid) { // comments made on a render: find the same shot on today's timeline
    const wait = L.tl(sid).comments.filter(c => c.pend && c.status !== 'done'); if (!wait.length) return; const cur = await L.cuts(sid), fps = st().fps || 25;
    L.edit(sid, d => { for (const w of wait) { const c = d.comments.find(x => x.id === w.id), v = d.versions.find(x => x.n === w.version); if (!c || !c.pend) continue;
      const r = v && v.cuts ? (o.RN.sameCut(v.cuts, cur) ? { start: c.vs, end: c.ve } : o.RN.mapRange(v.cuts, cur, c.vs, c.ve, fps)) : c.vlen && Math.abs(c.vlen - st().end) < 1.5 / fps ? { start: c.vs, end: c.ve } : null; // older renders kept no cut: only trusted while the length still matches
      delete c.pend; if (r) { c.start = r.start; c.end = r.end; if (Math.abs(r.start - c.vs) > .5 / fps) L.log('marker', `Placed on the same shot, now at ${o.RN.tc(r.start, fps)} (was ${o.RN.tc(c.vs, fps)} in v${c.version})`, c.id); }
      else { c.lost = true; L.log('marker', `Not placed: the shot at ${o.RN.tc(c.vs, fps)} in v${c.version} is not in the current cut`, c.id); } } });
  }
  L.syncMarkers = (sid, after) => { sid = sid || st().seqId; if (syncing) return after ? syncing.then(() => L.syncMarkers(sid)) : syncing; if (!sid || st().seqId !== sid) return Promise.resolve(); return syncing = syncNow(sid).finally(() => { syncing = null; }); };
  async function syncNow(sid) {
    try {
      await place(sid);
      const d = L.tl(sid), cut = t => t.length > 60 ? t.slice(0, 57) + '...' : t, items = [];
      for (const c of d.comments) if (c.status !== 'done' && !c.pend && !c.lost) items.push({ key: c.id, start: c.start, end: c.end, name: c.title != null ? c.title : cut(c.text), text: c.text + (c.why ? '\nWhy: ' + c.why : ''), color: c.color != null ? c.color : APP.def, type: c.type || null });
      for (const b of d.bookmarks) items.push({ key: b.id, start: b.at, end: b.end || b.at, name: 'Bookmark: ' + cut(b.label), text: b.label, color: 2 });
      const r = await o.host('lv_call', 'markers', { items, known: d.marks || {}, __seq: sid });
      const n = k => (r[k] || []).length, touched = n('moved') + n('fresh') + n('edited') + n('gone') + n('dupes');
      if (touched || JSON.stringify(d.marks || {}) !== JSON.stringify(r.written)) L.edit(sid, d => { for (const m of r.moved) { const c = d.comments.find(x => x.id === m.key), b = d.bookmarks.find(x => x.id === m.key), len = c ? c.end - c.start : 0;
          if (c) { c.start = m.start; c.end = m.end != null ? Math.max(m.start, m.end) : m.start + len; delete c.vs; delete c.ve; } if (b) { const bl = (b.end || b.at) - b.at; b.at = m.start; b.end = m.start + bl; } }
        const split = s => { const i = String(s || '').lastIndexOf('\nWhy: '); return i < 0 ? [String(s || '').trim(), ''] : [s.slice(0, i).trim(), s.slice(i + 6).trim()]; };
        for (const f of r.fresh || []) if (!d.comments.some(x => x.id === f.key) && !d.bookmarks.some(x => x.id === f.key)) { const [tx, why] = split(f.text);
          d.comments.push({ id: f.key, version: 0, start: f.start, end: Math.max(f.start, f.end), title: f.name || '', text: tx, why, color: f.color, type: f.type || undefined, frame: null, status: 'draft', source: APP.name, author: 'You', at: now(), replies: [], ext: null }); }
        for (const e of r.edited || []) { const c = d.comments.find(x => x.id === e.key); if (!c) continue; const [tx, why] = split(e.text);
          c.title = e.name; c.text = tx; c.why = why; if (e.color != null) c.color = e.color; if (e.type) c.type = e.type; }
        for (const k of (r.gone || []).concat(r.dupes || [])) { d.comments = d.comments.filter(x => x.id !== k); d.bookmarks = d.bookmarks.filter(b => b.id !== k); }
        d.marks = r.written; });
      const T = x => o.RN.tc(x, st().fps || 25);
      for (const f of r.fresh || []) L.log('marker', 'New marker from ' + APP.name + ': ' + (f.name || f.text || ''), T(f.start));
      for (const k of r.gone || []) L.log('marker', 'Marker deleted in ' + APP.name + '; removed it here', k);
      if (n('dupes')) L.log('marker', 'Removed ' + r.dupes.length + ' duplicate empty markers', '');
      for (const e of r.errors || []) if (lastErr !== e) { lastErr = e; L.log('error', 'Marker sync: ' + e, ''); }
      for (const e of r.edited || []) L.log('marker', 'Marker changed in ' + APP.name + ': ' + (e.name || e.text || ''), e.key);
      for (const m of r.moved) L.log('marker', 'Moved in ' + APP.name + ' to ' + T(m.start) + (m.end > m.start ? ' to ' + T(m.end) : ''), m.key);
    } catch (e) { if (/no longer in the project/.test(e.message)) emit('gone', sid); if (lastErr !== e.message) { lastErr = e.message; L.log('error', 'Marker sync waits: ' + e.message, ''); } } // Premiere busy or timeline closed: next round
  }
  let lastErr = '';

  // ---- versions: a project copy and a rendered video, made after every pass ----
  const mine = new Set();
  L.recover = sid => { // a render cut short (Premiere or the panel was closed) must not block the next one
    for (const v of L.tl(sid).versions.filter(v => !mine.has(sid + v.n) && (v.status === 'rendering' || /interrupted/.test(v.status) && fs.existsSync(v.video)))) {
      const set = x => { if (x !== v.status) { L.edit(sid, d => { d.versions.find(y => y.n === v.n).status = x; }); emit('version', { sid, n: v.n }); } };
      if (!fs.existsSync(v.video)) set('failed: it was interrupted'); else run('ffprobe', ['-v', 'error', v.video]).then(() => set('ready'), () => set('failed: it was interrupted')); } };
  L.exportVersion = async why => {
    const s = { ...st() }; if (!s.seqId) throw new Error('Open a timeline first');
    const n = L.tl(s.seqId).versions.length + 1, name = s.seq.replace(/[^\w .-]/g, '_') + ' - v' + n, proj = P('versions', name + '.' + APP.ext), mp4 = P('exports', name + '.mp4');
    const r = await o.host('rn_save'); fs.copyFileSync(plain(r.path), proj); const cuts = await L.cuts(s.seqId); mine.add(s.seqId + n);
    const v = L.edit(s.seqId, d => { const v = { n, name, why: why || '', created: now(), project: proj, video: mp4, status: 'rendering', cuts, changes: L.changes(s.seqId).filter(c => c.version === n).length }; d.versions.push(v); return v; });
    L.log('version', `Version ${n} saved; rendering ${path.basename(mp4)}`, s.seq); emit('version', { sid: s.seqId, n });
    const preset = L.settings().preset || readJ(path.join(__dirname, 'preset.json'), {}).path;
    try {
      await o.host('lv_call', 'encode', { path: mp4, preset, __seq: s.seqId }); // Media Encoder renders in the background; Premiere stays usable
      let z = -1, same = 0; for (let i = 0; i < 1800 && same < 4; i++) { await wait(2000); if (fs.existsSync(mp4)) { const k = fs.statSync(mp4).size; same = k > 0 && k === z ? same + 1 : 0; z = k; } }
      if (!fs.existsSync(mp4)) throw new Error('No video was written'); await run('ffprobe', ['-v', 'error', mp4]);
      L.edit(s.seqId, d => { d.versions.find(x => x.n === n).status = 'ready'; }); L.log('export', `Version ${n} rendered`, path.basename(mp4)); emit('version', { sid: s.seqId, n });
      if (L.frameio.ready()) L.frameio.upload(s.seqId, n).catch(e => L.log('error', 'Frame.io upload failed: ' + e.message));
    } catch (e) { L.edit(s.seqId, d => { d.versions.find(x => x.n === n).status = 'failed: ' + e.message; }); throw e; }
    return v;
  };

  // ---- Frame.io (V4 API). The token is typed by the user in Settings and kept in their Windows profile, never in the project ----
  const fio = (method, p, body) => new Promise((ok, no) => { const k = readJ(keyFile, {}); if (!k.token) return no(new Error('Add your Frame.io token in Settings'));
    const b = body ? Buffer.from(JSON.stringify(body)) : null, r = https.request({ host: 'api.frame.io', path: '/v4' + p, method, headers: { authorization: 'Bearer ' + k.token, 'content-type': 'application/json', ...(b ? { 'content-length': b.length } : {}) } }, x => { let d = ''; x.on('data', c => d += c).on('end', () => { if (x.statusCode >= 300) return no(new Error('Frame.io ' + x.statusCode + ': ' + d.slice(0, 200))); try { ok(d ? JSON.parse(d) : {}); } catch { ok({}); } }); });
    r.on('error', no); r.setTimeout(60000, () => r.destroy(new Error('Frame.io did not answer'))); r.end(b); });
  const put = (url, buf) => new Promise((ok, no) => { const u = new URL(url), r = https.request({ host: u.host, path: u.pathname + u.search, method: 'PUT', headers: { 'content-type': 'video/mp4', 'x-amz-acl': 'private', 'content-length': buf.length } }, x => { x.resume(); x.on('end', () => x.statusCode < 300 ? ok() : no(new Error('Upload part failed: ' + x.statusCode))); }); r.on('error', no); r.end(buf); });
  L.frameio = {
    ready: () => { const f = L.settings().frameio || {}; return !!(readJ(keyFile, {}).token && f.account && f.folder); },
    setToken: t => { fs.mkdirSync(path.dirname(keyFile), { recursive: true }); fs.writeFileSync(keyFile, JSON.stringify({ token: String(t).trim() }), { mode: 0o600 }); L.log('frame.io', 'Token saved in your Windows profile'); },
    hasToken: () => !!readJ(keyFile, {}).token,
    upload: async (sid, n) => {
      const f = L.settings().frameio, v = L.tl(sid).versions.find(x => x.n === n), size = fs.statSync(v.video).size;
      const file = (await fio('POST', `/accounts/${f.account}/folders/${f.folder}/files/local_upload`, { data: { name: path.basename(v.video), file_size: size } })).data;
      const fd = fs.openSync(v.video, 'r'); let off = 0; try { for (const u of file.upload_urls) { const b = Buffer.alloc(u.size); fs.readSync(fd, b, 0, u.size, off); off += u.size; await put(u.url, b); } } finally { fs.closeSync(fd); }
      L.edit(sid, d => { d.versions.find(x => x.n === n).frameio = file.id; }); L.log('frame.io', `Version ${n} uploaded`, path.basename(v.video)); return file.id;
    },
    pull: async sid => { // comments made on Frame.io come back as drafts; nothing goes to Claude until Send
      const f = L.settings().frameio, d = L.tl(sid), fps = st().fps || 25; let added = 0;
      for (const v of d.versions.filter(v => v.frameio)) {
        const r = await fio('GET', `/accounts/${f.account}/files/${v.frameio}/comments?include=owner&page_size=100`);
        for (const c of r.data || []) { if (L.tl(sid).comments.some(x => x.ext === c.id)) continue; const t = (c.timestamp || 0) / fps;
          L.comment({ version: v.n, start: t, end: c.duration ? t + c.duration / fps : t, text: c.text, source: 'Frame.io', author: (c.owner && (c.owner.name || c.owner.email)) || 'Frame.io', ext: c.id }, sid); added++; }
      }
      L.log('frame.io', `Pulled ${added} new comment${added === 1 ? '' : 's'}`); return added;
    }
  };

  // ---- voice: ffmpeg records, the worker module's own speech model writes it down. Nothing leaves this PC ----
  L.mics = () => new Promise(ok => cp.execFile('ffmpeg', ['-hide_banner', '-list_devices', 'true', '-f', 'dshow', '-i', 'dummy'], { windowsHide: true }, (e, a, b) => ok([...String(b).matchAll(/"([^"]+)" \(audio\)/g)].map(m => m[1]))));
  function ears() {
    if (voice) return voice; const dir = path.join(o.root, 'transcribe'), k = cp.spawn(path.join(dir, '.venv', 'Scripts', 'python.exe'), ['-X', 'utf8', path.join(__dirname, 'voice.py'), o.root], { windowsHide: true, cwd: dir });
    const v = voice = { k, q: [] }; let b = '', er = ''; const end = m => { if (voice === v) voice = null; v.q.splice(0).forEach(x => x.no(new Error(m))); };
    k.stderr.on('data', d => er = (er + d).slice(-400)); k.stdin.on('error', () => {}); k.on('error', e => end(e.message)); k.on('close', () => end('Speech-to-text stopped. ' + er)); k.stdout.setEncoding('utf8');
    k.stdout.on('data', d => { b += d; let i; while ((i = b.indexOf('\n')) >= 0) { const l = b.slice(0, i); b = b.slice(i + 1); if (!l.startsWith('@@')) continue; const r = JSON.parse(l.slice(2)), x = v.q.shift(); if (x) r.error ? x.no(new Error(r.error)) : x.ok(r.text); } }); return v;
  }
  L.hear = (file, lang) => new Promise((ok, no) => { const v = ears(); v.q.push({ ok, no }); v.k.stdin.write(JSON.stringify({ path: file, lang }) + '\n'); });
  L.listen = mic => new Promise((ok, no) => { if (rec) return no(new Error('Already listening')); if (!mic) return no(new Error('No microphone found'));
    const f = P('cache', 'voice-' + Date.now() + '.wav'), k = cp.spawn('ffmpeg', ['-hide_banner', '-y', '-f', 'dshow', '-i', 'audio=' + mic, '-t', '180', '-ac', '1', '-ar', '16000', f], { windowsHide: true }); let e = '', up = false; rec = { k, f }; ears(); k.stdin.on('error', () => {});
    k.stderr.on('data', d => { e = (e + d).slice(-2000); if (!up && /Press \[q\]|size=/.test(e)) { up = true; ok(); } }); k.on('error', x => { rec = null; no(x); }); k.on('close', () => { if (!up) { rec = null; no(new Error('The microphone could not be opened. ' + e.slice(-160))); } }); });
  L.heard = lang => new Promise((ok, no) => { const r = rec; if (!r) return no(new Error('Not listening')); rec = null; const go = () => L.hear(r.f, lang).then(ok, no).then(() => { try { fs.unlinkSync(r.f); } catch {} }); if (r.k.exitCode != null) return go(); r.k.on('close', go); r.k.stdin.write('q'); });
  L.close = () => { try { if (server) server.close(); fs.unlinkSync(ses); } catch {} if (voice) voice.k.stdin.end(); if (rec) rec.k.stdin.write('q'); };
  return L;
};
