// Claude Studio: the panel. Talks to the app through host() (host.jsx in Premiere, resolve.js in DaVinci) and to everything else through live.js.
(function () {
  var $ = function (i) { return document.getElementById(i); }, Q = function (s, r) { return [].slice.call((r || document).querySelectorAll(s)); };
  var APP = window.STUDIO_APP || { name: 'Premiere', colors: ['green', 'red', 'purple', 'orange', 'yellow', 'white', 'blue', 'cyan'], hex: ['#58b84a', '#e0483f', '#a456d0', '#f08c35', '#e3cd3c', '#ececec', '#4878e0', '#3ec6d6'], def: 3 };
  var cep = window.__adobe_cep__, node = (window.cep_node && window.cep_node.require) || window.STUDIO_REQUIRE, fs, path, cp, L, root, st = {}, view = 'bank', bankFilter = 'open', cmp = null;
  var data = { comments: [], bookmarks: [], versions: [] }, ver = null, inT = null, outT = null, linked = false, frameShot = null, lastSeq = null;
  var aspectMode = 'auto', cropPos = 'center', safeGuides = false, showAllTls = false;
  var portMaxH = parseInt(localStorage.studio_port_h, 10) || 0;

  function say(t, info) { var m = $('msg'); m.textContent = t || ''; m.hidden = !t; m.className = info ? 'info' : ''; if (t && info) setTimeout(function () { if (m.textContent === t) m.hidden = true; }, 4000); }
  function el(t, c, x) { var e = document.createElement(t); if (c) e.className = c; if (x != null) e.textContent = x; return e; }
  function ico(n) { var s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); s.setAttribute('class', 'i'); var u = document.createElementNS('http://www.w3.org/2000/svg', 'use'); u.setAttribute('href', '#i-' + n); s.appendChild(u); return s; }
  function btn(cls, icon, label, f) { var b = el('button', cls); if (icon) b.appendChild(ico(icon)); if (label) b.appendChild(document.createTextNode(label)); b.onclick = f; return b; }
  function tc(s) { return RN.tc(s || 0, st.fps || 25); }
  function short(s) { s = Math.max(0, s || 0); var m = Math.floor(s / 60), x = s - m * 60; return (m < 10 ? '0' : '') + m + ':' + (x < 10 ? '0' : '') + x.toFixed(1); }
  function js(v) { return JSON.stringify(v).replace(/[\u007f-\uffff]/g, function (c) { return '\\u' + ('0000' + c.charCodeAt(0).toString(16)).slice(-4); }); }
  function host(fn) {
    var args = [].slice.call(arguments, 1).map(js).join(',');
    if (window.STUDIO_HOST) return window.STUDIO_HOST(fn, [].slice.call(arguments, 1));
    return new Promise(function (ok, no) { cep.evalScript(fn + '(' + args + ')', function (r) { var v; try { v = JSON.parse(r); } catch (e) { return no(new Error('Premiere did not answer. Close and reopen Claude Studio.')); } if (v && v.error) no(new Error(v.error)); else ok(v); }); });
  }
  function fileUrl(p) { if (window.STUDIO_FILEURL) return window.STUDIO_FILEURL(p); return 'file:///' + String(p).replace(/\\/g, '/').split('/').map(encodeURIComponent).join('/').replace(/^([A-Za-z])%3A/, '$1:'); }
  function guard(f) { return function () { try { var r = f.apply(this, arguments); if (r && r.catch) r.catch(function (e) { say(e.message); }); } catch (e) { say(e.message); } }; }

  // ---------- start ----------
  try {
    fs = node('fs'); path = node('path'); cp = node('child_process');
    var here = window.STUDIO_DIR || decodeURIComponent(cep.getSystemPath('extension')).replace(/^file:\/{2,3}(?=[A-Za-z]:)/, '');
    root = JSON.parse(fs.readFileSync(path.join(here, 'config.json'), 'utf8').replace(/^\uFEFF/, '')).root;
    L = (window.STUDIO_LIVE || node(path.join(here, 'live.js')))({ root: root, host: host, state: function () { return st; }, RN: RN, app: window.STUDIO_APP });
  } catch (e) { say('Claude Studio could not start: ' + e.message); return; }

  // ---------- state from Premiere ----------
  var busyPoll = false, mkRound = 0, mkTimer = null, pr = {};
  // Studio shows the timeline that is open in the app and changes with it. A pinned timeline stays, whatever is open: its markers keep syncing.
  function pinned() { try { return L.settings().pin || null; } catch (e) { return null; } }
  function compose(s, prev) { prev = prev || {};
    var p = pinned(), o = {}; for (var k in s) o[k] = s[k];
    o.prSeq = s.seq; o.prSeqId = s.seqId; o.pinned = !!p;
    if (!p) { o.onPr = !!s.seqId; return o; }
    var on = s.seqId === p.id; o.seqId = p.id; o.seq = p.name; o.onPr = on;
    if (on) { if (p.fps !== s.fps || p.w !== s.w || p.h !== s.h || p.end !== s.end || p.name !== s.seq) { try { L.set({ pin: { id: p.id, name: s.seq, fps: s.fps, w: s.w, h: s.h, end: s.end } }); } catch (e) {} } }
    else { o.fps = p.fps || s.fps; o.w = p.w || s.w; o.h = p.h || s.h; o.end = p.end || 1; o.t = prev.seqId === p.id ? prev.t || 0 : 0; o.tin = o.tout = 0; }
    return o;
  }
  // Premiere is always watched: project, active timeline, playhead. Each project keeps its own
  // context in its Claude folder (timelines with work in them, the pinned one, comments, chats),
  // and that is loaded whenever the project changes.
  function absorb(s) {
    var prev = st, newProject = !!s.path && s.path !== prev.path;
    pr = s; st = s; // the engine reads the project folder from st: point it at this project first
    if (!s.path) return { newProject: false, prev: prev };
    if (newProject) { try { L.migrate(); } catch (e) {} try { migrateOpened(s); } catch (e) {} ver = null; lastSeq = undefined; L.log('project', 'Watching ' + (s.project || s.path), s.path); }
    st = compose(s, prev);
    return { newProject: newProject, prev: prev };
  }
  function keep(id) { var op = L.settings().opened || []; if (op.indexOf(id) < 0) L.set({ opened: op.concat([id]) }); } // listed in the Bank from now on
  function pin(q) { keep(q.id); L.set({ pin: { id: q.id, name: q.name, fps: q.fps, w: q.w, h: q.h, end: q.end } }); L.log('timeline', 'Pinned: ' + q.name, q.name); restate(); }
  function unpin() { var p = pinned(); if (!p) return; L.set({ pin: null }); L.log('timeline', 'Unpinned: ' + p.name + '. Following ' + APP.name, p.name); restate(); }
  function restate() { var was = st.seqId; st = compose(pr, st); if (st.seqId !== was) moveTo(st.seqId); awayTag(); if (view === 'bank') drawBank(); else { $('where').textContent = st.seq || 'No timeline open'; loadTl(); } }
  // A note being written belongs to the timeline it was started on: it waits there while Studio shows another one.
  var drafts = {}, draftOf = null;
  function moveTo(id) {
    if (draftOf) drafts[draftOf] = { text: $('cText').value, why: $('cWhy').value, frame: frameShot, a: inT, b: outT, linked: linked };
    var d = drafts[id] || {}; draftOf = id; lastSeq = id; ver = null; $('cText').value = d.text || ''; $('cWhy').value = d.why || ''; frameShot = d.frame || null; inT = d.a != null ? d.a : null; outT = d.b != null ? d.b : null; linked = !!d.linked;
    if (frameShot) $('cFrame').src = fileUrl(frameShot); $('cFrame').hidden = !frameShot; if (!cv.hidden) annotating(false); loadTl(); rangeLbl();
  }
  function hostMsg(t) { var m = $('msg'); if (t) say(t); else if (hostMsg.last && m.textContent === hostMsg.last) say(''); hostMsg.last = t; }
  function poll() {
    if (busyPoll) return; busyPoll = true;
    host('rn_state').then(function (s) {
      var ab = absorb(s), prev = ab.prev, newProject = ab.newProject; s = st; var reshape = s.w !== prev.w || s.h !== prev.h, moved = s.onPr !== prev.onPr; if (reshape) layout(); if (moved && view === 'studio') { drawVersions(); awayTag(); compare(); }
      if (newProject) { drawLog(); show(s.seqId ? 'studio' : 'bank'); }
      else if (view === 'bank' && s.seqId && !bankByHand) show('studio'); // it was only there because no timeline was open
      else if (view === 'bank' && s.prSeqId !== prev.prSeqId) drawBank();
      if (s.seqId !== lastSeq) moveTo(s.seqId);
      if (!live() && s.onPr && prev.onPr && s.end !== prev.end) compare(); // the cut changed under this render
      hostMsg('');
      $('brandSub').textContent = view === 'bank' ? 'Timeline Bank' : (s.seq || 'No timeline');
      $('brandSub').hidden = false;
      $('bankActiveBadge').hidden = view !== 'bank' || !s.prSeq;
      if (s.prSeq) $('bankActiveTxt').textContent = APP.name + ': ' + s.prSeq;
      if (view === 'studio') { $('where').textContent = s.seq || 'No timeline open'; if (live() && s.onPr) tick(); if (++mkRound % 4 === 0) L.syncMarkers(s.seqId); }
    }).catch(function (e) { hostMsg(e.message); }).then(function () { busyPoll = false; });
  }
  function migrateOpened(s) { // first run: timelines that already have work open in Studio; the rest stay archived
    var set = L.settings(); if (set.opened) return; var arch = set.archived || [], op = [];
    (s.seqs || []).forEach(function (q) { var d = L.tl(q.id); if (arch.indexOf(q.id) < 0 && (d.comments.length || d.versions.length)) op.push(q.id); });
    L.set({ opened: op });
  }
  function awayTag() { var a = $('awayTag'); if (!a) { a = el('span', 'tag away'); a.id = 'awayTag'; $('where').parentNode.insertBefore(a, $('where').nextSibling); }
    a.hidden = view !== 'studio' || !st.seqId || st.onPr; a.textContent = APP.name + ' is on ' + (st.prSeq || 'another timeline'); a.title = 'Studio is pinned to ' + st.seq + '. Your markers go there.';
    var b = $('pinBtn'); b.hidden = view !== 'studio' || !st.seqId; b.classList.toggle('on', !!st.pinned); b.setAttribute('aria-pressed', !!st.pinned); b.title = st.pinned ? 'Pinned: Studio stays on ' + st.seq + '. Click to follow ' + APP.name + ' again' : 'Studio follows ' + APP.name + '. Click to stay on this timeline'; }
  function loadTl() { if (!st.seqId) return; try { L.recover(st.seqId); data = L.tl(st.seqId); } catch (e) { return; } drawVersions(); drawComments(); drawBookmarks(); drawMarks(); compare(); }
  L.on(function (k, v) {
    if (k === 'data' && v === st.seqId) { clearTimeout(mkTimer); mkTimer = setTimeout(function () { L.syncMarkers(st.seqId); }, 500); data = L.tl(v); if (data.comments.length || data.versions.length) keep(v); drawComments(); drawBookmarks(); drawMarks(); drawVersions(); }
    if (k === 'log') addLog(v);
    if (k === 'gone' && st.pinned && v === st.seqId) { var nm = st.seq; unpin(); say(nm + ' is no longer in the project, so Studio follows ' + APP.name + ' again.', true); }
    if (k === 'version') { data = L.tl(st.seqId); drawVersions(); }
  });

  // ---------- views ----------
  var bankByHand = false;
  function show(v) {
    view = v; if (v !== 'bank') bankByHand = false; $('bank').hidden = v !== 'bank'; $('studio').hidden = v !== 'studio';
    $('toBank').hidden = v !== 'studio'; $('verSel').hidden = v !== 'studio'; $('fioBtn').hidden = v !== 'studio';
    $('hStatus').hidden = v !== 'studio';
    $('bankActiveBadge').hidden = v !== 'bank' || !st.seq;
    $('where').textContent = v === 'bank' ? 'Timeline Bank' : st.seq || 'No timeline open';
    $('brandSub').textContent = v === 'bank' ? 'Timeline Bank' : (st.seq || 'No timeline');
    $('brandSub').hidden = false;
    if (v === 'bank') drawBank(); else { loadTl(); layout(); } awayTag();
  }
  $('toBank').onclick = function () { bankByHand = true; show('bank'); };
  $('pinBtn').onclick = guard(function () { if (st.pinned) unpin(); else pin({ id: st.seqId, name: st.seq, fps: st.fps, w: st.w, h: st.h, end: st.end }); });
  Q('[data-toggle]').forEach(function (b) { b.onclick = function () { var s = $(b.dataset.toggle); s.classList.toggle('collapsed'); b.setAttribute('aria-expanded', !s.classList.contains('collapsed')); }; });

  // ---------- menu ----------
  $('moreBtn').onclick = function (e) { e.stopPropagation(); var m = $('menu'); m.hidden = !m.hidden; $('moreBtn').setAttribute('aria-expanded', !m.hidden); };
  document.addEventListener('click', function () { $('menu').hidden = true; $('moreBtn').setAttribute('aria-expanded', 'false'); });
  Q('#menu button').forEach(function (b) { b.onclick = guard(function () {
    var a = b.dataset.a; if (!a) return; $('menu').hidden = true;
    if (a === 'version') return makeVersion();
    if (a === 'log') { var lg = $('logsec'); lg.classList.add('pop'); lg.classList.remove('collapsed'); }
    if (a === 'collapse') ['bmsec', 'logsec'].forEach(function (i) { if ($(i)) $(i).classList.add('collapsed'); });
    if (a === 'expand') Q('.collapsed').forEach(function (s) { s.classList.remove('collapsed'); });
    if (a === 'resetSplit') { resetSplitLayout(); }
    if (a === 'notes') { var f = path.join(L.dir(), 'exports', (st.seq || 'timeline').replace(/[^\w .-]/g, '_') + ' - notes.md'), d = L.tl(st.seqId);
      fs.writeFileSync(f, '# ' + st.seq + ' notes\n\n' + d.comments.map(function (c) { return '- [' + c.status + '] ' + tc(c.start) + (c.end > c.start ? ' to ' + tc(c.end) : '') + ' (v' + c.version + ', ' + c.author + '): ' + c.text + (c.why ? '\n  Why: ' + c.why : '') + c.replies.map(function (r) { return '\n  ' + r.by + ': ' + r.text; }).join(''); }).join('\n') + '\n\n## Bookmarks\n' + d.bookmarks.map(function (b) { return '- ' + tc(b.at) + ' ' + b.label; }).join('\n') + '\n');
      L.log('notes', 'Exported marker notes', path.basename(f)); say('Saved ' + f, true); }
    if (a === 'fio') openFio();
    if (a === 'folder') cp.spawn('explorer.exe', [L.dir()], { detached: true });
  }); });

  // ---------- Timeline Bank ----------
  Q('.tabs button').forEach(function (b) { b.onclick = function () { bankFilter = b.dataset.f; showAllTls = false; Q('.tabs button').forEach(function (x) { x.setAttribute('aria-selected', x === b); }); drawBank(); }; });
  $('tlsMoreBtn').onclick = function () { showAllTls = !showAllTls; drawBank(); };
  function thumb(sid, v) {
    if (!v || v.status !== 'ready') return null; var t = L.tmp('thumb-' + sid + '-v' + v.n + '.jpg');
    if (!fs.existsSync(t)) { try { cp.execFile('ffmpeg', ['-v', 'error', '-y', '-ss', '1', '-i', v.video, '-frames:v', '1', '-vf', 'scale=480:-2', t], { windowsHide: true }, function () { if (view === 'bank') drawBank(); }); } catch (e) {} return null; }
    return t;
  }
  function drawBank() {
    if (!st.path) { $('tls').textContent = ''; $('tlsMoreWrap').hidden = true; $('tls').appendChild(el('div', 'card empty-note', 'Open a project in ' + APP.name + '.')); return; }
    host('lv_call', 'seqs', {}).then(function (seqs) {
      var set = L.settings(), op = set.opened || [], pid = set.pin && set.pin.id;
      var cards = seqs.map(function (q) { var d = L.tl(q.id); return { q: q, d: d, open: op.indexOf(q.id) >= 0 || q.active }; });
      $('nAll').textContent = cards.filter(function (c) { return c.open; }).length; $('nArch').textContent = cards.filter(function (c) { return !c.open; }).length;
      var filtered = cards.filter(function (c) { return bankFilter === 'arch' ? !c.open : c.open; });
      var limit = bankFilter === 'arch' ? 1e9 : 6, visible = showAllTls ? filtered : filtered.slice(0, limit);
      var box = $('tls'); box.textContent = '';
      visible.forEach(function (c) {
        var a = el('article', 'card tl' + (c.q.id === st.seqId ? ' active' : '') + (c.open ? '' : ' arch')), last = c.d.versions[c.d.versions.length - 1];
        if (c.open) { var pic = el('div', 'pic'), im = thumb(c.q.id, last); if (im) { var i = el('img'); i.src = fileUrl(im) + '?' + last.n; i.alt = ''; pic.appendChild(i); } else pic.appendChild(ico('tl'));
          if (c.q.id === pid) pic.appendChild(el('span', 'pill w a', 'Pinned')); pic.appendChild(el('span', 'tag b', short(c.q.end))); a.appendChild(pic); }
        var h = el('h2', '', c.q.name); if (c.q.active) h.appendChild(el('span', 'tag', 'active in ' + APP.name)); a.appendChild(h);
        a.appendChild(el('div', 'muted', c.d.versions.length + ' version' + (c.d.versions.length === 1 ? '' : 's') + ' · ' + c.d.comments.filter(function (x) { return x.status !== 'done'; }).length + ' comments'));
        var f = el('div', 'foot');
        if (c.open) {
          f.appendChild(btn('pill ' + (c.q.id === st.seqId ? 'p' : 's'), 'play', 'Open', guard(function () { if (!c.q.active) pin(c.q); else if (pid && pid !== c.q.id) unpin(); show('studio'); }))); // one that is not open in the app can only be held by pinning it
          var pb = el('button', 'iconbtn' + (c.q.id === pid ? ' on' : '')); pb.appendChild(ico('pin')); pb.title = c.q.id === pid ? 'Unpin: follow ' + APP.name : 'Pin: Studio stays on this timeline'; pb.setAttribute('aria-label', (c.q.id === pid ? 'Unpin ' : 'Pin ') + c.q.name); pb.onclick = guard(function () { if (c.q.id === pid) unpin(); else pin(c.q); }); f.appendChild(pb);
          var ab = el('button', 'iconbtn'); ab.appendChild(ico('arch')); ab.title = 'Archive: take it off this list'; ab.setAttribute('aria-label', 'Archive ' + c.q.name);
          ab.onclick = guard(function () { var s2 = L.settings(), ch = { opened: (s2.opened || []).filter(function (x) { return x !== c.q.id; }) }; if (s2.pin && s2.pin.id === c.q.id) ch.pin = null; L.set(ch); restate(); }); if (!c.q.active) f.appendChild(ab);
        } else f.appendChild(btn('pill g', 'add', 'Add to Studio', guard(function () { var s2 = L.settings(); L.set({ opened: (s2.opened || []).concat([c.q.id]) }); drawBank(); })));
        a.appendChild(f); box.appendChild(a);
      });
      if (!filtered.length) box.appendChild(el('div', 'card empty-note', bankFilter === 'arch' ? 'Nothing archived.' : 'Timelines you mark or render are listed here.'));
      var rem = filtered.length - limit;
      $('tlsMoreWrap').hidden = rem <= 0;
      if (rem > 0) $('tlsMoreLbl').textContent = showAllTls ? 'Show fewer sessions' : 'Show ' + rem + ' more session' + (rem === 1 ? '' : 's');
    }).catch(function (e) { say(e.message); });
  }
  $('newSess').onclick = guard(function () { if (!pr.seqId) throw new Error('Open a timeline in ' + APP.name + ' first'); unpin(); show('studio'); });

  // ---------- versions and player ----------
  var vid = $('vid');
  function drawVersions() {
    var s = $('verSel'), keep = ver; s.textContent = '';
    var lv = el('option', '', 'Live timeline'); lv.value = 'live'; s.appendChild(lv);
    data.versions.slice().reverse().forEach(function (v) { var o = el('option', '', 'v' + v.n + (v.status === 'ready' ? '' : v.status === 'rendering' ? ' (rendering)' : ' (failed)')); o.value = v.n; o.disabled = v.status !== 'ready'; s.appendChild(o); });
    var ready = data.versions.filter(function (v) { return v.status === 'ready'; });
    var rendering = data.versions.filter(function (v) { return v.status === 'rendering'; })[0];
    $('render').disabled = !!rendering || st.onPr === false; $('render').title = st.onPr === false ? 'Switch ' + APP.name + ' to ' + st.seq + ' to render it' : 'Render preview'; $('renderLbl').textContent = rendering ? 'Rendering v' + rendering.n + '...' : 'Render preview';
    if (keep !== 'live' && (keep == null || !ready.some(function (v) { return v.n === keep; }))) keep = ready.length ? ready[ready.length - 1].n : 'live';
    if (st.onPr === false && keep === 'live' && ready.length) keep = ready[ready.length - 1].n;
    if (keep !== ver || (keep !== 'live' && vid.dataset.n != keep)) loadVersion(keep); else s.value = keep;
  }
  function loadVersion(n) {
    ver = n; var v = data.versions.filter(function (x) { return x.n === n; })[0];
    $('noVid').hidden = !!v; vid.hidden = !v; cmp = null; $('verSel').value = v ? n : 'live';
    $('noVidH').textContent = data.versions.some(function (x) { return x.status === 'ready'; }) ? 'Live timeline' : 'No rendered version yet';
    if (v) { vid.src = fileUrl(v.video); vid.dataset.n = n; } else { vid.pause(); vid.removeAttribute('src'); vid.dataset.n = ''; }
    $('annot').disabled = !v; $('play').disabled = !v; tick(); drawMarks(); layout(); compare();
  }
  // A render shows the cut as it was. compare() says if that is still the cut, and gives the two-way time map.
  function compare() {
    var n = ver, sid = st.seqId; oldTag(); if (live() || !sid) { cmp = null; oldTag(); return Promise.resolve(); }
    return L.compare(sid, n).then(function (r) { if (ver !== n || st.seqId !== sid) return; cmp = r;
      if (r && !r.known && st.onPr) cmp = { known: false, same: !!vid.duration && Math.abs(vid.duration - st.end) < 1.5 / (st.fps || 25), asked: true };
      if (cmp && cmp.asked && vid.duration && !cmp.same && !compare['v' + sid + n]) { compare['v' + sid + n] = 1; loadVersion('live'); say('v' + n + ' is from an older cut, so Studio is on the live timeline. Render to watch the current cut.', true); return; } // an old render with no record of its cut: marks on it cannot be placed
      oldTag(); drawMarks(); }).catch(function () {});
  }
  function oldTag() { var a = $('oldTag'); if (!a) { a = el('span', 'tag away'); a.id = 'oldTag'; $('verSel').parentNode.insertBefore(a, $('verSel').nextSibling); }
    a.hidden = view !== 'studio' || live() || !cmp || cmp.same !== false; a.textContent = 'Older cut'; a.title = cmp && cmp.known ? 'The timeline changed after this render. Markers made here go to the same shot on the timeline.' : 'The timeline changed after this render, and it kept no record of its cut. Mark on the live timeline instead.'; }
  function toTimeline(t) { return live() || !cmp || cmp.same ? t : cmp.toLive ? cmp.toLive(t) : null; } // render time -> timeline time, null when the shot is gone
  function onScreen(c) { // where a marker sits in what the player shows; null when it is not in it
    if (live()) return c.pend || c.lost ? null : { s: c.start, e: c.end };
    if (c.vs != null && c.version === ver) return { s: c.vs, e: c.ve };
    if (c.pend || c.lost) return null; if (!cmp || cmp.same) return { s: c.start, e: c.end };
    if (!cmp.toRender) return null; var a = cmp.toRender(c.start); return a == null ? null : { s: a, e: a + (c.end - c.start) }; }
  function goTo(c) { var p = onScreen(c); if (p) return seek(p.s, true); if (c.vs != null && data.versions.some(function (v) { return v.n === c.version && v.status === 'ready'; })) { loadVersion(c.version); return seekWhenReady(c.vs); } loadVersion('live'); seek(c.start, true); }
  function seekWhenReady(t) { if (vid.readyState >= 1) return seek(t); vid.addEventListener('loadedmetadata', function f() { vid.removeEventListener('loadedmetadata', f); seek(t); }); }
  function madeAt(o) { if (!live()) { o.version = ver; o.vlen = vid.duration || null; } else o.version = 0; return o; }
  $('verSel').onchange = function () { loadVersion(this.value === 'live' ? 'live' : +this.value); };
  function makeVersion() { say(APP.rendering || 'Rendering a preview in Media Encoder. You can keep working; it opens here when it is ready.', true); var p = L.exportVersion('Preview'); setTimeout(function () { data = L.tl(st.seqId); drawVersions(); }, 400); return p.then(function (v) { data = L.tl(st.seqId); ver = null; drawVersions(); say('Version ' + v.n + ' is ready.', true); }); }
  $('render').onclick = guard(makeVersion);
  $('mkVer').onclick = guard(makeVersion);
  function live() { return ver === 'live' || ver == null; }
  function dur() { return !live() && vid.duration && isFinite(vid.duration) ? vid.duration : (st.end || 1); }
  function now() { return RN.snap(live() ? st.t || 0 : vid.currentTime, st.fps); }
  vid.addEventListener('loadedmetadata', function () { layout(); $('tcEnd').textContent = tc(vid.duration); $('endInfo').textContent = short(vid.duration); drawMarks(); tick(); compare(); });
  vid.addEventListener('timeupdate', tick); vid.addEventListener('play', tick); vid.addEventListener('pause', tick);
  vid.addEventListener('error', function () { if (vid.getAttribute('src')) say('This version could not be played here. It is in ' + L.dir() + '\\exports.'); });
  function tick() {
    var t = now(), d = dur(); $('tcNow').textContent = tc(t); $('tcEnd').textContent = tc(d); $('endInfo').textContent = short(d); if (live()) $('liveAt').textContent = tc(t); $('fill').style.width = (100 * t / d) + '%'; $('head').style.left = (100 * t / d) + '%';
    var p = !vid.paused; $('playIco').setAttribute('href', p ? '#i-pause' : '#i-play'); $('playLbl').textContent = p ? 'Pause' : 'Play';
    if (!linked && inT == null) $('cRange').textContent = 'at ' + tc(t);
  }
  $('play').onclick = function () { if (!vid.src) return; if (vid.paused) vid.play(); else vid.pause(); };
  $('mute').onclick = function () { vid.muted = !vid.muted; $('volIco').setAttribute('href', vid.muted ? '#i-mute' : '#i-vol'); $('mute').classList.toggle('on', vid.muted); };

  // ---------- Aspect variations (Auto / 16:9 / 9:16 / 1:1) & Safe Guides ----------
  function refreshAspectControls() {
    Q('[data-aspect]').forEach(function (b) { b.setAttribute('aria-pressed', b.dataset.aspect === aspectMode); });
    Q('[data-crop]').forEach(function (b) {
      var on = b.dataset.crop === cropPos;
      b.setAttribute('aria-pressed', on);
      b.className = 'pill ' + (on ? 's' : 'g');
    });
    $('safeBtn').setAttribute('aria-pressed', safeGuides);
    $('safeBtn').classList.toggle('on', safeGuides);
  }
  Q('[data-aspect]').forEach(function (b) {
    b.onclick = function () { aspectMode = b.dataset.aspect; localStorage.studio_aspect = aspectMode; refreshAspectControls(); layout(); };
  });
  Q('[data-crop]').forEach(function (b) {
    b.onclick = function () { cropPos = b.dataset.crop; localStorage.studio_crop = cropPos; refreshAspectControls(); layout(); };
  });
  $('safeBtn').onclick = function () { safeGuides = !safeGuides; localStorage.studio_safe = safeGuides ? '1' : '0'; refreshAspectControls(); layout(); };
  refreshAspectControls();

  // ---------- layout follows video/selected aspect and panel width ----------
  var NAMED = [[9, 16], [16, 9], [1, 1], [4, 5], [5, 4], [4, 3], [3, 4], [2, 3], [21, 9]];
  function nativeShape() { var w = live() ? st.w : vid.videoWidth, h = live() ? st.h : vid.videoHeight; if (!(w > 0 && h > 0)) { w = st.w || 16; h = st.h || 9; } return { w: w, h: h, r: w / h }; }
  function shapeOf() {
    var n = nativeShape();
    if (aspectMode === '16:9') return { w: 16, h: 9, r: 16 / 9, nat: n };
    if (aspectMode === '9:16') return { w: 9, h: 16, r: 9 / 16, nat: n };
    if (aspectMode === '1:1') return { w: 1, h: 1, r: 1, nat: n };
    return { w: n.w, h: n.h, r: n.r, nat: n };
  }
  function layout(again) {
    var sh = shapeOf(), z = parseFloat(document.body.style.zoom) || 1, W = window.innerWidth / z, H = window.innerHeight / z;
    var kind = sh.r < 0.8 ? 'tall' : sh.r > 1.25 ? 'wide' : 'square';
    var wc = W >= 1020 ? 'w-l' : W >= 760 ? 'w-m' : 'w-s';
    var box = $('studio'), stg = $('stage'), wrap = stg.parentNode;
    box.className = 'sh-' + kind + ' ' + wc;
    $('panelModeTag').textContent = (APP.title || 'Premiere Pro') + ' · ' + (wc === 'w-l' ? 'Landscape' : wc === 'w-m' ? 'Compact' : 'Portrait');

    var nm = NAMED.filter(function (x) { return Math.abs(x[0] / x[1] - sh.r) < 0.01; })[0];
    $('fmt').textContent = (nm ? nm[0] + ':' + nm[1] : sh.r.toFixed(2) + ':1') + (sh.nat.w > 16 ? ' · ' + sh.nat.w + '×' + sh.nat.h : '');

    var isPortraitMode = kind === 'tall';
    $('portraitFraming').hidden = !isPortraitMode;
    $('safeOverlay').hidden = !(isPortraitMode && safeGuides);
    var cropMismatch = Math.abs(sh.r - sh.nat.r) > 0.12;
    stg.classList.toggle('crop-mode', cropMismatch);
    stg.classList.remove('crop-center', 'crop-left', 'crop-right');
    stg.classList.add('crop-' + cropPos);

    // Floating overlay controls in Wide 16:9 with video; clean bar below in Portrait/Square/Compact/Empty
    var canFloat = kind === 'wide' && wc !== 'w-s' && !vid.hidden;
    wrap.classList.toggle('float-ctrl', canFloat);
    $('annotLbl').textContent = (wc === 'w-s' || isPortraitMode) ? 'Annotate' : 'Annotate & save';

    stg.style.aspectRatio = sh.w + ' / ' + sh.h;
    // controls card: under the video for landscape and square, its own narrow column for portrait
    var cc = $('ctlCol'), main = Q('.studio-main')[0];
    if (kind === 'tall' && wc !== 'w-s') { if (cc.parentNode !== box || cc.nextElementSibling !== $('wsResizer')) box.insertBefore(cc, $('wsResizer')); }
    else if (wc !== 'w-s') { if (cc.parentNode !== main) main.appendChild(cc); }
    else if (cc.parentNode !== $('cSide')) $('cSide').insertBefore(cc, $('comsec'));
    var tr = Q('.tcrow')[0]; if (tr.parentNode !== cc) cc.insertBefore(tr, cc.firstChild);
    // timecode + info live in the top bar
    var hb = Q('.topbar .hright')[0], mw = Q('.topbar .menuwrap')[0]; if (tr.parentNode !== hb) hb.insertBefore(tr, hb.firstChild);
    var bar = $('ctrlBar'), scr = $('scrub'), below = kind !== 'tall' && wc !== 'w-s', side = kind === 'tall' && wc !== 'w-s';
    if (side && bar.parentNode !== cc) cc.insertBefore(bar, cc.firstChild);
    if (below && bar.parentNode !== cc) { cc.insertBefore(bar, cc.firstChild); cc.insertBefore(scr, cc.firstChild); }
    if (!below && !side && bar.parentNode === cc) { wrap.appendChild(bar); $('vidCol').appendChild(scr); }
    if (side && scr.parentNode !== $('vidCol')) $('vidCol').appendChild(scr);
    var fsOn = !!document.fullscreenElement; cc.classList.toggle('fs-ctl', fsOn);
    if (fsOn) { if (bar.parentNode !== cc) cc.insertBefore(bar, cc.firstChild); if (scr.parentNode !== cc) cc.insertBefore(scr, cc.firstChild); if (cc.parentNode !== $('playCard')) $('playCard').appendChild(cc); below = true; }
    // the left side is only the player: video as big as fits above the play bar and scrubber
    var vc = $('vidCol'); wrap.classList.remove('float-ctrl');
    var under = below ? 0 : side ? 26 : ($('ctrlBar').offsetHeight || 46) + 8 + 30; // play bar, gap, scrubber
    var availH = Math.max(140, vc.clientHeight - under), availW = Math.max(160, vc.clientWidth);
    if (wc === 'w-s') availH = Math.max(240, (portMaxH || H * 0.62));
    var wdt = Math.floor(Math.min(availW, availH * sh.r));
    stg.style.width = wdt + 'px';
    if (!again) return layout(true);
    if (cv && !cv.hidden) fitCanvas();
  }
  window.addEventListener('resize', function () { layout(); });
  if (window.ResizeObserver) { var roSize = ''; new ResizeObserver(function () { var v = $('vidCol'), k = v.clientWidth + 'x' + v.clientHeight; if (k !== roSize && v.clientWidth) { roSize = k; requestAnimationFrame(function () { layout(); }); } }).observe($('vidCol')); }

  // ---------- Draggable Splitters (Left/Right & Portrait Up/Down) ----------
  function applySplits() {
    var sx = parseFloat(localStorage.studio_split_x), ix = parseFloat(localStorage.studio_inner_x);
    if (sx >= 35 && sx <= 85) document.documentElement.style.setProperty('--split-x', sx + '%');
    if (ix >= 28 && ix <= 65) document.documentElement.style.setProperty('--inner-x', ix + '%');
    $('wsResizer').setAttribute('aria-valuenow', Math.round(sx || 64));
  }
  function resetSplitLayout() {
    localStorage.removeItem('studio_split_x'); localStorage.removeItem('studio_inner_x'); localStorage.removeItem('studio_port_h');
    portMaxH = 0;
    document.documentElement.style.setProperty('--split-x', '64%');
    document.documentElement.style.setProperty('--inner-x', '42%');
    $('wsResizer').setAttribute('aria-valuenow', '64');
    layout(); say('Split layout reset.', true);
  }
  function makeVResizer(handle, container, prop, minP, maxP, key) {
    var drag = false;
    function setP(p) {
      p = Math.max(minP, Math.min(maxP, p));
      document.documentElement.style.setProperty(prop, p.toFixed(2) + '%');
      localStorage[key] = p.toFixed(2);
      handle.setAttribute('aria-valuenow', Math.round(p));
      layout();
    }
    handle.addEventListener('pointerdown', function (e) {
      drag = true; handle.classList.add('dragging'); document.body.classList.add('resizing-col');
      try { handle.setPointerCapture(e.pointerId); } catch (x) {}
    });
    handle.addEventListener('pointermove', function (e) {
      if (!drag) return;
      var r = container.getBoundingClientRect(); if (r.width <= 0) return;
      setP(((e.clientX - r.left) / r.width) * 100);
    });
    function stop(e) {
      if (!drag) return; drag = false; handle.classList.remove('dragging'); document.body.classList.remove('resizing-col');
      try { handle.releasePointerCapture(e.pointerId); } catch (x) {}
    }
    handle.addEventListener('pointerup', stop); handle.addEventListener('pointercancel', stop);
    handle.addEventListener('keydown', function (e) {
      var cur = parseFloat(getComputedStyle(document.documentElement).getPropertyValue(prop)) || (minP + maxP) / 2;
      if (e.key === 'ArrowLeft') { e.preventDefault(); setP(cur - 2); }
      if (e.key === 'ArrowRight') { e.preventDefault(); setP(cur + 2); }
    });
    handle.addEventListener('dblclick', resetSplitLayout);
  }
  makeVResizer($('wsResizer'), $('studio'), '--split-x', 35, 85, 'studio_split_x');

  (function () {
    var h = $('portResizer'), drag = false, startY = 0, startH = 0;
    h.addEventListener('pointerdown', function (e) {
      drag = true; startY = e.clientY; startH = $('stage').getBoundingClientRect().height;
      h.classList.add('dragging'); document.body.classList.add('resizing-row');
      try { h.setPointerCapture(e.pointerId); } catch (x) {}
    });
    h.addEventListener('pointermove', function (e) {
      if (!drag) return;
      var z = parseFloat(document.body.style.zoom) || 1;
      portMaxH = Math.max(180, Math.min(640, Math.round(startH + (e.clientY - startY) / z)));
      localStorage.studio_port_h = portMaxH; layout();
    });
    function stop(e) {
      if (!drag) return; drag = false; h.classList.remove('dragging'); document.body.classList.remove('resizing-row');
      try { h.releasePointerCapture(e.pointerId); } catch (x) {}
    }
    h.addEventListener('pointerup', stop); h.addEventListener('pointercancel', stop);
  })();
  applySplits();

  // ---------- Fullscreen Player & Fullscreen Comments ----------
  $('fsExit').onclick = function () { if (document.fullscreenElement) document.exitFullscreen().catch(function () {}); };
  $('fullBtn').onclick = function () {
    var el = $('playCard');
    if (document.fullscreenElement) { document.exitFullscreen().catch(function () {}); }
    else if (el.requestFullscreen) { el.requestFullscreen().catch(function () {}); }
  };
  document.addEventListener('fullscreenchange', function () {
    var fsOn = !!document.fullscreenElement;
    $('fullIco').setAttribute('href', fsOn ? '#i-unfull' : '#i-full'); $('fsExit').hidden = !fsOn;
    layout();
  });
  function setCommentsFs(on) {
    $('comsec').classList.toggle('is-fullscreen', on);
    $('commentsBackdrop').hidden = !on;
    $('expandComments').setAttribute('aria-pressed', on);
    $('expComIco').setAttribute('href', on ? '#i-unfull' : '#i-full');
    $('expComLbl').textContent = on ? 'Exit full' : 'Full screen';
  }
  $('expandComments').onclick = function () { setCommentsFs(!$('comsec').classList.contains('is-fullscreen')); };
  $('commentsBackdrop').onclick = function () { setCommentsFs(false); };
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && $('comsec').classList.contains('is-fullscreen')) setCommentsFs(false); });

  // ---------- Scrubber & In/Out ----------
  function seek(t, alsoPremiere) { if (live()) { st.t = Math.max(0, t); alsoPremiere = true; } t = RN.snap(t, st.fps); if (!live() && vid.src) { vid.currentTime = Math.max(0, Math.min(dur(), t + 0.001)); } tick(); var at = toTimeline(t); if (alsoPremiere && st.seqId && st.onPr && at != null) host('lv_call', 'go', { at: at, __seq: st.seqId }).catch(function () {}); }
  (function () { var sc = $('scrub'), drag = false, at = function (e) { var r = sc.getBoundingClientRect(); return Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * dur(); };
    sc.addEventListener('pointerdown', function (e) { if (e.target.classList.contains('mk')) return; drag = true; try { sc.setPointerCapture(e.pointerId); } catch (x) {} seek(at(e)); });
    sc.addEventListener('pointermove', function (e) { if (drag) seek(at(e)); }); sc.addEventListener('pointerup', function (e) { if (drag) { drag = false; seek(at(e), true); } });
    sc.addEventListener('keydown', function (e) { var f = 1 / (st.fps || 25); if (e.key === 'ArrowRight') seek(now() + (e.shiftKey ? 1 : f)); if (e.key === 'ArrowLeft') seek(now() - (e.shiftKey ? 1 : f)); });
  })();
  function drawMarks() {
    var box = $('marks'), d = dur(); box.textContent = ''; var vc = data.comments.filter(function (c) { return c.status !== 'done'; });
    vc.forEach(function (c) { var p = onScreen(c); if (!p || p.s > d) return; var hex = MK_COLORS[c.color != null ? c.color : APP.def]; if (p.e > p.s) { var rb = el('span', 'mkr'); rb.style.left = (100 * p.s / d) + '%'; rb.style.width = (100 * (Math.min(d, p.e) - p.s) / d) + '%'; rb.style.background = hex; box.appendChild(rb); }
      var m = el('button', 'mk' + (c.source !== 'you' ? ' f' : '') + (c.type === 'Chapter' ? ' ch' : '')); m.style.background = hex; m.style.left = (100 * p.s / d) + '%'; m.title = tc(c.start) + ' ' + (c.title || c.text); m.setAttribute('aria-label', 'Marker at ' + tc(c.start)); m.onclick = function () { goTo(c); }; box.appendChild(m); });
    data.bookmarks.forEach(function (b) { var m = el('button', 'mk b'); m.style.left = (100 * b.at / d) + '%'; m.title = tc(b.at) + ' ' + b.label; m.setAttribute('aria-label', 'Bookmark ' + b.label); m.onclick = function () { seek(b.at, true); }; box.appendChild(m); });
    var nat = shapeOf().nat; $('mkInfo').innerHTML = '<b>' + vc.length + ' marker' + (vc.length === 1 ? '' : 's') + '</b><i> · </i><b>' + (st.fps || 25) + ' fps</b>' + (nat && nat.w > 16 ? '<i> · </i><b>' + nat.w + '×' + nat.h + '</b>' : '');
    var r = $('rng'); r.hidden = inT == null && outT == null; if (!r.hidden) { var a0 = inT != null ? inT : 0, b0 = outT != null ? outT : a0; r.style.left = (100 * a0 / d) + '%'; r.style.width = Math.max(0, 100 * (b0 - a0) / d) + '%'; r.classList.toggle('has-in', inT != null); r.classList.toggle('has-out', outT != null); }
  }
  function rangeLbl() { $('setIn').classList.toggle('on', inT != null); $('setOut').classList.toggle('on', outT != null); $('setIn').title = inT == null ? 'Set In' : 'In ' + tc(inT) + ' (click again to clear)'; $('setOut').title = outT == null ? 'Set Out' : 'Out ' + tc(outT) + ' (click again to clear)'; $('inT').textContent = inT == null ? '--' : short(inT); $('outT').textContent = outT == null ? '--' : short(outT); $('link').setAttribute('aria-pressed', linked);
    $('link').className = 'pill ' + (linked ? 'p' : 'g');
    $('linkLbl').textContent = linked && inT != null && outT != null ? 'Linked: ' + short(inT) + ' → ' + short(outT) : 'Comment on one frame';
    $('cRange').textContent = linked && inT != null && outT != null ? tc(inT) + ' → ' + tc(outT) : 'at ' + tc(inT != null ? inT : now()); drawMarks(); }
  $('setIn').onclick = function () { if (inT != null && Math.abs(inT - now()) < 0.01) { inT = null; linked = false; return rangeLbl(); } inT = now(); if (outT != null && outT < inT) outT = null; linked = outT != null; rangeLbl(); };
  $('setOut').onclick = function () { if (outT != null && Math.abs(outT - now()) < 0.01) { outT = null; linked = false; return rangeLbl(); } outT = now(); if (inT == null || inT > outT) inT = 0; linked = true; rangeLbl(); };
  $('link').onclick = function () { if (inT == null || outT == null) { linked = false; say('Set In and Out first to comment on a range.', true); } else linked = !linked; rangeLbl(); };

  // ---------- annotate a frame ----------
  var cv = $('draw'), cx = cv.getContext('2d'), strokes = [], pen = '#E87A90', drawing = false;
  function fitCanvas() {
    cv.style.left = cv.style.top = '0'; cv.style.width = cv.style.height = '100%'; cv.width = vid.videoWidth || 16; cv.height = vid.videoHeight || 9; redraw();
  }
  function redraw() { cx.clearRect(0, 0, cv.width, cv.height); cx.lineCap = cx.lineJoin = 'round'; cx.lineWidth = Math.max(4, cv.width / 220);
    strokes.forEach(function (s) { cx.strokeStyle = s.c; cx.beginPath(); s.p.forEach(function (p, i) { if (i) cx.lineTo(p[0], p[1]); else cx.moveTo(p[0], p[1]); }); cx.stroke(); }); }
  function pt(e) { var r = cv.getBoundingClientRect(); return [(e.clientX - r.left) / r.width * cv.width, (e.clientY - r.top) / r.height * cv.height]; }
  cv.addEventListener('pointerdown', function (e) { drawing = true; try { cv.setPointerCapture(e.pointerId); } catch (x) {} strokes.push({ c: pen, p: [pt(e)] }); redraw(); });
  cv.addEventListener('pointermove', function (e) { if (drawing) { strokes[strokes.length - 1].p.push(pt(e)); redraw(); } });
  cv.addEventListener('pointerup', function () { drawing = false; });
  function annotating(on) { $('annot').setAttribute('aria-pressed', on); $('annot').classList.toggle('on', on); cv.hidden = !on; $('drawbar').hidden = !on; if (on) { vid.pause(); strokes = []; fitCanvas(); } }
  $('annot').onclick = function () { if (!vid.src || vid.hidden) return say('Annotating works on a rendered version.'); annotating(cv.hidden); };
  Q('.sw').forEach(function (b) { b.onclick = function () { pen = b.dataset.c; Q('.sw').forEach(function (x) { x.classList.toggle('on', x === b); }); }; });
  $('drUndo').onclick = function () { strokes.pop(); redraw(); };
  $('drCancel').onclick = function () { annotating(false); };
  $('drSave').onclick = guard(function () {
    var t = vid.currentTime, v = data.versions.filter(function (x) { return x.n === ver; })[0], png = L.tmp('drawing-' + Date.now() + '.png');
    var Buf = typeof Buffer !== 'undefined' ? Buffer : node('buffer').Buffer; fs.writeFileSync(png, Buf.from(cv.toDataURL('image/png').split(',')[1], 'base64'));
    return L.annotate(v.video, t, png).then(function (f) {
      frameShot = f; inT = t; if (!linked) outT = null; $('cFrame').src = fileUrl(f) + '?' + Date.now(); $('cFrame').hidden = false; annotating(false); rangeLbl();
      var b = $('banner'); b.textContent = 'Annotation saved at ' + tc(t); b.hidden = false; setTimeout(function () { b.hidden = true; }, 2500); $('cText').focus();
    });
  });

  // ---------- comments ----------
  $('cSave').onclick = guard(function () {
    var a = linked && inT != null && outT != null, t = a ? inT : inT != null ? inT : now();
    L.comment(madeAt({ start: t, end: a ? outT : t, text: $('cText').value, why: $('cWhy').value, frame: frameShot }), st.seqId);
    $('cText').value = ''; $('cWhy').value = ''; frameShot = null; $('cFrame').hidden = true; inT = outT = null; linked = false; rangeLbl();
  });
  var MK_COLORS = APP.hex; // the app's own marker colors, by index
  function editable(tag, cls, val, ph, save) { // edits in place; saved on leaving the field or pressing Enter
    var e = el(tag, cls, val || ''); e.contentEditable = 'true'; e.spellcheck = false; e.dataset.ph = ph;
    e.onkeydown = function (k) { if (k.key === 'Enter' && !k.shiftKey) { k.preventDefault(); e.blur(); } if (k.key === 'Escape') { e.textContent = val || ''; e.blur(); } };
    e.onblur = function () { var v = e.textContent.trim(); if (v !== (val || '').trim()) guard(function () { save(v); })(); if (drawComments.pending) { drawComments.pending = false; setTimeout(drawComments, 0); } };
    return e; }
  function drawComments() {
    var box = $('comments'), ae = document.activeElement; if (ae && box.contains(ae) && ae.isContentEditable) { drawComments.pending = true; return; } box.textContent = '';
    var list = data.comments.filter(function (c) { return c.status !== 'done'; }).sort(function (a, b) { return a.start - b.start; });
    $('cCount').textContent = list.length;
    list.forEach(function (c) {
      var col = c.color != null ? c.color : APP.def, a = el('article', 'cm ' + c.status); a.style.setProperty('--mc', MK_COLORS[col]);
      var top = el('div', 'top'), dot = el('button', 'mdot'); dot.title = 'Color'; dot.onclick = function (e) { e.stopPropagation(); a.classList.toggle('pick'); };
      top.appendChild(dot);
      top.appendChild(editable('span', 'cm-title', c.title, 'Name', function (v) { L.update(c.id, { title: v }, st.seqId); }));
      if (c.lost) { var lt = el('span', 'tag lost', 'Shot removed'); lt.title = 'This shot is not in the current cut, so there is no marker in ' + APP.name; top.appendChild(lt); }
      var t = el('button', 'tag tc', short(c.start) + (c.end > c.start ? '–' + short(c.end) : '')); t.title = 'Go there';
      t.onclick = function () { goTo(c); };
      top.appendChild(t);
      top.appendChild(btn('iconbtn del', 'x', 'Delete', guard(function () { L.uncomment(c.id, st.seqId); })));
      a.appendChild(top);
      var sw = el('div', 'swatches'); MK_COLORS.forEach(function (hex, i) { var d = el('button', 'sw' + (i === col ? ' on' : '')); d.style.background = hex; d.title = APP.colors[i]; d.onclick = guard(function () { L.update(c.id, { color: i }, st.seqId); }); sw.appendChild(d); });
      var ch = el('button', 'chap' + (c.type === 'Chapter' ? ' on' : ''), 'Chapter'); ch.title = 'Chapter marker'; ch.setAttribute('aria-pressed', c.type === 'Chapter'); ch.onclick = guard(function () { L.update(c.id, { type: c.type === 'Chapter' ? 'Comment' : 'Chapter' }, st.seqId); }); sw.appendChild(ch); a.appendChild(sw);
      a.appendChild(editable('div', 'cm-text', c.text, 'Description', function (v) { L.update(c.id, { text: v }, st.seqId); }));
      a.appendChild(editable('div', 'why', c.why, 'Decision for Claude', function (v) { L.update(c.id, { why: v }, st.seqId); }));
      if (c.frame) { var im = el('img', 'thumb'); im.src = fileUrl(c.frame); im.alt = 'Marked-up frame'; a.appendChild(im); }
      c.replies.forEach(function (r) { var x = el('div', 'rep'); x.appendChild(el('b', '', r.by + ': ')); x.appendChild(document.createTextNode(r.text)); a.appendChild(x); });
      box.appendChild(a);
    });
  }
  // ---------- bookmarks ----------
  var bmAt = null;
  function drawBookmarks() {
    var box = $('bms'); box.textContent = ''; $('bmCount').textContent = data.bookmarks.length + ' saved';
    data.bookmarks.slice().sort(function (a, b) { return a.at - b.at; }).forEach(function (b) {
      var x = el('button', 'bm'); x.appendChild(el('span', '', b.label)); var r = el('span'); r.style.cssText = 'display:flex;gap:4px;align-items:center'; r.appendChild(el('span', 'tag', short(b.at)));
      var d = el('span', 'x'); d.appendChild(ico('x')); d.title = 'Remove'; d.onclick = guard(function (e) { e.stopPropagation(); L.unbookmark(b.id, st.seqId); }); r.appendChild(d); x.appendChild(r);
      x.onclick = function () { seek(b.at, true); }; box.appendChild(x);
    });
    if (!data.bookmarks.length) box.appendChild(el('div', 'muted', 'Bookmark what must stay, or what should come in.'));
  }
  $('qbm').onclick = guard(function () { // a marker right here (or over In-Out), named in its card
    var a = linked && inT != null && outT != null, s = a ? inT : inT != null ? inT : now(), x = L.comment(madeAt({ start: s, end: a ? outT : s, title: 'Marker', text: '' }), st.seqId);
    inT = outT = null; linked = false; rangeLbl(); data = L.tl(st.seqId); drawComments();
    setTimeout(function () { var n = Q('#comments .cm')[data.comments.filter(function (c) { return c.status !== 'done'; }).sort(function (p, q) { return p.start - q.start; }).findIndex(function (c) { return c.id === x.id; })]; if (n) { n.scrollIntoView({ block: 'nearest' }); var ti = n.querySelector('.cm-title'); ti.focus(); document.getSelection().selectAllChildren(ti); } }, 30);
  });
  $('bmSave').onclick = guard(function () { L.bookmark({ at: bmAt == null ? now() : bmAt, label: $('bmLabel').value }, st.seqId); $('bmLabel').value = ''; $('bmAdd').hidden = true; bmAt = null; });
  $('bmLabel').onkeydown = function (e) { if (e.key === 'Enter') $('bmSave').click(); if (e.key === 'Escape') $('bmAdd').hidden = true; };

  var mics = []; L.mics().then(function (m) { mics = m; if (!m.length) { $('cMic').disabled = true; } });
  function voice(button, label, into, after) { var on = false, home = null; button.onclick = function () {
    button.disabled = true; if (!on) home = draftOf;
    if (!on) return L.listen(localStorage.wl_dev && mics.indexOf(localStorage.wl_dev) >= 0 ? localStorage.wl_dev : mics[0]).then(function () { on = true; button.classList.add('on'); if (label) label.textContent = 'Listening... tap to finish'; button.style.background = 'var(--pc)'; }).catch(function (e) { say(e.message); }).then(function () { button.disabled = false; });
    on = false; if (label) label.textContent = 'Writing it down...'; button.style.background = '';
    L.heard($('lang').value).then(function (t) { if (!t) return say('I did not catch any words. Try again.'); if (home && home !== draftOf) { var d = drafts[home] = drafts[home] || {}; d.text = ((d.text || '') + ' ' + t).trim(); return say('Kept with the timeline you said it on.', true); } into.value = (into.value + ' ' + t).trim(); if (after) after(); }).catch(function (e) { say(e.message); }).then(function () { button.disabled = false; button.classList.remove('on'); if (label) label.textContent = 'Voice input'; });
  }; }
  voice($('cMic'), $('cMicLbl'), $('cText'));

  // ---------- session log ----------
  function addLog(r) { var b = $('log'), d = el('div', 'lg'); d.appendChild(el('span', 'mono', r.time.slice(11, 19))); d.appendChild(el('span', 'k', r.kind)); var t = el('span', ''); t.appendChild(document.createTextNode(r.text)); if (r.where) { t.appendChild(el('span', 'w', ' · ' + r.where)); } d.appendChild(t); b.appendChild(d); while (b.children.length > 300) b.removeChild(b.firstChild); b.scrollTop = 1e9; }
  function drawLog() { $('log').textContent = ''; try { L.logs(150).forEach(addLog); $('logWhere').textContent = 'Saved in ' + path.join(L.dir(), 'logs'); } catch (e) {} }

  // ---------- Frame.io ----------
  function openFio() { var s = L.settings().frameio || {}; $('fioAcc').value = s.account || ''; $('fioFold').value = s.folder || ''; $('fioTok').value = ''; $('fioTok').placeholder = L.frameio.hasToken() ? 'Token saved. Paste a new one to replace it.' : 'Paste your Frame.io token'; $('fioDlg').hidden = false; $('fioAcc').focus(); }
  $('fioCancel').onclick = function () { $('fioDlg').hidden = true; };
  $('fioOk').onclick = guard(function () { if ($('fioTok').value.trim()) L.frameio.setToken($('fioTok').value); L.set({ frameio: { account: $('fioAcc').value.trim(), folder: $('fioFold').value.trim() } }); $('fioTok').value = ''; $('fioDlg').hidden = true; say('Frame.io settings saved.', true); });
  $('fioBtn').onclick = guard(function () {
    if (!L.frameio.ready()) return openFio(); var b = $('fioBtn'); b.disabled = true;
    var todo = data.versions.filter(function (v) { return v.status === 'ready' && !v.frameio; });
    return todo.reduce(function (p, v) { return p.then(function () { return L.frameio.upload(st.seqId, v.n); }); }, Promise.resolve())
      .then(function () { return L.frameio.pull(st.seqId); }).then(function (n) { say((todo.length ? todo.length + ' version(s) uploaded. ' : '') + n + ' new Frame.io comment(s). ', true); })
      .catch(function (e) { say(e.message); }).then(function () { b.disabled = false; });
  });

  // ---------- size: panel zoom (buttons, menu, Ctrl+scroll, Ctrl+/-) ----------
  var STEPS = [0.5, 0.6, 0.67, 0.75, 0.8, 0.85, 0.9, 1, 1.1, 1.25], zoom = parseFloat(localStorage.studio_zoom) || 0.85;
  function setZoom(z) {
    zoom = Math.max(STEPS[0], Math.min(STEPS[STEPS.length - 1], z)); localStorage.studio_zoom = zoom; document.body.style.zoom = zoom;
    var pct = Math.round(zoom * 100) + '%'; $('zLbl').textContent = pct; $('zBtn').textContent = pct; layout();
    if (!cv.hidden) fitCanvas(); drawMarks();
  }
  function step(d) { if (!d) return setZoom(0.85); var i = STEPS.indexOf(zoom); if (i < 0) i = STEPS.reduce(function (b, x, k) { return Math.abs(x - zoom) < Math.abs(STEPS[b] - zoom) ? k : b; }, 0); setZoom(STEPS[Math.max(0, Math.min(STEPS.length - 1, i + d))]); }
  Q('.scale button, .zoom-pill button').forEach(function (b) { b.onclick = function (e) { e.stopPropagation(); step(+b.dataset.z); }; });
  $('menu').addEventListener('click', function (e) { if (e.target.closest('.scale, .menu-models')) e.stopPropagation(); });
  document.addEventListener('keydown', function (e) { if (!e.ctrlKey) return; if (e.key === '-' || e.key === '_') { e.preventDefault(); step(-1); } if (e.key === '=' || e.key === '+') { e.preventDefault(); step(1); } if (e.key === '0') { e.preventDefault(); step(0); } });
  document.addEventListener('wheel', function (e) { if (e.ctrlKey || e.target.closest('.zoom-pill')) { e.preventDefault(); step(e.deltaY > 0 ? -1 : 1); } }, { passive: false });
  setZoom(zoom);

  // ---------- go ----------
  poll(); setInterval(poll, 700);
  L.open().catch(function (e) { say(e.message); });
  window.addEventListener('beforeunload', function () { L.close(); });
  host('rn_state').then(function (s) { absorb(s); lastSeq = st.seqId; if (st.seqId) loadTl(); try { drawLog(); } catch (e) {} show(st.seqId ? 'studio' : 'bank'); }).catch(function () { show('bank'); });
  window.STUDIO = { L: L, show: show, data: function () { return data; } };

  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') $('logsec').classList.remove('pop'); });
  $('logsec').addEventListener('click', function (e) { if (this.classList.contains('pop') && e.target.closest('[data-toggle="logsec"]')) { e.stopPropagation(); this.classList.remove('pop'); this.classList.add('collapsed'); } }, true);
  // icon-only buttons: put the drawn glyph (not its box) at the button's exact center
  function centerIcons(pass) {
    Q('button').forEach(function (b) {
      var s = b.querySelector('svg.i'); if (!s || !b.offsetParent) return;
      if (!(getComputedStyle(b).fontSize === '0px' || !b.textContent.trim())) { s.style.transform = ''; return; }
      var u = s.querySelector('use'), bb; try { bb = u.getBBox(); } catch (e) { return; } if (!bb || !bb.width) return;
      var r = b.getBoundingClientRect(), sr = s.getBoundingClientRect(), k = sr.width / 24 * (24 / (parseFloat(getComputedStyle(s).width) || 24));
      var gx = sr.left + (bb.x + bb.width / 2) * k, gy = sr.top + (bb.y + bb.height / 2) * k;
      var m = /translate\(([-\d.]+)px,\s*([-\d.]+)px\)/.exec(s.style.transform || '') || [0, 0, 0];
      var zz = (parseFloat(document.body.style.zoom) || 1), nx = +m[1] + (r.left + r.width / 2 - gx) / zz, ny = +m[2] + (r.top + r.height / 2 - gy) / zz;
      s.style.transform = 'translate(' + nx.toFixed(2) + 'px,' + ny.toFixed(2) + 'px)';
    });
    if (!pass) requestAnimationFrame(function () { centerIcons(1); });
  }
  setTimeout(centerIcons, 300); window.addEventListener('resize', function () { setTimeout(centerIcons, 50); });
  new MutationObserver(function () { clearTimeout(centerIcons.t); centerIcons.t = setTimeout(centerIcons, 80); }).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['href', 'hidden', 'class'] });
})();
