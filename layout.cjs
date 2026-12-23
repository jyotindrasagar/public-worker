// Named layouts (fill, fit, thirds, halves, tile) worked out from a shot's real picture size. Shared by Premiere and DaVinci.
const cp = require('child_process');
const size = {};
function dims(f) { // display size of a media file
  if (size[f]) return size[f]; const o = cp.spawnSync('ffprobe', ['-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height', '-of', 'csv=p=0', f.replace(/^\\\\\?\\/, '')], { encoding: 'utf8', windowsHide: true });
  const m = /(\d+),(\d+)/.exec(o.stdout || ''); if (!m) throw new Error('Could not read the picture size of ' + f); return size[f] = { w: +m[1], h: +m[2] };
}
function layout(l, src, W, H) { // named layouts -> Motion (position is a 0-1 fraction of the frame)
  const x = l.focusX == null ? .5 : l.focusX, y = l.focusY == null ? .5 : l.focusY, clamp = (v, m) => Math.max(-m, Math.min(m, v)), z = l.zoom || 1;
  const cover = (w, h, cx, cy) => { const k = Math.max(w / src.w, h / src.h) * z, ox = clamp((.5 - x) * src.w * k, (src.w * k - w) / 2), oy = clamp((.5 - y) * src.h * k, (src.h * k - h) / 2); return { scale: +(k * 100).toFixed(3), x: +((cx + ox) / W).toFixed(5), y: +((cy + oy) / H).toFixed(5), zoomedIn: +(k / Math.min(W / src.w, H / src.h)).toFixed(2) }; };
  if (l.kind === 'fill') return cover(W, H, W / 2, H / 2);
  if (l.kind === 'fit') { const k = Math.min(W / src.w, H / src.h); return { scale: +(k * 100).toFixed(3), x: .5, y: .5, zoomedIn: 1 }; }
  const n = l.kind === 'third' ? 3 : l.kind === 'half' ? 2 : 0;
  if (n) { const i = l.slot || 1, h = H / n; if (i < 1 || i > n) throw new Error('slot must be 1 to ' + n); if (src.h * (W / src.w) > h * 1.12) throw new Error('This shot is too tall for a ' + l.kind + ' row and would cover its neighbours. Use a landscape shot.'); return cover(W, h, W / 2, h * (i - .5)); }
  if (l.kind === 'tile') return { scale: +(l.width * W / src.w * 100).toFixed(3), x: x, y: y, zoomedIn: l.width };
  throw new Error('Unknown layout ' + l.kind);
}
module.exports = { dims, layout };
