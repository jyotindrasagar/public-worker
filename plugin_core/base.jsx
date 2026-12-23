// Shared by the Adobe plugins: JSON out of ExtendScript (which has none), and one safe way in.
var ST = {};
function st_s(v) {
    var i, o, k;
    if (v === null || v === undefined) return 'null';
    if (typeof v === 'number') return isFinite(v) ? String(Math.round(v * 100000) / 100000) : 'null';
    if (typeof v === 'boolean') return v ? 'true' : 'false';
    if (v instanceof Array) { o = []; for (i = 0; i < v.length; i++) o.push(st_s(v[i])); return '[' + o.join(',') + ']'; }
    if (typeof v === 'object' && v.constructor === Object) { o = []; for (k in v) if (v.hasOwnProperty(k) && v[k] !== undefined) o.push(st_s(String(k)) + ':' + st_s(v[k])); return '{' + o.join(',') + '}'; }
    var s = String(v), r = '"', c, h;
    for (i = 0; i < s.length; i++) {
        c = s.charCodeAt(i);
        if (c === 34 || c === 92) r += '\\' + s.charAt(i);
        else if (c < 32 || c > 126) { h = c.toString(16); while (h.length < 4) h = '0' + h; r += '\\u' + h; }
        else r += s.charAt(i);
    }
    return r + '"';
}
function st_call(name, a) {
    try { if (!ST.hasOwnProperty(name)) throw 'Unknown command ' + name; return st_s(ST[name](a || {})); }
    catch (e) { return st_s({ error: String(e.message || e) + (name === 'code' && e.line ? ' (line ' + e.line + ')' : '') }); }
}
