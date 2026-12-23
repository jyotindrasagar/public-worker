// Review Notes: data rules, shared by the panel and the tests. No Premiere calls here.
(function (root) {
  var TYPES = [
    ['wrong', 'Wrong clip', 1], ['timing', 'Cut timing', 3], ['framing', 'Framing / zoom', 2], ['music', 'Music / sound', 4],
    ['text', 'Text', 6], ['effect', 'Effect / transition', 7], ['colour', 'Colour', 5], ['like', 'Keep: I like this', 0], ['other', 'Other', 5]];
  function empty(project) { return { schema: 1, project: project, versions: [], notes: [] }; }
  function id(list, p) { var n = 0; list.forEach(function (x) { n = Math.max(n, parseInt(x.id.slice(p.length), 10) || 0); }); return p + (n + 1); }
  // One timeline, edited in place. A version is a numbered restore point of that same timeline.
  function current(db, seqId) { var v = db.versions.filter(function (x) { return x.seqId === seqId; }); return v.length ? v[v.length - 1].n + 1 : 1; }
  function saveVersion(db, seqId, name, why, backup, now) {
    var v = { id: id(db.versions, 'v'), n: current(db, seqId), seqId: seqId, name: name, why: (why || '').trim(), backup: backup, created: now }; db.versions.push(v); return v;
  }
  function add(db, n, now) {
    if (!n.text || !n.text.trim()) throw new Error('Write what should change');
    var a = n.start, b = n.end == null ? n.start : n.end; if (b < a) { var t = a; a = b; b = t; }
    var x = { id: id(db.notes, 'n'), version: current(db, n.seqId), seqId: n.seqId, seq: n.seq, start: a, end: b, type: n.type, priority: n.priority || 'normal',
      text: n.text.trim(), clips: n.clips || [], status: 'open', created: now, updated: now, marker: n.marker || null, replies: [] };
    db.notes.push(x); return x;
  }
  function get(db, i) { var x = db.notes.filter(function (n) { return n.id === i; })[0]; if (!x) throw new Error('Note not found'); return x; }
  function status(db, i, s, now) { var x = get(db, i); x.status = s; x.updated = now; return x; }
  function reply(db, i, by, text, now) { var x = get(db, i); if (text.trim()) { x.replies.push({ by: by, text: text.trim(), at: now }); x.updated = now; } return x; }
  function tc(s, fps) {
    var r = Math.round(fps) || 25, f = Math.round(s * (fps || 25)), p = function (n) { return (n < 10 ? '0' : '') + n; };
    return p(Math.floor(f / r / 3600)) + ':' + p(Math.floor(f / r / 60) % 60) + ':' + p(Math.floor(f / r) % 60) + ':' + p(f % r);
  }
  // ---- render time <-> timeline time. A render keeps the cut it was made from: [clip id, name, start, end, source in, speed] per picture clip ----
  function snap(t, fps) { fps = fps || 25; return Math.round(t * fps) / fps; }
  function sameCut(a, b) { if (!a || !b || a.length !== b.length) return false; var k = function (c) { return c[0] + '|' + c[2].toFixed(2) + '|' + c[3].toFixed(2) + '|' + c[4].toFixed(2); }, m = {}; a.forEach(function (c) { m[k(c)] = 1; }); return b.every(function (c) { return m[k(c)]; }); }
  function mapTime(from, to, t, fps) { // where the shot seen at t in one cut sits in the other; null when it is gone
    var e = 0.5 / (fps || 25), byId = {}, byName = {}, here = [], total = 0, i, x;
    to.forEach(function (c) { byId[c[0]] = c; (byName[c[1]] = byName[c[1]] || []).push(c); });
    from.forEach(function (c, n) { total = Math.max(total, c[3]); if (t >= c[2] - e && t < c[3] - e) here.push({ c: c, n: n, len: c[3] - c[2] }); }); // n: lower tracks come first
    here.sort(function (a, b) { return a.len - b.len; }); // the shortest layer is the shot itself, not something lying over many shots
    function find(c) {
      var src = c[4] + (t - c[2]) * (c[5] || 1), at = function (d) { return d[2] + (src - d[4]) / (d[5] || 1); }, inside = function (d) { var y = at(d); return y >= d[2] - e && y < d[3] - e; }, d = byId[c[0]];
      if (d) return inside(d) ? at(d) : Math.max(d[2], Math.min(d[3] - 2 * e, at(d))); // trimmed off: the nearest frame of the same shot
      d = (byName[c[1]] || []).filter(inside).sort(function (p, q) { return Math.abs(at(p) - t) - Math.abs(at(q) - t); })[0]; return d ? at(d) : null;
    }
    for (i = 0; i < here.length; i++) { // if the shot is gone, only a picture that lay under it may stand in, never an overlay or a background for the whole edit
      if (i && (here[i].n > here[0].n || (here[i].len > 5 * here[0].len && here[i].len > total / 2))) continue;
      x = find(here[i].c); if (x != null) return snap(Math.max(0, x), fps);
    }
    return null;
  }
  function mapRange(from, to, a, b, fps) {
    var f = 1 / (fps || 25), s = mapTime(from, to, a, fps), n; if (!(b > a + f / 2)) return s == null ? null : { start: s, end: s };
    n = mapTime(from, to, b - f, fps); if (n != null) n += f;
    if (s == null && n == null) return null; if (s == null) s = Math.max(0, n - (b - a)); if (n == null || n <= s) n = s + (b - a);
    return { start: snap(s, fps), end: snap(n, fps) };
  }
  var api = { snap: snap, sameCut: sameCut, mapTime: mapTime, mapRange: mapRange, TYPES: TYPES, empty: empty, current: current, saveVersion: saveVersion, add: add, get: get, status: status, reply: reply, tc: tc };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.RN = api;
})(this);
