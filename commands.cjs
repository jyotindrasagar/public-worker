// What Claude can do on the open DaVinci timeline: the command list, read on demand through the connector.
const { dims, layout } = require('./layout.cjs');
const S = { type: 'string' }, N = { type: 'number' }, B = { type: 'boolean' }, WHY = { type: 'string', description: 'Why this change serves the edit, in one plain sentence. Kept in the change log.' };
const LAY = { type: 'object', description: '{kind: fill | fit | third | half | tile, slot, width, focusX, focusY, zoom}. fill covers the frame (a 16:9 shot in portrait is zoomed about 3x, so never for faces); fit shows the whole shot; third/half: stacked rows with slot; tile: width as a share of the frame, centre at focusX/focusY (0-1).' };
const RGB = { description: 'one number for all channels, or [r, g, b]' };
const T = [
  ['markers', 'The user\'s markers with name, instructions, colour and exact timeline time. all includes finished ones.', { all: B }, []],
  ['marker_add', 'Put a marker on the timeline (seconds). chapter: a chapter marker (Cream, the colour to choose for chapters in DaVinci\'s YouTube export). color: blue, cyan, green, yellow, red, pink, purple, fuchsia, rose, lavender, sky, mint, lemon, sand, cocoa.', { start: N, end: N, name: S, text: S, color: S, chapter: B }, ['start', 'name']],
  ['marker_edit', 'Change a marker: name, text, color, start, end or chapter.', { id: S, name: S, text: S, color: S, start: N, end: N, chapter: B }, ['id']],
  ['marker_delete', 'Remove a marker.', { id: S }, ['id']],
  ['answer_note', 'Reply to a marker, and mark it done when the change is on the timeline.', { id: S, text: S, done: B }, ['id', 'text']],
  ['selection', 'The clip under the playhead (DaVinci does not tell plugins what is selected).', {}, []],
  ['versions', 'Rendered versions of this timeline and their video files.', {}, []],
  ['render', 'Save a version and render it, so the user can watch it in Studio. DaVinci is busy meanwhile.', { why: S }, []],
  ['timeline', 'Read the open timeline. Seconds. Ask for a from/to window; full adds media path, transform and node count.', { from: N, to: N, full: B }, []],
  ['bins', 'Find footage in the media pool by words in its name, bin or path.', { query: S, limit: N }, ['query']],
  ['look', 'Save a picture of the finished frame at a time on the timeline, then open it with Read.', { at: N }, ['at']],
  ['look_source', 'Save a contact sheet of a source file between two times, to choose a shot. Labels are source seconds.', { media: S, from: N, to: N }, ['media']],
  ['import', 'Bring files into the media pool (full paths).', { paths: { type: 'array', items: S }, why: WHY }, ['paths', 'why']],
  ['sounds', 'Put prepared sound effects (sfx_prepare) on free audio tracks, each at its start. Pass its sounds list as it is. track: first audio track to use, such as A4; otherwise the first free ones, added when needed.', { sounds: { type: 'array', items: { type: 'object' } }, track: S, why: WHY }, ['sounds', 'why']],
  ['place', 'Put footage from the media pool on one track. replace takes off what is there.', { item: S, track: S, start: N, duration: N, srcIn: N, layout: LAY, replace: B, why: WHY }, ['item', 'track', 'start', 'duration', 'why']],
  ['reframe', 'Change a clip\'s framing: a layout, or exact values. zoom 1 = fitted to the frame; x/y in pixels from the centre (y up); crop edges in pixels.', { clip: S, layout: LAY, zoom: N, x: N, y: N, rotation: N, opacity: N, left: N, right: N, top: N, bottom: N, flipX: B, flipY: B, why: WHY }, ['clip', 'why']],
  ['remove', 'Take a clip off the timeline and leave the gap.', { clip: S, why: WHY }, ['clip', 'why']],
  ['enable', 'Turn a clip on or off without removing it.', { clip: S, on: B, why: WHY }, ['clip', 'on', 'why']],
  ['grade', 'Primary correction on a node (CDL): slope = gain, offset = lift, power = gamma (above 1 darkens), saturation. 1, 0, 1, 1 is neutral. It replaces that node\'s CDL.', { clip: S, node: N, slope: RGB, offset: RGB, power: RGB, saturation: N, why: WHY }, ['clip', 'why']],
  ['grades', 'Set exact colour corrections (from studio_color_plan) on many clips at once. Each: {clip, slope: [r,g,b], offset, power, saturation}. 1, 0, 1, 1 is neutral and undoes it. It replaces the primary correction on node 1; lut puts a look LUT on the same node, after it.', { clips: { type: 'array', items: { type: 'object' } }, lut: S, why: WHY }, ['clips', 'why']],
  ['lut', 'Put a LUT on a node.', { clip: S, node: N, path: S, why: WHY }, ['clip', 'path', 'why']],
];
const EDITS = ['place', 'sounds', 'grades', 'motion', 'remove', 'enable', 'grade', 'lut', 'import'], READS = ['timeline', 'selection', 'bins', 'item', 'cuts'];
// checks the arguments and turns a named layout into DaVinci's transform values
async function prepare(n, a, read) {
  const t = T.find(t => t[0] === n); a = { ...a }; if (!t) return a;
  for (const k of t[3]) if (a[k] == null || a[k] === '') throw new Error('Missing ' + k);
  let m = null, z;
  if (a.layout) {
    const tl = await read('timeline', { from: 0, to: .001 }); let media;
    if (n === 'reframe') { const c = (await read('timeline', { full: true })).clips.find(c => c.id === a.clip); if (!c || !c.media) throw new Error('That clip has no footage on the timeline'); media = c.media; } else media = (await read('item', { id: a.item })).media;
    const src = dims(media), v = layout(a.layout, src, tl.width, tl.height), fit = Math.min(tl.width / src.w, tl.height / src.h) * 100; z = v.zoomedIn; delete a.layout; // DaVinci fits footage to the frame before zoom
    m = { zoom: +(v.scale / fit).toFixed(4), x: +((v.x - .5) * tl.width).toFixed(2), y: +((.5 - v.y) * tl.height).toFixed(2) };
  }
  if (n === 'reframe') return { ...a, ...m, __cmd: 'motion', __zoomed: z };
  return m ? { ...a, motion: m, __zoomed: z } : a;
}
module.exports = { T, prepare, EDITS, READS };
