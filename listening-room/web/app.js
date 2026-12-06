// The listening room: a piece's notes moving with its sound, and marks made on them freely, saved as they're made.
// Marks: a moment (pinned while it plays, or at a point on the notes), a passage (dragged along the bar numbers),
// a drawing (anything drawn on the notes; strokes within a few seconds of each other are one drawing), a link (an
// arrow from one place to another, each end any of those), and words about the whole piece.
import { Score, Player, noteName } from './music.js'
import * as D from './draw.js'

const $ = id => document.getElementById(id)
const field = $('field'), fctx = field.getContext('2d')
const ov = $('overview'), octx = ov.getContext('2d')
const words = $('words')
const player = new Player()
const coarse = matchMedia('(pointer: coarse)').matches

const S = {
  lib: [], piece: null, version: null, meta: null, score: null, marks: [], showOthers: false,
  sel: null,        // id of the selected mark: the words field edits it
  pending: null,    // a point tapped on the notes, not yet a mark
  range: null,      // [a, b] the passage picked on the ruler (or a selected passage mark): it loops when loopOn
  loopOn: true,
  draft: null,      // where new words go when nothing is picked: the moment the person started writing
  link: null,       // { from, fromMark } while a link waits for its ends
  x0: 0, pps: 10, viewW: 0, follow: true, ease: false, resumeAt: 0, dirty: true,
  hidden: new Set(), flash: new Map(), liveSel: 0, lastInk: null, undo: [], redo: [], panel: null, hintGone: false,
}
let L = null
let gesture = null
const pointers = new Map()

// ---------------------------------------------------------------- server

// A request that gets no answer, or one that isn't ours (the server restarting, say), is tried again for a few seconds.
async function api(method, path, body) {
  for (let attempt = 0; ; attempt++) {
    let r = null, j = null
    try {
      r = await fetch(path, { method, headers: body ? { 'content-type': 'application/json' } : {}, body: body && JSON.stringify(body) })
      j = await r.json()
    } catch (e) {
      if (attempt < 5) { await new Promise(res => setTimeout(res, 1200)); continue }
      throw r ? new Error(`${r.status}`) : e
    }
    if (!r.ok) throw new Error((j && j.error) || `${r.status}`)
    return j
  }
}

const markById = id => S.marks.find(m => m.id === id)
const mine = m => m && m.by === 'listener'
const shortName = by => by.replace(/^Claude\s+/, '').replace(/\s+[\d.]+$/, '')

async function createMark(fields, { redoing } = {}) {
  try {
    const m = await api('POST', '/api/marks', { piece: S.piece, version: S.version, text: '', ...fields })
    S.marks.push(m)
    S.undo.push({ type: 'create', id: m.id })
    if (!redoing) S.redo = []   // a new mark ends what could be redone
    flash(m.id)
    dismissHint()
    afterMarksChange()
    return m
  } catch (e) {
    toast(`Couldn't save that mark: ${e.message}`, true)
    return null
  }
}

async function updateMark(m, fields) {
  try {
    const saved = await api('PUT', `/api/marks/${m.id}`, { piece: S.piece, ...fields })
    Object.assign(m, saved)
    afterMarksChange()
  } catch (e) {
    toast(`Couldn't save: ${e.message}`, true)
  }
}

async function deleteMark(id, { quiet } = {}) {
  const m = markById(id)
  if (!m) return
  try {
    await api('DELETE', `/api/marks/${id}?piece=${S.piece}`)
  } catch (e) {
    return toast(`Couldn't delete: ${e.message}`, true)
  }
  S.marks = S.marks.filter(x => x.id !== id)
  if (S.sel === id) select(null)
  afterMarksChange()
  if (!quiet) toast('Mark deleted', false, 'Undo', () => createMark(restorable(m)))
}

const restorable = m => ({ kind: m.kind, text: m.text, ...(m.place ? { place: m.place } : {}), ...(m.ends ? { ends: m.ends } : {}) })

async function refreshMarks() {
  if (!S.piece) return
  try {
    const { marks } = await api('GET', `/api/marks?piece=${S.piece}&version=${S.version}`)
    S.marks = marks
    if (S.sel && !markById(S.sel)) select(null)
    afterMarksChange()
  } catch {}
}

function afterMarksChange() {
  S.dirty = true
  renderTop()
  renderTarget()
  if (S.panel === 'list') renderList()
}

// ---------------------------------------------------------------- opening a piece

async function start() {
  try { await document.fonts.load('600 12px Geist') } catch {}
  try {
    S.lib = (await api('GET', '/api/library')).pieces
  } catch (e) {
    return fatal(`Couldn't reach the server: ${e.message}`)
  }
  if (!S.lib.length) return fatal('No pieces here yet: export one with room.py export.')
  const [p, v] = decodeURIComponent(location.hash.slice(1)).split('/')
  const newest = [...S.lib].sort((a, b) => (b.versions.at(-1).made > a.versions.at(-1).made ? 1 : -1))[0]
  const piece = S.lib.find(x => x.piece === p) || newest
  const version = piece.versions.find(x => x.version === v) ? v : piece.versions.at(-1).version
  await open(piece.piece, version)
  requestAnimationFrame(frame)
}

function fatal(text) {
  const h = $('hint')
  h.textContent = text
  h.hidden = false
}

async function open(piece, version) {
  await commitWords()
  const same = piece === S.piece
  const carry = S.score ? { bar: S.score.barIndex(now16()), into: now16() - S.score.bars[S.score.barIndex(now16())][0] } : null
  const slow = setTimeout(() => toast('Loading…'), 400)
  let notes, marks, buf
  try {
    const base = `/v/${piece}/${version}/`;
    [notes, { marks }] = await Promise.all([api('GET', base + 'notes.json'), api('GET', `/api/marks?piece=${piece}&version=${version}`)])
    buf = await player.load(base + 'audio.opus')
  } catch (e) {
    clearTimeout(slow)
    return toast(`Couldn't open it: ${e.message}`, true)
  }
  clearTimeout(slow)
  hideToast()
  S.piece = piece
  S.version = version
  S.meta = S.lib.find(x => x.piece === piece).versions.find(x => x.version === version)
  S.score = new Score(notes)
  S.marks = marks
  S.sel = S.pending = S.draft = S.link = S.range = null
  S.showOthers = false
  S.lastInk = null
  S.undo = []
  S.redo = []
  if (!same) S.hidden.clear()
  // the same place in the other version (by bar), so switching versions works as a comparison
  let at = 0
  if (same && carry) {
    const i = Math.min(carry.bar, S.score.bars.length - 1)
    at = S.score.bars[i][0] + Math.min(carry.into, S.score.bars[i][1])
  }
  player.setLoop(null)
  player.use(buf, S.score.toSec(at))
  history.replaceState(null, '', `#${piece}/${version}`)
  resize()
  if (!same) S.pps = L.W / (Math.max(2.5, Math.min(7, L.W / 260)) * 16)
  resize()
  S.x0 = at - L.headX / S.pps
  S.follow = true
  $('play').disabled = false
  words.value = ''
  renderAll()
  showHint()
}

// ---------------------------------------------------------------- the frame

const now16 = () => S.score ? S.score.toPos(player.heard()) : 0
let lastT = 0, lastPos = ''

function frame(t) {
  requestAnimationFrame(frame)
  const dt = Math.min(0.1, (t - lastT) / 1000)
  lastT = t
  if (!S.score) return
  const now = now16()
  const playing = player.playing
  if (playing && !S.follow && S.resumeAt && t > S.resumeAt && !gesture) { S.follow = true; S.ease = true; S.resumeAt = 0 }
  if (playing && S.follow) {
    const target = now - L.headX / S.pps
    if (S.ease) {
      S.x0 += (target - S.x0) * Math.min(1, dt * 7)
      if (Math.abs(target - S.x0) * S.pps < 1.5) S.ease = false
    } else S.x0 = target
  }
  clampView()
  if (S.liveSel && playing && t > S.liveSel && document.activeElement !== words) select(null)
  for (const [id, until] of S.flash) if (t > until) { S.flash.delete(id); S.dirty = true }
  if (!(playing || S.dirty || S.ease || gesture)) return
  paint(now)
  const w = S.score.where(now)
  const pos = `${w.bar}|${w.beat}|${S.score.section(now).name}`
  if (pos !== lastPos) {
    lastPos = pos
    $('pos-bar').textContent = `Bar ${w.bar}`
    $('pos-rest').textContent = `beat ${w.beat} · ${S.score.section(now).name}`
    if (!S.sel && !S.pending && !S.range && !S.draft && !S.link && !player.playing) renderTarget()
  }
  if (!playing && $('play').dataset.state === 'pause') renderPlay()
}

function paint(now) {
  S.dirty = false
  const dpr = field.width / L.W
  fctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  D.drawField(fctx, S, L, now)
  if (gesture && gesture.type === 'ruler' && gesture.span) D.ghost(fctx, S, L, { type: 'span', start: gesture.span[0], end: gesture.span[1] })
  if (gesture && gesture.type === 'field' && gesture.moved) D.ghost(fctx, S, L, { type: 'ink', strokes: [gesture.pts] })
  const odpr = ov.width / ov.clientWidth || 1
  octx.setTransform(odpr, 0, 0, odpr, 0, 0)
  D.drawOverview(octx, S, ov.clientWidth, ov.clientHeight, now)
}

function clampView() {
  const lo = -L.headX / S.pps, hi = S.score.end16 - L.W * 0.4 / S.pps
  S.x0 = Math.max(lo, Math.min(hi, S.x0))
}

function resize() {
  if (!S.score) return
  const dpr = Math.min(2, devicePixelRatio || 1)
  const W = innerWidth, H = innerHeight
  // Setting a canvas's size wipes it, and this runs after the frame's drawing (the dock resizing
  // as words are typed, a panel opening): size only what changed, and draw again before the
  // browser paints, or the wiped canvas shows for a frame.
  let wiped = sizeCanvas(field, Math.round(W * dpr), Math.round(H * dpr))
  const dockTop = $('bottom').getBoundingClientRect().top
  L = D.layout(S, W, H, dockTop)
  document.documentElement.style.setProperty('--dock-h', `${Math.round(H - dockTop + 10)}px`)
  S.viewW = W
  wiped = sizeCanvas(ov, Math.round(ov.clientWidth * dpr), Math.round(ov.clientHeight * dpr)) || wiped
  S.dirty = true
  if (wiped && L) { clampView(); paint(now16()) }
}

function sizeCanvas(c, w, h) {
  if (c.width === w && c.height === h) return false
  c.width = w
  c.height = h
  return true
}
addEventListener('resize', resize)
new ResizeObserver(resize).observe($('bottom'))

// ---------------------------------------------------------------- playing

function renderPlay() {
  const b = $('play')
  const on = player.playing
  b.dataset.state = on ? 'pause' : 'play'
  b.querySelector('use').setAttribute('href', on ? '#i-pause' : '#i-play')
  b.setAttribute('aria-label', on ? 'Pause' : 'Play')
  b.title = on ? 'Pause (space)' : 'Play (space)'
  renderTarget()
}

function togglePlay() {
  if (!player.buf) return
  if (player.playing) player.pause()
  else { player.play(); S.follow = true; S.ease = true }
  S.dirty = true
  renderPlay()
}
player.onend = () => { S.dirty = true; renderPlay() }

function seek(p, { centre } = {}) {
  p = Math.max(0, Math.min(p, S.score.end16))
  player.seek(S.score.toSec(p))
  if (player.playing) { S.follow = true; S.ease = true }
  else if (centre || L.X(p) < 0 || L.X(p) > L.W) S.x0 = p - L.headX / S.pps
  S.dirty = true
}

function stepBar(dir, byBeat) {
  const sc = S.score, p = now16()
  if (byBeat) return seek(Math.max(0, sc.snapBeat(p) + dir * sc.beat16))
  const i = sc.barIndex(p), start = sc.bars[i][0]
  if (dir < 0) seek(p - start > sc.beat16 * 0.5 ? start : sc.bars[Math.max(0, i - 1)][0])
  else seek(sc.bars[Math.min(sc.bars.length - 1, i + 1)][0])
}

function applyLoop() {
  const r = S.range
  player.setLoop(r && S.loopOn ? [S.score.toSec(r[0]), S.score.toSec(r[1])] : null)
  const box = $('range')
  box.hidden = !r
  if (r) {
    $('range-text').textContent = S.score.span(r[0], r[1])
    $('loop').setAttribute('aria-pressed', String(S.loopOn))
    $('loop').title = S.loopOn ? 'Looping this passage: tap to play on past it' : 'Loop this passage'
  }
  S.dirty = true
}

function setRange(r) {
  S.range = r
  if (r && !player.playing) { const p = now16(); if (p < r[0] || p >= r[1]) player.seek(S.score.toSec(r[0])) }
  applyLoop()
}

function zoom(k, atX = L.headX) {
  const p = L.P(atX)
  S.pps = Math.max(1.2, Math.min(90, S.pps * k))
  S.x0 = p - atX / S.pps
  if (player.playing) holdView(true)
  S.dirty = true
}

function holdView(release) {
  S.follow = false
  S.ease = false
  S.resumeAt = release && player.playing ? performance.now() + 2500 : 0
}

// ---------------------------------------------------------------- picking and marking

function momentNow() {
  const at = Math.round(now16() * 1000) / 1000
  return player.playing ? { type: 'moment', at, live: true } : { type: 'moment', at }
}

function select(id, { live } = {}) {
  if (S.sel && S.sel !== id) flushText()
  S.sel = id
  S.pending = null
  S.draft = null
  const m = id && markById(id)
  S.liveSel = m && live && player.playing ? performance.now() + 8000 : 0
  if (m && m.kind === 'span') setRange([m.place.start, m.place.end])
  words.value = m ? m.text : ''
  autosize()
  renderTarget()
  if (S.panel === 'list') renderList()
  S.dirty = true
}

function setPending(place) {
  if (S.sel) select(null)
  S.pending = place
  S.draft = null
  renderTarget()
  S.dirty = true
}

function placeOf(m) { return m.kind === 'link' ? m.ends[0] : m.place }

function tapMark(hit) {
  if (hit.go != null) {
    // a link's pill at the edge: go to its other end
    const p = hit.go
    if (player.playing) holdView(true)
    S.x0 = p - L.W / 2 / S.pps
    S.dirty = true
    return
  }
  if (S.link) {
    if (hit.m.kind === 'link' || hit.m.kind === 'piece') return
    return linkEnd(hit.m.place, hit.m)
  }
  select(hit.m.id)
}

function tapField(x, y) {
  const hit = D.hitTest(S, L, x, y, false)
  if (hit) return tapMark(hit)
  const place = { type: 'moment', at: Math.round(L.P(x) * 1000) / 1000, u: Math.round(L.U(y) * 100) / 100 }
  const n = D.noteAt(S, L, x, y, 8)
  if (n && n.t.kind === 'pitched') place.u = n.e[2]
  else if (n) place.u = n.t.u
  if (S.link) return linkEnd(place)
  setPending(place)
}

function pickSpan(span) {
  const place = { type: 'span', start: span[0], end: span[1] }
  if (S.link) return linkEnd(place)
  if (S.sel) select(null)
  S.pending = null
  setRange(span)
  renderTarget()
}

function simplify(pts) {
  const out = [pts[0]]
  for (const p of pts.slice(1)) {
    const q = out[out.length - 1]
    if (Math.hypot((p[0] - q[0]) * S.pps, (p[1] - q[1]) * L.ppu) >= 1.5) out.push(p)
  }
  return out.map(([p, u]) => [Math.round(p * 1000) / 1000, Math.round(u * 100) / 100])
}

async function finishStroke(raw) {
  const pts = simplify(raw)
  const place = { type: 'ink', strokes: [pts], view: { x: S.pps, y: L.ppu } }
  if (S.link) return linkEnd(place)
  const t = performance.now()
  const last = S.lastInk && markById(S.lastInk.id)
  if (last && S.sel === last.id && t - S.lastInk.at < 3000) {
    // one more stroke of the same drawing
    S.lastInk.at = t
    last.place.strokes.push(pts)
    S.undo.push({ type: 'stroke', id: last.id })
    S.redo = []
    S.dirty = true
    S.liveSel = player.playing ? t + 8000 : 0
    return updateMark(last, { kind: 'ink', place: last.place })
  }
  if (document.activeElement === words) await commitWords()
  const m = await createMark({ kind: 'ink', place })
  if (m) {
    S.lastInk = { id: m.id, at: performance.now() }
    select(m.id, { live: true })
  }
}

async function markNow() {
  if (S.link) return linkEnd(S.pending || momentNow())
  if (words.value.trim() && !S.sel) { await commitWords({ done: true }); words.blur(); return }
  const m = await createMark({ kind: 'moment', place: S.pending || momentNow() })
  if (m) select(m.id, { live: true })
}

// ---------------------------------------------------------------- links

function startLink() {
  let from = null, fromMark = null
  const m = S.sel && markById(S.sel)
  if (m && m.place) { from = m.place; fromMark = m }
  else if (S.pending) from = S.pending
  else if (S.range && !m) from = { type: 'span', start: S.range[0], end: S.range[1] }
  flushText()
  S.sel = null
  S.pending = null
  words.value = ''
  S.link = { from, fromMark }
  renderTarget()
  S.dirty = true
}

async function linkEnd(place, viaMark) {
  if (!S.link.from) {
    S.link.from = place
    S.link.fromMark = viaMark || null
    renderTarget()
    S.dirty = true
    return
  }
  const { from, fromMark } = S.link
  S.link = null
  const m = await createMark({ kind: 'link', ends: [from, place] })
  if (!m) return renderTarget()
  // a bare mark of yours that became an end lives on as that end only
  for (const a of [fromMark, viaMark]) if (mine(a) && a.kind !== 'link' && !a.text.trim()) await deleteMark(a.id, { quiet: true })
  select(m.id)
}

// ---------------------------------------------------------------- words

let saveTimer = null
let capturedOnFocus = false

function wordsPlace() {
  if (S.pending) return S.pending
  if (S.range) return { type: 'span', start: S.range[0], end: S.range[1] }
  return S.draft || momentNow()
}

function flushText() {
  clearTimeout(saveTimer)
  const m = S.sel && markById(S.sel)
  const text = words.value
  if (mine(m) && m.text !== text && m.sending !== text) {
    m.sending = text
    return updateMark(m, { text }).finally(() => { if (m.sending === text) delete m.sending })
  }
}

async function commitWords({ done } = {}) {
  if (S.sel) {
    await flushText()
    if (done) select(null)
    return
  }
  const text = words.value.trim()
  if (!text) { S.draft = null; renderTarget(); return }
  const place = wordsPlace()
  words.value = ''
  autosize()
  S.draft = null
  S.pending = null
  const m = await createMark({ kind: place.type, place, text })
  if (!m) { words.value = text; autosize() }
  renderTarget()
}

words.addEventListener('focus', () => {
  if (!S.sel && !S.pending && !S.range && !S.link && !words.value) { S.draft = momentNow(); capturedOnFocus = true; renderTarget() }
  dismissHint()
})
words.addEventListener('input', () => {
  autosize()
  const m = S.sel && markById(S.sel)
  if (mine(m)) {
    clearTimeout(saveTimer)
    saveTimer = setTimeout(flushText, 600)
    S.liveSel = 0
  }
  $('send').hidden = !words.value.trim() || words.readOnly
})
words.addEventListener('keydown', e => {
  // handled here only: by the time it reached the page the field has let go of the focus, and Enter there marks
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault()
    e.stopPropagation()
    commitWords({ done: true })
    words.blur()
  } else if (e.key === 'Escape') {
    e.preventDefault()
    e.stopPropagation()
    words.blur()
  }
})
words.addEventListener('blur', () => { commitWords() })
// Save and Mark keep the focus where it is, so words being written aren't committed by the blur first
for (const id of ['send', 'mark']) for (const ev of ['pointerdown', 'mousedown']) $(id).addEventListener(ev, e => e.preventDefault())
$('send').addEventListener('click', () => { commitWords({ done: true }); words.blur() })

function autosize() {
  words.style.height = '42px'
  words.style.height = Math.min(120, Math.max(42, words.scrollHeight)) + 'px'
  $('send').hidden = !words.value.trim() || words.readOnly
}

// ---------------------------------------------------------------- what the words go to

function placeText(p) {
  const sc = S.score
  if (p.type === 'moment') {
    let s = sc.at(p.at)
    if (p.u != null) s += ` · ${p.u >= sc.n.rows.lo - 1 ? noteName(p.u) : laneName(p.u)}`
    return s
  }
  if (p.type === 'span') return sc.span(p.start, p.end)
  let a = Infinity, b = -Infinity
  for (const s of p.strokes) for (const [x] of s) { a = Math.min(a, x); b = Math.max(b, x) }
  const wa = sc.where(a), wb = sc.where(b)
  return wa.bar === wb.bar ? `bar ${wa.bar}` : `bars ${wa.bar}–${wb.bar}`
}
function laneName(u) {
  let best = null
  for (const t of S.score.tracks) if (t.kind !== 'pitched' && (!best || Math.abs(t.u - u) < Math.abs(best.u - u))) best = t
  return best ? best.label : ''
}
const KIND = { moment: 'Moment', span: 'Passage', ink: 'Drawing', link: 'Link', piece: 'The whole piece' }
const cap = s => s.charAt(0).toUpperCase() + s.slice(1)
const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]))

function markText(m) {
  if (m.kind === 'link') return `${placeText(m.ends[0])} → ${placeText(m.ends[1])}`
  if (m.kind === 'piece') return ''
  return placeText(m.place)
}

function renderTarget() {
  if (!S.score) return
  const box = $('target'), what = $('target-text')
  const show = (id, on) => { $(id).hidden = !on }
  box.classList.toggle('linking', !!S.link)
  box.classList.remove('other')
  words.disabled = false
  words.readOnly = false
  words.classList.remove('theirs')
  let from = false, link = false, del = false, x = false
  if (S.link) {
    what.innerHTML = S.link.from
      ? `Linking from <b>${esc(placeText(S.link.from))}</b>: now pick the other end`
      : 'Linking: pick where it starts'
    what.title = 'Tap a mark or a note, draw, or drag along the bar numbers. It can be anywhere in the piece.'
    words.disabled = true
    words.placeholder = 'Words go on the link once it has both ends'
    x = true
  } else if (S.sel) {
    const m = markById(S.sel)
    const theirs = !mine(m)
    box.classList.toggle('other', theirs)
    what.innerHTML = `<b>${KIND[m.kind]}</b>${m.kind === 'piece' ? '' : ' · ' + esc(markText(m))}${theirs ? ' · ' + esc(shortName(m.by)) + '’s' : ''}`
    what.title = ''
    words.readOnly = theirs
    words.classList.toggle('theirs', theirs)
    words.placeholder = theirs ? '' : `Words for this ${KIND[m.kind].toLowerCase()}…`
    from = m.kind !== 'piece'; link = !!m.place; del = !theirs; x = true
  } else if (S.pending) {
    const n = S.pending.u != null && nearNote(S.pending)
    what.innerHTML = `<b>${esc(cap(placeText(S.pending)))}</b>${n ? ' · ' + esc(n) : ''}`
    what.title = ''
    words.placeholder = 'Write about this spot…'
    from = link = x = true
  } else if (S.range) {
    what.innerHTML = `<b>${esc(cap(S.score.span(S.range[0], S.range[1])))}</b>`
    what.title = ''
    words.placeholder = 'Write about this passage…'
    from = link = true
  } else if (S.draft) {
    what.innerHTML = `<b>${esc(cap(placeText(S.draft)))}</b> · where you started writing`
    what.title = ''
    words.placeholder = 'Write while it plays…'
    link = true
  } else {
    what.innerHTML = player.playing ? '<b>This moment</b> · start writing and it’s pinned where you began' : `<b>${esc(cap(S.score.at(now16())))}</b>`
    what.title = ''
    words.placeholder = player.playing ? 'Write while it plays…' : 'Write about this moment…'
    link = true
  }
  show('act-from', from); show('act-link', link); show('act-del', del); show('act-x', x)
  $('send').hidden = !words.value.trim() || words.readOnly
}

function nearNote(p) {
  let best = null, bd = Infinity
  for (const t of S.score.tracks) {
    if (t.kind !== 'pitched' || S.hidden.has(t.name)) continue
    for (const e of t.events) {
      if (e[0] > p.at + 0.5) break
      if (e[0] + e[1] < p.at - 0.5) continue
      const d = Math.abs(e[2] - p.u)
      if (d < bd) { bd = d; best = `${t.label} ${noteName(e[2])}` }
    }
  }
  return bd <= 1 ? best : null
}

$('act-x').addEventListener('click', () => {
  if (S.link) S.link = null
  else if (S.sel) select(null)
  else S.pending = null
  renderTarget()
  S.dirty = true
})
$('act-del').addEventListener('click', () => S.sel && deleteMark(S.sel))
$('act-link').addEventListener('click', startLink)
$('act-from').addEventListener('click', () => {
  const m = S.sel && markById(S.sel)
  const p = m ? placeOf(m) : S.pending || (S.range && { type: 'span', start: S.range[0], end: S.range[1] })
  if (!p) return
  const at = D.placeStart(p) - (p.type === 'span' ? 0 : S.score.beat16)
  seek(Math.max(0, at))
  if (!player.playing) togglePlay()
})

// ---------------------------------------------------------------- the field: drawing, pointing, picking bars

const inRuler = y => y >= L.rulerTop - 6 && y <= L.rulerTop + L.rulerH + 4

field.addEventListener('pointerdown', e => {
  if (e.pointerType === 'mouse' && e.button !== 0) return
  if (!S.score) return
  field.setPointerCapture(e.pointerId)
  pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
  hideTip()
  closeMenu()
  dismissHint()
  if (pointers.size === 2) {
    // two fingers move and stretch time; whatever one finger had begun is dropped
    const [a, b] = [...pointers.values()]
    const cx = (a.x + b.x) / 2
    gesture = { type: 'pinch', d: Math.max(20, Math.abs(a.x - b.x)), p: L.P(cx), pps: S.pps }
    holdView()
    return
  }
  if (pointers.size > 2) return
  gesture = { type: inRuler(e.clientY) ? 'ruler' : 'field', id: e.pointerId, sx: e.clientX, sy: e.clientY, moved: false, pts: [] }
  // the notes hold still under a hand while it draws, and the music plays on
  holdView()
})

field.addEventListener('pointermove', e => {
  if (!pointers.has(e.pointerId)) return hover(e)
  pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
  if (!gesture) return
  if (gesture.type === 'pinch') {
    const [a, b] = [...pointers.values()]
    if (!b) return
    const cx = (a.x + b.x) / 2
    S.pps = Math.max(1.2, Math.min(90, gesture.pps * Math.max(20, Math.abs(a.x - b.x)) / gesture.d))
    S.x0 = gesture.p - cx / S.pps
    S.dirty = true
    return
  }
  if (e.pointerId !== gesture.id) return
  if (!gesture.moved && Math.hypot(e.clientX - gesture.sx, e.clientY - gesture.sy) > 5) {
    gesture.moved = true
    if (gesture.type === 'field') gesture.pts.push([L.P(gesture.sx), L.U(gesture.sy)])
  }
  if (!gesture.moved) return
  if (gesture.type === 'ruler') {
    const a = S.score.snapBeat(L.P(gesture.sx)), b = S.score.snapBeat(L.P(e.clientX))
    gesture.span = a === b ? null : [Math.min(a, b), Math.max(a, b)]
  } else {
    const evs = e.getCoalescedEvents ? e.getCoalescedEvents() : [e]
    for (const c of (evs.length ? evs : [e])) gesture.pts.push([L.P(c.clientX), L.U(c.clientY)])
  }
  S.dirty = true
})

function pointerEnd(e) {
  if (!pointers.has(e.pointerId)) return
  pointers.delete(e.pointerId)
  if (!gesture) return
  if (gesture.type === 'pinch') {
    if (!pointers.size) { gesture = null; holdView(true) }
    return
  }
  if (e.pointerId !== gesture.id) return
  const g = gesture
  gesture = null
  holdView(true)
  S.dirty = true
  if (e.type === 'pointercancel') return
  if (g.type === 'ruler') {
    if (g.moved && g.span) return pickSpan(g.span)
    if (g.moved) return
    const hit = D.hitTest(S, L, g.sx, g.sy, true)
    if (hit) return tapMark(hit)
    seek(S.score.snapBeat(L.P(g.sx)))
  } else if (g.moved && g.pts.length > 1) finishStroke(g.pts)
  else tapField(g.sx, g.sy)
}
field.addEventListener('pointerup', pointerEnd)
field.addEventListener('pointercancel', pointerEnd)
field.addEventListener('pointerleave', () => hideTip())

field.addEventListener('wheel', e => {
  e.preventDefault()
  if (!S.score) return
  if (e.ctrlKey || e.metaKey) return zoom(Math.exp(-e.deltaY * 0.0022), e.clientX)
  const d = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY
  S.x0 += d * (e.deltaMode === 1 ? 16 : 1) / S.pps
  holdView(true)
  S.dirty = true
}, { passive: false })

function hover(e) {
  if (e.pointerType !== 'mouse' || !L) return
  const x = e.clientX, y = e.clientY
  const ruler = inRuler(y)
  const hit = D.hitTest(S, L, x, y, ruler)
  field.className = hit ? 'on-mark' : ruler ? 'on-ruler' : ''
  const tip = $('tip')
  if (hit || ruler || y > L.fieldBottom) return hideTip()
  const n = D.noteAt(S, L, x, y)
  if (!n) return hideTip()
  const w = S.score.where(n.e[0])
  tip.textContent = n.t.kind === 'pitched' ? `${n.t.label} · ${noteName(n.e[2])} · bar ${w.bar}, beat ${w.beat}` : `${n.t.label} · bar ${w.bar}, beat ${w.beat}`
  tip.hidden = false
  tip.style.left = Math.min(innerWidth - tip.offsetWidth - 8, x + 14) + 'px'
  tip.style.top = (y - 34) + 'px'
}
const hideTip = () => { $('tip').hidden = true }

// ---------------------------------------------------------------- the overview: go anywhere

let ovDrag = null
ov.addEventListener('pointerdown', e => {
  if (!S.score) return
  ov.setPointerCapture(e.pointerId)
  ovDrag = { id: e.pointerId, t: 0 }
  ovSeek(e)
})
ov.addEventListener('pointermove', e => { if (ovDrag && e.pointerId === ovDrag.id) ovSeek(e) })
const ovEnd = e => { if (ovDrag && e.pointerId === ovDrag.id) { ovSeek(e, true); ovDrag = null } }
ov.addEventListener('pointerup', ovEnd)
ov.addEventListener('pointercancel', () => { ovDrag = null })

function ovSeek(e, final) {
  const r = ov.getBoundingClientRect()
  const p = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * S.score.end16
  S.x0 = p - L.headX / S.pps
  S.dirty = true
  const t = performance.now()
  // restarting the sound on every move stutters: while dragging, only now and then
  if (final || !player.playing || t - ovDrag.t > 90) { ovDrag.t = t; seek(p, { centre: true }) }
}

// ---------------------------------------------------------------- keys

document.addEventListener('keydown', e => {
  const el = document.activeElement
  const typing = el && (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT')
  if (e.key === 'Escape') {
    if (!$('menu').hidden) return closeMenu()
    if (typing) return
    if (S.link) S.link = null
    else if (S.sel) select(null)
    else if (S.pending) S.pending = null
    else if (S.range) { setRange(null) }
    else if (S.panel) closePanel()
    renderTarget()
    S.dirty = true
    return
  }
  if (typing || !S.score) return
  if (el && el.tagName === 'BUTTON' && (e.key === ' ' || e.key === 'Enter')) return
  if (e.ctrlKey || e.metaKey) {
    const k = e.key.toLowerCase()
    if (k === 'z') { e.preventDefault(); e.shiftKey ? redo() : undo() }
    else if (k === 'y') { e.preventDefault(); redo() }
    return
  }
  if (e.altKey) return
  const keys = {
    ' ': togglePlay, Enter: markNow,
    ArrowLeft: () => stepBar(-1, e.shiftKey), ArrowRight: () => stepBar(1, e.shiftKey),
    ArrowUp: () => zoom(1.25), ArrowDown: () => zoom(0.8),
    Home: () => seek(0), End: () => seek(S.score.end16 - 1),
  }
  if (keys[e.key]) { e.preventDefault(); keys[e.key](); return }
  // anything else typed goes into the words, pinned to where it was when the typing began
  if (e.key.length === 1 && !S.link) words.focus()
})

async function undo() {
  const u = S.undo.pop()
  if (!u) return
  const m = markById(u.id)
  if (!m) return undo()
  if (u.type === 'create') {
    S.redo.push({ type: 'create', id: u.id, fields: restorable(m) })
    await deleteMark(u.id, { quiet: true })
  } else if (u.type === 'stroke' && m.place.strokes.length > 1) {
    S.redo.push({ type: 'stroke', id: u.id, pts: m.place.strokes.pop() })
    await updateMark(m, { kind: 'ink', place: m.place })
  }
  toast('Undone')
}

async function redo() {
  const r = S.redo.pop()
  if (!r) return
  if (r.type === 'create') {
    const m = await createMark(r.fields, { redoing: true })
    if (!m) return
    // the mark comes back under a new id: strokes still waiting to be redone follow it there
    for (const x of S.redo) if (x.id === r.id) x.id = m.id
  } else {
    const m = markById(r.id)
    if (!m) return redo()
    m.place.strokes.push(r.pts)
    S.undo.push({ type: 'stroke', id: m.id })
    await updateMark(m, { kind: 'ink', place: m.place })
  }
  toast('Redone')
}

// buttons clicked with a pointer give focus back, so space and Enter keep meaning play and mark
document.addEventListener('click', e => { const b = e.target.closest('button'); if (b && e.detail > 0) b.blur() }, true)

// ---------------------------------------------------------------- top: piece, versions, views

$('play').addEventListener('click', togglePlay)
$('back').addEventListener('click', () => stepBar(-1))
$('mark').addEventListener('click', markNow)
$('loop').addEventListener('click', () => { S.loopOn = !S.loopOn; applyLoop() })
$('range-x').addEventListener('click', () => { setRange(null); renderTarget() })
$('zoom-in').addEventListener('click', () => zoom(1.25))
$('zoom-out').addEventListener('click', () => zoom(0.8))
$('others').addEventListener('click', () => {
  S.showOthers = !S.showOthers
  if (!S.showOthers && S.sel && !mine(markById(S.sel))) select(null)
  afterMarksChange()
})
$('pick').addEventListener('click', e => { e.stopPropagation(); $('menu').hidden ? openMenu() : closeMenu() })
$('show-list').addEventListener('click', () => togglePanel('list'))
$('show-tracks').addEventListener('click', () => togglePanel('tracks'))
$('panel-x').addEventListener('click', closePanel)
document.addEventListener('pointerdown', e => { if (!$('menu').hidden && !e.target.closest('#menu, #pick')) closeMenu() })
document.addEventListener('visibilitychange', () => {
  if (document.hidden) { commitWords(); return }
  refreshMarks()
})

function countMarks(v) { return v.marks ? v.marks.listener : 0 }

async function refreshLibrary() {
  try { S.lib = (await api('GET', '/api/library')).pieces } catch {}
}

async function openMenu() {
  await refreshLibrary()
  const menu = $('menu')
  menu.replaceChildren()
  const head = t => { const h = document.createElement('h3'); h.textContent = t; menu.append(h) }
  const item = (name, sub, n, on, fn) => {
    const b = document.createElement('button')
    b.className = on ? 'on' : ''
    b.setAttribute('role', 'menuitem')
    b.innerHTML = `<span class="nm">${esc(name)}</span><span class="sub">${esc(sub)}</span>${n ? `<span class="n">${n}</span>` : ''}`
    b.addEventListener('click', () => { closeMenu(); fn() })
    menu.append(b)
  }
  head('Pieces')
  for (const p of S.lib) {
    const n = p.versions.reduce((s, v) => s + countMarks(v), 0)
    item(p.title, p.versions.length > 1 ? `${p.versions.length} versions` : '', n ? `${n} mark${n > 1 ? 's' : ''}` : '', p.piece === S.piece,
      () => p.piece !== S.piece && open(p.piece, p.versions.at(-1).version))
  }
  const cur = S.lib.find(p => p.piece === S.piece)
  head(`Versions of ${cur.title}`)
  for (const v of [...cur.versions].reverse()) {
    const n = countMarks(v)
    item(`Version ${v.version.slice(1)}`, [day(v.made), v.label].filter(Boolean).join(' · '), n ? `${n} mark${n > 1 ? 's' : ''}` : '',
      v.version === S.version, () => v.version !== S.version && open(S.piece, v.version))
  }
  menu.hidden = false
}
const closeMenu = () => { $('menu').hidden = true }
const day = iso => { try { return new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short' }) } catch { return '' } }

function renderTop() {
  if (!S.meta) return
  $('title').textContent = S.meta.title
  const lib = S.lib.find(p => p.piece === S.piece)
  $('vlabel').textContent = `Version ${S.version.slice(1)}${lib && S.version !== lib.versions.at(-1).version ? ' (older)' : ''}${S.meta.label ? ' · ' + S.meta.label : ''}`
  const authors = [...new Set(S.marks.filter(m => !mine(m)).map(m => m.by))]
  const o = $('others')
  o.hidden = !authors.length
  if (authors.length) {
    const who = authors.length === 1 ? `${shortName(authors[0])}’s` : 'other'
    $('others-text').textContent = S.showOthers ? `Hide ${who} marks` : `Show ${who} marks`
    o.setAttribute('aria-pressed', String(S.showOthers))
    o.setAttribute('aria-label', $('others-text').textContent)
    o.title = $('others-text').textContent
  }
  const n = S.marks.filter(mine).length
  $('count').hidden = !n
  $('count').textContent = n
  document.title = `${S.meta.title} · Listening room`
}

function renderAll() {
  renderTop()
  renderPlay()
  applyLoop()
  renderTarget()
  if (S.panel === 'list') renderList()
  if (S.panel === 'tracks') renderTracks()
}

// ---------------------------------------------------------------- panels

function togglePanel(kind) { S.panel === kind ? closePanel() : openPanel(kind) }
function openPanel(kind) {
  S.panel = kind
  $('panel').hidden = false
  kind === 'list' ? renderList() : renderTracks()
}
function closePanel() { S.panel = null; $('panel').hidden = true }

let wholeTimer = null, wholeCreating = null
function renderList() {
  $('panel-title').textContent = 'Marks'
  const body = $('panel-body')
  const keepWhole = document.activeElement && document.activeElement.id === 'whole'
  if (!keepWhole) body.replaceChildren()
  else [...body.children].slice(1).forEach(c => c.remove())
  if (!keepWhole) {
    const box = document.createElement('div')
    box.className = 'whole'
    const own = S.marks.find(m => m.kind === 'piece' && mine(m))
    box.innerHTML = '<label for="whole">The whole piece</label><textarea id="whole" placeholder="Anything about the piece as a whole…"></textarea>'
    const ta = box.querySelector('textarea')
    ta.value = own ? own.text : ''
    ta.addEventListener('input', () => { clearTimeout(wholeTimer); wholeTimer = setTimeout(() => saveWhole(ta.value), 600) })
    ta.addEventListener('blur', () => { clearTimeout(wholeTimer); saveWhole(ta.value) })
    if (S.showOthers) for (const m of S.marks.filter(m => m.kind === 'piece' && !mine(m))) {
      const d = document.createElement('div')
      d.className = 'theirs'
      d.innerHTML = `<i>${esc(shortName(m.by))}</i>`
      d.append(m.text)
      box.append(d)
    }
    body.append(box)
  }
  if (!$('others').hidden) {
    // the same switch as the one at the top, which on a phone is only an eye
    const t = document.createElement('button')
    t.className = 'btn quiet others-row'
    t.setAttribute('aria-pressed', String(S.showOthers))
    t.textContent = $('others-text').textContent
    t.addEventListener('click', () => $('others').click())
    body.append(t)
  }
  const ms = D.visibleMarks(S).filter(m => m.kind !== 'piece').sort((a, b) => D.placeStart(placeOf(a)) - D.placeStart(placeOf(b)))
  if (!ms.length) {
    const p = document.createElement('p')
    p.className = 'empty'
    p.textContent = 'No marks on this version yet.'
    body.append(p)
  }
  let sect = null
  for (const m of ms) {
    const s = S.score.section(D.placeStart(placeOf(m))).name
    if (s !== sect) {
      sect = s
      const h = document.createElement('div')
      h.className = 'sect'
      h.textContent = cap(s)
      body.append(h)
    }
    const b = document.createElement('button')
    b.className = `row${mine(m) ? '' : ' other'}${m.id === S.sel ? ' on' : ''}`
    b.innerHTML = `<span class="d"></span><span class="b"><span class="w">${esc(cap(markText(m)))} · ${KIND[m.kind]}${mine(m) ? '' : ' · ' + esc(shortName(m.by))}</span><span class="t${m.text.trim() ? '' : ' none'}"></span></span>`
    b.querySelector('.t').textContent = m.text.trim() || 'no words'
    b.addEventListener('click', () => {
      select(m.id)
      const p = D.placeStart(placeOf(m))
      if (player.playing) holdView(true)
      else player.seek(S.score.toSec(Math.max(0, p - S.score.beat16)))
      S.x0 = p - L.headX / S.pps
      S.dirty = true
      if (L.narrow) closePanel()
    })
    body.append(b)
  }
}

async function saveWhole(text) {
  const own = S.marks.find(m => m.kind === 'piece' && mine(m))
  if (own) { if (own.text !== text) await updateMark(own, { text }); return }
  if (!text.trim() || wholeCreating) return
  wholeCreating = createMark({ kind: 'piece', text })
  await wholeCreating
  wholeCreating = null
}

function renderTracks() {
  $('panel-title').textContent = 'Instruments'
  const body = $('panel-body')
  body.replaceChildren()
  for (const t of S.score.tracks) {
    const b = document.createElement('button')
    b.className = 'trk' + (S.hidden.has(t.name) ? ' off' : '')
    const sw = document.createElement('span')
    sw.className = 'sw' + (t.kind === 'pitched' ? '' : ' round')
    const [r, g, bl] = t.colour
    sw.style.background = `rgb(${r},${g},${bl})`
    const nm = document.createElement('span')
    nm.className = 'nm'
    nm.textContent = t.label
    const st = document.createElement('span')
    st.className = 'st'
    st.textContent = S.hidden.has(t.name) ? 'hidden' : `${t.events.length} ${t.kind === 'pitched' ? 'notes' : 'hits'}`
    b.append(sw, nm, st)
    b.addEventListener('click', () => {
      S.hidden.has(t.name) ? S.hidden.delete(t.name) : S.hidden.add(t.name)
      S.dirty = true
      renderTracks()
    })
    body.append(b)
  }
}

// ---------------------------------------------------------------- small things

function flash(id) { S.flash.set(id, performance.now() + 1400); S.dirty = true }

let toastTimer = null
function toast(text, err, action, fn) {
  const t = $('toast')
  t.replaceChildren(text)
  t.className = 'toast' + (err ? ' err' : '')
  if (action) {
    const b = document.createElement('button')
    b.textContent = action
    b.addEventListener('click', () => { hideToast(); fn() })
    t.append(b)
  }
  t.hidden = false
  clearTimeout(toastTimer)
  toastTimer = setTimeout(hideToast, action ? 6000 : err ? 6000 : 2200)
}
function hideToast() { $('toast').hidden = true }

function showHint() {
  const h = $('hint')
  if (S.hintGone || S.marks.some(mine)) { h.hidden = true; return }
  h.textContent = coarse
    ? 'Tap Mark while it plays, draw on the notes, tap a note to point at it, or drag along the bar numbers to pick a passage.'
    : 'Type while it plays and your words are pinned where you began. Or draw on the notes, click a note to point at it, or drag along the bar numbers to pick a passage.'
  h.hidden = false
  h.classList.remove('gone')
}
function dismissHint() {
  if (S.hintGone) return
  S.hintGone = true
  const h = $('hint')
  h.classList.add('gone')
  setTimeout(() => { h.hidden = true }, 700)
}

// for tools/listen_check.mjs
window.__listen = { S, player, now16, get L() { return L } }

start()
