// What Claude can do on the open timeline: the command list (read on demand through the connector) and the named layouts.
const { dims, layout } = require('./layout.cjs');
const S = { type: 'string' }, N = { type: 'number' }, WHY = { type: 'string', description: 'Why this change serves the edit, in one plain sentence. The user reads it in the change log.' };
const LAY = { type: 'object', description: 'fill: covers the frame (a 16:9 shot in portrait is zoomed about 3x, so never for faces). fit: whole shot visible. third/half: stacked rows, with slot. tile: width as a share of the frame, centre at focusX/focusY. focusX/focusY (0-1): the part of the shot to keep in view for fill and rows.', properties: { kind: { enum: ['fill', 'fit', 'third', 'half', 'tile'] }, slot: N, width: N, focusX: N, focusY: N, zoom: N }, required: ['kind'] };
const T = [
  ['markers', 'The user\'s markers with name, instructions, colour and exact timeline time. all includes finished ones.', { all: { type: 'boolean' } }, []],
  ['marker_add', 'Put a marker on the timeline (seconds). chapter makes it a chapter marker. color: green, red, purple, orange, yellow, white, blue, cyan.', { start: N, end: N, name: S, text: S, color: S, chapter: { type: 'boolean' } }, ['start', 'name']],
  ['marker_edit', 'Change a marker: name, text, color, start, end or chapter.', { id: S, name: S, text: S, color: S, start: N, end: N, chapter: { type: 'boolean' } }, ['id']],
  ['marker_delete', 'Remove a marker.', { id: S }, ['id']],
  ['selection', 'The clips selected in Premiere.', {}, []],
  ['versions', 'Rendered versions of this timeline and their video files.', {}, []],
  ['render', 'Save a version and render it in the background, so the user can watch it in Studio.', { why: S }, []],
  ['timeline', 'Read the open timeline. Seconds. Ask for a from/to window; full adds media path, motion and effects.', { from: N, to: N, full: { type: 'boolean' } }, []],
  ['bins', 'Find footage already in the project bins by words in its name, bin or path.', { query: S, limit: N }, ['query']],
  ['look', 'Save a picture of the finished frame at a time on the timeline, then open it with Read.', { at: N }, ['at']],
  ['look_source', 'Save a contact sheet of a source file between two times, to choose a shot. Open it with Read. Labels are source seconds.', { media: S, from: N, to: N }, ['media']],
  ['place', 'Put footage from the bins on one track.', { item: S, track: S, start: N, duration: N, srcIn: N, layout: LAY, replace: { type: 'boolean' }, why: WHY }, ['item', 'track', 'start', 'duration', 'why']],
  ['sounds', 'Put prepared sound effects (sfx_prepare) on free audio tracks, each at its start. Pass its sounds list as it is. track: first audio track to use, such as A4; otherwise the first free ones, added when needed.', { sounds: { type: 'array', items: { type: 'object' } }, track: S, why: WHY }, ['sounds', 'why']],
  ['swap', 'Replace the footage in a clip, keeping its slot, length and layer.', { clip: S, item: S, srcIn: N, layout: LAY, why: WHY }, ['clip', 'item', 'why']],
  ['slip', 'Show a different moment of the same footage in the same slot.', { clip: S, srcIn: N, why: WHY }, ['clip', 'srcIn', 'why']],
  ['reframe', 'Change the framing of a clip.', { clip: S, layout: LAY, why: WHY }, ['clip', 'layout', 'why']],
  ['trim', 'Change where a clip starts or ends (timeline seconds).', { clip: S, start: N, end: N, why: WHY }, ['clip', 'why']],
  ['move', 'Move a clip on its own track.', { clip: S, start: N, why: WHY }, ['clip', 'start', 'why']],
  ['remove', 'Take a clip off the timeline and leave the gap.', { clip: S, why: WHY }, ['clip', 'why']],
  ['level', 'Set the volume of a sound clip: db for one level, or keys as [seconds from clip start, dB] pairs.', { clip: S, db: N, keys: { type: 'array', items: { type: 'array', items: N } }, why: WHY }, ['clip', 'why']],
  ['push', 'Slow zoom on a clip from one scale to another (percent, as in Motion). pop adds a quick grow at the start. Good for stills.', { clip: S, from: N, to: N, pop: { type: 'boolean' }, why: WHY }, ['clip', 'from', 'to', 'why']],
  ['crop', 'Cut away edges of a picture, in percent of its own size. Use it for collage cards and for black bars in the footage.', { clip: S, left: N, top: N, right: N, bottom: N, why: WHY }, ['clip', 'why']],
  ['grades', 'Set exact colour corrections (from studio_color_plan) on many clips at once. Each: {clip, slope: [r,g,b], offset, power, saturation}. 1, 0, 1, 1 is neutral and undoes it. layer: fix (default) or look, a second correction after the first.', { clips: { type: 'array', items: { type: 'object' } }, layer: { enum: ['fix', 'look'] }, why: WHY }, ['clips', 'why']],
  ['answer_note', 'Reply to a review note, and mark it done when the change is on the timeline.', { id: S, text: S, done: { type: 'boolean' } }, ['id', 'text']]
];
// checks the arguments and turns a named layout into Motion values. read(cmd, args) asks Premiere.
async function prepare(n, a, read) {
  const t = T.find(t => t[0] === n); a = { ...a }; if (!t) return a;
  for (const k of t[3]) if (a[k] == null || a[k] === '') throw new Error('Missing ' + k);
  if (!a.layout) { if (n === 'reframe') throw new Error('Missing layout'); return a; }
  const tl = await read('timeline', { from: 0, to: .01 }); let media;
  if (n === 'reframe') { const c = (await read('timeline', { full: true })).clips.find(c => c.id === a.clip); if (!c) throw new Error('That clip is not on the timeline'); media = c.media; }
  else media = (await read('item', { id: a.item })).media;
  const m = layout(a.layout, dims(media), tl.width, tl.height), z = m.zoomedIn; delete m.zoomedIn; delete a.layout;
  if (n === 'reframe') return { clip: a.clip, why: a.why, ...m, __cmd: 'motion', __zoomed: z };
  return { ...a, motion: m, __zoomed: z };
}
const EDITS = ['place', 'sounds', 'swap', 'slip', 'motion', 'trim', 'move', 'remove', 'level', 'push', 'crop', 'grades'], READS = ['timeline', 'selection', 'bins', 'item', 'cuts'];
module.exports = { T, layout, prepare, EDITS, READS };
