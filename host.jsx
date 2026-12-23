// Review Notes: the Premiere side. ES3 only. Every function returns a JSON string.
var RN_T = 254016000000;
function rn_s(v) { // minimal JSON encoder (ExtendScript has no JSON object)
    var i, o, k;
    if (v === null || v === undefined) return 'null';
    if (typeof v === 'number') return isFinite(v) ? String(v) : 'null';
    if (typeof v === 'boolean') return v ? 'true' : 'false';
    if (v instanceof Array) { o = []; for (i = 0; i < v.length; i++) o.push(rn_s(v[i])); return '[' + o.join(',') + ']'; }
    if (typeof v === 'object') { o = []; for (k in v) if (v.hasOwnProperty(k)) o.push(rn_s(String(k)) + ':' + rn_s(v[k])); return '{' + o.join(',') + '}'; }
    var s = String(v), r = '"', c, h;
    for (i = 0; i < s.length; i++) {
        c = s.charCodeAt(i);
        if (c === 34 || c === 92) r += '\\' + s.charAt(i);
        else if (c < 32 || c > 126) { h = c.toString(16); while (h.length < 4) h = '0' + h; r += '\\u' + h; }
        else r += s.charAt(i);
    }
    return r + '"';
}
function rn_try(f) { try { return rn_s(f()); } catch (e) { return rn_s({ error: String(e) }); } }
var RN_ON = null; // the pinned timeline while another one is open: only markers and reading are allowed there
function rn_seq() { var s = RN_ON || (app.project && app.project.activeSequence); if (!s) throw 'Open a timeline first'; return s; }
function rn_state() {
    return rn_try(function () {
        if (!app.project || !app.project.path) return { error: 'Open and save a project first' };
        var p = app.project, s = p.activeSequence, r = { project: p.name, path: p.path, seqs: [] }, i;
        for (i = 0; i < p.sequences.numSequences; i++) r.seqs.push({ id: p.sequences[i].sequenceID, name: p.sequences[i].name });
        if (s) {
            r.seq = s.name; r.seqId = s.sequenceID; r.fps = RN_T / Number(s.timebase);
            r.t = s.getPlayerPosition().seconds;
            r.tin = Number(s.getInPoint()); r.tout = Number(s.getOutPoint()); r.end = Number(s.end) / RN_T;
            try { r.w = Number(s.frameSizeHorizontal); r.h = Number(s.frameSizeVertical); } catch (e) {}
        }
        return r;
    });
}
function rn_go(id, sec) {
    return rn_try(function () {
        var s = rn_seq(), i;
        if (s.sequenceID !== id) {
            for (i = 0; i < app.project.sequences.numSequences; i++)
                if (app.project.sequences[i].sequenceID === id) { app.project.openSequence(id); break; }
            s = rn_seq(); if (s.sequenceID !== id) throw 'That timeline is no longer in the project';
        }
        s.setPlayerPosition(String(Math.round(sec * RN_T))); return { ok: true };
    });
}
function rn_mark(a, b, name, text, color) {
    return rn_try(function () {
        var m = rn_seq().markers.createMarker(a); m.name = name; m.comments = text;
        if (b > a) m.end = b;
        try { m.setColorByIndex(color); } catch (e) {}
        return { guid: m.guid };
    });
}
function rn_unmark(id, guid) {
    return rn_try(function () {
        var i, s, m;
        for (i = 0; i < app.project.sequences.numSequences; i++) {
            s = app.project.sequences[i]; if (s.sequenceID !== id) continue;
            m = s.markers.getFirstMarker();
            while (m) { if (m.guid === guid) { s.markers.deleteMarker(m); return { ok: true }; } m = s.markers.getNextMarker(m); }
        }
        return { ok: false };
    });
}
function rn_clips(sec) { // what is under the playhead, top layer first
    return rn_try(function () {
        var s = rn_seq(), r = [], i, j, c, t;
        for (i = s.videoTracks.numTracks - 1; i >= 0 && r.length < 6; i--) {
            t = s.videoTracks[i];
            for (j = 0; j < t.clips.numItems; j++) {
                c = t.clips[j];
                if (c.start.seconds <= sec + 0.001 && c.end.seconds > sec + 0.001) { r.push({ track: 'V' + (i + 1), name: c.name, start: c.start.seconds, end: c.end.seconds }); break; }
            }
        }
        return r;
    });
}
function rn_save() { return rn_try(function () { if (!app.project.path) throw 'Save the project once first'; app.project.save(); return { path: app.project.path }; }); }

// ---- Live edit commands. They only ever change the open timeline, with clips already in the bins. ----
var LV = {};
var LV_AWAY = { markers: 1, cuts: 1, timeline: 1, bins: 1, item: 1 };
function lv_call(name, a) {
    return rn_try(function () {
        if (!LV.hasOwnProperty(name)) throw 'Unknown command ' + name; var on = app.project && app.project.activeSequence, i, q;
        if (!a || !a.__seq || (on && on.sequenceID === a.__seq)) return LV[name](a || {});
        if (!LV_AWAY[name]) throw 'The user switched to another timeline. Stop and tell them.';
        q = app.project.sequences; for (i = 0; i < q.numSequences; i++) if (q[i].sequenceID === a.__seq) RN_ON = q[i];
        if (!RN_ON) throw 'That timeline is no longer in the project';
        try { return LV[name](a); } finally { RN_ON = null; }
    });
}
function lv_time(sec) { var t = new Time(); t.ticks = String(Math.round(sec * RN_T)); return t; }
function lv_snap(s, sec) { var f = Number(s.timebase); return Math.round(sec * RN_T / f) * f / RN_T; }
function lv_each(s, f) { // f(clip, 'V'|'A', trackIndex, track); stops when f returns a value
    var k, i, j, ts, r;
    for (k = 0; k < 2; k++) { ts = k ? s.audioTracks : s.videoTracks;
        for (i = 0; i < ts.numTracks; i++) for (j = 0; j < ts[i].clips.numItems; j++) { r = f(ts[i].clips[j], k ? 'A' : 'V', i, ts[i]); if (r !== undefined) return r; } }
}
function lv_clip(id) { var r = lv_each(rn_seq(), function (c, k, i, t) { if (c.nodeId === id) return { c: c, k: k, i: i, t: t }; }); if (!r) throw 'Clip ' + id + ' is not on the open timeline. Read the timeline again.'; return r; }
function lv_comp(c, m) { for (var i = 0; i < c.components.numItems; i++) if (c.components[i].matchName === m) return c.components[i]; return null; }
function lv_motion(c) {
    var m = lv_comp(c, 'AE.ADBE Motion'); if (!m) return null; var p = m.properties;
    return { x: p[0].getValue()[0], y: p[0].getValue()[1], scale: p[1].getValue(), rotation: p[4].getValue(), animated: p[0].isTimeVarying() || p[1].isTimeVarying() };
}
function lv_setMotion(c, v) {
    var m = lv_comp(c, 'AE.ADBE Motion'); if (!m) throw 'This clip has no Motion settings'; var p = m.properties;
    if ((v.scale != null && p[1].isTimeVarying()) || (v.x != null && p[0].isTimeVarying())) throw 'This clip has animated Motion. Change it by hand so the animation is kept.';
    if (v.scale != null) p[1].setValue(v.scale, true);
    if (v.x != null || v.y != null) { var o = p[0].getValue(); p[0].setValue([v.x != null ? v.x : o[0], v.y != null ? v.y : o[1]], true); }
    if (v.rotation != null) p[4].setValue(v.rotation, true);
}
function lv_info(c, k, i, full) {
    var r = { id: c.nodeId, track: k + (i + 1), name: c.name, start: c.start.seconds, end: c.end.seconds, srcIn: c.inPoint.seconds }, n;
    try { r.speed = c.getSpeed(); } catch (e) {}
    try { if (c.disabled) r.off = true; } catch (e1) {}
    if (full) { try { r.item = c.projectItem.nodeId; r.media = c.projectItem.getMediaPath(); } catch (e2) {} if (k === 'V') { r.motion = lv_motion(c); r.fx = []; for (n = 0; n < c.components.numItems; n++) r.fx.push(c.components[n].displayName); } }
    return r;
}
function lv_items(f, b, p) { // walk the bins
    b = b || app.project.rootItem; p = p || '';
    for (var i = 0; i < b.children.numItems; i++) { var c = b.children[i], r; if (c.type === 2) r = lv_items(f, c, p + c.name + '/'); else r = f(c, p); if (r !== undefined) return r; }
}
function lv_item(id) { var r = lv_items(function (c) { if (c.nodeId === id) return c; }); if (!r) throw 'No bin item ' + id; return r; }
LV.timeline = function (a) {
    var s = rn_seq(), r = [], from = a.from || 0, to = a.to == null ? 1e9 : a.to;
    lv_each(s, function (c, k, i) { if (c.end.seconds > from + 0.001 && c.start.seconds < to - 0.001) r.push(lv_info(c, k, i, a.full)); });
    return { name: s.name, id: s.sequenceID, width: s.frameSizeHorizontal, height: s.frameSizeVertical, fps: RN_T / Number(s.timebase), end: Number(s.end) / RN_T, playhead: s.getPlayerPosition().seconds, videoTracks: s.videoTracks.numTracks, audioTracks: s.audioTracks.numTracks, clips: r };
};
LV.selection = function () { var s = rn_seq(), r = []; lv_each(s, function (c, k, i) { if (c.isSelected()) r.push(lv_info(c, k, i, false)); }); return r; };
LV.bins = function (a) {
    var q = String(a.query || '').toLowerCase().split(/\s+/), r = [], n = 0, lim = a.limit || 60;
    lv_items(function (c, p) { var m = ''; try { m = c.getMediaPath(); } catch (e) {} var h = (p + c.name + ' ' + m).toLowerCase(), i; for (i = 0; i < q.length; i++) if (h.indexOf(q[i]) < 0) return; n++; if (r.length < lim) r.push({ id: c.nodeId, bin: p, name: c.name, media: m }); });
    return { total: n, items: r };
};
function lv_ids(t) { var o = {}; for (var i = 0; i < t.clips.numItems; i++) o[t.clips[i].nodeId] = 1; return o; }
function lv_sig(s, kind, ti) { // every clip outside the target track, so a side effect cannot go unseen
    var o = []; lv_each(s, function (c, k, i) { if (k !== kind || i !== ti) o.push(c.nodeId + ':' + c.start.ticks + ':' + c.end.ticks); }); return o.join('|');
}
function lv_lane(ts, a, b) { // first unlocked track with nothing between a and b
    var i, j, c, busy; for (i = 0; i < ts.numTracks; i++) { if (ts[i].isLocked()) continue; busy = false; for (j = 0; j < ts[i].clips.numItems; j++) { c = ts[i].clips[j]; if (c.end.seconds > a + 0.001 && c.start.seconds < b - 0.001) { busy = true; break; } } if (!busy) return i; } return -1;
}
function lv_put(s, item, kind, ti, start, dur, srcIn) {
    // Premiere always brings a clip's own sound (or picture) along, and locking tracks does not stop it.
    // So that other half goes to an empty lane and is taken off again; then every other track is compared with before.
    var ts = kind === 'A' ? s.audioTracks : s.videoTracks, os = kind === 'A' ? s.videoTracks : s.audioTracks, t = ts[ti], i, j, c = null, err = null, lane, had, p = '', still;
    if (!t) throw 'There is no track ' + kind + (ti + 1); if (t.isLocked()) throw 'Track ' + kind + (ti + 1) + ' is locked';
    try { p = item.getMediaPath(); } catch (e0) {} still = /\.(jpe?g|png|tiff?|psd|webp|gif|bmp)$/i.test(p);
    lane = still ? -1 : lv_lane(os, start, start + dur); if (!still && lane < 0) throw 'No empty ' + (kind === 'A' ? 'video' : 'audio') + ' track at that time to keep the clip\'s other half off the edit. Add one empty track.';
    app.enableQE(); var u0 = qe.project.undoStackIndex(), sig = lv_sig(s, kind, ti), before = lv_ids(t), oi = item.getInPoint(4).seconds, oo = item.getOutPoint(4).seconds; had = still ? null : lv_ids(os[lane]);
    try {
        item.setInPoint(srcIn, 4); item.setOutPoint(srcIn + dur, 4);
        if (still) t.overwriteClip(item, lv_time(start)); else s.overwriteClip(item, lv_time(start).ticks, kind === 'A' ? lane : ti, kind === 'A' ? ti : lane);
    } catch (e) { err = String(e); }
    try { item.setInPoint(oi, 4); item.setOutPoint(oo, 4); } catch (e2) {}
    if (!still) for (j = os[lane].clips.numItems - 1; j >= 0; j--) if (!had[os[lane].clips[j].nodeId]) os[lane].clips[j].remove(false, false);
    for (i = 0; i < t.clips.numItems; i++) if (!before[t.clips[i].nodeId] && Math.abs(t.clips[i].start.seconds - start) < 0.021) c = t.clips[i];
    if (!err && !c) err = 'Premiere did not put the clip where it was asked to';
    if (!err && !still && Math.abs(c.inPoint.seconds - srcIn) > 0.06) err = 'Premiere used the wrong part of the footage';
    if (!err && lv_sig(s, kind, ti) !== sig) err = 'Premiere also moved something on another track';
    if (err) { for (i = 0; i < 14 && qe.project.undoStackIndex() > u0; i++) qe.project.undo(); throw err + '. ' + (lv_sig(s, kind, ti) === sig ? 'It was undone; the other tracks are as before.' : 'Undo did not fully restore it. Stop and tell the user.'); }
    if (Math.abs(c.end.seconds - start - dur) > 0.001) { try { c.end = lv_time(start + dur); } catch (e3) {} } // stills and 30 fps footage can land a frame off
    return c;
}
function lv_track(t) { var m = /^([VA])(\d+)$/i.exec(t); if (!m) throw 'Track must look like V1 or A2'; return { k: m[1].toUpperCase(), i: Number(m[2]) - 1 }; }
LV.place = function (a) {
    var s = rn_seq(), t = lv_track(a.track), st = lv_snap(s, a.start), d = lv_snap(s, a.duration), over = [], c;
    if (!(d > 0)) throw 'Duration must be above zero';
    lv_each(s, function (x, k, i) { if (k === t.k && i === t.i && x.end.seconds > st + 0.001 && x.start.seconds < st + d - 0.001) over.push(lv_info(x, k, i, true)); });
    if (over.length && !a.replace) throw 'Something is already there: ' + over[0].name + '. Pass replace if that is intended.';
    c = lv_put(s, lv_item(a.item), t.k, t.i, st, d, a.srcIn || 0); if (a.motion && t.k === 'V') lv_setMotion(c, a.motion);
    return { before: over, after: lv_info(c, t.k, t.i, true) };
};
function lv_base(ts, L, from, max) { // first audio track from which every lane is free at its times
    var b, i, j, c, ok; for (b = from; b <= max; b++) { ok = true;
        for (i = 0; ok && i < L.length; i++) { var t = ts[b + L[i].lane - 1]; if (b + L[i].lane > ts.numTracks) continue; if (t.isLocked()) { ok = false; break; }
            for (j = 0; j < t.clips.numItems; j++) { c = t.clips[j]; if (c.end.seconds > L[i].start + 0.001 && c.start.seconds < L[i].start + L[i].seconds - 0.001) { ok = false; break; } } }
        if (ok) return b; } return -1;
}
LV.sounds = function (a) { // prepared sound effects: into their own bin, then onto free audio tracks
    var s = rn_seq(), L = a.sounds, ts = s.audioTracks, i, j, need = 0, base, bin = null, paths = [], have = {}, made = [], root = app.project.rootItem, key = function (p) { return String(p).replace(/\//g, '\\').toLowerCase(); };
    if (!L || !L.length) throw 'No sounds given';
    for (i = 0; i < L.length; i++) { if (!L[i].file || !File(L[i].file).exists) throw 'Not found: ' + L[i].file; if (!L[i].lane) L[i].lane = 1; need = Math.max(need, L[i].lane); }
    if (a.track) { base = lv_track(a.track); if (base.k !== 'A') throw 'Sounds go on an audio track'; base = lv_base(ts, L, base.i, base.i); if (base < 0) throw 'Something is already on ' + a.track + ' or the tracks after it at those times'; }
    else base = lv_base(ts, L, 0, ts.numTracks);
    if (ts.numTracks < base + need) { var n = base + need - ts.numTracks, was = ts.numTracks, wv = s.videoTracks.numTracks; app.enableQE(); qe.project.getActiveSequence().addTracks(0, wv, n, 1, was, 0, 0); s = rn_seq(); ts = s.audioTracks; if (ts.numTracks !== was + n || s.videoTracks.numTracks !== wv) throw 'Premiere did not add the audio tracks. Add ' + n + ' by hand.'; }
    for (i = 0; i < root.children.numItems; i++) if (root.children[i].type === 2 && root.children[i].name === 'Claude SFX') bin = root.children[i];
    if (!bin) bin = root.createBin('Claude SFX');
    var scan = function () { for (var k = 0; k < bin.children.numItems; k++) try { have[key(bin.children[k].getMediaPath())] = bin.children[k]; } catch (e) {} }; scan();
    for (i = 0; i < L.length; i++) if (!have[key(L[i].file)]) paths.push(L[i].file);
    if (paths.length) { app.project.importFiles(paths, true, bin, false); scan(); }
    for (i = 0; i < L.length; i++) if (!have[key(L[i].file)]) throw 'Premiere did not import ' + L[i].file;
    for (i = 0; i < L.length; i++) {
        var t = ts[base + L[i].lane - 1], old = lv_ids(t), st = lv_snap(s, L[i].start), c = null; t.overwriteClip(have[key(L[i].file)], lv_time(st));
        for (j = 0; j < t.clips.numItems; j++) if (!old[t.clips[j].nodeId]) c = t.clips[j];
        if (!c || Math.abs(c.start.seconds - st) > 0.021) throw 'Premiere did not place ' + L[i].name + ' where asked. ' + made.length + ' sounds before it are on the timeline.';
        made.push({ id: c.nodeId, track: 'A' + (base + L[i].lane), name: c.name, start: c.start.seconds, end: c.end.seconds });
    }
    return { before: null, after: made };
};
LV.swap = function (a) { // same slot, same layer, different footage
    var s = rn_seq(), f = lv_clip(a.clip), b = lv_info(f.c, f.k, f.i, true), c = lv_put(s, lv_item(a.item), f.k, f.i, b.start, b.end - b.start, a.srcIn || 0);
    if (f.k === 'V') lv_setMotion(c, a.motion || { x: b.motion.x, y: b.motion.y, scale: b.motion.scale, rotation: b.motion.rotation });
    return { before: b, after: lv_info(c, f.k, f.i, true), lostEffects: b.fx && b.fx.length > 2 ? b.fx.slice(2) : [] };
};
LV.motion = function (a) { var f = lv_clip(a.clip), b = lv_motion(f.c); lv_setMotion(f.c, a); return { before: b, after: lv_motion(f.c), name: f.c.name, at: f.c.start.seconds }; };
LV.remove = function (a) { var f = lv_clip(a.clip), b = lv_info(f.c, f.k, f.i, true); f.c.remove(false, false); return { before: b }; };
LV.trim = function (a) { // timeline seconds; the picture inside the clip stays where it is
    var s = rn_seq(), f = lv_clip(a.clip), b = lv_info(f.c, f.k, f.i, true), st = a.start == null ? b.start : lv_snap(s, a.start), en = a.end == null ? b.end : lv_snap(s, a.end), j, o;
    if (en - st < 0.03) throw 'That would leave no clip';
    for (j = 0; j < f.t.clips.numItems; j++) { o = f.t.clips[j]; if (o.nodeId !== a.clip && o.end.seconds > st + 0.001 && o.start.seconds < en - 0.001) throw 'It would run into ' + o.name + '. Trim that one first.'; }
    if (b.speed && b.speed !== 1 && a.start != null) throw 'This clip is slowed down. Only its end can be trimmed here.';
    if (a.start != null) { if (b.srcIn + st - b.start < -0.001) throw 'The footage does not start that early'; f.c.start = lv_time(st); if (Math.abs(f.c.inPoint.seconds - (b.srcIn + st - b.start)) > 0.02) f.c.inPoint = lv_time(b.srcIn + st - b.start); }
    if (a.end != null) f.c.end = lv_time(en);
    return { before: b, after: lv_info(f.c, f.k, f.i, true) };
};
LV.slip = function (a) { var f = lv_clip(a.clip), b = lv_info(f.c, f.k, f.i, true); if (b.speed && b.speed !== 1) throw 'This clip is slowed down. Use swap instead.'; var m = lv_motion(f.c), c = lv_put(rn_seq(), f.c.projectItem, f.k, f.i, b.start, b.end - b.start, a.srcIn); if (f.k === 'V') lv_setMotion(c, { x: m.x, y: m.y, scale: m.scale, rotation: m.rotation }); return { before: b, after: lv_info(c, f.k, f.i, true), lostEffects: b.fx && b.fx.length > 2 ? b.fx.slice(2) : [] }; };
LV.move = function (a) {
    var s = rn_seq(), f = lv_clip(a.clip), b = lv_info(f.c, f.k, f.i, false), st = lv_snap(s, a.start), en = st + b.end - b.start, j, o;
    for (j = 0; j < f.t.clips.numItems; j++) { o = f.t.clips[j]; if (o.nodeId !== a.clip && o.end.seconds > st + 0.001 && o.start.seconds < en - 0.001) throw 'It would land on ' + o.name; }
    f.c.move(lv_time(st - b.start)); return { before: b, after: lv_info(f.c, f.k, f.i, false) };
};
function lv_cdls(c) { var r = [], i; for (i = 0; i < c.components.numItems; i++) if (c.components[i].matchName === 'AE.ADBE AEASCCDL') r.push(c.components[i]); return r; }
function lv_qe(s, f) { // the same clip as the older scripting engine sees it, where effects can be added
    app.enableQE(); var t = qe.project.getActiveSequence().getVideoTrackAt(f.i), i, q; for (i = 0; i < t.numItems; i++) { q = t.getItemAt(i); if (q && String(q.type) !== 'Empty' && Math.abs(Number(q.start.secs) - f.c.start.seconds) < 0.021) return q; }
    throw 'Premiere could not reach ' + f.c.name;
}
LV.grades = function (a) { // the effect "ASC CDL": first one = the shot's own correction, second = the look
    var s = rn_seq(), L = a.clips, n = a.layer === 'look' ? 2 : 1, i, k, before = [], after = [], fx = null, todo = [];
    if (!L || !L.length) throw 'No clips given';
    for (i = 0; i < L.length; i++) { var f = lv_clip(L[i].clip); if (f.k !== 'V') throw f.c.name + ' is not a picture clip'; if (f.t.isLocked()) throw 'Track V' + (f.i + 1) + ' is locked'; todo.push(f); }
    for (i = 0; i < L.length; i++) {
        var g = L[i], c = todo[i].c, have = lv_cdls(c), v = [], o = [], z = 0;
        while (have.length < n) { if (!fx) { app.enableQE(); fx = qe.project.getVideoEffectByName('ASC CDL'); } lv_qe(s, todo[i]).addVideoEffect(fx); have = lv_cdls(c); if (++z > 2) throw 'Premiere did not add the colour effect to ' + c.name + '. ' + i + ' clips before it are done.'; }
        for (k = 0; k < 3; k++) { v.push((g.slope || [1, 1, 1])[k], (g.offset || [0, 0, 0])[k], (g.power || [1, 1, 1])[k]); } v.push(g.saturation == null ? 1 : g.saturation);
        var p = have[n - 1].properties; for (k = 0; k < 10; k++) { o.push(Math.round(p[k].getValue() * 1e4) / 1e4); if (p[k].isTimeVarying()) throw c.name + ' has animated colour. Change it by hand.'; }
        for (k = 0; k < 10; k++) if (Math.abs(o[k] - v[k]) > 1e-5) p[k].setValue(v[k], k === 9);
        before.push({ clip: g.clip, values: o }); after.push({ clip: g.clip, name: c.name, values: v });
    }
    return { before: before, after: after };
};
LV.level = function (a) { // keys: [[seconds from clip start, dB], ...] or db
    var f = lv_clip(a.clip), v = lv_comp(f.c, 'AE.ADBE Audio Levels') || f.c.components[0], p = null, i, g = function (d) { return Math.pow(10, (Math.min(15, d) - 15) / 20); };
    if (f.k !== 'A') throw 'Pick a sound clip'; for (i = 0; i < v.properties.numItems; i++) if (v.properties[i].displayName === 'Level') p = v.properties[i]; if (!p) throw 'No level control found';
    if (!a.keys) { if (p.isTimeVarying()) throw 'This clip has volume keyframes. Pass keys.'; var o = 20 * Math.log(p.getValue()) / Math.LN10 + 15; p.setValue(g(a.db), true); return { before: o, after: a.db, name: f.c.name, at: f.c.start.seconds }; }
    var old = p.isTimeVarying() ? p.getKeys() : null, n = old ? old.length : 0; if (old) for (i = old.length - 1; i >= 0; i--) p.removeKey(old[i]); p.setTimeVarying(true);
    for (i = 0; i < a.keys.length; i++) { var t = lv_time(f.c.inPoint.seconds + a.keys[i][0]); p.addKey(t); p.setValueAtKey(t, g(a.keys[i][1]), true); }
    return { before: n + ' keys', after: a.keys.length + ' keys', name: f.c.name, at: f.c.start.seconds };
};
LV.frame = function (a) {
    var s = rn_seq(); app.enableQE(); var q = qe.project.getActiveSequence(), old = s.getPlayerPosition().ticks; s.setPlayerPosition(String(Math.round(a.at * RN_T)));
    try { q.exportFramePNG(q.CTI.timecode, a.path.replace(/\.png$/i, '')); } finally { s.setPlayerPosition(old); } return { path: a.path };
};
LV.item = function (a) { var c = lv_item(a.id), m = ''; try { m = c.getMediaPath(); } catch (e) {} return { id: c.nodeId, name: c.name, media: m }; };
function lv_mine(p) { return /^(CLAUDE - |EDIT v\d+ - )/.test(p); } // bins made by earlier imports, never the user's own
LV.crop = function (a) { // percent off each edge
    var s = rn_seq(), f = lv_clip(a.clip), m = lv_comp(f.c, 'AE.ADBE AECrop'), q, i, e, b = null, k = ['left', 'top', 'right', 'bottom'];
    if (!m) { app.enableQE(); q = qe.project.getActiveSequence().getVideoTrackAt(f.i); e = qe.project.getVideoEffectByName('Crop (Legacy)') || qe.project.getVideoEffectByName('Crop'); if (!e) throw 'No Crop effect found';
        for (i = 0; i < q.numItems; i++) { var it = q.getItemAt(i); if (it.type === 'Clip' && Math.abs(Number(it.start.ticks) - Number(f.c.start.ticks)) < 1000) { it.addVideoEffect(e); break; } } m = lv_comp(f.c, 'AE.ADBE AECrop'); if (!m) throw 'Crop could not be added'; }
    else b = { left: m.properties[0].getValue(), top: m.properties[1].getValue(), right: m.properties[2].getValue(), bottom: m.properties[3].getValue() };
    for (i = 0; i < 4; i++) m.properties[i].setValue(a[k[i]] || 0, true);
    return { before: b, after: { left: m.properties[0].getValue(), top: m.properties[1].getValue(), right: m.properties[2].getValue(), bottom: m.properties[3].getValue() }, name: f.c.name, at: f.c.start.seconds };
};
LV.push = function (a) { // slow zoom over the whole clip, with an optional quick pop at the start
    var f = lv_clip(a.clip), m = lv_comp(f.c, 'AE.ADBE Motion'), p = m.properties[1], s0 = f.c.inPoint.seconds, d = f.c.end.seconds - f.c.start.seconds, i, ks = a.pop ? [[0, a.from * 0.86], [0.12, a.from], [d, a.to]] : [[0, a.from], [d, a.to]], t, old;
    if (p.isTimeVarying()) { old = p.getKeys(); for (i = old.length - 1; i >= 0; i--) p.removeKey(old[i]); } else p.setTimeVarying(true);
    for (i = 0; i < ks.length; i++) { t = lv_time(s0 + ks[i][0]); p.addKey(t); p.setValueAtKey(t, ks[i][1], true); }
    return { name: f.c.name, after: lv_info(f.c, f.k, f.i, false) };
};
LV.tidy = function () { // point timeline clips back at the user's own bin items, then drop the duplicates nothing uses
    var keep = {}, dup = {}, used = {}, i, n = app.project.sequences, done = 0, bad = null, spare = [], bin, left = 0;
    lv_items(function (c, p) { var m = ''; try { if (c.isSequence()) return; m = c.getMediaPath(); } catch (e) {} if (!m) return; m = m.toLowerCase(); if (lv_mine(p)) dup[c.treePath] = m; else if (!keep[m]) keep[m] = c; });
    for (i = 0; i < n.numSequences && !bad; i++) lv_each(n[i], function (c) {
        var p = c.projectItem, m, a, b; if (!p) return; m = dup[p.treePath]; if (!m || !keep[m]) return;
        a = c.inPoint.seconds; b = c.end.seconds; try { c.projectItem = keep[m]; } catch (e) {}
        if (!c.projectItem || c.projectItem.treePath !== keep[m].treePath) { bad = done ? 'Premiere stopped part way at ' + c.name + '. Press Ctrl+Z.' : 'Premiere does not let a panel re-point clips. Nothing was changed.'; return true; }
        done++; if (Math.abs(c.inPoint.seconds - a) > 0.02 || Math.abs(c.end.seconds - b) > 0.02) { bad = 'Re-pointing moved ' + c.name + '. Press Ctrl+Z.'; return true; }
    });
    if (bad) return { relinked: done, removed: 0, problem: bad };
    for (i = 0; i < n.numSequences; i++) lv_each(n[i], function (c) { if (c.projectItem) used[c.projectItem.treePath] = 1; });
    lv_items(function (c) { var m = dup[c.treePath]; if (m && keep[m]) { if (used[c.treePath]) left++; else spare.push(c); } });
    if (spare.length) {
        bin = app.project.rootItem.createBin('_duplicates'); for (i = 0; i < spare.length; i++) spare[i].moveBin(bin);
        if (bin.children.numItems !== spare.length) return { relinked: done, removed: 0, problem: 'Some duplicates could not be moved. They are in the bin _duplicates.' };
        bin.deleteBin();
    }
    return { relinked: done, removed: spare.length, left: left };
};
LV.encode = function (a) { // Media Encoder renders in the background, so Premiere stays usable
    var s = rn_seq(); app.encoder.launchEncoder(); var first = 1e9, j, i0, o0; lv_each(s, function (c) { first = Math.min(first, c.start.seconds); });
    if (first > 0.001 && first < 1e9) { // Media Encoder skips an empty start, which would shift every marker on the preview: name the range, then put the user's back
        i0 = s.getInPointAsTime().seconds; o0 = s.getOutPointAsTime().seconds; s.setInPoint(0); s.setOutPoint(Number(s.end) / RN_T);
        try { j = app.encoder.encodeSequence(s, a.path, a.preset, app.encoder.ENCODE_IN_TO_OUT, 1); } finally { s.setInPoint(i0); s.setOutPoint(o0); }
    } else j = app.encoder.encodeSequence(s, a.path, a.preset, app.encoder.ENCODE_ENTIRE, 1);
    if (!j) throw 'Media Encoder did not take the job'; app.encoder.startBatch(); return { job: String(j), path: a.path };
};
LV.seqs = function () { var r = [], i, q = app.project.sequences, s = app.project.activeSequence; for (i = 0; i < q.numSequences; i++) r.push({ id: q[i].sequenceID, name: q[i].name, end: Number(q[i].end) / RN_T, active: !!s && s.sequenceID === q[i].sequenceID }); return r; };
LV.openSeq = function (a) { app.project.openSequence(a.id); var s = rn_seq(); if (s.sequenceID !== a.id) throw 'Could not open that timeline'; return { id: s.sequenceID }; };
LV.cuts = function () { // the picture cut, compact: kept with each render so a time in it can be found on the timeline later
    var s = rn_seq(), r = [], i, j, c, t, v, k = function (x) { return Math.round(x * 100000) / 100000; };
    for (i = 0; i < s.videoTracks.numTracks; i++) { t = s.videoTracks[i].clips; for (j = 0; j < t.numItems; j++) { c = t[j]; try { if (c.disabled) continue; } catch (e) {} try { if (c.isAdjustmentLayer()) continue; } catch (e3) {} v = 1; try { v = c.getSpeed() || 1; } catch (e2) {} r.push([c.nodeId, c.name, k(c.start.seconds), k(c.end.seconds), k(c.inPoint.seconds), v]); } }
    return r;
};
LV.code = function (a) { // any Premiere script; plain values come back, Premiere objects as their name
    var r = eval(a.code); if (r === undefined) return null; if (r && typeof r === 'object' && r.constructor !== Object && r.constructor !== Array) return String(r); return r;
};
LV.go = function (a) { rn_seq().setPlayerPosition(String(Math.round(a.at * RN_T))); return { at: a.at }; };
function lv_newMarker(ms, at) { // the object createMarker returns can ignore writes: find the new marker by guid and use that one
    var seen = {}, m = ms.getFirstMarker(), made;
    while (m) { seen[m.guid] = 1; m = ms.getNextMarker(m); }
    made = ms.createMarker(at); m = ms.getFirstMarker();
    while (m) { if (!seen[m.guid]) return m; m = ms.getNextMarker(m); }
    return made;
}
function lv_setT(m, k, sec) { // Time object first, plain seconds as fallback (Premiere versions differ)
    try { m[k] = lv_time(sec); } catch (e) {}
    if (Math.abs(m[k].seconds - sec) > 0.001) { try { m[k] = sec; } catch (e2) {} }
}
function lv_setType(m, y) { // only between comment and chapter; web link and other special markers are left as they are
    var c = String(m.type || 'Comment'); if (!y || c === y || (c !== 'Comment' && c !== 'Chapter')) return;
    if (y === 'Chapter') m.setTypeAsChapter(); else if (y === 'Comment') m.setTypeAsComment();
}
function lv_mk(m) { // a marker's name, description (without our tag), color index, start, end and type
    var c = String(m.comments || '').replace(/\r\n?/g, '\n').replace(/\n?\[studio:[\w-]+\]/g, ''), k = null, y = null;
    try { k = m.getColorByIndex(); } catch (e) {} try { y = String(m.type || 'Comment'); } catch (e2) {}
    return { n: String(m.name || ''), c: c, k: k, t: m.start.seconds, e: m.end.seconds, y: y };
}
LV.markers = function (a) { // Studio's comments as sequence markers, two-way: whichever side changed since the last sync wins
    var s = rn_seq(), ms = s.markers, m = ms.getFirstMarker(), byG = {}, tagged = {}, used = {}, kg = {}, moved = [], written = {}, fresh = [], gone = [], edited = [], dupes = [], errors = [], i, it, k, x, kn, cur, f = Number(s.timebase) / RN_T, re = /\[studio:([\w-]+)\]/, sig = {}, dup = {};
    for (k in a.known) if (a.known.hasOwnProperty(k) && a.known[k] && a.known[k].g) kg[a.known[k].g] = k;
    var all = [];
    while (m) { all.push(m); m = ms.getNextMarker(m); }
    for (i = 0; i < all.length; i++) { // identical copies made by the old bug: keep the first, delete the rest
        m = all[i]; cur = lv_mk(m); x = re.exec(m.comments || '');
        var key = [Math.round(cur.t / f), Math.round(cur.e / f), cur.n, cur.c, cur.k].join('|');
        if (x && /^pm/.test(x[1]) && !cur.n && !cur.c && sig[key]) { dupes.push(x[1]); dup[x[1]] = 1; ms.deleteMarker(m); all.splice(i--, 1); continue; }
        sig[key] = 1;
    }
    for (i = 0; i < all.length; i++) { m = all[i]; byG[m.guid] = m; x = re.exec(m.comments || ''); if (x) tagged[x[1]] = m; }
    for (i = 0; i < a.items.length; i++) {
        it = a.items[i]; if (dup[it.key]) continue; it.start = lv_snap(s, it.start); it.end = lv_snap(s, Math.max(it.start, it.end));
        try {
            kn = a.known[it.key]; var kt = kn == null ? null : (typeof kn === 'number' ? kn : kn.t);
            m = (kn && kn.g && byG[kn.g]) || tagged[it.key] || null;
            if (!m && kn != null && kn.g) { gone.push(it.key); continue; } // was on the timeline, now deleted in Premiere
            if (m) {
                used[m.guid] = 1; cur = lv_mk(m);
                var tMoved = kt != null && (Math.abs(cur.t - kt) > f / 2 || (kn.e != null && Math.abs(cur.e - kn.e) > f / 2));
                var pEdit = kn && kn.n != null && (cur.n !== kn.n || cur.c !== kn.c || (cur.k != null && kn.k != null && cur.k !== kn.k) || (kn.y != null ? cur.y !== kn.y : cur.y === 'Chapter' && it.type !== 'Chapter'));
                if (tMoved) moved.push({ key: it.key, start: cur.t, end: cur.e });
                if (pEdit) edited.push({ key: it.key, name: cur.n, text: cur.c, color: cur.k, type: cur.y });
                if (tMoved || pEdit) { if (!re.test(m.comments || '')) m.comments = (m.comments ? m.comments + '\n' : '') + '[studio:' + it.key + ']'; written[it.key] = { t: cur.t, e: cur.e, g: m.guid, n: cur.n, c: cur.c, k: cur.k, y: cur.y }; continue; }
                if (Math.abs(cur.t - it.start) > f / 2) lv_setT(m, 'start', it.start);
            } else { m = lv_newMarker(ms, it.start); used[m.guid] = 1; }
            lv_setType(m, it.type);
            if (Math.abs(m.end.seconds - Math.max(it.start, it.end)) > f / 2) lv_setT(m, 'end', Math.max(it.start, it.end));
            if (String(m.name || '') !== it.name) m.name = it.name;
            var want = it.text + '\n[studio:' + it.key + ']'; if (String(m.comments || '').replace(/\r\n?/g, '\n') !== want) m.comments = want;
            try { if (m.getColorByIndex() !== it.color) m.setColorByIndex(it.color); } catch (e) { try { m.setColorByIndex(it.color); } catch (e2) {} }
            cur = lv_mk(m); written[it.key] = { t: cur.t, e: cur.e, g: m.guid, n: cur.n, c: cur.c, k: cur.k, y: cur.y };
        } catch (err) { errors.push(it.key + ': ' + err); if (kn != null) written[it.key] = kn; }
    }
    for (i = 0; i < all.length; i++) {
        m = all[i]; if (used[m.guid]) continue;
        try {
            x = re.exec(m.comments || '');
            if (kg[m.guid] || (x && a.known[x[1]] != null)) { ms.deleteMarker(m); continue; } // its comment was deleted here: take it off
            k = x ? x[1] : 'pm' + String(m.guid).replace(/[^\w]/g, '').slice(0, 20); // made in Premiere, or came along with a duplicated timeline
            cur = lv_mk(m);
            fresh.push({ key: k, start: cur.t, end: cur.e, name: cur.n, text: cur.c, color: cur.k, type: cur.y });
            if (!x) m.comments = (m.comments ? m.comments + '\n' : '') + '[studio:' + k + ']'; written[k] = { t: cur.t, e: cur.e, g: m.guid, n: cur.n, c: cur.c, k: cur.k, y: cur.y };
        } catch (err) { errors.push('new marker: ' + err); }
    }
    return { moved: moved, written: written, fresh: fresh, gone: gone, edited: edited, dupes: dupes, errors: errors };
};
LV.render = function (a) { var s = rn_seq(), r = s.exportAsMediaDirect(a.path, a.preset, 0); return { path: a.path, result: String(r) }; };
