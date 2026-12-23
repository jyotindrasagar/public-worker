// The DaVinci side of Claude Studio: the same requests host.jsx answers in Premiere, answered through Resolve's scripting API.
// Times are seconds from the start of the timeline. Resolve counts frames; markers count from the timeline's first frame.
const fs = require('fs'), os = require('os'), path = require('path');
const COLORS = ['blue', 'cyan', 'green', 'yellow', 'red', 'pink', 'purple', 'fuchsia', 'rose', 'lavender', 'sky', 'mint', 'lemon', 'sand', 'cocoa'], CHAPTER = 'Cream';
// Resolve has no chapter markers: its YouTube export makes chapters from the markers of one color. Cream is that color here.
const APP = { id: 'davinci', name: 'DaVinci', title: 'DaVinci Resolve', ext: 'drp', def: 0, colors: COLORS, hex: ['#3f7fd9', '#33bfd0', '#3fae3f', '#e0c93a', '#dc3f3f', '#e86fb0', '#8a4fd0', '#c43fa8', '#d98a94', '#a894dc', '#8fc4e8', '#62d6a4', '#dce65a', '#c9a068', '#7a563f'],
  renderer: 'DaVinci renders it, and is busy until it is done', rendering: 'DaVinci is rendering a preview. It opens here when it is ready.' };
const cap = s => s[0].toUpperCase() + s.slice(1), wait = ms => new Promise(r => setTimeout(r, ms)), num = v => +v || 0;
const rate = v => { const n = parseFloat(v) || 25; for (const k of [24, 30, 48, 60, 120]) if (Math.abs(n - k * 1000 / 1001) < .006) return k * 1000 / 1001; return n; };
function tcFrames(tc, fps) { // timecode -> frame count, drop-frame included
  const m = /(\d+):(\d+):(\d+)([:;])(\d+)/.exec(tc || ''); if (!m) return 0; const n = Math.round(fps), h = +m[1], mi = +m[2], f = ((h * 60 + mi) * 60 + +m[3]) * n + +m[5], tot = h * 60 + mi;
  return m[4] === ';' ? f - n / 15 * (tot - Math.floor(tot / 10)) : f;
}
function framesTc(f, fps, drop) { const n = Math.round(fps); if (drop) { const d = n / 15, ten = n * 600 - 9 * d, one = n * 60 - d, D = Math.floor(f / ten), M = f % ten; f += 9 * d * D + (M > d ? d * Math.floor((M - d) / one) : 0); } const p = x => String(x).padStart(2, '0'); return `${p(Math.floor(f / n / 3600))}:${p(Math.floor(f / n / 60) % 60)}:${p(Math.floor(f / n) % 60)}${drop ? ';' : ':'}${p(f % n)}`; }

function jobFolder(files) { // the folder the footage of one job sits in, or null
  for (const f of files) { let d = path.dirname(f); for (let i = 0; i < 5; i++) { if (fs.existsSync(path.join(d, 'Claude', 'project.json'))) return d; const u = path.dirname(d); if (u === d) break; d = u; } }
  const n = {}; for (const f of files) { let d = path.dirname(f); for (;;) { n[d] = (n[d] || 0) + 1; const u = path.dirname(d); if (u === d) break; d = u; } }
  const deep = d => d.split(/[\\/]/).filter(Boolean).length, home = os.homedir().toLowerCase();
  let d = Object.keys(n).filter(d => n[d] >= files.length * .8 && deep(d) >= 3 && !(home.startsWith(d.toLowerCase()) || (d.toLowerCase().startsWith(home) && deep(d) < deep(home) + 2))).sort((a, b) => deep(b) - deep(a))[0] || null;
  while (d && deep(d) > 3 && /^(footage|media|videos?|clips?|raw|rushes|dcim|audio|music|assets?|sources?|exports?)$/i.test(path.basename(d))) d = path.dirname(d); // the job, not its footage folder
  return d;
}

function create(o) { // getResolve() -> Promise, store: file that remembers each project's folder, work: the user's work folder, for projects without footage
  const readJ = () => { try { return JSON.parse(fs.readFileSync(o.store, 'utf8')); } catch (e) { return {}; } };
  const remember = (id, dir) => { const m = readJ(); m[id] = dir; fs.mkdirSync(path.dirname(o.store), { recursive: true }); fs.writeFileSync(o.store, JSON.stringify(m, null, 1)); };
  const clips = async (p, f) => { const mp = await p.GetMediaPool(), walk = async (d, at) => { for (const c of await d.GetClipList() || []) { const r = await f(c, at); if (r !== undefined) return r; } for (const s of await d.GetSubFolderList() || []) { const r = await walk(s, at + await s.GetName() + '/'); if (r !== undefined) return r; } }; return walk(await mp.GetRootFolder(), ''); };
  let studio = null; // DaVinci Resolve Studio only: the free version is not supported, by decision
  const now = async () => { const R = await o.getResolve(); if (studio === null) studio = /studio/i.test(String(await R.GetProductName())); if (!studio) throw new Error('Claude Studio needs DaVinci Resolve Studio. The free version is not supported.'); const pm = await R.GetProjectManager(), p = await pm.GetCurrentProject(); if (!p) throw new Error('Open a project in DaVinci first'); return { R, pm, p, tl: await p.GetCurrentTimeline() }; };
  const AWAY = ['markers', 'cuts', 'timeline', 'bins', 'item']; let held = null; // the pinned timeline while another one is open: only markers and reading are allowed there
  const find = async (p, id) => { try { if (held && await held.GetUniqueId() === id) return held; } catch (e) {} held = null; for (let i = 1, n = num(await p.GetTimelineCount()); i <= n && !held; i++) { const t = await p.GetTimelineByIndex(i); if (await t.GetUniqueId() === id) held = t; } if (!held) throw new Error('That timeline is no longer in the project'); return held; };
  const cur = async (seq, name) => { const c = await now(); if (seq && (!c.tl || await c.tl.GetUniqueId() !== seq)) { if (!AWAY.includes(name)) throw new Error('The user switched to another timeline. Stop and tell them.'); c.tl = await find(c.p, seq); } if (!c.tl) throw new Error('Open a timeline first'); c.fps = rate(await c.tl.GetSetting('timelineFrameRate')); c.start = num(await c.tl.GetStartFrame()); return c; };
  const where = {}; let seqs = null, shift = null;
  // Resolve 21's JavaScript link numbers the markers it returns one frame low, while adding and deleting use the true frame.
  // The last marker tells: rewriting its own data one frame later only works when the numbers are low.
  async function readMarkers(tl) { const raw = await tl.GetMarkers() || {}, ks = Object.keys(raw).map(Number).sort((a, b) => a - b), k = ks[ks.length - 1]; if (ks.length && shift === null) shift = await tl.UpdateMarkerCustomData(k + 1, String(raw[k].customData || '')) ? 1 : 0; const r = {}; for (const f of ks) r[Math.round(f + (shift || 0))] = raw[f]; return r; }
  async function folder(p, id, name) {
    const saved = readJ()[id]; if (saved) return saved; if (where[id] && Date.now() - where[id].at < 20000) return where[id].dir;
    const files = []; await clips(p, async c => { const f = await c.GetClipProperty('File Path'); if (f && typeof f === 'string') files.push(f); if (files.length >= 120) return true; });
    const found = files.length ? jobFolder(files) : null, dir = found || path.join(o.work ? path.join(o.work, 'Projects', 'DaVinci') : path.join(os.homedir(), 'Videos', 'DaVinci projects'), name.replace(/[^\w .()-]/g, '_'));
    if (found || files.length) remember(id, dir); where[id] = { at: Date.now(), dir }; return dir; // an empty project may still get its footage: decide later
  }
  async function info(t, k, i, c, full) {
    const s = num(await t.GetStart()), e = num(await t.GetEnd()), r = { id: await t.GetUniqueId(), track: k + i, name: await t.GetName(), start: (s - c.start) / c.fps, end: (e - c.start) / c.fps }; let sp = 1, a = null, m = null;
    try { a = await t.GetSourceStartTime(); const b = await t.GetSourceEndTime(); if (a != null && b > a && e > s) sp = +((b - a) / ((e - s) / c.fps)).toFixed(4); } catch (x) {}
    r.srcIn = num(a); r.speed = Math.abs(sp - 1) < .03 ? 1 : sp; try { if (await t.GetClipEnabled() === false) r.off = true; } catch (x) {}
    try { m = await t.GetMediaPoolItem(); } catch (x) {} if (!m) r.made = true; // a title, generator or adjustment clip
    if (full) { if (m) { r.item = await m.GetUniqueId(); r.media = await m.GetClipProperty('File Path'); } if (k === 'V') { r.motion = await motion(t); try { r.nodes = await t.GetNumNodes(); const g = await t.GetNodeGraph(), u = g && await g.GetToolsInNode(1); if ((u && u.length) || r.nodes > 1 || (g && await g.GetLUT(1))) r.graded = true; } catch (x) {} } } return r;
  }
  const each = async (c, f) => { for (const [k, type] of [['V', 'video'], ['A', 'audio']]) for (let i = 1, n = num(await c.tl.GetTrackCount(type)); i <= n; i++) for (const t of await c.tl.GetItemListInTrack(type, i) || []) { const r = await f(t, k, i); if (r !== undefined) return r; } };
  const clip = async (c, id) => { const r = await each(c, async (t, k, i) => { if (await t.GetUniqueId() === id) return { t, k, i }; }); if (!r) throw new Error('Clip ' + id + ' is not on the timeline'); return r; };
  const PROPS = { zoom: 'ZoomX', x: 'Pan', y: 'Tilt', rotation: 'RotationAngle', opacity: 'Opacity', left: 'CropLeft', right: 'CropRight', top: 'CropTop', bottom: 'CropBottom', flipX: 'FlipX', flipY: 'FlipY' };
  const motion = async t => { const p = await t.GetProperty() || {}, r = {}; for (const k in PROPS) if (p[PROPS[k]] !== undefined && p[PROPS[k]] !== false && (k === 'zoom' || k === 'opacity' || p[PROPS[k]] !== 0)) r[k] = p[PROPS[k]]; return r; };
  const setMotion = async (t, a) => { for (const k in PROPS) if (a[k] != null) { if (!await t.SetProperty(PROPS[k], a[k])) throw new Error('DaVinci refused ' + k + ' = ' + a[k]); if (k === 'zoom') await t.SetProperty('ZoomY', a[k]); } };
  const item = async (p, id) => { const m = await clips(p, async c => await c.GetUniqueId() === id ? c : undefined); if (!m) throw new Error('No media pool item ' + id); return m; };
  const track = t => { const m = /^([VA])(\d+)$/i.exec(t || ''); if (!m) throw new Error('Track must look like V1 or A2'); return { k: m[1].toUpperCase(), i: +m[2] }; };
  const goTo = async (c, sec) => { const s = await c.tl.GetStartTimecode(); return c.tl.SetCurrentTimecode(framesTc(tcFrames(s, c.fps) + Math.round(sec * c.fps), c.fps, /;/.test(s))); };

  const H = {
    timeline: async (a, c) => { const from = a.from || 0, to = a.to == null ? 1e9 : a.to, r = [], s = await H.size(a, c); await each(c, async (t, k, i) => { const x = (num(await t.GetStart()) - c.start) / c.fps, y = (num(await t.GetEnd()) - c.start) / c.fps; if (y > from + .001 && x < to - .001) r.push(await info(t, k, i, c, a.full)); });
      return { name: await c.tl.GetName(), id: await c.tl.GetUniqueId(), ...s, fps: c.fps, end: (num(await c.tl.GetEndFrame()) - c.start) / c.fps, videoTracks: num(await c.tl.GetTrackCount('video')), audioTracks: num(await c.tl.GetTrackCount('audio')), clips: r }; },
    size: async (a, c) => ({ width: num(await c.tl.GetSetting('timelineResolutionWidth')), height: num(await c.tl.GetSetting('timelineResolutionHeight')) }),
    selection: async (a, c) => { const t = await c.tl.GetCurrentVideoItem(); return t ? [await info(t, 'V', num((await t.GetTrackTypeAndIndex() || [])[1]) || 1, c, true)] : []; },
    bins: async (a, c) => { const q = String(a.query || '').toLowerCase().split(/\s+/), r = [], lim = a.limit || 60; let n = 0; await clips(c.p, async (m, at) => { const name = await m.GetName(), f = await m.GetClipProperty('File Path') || ''; if (!q.every(w => (at + name + ' ' + f).toLowerCase().includes(w))) return; n++; if (r.length < lim) r.push({ id: await m.GetUniqueId(), bin: at, name, media: f, length: await m.GetClipProperty('Duration') }); }); return { total: n, items: r }; },
    item: async (a, c) => { const m = await item(c.p, a.id); return { id: a.id, name: await m.GetName(), media: await m.GetClipProperty('File Path') }; },
    seqs: async (a, c) => { const r = [], id = c.tl ? await c.tl.GetUniqueId() : null; for (let i = 1, n = num(await c.p.GetTimelineCount()); i <= n; i++) { const t = await c.p.GetTimelineByIndex(i), k = await t.GetUniqueId(); r.push({ id: k, name: await t.GetName(), end: (num(await t.GetEndFrame()) - num(await t.GetStartFrame())) / rate(await t.GetSetting('timelineFrameRate')), active: k === id }); } return r; },
    openSeq: async (a, c) => { for (let i = 1, n = num(await c.p.GetTimelineCount()); i <= n; i++) { const t = await c.p.GetTimelineByIndex(i); if (await t.GetUniqueId() === a.id) { await c.p.SetCurrentTimeline(t); return { id: a.id }; } } throw new Error('Could not open that timeline'); },
    go: async (a, c) => { await goTo(c, a.at); return { at: a.at }; },
    cuts: async (a, c) => { const r = []; for (let i = 1, n = num(await c.tl.GetTrackCount('video')); i <= n; i++) for (const t of await c.tl.GetItemListInTrack('video', i) || []) { const x = await info(t, 'V', i, c); if (!x.off && !/^Adjustment Clip/i.test(x.name)) r.push([x.id, x.name, +x.start.toFixed(5), +x.end.toFixed(5), +x.srcIn.toFixed(5), x.speed]); } return r; },
    frame: async (a, c) => { const was = await c.tl.GetCurrentTimecode(); if (a.at != null && !await goTo(c, a.at)) throw new Error('DaVinci could not move the playhead. Ask the user to go to the Edit or Color page.'); try { await wait(150); if (!await c.p.ExportCurrentFrameAsStill(a.path)) throw new Error('DaVinci did not write the frame. Ask the user to go to the Edit or Color page.'); } finally { await c.tl.SetCurrentTimecode(was); } return { path: a.path }; },
    encode: async (a, c) => { // the user's Deliver page is put back as it was: Resolve only shows it through a job, so one is made and removed
      let page = null; try { page = await c.R.GetCurrentPage(); } catch (e) {} // first: even reading the render settings jumps to the Deliver page
      const P = c.p, jobs = async () => await P.GetRenderJobList() || [], was = await P.GetCurrentRenderFormatAndCodec(), mode = await P.GetCurrentRenderMode(); if (await P.IsRenderingInProgress()) throw new Error('DaVinci is already rendering');
      let b = null, id, out; try { const k = await P.AddRenderJob(); if (k) { b = (await jobs()).find(j => j.JobId === k); await P.DeleteRenderJob(k); } } catch (e) {} // nothing set up there yet
      const dir = a.path.replace(/\.mp4$/i, '') + ' rendering', end = num(await c.tl.GetEndFrame()) - 1; fs.mkdirSync(dir, { recursive: true });
      try {
        if (!await P.SetCurrentRenderFormatAndCodec('mp4', 'H264')) throw new Error('DaVinci has no H.264 mp4 render here');
        await P.SetCurrentRenderMode(1); await P.SetRenderSettings({ SelectAllFrames: true, TargetDir: dir, ExportVideo: true, ExportAudio: true });
        id = await P.AddRenderJob(); if (!id) throw new Error('DaVinci did not take the render job'); out = (await jobs()).find(j => j.JobId === id).OutputFilename;
        if (!await P.StartRendering([id])) throw new Error('DaVinci did not start rendering'); let s; do { await wait(1000); s = await P.GetRenderJobStatus(id) || {}; } while (!/complete|fail|cancel/i.test(s.JobStatus || ''));
        if (!/complete/i.test(s.JobStatus)) throw new Error('Render ' + s.JobStatus.toLowerCase() + (s.Error ? ': ' + s.Error : '')); fs.renameSync(path.join(dir, out), a.path); fs.rmdirSync(dir); return { job: id, path: a.path };
      } finally { // after the render, because rendering loads the job's settings into the Deliver page
        if (id) await P.DeleteRenderJob(id); // only Studio's own job leaves the queue
        try { await P.SetCurrentRenderMode(mode); const r = { TargetDir: b ? b.TargetDir : path.dirname(a.path) }; if (b && (num(b.MarkIn) > c.start || num(b.MarkOut) < end)) Object.assign(r, { SelectAllFrames: false, MarkIn: num(b.MarkIn), MarkOut: num(b.MarkOut) }); if (b) { r.ExportVideo = b.IsExportVideo !== false; r.ExportAudio = b.IsExportAudio !== false; }
          await P.SetRenderSettings(r); if (was && was.format && was.codec) await P.SetCurrentRenderFormatAndCodec(was.format, was.codec); } catch (e) {}
        try { if (page && page !== await c.R.GetCurrentPage()) await c.R.OpenPage(page); } catch (e) {} // rendering jumps to the Deliver page
      }
    },

    // --- edits: each returns before/after for the change log ---
    motion: async (a, c) => { const f = await clip(c, a.clip), b = await motion(f.t); await setMotion(f.t, a); const x = await info(f.t, f.k, f.i, c); return { before: b, after: await motion(f.t), name: x.name, at: x.start }; },
    place: async (a, c) => {
      const t = track(a.track), s = Math.round(a.start * c.fps), d = Math.round(a.duration * c.fps), m = await item(c.p, a.item), over = []; if (!(d > 0)) throw new Error('Duration must be above zero');
      await each(c, async (x, k, i) => { if (k === t.k && i === t.i && num(await x.GetStart()) - c.start < s + d && num(await x.GetEnd()) - c.start > s) over.push({ x, r: await info(x, k, i, c, true) }); });
      if (over.length && !a.replace) throw new Error('Something is already there: ' + over[0].r.name + '. Pass replace if that is intended.');
      const type = t.k === 'V' ? 'video' : 'audio'; while (num(await c.tl.GetTrackCount(type)) < t.i) if (!await c.tl.AddTrack(type)) throw new Error('Could not add track ' + a.track);
      if (over.length) await c.tl.DeleteClips(over.map(v => v.x), false);
      const sf = rate(await m.GetClipProperty('FPS')) || c.fps, still = /still/i.test(String(await m.GetClipProperty('Type'))), i = still ? 0 : Math.round((a.srcIn || 0) * sf), n = still ? d : Math.max(1, Math.round(a.duration * sf)), mp = await c.p.GetMediaPool();
      const made = await mp.AppendToTimeline([{ mediaPoolItem: m, startFrame: i, endFrame: i + n, trackIndex: t.i, recordFrame: c.start + s, mediaType: t.k === 'V' ? 1 : 2 }]), x = made && made[0]; if (!x) throw new Error('DaVinci did not place the clip' + (over.length ? '. What was there has been removed: undo in DaVinci brings it back' : ''));
      if (a.motion && t.k === 'V') await setMotion(x, a.motion); return { before: over.map(v => v.r), after: await info(x, t.k, t.i, c, true) };
    },
    sounds: async (a, c) => { // prepared sound effects: into their own bin, then onto free audio tracks
      const L = (a.sounds || []).map(x => ({ lane: 1, ...x, a: Math.round(x.start * c.fps), n: Math.max(1, Math.round(x.seconds * c.fps)) })); if (!L.length) throw new Error('No sounds given');
      for (const x of L) if (!fs.existsSync(x.file)) throw new Error('Not found: ' + x.file);
      const need = Math.max(...L.map(x => x.lane)), busy = []; await each(c, async (t, k, i) => { if (k === 'A') busy.push([i, num(await t.GetStart()) - c.start, num(await t.GetEnd()) - c.start]); });
      const have = num(await c.tl.GetTrackCount('audio')), locked = []; for (let i = 1; i <= have; i++) if (await c.tl.GetIsTrackLocked('audio', i)) locked.push(i);
      const free = b => L.every(x => !locked.includes(b + x.lane) && !busy.some(([i, s, e]) => i === b + x.lane && e > x.a && s < x.a + x.n)); let base;
      if (a.track) { const t = track(a.track); if (t.k !== 'A') throw new Error('Sounds go on an audio track'); base = t.i - 1; if (!free(base)) throw new Error('Something is already on ' + a.track + ' or the tracks after it at those times'); } else { base = 0; while (!free(base)) base++; }
      while (num(await c.tl.GetTrackCount('audio')) < base + need) if (!await c.tl.AddTrack('audio', 'stereo')) throw new Error('Could not add an audio track');
      const mp = await c.p.GetMediaPool(), root = await mp.GetRootFolder(), was = await mp.GetCurrentFolder(); let bin; for (const f of await root.GetSubFolderList() || []) if (await f.GetName() === 'Claude SFX') bin = f;
      const got = {}, key = p => path.normalize(String(p)).toLowerCase(), scan = async () => { for (const m of await bin.GetClipList() || []) got[key(await m.GetClipProperty('File Path'))] = m; };
      try { if (!bin) bin = await mp.AddSubFolder(root, 'Claude SFX'); if (!bin) throw new Error('Could not make the Claude SFX bin'); await scan(); const miss = L.filter(x => !got[key(x.file)]).map(x => x.file); if (miss.length) { await mp.SetCurrentFolder(bin); await mp.ImportMedia(miss); await scan(); } } finally { if (was) await mp.SetCurrentFolder(was); }
      const after = []; for (const x of L) {
        const m = got[key(x.file)]; if (!m) throw new Error('DaVinci did not import ' + x.file); const r = rate(await m.GetClipProperty('FPS')) || c.fps;
        const made = await mp.AppendToTimeline([{ mediaPoolItem: m, startFrame: 0, endFrame: Math.max(1, Math.round(x.seconds * r)), trackIndex: base + x.lane, recordFrame: c.start + x.a, mediaType: 2 }]); if (!made || !made[0]) throw new Error('DaVinci did not place ' + x.name + '. ' + after.length + ' sounds before it are on the timeline.');
        after.push(await info(made[0], 'A', base + x.lane, c));
      } return { before: null, after };
    },
    remove: async (a, c) => { const f = await clip(c, a.clip), b = await info(f.t, f.k, f.i, c, true); if (!await c.tl.DeleteClips([f.t], false)) throw new Error('DaVinci did not remove it'); return { before: b }; },
    enable: async (a, c) => { const f = await clip(c, a.clip), b = await info(f.t, f.k, f.i, c); await f.t.SetClipEnabled(!!a.on); return { before: b, after: await info(f.t, f.k, f.i, c) }; },
    grade: async (a, c) => { // SetCDL wants every value, and Resolve cannot say what is there now
      if (a.slope == null && a.offset == null && a.power == null && a.saturation == null) throw new Error('Give slope, offset, power or saturation');
      const f = await clip(c, a.clip), x = await info(f.t, f.k, f.i, c), s = (q, d) => q == null ? [d, d, d].join(' ') : (Array.isArray(q) ? q : [q, q, q]).join(' '), v = { NodeIndex: String(a.node || 1), Slope: s(a.slope, 1), Offset: s(a.offset, 0), Power: s(a.power, 1), Saturation: String(a.saturation == null ? 1 : a.saturation) };
      if (!await f.t.SetCDL(v)) throw new Error('DaVinci refused the grade'); return { before: null, after: v, name: x.name, at: x.start }; },
    grades: async (a, c) => { // many shots at once; the look LUT sits on the same node and is applied after the correction
      const L = a.clips || []; if (!L.length) throw new Error('No clips given'); let lut; const all = {}, after = [];
      await each(c, async (t, k, i) => { if (k === 'V') all[await t.GetUniqueId()] = { t, k, i }; }); for (const g of L) if (!all[g.clip]) throw new Error('Clip ' + g.clip + ' is not on the timeline');
      if (a.lut) { const dir = path.join(process.env.ProgramData || 'C:\\ProgramData', 'Blackmagic Design', 'DaVinci Resolve', 'Support', 'LUT', 'Claude'); fs.mkdirSync(dir, { recursive: true }); lut = path.join(dir, (await c.p.GetName() + ' ' + Date.now().toString(36)).replace(/[^\w .-]/g, '_') + '.cube'); fs.copyFileSync(a.lut, lut); await c.p.RefreshLUTList(); }
      const s = (q, d) => (q || [d, d, d]).join(' ');
      for (const g of L) {
        const f = all[g.clip], v = { NodeIndex: '1', Slope: s(g.slope, 1), Offset: s(g.offset, 0), Power: s(g.power, 1), Saturation: String(g.saturation == null ? 1 : g.saturation) }, name = await f.t.GetName();
        if (!await f.t.SetCDL(v)) throw new Error('DaVinci refused the grade on ' + name + '. ' + after.length + ' clips before it are done.');
        if (lut && !await (await f.t.GetNodeGraph()).SetLUT(1, lut)) throw new Error('DaVinci did not take the look on ' + name + '. ' + after.length + ' clips before it are done.'); after.push({ clip: g.clip, name, start: (num(await f.t.GetStart()) - c.start) / c.fps });
      } return { before: null, after };
    },
    lut: async (a, c) => { const f = await clip(c, a.clip), g = await f.t.GetNodeGraph(), n = a.node || 1, x = await info(f.t, f.k, f.i, c), b = await g.GetLUT(n); if (!await g.SetLUT(n, a.path)) throw new Error('DaVinci did not take that LUT. Its path must be in DaVinci\'s LUT folder.'); return { before: b, after: a.path, name: x.name, at: x.start }; },
    import: async (a, c) => { const mp = await c.p.GetMediaPool(), r = await mp.ImportMedia([].concat(a.paths)), out = []; for (const m of r || []) out.push({ id: await m.GetUniqueId(), name: await m.GetName() }); if (!out.length) throw new Error('Nothing was imported'); return { before: null, after: out }; },
    code: async (a, c) => { const F = Object.getPrototypeOf(async () => {}).constructor, v = await new F('resolve', 'project', 'timeline', 'mediaPool', a.code)(c.R, c.p, c.tl, await c.p.GetMediaPool()); if (v === undefined) return null; try { const s = JSON.stringify(v); return s === undefined || (s === '{}' && Object.keys(v).length) ? String(v) : JSON.parse(s); } catch (e) { return String(v); } },

    // Studio's comments as timeline markers, two-way: whichever side changed since the last sync wins. The link sits in the marker's hidden customData.
    markers: async (a, c) => {
      const raw = await readMarkers(c.tl), all = [], by = {}, at = {}, out = { moved: [], written: {}, fresh: [], gone: [], edited: [], dupes: [], errors: [] }, re = /(?:^|\|)studio:([\w-]+)$/, fps = c.fps, known = a.known || {};
      for (const k in raw) { const m = raw[k], x = { f: Math.round(+k), color: m.color, name: String(m.name || ''), note: String(m.note || '').replace(/\r\n?/g, '\n'), dur: Math.max(1, Math.round(num(m.duration))), data: String(m.customData || '') }, t = re.exec(x.data); if (t && !by[t[1]]) by[x.key = t[1]] = x; at[x.f] = x; all.push(x); }
      const see = (x, g) => { const i = COLORS.indexOf(String(x.color).toLowerCase()); return { t: x.f / fps, e: (x.f + (x.dur > 1 ? x.dur : 0)) / fps, g, n: x.name, c: x.note, k: i < 0 ? null : i, y: x.color === CHAPTER ? 'Chapter' : 'Comment' }; }, tag = (x, k) => (x.data.replace(re, '') ? x.data.replace(re, '') + '|' : '') + 'studio:' + k;
      const add = x => c.tl.AddMarker(x.f, x.color, x.name, x.note, x.dur, x.data);
      for (const it of a.items) {
        const kn = known[it.key], m = by[it.key]; if (!m && kn) { out.gone.push(it.key); continue; }
        try {
          if (m) { m.used = true; const v = see(m, it.key);
            if (kn) { const moved = Math.abs(v.t - kn.t) > .5 / fps || Math.abs(v.e - kn.e) > .5 / fps, edit = v.n !== kn.n || v.c !== kn.c || v.k !== kn.k || v.y !== kn.y; if (moved) out.moved.push({ key: it.key, start: v.t, end: v.e }); if (edit) out.edited.push({ key: it.key, name: v.n, text: v.c, color: v.k, type: v.y }); if (moved || edit) { out.written[it.key] = v; continue; } } }
          const f = Math.max(0, Math.round(it.start * fps)), w = { f, color: it.type === 'Chapter' ? CHAPTER : cap(COLORS[it.color] || COLORS[0]), name: it.name || '', note: it.text || '', dur: Math.max(1, Math.round((Math.max(it.start, it.end) - it.start) * fps)), data: tag(m || { data: '' }, it.key) };
          if (m && ['f', 'color', 'name', 'note', 'dur', 'data'].every(k => m[k] === w[k])) { out.written[it.key] = see(m, it.key); continue; }
          while (at[w.f] && at[w.f] !== m) if (++w.f > f + 12) throw new Error('Too many markers at that frame'); // DaVinci holds one marker per frame: take the next free one
          if (m) { await c.tl.DeleteMarkerAtFrame(m.f); delete at[m.f]; } // no edit in Resolve's API: replace it
          if (!await add(w)) { if (m) { await add(m); at[m.f] = m; } throw new Error('DaVinci did not take the marker'); }
          at[w.f] = w; w.used = true; const v = out.written[it.key] = see(w, it.key); if (w.f !== f) out.moved.push({ key: it.key, start: v.t, end: v.e });
        } catch (e) { out.errors.push(it.key + ': ' + e.message); if (kn) out.written[it.key] = kn; }
      }
      for (const m of all) { if (m.used) continue; try {
        if (m.key && known[m.key]) { if (!out.gone.includes(m.key)) await c.tl.DeleteMarkerAtFrame(m.f); continue; } // its comment was deleted in Studio
        const k = m.key || 'pm' + Date.now().toString(36) + m.f.toString(36), v = see(m, k); if (!m.key && !await c.tl.UpdateMarkerCustomData(m.f, tag(m, k))) throw new Error('could not be linked');
        out.fresh.push({ key: k, start: v.t, end: v.e, name: v.n, text: v.c, color: v.k == null ? undefined : v.k, type: v.y }); out.written[k] = v;
      } catch (e) { out.errors.push('new marker: ' + e.message); } }
      return out;
    }
  };

  async function state() {
    const { p, tl } = await now(), name = await p.GetName(), id = await p.GetUniqueId(), dir = await folder(p, id, name), r = { project: name + '.drp', path: path.join(dir, name.replace(/[\\/:*?"<>|]/g, '_') + '.drp'), seqs: [] };
    if (!seqs || seqs.id !== id) seqs = { id, list: (await H.seqs({}, { p, tl })).map(q => ({ id: q.id, name: q.name })) }; r.seqs = seqs.list;
    if (tl) { const fps = rate(await tl.GetSetting('timelineFrameRate')), a = num(await tl.GetStartFrame()); r.seq = await tl.GetName(); r.seqId = await tl.GetUniqueId(); r.fps = fps; r.end = (num(await tl.GetEndFrame()) - a) / fps; r.t = Math.max(0, (tcFrames(await tl.GetCurrentTimecode(), fps) - tcFrames(await tl.GetStartTimecode(), fps)) / fps); r.tin = 0; r.tout = r.end;
      try { const m = (await tl.GetMarkInOut() || {}).video; if (m) { if (m.in != null) r.tin = m.in / fps; if (m.out != null) r.tout = (m.out + 1) / fps; } } catch (e) {} const s = await H.size({}, { tl }); r.w = s.width; r.h = s.height; }
    return r;
  }
  return async (fn, args) => {
    if (fn === 'rn_state') return state();
    if (fn === 'rn_save') { const { pm, p } = await now(), name = await p.GetName(), f = path.join(os.tmpdir(), 'claude-studio-' + process.pid + '.drp'); await pm.SaveProject(); try { fs.unlinkSync(f); } catch (e) {} if (!await pm.ExportProject(name, f, false)) throw new Error('DaVinci did not export a project copy'); return { path: f }; }
    const [name, a] = args || []; if (fn !== 'lv_call' || !Object.prototype.hasOwnProperty.call(H, name)) throw new Error('Unknown command ' + name);
    return H[name](a || {}, name === 'seqs' || name === 'openSeq' ? await now() : await cur(a && a.__seq, name));
  };
}
module.exports = { create, APP, COLORS, CHAPTER, tcFrames, framesTc, rate, jobFolder };
